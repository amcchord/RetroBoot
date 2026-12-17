/* Direct3D 7 HAL and system OpenGL. Compare solid, textured and depth-tested
 * output on a 1:1 grid, including every edge and the untouched background. */
#include "stress.h"
#include <GL/gl.h>

static DWORD palette(unsigned i)
{
    return (i & 1 ? 0xff0000 : 0) | (i & 2 ? 0xff00 : 0) | (i & 4 ? 0xff : 0);
}

static unsigned texel(int x, int y)
{
    return (x ^ (y * 3) ^ (y >> 1)) & 7;
}

static void gl_color(DWORD c)
{
    glColor3ub(c >> 16, c >> 8, c);
}

static void gl_rect(int x, int y, int w, int h, float z)
{
    glBegin(GL_QUADS);
    glTexCoord2f(0, 0); glVertex3f(x, y, z);
    glTexCoord2f(1, 0); glVertex3f(x + w, y, z);
    glTexCoord2f(1, 1); glVertex3f(x + w, y + h, z);
    glTexCoord2f(0, 1); glVertex3f(x, y + h, z);
    glEnd();
}

static void gl_frame(HDC dc, const char *name)
{
    static GLubyte readback[HEIGHT][WIDTH][3];
    DWORD hash = 2166136261u;
    glFinish();
    glReadBuffer(GL_BACK);
    glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGB, GL_UNSIGNED_BYTE, readback);
    EXPECT(glGetError() == GL_NO_ERROR);
    for (int y = HEIGHT - 1; y >= 0; y--) {
        for (int x = 0; x < WIDTH; x++) {
            for (int c = 0; c < 3; c++) {
                hash = (hash ^ readback[y][x][c]) * 16777619u;
            }
        }
    }
    line("back %s %08lx", name, hash);
    EXPECT(SwapBuffers(dc));
    ready(name);
}

/* Four selectors in each row. Alternate red and green endpoints by block
 * position and use blue as the low endpoint. All thirds divide exactly. */
static void compressed(HDC dc)
{
    typedef void (APIENTRY *Upload)(GLenum, GLint, GLenum, GLsizei, GLsizei,
                                    GLint, GLsizei, const void *);
    union { PROC proc; Upload upload; } fn;
    DWORD data[8 * 8 * 2];
    fn.proc = wglGetProcAddress("glCompressedTexImage2DARB");
    EXPECT(fn.proc != NULL);
    for (int y = 0; y < 8; y++) {
        for (int x = 0; x < 8; x++) {
            int index = 2 * (8 * y + x);
            data[index] = 0x001f0000 | ((x ^ (y >> 1)) & 1 ? 0xf800 : 0x07e0);
            data[index + 1] = 0x1b4eb1e4;
        }
    }
    /* GL_COMPRESSED_RGBA_S3TC_DXT1_EXT */
    fn.upload(GL_TEXTURE_2D, 0, 0x83f1, 32, 32, 0, sizeof(data), data);
    EXPECT(glGetError() == GL_NO_ERROR);
    glClear(GL_COLOR_BUFFER_BIT);
    for (int y = 4; y < HEIGHT - 4; y += 32) {
        for (int x = 0; x < WIDTH; x += 32) gl_rect(x, y, 32, 32, 0);
    }
    gl_frame(dc, "gl-dxt1");
}

/* Sample each 16-bit mip level at exactly one texel per pixel, including
 * the narrow rows where a tiled and a linear pitch differ. */
static void mipmaps(HDC dc)
{
    static GLubyte data[64 * 64 * 3];
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST_MIPMAP_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    for (int level = 0; level < 7; level++) {
        int size = 64 >> level;
        for (int y = 0; y < size; y++) {
            for (int x = 0; x < size; x++) {
                int i = 3 * (size * y + x);
                DWORD c = palette(texel(x, y) ^ (level + 1));
                data[i] = c >> 16;
                data[i + 1] = c >> 8;
                data[i + 2] = c;
            }
        }
        glTexImage2D(GL_TEXTURE_2D, level, GL_RGB5, size, size, 0, GL_RGB, GL_UNSIGNED_BYTE, data);
    }
    glClear(GL_COLOR_BUFFER_BIT);
    for (int level = 0; level < 7; level++) {
        int x = (level % 4) * 80, y = (level / 4) * 96;
        int repeat = 1 << level;
        glBegin(GL_QUADS);
        glTexCoord2i(0, 0); glVertex2i(x, y);
        glTexCoord2i(repeat, 0); glVertex2i(x + 64, y);
        glTexCoord2i(repeat, repeat); glVertex2i(x + 64, y + 64);
        glTexCoord2i(0, repeat); glVertex2i(x, y + 64);
        glEnd();
    }
    gl_frame(dc, "gl-mips");
    glDeleteTextures(1, &tex);
}

