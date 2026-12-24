"""Run python3 web/dev/win98_options_test.py with Playwright and Chromium installed."""
import os
import threading

import mock_server


def check(page, base):
    page.set_default_timeout(5000)
    page.goto(base + "/__mock/login?next=/%23/storage")
    dialog = page.get_by_role("dialog")
    mode = dialog.get_by_label("Processor mode", exact=True)
    graphics = dialog.get_by_label("Graphics card", exact=True)

    def open_options(mid):
        page.locator(f'[data-focus-key="options-{mid}"]').click()
        dialog.wait_for()

    def save(mid, expected):
        with page.expect_response(lambda r: r.request.method == "PATCH" and
                                  r.url.endswith(f"/machines/{mid}/settings")) as sent:
            dialog.get_by_role("button", name="Save", exact=True).click()
        assert sent.value.ok
        assert sent.value.request.post_data_json == expected
        dialog.wait_for(state="hidden")

    old = {"winpc_ram_mb": 128, "winpc_3d": "auto"}
    open_options("win311")
    assert mode.count() == 0 and graphics.count() == 0
    assert "Windows 3.11 uses 2D graphics." in dialog.inner_text()
    save("win311", {"winpc_ram_mb": 128})

    for mid in ("win95", "win98se"):
        for before, after in (("auto", "ati"), ("ati", "voodoo"), ("voodoo", "none"), ("none", "auto")):
            open_options(mid)
            assert mode.count() == (mid == "win98se")
            assert graphics.input_value() == before
            assert graphics.locator("option").all_text_contents() == [
                "Automatic", "ATI Radeon 7000", "3dfx Voodoo2", "None (2D only)"]
            assert "PC video BIOS" in dialog.inner_text()
            graphics.select_option(after)
            expected = dict(old, winpc_3d=after)
            if mid == "win98se":
                expected["winpc_accel"] = "auto"
            save(mid, expected)

    for mid, value in (("legacy95", "on"), ("legacy98", "off")):
        open_options(mid)
        assert graphics.input_value() == value
        assert graphics.locator("option").all_text_contents() == [
            "Automatic", "3dfx Voodoo2", "None (2D only)", f"Voodoo2 {value} (legacy)"]
        assert "ATI driver" in dialog.inner_text()
        expected = dict(old, winpc_3d=value)
        if mid == "legacy98":
            expected["winpc_accel"] = "auto"
        save(mid, expected)
    for before, after in (("auto", "tcg"), ("tcg", "kvm"), ("kvm", "auto")):
        open_options("win98se")
        assert mode.input_value() == before
        assert mode.locator("option").all_text_contents() == [
            "Automatic", "Compatibility", "Prefer hardware virtualization"]
        assert "next time" in dialog.inner_text() and "unavailable" in dialog.inner_text()
        mode.select_option(after)
        save("win98se", dict(old, winpc_accel=after))
    open_options("win98se")
    mode.select_option("tcg")
    graphics.select_option("none")
    dialog.get_by_role("button", name="Cancel").click()
    open_options("win98se")
    assert mode.input_value() == "auto"
    assert graphics.input_value() == "auto"
    dialog.get_by_role("button", name="Cancel").click()
    for route in ("machine", "display"):
        page.goto(base + "/#/" + route)
        page.get_by_text("ATI Radeon 7000 + 3dfx Voodoo2", exact=True).wait_for()
        assert not page.locator('#setting-display-winpc_3d').count()
        assert page.locator('main a[href="#/storage"]').count()


def main():
    from playwright.sync_api import sync_playwright

    mock = mock_server.Mock(mock_server.parser().parse_args(["--theme", "win98", "--quiet"]))
    mock.machines["win98se"]["winpc_radeon"] = True
    for mid in ("win311", "win95"):
        mock.machines[mid] = dict(mock.machines["win98se"], id=mid, guest_os=mid, name=mid,
                                  winpc_radeon=mid == "win95",
                                  settings=dict(mock.machines["win98se"]["settings"]))
    for mid, profile, card in (("legacy95", "win95", "on"), ("legacy98", "win98", "off")):
        mock.machines[mid] = dict(mock.machines["win98se"], id=mid, guest_os=profile, name=mid,
                                  winpc_radeon=False, settings={"winpc_ram_mb": 128, "winpc_3d": card})

    class Handler(mock_server.Handler):
        pass

    Handler.mock = mock
    with mock_server.Server(("127.0.0.1", 0), Handler) as server, sync_playwright() as playwright:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = playwright.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM"))
            for width, height in [(1280, 820), (390, 844)]:
                page = browser.new_page(viewport={"width": width, "height": height})
                check(page, f"http://127.0.0.1:{server.server_port}")
                page.close()
                print(f"{width}x{height} Windows graphics and processor options passed")
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
