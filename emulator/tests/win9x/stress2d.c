/* Win9x GDI and DirectDraw stress, verified from the outer display. */
#include "stress.h"

static void patterns(HDC dc)
{
    /* Asymmetric rows distinguish a reflected brush from a shifted origin. */
    static const WORD rows[] = {0x81, 0x40, 0x12, 0x3f, 0x55, 0x28, 0xf1, 0x80};
    HBITMAP image = CreateBitmap(8, 8, 1, 1, rows);
    EXPECT(image);
    HBRUSH brush = CreatePatternBrush(image);
    EXPECT(brush);
    SetBkMode(dc, OPAQUE);
    SetTextColor(dc, RGB(18, 52, 86));
    SetBkColor(dc, RGB(179, 45, 107));
    HGDIOBJ old = SelectObject(dc, brush);
    EXPECT(old);
    EXPECT(PatBlt(dc, 0, 0, WIDTH, HEIGHT, PATCOPY));
    EXPECT(PatBlt(dc, 7, 8, 157, 125, PATINVERT));
    ready("gdi-pattern");
    SelectObject(dc, old);
    DeleteObject(brush);
    DeleteObject(image);

    EXPECT(PatBlt(dc, 0, 0, WIDTH, HEIGHT, WHITENESS));
    RECT focus = {9, 27, 196, 166};
    EXPECT(DrawFocusRect(dc, &focus));
    HPEN pen = CreatePen(PS_SOLID, 1, RGB(0, 0, 211));
    EXPECT(pen);
    old = SelectObject(dc, pen);
    EXPECT(old);
    POINT path[] = {{3, 4}, {211, 4}, {211, 190}, {8, 190}, {8, 177}};
    EXPECT(Polyline(dc, path, 5));
    EXPECT(MoveToEx(dc, 208, 169, NULL));
    EXPECT(LineTo(dc, 11, 169));
    /* All octants, including exactly half a pixel on the minor axis. */
    for (int i = 0; i < 64; i++) {
        int x = 224 + 12 * (i % 8), y = 15 + 24 * (i / 8);
        int dx = (1 + i % 4) * (i & 16 ? -1 : 1);
        int dy = (1 + i / 4 % 4) * (i & 32 ? -1 : 1);
        EXPECT(MoveToEx(dc, x, y, NULL));
        EXPECT(LineTo(dc, x + dx, y + dy));
    }
    ready("gdi-edges");
    SelectObject(dc, old);
    DeleteObject(pen);
}

static void stretch(HDC dc)
{
    /* A compatible bitmap lets the Win9x driver use textured rectangles.
     * Keep the tile boundaries integral at both scales. */
    HDC src = CreateCompatibleDC(dc);
    HBITMAP image = CreateCompatibleBitmap(dc, 128, 80);
    EXPECT(src && image);
    HGDIOBJ old = SelectObject(src, image);
    EXPECT(old);
    for (int y = 0; y < 4; y++) {
        for (int x = 0; x < 8; x++) {
            RECT tile = {16 * x, 20 * y, 16 * (x + 1), 20 * (y + 1)};
            HBRUSH brush = CreateSolidBrush(RGB(30 * x, 62 * y, 7 * (8 * y + x)));
            EXPECT(brush && FillRect(src, &tile, brush));
            DeleteObject(brush);
        }
    }
    EXPECT(PatBlt(dc, 0, 0, WIDTH, HEIGHT, WHITENESS));
    EXPECT(SetStretchBltMode(dc, COLORONCOLOR));
    EXPECT(StretchBlt(dc, 81, 13, 64, 40, src, 0, 0, 128, 80, SRCCOPY));
    EXPECT(StretchBlt(dc, 73, 65, 192, 120, src, 0, 0, 128, 80, SRCCOPY));
    EXPECT(IntersectClipRect(dc, 159, 19, 207, 50) != ERROR);
    EXPECT(StretchBlt(dc, 153, 13, 64, 40, src, 0, 0, 128, 80, SRCCOPY));
    SelectClipRgn(dc, NULL);
    ready("gdi-stretch");
    SelectObject(src, old);
    DeleteObject(image);
    DeleteDC(src);
}

