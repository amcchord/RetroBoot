/* Measure Win9x clocks without requesting a change to timer resolution. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>

void start(void)
{
    LARGE_INTEGER hz = {0}, qpc = {0}, tsc;
    FILETIME wall;
    char line[192];
    QueryPerformanceFrequency(&hz);
    for (int i = 0; i < 640; i++) {
        DWORD mm = timeGetTime();
        DWORD tick = GetTickCount();
        QueryPerformanceCounter(&qpc);
        __asm__ volatile ("rdtsc" : "=a" (tsc.LowPart), "=d" (tsc.HighPart));
        GetSystemTimeAsFileTime(&wall);
        wsprintfA(line, "clock %d %lu %lu %08lx%08lx %08lx%08lx %08lx%08lx %08lx%08lx\n",
                  i, mm, tick, hz.HighPart, hz.LowPart, qpc.HighPart, qpc.LowPart,
                  tsc.HighPart, tsc.LowPart, wall.dwHighDateTime, wall.dwLowDateTime);
        for (char *p = line; *p; p++) {
            __asm__ volatile ("outb %b0, $0xe9" : : "a" (*p));
        }
        if (GetAsyncKeyState(VK_F12) & 0x8000) {
            break;
        }
        Sleep(750);
    }
    ExitProcess(0);
}
