/* Switch the live GDI mode on a disposable Win9x machine and restore it.
 * The host checks the resulting framebuffer and the four corner colors. */
#include "stress.h"

static BOOL view(DWORD w, DWORD h, DWORD depth)
{
    if (!SetWindowPos(window, HWND_TOPMOST, 0, 0, w, h, SWP_SHOWWINDOW))
        return FALSE;
    UpdateWindow(window);
    HDC dc = GetDC(window);
    if (!dc)
        return FALSE;
    BOOL ok = GetSystemMetrics(SM_CXSCREEN) == (int)w && GetSystemMetrics(SM_CYSCREEN) == (int)h
              && GetDeviceCaps(dc, BITSPIXEL) == (int)depth;
    COLORREF colors[] = {RGB(255, 0, 0), RGB(0, 255, 0), RGB(0, 0, 255), RGB(255, 255, 255)};
    for (int i = 0; i < 4; i++) {
        LONG x = (i & 1) ? w / 2 : 0;
        LONG y = (i & 2) ? h / 2 : 0;
        RECT rect = {x, y, x + (LONG)w / 2, y + (LONG)h / 2};
        HBRUSH brush = CreateSolidBrush(colors[i]);
        if (!brush || !FillRect(dc, &rect, brush))
            ok = FALSE;
        if (brush)
            DeleteObject(brush);
    }
    ReleaseDC(window, dc);
    return ok;
}

void start(void)
{
    const WORD sizes[][2] = {{320, 200}, {320, 240}, {400, 300}, {512, 384}, {640, 400}, {640, 480}};
    DWORD failures = 0;
    open_test("gdilive");
    for (unsigned i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
        DWORD w = sizes[i][0], h = sizes[i][1];
        for (DWORD depth = 8; depth <= 32; depth *= 2) {
            DEVMODEA m = {0};
            m.dmSize = sizeof m;
            m.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
            m.dmPelsWidth = w;
            m.dmPelsHeight = h;
            m.dmBitsPerPel = depth;
            line("switch %lux%lux%lu", w, h, depth);
            LONG result = ChangeDisplaySettingsA(&m, CDS_FULLSCREEN);
            BOOL drawn = result == DISP_CHANGE_SUCCESSFUL && view(w, h, depth);
            line("request %lux%lux%lu result %ld drawn %d", w, h, depth, result, drawn);
            if (drawn)
                Sleep(1700);
            else
                failures++;
        }
    }
    LONG restore = ChangeDisplaySettingsA(NULL, 0);
    line("mismatches %lu", failures);
    EXPECT(restore == DISP_CHANGE_SUCCESSFUL && !failures);
    finish();
}
