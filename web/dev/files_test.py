#!/usr/bin/env python3
"""Browser test of the Files page and drag and drop against the mock API.

Starts web/dev/mock_server.py on a free port with a scratch shared folder (the mock runs
hostd's own share service, hostd/retroboot/share.py), drives the real client in headless
Chromium with Playwright, and checks what lands in the folder:

* drop on the Files page: plain text (type/creator), MacBinary (resource fork), BinHex,
  a StuffIt archive (expanded or left as is), a CD image (Mount as CD -> media library and
  media.cd), the options sheet, the Copy window and its per-file rows
* a dropped folder tree, a name conflict (Keep Both), opt-in text conversion
* Copy to Mac... (file input), New Folder, Rename, Delete with confirmation
* Download: MacBinary for a file with a resource fork, data fork otherwise
* drop on the Overview's live Mac OS screen
* the shared folder turned off: the notice and Turn On Sharing

    PLAYWRIGHT_CHROMIUM=/path/to/headless_shell python3 web/dev/files_test.py [--keep]

Needs the 'playwright' Python package.  StuffIt expansion needs unar/lsar (skipped otherwise).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "hostd"))
sys.path.insert(0, str(REPO / "hostd" / "tests"))

from retroboot import macfiles as mf  # noqa: E402
import macsamples as ms  # noqa: E402

HAVE_UNAR = shutil.which("unar") is not None and shutil.which("lsar") is not None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def iso_image(volume: str = "TESTDISC") -> bytes:
    """The smallest ISO 9660 image the media library recognizes (primary volume descriptor)."""
    img = bytearray(0x8800)
    pvd = bytearray(2048)
    pvd[0], pvd[1:6], pvd[6] = 1, b"CD001", 1
    pvd[40:72] = volume.encode().ljust(32)
    img[0x8000:0x8800] = pvd
    return bytes(img)


class Failure(AssertionError):
    pass


def check(cond, what):
    if not cond:
        raise Failure(what)
    print(f"  ok  {what}")


async def main(a) -> int:
    from playwright.async_api import async_playwright

    share = Path(tempfile.mkdtemp(prefix="rb-files-test-"))
    port = free_port()
    env = dict(os.environ, RB_MOCK_SHARE=str(share), RB_MOCK_SHARE_RATE=str(a.rate))
    mock = subprocess.Popen([sys.executable, str(HERE / "mock_server.py"), "--port", str(port), "--code", "123456",
                             "--quiet"] + (["--platinum", a.platinum] if a.platinum else []),
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    failures = 0
    try:
        async with async_playwright() as p:
            exe = os.environ.get("PLAYWRIGHT_CHROMIUM")
            browser = await p.chromium.launch(executable_path=exe) if exe else await p.chromium.launch()
            ctx = await browser.new_context(viewport={"width": 1180, "height": 820}, accept_downloads=True)
            page = await ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(base + "/__mock/login?next=/%23/files")
            await page.wait_for_selector(".finder-list .fl-row")

            async def drop(target_selector, files, wait=True):
                """Dispatch dragover + drop of in-memory files on an element."""
                payload = [{"name": n, "b64": base64.b64encode(d).decode(), "type": t} for n, d, t in files]
                await page.evaluate("""([sel, files]) => {
                    const dt = new DataTransfer();
                    for (const f of files) {
                        const bytes = Uint8Array.from(atob(f.b64), (c) => c.charCodeAt(0));
                        dt.items.add(new File([bytes], f.name, { type: f.type, lastModified: 1700000000000 }));
                    }
                    const el = document.querySelector(sel);
                    const r = el.getBoundingClientRect();
                    const opts = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
                    el.dispatchEvent(new DragEvent('dragenter', opts));
                    el.dispatchEvent(new DragEvent('dragover', opts));
                    window.__lit = el.closest('.is-drop-target') ? true : false;
                    el.dispatchEvent(new DragEvent('drop', opts));
                }""", [target_selector, payload])

            def files_in(rel=""):
                return sorted(os.listdir(share / rel))

            async def landed(rel, timeout=30):
                """Wait until a copy finished: the item exists and no Copy window is left."""
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    gone = await page.evaluate("!document.querySelector('.copy-win')")
                    if (share / rel).exists() and gone:
                        return True
                    await asyncio.sleep(0.1)
                return False

            print("Drop on the Files page")
            fork = ms.sample_fork()
            mb = mf.macbinary_header_bytes(b"Styled Doc", b"TEXT", b"ttxt", 0x0100, 11, len(fork)) + b"Hello\rworld" + bytes(117) + fork + bytes(-len(fork) % 128)
            hqx = mf.binhex_encode(b"Hex App", b"APPL", b"RBhx", 0x2100, b"", fork)
            sit = ms.make_sit([("folder", b"Kit", [("file", b"Inside", b"TEXT", b"ttxt", 0, b"inside", fork)])])
            await drop(".page-files .finder-list", [("hello.txt", b"one\ntwo\n", "text/plain"), ("Styled Doc.bin", mb, ""),
                                                    ("Hex App.hqx", hqx, ""), ("Kit.sit", sit, ""), ("disc.iso", iso_image(), "")])
            check(await page.evaluate("window.__lit"), "the page highlights while files are dragged over it")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            text = await dlg.inner_text()
            check("Copy to “RetroBoot Share”" in text, "the options sheet is titled like the Finder")
            check("StuffIt archive “Kit.sit”" in text and "Disc image “disc.iso”" in text and "Convert the text file" in text,
                  "it asks about the StuffIt archive, the CD image and text conversion")
            expand_box = dlg.locator("label:has-text('Expand now') input")
            check(await expand_box.is_checked() == HAVE_UNAR, "Expand is the default when the archive tools exist")
            check(not await dlg.locator("label:has-text('Convert') input").is_checked(), "text conversion is off by default")
            check(await dlg.locator("label:has-text('Mount as CD') input").is_checked(), "an .iso defaults to Mount as CD")
            async with page.expect_response(lambda r: r.url.endswith("/api/v1/media/cd/change")
                                            and r.request.method == "POST") as mounted:
                await dlg.locator("button[value=ok]").click()
                # Inspect the transient window in one browser task. It closes as
                # soon as the mock finishes transferring these small files.
                snapshot = await page.wait_for_function("""() => {
                    const win = document.querySelector('.copy-win');
                    const items = win?.querySelectorAll('.copy-item');
                    return items?.length >= 5 && [win.querySelector('.doc-title-text').innerText, items.length];
                }""")
                title, count = await snapshot.json_value()
                check("Copy to “RetroBoot Share”" in title, "the Copy window opens")
                check(count == 5, "one row per dropped item")
            check((await mounted.value).ok, "the running Mac accepts the disc without a restart")
            await page.wait_for_function("() => !document.querySelector('.copy-win')", timeout=20000)
            names = files_in()
            check("hello.txt" in names and (share / "hello.txt.idump").read_bytes() == b"TEXTttxt\n", "hello.txt arrives as TEXT/ttxt")
            check((share / "hello.txt").read_bytes() == b"one\ntwo\n", "...unchanged (conversion was off)")
            check("Styled Doc" in names and mf.build_fork(mf.rez((share / "Styled Doc.rdump").read_bytes())) == fork,
                  "MacBinary decoded: data fork, Rez sidecar with the same resource fork")
            check((share / "Styled Doc").read_bytes() == b"Hello\rworld", "...and its data fork")
            check("Hex App" in names and mf.parse_idump((share / "Hex App.idump").read_bytes()) == (b"APPL", b"RBhx", 0x2000),
                  "BinHex decoded with type/creator; kHasBeenInited cleared for the Finder")
            if HAVE_UNAR:
                check("Kit" in names and (share / "Kit" / "Inside.rdump").exists(), "the StuffIt archive was expanded")
            else:
                check("Kit.sit" in names, "the StuffIt archive was copied as is (no unar)")
            check("disc.iso" not in names, "the CD image went to the media library, not the share")
            media = json.loads(await page.evaluate("fetch('/api/v1/media').then(r => r.text())"))
            check(any(m["name"] == "disc.iso" and m["kind"] == "cd-image" for m in media["media"]), "...and is in the media library")
            check(media["cd"]["desired"] == media["cd"]["applied"] == "disc.iso",
                  "...and inserted in the CD-ROM drive (media.cd)")
            await page.wait_for_selector(".fl-row:has-text('Styled Doc')")
            check(True, "the list shows the new items without a reload")

            print("Conflicts, text conversion, folders")
            await drop(".page-files .finder-list", [("hello.txt", b"three\r\nfour\n", "text/plain")])
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            text = await dlg.inner_text()
            check("An item named “hello.txt” already exists" in text, "a name conflict is announced like the Finder")
            await dlg.locator("label:has-text('Convert') input").check()
            await dlg.locator("button[value=ok]").click()
            await landed("hello.txt copy")
            got = (share / "hello.txt copy").read_bytes() if (share / "hello.txt copy").exists() else files_in()
            check(got == b"three\rfour\r", f"Keep Both names it “hello.txt copy”; converted to CR ({got!r:.200})")

            # a folder via the folder picker
            tmp = Path(tempfile.mkdtemp())
            (tmp / "Album" / "2024").mkdir(parents=True)
            (tmp / "Album" / "cover.gif").write_bytes(b"GIF89a")
            (tmp / "Album" / "2024" / "a.jpg").write_bytes(b"\xff\xd8\xff")
            (tmp / "Album" / ".DS_Store").write_bytes(b"junk")
            await page.locator("input[webkitdirectory]").set_input_files(str(tmp / "Album"))
            await landed("Album/2024/a.jpg.idump")
            check(sorted(files_in("Album")) == ["2024", "cover.gif", "cover.gif.idump"], "a picked folder arrives, .DS_Store left out")
            check(files_in("Album/2024") == ["a.jpg", "a.jpg.idump"], "...with its subfolder")
            shutil.rmtree(tmp)

            print("Copy to Mac..., New Folder, Rename, Delete")
            tmp = Path(tempfile.mkdtemp())
            long = tmp / "A very long holiday photograph name from the beach.jpeg"
            long.write_bytes(b"\xff\xd8\xff\xd9")
            await page.locator("input[type=file]:not([webkitdirectory])").set_input_files(str(long))
            await landed(unicodedata.normalize("NFD", "A very long holiday photo\u2026.jpeg"))
            check("A very long holiday photo….jpeg" in [unicodedata.normalize("NFC", n) for n in files_in()], "long names fit 31 characters, keeping the extension")
            shutil.rmtree(tmp)
            await page.click("button:has-text('New Folder')")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.locator("input[type=text]").fill("Café Stuff")
            await dlg.locator("button[value=ok]").click()
            await page.wait_for_selector(".fl-row:has-text('Café Stuff')")
            check(unicodedata.normalize("NFD", "Café Stuff") in files_in(), "New Folder writes the name decomposed, as Mac OS does")
            await page.click(".fl-row:has-text('Styled Doc')")
            await page.click("button:has-text('Rename')")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.locator("input[type=text]").fill("bad:name")
            await dlg.locator("button[value=ok]").click()
            check("colon" in await dlg.inner_text(), "Rename refuses a colon, in the dialog")
            await dlg.locator("input[type=text]").fill("Letter")
            await dlg.locator("button[value=ok]").click()
            await page.wait_for_selector(".fl-row:has-text('Letter')")
            check({"Letter", "Letter.rdump", "Letter.idump"} <= set(files_in()), "Rename moves the sidecars with the file")
            await page.click(".fl-row:has-text('Notes')")
            check(await page.locator("button:has-text('Delete')").is_disabled(), "a file open in Mac OS can't be deleted")
            await page.click(".fl-row:has-text('Album')")
            await page.click("button:has-text('Delete')")
            dlg = page.locator("dialog.dlg[open]")
            check("This permanently deletes the item." in await dlg.inner_text(), "Delete asks first")
            await dlg.locator("button[value=ok]").click()
            await page.wait_for_function("() => ![...document.querySelectorAll('.fl-row')].some(r => r.textContent.includes('Album'))")
            check("Album" not in files_in(), "...then deletes the folder")

            print("Downloads, previews, zip, move, USB, mobile width")
            await page.click(".fl-row:has-text('Letter')")
            check("MacBinary" in await page.locator(".files-selection").inner_text(), "a file with a resource fork says it downloads as MacBinary")
            box1 = await page.locator(".finder-list").bounding_box()
            await page.click(".fl-row:has-text('hello.txt copy')")
            await page.click(".fl-row:has-text('Letter')")
            check(await page.locator(".finder-list").bounding_box() == box1, "selecting doesn't move the list (double-clicks land)")
            await page.dblclick(".fl-row:has-text('Letter')")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            check("Hello" in await dlg.locator(".preview-text").inner_text(), "double-clicking SimpleText opens inline preview lightbox")
            async with page.expect_download() as dl:
                await dlg.locator("button:has-text('Download')").click()
            d = await dl.value
            blob = Path(await d.path()).read_bytes()
            h = mf.macbinary_header(blob[:128], len(blob))
            check(d.suggested_filename == "Letter.bin" and h and h["name"] == b"Letter", "modal Download downloads Letter.bin (MacBinary III)")
            check(blob[h["rsrc_offset"]:h["rsrc_offset"] + h["rsrc_length"]] == fork, "...with its resource fork intact")
            await page.click(".fl-row:has-text('hello.txt copy')")
            async with page.expect_download() as dl:
                await page.click("button:has-text('Download')")
            d = await dl.value
            check(d.suggested_filename == "hello.txt copy" and Path(await d.path()).read_bytes() == b"three\rfour\r", "a plain file downloads as it is")
            await page.click(".fl-row:has-text('Old Projects')")
            async with page.expect_download() as dl:
                await page.click("button:has-text('Download')")
            d = await dl.value
            check(d.suggested_filename == "Old Projects.zip", "folder Download downloads a .zip archive")
            await page.click(".fl-row:has-text('hello.txt copy')")
            await page.click("button:has-text('Move')")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            await dlg.locator("select").select_option("Old Projects")
            await dlg.locator("button[value=ok]").click()
            await page.wait_for_function("() => (document.body.innerText.includes('Moved'))")
            check((share / "Old Projects" / "hello.txt copy").exists(), "Move relocates the item into the chosen folder")
            await page.click("button:has-text('Eject USB')")
            await page.wait_for_selector(".usb-drive", state="detached", timeout=5000)
            check(True, "Eject USB removes the mounted flash drive")
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.wait_for_timeout(150)
            overflow = await page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
            check(overflow["sw"] <= overflow["iw"], f"no horizontal overflow on #/files at 390x844 ({overflow})")
            await page.set_viewport_size({"width": 1180, "height": 820})

            print("Drop on the Overview screen")
            await page.goto(base + "/#/overview")
            await page.wait_for_selector(".screen .screen-img", state="attached")
            await drop(".page-overview .screen", [("from-screen.txt", b"hi", "text/plain")])
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            await dlg.locator("button[value=ok]").click()
            await landed("from-screen.txt")
            check(await page.evaluate("window.__lit"), "the screen highlights while files are dragged over it")
            check("from-screen.txt" in files_in(), "a drop on the Mac OS screen lands at the top of the shared folder")

            print("Sharing turned off")
            await page.evaluate("""async () => {
                const csrf = (await (await fetch('/api/v1/session')).json()).csrf;
                const s = await (await fetch('/api/v1/settings')).json();
                await fetch('/api/v1/settings', { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'X-RetroBoot-CSRF': csrf }, body: JSON.stringify({ revision: s.revision, changes: { 'share.enabled': false } }) });
            }""")
            await page.goto(base + "/#/files")
            await page.wait_for_selector(".notice:has-text('The shared folder is turned off')")
            check(True, "the page says the shared folder is off")
            await page.click("button:has-text('Turn On Sharing')")
            dlg = page.locator("dialog.dlg[open]")
            await dlg.wait_for()
            await dlg.locator("button[value=later]").click()
            await page.wait_for_selector(".notice:has-text('The shared folder is turned off')", state="detached", timeout=15000)
            check(True, "Turn On Sharing turns it on for the next Mac OS start")
            print("Power Mac 7500 transfer CD")

            async def oldworld_status(route):
                res = await route.fetch()
                status = await res.json()
                status["guest"].update(family="oldworld-ppc", machine="ppc8", state="running")
                await route.fulfill(response=res, json=status)

            await page.route("**/api/v1/status", oldworld_status)
            await page.reload()
            await page.wait_for_selector(".notice:has-text('Power Mac 7500 cannot mount')")
            await page.wait_for_selector(".finder-list .fl-row")
            check(not await page.locator("button:has-text('Turn On Sharing')").count(),
                  "no ineffective sharing prompt on the 7500")
            await drop(".page-files .finder-list", [("sample.dat", b"tiny", "")])
            await dlg.locator("button[value=cancel]").click()
            check("sample.dat" not in files_in(), "cancelling the transfer leaves Files alone")
            await drop(".page-files .finder-list", [("sample.dat", b"tiny", "")])
            async with page.expect_response("**/api/v1/media/cd/change") as inserted:
                await dlg.locator("button[value=cd]").click()
            check((await inserted.value).ok, "Make CD inserts a disc through the media API")
            media = await page.evaluate("fetch('/api/v1/media').then(r => r.json())")
            check(media["cd"]["applied"] == "Transfer.iso" and "sample.dat" not in files_in(),
                  "the transfer CD bypasses the shared folder")
            await page.wait_for_selector(".copy-win", state="detached")
            await drop(".page-files .finder-list", [("sample.dat", b"tiny", "")])
            await dlg.locator("button[value=share]").click()
            check(await landed("sample.dat"), "Save in Files still stores an ordinary upload on the host")
            check(not errors, f"no page errors ({errors[:2]})")
            await browser.close()
    except Failure as e:
        print(f"  FAIL {e}")
        failures += 1
    finally:
        mock.terminate()
        mock.wait(5)
        if a.keep:
            print(f"shared folder kept at {share}")
        else:
            shutil.rmtree(share, ignore_errors=True)
    print("PASS" if not failures else "FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="keep the scratch shared folder")
    ap.add_argument("--rate", type=int, default=0, help="slow the mock's uploads to N bytes/s")
    ap.add_argument("--platinum", help="serve this Platinum bundle")
    sys.exit(asyncio.run(main(ap.parse_args())))
