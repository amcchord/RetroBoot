/* Check exclusive DirectDraw 7 modes after READY on a disposable desktop.
 * Leave each successful mode active long enough for a host screen capture. */
#include "stress.h"

void start(void)
{
    static const WORD sizes[][2] = {
        {320, 200}, {320, 240}, {400, 300}, {512, 384}, {640, 400}, {640, 480}
    };
    IDirectDraw7 *dd = NULL;
    DWORD failures = 0;
    open_test("ddmodes");
    line("create");
    DX(DirectDrawCreateEx(NULL, (void **)&dd, &IID_IDirectDraw7, NULL));
    line("exclusive");
    DX(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_EXCLUSIVE | DDSCL_FULLSCREEN));
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        DWORD w = sizes[i][0], h = sizes[i][1];
        for (DWORD depth = 16; depth <= 32; depth *= 2) {
            line("switch %lux%lux%lu", w, h, depth);
            HRESULT hr = IDirectDraw7_SetDisplayMode(dd, w, h, depth, 0, 0);
            DDSURFACEDESC2 mode = {0};
            mode.dwSize = sizeof(mode);
            if (SUCCEEDED(hr)) {
                hr = IDirectDraw7_GetDisplayMode(dd, &mode);
            }
            line("request %lux%lux%lu result %08lx mode %lux%lux%lu",
                 w, h, depth, hr, mode.dwWidth, mode.dwHeight,
                 mode.ddpfPixelFormat.dwRGBBitCount);
            if (FAILED(hr) || mode.dwWidth != w || mode.dwHeight != h ||
                mode.ddpfPixelFormat.dwRGBBitCount != depth) {
                ++failures;
            } else {
                Sleep(1400);
            }
        }
    }
    HRESULT restore = IDirectDraw7_RestoreDisplayMode(dd);
    HRESULT normal = IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_NORMAL);
    IDirectDraw7_Release(dd);
    DX(restore);
    DX(normal);
    line("mismatches %lu", failures);
    EXPECT(!failures);
    finish();
}
