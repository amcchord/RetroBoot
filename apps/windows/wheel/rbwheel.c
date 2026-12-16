/*
 * RetroBoot wheel support for Windows 3.11 (Open Watcom) and 95/98 (MinGW).
 * Poll only while Windows is scheduling this task. No keyboard events,
 * focus changes, system hooks, or modifications to installed mouse drivers.
 */
#include <windows.h>

#define WHEEL_PORT 0x5320
#define WHEEL_ID   0x5752
#define MAX_BATCH  16
#define LINES      3

#ifdef _WIN32
static unsigned short read_port(unsigned short port)
{
    unsigned short value;
    __asm__ volatile ("inw %1,%0" : "=a"(value) : "d"(port));
    return value;
}

static void claim(void)
{
    __asm__ volatile ("outw %0,%1" : : "a"((unsigned short)WHEEL_ID),
                      "d"((unsigned short)WHEEL_PORT));
}
#else
#include <conio.h>
#define read_port(p) inpw(p)
#define claim() outpw(WHEEL_PORT, WHEEL_ID)
#define GetForegroundWindow GetActiveWindow
#endif

static HWND target(POINT *point)
{
    HWND window, active;

    if ((GetAsyncKeyState(VK_LBUTTON) | GetAsyncKeyState(VK_MBUTTON) |
         GetAsyncKeyState(VK_RBUTTON) | GetAsyncKeyState(VK_CONTROL) |
         GetAsyncKeyState(VK_SHIFT) | GetAsyncKeyState(VK_MENU)) & 0x8000)
        return 0;
    GetCursorPos(point);
    window = WindowFromPoint(*point);
    active = GetForegroundWindow();
    if (!window || !active || !IsWindowEnabled(window) ||
        (window != active && !IsChild(active, window)))
        return 0;
    return window;
}

/* Win16's small posted-message queue can lose most of a five-notch burst.
 * Deliver synchronously on its cooperative desktop. Keep Win32 asynchronous
 * so a hung window cannot block the helper. */
#ifdef _WIN32
#define deliver PostMessage
#else
static void deliver(HWND window, UINT message, WPARAM direction, LPARAM bar)
{
    /* At high resolutions a synchronous redraw can outlast the lease
     * for an entire batch. Renew before each scroll line. */
    claim();
    SendMessage(window, message, direction, bar);
}
#endif

static void scroll(HWND window, POINT point, int step)
{
    HWND current = window;
    LONG style;
    UINT message;
    int i;

    /* Use the nearest scrollable control. File Manager and List view
     * arrange files in columns with only a horizontal scroll bar. */
    while (current) {
        style = GetWindowLong(current, GWL_STYLE);
        if (style & (WS_VSCROLL | WS_HSCROLL)) {
            message = (style & WS_VSCROLL) ? WM_VSCROLL : WM_HSCROLL;
            /* One column at a time for multi-column file lists. */
            for (i = 0; i < (message == WM_HSCROLL ? 1 : LINES); i++)
                deliver(current, message, step > 0 ? SB_LINEDOWN : SB_LINEUP, 0);
            return;
        }
        if (!(style & WS_CHILD))
            break;
        current = GetParent(current);
    }
#ifdef _WIN32
    /* Custom controls with no standard scroll bar can handle a native
     * wheel message. Never follow a wheel message with a scroll fallback. */
    PostMessage(window, WM_MOUSEWHEEL, MAKEWPARAM(0, -step * WHEEL_DELTA),
                MAKELPARAM(point.x, point.y));
#else
    /* Write puts two separate ScrollBar controls beside its document.
     * Win16 passes the control handle in the high word of lParam. */
    {
        char name[32];
        HWND bar, frame;
        if (!GetClassName(window, name, sizeof(name)) || lstrcmpi(name, "MSWRITE_DOC"))
            return;
        frame = GetParent(window);
        if (!frame || frame != GetActiveWindow())
            return;
        for (bar = GetWindow(frame, GW_CHILD); bar; bar = GetWindow(bar, GW_HWNDNEXT)) {
            if ((GetWindowLong(bar, GWL_STYLE) & SBS_VERT) &&
                GetClassName(bar, name, sizeof(name)) && !lstrcmpi(name, "ScrollBar") &&
                IsWindowVisible(bar) && IsWindowEnabled(bar)) {
                for (i = 0; i < LINES; i++)
                    deliver(frame, WM_VSCROLL, step > 0 ? SB_LINEDOWN : SB_LINEUP, MAKELONG(0, bar));
                return;
            }
        }
    }
#endif
}

static void poll_wheel(void)
{
    POINT point;
    HWND window;
    int i, step;

    claim();
    for (i = 0; i < MAX_BATCH; i++) {
        step = (short)read_port(WHEEL_PORT + 2);
        if (step != 1 && step != -1)
            break;
        window = target(&point);
        if (window)
            scroll(window, point, step);
    }
}

#ifdef _WIN32
/* The MinGW CRT can require CMOV, which a Windows 95 Pentium lacks. */
static int run(void)
#else
int PASCAL WinMain(HINSTANCE instance, HINSTANCE previous, LPSTR args, int show)
#endif
{
    MSG message;
    UINT timer;
#ifdef _WIN32
    HANDLE singleton = CreateMutex(NULL, FALSE, "RetroBootWheel");
    if (!singleton || GetLastError() == ERROR_ALREADY_EXISTS)
        return 0;
#else
    if (previous)
        return 0;
#endif

    if (read_port(WHEEL_PORT) != WHEEL_ID)
        return 1;
    timer = SetTimer(0, 0, 25, NULL);
    if (!timer)
        return 1;
    while (GetMessage(&message, 0, 0, 0) > 0) {
        if (message.message == WM_TIMER && message.wParam == timer)
            poll_wheel();
        else
            DispatchMessage(&message);
    }
    KillTimer(0, timer);
    return 0;
}

#ifdef _WIN32
void start(void)
{
    ExitProcess(run());
}
#endif