static void opengl(void)
{
    HDC dc = GetDC(window);
    PIXELFORMATDESCRIPTOR pfd = { .nSize = sizeof(pfd), .nVersion = 1,
        .dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
        .iPixelType = PFD_TYPE_RGBA, .cColorBits = 24, .cDepthBits = 16 };
    int fmt = ChoosePixelFormat(dc, &pfd);
    EXPECT(fmt && SetPixelFormat(dc, fmt, &pfd));
    HGLRC gl = wglCreateContext(dc);
    EXPECT(gl && wglMakeCurrent(dc, gl));
    line("renderer %.200s", glGetString(GL_RENDERER));
    glViewport(0, 0, WIDTH, HEIGHT);
    glMatrixMode(GL_PROJECTION);
    glLoadIdentity();
    glOrtho(0, WIDTH, HEIGHT, 0, -1, 1);
    glMatrixMode(GL_MODELVIEW);
    glLoadIdentity();
    glDisable(GL_DITHER);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    seed = 3;
    for (int i = 0; i < 512; i++) {
        RECT r = rectangle();
        gl_color(sample(0x1000000));
        gl_rect(r.left, r.top, r.right - r.left, r.bottom - r.top, 0);
    }
    gl_frame(dc, "gl-quads");

    GLint depth = 0;
    glGetIntegerv(GL_DEPTH_BITS, &depth);
    EXPECT(depth >= 16);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    for (int i = 0; i < 192; i++) {
        RECT r = rectangle();
        gl_color(palette(sample(8)));
        gl_rect(r.left, r.top, r.right - r.left, r.bottom - r.top, (i % 3 - 1) * 0.5f);
    }
    gl_frame(dc, "gl-depth");

    /* Prove the clear value is honoured in both comparison directions.
     * Draw far, middle and near strips at full height. */
    for (int pass = 0; pass < 2; pass++) {
        glClearDepth(pass ? 0.625 : 0.375);
        glDepthFunc(pass ? GL_GREATER : GL_LESS);
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
        for (int x = 0; x < WIDTH; x += 4) {
            gl_color(palette(x / 4 % 7 + 1));
            gl_rect(x, 0, 4, HEIGHT, ((x / 4) % 3 - 1) * 0.5f);
        }
        gl_frame(dc, pass ? "gl-greater" : "gl-less");
    }
    glDisable(GL_DEPTH_TEST);

    GLubyte texture[16][16][4];
    GLuint tex;
    glGenTextures(1, &tex);
    glEnable(GL_TEXTURE_2D);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_REPLACE);
    for (int pass = 0; pass < 2; pass++) {
        for (int y = 0; y < 16; y++) {
            for (int x = 0; x < 16; x++) {
                DWORD c = palette(texel(x, y) ^ (pass ? 7 : 0));
                texture[y][x][0] = c >> 16;
                texture[y][x][1] = c >> 8;
                texture[y][x][2] = c;
                texture[y][x][3] = 255;
            }
        }
        if (!pass) {
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 16, 16, 0, GL_RGBA, GL_UNSIGNED_BYTE, texture);
        } else {
            glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 16, 16, GL_RGBA, GL_UNSIGNED_BYTE, texture);
        }
        glClear(GL_COLOR_BUFFER_BIT);
        for (int y = 4; y < HEIGHT - 4; y += 32) {
            for (int x = 0; x < WIDTH; x += 32) gl_rect(x, y, 32, 32, 0);
        }
        gl_frame(dc, pass ? "gl-update" : "gl-texture");
    }
    compressed(dc);
    glDeleteTextures(1, &tex);
    mipmaps(dc);
    wglMakeCurrent(NULL, NULL);
    wglDeleteContext(gl);
    ReleaseDC(window, dc);
}

