"""Render every route with synthetic guest state. Run with Playwright and Chromium installed."""
import argparse
from pathlib import Path
import re
import threading
from types import SimpleNamespace

import mock_server
from retroboot.guest_words import boot_events, WINDOWS


ROUTES = ("overview screen files machine display sound printers storage network diagnostics "
          "recovery update devices developer").split()


class Fixture(mock_server.Mock):
    def select(self, key, theme, state="running", target=None):
        self.theme = theme
        self.desired["machine.active"] = target or key
        self.applied["machine.active"] = key
        self._set_guest(state, session=key, content=state == "running")
        self.guest["detail"] = "restart" if state == "stopping" else None
        m = self.machines[key]
        events = ["guest_start", "qmp_connected"]
        if state != "starting":
            events += ["guest_content", "guest_revealed", "mac_os_started", "finder_detected"]
        if state == "stopped":
            events.append("guest_exited")
        self.boot_events = list(boot_events(SimpleNamespace(**m), [
            {"event": ev, "t": t} for ev, t in zip(events, (0.068, 1, 12, 13, 50, 143, 150))
        ]))

    def status_json(self):
        s = super().status_json()
        m = self.machines[self.desired["machine.active"]]
        s["next_start"] = dict(machine=m["id"], machine_name=m["name"], family=m["family"],
                               guest_os=m["guest_os"])
        s["ui_theme"] = self.theme  # Deliberately independent of the emulated system.
        return s


