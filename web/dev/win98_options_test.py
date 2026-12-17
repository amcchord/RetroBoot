"""Run python3 web/dev/win98_options_test.py with Playwright and Chromium installed."""
import os
import threading

import mock_server


def check(page, base):
    page.set_default_timeout(5000)
    page.goto(base + "/__mock/login?next=/%23/storage")
    dialog = page.get_by_role("dialog")
    mode = dialog.get_by_label("Processor mode", exact=True)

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
    for mid in ("win311", "win95"):
        open_options(mid)
        assert mode.count() == 0
        save(mid, old)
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
    dialog.get_by_role("button", name="Cancel").click()
    open_options("win98se")
    assert mode.input_value() == "auto"
    dialog.get_by_role("button", name="Cancel").click()


def main():
    from playwright.sync_api import sync_playwright

    mock = mock_server.Mock(mock_server.parser().parse_args(["--theme", "win98", "--quiet"]))
    for mid in ("win311", "win95"):
        mock.machines[mid] = dict(mock.machines["win98se"], id=mid, guest_os=mid, name=mid,
                                  settings=dict(mock.machines["win98se"]["settings"]))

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
                print(f"{width}x{height} Windows processor options passed")
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
