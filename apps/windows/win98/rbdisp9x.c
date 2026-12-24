/*
 * RetroBoot Windows 9x Dynamic Display Helper (RBDISP9X.EXE)
 * MIT License - clean-room implementation.
 *
 * Trayless background Win32 GUI helper that polls QEMU's rb-display ISA device
 * (ports 0x5310..0x531F) every 400 ms and updates the Windows 95/98 desktop
 * resolution via ChangeDisplaySettingsA when the host requests a resize.
 * Skips resizing while Voodoo2 3D acceleration is active (flags & 2) or while
 * a foreground fullscreen DirectDraw or MS-DOS application is active.
 */

#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <windows.h>
#include <winnetwk.h>
#include <stddef.h>

#define RB_DISPLAY_BASE   0x5310
#define RB_PORT_MAGIC     (RB_DISPLAY_BASE + 0x00) /* RO: 0x5242 ("RB") */
#define RB_PORT_SERIAL    (RB_DISPLAY_BASE + 0x02) /* RO: monotonic serial */
#define RB_PORT_WIDTH     (RB_DISPLAY_BASE + 0x04) /* RO: target width */
#define RB_PORT_HEIGHT    (RB_DISPLAY_BASE + 0x06) /* RO: target height */
#define RB_PORT_ACK       (RB_DISPLAY_BASE + 0x08) /* RW: guest ack_serial */
#define RB_PORT_FLAGS     (RB_DISPLAY_BASE + 0x0A) /* RO: bit0=pending, bit1=voodoo2_active */

#define RB_PORT_VGA_RETURNS (RB_DISPLAY_BASE + 0x0C) /* RO: Radeon VGA returns */

#define RB_DISPLAY_MAGIC  0x5242u
#define RB_FLAG_PENDING   0x0001u
#define RB_FLAG_VOODOO2   0x0002u

/* OSR2 rejects CDS_GLOBAL with DISP_CHANGE_BADFLAGS. Its LMHOSTS file
 * preloads the numeric SMB address instead of the Windows 98 RBSHARE name. */
#ifdef RB_WINDOWS95
#define RB_MODE_FLAGS     CDS_UPDATEREGISTRY
#define RB_SHARE          "\\\\10.0.2.4\\RETROBOOT"
#else
#define RB_MODE_FLAGS     (CDS_UPDATEREGISTRY | CDS_GLOBAL)
#define RB_SHARE          "\\\\RBSHARE\\RETROBOOT"
#endif

#define POLL_TIMER_ID     1
#define POLL_INTERVAL_MS  400

static UINT16 g_last_ack = 0;

static __inline unsigned short io_inw(unsigned short port) {
    unsigned short val;
    __asm__ __volatile__("inw %1, %0" : "=a"(val) : "Nd"(port));
    return val;
}

static __inline void io_outw(unsigned short port, unsigned short val) {
    __asm__ __volatile__("outw %0, %1" : : "a"(val), "Nd"(port));
}

static BOOL is_fullscreen_app_active(void) {
    HWND fg = GetForegroundWindow();
    char cls[64];
    RECT rc;
    LONG style;
    int sw, sh;

    if (!fg || IsIconic(fg)) {
        return FALSE;
    }

    cls[0] = '\0';
    GetClassNameA(fg, cls, sizeof(cls));
    if (lstrcmpiA(cls, "Progman") == 0 ||
        lstrcmpiA(cls, "Shell_TrayWnd") == 0 ||
        lstrcmpiA(cls, "WorkerW") == 0) {
        return FALSE;
    }

    style = GetWindowLongA(fg, GWL_STYLE);
    if (lstrcmpiA(cls, "tty") == 0) {
        /* Fullscreen MS-DOS VM drops WS_CAPTION or covers the entire screen. */
        if ((style & WS_CAPTION) != WS_CAPTION) {
            return TRUE;
        }
    }

    if (!GetWindowRect(fg, &rc)) {
        return FALSE;
    }
    sw = GetSystemMetrics(SM_CXSCREEN);
    sh = GetSystemMetrics(SM_CYSCREEN);
    if (sw <= 0 || sh <= 0) {
        return FALSE;
    }

    if ((style & WS_CAPTION) != WS_CAPTION &&
        rc.left <= 0 && rc.top <= 0 && rc.right >= sw && rc.bottom >= sh) {
        return TRUE;
    }

    return FALSE;
}