def run(browser, m, url, out):
    errors = []
    page = browser.new_page(viewport={"width": 1320, "height": 960})
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(8000)
    for theme in ("platinum", "win98"):
        m.select("os921" if theme == "platinum" else "win98", theme)
        page.goto(url)
        page.wait_for_selector(".pair-intro")
        assert page.locator("html").get_attribute("data-ui-theme") == theme
    page.goto(url + "/__mock/login?name=Mac%20(Safari)")
    page.wait_for_selector(".timeline")
    for key in [*WINDOWS, "os921", "osx104"]:
        for theme in ("platinum", "win98"):
            m.select(key, theme)
            page.evaluate("history.replaceState(null, null, '#/overview')")
            page.reload()
            page.wait_for_selector(".timeline")
            assert page.locator("html").get_attribute("data-ui-theme") == theme
            for route in ROUTES:
                page.evaluate("name => location.hash = '#/' + name", route)
                if route == "developer":
                    page.locator("main").get_by_text("Developer Tools", exact=True).first.wait_for(state="attached")
                else:
                    page.wait_for_function("name => !!document.querySelector('.nav-item[data-page='+name+'][aria-current]')", arg=route)
                page.wait_for_timeout(170)
                body = page.locator("main").inner_text()
                attrs = page.locator("main [title],main [aria-label],main img").evaluate_all(
                    "els=>els.map(e=>[e.title,e.getAttribute('aria-label'),e.alt].filter(Boolean).join(' ')).join('\\n')")
                text = body + "\n" + attrs
                if out:
                    stem = out / f"{key}-{theme}-{route}"
                    stem.with_suffix(".txt").write_text(text)
                    page.screenshot(path=stem.with_suffix(".png"))
                assert body.strip() and not errors, (key, theme, route, errors)
                if route in ("overview", "diagnostics"):
                    events = page.locator(".tl-label").all_text_contents()
                    assert events == [e["label"] for e in m.boot_events], (key, route, events)
                if key in WINDOWS:
                    assert not re.search("Finder ready|Desktop ready|Mac OS launched|Copy to Mac|Mac OS screen", text), (route, text)
                    if route in ("overview", "recovery"):
                        assert ("Program Manager" if key == "win311" else "Start → Shut Down") in body
                        assert ("Start →" if key == "win311" else "Program Manager") not in body
                    if route == "recovery":
                        assert "started Windows successfully" not in text
                    if route == "screen":
                        assert "Send Ctrl+Alt+Delete to Windows" in text and "Command-Q" not in text
                    elif route == "files":
                        assert "Copy to Windows" in text and "Convert the text file for Mac OS" not in text
                    elif route == "network":
                        assert "Windows Network Status" in text and "AMD PCnet" in text
                    elif route == "storage":
                        assert "Mac OS is running from this machine" not in text
                    elif route == "diagnostics":
                        assert "Windows screen (inner)" in text
                    elif route == "printers":
                        assert "Mac printing" not in text and "Desktop Printer Utility" not in text
                elif route == "overview":
                    assert "Finder detected" in body
                    assert ("Apple menu" if key == "osx104" else "Special menu") in body
                if route == "overview":
                    assert "Mac (Safari)" in page.locator("body").text_content()
                    noun = "Windows" if key in WINDOWS else "Mac OS"
                    for command in ("restart", "shutdown"):
                        page.locator(f'[data-focus-key="qa-{command}"]').click()
                        dialog = page.locator("dialog[open]")
                        copy = dialog.inner_text()
                        assert noun in copy, (key, command, copy)
                        assert ("Program Manager" in copy) == (key == "win311"), copy
                        dialog.get_by_role("button", name="Cancel").click()
                    if theme == "win98":
                        page.locator(".win98-start-btn").click()
                        menu = page.locator("#win98-start-menu").inner_text()
                        assert f"Restart {noun}" in menu, menu
                        assert ("Ctrl+Alt+Delete" in menu) == (key in WINDOWS), menu
                        page.keyboard.press("Escape")
            print(key, theme, "checked", len(ROUTES), "routes", flush=True)

    page.evaluate("location.hash='#/overview'")
    page.wait_for_selector(".timeline")
    for key, state, target, expected in (
        ("win311", "starting", "os921", "Windows is starting"),
        ("win311", "running", "os921", "Program Manager"),
        ("win311", "stopping", "os921", "Restarting"),
        ("win311", "stopped", "os921", "Start Mac OS"),
        ("os921", "running", "win95", "Special menu"),
        ("os921", "stopped", "win95", "Start Windows"),
        ("win95", "running", "win95", "Start → Shut Down"),
        ("unknown", "running", "unknown", "Restart System"),
    ):
        if key == "os921" and state == "running":
            page.context.set_offline(True)
            page.evaluate("async () => (await import('./js/store.js')).refreshStatus().catch(() => {})")
            assert "Windows 3.11" in page.locator(".timeline").inner_text()
            page.context.set_offline(False)
        m.select(key, "win98", state, target)
        page.evaluate("async () => (await import('./js/store.js')).refreshStatus()")
        page.get_by_text(expected, exact=False).first.wait_for(state="attached")
        labels = page.locator(".timeline").inner_text()
        assert "Finder" not in labels if key != "os921" else "Finder" in labels
        if state == "stopped":
            assert "emulator stopped" in labels
        if state == "running" and target != key:
            page.locator('[data-focus-key="qa-restart"]').click()
            dialog = page.locator("dialog[open]")
            assert m.machines[target]["name"] in dialog.inner_text()
            dialog.get_by_role("button", name="Cancel").click()
        if key == "unknown":
            assert not re.search("Mac OS|Windows|Finder|Special menu", page.locator("main").inner_text())
    assert not errors, errors
    print("Lifecycle and same-theme switches passed")


def main():
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="Keep private synthetic page captures here")
    out = parser.parse_args().out
    if out:
        out.mkdir(parents=True, exist_ok=True)
    m = Fixture(mock_server.parser().parse_args(["--quiet"]))
    m.machines["os921"].update(family="powermac", guest_os="classic")
    for profile, name in WINDOWS.items():
        m.machines[profile] = dict(m.machines["win98se"], name=name, id=profile, system=name, guest_os=profile)
    m.machines["unknown"] = dict(m.machines["os921"], name="Unknown", id="unknown", family=None, guest_os="")
    m.select("win98", "win98")
    mock_server.Handler.mock = m
    with mock_server.Server(("127.0.0.1", 0), mock_server.Handler) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            run(browser, m, f"http://127.0.0.1:{server.server_port}", out)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
