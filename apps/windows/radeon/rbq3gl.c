/*
 * Optional MiniGL driver for Quake III Arena Demo 1.11 on Windows 98 SE.
 * The game uses one context. Its menus use the height to scale both axes
 * of a 640x480 canvas. On narrower screens ATI would clip the right side
 * before it reaches the Radeon. Fit the menu before projection. The level,
 * gun and status bar use their own coordinates.
 */
#ifndef RB_GL_TEST
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <GL/gl.h>
#endif

BOOL WINAPI start(HINSTANCE dll, DWORD reason, LPVOID reserved)
{
    (void)dll;
    (void)reason;
    (void)reserved;
    return TRUE;
}

static int width, height;
static int menu, overlay;
static const GLfloat *quad;

static int scale(int edge)
{
    return (edge * (width * 3 / 4) + height / 2) / height;
}

/* The title and player previews are 3D views inside the menu. Round
 * their edges once so the viewport and scissor agree on shared edges. */
static void view(int scissor, int x, int y, int w, int h)
{
    if (menu && (x || y || w != width || h != height)) {
        int right = scale(x + w), top = scale(y + h);
        x = scale(x);
        y = scale(y);
        w = right - x;
        h = top - y;
        y += (height - width * 3 / 4) / 2;
    }
    if (scissor)
        glScissor(x, y, w, h);
    else
        glViewport(x, y, w, h);
}

void WINAPI rbViewport(int x, int y, int w, int h)
{
    overlay = 0;
    quad = NULL;
    if (!menu && !x && !y) {
        width = w;
        height = h;
    }
    view(0, x, y, w, h);
}

void WINAPI rbScissor(int x, int y, int w, int h)
{
    view(1, x, y, w, h);
}

static void fit(void)
{
    double canvas = height * 4.0 / 3.0;
    double margin = (canvas / width - 1) * height / 2;
    glOrtho(0, canvas, height + margin, -margin, 0, 1);
}

void WINAPI rbOrtho(double l, double r, double b, double t, double n, double f)
{
    overlay = l == 0 && t == 0 && r == width && b == height && n == 0 && f == 1 &&
              width >= 320 && height >= 200 && 3 * width < 4 * height;
    if (overlay && menu)
        fit();
    else
        glOrtho(l, r, b, t, n, f);
}

void WINAPI rbVertexPointer(int size, GLenum type, int stride, const void *data)
{
    quad = overlay && size == 3 && type == GL_FLOAT && stride == 16 ? data : NULL;
    glVertexPointer(size, type, stride, data);
}

static int near_pixel(float value, double target)
{
    return value > target - 0.25 && value < target + 0.25;
}

/* The pause panel and the HUD share an orthographic pass. Identify the
 * two menu backdrops by their bounds in UI units, never by texture IDs
 * (which change on each level). Read only four referenced client vertices. */
static void backdrop(const GLuint *indices)
{
    unsigned mask = 0;
    for (int i = 0; i < 6; ++i) {
        if (indices[i] > 3)
            return;
        mask |= 1u << indices[i];
    }
    if (mask != 15)
        return;
    float x = quad[0], y = quad[1], r = x, b = y;
    for (int i = 4; i <= 12; i += 4) {
        if (quad[i] < x) x = quad[i];
        if (quad[i] > r) r = quad[i];
        if (quad[i + 1] < y) y = quad[i + 1];
        if (quad[i + 1] > b) b = quad[i + 1];
    }
    double unit = height / 480.0;
    if (!menu && x == 0 && y == 0 && near_pixel(r, 640 * unit) && near_pixel(b, height)) {
        /* Clear both margins when opening the main menu over a level. */
        if (width > 2048) {
            /* A compact 9165 back buffer does not cover the full GL
             * target. Draw black with the current screen projection
             * before fitting the menu so both margins are overwritten. */
            glPushAttrib(GL_ENABLE_BIT | GL_CURRENT_BIT | GL_COLOR_BUFFER_BIT);
            glDisable(GL_TEXTURE_2D);
            glDisable(GL_ALPHA_TEST);
            glDisable(GL_BLEND);
            glDisable(GL_CULL_FACE);
            glDisable(GL_DEPTH_TEST);
            glDisable(GL_FOG);
            glDisable(GL_SCISSOR_TEST);
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
            glColor4ub(0, 0, 0, 255);
            glRecti(0, 0, width, height);
            glPopAttrib();
        } else {
            glPushAttrib(GL_COLOR_BUFFER_BIT);
            glClearColor(0, 0, 0, 1);
            glClear(GL_COLOR_BUFFER_BIT);
            glPopAttrib();
        }
        menu = 1;
    } else if (!menu && near_pixel(x, 87 * unit) && near_pixel(y, 74 * unit) &&
               near_pixel(r, 553 * unit) && near_pixel(b, 406 * unit)) {
        menu = 1;
    } else if (menu && x == 0 && y == 0 && r == width && b > 0 && b <= height / 2) {
        /* The console is drawn last in display pixels. */
        menu = 0;
    } else {
        return;
    }
    glMatrixMode(GL_PROJECTION);
    glLoadIdentity();
    if (menu)
        fit();
    else
        glOrtho(0, width, height, 0, 0, 1);
    glMatrixMode(GL_MODELVIEW);
}

void WINAPI rbDrawElements(GLenum primitive, GLsizei n, GLenum type, const void *indices)
{
    if (quad && indices && primitive == GL_TRIANGLES && n == 6 && type == GL_UNSIGNED_INT)
        backdrop(indices);
    glDrawElements(primitive, n, type, indices);
}

#ifndef RB_GL_TEST
/* Win98's Win32 mouse fallback recentres the cursor every frame. Restrict
 * the relative mouse request to an active game window and an rb-display
 * that implements it. The device returns to the tablet on timeout. */
static void game_mouse(HDC dc)
{
    static DWORD last;
    DWORD now = GetTickCount();
    HWND window;
    unsigned short id;
    if (now - last < 250)
        return;
    last = now;
    window = WindowFromDC(dc);
    if (!window || window != GetForegroundWindow() || IsIconic(window))
        return;
    __asm__ __volatile__("inw %1, %0" : "=a"(id) : "d"((unsigned short)0x5310));
    if (id != 0x5242)
        return;
    __asm__ __volatile__("inw %1, %0" : "=a"(id) : "d"((unsigned short)0x531e));
    if (id == 0x4d52)
        __asm__ __volatile__("outw %0, %1" : : "a"(id), "d"((unsigned short)0x531e));
}
#endif

BOOL WINAPI rbSwapBuffers(HDC dc)
{
#ifndef RB_GL_TEST
    game_mouse(dc);
#endif
    menu = overlay = 0;
    quad = NULL;
    return SwapBuffers(dc);
}
