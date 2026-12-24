/* Feed synthetic draws into the same entry points as the Win98 driver. */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define RB_GL_TEST
#define WINAPI
#define TRUE 1
typedef void *HINSTANCE, *LPVOID, *HDC;
typedef unsigned DWORD, GLenum, GLuint;
typedef int BOOL, GLsizei;
typedef float GLfloat;
enum { GL_FLOAT, GL_UNSIGNED_INT, GL_TRIANGLES, GL_PROJECTION, GL_MODELVIEW, GL_COLOR_BUFFER_BIT };

static int viewport[4], scissor[4], clears, draws, pushed;
static double right, top, bottom;
static void glViewport(int x, int y, int w, int h)
{
    viewport[0] = x; viewport[1] = y; viewport[2] = w; viewport[3] = h;
}
static void glScissor(int x, int y, int w, int h)
{
    scissor[0] = x; scissor[1] = y; scissor[2] = w; scissor[3] = h;
}
static void glOrtho(double l, double r, double b, double t, double n, double f)
{
    assert(!l && !n && f == 1);
    right = r; bottom = b; top = t;
}
static void glPushAttrib(int a) { assert(a == GL_COLOR_BUFFER_BIT); ++pushed; }
static void glPopAttrib(void) { assert(--pushed == 0); }
static void glClearColor(float r, float g, float b, float a) { assert(!r && !g && !b && a == 1); }
static void glClear(int a) { assert(a == GL_COLOR_BUFFER_BIT); ++clears; }
static void glLoadIdentity(void) {}
static void glMatrixMode(int m) { assert(m == GL_PROJECTION || m == GL_MODELVIEW); }
static void glDrawElements(GLenum p, int n, GLenum t, const void *indices)
{
    assert(p == GL_TRIANGLES && n == 6 && t == GL_UNSIGNED_INT && indices);
    ++draws;
}
static void glVertexPointer(int n, GLenum t, int stride, const void *data)
{
    assert(n == 3 && t == GL_FLOAT && stride == 16 && data);
}
static int SwapBuffers(HDC dc) { return dc == NULL; }

#include "rbq3gl.c"

static void rect(float x, float y, float r, float b)
{
    GLfloat vertices[] = {x,y,0,0, r,y,0,0, r,b,0,0, x,b,0,0};
    const GLuint indices[] = {0,1,2,0,2,3};
    int before = draws;
    rbVertexPointer(3, GL_FLOAT, 16, vertices);
    rbDrawElements(GL_TRIANGLES, 6, GL_UNSIGNED_INT, indices);
    assert(draws == before + 1);
}

static void layer(int w, int h)
{
    rbViewport(0, 0, w, h);
    rbScissor(0, 0, w, h);
    rbOrtho(0, w, h, 0, 0, 1);
}

static void check(int w, int h)
{
    int narrow = 3 * w < 4 * h, before = clears;
    float u = h / 480.f;
    layer(w, h);
    rect(0, 0, 640 * u, h);
    assert(menu == narrow && clears == before + narrow);
    if (narrow) {
        assert(fabs(right - h * 4. / 3) < 0.00001);
        assert(fabs(top + bottom - h) < 0.00001);
        rbViewport(0, h - h / 4, (int)(640 * u), h / 4);
        rbScissor(0, h - h / 4, (int)(640 * u), h / 4);
        for (int i = 0; i < 4; ++i)
            assert(viewport[i] == scissor[i]);
        assert(viewport[0] == 0 && abs(viewport[2] - w) <= 1);
        assert(abs(viewport[3] - 3 * w / 16) <= 1);
        layer(w, h);
        assert(fabs(right - h * 4. / 3) < 0.00001);
        rect(0, 0, w, h / 3); /* Console */
        assert(!menu && right == w);
    }
    assert(rbSwapBuffers(NULL));
    layer(w, h);
    rect(0, 0, 32, 32); /* Ordinary HUD */
    assert(!menu);
    rect(87 * u, 74 * u, 553 * u, 406 * u); /* Pause */
    assert(menu == narrow && clears == before + narrow);
    rbSwapBuffers(NULL);
    layer(w, h);
    assert(!menu && right == w && !pushed);
    rbSwapBuffers(NULL);
}

int main(void)
{
    int w, h, count = 0;
    while (scanf("%d%d", &w, &h) == 2) {
        check(w, h);
        ++count;
    }
    printf("%d modes, %d draws, %d clears\n", count, draws, clears);
    return 0;
}
