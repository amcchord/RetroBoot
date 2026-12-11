"""Unit tests for Raspberry Pi Wi-Fi regdom, WIFI_COUNTRY, and scan cooldown."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import helpers
from retroboot import netconf
from retroboot.network import (
    NetworkAdapter,
    country_from_timezone,
    normalize_country,
    resolve_wifi_country,
)

FAKE_NMCLI = helpers.FAKES / "fake_nmcli.py"
DUMMY = "dummy-pass-7Q"

SAMPLE_ZONE1970 = """\
# sample zone1970.tab
US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)
CA,BS\t+4339-07923\tAmerica/Toronto\tEastern - ON & QC (most areas)
GB,GG,IM,JE\t+513030-0000731\tEurope/London
CH,DE,LI\t+4723+00832\tEurope/Zurich\tBüsingen
JP,AU\t+353916+1394441\tAsia/Tokyo
"""


def fake_runner(state: Path, calls: list[list[str]] | None = None, iw_rc: int = 0, iw_exc: Exception | None = None):
    async def run(argv, timeout=None, **kw):
        if calls is not None:
            calls.append(list(argv))
        if argv and argv[0] == "nmcli":
            proc = await asyncio.create_subprocess_exec(
                sys.executable, str(FAKE_NMCLI), *argv[1:],
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=dict(os.environ, FAKE_NMCLI_STATE=str(state)),
            )
            out, err = await proc.communicate()
            return proc.returncode, out.decode(), err.decode()
        if argv and Path(argv[0]).name == "iw":
            if iw_exc is not None:
                raise iw_exc
            return iw_rc, "", "" if iw_rc == 0 else "Operation not permitted"
        return 0, "", ""
    return run


class WifiCountryNetconfTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_wifi_country(self):
        self.assertIsNone(netconf.parse("WIFI_SSID=LabNet").country)
        net = netconf.parse("WIFI_SSID=LabNet\nWIFI_COUNTRY=us\n")
        self.assertEqual(net.country, "US")
        self.assertEqual(netconf.parse('WIFI_SSID=LabNet\nWIFI_COUNTRY="gb"\n').country, "GB")

        for bad in ("ZZZ", "Z", "12", "Z1"):
            with self.assertRaises(netconf.NetConfError) as cm:
                netconf.parse(f"WIFI_SSID=LabNet\nWIFI_COUNTRY={bad}\n")
            self.assertNotIn(bad, str(cm.exception))

    async def test_import_network_applies_wifi_country_when_set(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "nm.json"
            state.write_text(json.dumps({
                "device": "wlan0",
                "radio": True,
                "aps": [{"ssid": "LabNet", "bssid": "aa:bb:cc:00:00:01", "chan": 36, "signal": 80,
                         "security": "WPA2", "password": DUMMY}],
                "profiles": [],
                "active": None,
            }))
            calls: list[list[str]] = []
            adapter = NetworkAdapter(runner=fake_runner(state, calls), nm_connections_dir=root / "nm")
            net = netconf.parse(f"WIFI_SSID=LabNet\nWIFI_PASSWORD={DUMMY}\nWIFI_COUNTRY=gb\n")
            res = await netconf.import_network(adapter, net, connect_timeout=10)
            self.assertTrue(res["connected"])
            iw_calls = [c for c in calls if c and Path(c[0]).name == "iw"]
            self.assertEqual(iw_calls, [["iw", "reg", "set", "GB"]])


class RegdomTests(unittest.IsolatedAsyncioTestCase):
    def test_country_derivation_from_zone1970_tab(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tab = root / "zone1970.tab"
            tab.write_text(SAMPLE_ZONE1970, encoding="utf-8")

            self.assertEqual(country_from_timezone("America/New_York", zone_tab=tab), "US")
            self.assertEqual(country_from_timezone("Europe/London", zone_tab=tab), "GB")
            self.assertEqual(country_from_timezone("Europe/Zurich", zone_tab=tab), "CH")
            self.assertEqual(country_from_timezone("Asia/Tokyo", zone_tab=tab), "JP")
            self.assertIsNone(country_from_timezone("UTC", zone_tab=tab))
            self.assertIsNone(country_from_timezone("Mars/Olympus", zone_tab=tab))
            self.assertIsNone(country_from_timezone("America/New_York", zone_tab=root / "missing.tab"))

            # Explicit WIFI_COUNTRY overrides timezone.
            self.assertEqual(resolve_wifi_country("de", "America/New_York", zone_tab=tab), "DE")
            self.assertEqual(resolve_wifi_country(None, "Europe/London", zone_tab=tab), "GB")
            self.assertIsNone(normalize_country("00"))

            # Auto-detect from /etc/timezone and /etc/localtime fallback.
            tz_file = root / "timezone"
            tz_file.write_text("Europe/London\n", encoding="utf-8")
            self.assertEqual(country_from_timezone(None, zone_tab=tab, timezone_file=tz_file,
                                                   localtime_path=root / "no_localtime"), "GB")

            zoneinfo = root / "zoneinfo"
            (zoneinfo / "America").mkdir(parents=True)
            (zoneinfo / "America/New_York").write_text("tz", encoding="utf-8")
            localtime = root / "localtime"
            localtime.symlink_to(zoneinfo / "America/New_York")
            with patch.dict(os.environ, {"TZ": ""}, clear=False):
                self.assertEqual(
                    country_from_timezone(None, zone_tab=tab, timezone_file=root / "no_tz",
                                          localtime_path=localtime, zoneinfo_dir=zoneinfo),
                    "US",
                )

    async def test_set_regdom_best_effort(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tab = root / "zone1970.tab"
            tab.write_text(SAMPLE_ZONE1970, encoding="utf-8")
            state = root / "nm.json"
            state.write_text("{}")

            calls: list[list[str]] = []
            adapter = NetworkAdapter(runner=fake_runner(state, calls), nm_connections_dir=root / "nm")
            self.assertEqual(await adapter.set_regdom(timezone="Europe/London", zone_tab=tab), "GB")
            self.assertEqual(calls, [["iw", "reg", "set", "GB"]])

            # Unknown/UTC timezone skips iw cleanly.
            calls.clear()
            self.assertIsNone(await adapter.set_regdom(timezone="UTC", zone_tab=tab))
            self.assertEqual(calls, [])

            # Missing iw or non-zero exit is non-fatal.
            missing_adapter = NetworkAdapter(runner=fake_runner(state, iw_exc=FileNotFoundError("iw")),
                                             nm_connections_dir=root / "nm")
            self.assertIsNone(await missing_adapter.set_regdom(country="US", zone_tab=tab))

            err_adapter = NetworkAdapter(runner=fake_runner(state, iw_rc=1), nm_connections_dir=root / "nm")
            self.assertIsNone(await err_adapter.set_regdom(country="US", zone_tab=tab))


class ScanCooldownTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_respects_cooldown_and_refreshes_on_force_or_connect(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "nm.json"
            state.write_text(json.dumps({
                "device": "wlan0",
                "radio": True,
                "aps": [{"ssid": "LabNet", "bssid": "aa:bb:cc:00:00:01", "chan": 6, "signal": 80,
                         "security": "WPA2", "password": DUMMY}],
                "profiles": [],
                "active": None,
            }))
            calls: list[list[str]] = []
            adapter = NetworkAdapter(runner=fake_runner(state, calls), nm_connections_dir=root / "nm",
                                     scan_cooldown_s=15.0)

            now = [100.0]
            with patch("retroboot.network.mono", side_effect=lambda: now[0]):
                nets1 = await adapter.scan()
                self.assertEqual(len(nets1), 1)
                self.assertEqual(sum(1 for c in calls if c[:3] == ["nmcli", "device", "wifi"] and c[3] == "rescan"), 1)
                self.assertEqual(sum(1 for c in calls if c[:6] == ["nmcli", "-t", "-f", "IN-USE,SSID,BSSID,SIGNAL,SECURITY,CHAN", "device", "wifi"] and c[6] == "list"), 1)

                # Immediate repeat scan within cooldown: no rescan, no list hammering.
                calls.clear()
                now[0] = 105.0
                nets2 = await adapter.scan()
                self.assertEqual(nets2, nets1)
                self.assertFalse(any("rescan" in c for c in calls))
                self.assertFalse(any("list" in c for c in calls))

                # Connecting marks scan dirty: refreshes list (--rescan no) without off-channel rescan.
                await adapter.connect("LabNet", DUMMY)
                calls.clear()
                now[0] = 107.0
                nets3 = await adapter.scan()
                self.assertTrue(nets3[0]["in_use"])
                self.assertFalse(any(c[:4] == ["nmcli", "device", "wifi", "rescan"] for c in calls))
                list_calls = [c for c in calls if "list" in c]
                self.assertEqual(len(list_calls), 1)
                self.assertEqual(list_calls[0][-2:], ["--rescan", "no"])

                # force=True bypasses cooldown.
                calls.clear()
                now[0] = 108.0
                await adapter.scan(force=True)
                self.assertEqual(sum(1 for c in calls if c[:4] == ["nmcli", "device", "wifi", "rescan"]), 1)

                # Advancing past cooldown allows a fresh rescan.
                calls.clear()
                now[0] = 130.0
                await adapter.scan()
                self.assertEqual(sum(1 for c in calls if c[:4] == ["nmcli", "device", "wifi", "rescan"]), 1)


if __name__ == "__main__":
    unittest.main()
