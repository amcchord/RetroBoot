/* Test-only Win16 interactive wake and timed work probe. */
#include <windows.h>
#include <conio.h>
static volatile unsigned state = 1;

static void mark(char event, DWORD count)
{
    char buf[64], *p;
    wsprintf(buf, "RB %c %lu %lu\n", event, GetTickCount(), count);
    for (p = buf; *p; ++p) outp(0xe9, *p);
}

long FAR PASCAL __export events(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_LBUTTONDOWN) {
        mark('M', 0);
        return 0;
    }
    if (msg == WM_KEYDOWN) {
        if (wp == 'X') DestroyWindow(hwnd);
        else if (wp == 'A') {
            DWORD n = 0;
            DWORD start;
            MSG m;
            unsigned i;
            mark('B', 0);
            start = GetTickCount();
            while (GetTickCount() - start < 8500) {
                for (i = 0; i < 1000; ++i) state = state * 25173u + 13849u;
                ++n;
                PeekMessage(&m, NULL, 0, 0, PM_NOREMOVE);
            }
            mark('E', n);
        } else mark('K', 0);
        return 0;
    }
    if (msg == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProc(hwnd, msg, wp, lp);
}

int PASCAL WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR args, int show)
{
    WNDCLASS cls = {0};
    HWND hwnd;
    MSG msg;
    cls.lpfnWndProc = events;
    cls.hInstance = inst;
    cls.hCursor = LoadCursor(NULL, IDC_ARROW);
    cls.lpszClassName = "RBCHECK";
    if (!RegisterClass(&cls)) return 1;
    hwnd = CreateWindow("RBCHECK", "Idle test", WS_OVERLAPPEDWINDOW,
                        10, 10, 530, 360, NULL, NULL, inst, NULL);
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    mark('S', 0);
    while (GetMessage(&msg, NULL, 0, 0)) {
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
    return 0;
}