struct Vertex { float x, y, z, rhw; DWORD c; float u, v; };

static void draw_argb(IDirect3DDevice7 *dev, RECT r, DWORD c)
{
    struct Vertex a = { r.left, r.top, 0.5f, 1, c, 0, 0 };
    struct Vertex b = { r.right, r.top, 0.5f, 1, c, 1, 0 };
    struct Vertex d = { r.left, r.bottom, 0.5f, 1, c, 0, 1 };
    struct Vertex e = { r.right, r.bottom, 0.5f, 1, c, 1, 1 };
    struct Vertex vertices[] = { a, b, d, d, b, e };
    DX(IDirect3DDevice7_DrawPrimitive(dev, D3DPT_TRIANGLELIST,
        D3DFVF_XYZRHW | D3DFVF_DIFFUSE | D3DFVF_TEX1, vertices, 6, 0));
}

static void direct3d(void)
{
    IDirectDraw7 *dd;
    IDirect3D7 *d3d;
    IDirectDrawSurface7 *front, *back, *tex;
    IDirect3DDevice7 *dev;
    DDDEVICEIDENTIFIER2 id = {0};
    DDSURFACEDESC2 desc = { .dwSize = sizeof(desc),
        .dwFlags = DDSD_CAPS | DDSD_BACKBUFFERCOUNT, .dwBackBufferCount = 1 };
    DDSCAPS2 caps = { .dwCaps = DDSCAPS_BACKBUFFER };
    D3DVIEWPORT7 view = {0, 0, 640, 480, 0.0f, 1.0f};
    DX(DirectDrawCreateEx(NULL, (void **)&dd, &IID_IDirectDraw7, NULL));
    DX(IDirectDraw7_GetDeviceIdentifier(dd, &id, 0));
    line("primary %04lx:%04lx", id.dwVendorId, id.dwDeviceId);
    EXPECT(id.dwVendorId == 0x1002 && id.dwDeviceId == 0x5159);
    DX(IDirectDraw7_QueryInterface(dd, &IID_IDirect3D7, (void **)&d3d));
    DX(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_EXCLUSIVE | DDSCL_FULLSCREEN));
    DX(IDirectDraw7_SetDisplayMode(dd, 640, 480, 16, 0, 0));
    desc.ddsCaps.dwCaps = DDSCAPS_PRIMARYSURFACE | DDSCAPS_FLIP | DDSCAPS_COMPLEX |
                          DDSCAPS_3DDEVICE | DDSCAPS_VIDEOMEMORY;
    DX(IDirectDraw7_CreateSurface(dd, &desc, &front, NULL));
    DX(IDirectDrawSurface7_GetAttachedSurface(front, &caps, &back));
    DX(IDirect3D7_CreateDevice(d3d, &IID_IDirect3DHALDevice, back, &dev));
    DX(IDirect3DDevice7_SetViewport(dev, &view));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_CULLMODE, D3DCULL_NONE));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_ZENABLE, FALSE));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_DITHERENABLE, FALSE));
    seed = 4;
    for (int pass = 0; pass < 2; pass++) {
        DX(IDirect3DDevice7_Clear(dev, 0, NULL, D3DCLEAR_TARGET, 0xff000000, 1, 0));
        DX(IDirect3DDevice7_BeginScene(dev));
        for (int i = 0; i < 512; i++) {
            RECT r = rectangle();
            r.left *= 2; r.right *= 2;
            r.top = 40 + 2 * r.top; r.bottom = 40 + 2 * r.bottom;
            draw_argb(dev, r, 0xff000000 | palette(sample(8)));
        }
        DX(IDirect3DDevice7_EndScene(dev));
        DX(IDirectDrawSurface7_Flip(front, NULL, DDFLIP_WAIT));
        ready(pass ? "d3d-flip" : "d3d-quads");
    }
    DDSURFACEDESC2 td = { .dwSize = sizeof(td),
        .dwFlags = DDSD_CAPS | DDSD_WIDTH | DDSD_HEIGHT | DDSD_PIXELFORMAT,
        .dwWidth = 16, .dwHeight = 16,
        .ddpfPixelFormat = { .dwSize = sizeof(DDPIXELFORMAT), .dwFlags = DDPF_RGB,
            .dwRGBBitCount = 16, .dwRBitMask = 0xf800, .dwGBitMask = 0x07e0, .dwBBitMask = 0x1f } };
    td.ddsCaps.dwCaps = DDSCAPS_TEXTURE | DDSCAPS_VIDEOMEMORY;
    DX(IDirectDraw7_CreateSurface(dd, &td, &tex, NULL));
    DX(IDirectDrawSurface7_Lock(tex, NULL, &td, DDLOCK_WAIT | DDLOCK_WRITEONLY, NULL));
    for (int y = 0; y < 16; y++) {
        WORD *dest = (WORD *)((BYTE *)td.lpSurface + y * td.lPitch);
        for (int x = 0; x < 16; x++) {
            unsigned i = texel(x, y);
            dest[x] = (i & 1 ? 0xf800 : 0) | (i & 2 ? 0x07e0 : 0) | (i & 4 ? 31 : 0);
        }
    }
    DX(IDirectDrawSurface7_Unlock(tex, NULL));
    DX(IDirect3DDevice7_SetTexture(dev, 0, tex));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_MAGFILTER, D3DTFG_POINT));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_MINFILTER, D3DTFN_POINT));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_COLOROP, D3DTOP_SELECTARG1));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE));
    DX(IDirect3DDevice7_Clear(dev, 0, NULL, D3DCLEAR_TARGET, 0xff000000, 1, 0));
    DX(IDirect3DDevice7_BeginScene(dev));
    for (int y = 0; y < 480; y += 32) {
        for (int x = 0; x < 640; x += 32) {
            RECT tile = { x, y, x + 32, y + 32 };
            draw_argb(dev, tile, 0xffffffff);
        }
    }
    DX(IDirect3DDevice7_EndScene(dev));
    DX(IDirectDrawSurface7_Flip(front, NULL, DDFLIP_WAIT));
    ready("d3d-texture");
    IDirect3DDevice7_SetTexture(dev, 0, NULL);
    IDirectDrawSurface7_Release(tex);
    /* Exact endpoints in RGB565. A fallback to additive blending turns
     * the three yellow-background strips white, yellow and white. */
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_COLORARG1, D3DTA_DIFFUSE));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_ALPHAOP, D3DTOP_SELECTARG1));
    DX(IDirect3DDevice7_SetTextureStageState(dev, 0, D3DTSS_ALPHAARG1, D3DTA_DIFFUSE));
    DX(IDirect3DDevice7_Clear(dev, 0, NULL, D3DCLEAR_TARGET, 0xffffff00, 1, 0));
    DX(IDirect3DDevice7_BeginScene(dev));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_ALPHABLENDENABLE, TRUE));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_SRCBLEND, D3DBLEND_SRCALPHA));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_DESTBLEND, D3DBLEND_INVSRCALPHA));
    draw_argb(dev, (RECT){0, 0, 640, 160}, 0x000000ff);
    draw_argb(dev, (RECT){0, 160, 640, 320}, 0xffff0000);
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_SRCBLEND, D3DBLEND_DESTCOLOR));
    DX(IDirect3DDevice7_SetRenderState(dev, D3DRENDERSTATE_DESTBLEND, D3DBLEND_ZERO));
    draw_argb(dev, (RECT){0, 320, 640, 480}, 0xff00ffff);
    DX(IDirect3DDevice7_EndScene(dev));
    DX(IDirectDrawSurface7_Flip(front, NULL, DDFLIP_WAIT));
    ready("d3d-blend");
    IDirect3DDevice7_Release(dev);
    IDirectDrawSurface7_Release(back);
    IDirectDrawSurface7_Release(front);
    DX(IDirectDraw7_RestoreDisplayMode(dd));
    DX(IDirectDraw7_SetCooperativeLevel(dd, window, DDSCL_NORMAL));
    IDirect3D7_Release(d3d);
    IDirectDraw7_Release(dd);
}

void start(void)
{
    open_test("stress3d");
    opengl();
    direct3d();
    finish();
}
