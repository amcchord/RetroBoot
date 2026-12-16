/* Optional test-only Win16 probe. Output goes to QEMU debugcon. */
#include <windows.h>
#include <conio.h>

static void logline(LPCSTR s)
{
    while (*s) outp(0xe9, *s++);
    outp(0xe9, '\n');
}

long FAR PASCAL __export events(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    char line[128];
    if (msg == WM_PAINT) {
        PAINTSTRUCT ps;
        TEXTMETRIC tm;
        RECT r;
        DWORD start = GetTickCount();
        int i;
        HDC dc = BeginPaint(hwnd, &ps);
        GetClientRect(hwnd, &r);
        GetTextMetrics(dc, &tm);
        for (i = 0; i < 4; i++)
            PatBlt(dc, 0, 0, r.right, r.bottom, i & 1 ? BLACKNESS : WHITENESS);
        TextOut(dc, 10, 10, "RetroBoot", 9);
        SetPixel(dc, r.right-8, r.bottom-8, RGB(255,0,0));
        wsprintf(line, "RB %u %u %u %u %u %lu %lu", GetDeviceCaps(dc,HORZRES),
            GetDeviceCaps(dc,VERTRES), GetDeviceCaps(dc,BITSPIXEL),
            GetDeviceCaps(dc,LOGPIXELSX), tm.tmHeight,
            GetPixel(dc, r.right-8, r.bottom-8), GetTickCount()-start);
        EndPaint(hwnd, &ps);
        logline(line);
        return 0;
    }
    if (msg == WM_LBUTTONDOWN) {
        wsprintf(line, "CLICK %u %u", LOWORD(lp), HIWORD(lp));
        logline(line);
        return 0;
    }
    if (msg == WM_KEYDOWN && wp == 'X') {
        logline("KEY X");
        DestroyWindow(hwnd);
        return 0;
    }
    if (msg == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProc(hwnd,msg,wp,lp);
}

int PASCAL WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR args, int show)
{
    WNDCLASS cls = {0};
    MSG msg;
    HWND hwnd;
    cls.lpfnWndProc = events;
    cls.hInstance = inst;
    cls.hCursor = LoadCursor(NULL,IDC_ARROW);
    cls.lpszClassName = "RBPROBE";
    if (!RegisterClass(&cls)) return 1;
    hwnd = CreateWindow("RBPROBE", "", WS_POPUP, 0,0, GetSystemMetrics(SM_CXSCREEN),
                        GetSystemMetrics(SM_CYSCREEN), NULL,NULL,inst,NULL);
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    while (GetMessage(&msg,NULL,0,0)) {
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
    return 0;
}
