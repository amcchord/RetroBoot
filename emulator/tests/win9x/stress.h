/* Freestanding Win9x graphics tests. Output goes to QEMU debugcon. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define DIRECTDRAW_VERSION 0x0700
#define DIRECT3D_VERSION 0x0700
#include <windows.h>
#include <d3d.h>

#define WIDTH 320
#define HEIGHT 200
#define LEFT 80
#define TOP 80

static HWND window;
static DWORD seed;

static void line(const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    wvsprintfA(buf, fmt, ap);
    va_end(ap);
    for (const char *p = buf; *p; ++p) {
        __asm__ volatile ("outb %b0, $0xe9" : : "a" (*p));
    }
    __asm__ volatile ("outb %b0, $0xe9" : : "a" ('\n'));
}

#define EXPECT(x) do { if (!(x)) { line("failed line %d", __LINE__); ExitProcess(1); } } while (0)
#define DX(x) do { HRESULT hr_ = (x); if (FAILED(hr_)) { \
    line("failed line %d hr=%08lx", __LINE__, hr_); ExitProcess(1); } } while (0)

static inline void ready(const char *name)
{
    line("view %s", name);
    Sleep(1400);
}

/* Replayed independently by the host. Avoid undefined evaluation order. */
static DWORD sample(DWORD limit)
{
    seed ^= seed << 13;
    seed ^= seed >> 17;
    seed ^= seed << 5;
    return seed % limit;
}

static inline RECT rectangle(void)
{
    RECT r;
    r.left = sample(WIDTH);
    r.top = sample(HEIGHT);
    r.right = r.left + 1 + sample(min(80, WIDTH - r.left));
    r.bottom = r.top + 1 + sample(min(48, HEIGHT - r.top));
    return r;
}

static inline void open_test(const char *name)
{
    line("begin %s", name);
    Sleep(7500);
    window = CreateWindowExA(WS_EX_TOPMOST, "STATIC", "RetroBoot",
                             WS_POPUP | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN,
                             LEFT, TOP, WIDTH, HEIGHT, NULL, NULL, GetModuleHandleA(NULL), NULL);
    EXPECT(window);
    UpdateWindow(window);
    HDC dc = GetDC(window);
    EXPECT(dc && GetDeviceCaps(dc, BITSPIXEL) == 32);
    ReleaseDC(window, dc);
}

static inline void finish(void)
{
    DestroyWindow(window);
    line("end");
    ExitProcess(0);
}