static BOOL probe_smb_port(unsigned short port_host) {
    SOCKET s;
    struct sockaddr_in sa;
    u_long nonblock = 1;
    fd_set wfds, efds;
    struct timeval tv;
    int err = -1;
    int errlen = (int)sizeof(err);
    int rc;

    s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s == INVALID_SOCKET) {
        return FALSE;
    }
    ioctlsocket(s, FIONBIO, &nonblock);
    ZeroMemory(&sa, sizeof(sa));
    sa.sin_family = AF_INET;
    sa.sin_addr.s_addr = htonl(0x0a000204UL); /* 10.0.2.4 (RBSHARE) */
    sa.sin_port = htons(port_host);

    rc = connect(s, (const struct sockaddr *)&sa, (int)sizeof(sa));
    if (rc == 0) {
        closesocket(s);
        return TRUE;
    }
    if (WSAGetLastError() != WSAEWOULDBLOCK) {
        closesocket(s);
        return FALSE;
    }

    FD_ZERO(&wfds);
    FD_ZERO(&efds);
    FD_SET(s, &wfds);
    FD_SET(s, &efds);
    tv.tv_sec = 0;
    tv.tv_usec = 400000;
    if (select(0, NULL, &wfds, &efds, &tv) > 0 && FD_ISSET(s, &wfds)) {
        if (getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &errlen) == 0 && err == 0) {
            closesocket(s);
            return TRUE;
        }
    }
    closesocket(s);
    return FALSE;
}

static DWORD WINAPI connect_z_share_thread(LPVOID unused) {
    WSADATA wsa;
    BOOL reachable = FALSE;
    NETRESOURCEA nr;
    int attempt;

    (void)unused;
    if (GetDriveTypeA("Z:\\") != DRIVE_NO_ROOT_DIR) {
        return 0;
    }
    if (WSAStartup(MAKEWORD(1, 1), &wsa) == 0) {
        for (attempt = 0; attempt < 8 && !reachable; attempt++) {
            reachable = probe_smb_port(139) || probe_smb_port(445);
            if (!reachable && attempt < 7) {
                Sleep(1000);
            }
        }
        WSACleanup();
    }
    if (!reachable || GetDriveTypeA("Z:\\") != DRIVE_NO_ROOT_DIR) {
        return 0;
    }

    ZeroMemory(&nr, sizeof(nr));
    nr.dwType = RESOURCETYPE_DISK;
    nr.lpLocalName = "Z:";
    nr.lpRemoteName = RB_SHARE;
    WNetAddConnection2A(&nr, NULL, NULL, 0);
    return 0;
}