static void gdi(void)
{
    HDC dc = GetDC(window);
    EXPECT(dc);
    EXPECT(PatBlt(dc, 0, 0, WIDTH, HEIGHT, BLACKNESS));
    seed = 1;
    for (int n = 0; n < 1024; n++) {
        RECT r = rectangle();
        HBRUSH brush = CreateSolidBrush(sample(0x1000000));
        EXPECT(brush && FillRect(dc, &r, brush));
        DeleteObject(brush);
    }
    ready("gdi-fill");
    for (int n = 0; n < 512; n++) {
        int x = 8 + sample(WIDTH - 80);
        int y = 8 + sample(HEIGHT - 48);
        int dx = (int)sample(17) - 8;
        int dy = (int)sample(17) - 8;
        EXPECT(BitBlt(dc, x + dx, y + dy, 64, 32, dc, x, y, SRCCOPY));
    }
    ready("gdi-scroll");
    EXPECT(IntersectClipRect(dc, 11, 7, 301, 165) != ERROR);
    for (int n = 0; n < 256; n++) {
        RECT r = rectangle();
        EXPECT(PatBlt(dc, r.left, r.top, r.right - r.left, r.bottom - r.top, DSTINVERT));
    }
    ready("gdi-clip");
    SelectClipRgn(dc, NULL);
    EXPECT(PatBlt(dc, 0, 0, WIDTH, HEIGHT, WHITENESS));
    EXPECT(SelectObject(dc, GetStockObject(SYSTEM_FONT)));
    SetBkMode(dc, TRANSPARENT);
    for (int row = 0; row < 10; row++) {
        char text[40];
        int length = wsprintfA(text, "AaZz %02d Windows 95/98 0123456789", row);
        SetTextColor(dc, RGB(row * 19, row * 11, 128));
        EXPECT(TextOutA(dc, 4, row * 19 + 2, text, length));
    }
    ready("gdi-text");

    /* Bottom-up, 8-bit DIB with a non-monotonic palette. */
    static struct {
        BITMAPINFOHEADER header;
        RGBQUAD colors[256];
    } dib;
    static BYTE indices[HEIGHT][WIDTH];
    dib.header.biSize = sizeof(dib.header);
    dib.header.biWidth = WIDTH;
    dib.header.biHeight = HEIGHT;
    dib.header.biPlanes = 1;
    dib.header.biBitCount = 8;
    dib.header.biCompression = BI_RGB;
    dib.header.biClrUsed = 256;
    for (int i = 0; i < 256; i++) {
        dib.colors[i].rgbRed = i;
        dib.colors[i].rgbGreen = i ^ 0xaa;
        dib.colors[i].rgbBlue = 255 - i;
    }
    for (int y = 0; y < HEIGHT; y++) {
        for (int x = 0; x < WIDTH; x++) indices[y][x] = (BYTE)(x + 7 * y);
    }
    EXPECT(SetDIBitsToDevice(dc, 0, 0, WIDTH, HEIGHT, 0, 0, 0, HEIGHT, indices,
                             (BITMAPINFO *)&dib, DIB_RGB_COLORS) == HEIGHT);
    ready("gdi-indexed");
    patterns(dc);
    stretch(dc);
    ReleaseDC(window, dc);
}

static IDirectDrawSurface7 *surface(IDirectDraw7 *dd, DWORD flags)
{
    IDirectDrawSurface7 *result;
    DDSURFACEDESC2 d = { .dwSize = sizeof(d), .dwFlags = DDSD_CAPS };
    d.ddsCaps.dwCaps = flags;
    if (flags & DDSCAPS_OFFSCREENPLAIN) {
        d.dwFlags |= DDSD_WIDTH | DDSD_HEIGHT;
        d.dwWidth = WIDTH;
        d.dwHeight = HEIGHT;
    }
    DX(IDirectDraw7_CreateSurface(dd, &d, &result, NULL));
    return result;
}

