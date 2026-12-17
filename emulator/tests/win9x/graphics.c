/* Test-only Win95/98 guest probe. Requires DirectX 7 and QEMU debugcon. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define DIRECTDRAW_VERSION 0x0700
#define DIRECT3D_VERSION 0x0700
#include <windows.h>
#include <d3d.h>
#include <GL/gl.h>

static HWND window;

static void report(const char *fmt, ...)
{
    char line[1024];
    va_list args;
    va_start(args, fmt);
    wvsprintfA(line, fmt, args);
    va_end(args);
    for (const char *p = line; *p; ++p) {
        __asm__ volatile ("outb %b0, $0xe9" : : "a" (*p));
    }
    __asm__ volatile ("outb %b0, $0xe9" : : "a" ('\n'));
}

/* Draw to a real window, then sample the client pixels. */
static void desktop(void)
{
    HDC dc = GetDC(window);
    HDC src = CreateCompatibleDC(dc);
    HBITMAP bmp = CreateCompatibleBitmap(dc, 320, 200);
    HGDIOBJ prev = SelectObject(src, bmp);
    RECT rect = {0, 0, 320, 200};
    HBRUSH brush = CreateSolidBrush(RGB(53, 133, 219));
    report("desktop %dx%dx%d", GetSystemMetrics(SM_CXSCREEN),
           GetSystemMetrics(SM_CYSCREEN), GetDeviceCaps(dc, BITSPIXEL));
    for (int i = 0; i < 3; ++i) {
        DWORD begin = GetTickCount();
        BOOL ok = TRUE;
        for (int n = 0; n < 128; ++n) {
            ok &= !!FillRect(src, &rect, (n & 1) ? brush : GetStockObject(BLACK_BRUSH));
            ok &= !!BitBlt(dc, 0, 0, 320, 200, src, 0, 0, SRCCOPY);
        }
        COLORREF pixel = GetPixel(dc, 40, 40);
        report("gdi ok=%d pixel=%08lx ms=%lu", ok, pixel, GetTickCount() - begin);
    }
    /* An asymmetric inset catches swapped axes and stale solid fills. */
    RECT inset = {100, 30, 300, 170};
    BOOL copied = FillRect(src, &inset, GetStockObject(BLACK_BRUSH)) &&
                  BitBlt(dc, 0, 0, 320, 200, src, 0, 0, SRCCOPY);
    report("gdi_inset ok=%d pixels=%08lx,%08lx,%08lx,%08lx", copied,
           GetPixel(dc, 99, 31), GetPixel(dc, 100, 31),
           GetPixel(dc, 299, 169), GetPixel(dc, 299, 170));
    SelectObject(src, prev);
    DeleteObject(brush);
    DeleteObject(bmp);
    DeleteDC(src);
    ReleaseDC(window, dc);
}