static BOOL apply_display_mode(DWORD target_w, DWORD target_h) {
    HDC hdc;
    int cur_w, cur_h, cur_bpp;
    DEVMODEA dm;
    LONG res;
#ifndef RB_RADEON
    DWORD idx;
    DEVMODEA best;
    BOOL have_best = FALSE;
    unsigned long best_area = 0;
#endif

    cur_w = GetSystemMetrics(SM_CXSCREEN);
    cur_h = GetSystemMetrics(SM_CYSCREEN);
    hdc = GetDC(NULL);
    cur_bpp = hdc ? GetDeviceCaps(hdc, BITSPIXEL) : 0;
    if (hdc) {
        ReleaseDC(NULL, hdc);
    }

    if ((DWORD)cur_w == target_w && (DWORD)cur_h == target_h && cur_bpp == 32) {
        return TRUE;
    }

    ZeroMemory(&dm, sizeof(dm));
    dm.dmSize = sizeof(dm);
    dm.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
    dm.dmPelsWidth = target_w;
    dm.dmPelsHeight = target_h;
    dm.dmBitsPerPel = 32;

#ifdef RB_RADEON
    /* Windows 98 needs a global registry update to reposition Explorer's
     * taskbar. OSR2 supports a temporary change. A pending restart cannot
     * acknowledge the requested live desktop on either version. */
#ifdef RB_WINDOWS95
    res = ChangeDisplaySettingsA(&dm, 0);
#else
    res = ChangeDisplaySettingsA(&dm, RB_MODE_FLAGS);
#endif
    if (res != DISP_CHANGE_SUCCESSFUL) {
        return FALSE;
    }
    hdc = GetDC(NULL);
    cur_bpp = hdc ? GetDeviceCaps(hdc, BITSPIXEL) : 0;
    if (hdc) {
        ReleaseDC(NULL, hdc);
    }
    return cur_bpp == 32 &&
           (DWORD)GetSystemMetrics(SM_CXSCREEN) == target_w &&
           (DWORD)GetSystemMetrics(SM_CYSCREEN) == target_h;
#else
    res = ChangeDisplaySettingsA(&dm, RB_MODE_FLAGS);
    if (res == DISP_CHANGE_SUCCESSFUL || res == DISP_CHANGE_RESTART) {
        return TRUE;
    }

    /* Fall back to the largest supported 32bpp mode <= target_w x target_h. */
    ZeroMemory(&best, sizeof(best));
    for (idx = 0;; idx++) {
        DEVMODEA cand;
        unsigned long area;
        ZeroMemory(&cand, sizeof(cand));
        cand.dmSize = sizeof(cand);
        if (!EnumDisplaySettingsA(NULL, idx, &cand)) {
            break;
        }
        if (cand.dmBitsPerPel != 32) {
            continue;
        }
        if (cand.dmPelsWidth > target_w || cand.dmPelsHeight > target_h) {
            continue;
        }
        area = (unsigned long)cand.dmPelsWidth * (unsigned long)cand.dmPelsHeight;
        if (!have_best || area > best_area ||
            (area == best_area && cand.dmPelsWidth > best.dmPelsWidth)) {
            best = cand;
            best_area = area;
            have_best = TRUE;
        }
    }

    if (!have_best) {
        return FALSE;
    }

    if ((DWORD)cur_w == best.dmPelsWidth &&
        (DWORD)cur_h == best.dmPelsHeight &&
        cur_bpp == 32) {
        return TRUE;
    }

    best.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
    res = ChangeDisplaySettingsA(&best, RB_MODE_FLAGS);
    return (res == DISP_CHANGE_SUCCESSFUL || res == DISP_CHANGE_RESTART);
#endif
}

#if defined(RB_RADEON) && !defined(RB_WINDOWS95)
/* Optional debugcon output for a disposable image. Never send window
 * names, user input or other desktop contents to the host. */
#ifdef RB_VGA_TRACE
static void trace_vga(const char *message) {
    for (; *message; message++) {
        __asm__ __volatile__("outb %b0, $0xe9" : : "a" (*message));
    }
    __asm__ __volatile__("outb %b0, $0xe9" : : "a" ('\n'));
}
#else
#define trace_vga(message) ((void)0)
#endif

/* RBDISP9X can be suspended while DOS owns VGA. Windows may return to
 * the original resolution with no invalid desktop region and a cleared
 * framebuffer. Ask windows to repaint once after the switch settles.
 * Leave display settings, focus and pending resize acknowledgements alone. */
static void repaint_after_vga(unsigned short flags) {
    static BOOL initialized, pending;
    static unsigned short previous;
    static DWORD changed;
    unsigned short current = io_inw(RB_PORT_VGA_RETURNS);
    DWORD now;

    if (!initialized) {
        previous = current;
        trace_vga("VGA ready");
        initialized = TRUE;
        return;
    }
    if (!pending && previous == current) {
        return;
    }
    now = GetTickCount();
    if (previous != current) {
        previous = current;
        changed = now;
        trace_vga("VGA return");
        pending = TRUE;
        return;
    }
    if (now - changed >= 10000) {
        trace_vga("VGA timeout");
        pending = FALSE;
        return;
    }
    if (now - changed < 2 * POLL_INTERVAL_MS) {
        return;
    }
    if ((flags & RB_FLAG_VOODOO2) || is_fullscreen_app_active()) {
        trace_vga("VGA fullscreen");
        return;
    }
    if (!FindWindowA("Shell_TrayWnd", NULL)) {
        trace_vga("VGA shell absent");
        return;
    }
    /* A failed invalidation queues no work. Retry on the next poll
     * while the same handoff is pending, up to the deadline above. */
    if (RedrawWindow(NULL, NULL, NULL,
                     RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN)) {
        trace_vga("VGA repaint requested");
        pending = FALSE;
    } else {
        trace_vga("VGA repaint failed");
    }
}
#endif