static void fill(IDirectDrawSurface7 *s, RECT *r, DWORD rgb)
{
    DDBLTFX fx = { .dwSize = sizeof(fx), .dwFillColor = rgb };
    DX(IDirectDrawSurface7_Blt(s, r, NULL, NULL, DDBLT_COLORFILL | DDBLT_WAIT, &fx));
}

static void directdraw(void)
{
    IDirectDraw7 *dd;
    DDDEVICEIDENTIFIER2 id = {0};
    RECT dest = { LEFT, TOP, LEFT + WIDTH, TOP + HEIGHT };
    DX(DirectDrawCreateEx(NULL, (void **)&dd, &IID_IDirectDraw7, NULL));
    DX(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_NORMAL));
    DX(IDirectDraw7_GetDeviceIdentifier(dd, &id, 0));
    line("primary %04lx:%04lx", id.dwVendorId, id.dwDeviceId);
    IDirectDrawSurface7 *screen = surface(dd, DDSCAPS_PRIMARYSURFACE);
    IDirectDrawSurface7 *a = surface(dd, DDSCAPS_OFFSCREENPLAIN | DDSCAPS_VIDEOMEMORY);
    IDirectDrawSurface7 *b = surface(dd, DDSCAPS_OFFSCREENPLAIN | DDSCAPS_VIDEOMEMORY);
    fill(a, NULL, 0);
    fill(b, NULL, 0x123456);
    seed = 2;
    for (int n = 0; n < 768; n++) {
        RECT r = rectangle();
        fill(a, &r, sample(0x1000000));
    }
    DX(IDirectDrawSurface7_Blt(screen, &dest, a, NULL, DDBLT_WAIT, NULL));
    ready("dd-fill");
    for (int n = 0; n < 512; n++) {
        RECT r = rectangle();
        LONG w = r.right - r.left, h = r.bottom - r.top;
        LONG x = sample(WIDTH - w + 1);
        LONG y = sample(HEIGHT - h + 1);
        RECT to = { x, y, x + w, y + h };
        DX(IDirectDrawSurface7_Blt(b, &to, a, &r, DDBLT_WAIT, NULL));
    }
    DX(IDirectDrawSurface7_Blt(screen, &dest, b, NULL, DDBLT_WAIT, NULL));
    ready("dd-copy");
    for (int n = 0; n < 96; n++) {
        RECT r = rectangle();
        fill(a, &r, 0);
    }
    DDCOLORKEY key = {0, 0};
    DX(IDirectDrawSurface7_SetColorKey(a, DDCKEY_SRCBLT, &key));
    DX(IDirectDrawSurface7_Blt(b, NULL, a, NULL, DDBLT_WAIT | DDBLT_KEYSRC, NULL));
    DX(IDirectDrawSurface7_Blt(screen, &dest, b, NULL, DDBLT_WAIT, NULL));
    ready("dd-key");
    fill(b, NULL, 0xf4b809);
    RECT bar = {13, 7, 309, 42};
    fill(a, &bar, 0x452381);
    key.dwColorSpaceLowValue = key.dwColorSpaceHighValue = 0x452381;
    DX(IDirectDrawSurface7_SetColorKey(a, DDCKEY_SRCBLT, &key));
    DX(IDirectDrawSurface7_Blt(b, NULL, a, NULL, DDBLT_WAIT | DDBLT_KEYSRC, NULL));
    DX(IDirectDrawSurface7_Blt(screen, &dest, b, NULL, DDBLT_WAIT, NULL));
    ready("dd-color-key");
    IDirectDrawSurface7_Release(b);
    IDirectDrawSurface7_Release(a);
    IDirectDrawSurface7_Release(screen);
    IDirectDraw7_Release(dd);
}

void start(void)
{
    open_test("stress2d");
    gdi();
    directdraw();
    finish();
}