static void system_gl(void)
{
    HDC dc = GetDC(window);
    PIXELFORMATDESCRIPTOR pfd = { .nSize = sizeof(pfd), .nVersion = 1,
        .dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
        .iPixelType = PFD_TYPE_RGBA, .cColorBits = 16 };
    int fmt = ChoosePixelFormat(dc, &pfd);
    HGLRC gl = NULL;
    if (fmt && SetPixelFormat(dc, fmt, &pfd)) {
        gl = wglCreateContext(dc);
    }
    if (gl && wglMakeCurrent(dc, gl)) {
        GLubyte pixel[4] = {0};
        report("gl_context vendor=%.256s renderer=%.256s", glGetString(GL_VENDOR), glGetString(GL_RENDERER));
        glClearColor(0, 1, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        glReadBuffer(GL_BACK);
        glReadPixels(20, 20, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
        report("system_gl vendor=%.256s renderer=%.256s rgb=%d,%d,%d error=%x",
               glGetString(GL_VENDOR), glGetString(GL_RENDERER),
               pixel[0], pixel[1], pixel[2], glGetError());
        wglMakeCurrent(NULL, NULL);
    } else {
        report("system_gl unavailable");
    }
    if (gl) wglDeleteContext(gl);
    ReleaseDC(window, dc);
}

#define CHECK(op) do { HRESULT hr_ = (op); if (FAILED(hr_)) { \
    report("failed %s hr=%08lx", #op, hr_); goto done; } } while (0)

static void copies(IDirectDraw7 *dd)
{
    IDirectDrawSurface7 *src = NULL, *primary = NULL;
    DDSURFACEDESC2 desc = { .dwSize = sizeof(desc), .dwFlags = DDSD_CAPS };
    DDBLTFX fill = { .dwSize = sizeof(fill) };
    RECT area = {80, 80, 400, 280};

    desc.ddsCaps.dwCaps = DDSCAPS_PRIMARYSURFACE;
    CHECK(IDirectDraw7_CreateSurface(dd, &desc, &primary, NULL));
    desc.dwFlags |= DDSD_WIDTH | DDSD_HEIGHT;
    desc.dwWidth = 320;
    desc.dwHeight = 200;
    desc.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN | DDSCAPS_VIDEOMEMORY;
    HRESULT hr = IDirectDraw7_CreateSurface(dd, &desc, &src, NULL);
    report("video_surface hr=%08lx", hr);
    if (FAILED(hr)) {
        desc.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN | DDSCAPS_SYSTEMMEMORY;
        CHECK(IDirectDraw7_CreateSurface(dd, &desc, &src, NULL));
    }
    CHECK(IDirectDrawSurface7_GetSurfaceDesc(src, &desc));
    report("offscreen caps=%08lx bpp=%lu", desc.ddsCaps.dwCaps,
           desc.ddpfPixelFormat.dwRGBBitCount);
    for (int i = 0; i < 3; ++i) {
        DWORD begin = GetTickCount();
        for (int n = 0; n < 128; ++n) {
            fill.dwFillColor = (n & 1) ? desc.ddpfPixelFormat.dwGBitMask : 0;
            CHECK(IDirectDrawSurface7_Blt(src, NULL, NULL, NULL,
                                          DDBLT_WAIT | DDBLT_COLORFILL, &fill));
            CHECK(IDirectDrawSurface7_Blt(primary, &area, src, NULL, DDBLT_WAIT, NULL));
        }
        HDC dc;
        CHECK(IDirectDrawSurface7_GetDC(primary, &dc));
        COLORREF pixel = GetPixel(dc, 120, 120);
        CHECK(IDirectDrawSurface7_ReleaseDC(primary, dc));
        report("ddraw pixel=%08lx ms=%lu", pixel, GetTickCount() - begin);
    }
    RECT inset = {100, 30, 300, 170};
    fill.dwFillColor = desc.ddpfPixelFormat.dwRBitMask;
    CHECK(IDirectDrawSurface7_Blt(src, &inset, NULL, NULL, DDBLT_WAIT | DDBLT_COLORFILL, &fill));
    CHECK(IDirectDrawSurface7_Blt(primary, &area, src, NULL, DDBLT_WAIT, NULL));
    HDC dc;
    CHECK(IDirectDrawSurface7_GetDC(primary, &dc));
    report("ddraw_inset pixels=%08lx,%08lx,%08lx,%08lx",
           GetPixel(dc, 179, 111), GetPixel(dc, 180, 111),
           GetPixel(dc, 379, 249), GetPixel(dc, 379, 250));
    CHECK(IDirectDrawSurface7_ReleaseDC(primary, dc));
done:
    if (src) IDirectDrawSurface7_Release(src);
    if (primary) IDirectDrawSurface7_Release(primary);
}

static HRESULT CALLBACK list3d(char *desc, char *name, D3DDEVICEDESC7 *dev, void *ctx)
{
    BOOL hw = !!(dev->dwDevCaps & D3DDEVCAPS_HWRASTERIZATION);
    report("d3d name=%.256s description=%.256s hw=%d", name, desc, hw);
    const BYTE *a = (const BYTE *)&dev->deviceGUID;
    const BYTE *b = (const BYTE *)&IID_IDirect3DHALDevice;
    BOOL same = TRUE;
    for (unsigned i = 0; i < sizeof(GUID); ++i) same &= a[i] == b[i];
    if (same) {
        *(BOOL *)ctx = TRUE;
    }
    return D3DENUMRET_OK;
}

/* Leave each frame up for QMP. This uses the guest Direct3D HAL directly. */
static void triangle(IDirectDraw7 *dd, IDirect3D7 *d3d)
{
    IDirectDrawSurface7 *front = NULL, *back = NULL;
    IDirect3DDevice7 *dev = NULL;
    DDSURFACEDESC2 desc = { .dwSize = sizeof(desc),
        .dwFlags = DDSD_CAPS | DDSD_BACKBUFFERCOUNT, .dwBackBufferCount = 1 };
    DDSCAPS2 caps = { .dwCaps = DDSCAPS_BACKBUFFER };
    D3DVIEWPORT7 view = {0, 0, 640, 480, 0.0f, 1.0f};
    struct vertex { float x, y, z, rhw; DWORD color; };
    struct vertex verts[] = {
        { 80, 400, 0.5f, 1, 0xffff0000 },
        { 320, 80, 0.5f, 1, 0xffff0000 },
        { 560, 400, 0.5f, 1, 0xffff0000 },
    };
    report("d3d_begin");
    CHECK(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_EXCLUSIVE | DDSCL_FULLSCREEN));
    CHECK(IDirectDraw7_SetDisplayMode(dd, 640, 480, 16, 0, 0));
    report("d3d_mode");
    desc.ddsCaps.dwCaps = DDSCAPS_PRIMARYSURFACE | DDSCAPS_FLIP | DDSCAPS_COMPLEX |
                          DDSCAPS_3DDEVICE | DDSCAPS_VIDEOMEMORY;
    CHECK(IDirectDraw7_CreateSurface(dd, &desc, &front, NULL));
    CHECK(IDirectDrawSurface7_GetAttachedSurface(front, &caps, &back));
    CHECK(IDirect3D7_CreateDevice(d3d, &IID_IDirect3DHALDevice, back, &dev));
    report("d3d_device");
    CHECK(IDirect3DDevice7_SetViewport(dev, &view));
    CHECK(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_CULLMODE, D3DCULL_NONE));
    CHECK(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_ZENABLE, FALSE));
    for (int frame = 0; frame < 2; ++frame) {
        if (frame) {
            for (int i = 0; i < 3; ++i) verts[i].color = 0xff00ff00;
        }
        CHECK(IDirect3DDevice7_Clear(dev, 0, NULL, D3DCLEAR_TARGET, 0xff0000ff, 1.0f, 0));
        CHECK(IDirect3DDevice7_BeginScene(dev));
        CHECK(IDirect3DDevice7_DrawPrimitive(dev, D3DPT_TRIANGLELIST,
              D3DFVF_XYZRHW | D3DFVF_DIFFUSE, verts, 3, 0));
        CHECK(IDirect3DDevice7_EndScene(dev));
        CHECK(IDirectDrawSurface7_Flip(front, NULL, DDFLIP_WAIT));
        report("frame %d", frame);
        Sleep(1800);
    }
done:
    if (dev) IDirect3DDevice7_Release(dev);
    if (back) IDirectDrawSurface7_Release(back);
    if (front) IDirectDrawSurface7_Release(front);
    IDirectDraw7_RestoreDisplayMode(dd);
    IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_NORMAL);
    report("d3d_end");
}