static void poll_rb_display(void) {
    unsigned short magic, serial, flags, target_w, target_h;

    magic = io_inw(RB_PORT_MAGIC);
    if (magic != RB_DISPLAY_MAGIC) {
        return;
    }

    serial = io_inw(RB_PORT_SERIAL);
    flags = io_inw(RB_PORT_FLAGS);
#if defined(RB_RADEON) && !defined(RB_WINDOWS95)
    repaint_after_vga(flags);
#endif
    if (serial == 0) {
        return;
    }
    if (serial == g_last_ack && (flags & RB_FLAG_PENDING) == 0) {
        return;
    }
    if (flags & RB_FLAG_VOODOO2) {
        return;
    }
    if (is_fullscreen_app_active()) {
        return;
    }

    target_w = io_inw(RB_PORT_WIDTH);
    target_h = io_inw(RB_PORT_HEIGHT);
    if (target_w < 640 || target_h < 480 || target_w > 4096 || target_h > 4096) {
        return;
    }

#ifdef RB_RADEON
    /* A rejected mode stays pending. Avoid retrying every 400 ms while
     * the guest is painting or the requested timing is unavailable. */
    static UINT16 last_serial;
    static DWORD last_attempt;
    DWORD now = GetTickCount();
    if (last_serial == serial && now - last_attempt < 5000) {
        return;
    }
    last_serial = serial;
    last_attempt = now;
#endif
    if (apply_display_mode((DWORD)target_w, (DWORD)target_h)) {
        io_outw(RB_PORT_ACK, serial);
        g_last_ack = serial;
    }
}

static LRESULT CALLBACK rbdisp_wndproc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
    case WM_TIMER:
        if (wParam == POLL_TIMER_ID) {
            poll_rb_display();
        }
        return 0;
    case WM_QUERYENDSESSION:
        return TRUE;
    case WM_ENDSESSION:
        if (wParam) {
            KillTimer(hwnd, POLL_TIMER_ID);
            PostQuitMessage(0);
        }
        return 0;
    case WM_DESTROY:
        KillTimer(hwnd, POLL_TIMER_ID);
        PostQuitMessage(0);
        return 0;
    default:
        return DefWindowProcA(hwnd, msg, wParam, lParam);
    }
}

int WINAPI WinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, LPSTR lpCmdLine, int nCmdShow) {
    HANDLE hMutex;
    HANDLE hShareThread;
    WNDCLASSA wc;
    HWND hwnd;
    MSG msg;

    (void)hPrevInstance;
    (void)lpCmdLine;
    (void)nCmdShow;

    hMutex = CreateMutexA(NULL, FALSE, "RetroBootDisplayHelper9x");
    if (hMutex && GetLastError() == ERROR_ALREADY_EXISTS) {
        CloseHandle(hMutex);
        return 0;
    }

    hShareThread = CreateThread(NULL, 0, connect_z_share_thread, NULL, 0, NULL);
    if (io_inw(RB_PORT_MAGIC) != RB_DISPLAY_MAGIC) {
        if (hShareThread) {
            WaitForSingleObject(hShareThread, 9000);
            CloseHandle(hShareThread);
        }
        if (hMutex) CloseHandle(hMutex);
        return 0;
    }
    if (hShareThread) {
        CloseHandle(hShareThread);
    }

    ZeroMemory(&wc, sizeof(wc));
    wc.lpfnWndProc = rbdisp_wndproc;
    wc.hInstance = hInstance;
    wc.lpszClassName = "RetroBootDisplayHelperWnd";
    if (!RegisterClassA(&wc)) {
        if (hMutex) CloseHandle(hMutex);
        return 1;
    }

    hwnd = CreateWindowExA(
        WS_EX_TOOLWINDOW,
        wc.lpszClassName,
        "RetroBootDisplayHelper",
        WS_POPUP,
        0, 0, 0, 0,
        NULL, NULL, hInstance, NULL
    );
    if (!hwnd) {
        if (hMutex) CloseHandle(hMutex);
        return 1;
    }

    poll_rb_display();
    SetTimer(hwnd, POLL_TIMER_ID, POLL_INTERVAL_MS, NULL);

    while (GetMessageA(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageA(&msg);
    }

    if (hMutex) {
        CloseHandle(hMutex);
    }
    return (int)msg.wParam;
}

#if defined(RB_WINDOWS95) || defined(RB_RADEON)
/* A raw Win32 entry point avoids dependencies on newer C runtimes. */
void start(void) {
    ExitProcess(WinMain(GetModuleHandleA(NULL), NULL, NULL, SW_HIDE));
}
#endif
