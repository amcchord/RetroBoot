/* Win9x fullscreen system OpenGL coverage. A valid GDI mode can still
 * lack an accelerated pixel format, or produce an incomplete scanout. */
#include "stress.h"
#include <GL/gl.h>

static int format(HDC dc, PIXELFORMATDESCRIPTOR *p)
{
    DWORD flags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER;
    int count = DescribePixelFormat(dc, 1, sizeof(*p), p);
    for (int i = 1; i <= count; ++i) {
        if (!DescribePixelFormat(dc, i, sizeof(*p), p)) continue;
        if ((p->dwFlags & (flags | PFD_GENERIC_FORMAT)) == flags &&
            p->iPixelType == PFD_TYPE_RGBA && p->cColorBits >= 24 && p->cDepthBits >= 16)
            return i;
    }
    return 0;
}

static void draw(int w, int h)
{
    glViewport(0, 0, w, h);
    glDisable(GL_DITHER);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    static const unsigned char data[][4] = {
        {0,0,255,255}, {255,255,255,255},
        {255,0,0,255}, {0,255,0,255},
    };
    glEnable(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 2, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, data);
    glBegin(GL_QUADS);
    glTexCoord2i(0, 0); glVertex2i(-1, -1);
    glTexCoord2i(1, 0); glVertex2i(1, -1);
    glTexCoord2i(1, 1); glVertex2i(1, 1);
    glTexCoord2i(0, 1); glVertex2i(-1, 1);
    glEnd();
    glFinish();
}

static void test_mode(int w, int h)
{
    DEVMODEA dm = {0};
    dm.dmSize = sizeof(dm);
    dm.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
    dm.dmPelsWidth = w;
    dm.dmPelsHeight = h;
    dm.dmBitsPerPel = 32;
    LONG status = ChangeDisplaySettingsA(&dm, CDS_FULLSCREEN);
    if (status != DISP_CHANGE_SUCCESSFUL) {
        line("reject %dx%d display %ld", w, h, status);
        return;
    }
    window = CreateWindowExA(WS_EX_TOPMOST, "RBGL", "RetroBoot",
                             WS_POPUP | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN,
                             0, 0, w, h, NULL, NULL, GetModuleHandleA(NULL), NULL);
    EXPECT(window);
    UpdateWindow(window);
    HDC dc = GetDC(window);
    EXPECT(dc);
    PIXELFORMATDESCRIPTOR p;
    int index = format(dc, &p);
    HGLRC rc = NULL;
    if (!index || !SetPixelFormat(dc, index, &p)) {
        line("reject %dx%d format %d", w, h, index);
    } else if (!(rc = wglCreateContext(dc)) || !wglMakeCurrent(dc, rc)) {
        line("reject %dx%d context", w, h);
    } else {
        line("renderer %dx%d %s", w, h, glGetString(GL_RENDERER));
        draw(w, h);
        if (glGetError() == GL_NO_ERROR && SwapBuffers(dc)) {
            line("shown %dx%d", w, h);
            Sleep(w > 2560 || h > 2560 ? 3200 : 1500);
        } else {
            line("reject %dx%d draw", w, h);
        }
        EXPECT(wglMakeCurrent(NULL, NULL));
    }
    if (rc) EXPECT(wglDeleteContext(rc));
    ReleaseDC(window, dc);
    DestroyWindow(window);
}

/* On Win9x the first pixel format query can affect every later mode
 * in that process. Give each test its own process for startup coverage. */
static void launch(int index)
{
    STARTUPINFOA si = {.cb = sizeof(si)};
    PROCESS_INFORMATION pi;
    char cmd[48];
    wsprintfA(cmd, "C:\\GLMODES.EXE %d", index);
    EXPECT(CreateProcessA("C:\\GLMODES.EXE", cmd, NULL, NULL, FALSE, 0, NULL,
                          "C:\\", &si, &pi));
    CloseHandle(pi.hThread);
    EXPECT(WaitForSingleObject(pi.hProcess, 30000) == WAIT_OBJECT_0);
    DWORD status;
    EXPECT(GetExitCodeProcess(pi.hProcess, &status) && status == 0);
    CloseHandle(pi.hProcess);
}

void start(void)
{
    WNDCLASSA wc = {0};
    wc.style = CS_OWNDC;
    wc.lpfnWndProc = DefWindowProcA;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = "RBGL";
    EXPECT(RegisterClassA(&wc));
    const char *arg = GetCommandLineA();
    while (*arg && *arg != ' ') ++arg;
    while (*arg == ' ') ++arg;
    BOOL fresh = !lstrcmpiA(arg, "fresh");
    int child = 0;
    if (*arg && !fresh) {
        while (*arg) {
            EXPECT(*arg >= '0' && *arg <= '9');
            child = child * 10 + (*arg++ - '0');
            EXPECT(child <= 128);
        }
        EXPECT(child > 0);
        line("fresh %d %dx%d", child, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
    } else {
        line("begin glmodes");
    }
    for (int i = child ? child : 1; i <= 128; ++i) {
        char key[16];
        wsprintfA(key, "%d", i);
        int w = GetPrivateProfileIntA(key, "w", 0, "C:\\RBGL.INI");
        int h = GetPrivateProfileIntA(key, "h", 0, "C:\\RBGL.INI");
        if (!w && !h) break;
        EXPECT(w >= 320 && w <= 3840 && h >= 200 && h <= 3840);
        EXPECT(w % 8 == 0 || (w >= 640 && h >= 480));
        EXPECT(w <= 2160 || h <= 2160);
        if (fresh) {
            launch(i);
            continue;
        }
        line("request %dx%d", w, h);
        test_mode(w, h);
        if (child) break;
    }
    if (!fresh) EXPECT(ChangeDisplaySettingsA(NULL, 0) == DISP_CHANGE_SUCCESSFUL);
    if (!child) line("end glmodes");
    ExitProcess(0);
}