static BOOL CALLBACK adapter(GUID *id, char *desc, char *name, void *ctx, HMONITOR mon)
{
    IDirectDraw7 *dd = NULL;
    IDirect3D7 *d3d = NULL;
    DDCAPS hal = { .dwSize = sizeof(hal) }, hel = { .dwSize = sizeof(hel) };
    DDDEVICEIDENTIFIER2 ident = {0};
    BOOL found = FALSE;
    (void)ctx;
    (void)mon;
    report("adapter primary=%d name=%.256s description=%.256s", id == NULL, name, desc);
    CHECK(DirectDrawCreateEx(id, (void **)&dd, &IID_IDirectDraw7, NULL));
    if (SUCCEEDED(IDirectDraw7_GetDeviceIdentifier(dd, &ident, 0))) {
        report("driver %.256s %.256s pci=%04lx:%04lx", ident.szDriver, ident.szDescription,
               ident.dwVendorId, ident.dwDeviceId);
    }
    CHECK(IDirectDraw7_GetCaps(dd, &hal, &hel));
    report("hal=%08lx hel=%08lx hal_blt=%d hal_3d=%d video=%lu", hal.dwCaps,
           hel.dwCaps, !!(hal.dwCaps & DDCAPS_BLT), !!(hal.dwCaps & DDCAPS_3D),
           hal.dwVidMemTotal);
    if (!id) {
        CHECK(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_NORMAL));
        copies(dd);
    }
    CHECK(IDirectDraw7_QueryInterface(dd, &IID_IDirect3D7, (void **)&d3d));
    CHECK(IDirect3D7_EnumDevices(d3d, list3d, &found));
    report("d3d_hal=%d", found);
#ifdef TEST_RADEON
    if (found && !id && ident.dwVendorId == 0x1002) {
#else
    if (found && id && ident.dwVendorId == 0x121a && ident.dwDeviceId == 2) {
#endif
        triangle(dd, d3d);
    }
done:
    if (d3d) IDirect3D7_Release(d3d);
    if (dd) IDirectDraw7_Release(dd);
    return DDENUMRET_OK;
}

void start(void)
{
    report("begin");
    Sleep(15000);
    window = CreateWindowExA(WS_EX_TOPMOST, "STATIC", "RB graphics",
                             WS_POPUP | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN, 80, 80, 320, 200,
                             NULL, NULL, GetModuleHandleA(NULL), NULL);
    if (!window) ExitProcess(1);
    UpdateWindow(window);
    desktop();
#ifndef GL_LAST
    system_gl();
#endif
    HRESULT hr = DirectDrawEnumerateExA(adapter, NULL,
                    DDENUM_ATTACHEDSECONDARYDEVICES | DDENUM_NONDISPLAYDEVICES);
    report("enumeration hr=%08lx", hr);
#ifdef GL_LAST
    system_gl();
#endif
    DestroyWindow(window);
    report("end");
    ExitProcess(FAILED(hr));
}
