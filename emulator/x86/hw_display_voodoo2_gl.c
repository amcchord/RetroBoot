/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot 3dfx Voodoo 2 EGL / OpenGL 3.3 Core / GLES 3.0 backend.
 *
 * Uses runtime dlopen("libEGL.so.1") and "libOpenGL.so.0" -> "libGLESv2.so.2"
 * with zero compile-time EGL/GL header or library dependencies.  Hardware DRM
 * render-node selection honors RETROBOOT_EGL_RENDER_NODE and rejects software
 * rasterizers under gl=on unless RETROBOOT_ALLOW_SW_GL=1.
 *
 * Copyright (c) 2026 RetroBoot contributors
 */

#include "qemu/osdep.h"
#include "qemu/thread.h"
#include "qemu/main-loop.h"
#include "qemu/atomic.h"
#include "qemu/error-report.h"
#include "hw/display/voodoo2.h"
#include "hw/display/voodoo2_gl.h"

#ifdef __linux__
#include <ctype.h>
#include <dlfcn.h>

typedef void *EGLDisplay;
typedef void *EGLContext;
typedef void *EGLSurface;
typedef void *EGLConfig;
typedef void *EGLDeviceEXT;
typedef int32_t EGLint;
typedef unsigned int EGLBoolean;
typedef unsigned int EGLenum;

typedef unsigned int GLenum;
typedef unsigned int GLuint;
typedef int GLint;
typedef int GLsizei;
typedef unsigned char GLboolean;
typedef float GLfloat;
typedef char GLchar;
typedef ptrdiff_t GLsizeiptr;
typedef unsigned int GLbitfield;

#define EGL_NONE                        0x3038
#define EGL_EXTENSIONS                  0x3055
#define EGL_OPENGL_ES_API               0x30A0
#define EGL_OPENGL_API                  0x30A2
#define EGL_CONTEXT_MAJOR_VERSION       0x3098
#define EGL_CONTEXT_MINOR_VERSION       0x30FB
#define EGL_CONTEXT_OPENGL_PROFILE_MASK 0x30FD
#define EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT 0x00000001
#define EGL_PLATFORM_DEVICE_EXT         0x313F
#define EGL_PLATFORM_SURFACELESS_MESA   0x31DD
#define EGL_DRM_DEVICE_FILE_EXT         0x3233
#define EGL_DRM_RENDER_NODE_FILE_EXT    0x3377

#define GL_FALSE                        0
#define GL_TRUE                         1
#define GL_TRIANGLES                    0x0004
#define GL_DEPTH_BUFFER_BIT             0x00000100
#define GL_COLOR_BUFFER_BIT             0x00004000
#define GL_NEVER                        0x0200
#define GL_LESS                         0x0201
#define GL_EQUAL                        0x0202
#define GL_LEQUAL                       0x0203
#define GL_GREATER                      0x0204
#define GL_NOTEQUAL                     0x0205
#define GL_GEQUAL                       0x0206
#define GL_ALWAYS                       0x0207
#define GL_ZERO                         0
#define GL_ONE                          1
#define GL_SRC_COLOR                    0x0300
#define GL_ONE_MINUS_SRC_COLOR          0x0301
#define GL_SRC_ALPHA                    0x0302
#define GL_ONE_MINUS_SRC_ALPHA          0x0303
#define GL_DST_ALPHA                    0x0304
#define GL_ONE_MINUS_DST_ALPHA          0x0305
#define GL_DST_COLOR                    0x0306
#define GL_ONE_MINUS_DST_COLOR          0x0307
#define GL_SRC_ALPHA_SATURATE           0x0308
#define GL_FRONT                        0x0404
#define GL_BACK                         0x0405
#define GL_DEPTH_TEST                   0x0B71
#define GL_BLEND                        0x0BE2
#define GL_SCISSOR_TEST                 0x0C11
#define GL_UNPACK_ALIGNMENT             0x0CF5
#define GL_PACK_ALIGNMENT               0x0D05
#define GL_TEXTURE_2D                   0x0DE1
#define GL_UNSIGNED_BYTE                0x1401
#define GL_FLOAT                        0x1406
#define GL_BGRA                         0x80E1
#define GL_RGBA                         0x1908
#define GL_VENDOR                       0x1F00
#define GL_RENDERER                     0x1F01
#define GL_VERSION                      0x1F02
#define GL_NEAREST                      0x2600
#define GL_LINEAR                       0x2601
#define GL_TEXTURE_MAG_FILTER           0x2800
#define GL_TEXTURE_MIN_FILTER           0x2801
#define GL_TEXTURE_WRAP_S               0x2802
#define GL_TEXTURE_WRAP_T               0x2803
#define GL_REPEAT                       0x2901
#define GL_RGBA8                        0x8058
#define GL_CLAMP_TO_EDGE                0x812F
#define GL_DEPTH_COMPONENT24            0x81A6
#define GL_TEXTURE0                     0x84C0
#define GL_TEXTURE1                     0x84C1
#define GL_ARRAY_BUFFER                 0x8892
#define GL_DYNAMIC_DRAW                 0x88E8
#define GL_FRAGMENT_SHADER              0x8B30
#define GL_VERTEX_SHADER                0x8B31
#define GL_COMPILE_STATUS               0x8B81
#define GL_LINK_STATUS                  0x8B82
#define GL_FRAMEBUFFER                  0x8D40
#define GL_RENDERBUFFER                 0x8D41
#define GL_COLOR_ATTACHMENT0            0x8CE0
#define GL_DEPTH_ATTACHMENT             0x8D00
#define GL_FRAMEBUFFER_COMPLETE         0x8CD5

#define V2GL_FUNCS(X) \
    X(void, ActiveTexture, (GLenum)) \
    X(void, AttachShader, (GLuint, GLuint)) \
    X(void, BindBuffer, (GLenum, GLuint)) \
    X(void, BindFramebuffer, (GLenum, GLuint)) \
    X(void, BindRenderbuffer, (GLenum, GLuint)) \
    X(void, BindTexture, (GLenum, GLuint)) \
    X(void, BindVertexArray, (GLuint)) \
    X(void, BlendFuncSeparate, (GLenum, GLenum, GLenum, GLenum)) \
    X(void, BufferData, (GLenum, GLsizeiptr, const void *, GLenum)) \
    X(GLenum, CheckFramebufferStatus, (GLenum)) \
    X(void, Clear, (GLbitfield)) \
    X(void, ClearColor, (GLfloat, GLfloat, GLfloat, GLfloat)) \
    X(void, ClearDepthf, (GLfloat)) \
    X(void, ColorMask, (GLboolean, GLboolean, GLboolean, GLboolean)) \
    X(void, CompileShader, (GLuint)) \
    X(GLuint, CreateProgram, (void)) \
    X(GLuint, CreateShader, (GLenum)) \
    X(void, DeleteBuffers, (GLsizei, const GLuint *)) \
    X(void, DeleteFramebuffers, (GLsizei, const GLuint *)) \
    X(void, DeleteProgram, (GLuint)) \
    X(void, DeleteRenderbuffers, (GLsizei, const GLuint *)) \
    X(void, DeleteShader, (GLuint)) \
    X(void, DeleteTextures, (GLsizei, const GLuint *)) \
    X(void, DeleteVertexArrays, (GLsizei, const GLuint *)) \
    X(void, DepthFunc, (GLenum)) \
    X(void, DepthMask, (GLboolean)) \
    X(void, Disable, (GLenum)) \
    X(void, DrawArrays, (GLenum, GLint, GLsizei)) \
    X(void, Enable, (GLenum)) \
    X(void, EnableVertexAttribArray, (GLuint)) \
    X(void, FramebufferRenderbuffer, (GLenum, GLenum, GLenum, GLuint)) \
    X(void, FramebufferTexture2D, (GLenum, GLenum, GLenum, GLuint, GLint)) \
    X(void, GenBuffers, (GLsizei, GLuint *)) \
    X(void, GenFramebuffers, (GLsizei, GLuint *)) \
    X(void, GenRenderbuffers, (GLsizei, GLuint *)) \
    X(void, GenTextures, (GLsizei, GLuint *)) \
    X(void, GenVertexArrays, (GLsizei, GLuint *)) \
    X(void, GetProgramInfoLog, (GLuint, GLsizei, GLsizei *, GLchar *)) \
    X(void, GetProgramiv, (GLuint, GLenum, GLint *)) \
    X(void, GetShaderInfoLog, (GLuint, GLsizei, GLsizei *, GLchar *)) \
    X(void, GetShaderiv, (GLuint, GLenum, GLint *)) \
    X(const uint8_t *, GetString, (GLenum)) \
    X(GLint, GetUniformLocation, (GLuint, const GLchar *)) \
    X(void, LinkProgram, (GLuint)) \
    X(void, PixelStorei, (GLenum, GLint)) \
    X(void, ReadPixels, (GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, void *)) \
    X(void, RenderbufferStorage, (GLenum, GLenum, GLsizei, GLsizei)) \
    X(void, Scissor, (GLint, GLint, GLsizei, GLsizei)) \
    X(void, ShaderSource, (GLuint, GLsizei, const GLchar *const *, const GLint *)) \
    X(void, TexImage2D, (GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void *)) \
    X(void, TexParameteri, (GLenum, GLenum, GLint)) \
    X(void, TexSubImage2D, (GLenum, GLint, GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, const void *)) \
    X(void, Uniform1f, (GLint, GLfloat)) \
    X(void, Uniform1fv, (GLint, GLsizei, const GLfloat *)) \
    X(void, Uniform1i, (GLint, GLint)) \
    X(void, Uniform2f, (GLint, GLfloat, GLfloat)) \
    X(void, Uniform4f, (GLint, GLfloat, GLfloat, GLfloat, GLfloat)) \
    X(void, UseProgram, (GLuint)) \
    X(void, VertexAttribPointer, (GLuint, GLint, GLenum, GLboolean, GLsizei, const void *)) \
    X(void, Viewport, (GLint, GLint, GLsizei, GLsizei))

typedef struct V2GLApi {
#define DECL_FN(ret, name, args) ret (*name) args;
    V2GL_FUNCS(DECL_FN)
#undef DECL_FN
} V2GLApi;

typedef struct V2TexEntry {
    bool valid;
    int tmu;
    uint32_t base;
    uint32_t fmt;
    uint32_t tlod;
    uint32_t gen;
    uint16_t w, h;
    GLuint tex;
    uint64_t lru;
} V2TexEntry;

enum {
    V2CMD_CONFIG,
    V2CMD_DRAW,
    V2CMD_FASTFILL,
    V2CMD_SWAP,
    V2CMD_LFB_UPLOAD,
    V2CMD_READ_FRONT,
    V2CMD_INVALIDATE_TEX,
    V2CMD_RESET,
    V2CMD_QUIT,
};

#define V2_BATCH_TRIS 64

typedef struct V2Cmd {
    int kind;
    struct V2Cmd *next;
    uint16_t w, h;
    Voodoo2DrawState st;
    unsigned nverts;
    uint32_t generation[2];
    int tmu_idx;
    uint32_t buf_idx;
    uint32_t *pixels;
    bool *ok_out;
    QemuEvent *done;
    QEMUBH *notify;
    struct {
        bool valid;
        bool reused;
        uint32_t base;
        uint32_t fmt;
        uint32_t tlod;
        uint32_t gen;
        uint16_t w, h;
        float s_max, t_max;
        uint32_t *rgba;
    } tex_up[2];
    Voodoo2Vertex v[];
} V2Cmd;

#define V2_MAX_TEX_CACHE 256

typedef struct V2CpuTexSlot {
    bool valid;
    int tmu;
    uint32_t base;
    uint32_t fmt;
    uint32_t tlod;
    uint32_t gen;
    uint16_t w, h;
    uint64_t lru;
} V2CpuTexSlot;

typedef struct V2Program {
    GLuint prog;
    GLint u_fbsize, u_fbz_cp, u_fbz_mode, u_alpha_mode, u_fog_mode;
    GLint u_color0, u_color1, u_fog_color, u_chroma_key, u_za_color;
    GLint u_tex_en, u_tex_mode0, u_tex_mode1, u_tex_scale0, u_tex_scale1;
    GLint u_tex0, u_tex1, u_fog_table, u_fog_delta;
} V2Program;

typedef struct V2Variant {
    uint32_t key[7];
    unsigned uses;
    V2Program program;
} V2Variant;

struct Voodoo2GL {
    Voodoo2State *dev;
    QemuThread thread;
    QemuMutex lock;
    QemuCond cond;
    QemuEvent ready;
    V2Cmd *head, *tail;
    V2Cmd *batch; /* Producer only, never touched once queued. */
    bool ok;
    bool is_gles;
    char info[256];

    void *lib_egl;
    void *lib_gl;
    EGLDisplay dpy;
    EGLContext ctx;
    V2GLApi gl;

    uint16_t fb_w, fb_h;
    int front_idx, back_idx;
    GLuint fbo[2];
    GLuint color_tex[2];
    GLuint depth_rb;
    GLuint vao, vbo;

    V2Program generic;
    V2Variant variants[32];
    unsigned used, attempts;
    uint32_t compiled; /* GL thread writes, QMP reads */

    V2TexEntry texs[V2_MAX_TEX_CACHE];
    V2CpuTexSlot cpu_texs[V2_MAX_TEX_CACHE];
    uint64_t cpu_tick;
    uint64_t tick;

    uint64_t draws, batches;
    uint64_t swaps;
    uint64_t fastfills;
    uint64_t tex_uploads;
    uint64_t readbacks;
};

static bool v2_ext_has(const char *exts, const char *name)
{
    size_t len = strlen(name);
    const char *p = exts;

    if (!exts) {
        return false;
    }
    while ((p = strstr(p, name)) != NULL) {
        if ((p == exts || p[-1] == ' ') &&
            (p[len] == '\0' || p[len] == ' ')) {
            return true;
        }
        p += len;
    }
    return false;
}

static bool v2_strcasestr(const char *hay, const char *needle)
{
    size_t nlen;

    if (!hay || !needle) {
        return false;
    }
    nlen = strlen(needle);
    for (; *hay; hay++) {
        size_t i;
        for (i = 0; i < nlen && hay[i]; i++) {
            if (tolower((unsigned char)hay[i]) !=
                tolower((unsigned char)needle[i])) {
                break;
            }
        }
        if (i == nlen) {
            return true;
        }
    }
    return false;
}

static bool v2_renderer_is_sw(const char *rend)
{
    return v2_strcasestr(rend, "llvmpipe") ||
           v2_strcasestr(rend, "softpipe") ||
           v2_strcasestr(rend, "swrast") ||
           v2_strcasestr(rend, "swiftshader") ||
           v2_strcasestr(rend, "lavapipe");
}

static void *v2_gl_sym(void *lib_gl, void *(*get_proc)(const char *),
                       const char *name)
{
    void *p = NULL;

    if (lib_gl) {
        p = dlsym(lib_gl, name);
    }
    if (!p && get_proc) {
        p = get_proc(name);
    }
    return p;
}

static void v2_egl_close(Voodoo2GL *v)
{
    /* Clear GL object bindings before destroying context */
    if (v->dpy) {
        void (*egl_mc)(EGLDisplay, EGLSurface, EGLSurface, EGLContext) =
            dlsym(v->lib_egl, "eglMakeCurrent");
        void (*egl_dc)(EGLDisplay, EGLContext) =
            dlsym(v->lib_egl, "eglDestroyContext");
        void (*egl_term)(EGLDisplay) = dlsym(v->lib_egl, "eglTerminate");
        if (egl_mc) {
            egl_mc(v->dpy, NULL, NULL, NULL);
        }
        if (v->ctx && egl_dc) {
            egl_dc(v->dpy, v->ctx);
        }
        if (egl_term) {
            egl_term(v->dpy);
        }
    }
    v->ctx = NULL;
    v->dpy = NULL;
    if (v->lib_gl) {
        dlclose(v->lib_gl);
        v->lib_gl = NULL;
    }
    if (v->lib_egl) {
        dlclose(v->lib_egl);
        v->lib_egl = NULL;
    }
}

static bool v2_egl_open(Voodoo2GL *v)
{
    void *(*eglGetProcAddress)(const char *);
    EGLDisplay (*eglGetPlatformDisplay)(EGLenum, void *, const EGLint *);
    EGLBoolean (*eglInitialize)(EGLDisplay, EGLint *, EGLint *);
    EGLBoolean (*eglBindAPI)(EGLenum);
    EGLContext (*eglCreateContext)(EGLDisplay, EGLConfig, EGLContext,
                                   const EGLint *);
    EGLBoolean (*eglDestroyContext)(EGLDisplay, EGLContext);
    EGLBoolean (*eglMakeCurrent)(EGLDisplay, EGLSurface, EGLSurface,
                                 EGLContext);
    const char *(*eglQueryString)(EGLDisplay, EGLint);
    EGLint (*eglGetError)(void);
    EGLBoolean (*eglQueryDevicesEXT)(EGLint, EGLDeviceEXT *, EGLint *);
    const char *(*eglQueryDeviceStringEXT)(EGLDeviceEXT, EGLint);

    static const EGLint gl_core_attr[] = {
        EGL_CONTEXT_MAJOR_VERSION, 3,
        EGL_CONTEXT_MINOR_VERSION, 3,
        EGL_CONTEXT_OPENGL_PROFILE_MASK, EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT,
        EGL_NONE
    };
    static const EGLint gles_attr[] = {
        EGL_CONTEXT_MAJOR_VERSION, 3,
        EGL_CONTEXT_MINOR_VERSION, 0,
        EGL_NONE
    };

    const char *ext, *want, *allow_sw, *rend;
    const char *picked_node = "default";
    EGLint major = 0, minor = 0;
    bool sw_ok;

    v->lib_egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!v->lib_egl) {
        snprintf(v->info, sizeof(v->info), "libEGL.so.1 not available");
        return false;
    }

    *(void **)&eglGetProcAddress = dlsym(v->lib_egl, "eglGetProcAddress");
    *(void **)&eglInitialize = dlsym(v->lib_egl, "eglInitialize");
    *(void **)&eglBindAPI = dlsym(v->lib_egl, "eglBindAPI");
    *(void **)&eglCreateContext = dlsym(v->lib_egl, "eglCreateContext");
    *(void **)&eglDestroyContext = dlsym(v->lib_egl, "eglDestroyContext");
    *(void **)&eglMakeCurrent = dlsym(v->lib_egl, "eglMakeCurrent");
    *(void **)&eglQueryString = dlsym(v->lib_egl, "eglQueryString");
    *(void **)&eglGetError = dlsym(v->lib_egl, "eglGetError");

    if (!eglGetProcAddress || !eglInitialize || !eglBindAPI ||
        !eglCreateContext || !eglMakeCurrent || !eglQueryString) {
        snprintf(v->info, sizeof(v->info), "libEGL.so.1 lacks core entry points");
        goto fail;
    }

    want = getenv("RETROBOOT_EGL_RENDER_NODE");
    if (want && !*want) {
        want = NULL;
    }
    allow_sw = getenv("RETROBOOT_ALLOW_SW_GL");
    sw_ok = allow_sw && !strcmp(allow_sw, "1");

    ext = eglQueryString(NULL, EGL_EXTENSIONS);
    *(void **)&eglGetPlatformDisplay =
        eglGetProcAddress("eglGetPlatformDisplayEXT");

    if (v2_ext_has(ext, "EGL_EXT_platform_base") &&
        v2_ext_has(ext, "EGL_EXT_platform_device") &&
        v2_ext_has(ext, "EGL_EXT_device_enumeration") &&
        eglGetPlatformDisplay) {
        EGLDeviceEXT devs[32], picked = NULL, sw_picked = NULL;
        EGLint ndevs = 0;

        *(void **)&eglQueryDevicesEXT =
            eglGetProcAddress("eglQueryDevicesEXT");
        *(void **)&eglQueryDeviceStringEXT =
            eglGetProcAddress("eglQueryDeviceStringEXT");
        if (!eglQueryDevicesEXT || !eglQueryDeviceStringEXT ||
            !eglQueryDevicesEXT(32, devs, &ndevs) || ndevs <= 0) {
            snprintf(v->info, sizeof(v->info),
                     "eglQueryDevicesEXT returned no devices");
            goto fail;
        }
        for (EGLint i = 0; i < ndevs; i++) {
            const char *dext =
                eglQueryDeviceStringEXT(devs[i], EGL_EXTENSIONS);
            const char *node = NULL;
            bool is_sw;

            if (!dext) {
                continue;
            }
            is_sw = v2_ext_has(dext, "EGL_MESA_device_software");
            if (is_sw && !sw_ok) {
                continue;
            }
            if (v2_ext_has(dext, "EGL_EXT_device_drm_render_node")) {
                node = eglQueryDeviceStringEXT(devs[i],
                                               EGL_DRM_RENDER_NODE_FILE_EXT);
            }
            if ((!node || !*node) &&
                v2_ext_has(dext, "EGL_EXT_device_drm")) {
                node = eglQueryDeviceStringEXT(devs[i],
                                               EGL_DRM_DEVICE_FILE_EXT);
            }
            if (want) {
                if (!is_sw && node && !strcmp(node, want)) {
                    picked = devs[i];
                    picked_node = node;
                    break;
                }
            } else if (is_sw) {
                if (!sw_picked) {
                    sw_picked = devs[i];
                }
            } else if (node && *node) {
                picked = devs[i];
                picked_node = node;
                break;
            } else if (!picked) {
                picked = devs[i];
            }
        }
        if (!picked && !want && sw_ok && sw_picked) {
            picked = sw_picked;
            picked_node = "software";
        }
        if (!picked) {
            if (want) {
                snprintf(v->info, sizeof(v->info),
                         "EGL render node %.80s not found", want);
            } else {
                snprintf(v->info, sizeof(v->info),
                         "no hardware DRM render node EGL device found");
            }
            goto fail;
        }
        v->dpy = eglGetPlatformDisplay(EGL_PLATFORM_DEVICE_EXT, picked, NULL);
    } else if (!want && v2_ext_has(ext, "EGL_MESA_platform_surfaceless") &&
               eglGetPlatformDisplay) {
        v->dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA,
                                       NULL, NULL);
        picked_node = "surfaceless";
    } else {
        snprintf(v->info, sizeof(v->info),
                 want ? "EGL lacks EGL_EXT_platform_device for %.80s"
                      : "EGL has no device or surfaceless platform",
                 want ? want : "");
        goto fail;
    }

    if (!v->dpy || !eglInitialize(v->dpy, &major, &minor)) {
        snprintf(v->info, sizeof(v->info), "eglInitialize failed (0x%x)",
                 eglGetError ? eglGetError() : 0);
        goto fail;
    }
    ext = eglQueryString(v->dpy, EGL_EXTENSIONS);
    if (!v2_ext_has(ext, "EGL_KHR_surfaceless_context") ||
        !v2_ext_has(ext, "EGL_KHR_no_config_context")) {
        snprintf(v->info, sizeof(v->info),
                 "EGL lacks surfaceless/no-config contexts");
        goto fail;
    }

    /* Try Desktop OpenGL 3.3 Core via libOpenGL.so.0 first, fallback GLES3 */
    v->lib_gl = dlopen("libOpenGL.so.0", RTLD_NOW | RTLD_LOCAL);
    if (v->lib_gl && eglBindAPI(EGL_OPENGL_API)) {
        v->ctx = eglCreateContext(v->dpy, NULL, NULL, gl_core_attr);
        if (v->ctx) {
            v->is_gles = false;
        }
    }
    if (!v->ctx) {
        if (v->lib_gl) {
            dlclose(v->lib_gl);
            v->lib_gl = NULL;
        }
        v->lib_gl = dlopen("libGLESv2.so.2", RTLD_NOW | RTLD_LOCAL);
        if (!v->lib_gl) {
            snprintf(v->info, sizeof(v->info),
                     "neither libOpenGL.so.0 nor libGLESv2.so.2 available");
            goto fail;
        }
        if (!eglBindAPI(EGL_OPENGL_ES_API)) {
            snprintf(v->info, sizeof(v->info), "no OpenGL ES API");
            goto fail;
        }
        v->ctx = eglCreateContext(v->dpy, NULL, NULL, gles_attr);
        if (!v->ctx) {
            snprintf(v->info, sizeof(v->info),
                     "no OpenGL 3.3 / GLES 3.0 context (0x%x)",
                     eglGetError ? eglGetError() : 0);
            goto fail;
        }
        v->is_gles = true;
    }

    if (!eglMakeCurrent(v->dpy, NULL, NULL, v->ctx)) {
        snprintf(v->info, sizeof(v->info), "eglMakeCurrent failed (0x%x)",
                 eglGetError ? eglGetError() : 0);
        if (eglDestroyContext) {
            eglDestroyContext(v->dpy, v->ctx);
            v->ctx = NULL;
        }
        goto fail;
    }

#define LOAD_GL(ret, name, args) \
    *(void **)&v->gl.name = v2_gl_sym(v->lib_gl, eglGetProcAddress, "gl" #name); \
    if (!v->gl.name) { \
        snprintf(v->info, sizeof(v->info), "missing gl" #name); \
        goto fail; \
    }
    V2GL_FUNCS(LOAD_GL)
#undef LOAD_GL

    rend = (const char *)v->gl.GetString(GL_RENDERER);
    if (rend && !sw_ok && v2_renderer_is_sw(rend)) {
        snprintf(v->info, sizeof(v->info),
                 "software GL renderer rejected: %.80s", rend);
        goto fail;
    }
    snprintf(v->info, sizeof(v->info), "EGL %d.%d (%s), %s %s; %s",
             major, minor, picked_node,
             v->is_gles ? "GLES3" : "GL3.3",
             (const char *)v->gl.GetString(GL_VERSION),
             rend ? rend : "?");
    return true;

fail:
    v2_egl_close(v);
    return false;
}

static const char *v2_vs_src =
    "layout(location=0) in vec4 a_pos;\n"
    "layout(location=1) in vec4 a_col;\n"
    "layout(location=2) in vec4 a_tex0;\n"
    "layout(location=3) in vec4 a_tex1;\n"
    "uniform vec2 u_fbsize;\n"
    "out vec4 v_col;\n"
    "out vec4 v_tex0;\n"
    "out vec4 v_tex1;\n"
    "out float v_z;\n"
    "out float v_oow;\n"
    "void main() {\n"
    "    float x_ndc = (a_pos.x / (u_fbsize.x * 0.5)) - 1.0;\n"
    "    float y_ndc = (a_pos.y / (u_fbsize.y * 0.5)) - 1.0;\n"
    "    float z_ndc = clamp(a_pos.z / 65535.0, 0.0, 1.0) * 2.0 - 1.0;\n"
    "    gl_Position = vec4(x_ndc, y_ndc, z_ndc, 1.0);\n"
    "    v_col = a_col;\n"
    "    v_tex0 = a_tex0;\n"
    "    v_tex1 = a_tex1;\n"
    "    v_z = a_pos.z;\n"
    "    v_oow = a_pos.w;\n"
    "}\n";

static const char *v2_fs_inputs =
    "in vec4 v_col;\n"
    "in vec4 v_tex0;\n"
    "in vec4 v_tex1;\n"
    "in float v_z;\n"
    "in float v_oow;\n"
    "uniform int u_fbz_cp;\n"
    "uniform int u_fbz_mode;\n"
    "uniform int u_alpha_mode;\n"
    "uniform int u_fog_mode;\n"
    "uniform vec4 u_color0;\n"
    "uniform vec4 u_color1;\n"
    "uniform vec4 u_fog_color;\n"
    "uniform vec4 u_chroma_key;\n"
    "uniform int u_za_color;\n"
    "uniform int u_tex_en;\n"
    "uniform int u_tex_mode0;\n"
    "uniform int u_tex_mode1;\n"
    "uniform vec2 u_tex_scale0;\n"
    "uniform vec2 u_tex_scale1;\n"
    "uniform sampler2D u_tex0;\n"
    "uniform sampler2D u_tex1;\n"
    "uniform float u_fog_table[64];\n"
    "uniform float u_fog_delta[64];\n"
    "out vec4 frag_color;\n";

static const char *v2_fs_src =
    "vec4 v2_tmu_combine(int mode, vec4 tlocal, vec4 tother) {\n"
    "    vec3 co = ((mode & (1 << 12)) != 0) ? vec3(0.0) : tother.rgb;\n"
    "    if ((mode & (1 << 13)) != 0) co -= tlocal.rgb;\n"
    "    int ms = (mode >> 14) & 7;\n"
    "    vec3 fac = (ms == 1) ? tlocal.rgb : (ms == 2) ? vec3(tother.a) :\n"
    "               (ms == 3) ? vec3(tlocal.a) : (ms == 5) ? vec3(0.0) : vec3(0.0);\n"
    "    if ((mode & (1 << 17)) == 0) fac = vec3(1.0) - fac;\n"
    "    vec3 crgb = co * fac;\n"
    "    if ((mode & (1 << 18)) != 0) crgb += tlocal.rgb;\n"
    "    if ((mode & (1 << 19)) != 0) crgb += vec3(tlocal.a);\n"
    "    crgb = clamp(crgb, 0.0, 1.0);\n"
    "    if ((mode & (1 << 20)) != 0) crgb = vec3(1.0) - crgb;\n"
    "\n"
    "    float ao = ((mode & (1 << 21)) != 0) ? 0.0 : tother.a;\n"
    "    if ((mode & (1 << 22)) != 0) ao -= tlocal.a;\n"
    "    int ams = (mode >> 23) & 7;\n"
    "    float afac = (ams == 1 || ams == 3) ? tlocal.a : (ams == 2) ? tother.a : 0.0;\n"
    "    if ((mode & (1 << 26)) == 0) afac = 1.0 - afac;\n"
    "    float ca = ao * afac;\n"
    "    if ((mode & (1 << 27)) != 0 || (mode & (1 << 28)) != 0) ca += tlocal.a;\n"
    "    ca = clamp(ca, 0.0, 1.0);\n"
    "    if ((mode & (1 << 29)) != 0) ca = 1.0 - ca;\n"
    "    return vec4(crgb, ca);\n"
    "}\n"
    "\n"
    "void main() {\n"
    "    vec4 tex = vec4(1.0);\n"
    "    if ((u_fbz_cp & (1 << 27)) != 0) {\n"
    "        vec4 t1 = vec4(0.0);\n"
    "        if ((u_tex_en & 2) != 0) {\n"
    "            vec2 uv1 = ((u_tex_mode1 & 1) != 0) ? (v_tex1.xy / max(v_tex1.w, 1e-9)) : v_tex1.xy;\n"
    "            t1 = v2_tmu_combine(u_tex_mode1, texture(u_tex1, uv1 / max(u_tex_scale1, vec2(1.0))), vec4(0.0));\n"
    "        }\n"
    "        if ((u_tex_en & 1) != 0) {\n"
    "            vec2 uv0 = ((u_tex_mode0 & 1) != 0) ? (v_tex0.xy / max(v_tex0.w, 1e-9)) : v_tex0.xy;\n"
    "            vec4 t0 = texture(u_tex0, uv0 / max(u_tex_scale0, vec2(1.0)));\n"
    "            tex = v2_tmu_combine(u_tex_mode0, t0, t1);\n"
    "        } else if ((u_tex_en & 2) != 0) {\n"
    "            tex = t1;\n"
    "        }\n"
    "    }\n"
    "    int rgb_sel = u_fbz_cp & 3;\n"
    "    int a_sel = (u_fbz_cp >> 2) & 3;\n"
    "    int cc_local = (u_fbz_cp >> 4) & 1;\n"
    "    int cca_local = (u_fbz_cp >> 5) & 3;\n"
    "    vec3 c_other = (rgb_sel == 0) ? v_col.rgb : (rgb_sel == 1) ? tex.rgb : u_color1.rgb;\n"
    "    vec3 c_local = ((u_fbz_cp & (1 << 7)) != 0 && tex.a >= 0.5) ? u_color0.rgb : ((cc_local == 0) ? v_col.rgb : u_color0.rgb);\n"
    "    float a_other = (a_sel == 0) ? v_col.a : (a_sel == 1) ? tex.a : u_color1.a;\n"
    "    float a_local = (cca_local == 0) ? v_col.a : (cca_local == 1) ? u_color0.a : clamp(v_z / 65535.0, 0.0, 1.0);\n"
    "    vec3 rgb = c_other;\n"
    "    int m_sel = (u_fbz_cp >> 10) & 7;\n"
    "    if ((u_fbz_cp & (1 << 8)) != 0) rgb = vec3(0.0);\n"
    "    if ((u_fbz_cp & (1 << 9)) != 0) rgb -= c_local;\n"
    "    vec3 fac = (m_sel == 1) ? c_local : (m_sel == 2) ? vec3(a_other) :\n"
    "               (m_sel == 3) ? vec3(a_local) : (m_sel == 4) ? vec3(tex.a) :\n"
    "               (m_sel == 5) ? tex.rgb : vec3(0.0);\n"
    "    if ((u_fbz_cp & (1 << 13)) == 0) fac = vec3(1.0) - fac;\n"
    "    rgb *= fac;\n"
    "    if ((u_fbz_cp & (1 << 14)) != 0) rgb += c_local;\n"
    "    if ((u_fbz_cp & (1 << 15)) != 0) rgb += vec3(a_local);\n"
    "    rgb = clamp(rgb, 0.0, 1.0);\n"
    "    if ((u_fbz_cp & (1 << 16)) != 0) rgb = vec3(1.0) - rgb;\n"
    "    if ((u_fbz_mode & 2) != 0) {\n"
    "        vec3 diff = abs(rgb - u_chroma_key.rgb);\n"
    "        if (all(lessThan(diff, vec3(0.04)))) discard;\n"
    "    }\n"
    "    float alpha = a_other;\n"
    "    int am_sel = (u_fbz_cp >> 19) & 7;\n"
    "    if ((u_fbz_cp & (1 << 17)) != 0) alpha = 0.0;\n"
    "    if ((u_fbz_cp & (1 << 18)) != 0) alpha -= a_local;\n"
    "    float afac = (am_sel == 1 || am_sel == 3) ? a_local : (am_sel == 2) ? a_other :\n"
    "                 (am_sel == 4) ? tex.a : 0.0;\n"
    "    if ((u_fbz_cp & (1 << 22)) == 0) afac = 1.0 - afac;\n"
    "    alpha *= afac;\n"
    "    if ((u_fbz_cp & (1 << 23)) != 0 || (u_fbz_cp & (1 << 24)) != 0) alpha += a_local;\n"
    "    alpha = clamp(alpha, 0.0, 1.0);\n"
    "    if ((u_fbz_cp & (1 << 25)) != 0) alpha = 1.0 - alpha;\n"
    "    if ((u_alpha_mode & 1) != 0) {\n"
    "        int af = (u_alpha_mode >> 1) & 7;\n"
    "        float aref = float((u_alpha_mode >> 24) & 255) / 255.0;\n"
    "        bool pass = (af == 1) ? (alpha < aref) : (af == 2) ? (alpha == aref) :\n"
    "                    (af == 3) ? (alpha <= aref) : (af == 4) ? (alpha > aref) :\n"
    "                    (af == 5) ? (alpha != aref) : (af == 6) ? (alpha >= aref) :\n"
    "                    (af == 7);\n"
    "        if (!pass) discard;\n"
    "    }\n"
    "    float w_eye = clamp(1.0 / max(v_oow, 1e-6), 1.0, 65535.99);\n"
    "    float exp4 = floor(log2(w_eye));\n"
    "    float w16_01 = clamp((exp4 + ((w_eye * exp2(-exp4)) - 1.0)) / 16.0, 0.0, 1.0);\n"
    "    float depth = ((u_fbz_mode & (1 << 3)) != 0) ? w16_01 : clamp(v_z / 65535.0, 0.0, 1.0);\n"
    "    if ((u_fbz_mode & (1 << 16)) != 0) {\n"
    "        int zb = u_za_color & 0xffff;\n"
    "        if (zb >= 32768) zb -= 65536;\n"
    "        depth = clamp(depth + float(zb) / 65535.0, 0.0, 1.0);\n"
    "    }\n"
    "    gl_FragDepth = depth;\n"
    "    if ((u_fog_mode & 1) != 0) {\n"
    "        float fog_f = 0.0;\n"
    "        if ((u_fog_mode & 32) != 0) {\n"
    "            fog_f = 1.0;\n"
    "        } else if ((u_fog_mode & 8) != 0) {\n"
    "            fog_f = 1.0 - clamp(v_col.a, 0.0, 1.0);\n"
    "        } else if ((u_fog_mode & 16) != 0) {\n"
    "            fog_f = clamp(v_z / 65535.0, 0.0, 1.0);\n"
    "        } else {\n"
    "            float fpos = w16_01 * 64.0;\n"
    "            int fi = int(clamp(floor(fpos), 0.0, 63.0));\n"
    "            float ff = clamp(fpos - float(fi), 0.0, 1.0);\n"
    "            fog_f = clamp(u_fog_table[fi] + u_fog_delta[fi] * ff, 0.0, 1.0);\n"
    "        }\n"
    "        vec3 fsrc = ((u_fog_mode & 4) != 0) ? (rgb * (1.0 - fog_f)) : rgb;\n"
    "        rgb = ((u_fog_mode & 2) != 0) ? (fsrc + u_fog_color.rgb) : mix(fsrc, u_fog_color.rgb, fog_f);\n"
    "    }\n"
    "    frag_color = vec4(clamp(rgb, 0.0, 1.0), clamp(alpha, 0.0, 1.0));\n"
    "}\n";

static GLuint v2_compile_shader(Voodoo2GL *v, GLenum type, const char *body)
{
    const char *hdr = v->is_gles ?
        "#version 300 es\nprecision highp float;\nprecision highp int;\n" :
        "#version 330 core\n";
    const char *srcs[2] = { hdr, body };
    GLuint sh = v->gl.CreateShader(type);
    GLint ok = 0;

    v->gl.ShaderSource(sh, 2, srcs, NULL);
    v->gl.CompileShader(sh);
    v->gl.GetShaderiv(sh, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[512];
        v->gl.GetShaderInfoLog(sh, sizeof(log), NULL, log);
        warn_report("voodoo2: shader compile failed: %s", log);
        v->gl.DeleteShader(sh);
        return 0;
    }
    return sh;
}

static bool v2_link(Voodoo2GL *v, V2Program *p, const char *defines)
{
    g_autofree char *fs_src = g_strconcat(v2_fs_inputs, defines, v2_fs_src, NULL);
    GLuint vs = v2_compile_shader(v, GL_VERTEX_SHADER, v2_vs_src);
    GLuint fs = v2_compile_shader(v, GL_FRAGMENT_SHADER, fs_src);
    GLint ok = 0;

    if (!vs || !fs) {
        if (vs) {
            v->gl.DeleteShader(vs);
        }
        if (fs) {
            v->gl.DeleteShader(fs);
        }
        return false;
    }
    p->prog = v->gl.CreateProgram();
    v->gl.AttachShader(p->prog, vs);
    v->gl.AttachShader(p->prog, fs);
    v->gl.LinkProgram(p->prog);
    v->gl.DeleteShader(vs);
    v->gl.DeleteShader(fs);
    v->gl.GetProgramiv(p->prog, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[512];
        v->gl.GetProgramInfoLog(p->prog, sizeof(log), NULL, log);
        warn_report("voodoo2: program link failed: %s", log);
        v->gl.DeleteProgram(p->prog);
        p->prog = 0;
        return false;
    }

    p->u_fbsize = v->gl.GetUniformLocation(p->prog, "u_fbsize");
    p->u_fbz_cp = v->gl.GetUniformLocation(p->prog, "u_fbz_cp");
    p->u_fbz_mode = v->gl.GetUniformLocation(p->prog, "u_fbz_mode");
    p->u_alpha_mode = v->gl.GetUniformLocation(p->prog, "u_alpha_mode");
    p->u_fog_mode = v->gl.GetUniformLocation(p->prog, "u_fog_mode");
    p->u_color0 = v->gl.GetUniformLocation(p->prog, "u_color0");
    p->u_color1 = v->gl.GetUniformLocation(p->prog, "u_color1");
    p->u_fog_color = v->gl.GetUniformLocation(p->prog, "u_fog_color");
    p->u_chroma_key = v->gl.GetUniformLocation(p->prog, "u_chroma_key");
    p->u_za_color = v->gl.GetUniformLocation(p->prog, "u_za_color");
    p->u_tex_en = v->gl.GetUniformLocation(p->prog, "u_tex_en");
    p->u_tex_mode0 = v->gl.GetUniformLocation(p->prog, "u_tex_mode0");
    p->u_tex_mode1 = v->gl.GetUniformLocation(p->prog, "u_tex_mode1");
    p->u_tex_scale0 = v->gl.GetUniformLocation(p->prog, "u_tex_scale0");
    p->u_tex_scale1 = v->gl.GetUniformLocation(p->prog, "u_tex_scale1");
    p->u_tex0 = v->gl.GetUniformLocation(p->prog, "u_tex0");
    p->u_tex1 = v->gl.GetUniformLocation(p->prog, "u_tex1");
    p->u_fog_table = v->gl.GetUniformLocation(p->prog, "u_fog_table");
    p->u_fog_delta = v->gl.GetUniformLocation(p->prog, "u_fog_delta");

    return true;
}

static bool v2_init_resources(Voodoo2GL *v)
{
    if (!v2_link(v, &v->generic, "")) {
        return false;
    }

    v->gl.GenVertexArrays(1, &v->vao);
    v->gl.GenBuffers(1, &v->vbo);
    v->gl.BindVertexArray(v->vao);
    v->gl.BindBuffer(GL_ARRAY_BUFFER, v->vbo);
    v->gl.EnableVertexAttribArray(0);
    v->gl.VertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float),
                              (void *)0);
    v->gl.EnableVertexAttribArray(1);
    v->gl.VertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float),
                              (void *)(4 * sizeof(float)));
    v->gl.EnableVertexAttribArray(2);
    v->gl.VertexAttribPointer(2, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float),
                              (void *)(8 * sizeof(float)));
    v->gl.EnableVertexAttribArray(3);
    v->gl.VertexAttribPointer(3, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float),
                              (void *)(12 * sizeof(float)));
    v->gl.GenFramebuffers(2, v->fbo);
    v->gl.GenTextures(2, v->color_tex);
    v->gl.GenRenderbuffers(1, &v->depth_rb);
    v->front_idx = 0;
    v->back_idx = 1;
    return true;
}

static void v2_ensure_fb(Voodoo2GL *v, uint16_t w, uint16_t h)
{
    if (!w || !h) {
        return;
    }
    if (v->fb_w == w && v->fb_h == h) {
        return;
    }
    v->fb_w = w;
    v->fb_h = h;
    v->gl.BindRenderbuffer(GL_RENDERBUFFER, v->depth_rb);
    v->gl.RenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT24, w, h);
    for (int i = 0; i < 2; i++) {
        v->gl.BindTexture(GL_TEXTURE_2D, v->color_tex[i]);
        v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        v->gl.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA,
                         GL_UNSIGNED_BYTE, NULL);
        v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[i]);
        v->gl.FramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                   GL_TEXTURE_2D, v->color_tex[i], 0);
        v->gl.FramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                      GL_RENDERBUFFER, v->depth_rb);
        v->gl.ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
        v->gl.ClearDepthf(1.0f);
        v->gl.Clear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    }
}

static GLenum v2_gl_cmp(uint32_t fn)
{
    static const GLenum tbl[8] = {
        GL_NEVER, GL_LESS, GL_EQUAL, GL_LEQUAL,
        GL_GREATER, GL_NOTEQUAL, GL_GEQUAL, GL_ALWAYS
    };
    return tbl[fn & 7];
}

static GLenum v2_gl_blend(uint32_t fac, bool is_src)
{
    switch (fac & 0xf) {
    case 0: return GL_ZERO;
    case 1: return GL_SRC_ALPHA;
    case 2: return is_src ? GL_DST_COLOR : GL_SRC_COLOR;
    case 3: return GL_DST_ALPHA;
    case 4: return GL_ONE;
    case 5: return GL_ONE_MINUS_SRC_ALPHA;
    case 6: return is_src ? GL_ONE_MINUS_DST_COLOR : GL_ONE_MINUS_SRC_COLOR;
    case 7: return GL_ONE_MINUS_DST_ALPHA;
    case 15: return is_src ? GL_SRC_ALPHA_SATURATE : GL_ONE;
    default: return is_src ? GL_ONE : GL_ZERO;
    }
}

static GLuint v2_bind_tex(Voodoo2GL *v, int tmu_idx, uint32_t base,
                          uint32_t fmt, uint32_t tlod, uint32_t gen,
                          uint16_t w, uint16_t h, const uint32_t *rgba)
{
    V2TexEntry *slot = NULL;
    uint64_t best_lru = UINT64_MAX;
    GLenum min_f, mag_f;
    GLenum ws, wt;

    for (int i = 0; i < V2_MAX_TEX_CACHE; i++) {
        V2TexEntry *e = &v->texs[i];
        if (e->valid && e->tmu == tmu_idx && e->base == base &&
            e->fmt == fmt && e->tlod == tlod && e->gen == gen &&
            e->w == w && e->h == h) {
            e->lru = ++v->tick;
            return e->tex;
        }
        if (!e->valid && !slot) {
            slot = e;
        } else if (e->lru < best_lru && (!slot || slot->valid)) {
            best_lru = e->lru;
            slot = e;
        }
    }
    if (!slot) {
        slot = &v->texs[0];
    }
    if (!slot->tex) {
        v->gl.GenTextures(1, &slot->tex);
    }
    if (!rgba) {
        return slot->tex;
    }
    slot->valid = true;
    slot->tmu = tmu_idx;
    slot->base = base;
    slot->fmt = fmt;
    slot->tlod = tlod;
    slot->gen = gen;
    slot->w = w;
    slot->h = h;
    slot->lru = ++v->tick;

    v->gl.BindTexture(GL_TEXTURE_2D, slot->tex);
    min_f = (fmt & 0x02u) ? GL_LINEAR : GL_NEAREST;
    mag_f = (fmt & 0x04u) ? GL_LINEAR : GL_NEAREST;
    ws = (fmt & 0x40u) ? GL_CLAMP_TO_EDGE : GL_REPEAT;
    wt = (fmt & 0x80u) ? GL_CLAMP_TO_EDGE : GL_REPEAT;
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, min_f);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, mag_f);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, ws);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, wt);
    v->gl.PixelStorei(GL_UNPACK_ALIGNMENT, 4);
    v->gl.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA,
                     GL_UNSIGNED_BYTE, rgba);
    qatomic_inc(&v->tex_uploads);
    return slot->tex;
}

static void v2_unpack_rgb565_color(uint32_t c, float out[4])
{
    uint8_t r = (c >> 16) & 0xff;
    uint8_t g = (c >> 8) & 0xff;
    uint8_t b = c & 0xff;
    uint8_t a = (c >> 24) & 0xff;
    out[0] = r / 255.0f;
    out[1] = g / 255.0f;
    out[2] = b / 255.0f;
    out[3] = a / 255.0f;
}

/*
 * Specialize the existing shader after a combination has proven hot.
 * Keep the number of link operations bounded even for constant churn.
 * GLSL names are defined after the uniforms so only uses are replaced.
 */
static V2Program *v2_select_program(Voodoo2GL *v, const Voodoo2DrawState *st,
                                    int tex_en)
{
    /*
     * Only include bits read by v2_fs_src. Apply the fixed-function
     * state (e.g. blend factors) separately on every draw.
     */
    const uint32_t key[7] = {
        st->fbz_color_path & 0x0fffffffu,
        st->fbz_mode & 0x1000au,
        (st->alpha_mode & 1) ? st->alpha_mode & 0xff00000fu : 0,
        (st->fog_mode & 1) ? st->fog_mode & 63 : 0,
        tex_en,
        (tex_en & 1) ? st->tex_mode[0] & 0x3ffff001u : 0,
        (tex_en & 2) ? st->tex_mode[1] & 0x3ffff001u : 0,
    };

#if !defined(__x86_64__)
    /* Keep the existing single shader on ARM hosts. */
    return &v->generic;
#endif
    for (unsigned i = 0; i < v->used; i++) {
        V2Variant *variant = &v->variants[i];

        if (memcmp(variant->key, key, sizeof(key))) {
            continue;
        }
        if (variant->uses < 256 && ++variant->uses == 256 &&
            v->attempts < 12) {
            g_autofree char *src = g_strdup_printf(
                "#define u_fbz_cp int(0x%xu)\n"
                "#define u_fbz_mode int(0x%xu)\n"
                "#define u_alpha_mode int(0x%xu)\n"
                "#define u_fog_mode int(0x%xu)\n"
                "#define u_tex_en int(0x%xu)\n"
                "#define u_tex_mode0 int(0x%xu)\n"
                "#define u_tex_mode1 int(0x%xu)\n",
                key[0], key[1], key[2], key[3], key[4], key[5], key[6]);

            v->attempts++;
            if (v2_link(v, &variant->program, src)) {
                qatomic_inc(&v->compiled);
            }
        }
        return variant->program.prog ? &variant->program : &v->generic;
    }
    if (v->used < ARRAY_SIZE(v->variants)) {
        V2Variant *variant = &v->variants[v->used++];

        memcpy(variant->key, key, sizeof(key));
        variant->uses = 1;
    }
    return &v->generic;
}

static void v2_exec_draw(Voodoo2GL *v, V2Cmd *cmd)
{
    const Voodoo2DrawState *st = &cmd->st;
    uint32_t target = (st->fbz_mode >> 14) & 3;
    int fbo_idx = (target == 0) ? v->front_idx : v->back_idx;
    float vbuf[V2_BATCH_TRIS * 3 * 16];
    float c0[4], c1[4], fc[4], ck[4], fogt[64], fogd[64];
    int tex_en = 0;
    V2Program *p;

    v2_ensure_fb(v, st->width, st->height);
    if (!v->fb_w || !v->fb_h) {
        return;
    }
    v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[fbo_idx]);
    v->gl.Viewport(0, 0, v->fb_w, v->fb_h);

    if (st->fbz_mode & 1) {
        int x0 = (st->clip_lr >> 16) & 0x3ff;
        int x1 = st->clip_lr & 0x3ff;
        int y0 = (st->clip_tb >> 16) & 0x3ff;
        int y1 = st->clip_tb & 0x3ff;
        if (st->fbz_mode & (1u << 17)) {
            int ny0 = (int)v->fb_h - y1;
            int ny1 = (int)v->fb_h - y0;
            y0 = ny0;
            y1 = ny1;
        }
        v->gl.Enable(GL_SCISSOR_TEST);
        v->gl.Scissor(x0, y0, MAX(0, x1 - x0), MAX(0, y1 - y0));
    } else {
        v->gl.Disable(GL_SCISSOR_TEST);
    }

    if (st->fbz_mode & (1u << 4)) {
        v->gl.Enable(GL_DEPTH_TEST);
        v->gl.DepthFunc(v2_gl_cmp((st->fbz_mode >> 5) & 7));
    } else if (st->fbz_mode & (1u << 10)) {
        v->gl.Enable(GL_DEPTH_TEST);
        v->gl.DepthFunc(GL_ALWAYS);
    } else {
        v->gl.Disable(GL_DEPTH_TEST);
    }
    v->gl.DepthMask((st->fbz_mode & (1u << 10)) ? GL_TRUE : GL_FALSE);
    if (st->fbz_mode & (1u << 9)) {
        v->gl.ColorMask(GL_TRUE, GL_TRUE, GL_TRUE,
                        (st->fbz_mode & (1u << 11)) ? GL_TRUE : GL_FALSE);
    } else {
        v->gl.ColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE);
    }

    if (st->alpha_mode & (1u << 4)) {
        v->gl.Enable(GL_BLEND);
        v->gl.BlendFuncSeparate(
            v2_gl_blend((st->alpha_mode >> 8) & 0xf, true),
            v2_gl_blend((st->alpha_mode >> 12) & 0xf, false),
            v2_gl_blend((st->alpha_mode >> 16) & 0xf, true),
            v2_gl_blend((st->alpha_mode >> 20) & 0xf, false));
    } else {
        v->gl.Disable(GL_BLEND);
    }

    for (int t = 0; t < 2; t++) {
        if ((st->fbz_color_path & (1u << 27)) && cmd->tex_up[t].valid &&
            (cmd->tex_up[t].rgba || cmd->tex_up[t].reused)) {
            tex_en |= 1 << t;
        }
    }
    p = v2_select_program(v, st, tex_en);

    v->gl.UseProgram(p->prog);
    v->gl.Uniform2f(p->u_fbsize, (float)v->fb_w, (float)v->fb_h);
    v->gl.Uniform1i(p->u_fbz_cp, (GLint)st->fbz_color_path);
    v->gl.Uniform1i(p->u_fbz_mode, (GLint)st->fbz_mode);
    v->gl.Uniform1i(p->u_alpha_mode, (GLint)st->alpha_mode);
    v->gl.Uniform1i(p->u_fog_mode, (GLint)st->fog_mode);

    v2_unpack_rgb565_color(st->color0, c0);
    v2_unpack_rgb565_color(st->color1, c1);
    v2_unpack_rgb565_color(st->fog_color, fc);
    v2_unpack_rgb565_color(st->chroma_key, ck);
    v->gl.Uniform4f(p->u_color0, c0[0], c0[1], c0[2], c0[3]);
    v->gl.Uniform4f(p->u_color1, c1[0], c1[1], c1[2], c1[3]);
    v->gl.Uniform4f(p->u_fog_color, fc[0], fc[1], fc[2], fc[3]);
    v->gl.Uniform4f(p->u_chroma_key, ck[0], ck[1], ck[2], ck[3]);
    v->gl.Uniform1i(p->u_za_color, (GLint)st->za_color);
    for (int i = 0; i < 64; i++) {
        fogt[i] = st->fog_table[i] / 255.0f;
        fogd[i] = st->fog_delta[i] / 255.0f;
    }
    v->gl.Uniform1fv(p->u_fog_table, 64, fogt);
    v->gl.Uniform1fv(p->u_fog_delta, 64, fogd);

    if (st->fbz_color_path & (1u << 27)) {
        for (int t = 0; t < 2; t++) {
            if (tex_en & (1 << t)) {
                /* Cache misses upload on the active unit. A second texture
                 * must not replace the first one for the whole batch. */
                v->gl.ActiveTexture(t == 0 ? GL_TEXTURE0 : GL_TEXTURE1);
                GLuint tx = v2_bind_tex(v, t, cmd->tex_up[t].base,
                                        cmd->tex_up[t].fmt, cmd->tex_up[t].tlod,
                                        cmd->tex_up[t].gen, cmd->tex_up[t].w,
                                        cmd->tex_up[t].h, cmd->tex_up[t].rgba);
                v->gl.BindTexture(GL_TEXTURE_2D, tx);
                v->gl.Uniform1i(t == 0 ? p->u_tex0 : p->u_tex1, t);
            }
        }
    }
    v->gl.Uniform1i(p->u_tex_en, tex_en);
    v->gl.Uniform1i(p->u_tex_mode0, (GLint)st->tex_mode[0]);
    v->gl.Uniform1i(p->u_tex_mode1, (GLint)st->tex_mode[1]);
    v->gl.Uniform2f(p->u_tex_scale0, cmd->tex_up[0].s_max, cmd->tex_up[0].t_max);
    v->gl.Uniform2f(p->u_tex_scale1, cmd->tex_up[1].s_max, cmd->tex_up[1].t_max);

    for (unsigned i = 0; i < cmd->nverts; i++) {
        float *o = vbuf + i * 16;
        const Voodoo2Vertex *vi = &cmd->v[i];
        o[0] = vi->x;
        o[1] = (st->fbz_mode & (1u << 17)) ? ((float)v->fb_h - vi->y) : vi->y;
        o[2] = vi->z;
        o[3] = vi->w;
        o[4] = vi->r / 255.0f;
        o[5] = vi->g / 255.0f;
        o[6] = vi->b / 255.0f;
        o[7] = vi->a / 255.0f;
        o[8] = vi->s0;
        o[9] = vi->t0;
        o[10] = 0.0f;
        o[11] = vi->w0;
        o[12] = vi->s1;
        o[13] = vi->t1;
        o[14] = 0.0f;
        o[15] = vi->w1;
    }

    v->gl.BindVertexArray(v->vao);
    v->gl.BindBuffer(GL_ARRAY_BUFFER, v->vbo);
    v->gl.BufferData(GL_ARRAY_BUFFER, cmd->nverts * 16 * sizeof(float),
                     vbuf, GL_DYNAMIC_DRAW);
    v->gl.DrawArrays(GL_TRIANGLES, 0, cmd->nverts);
    qatomic_add(&v->draws, cmd->nverts / 3);
    qatomic_inc(&v->batches);
}

static void v2_exec_fastfill(Voodoo2GL *v, const Voodoo2DrawState *st)
{
    uint32_t target = (st->fbz_mode >> 14) & 3;
    int fbo_idx = (target == 0) ? v->front_idx : v->back_idx;
    float c1[4];
    GLbitfield mask = 0;

    v2_ensure_fb(v, st->width, st->height);
    if (!v->fb_w || !v->fb_h) {
        return;
    }
    v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[fbo_idx]);
    v->gl.Viewport(0, 0, v->fb_w, v->fb_h);
    if (st->fbz_mode & 1) {
        int x0 = (st->clip_lr >> 16) & 0x3ff;
        int x1 = st->clip_lr & 0x3ff;
        int y0 = (st->clip_tb >> 16) & 0x3ff;
        int y1 = st->clip_tb & 0x3ff;
        if (st->fbz_mode & (1u << 17)) {
            int ny0 = (int)v->fb_h - y1;
            int ny1 = (int)v->fb_h - y0;
            y0 = ny0;
            y1 = ny1;
        }
        v->gl.Enable(GL_SCISSOR_TEST);
        v->gl.Scissor(x0, y0, MAX(0, x1 - x0), MAX(0, y1 - y0));
    } else {
        v->gl.Disable(GL_SCISSOR_TEST);
    }
    if (st->fbz_mode & (1u << 9)) {
        v2_unpack_rgb565_color(st->color1, c1);
        v->gl.ColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
        v->gl.ClearColor(c1[0], c1[1], c1[2], 1.0f);
        mask |= GL_COLOR_BUFFER_BIT;
    }
    if (st->fbz_mode & (1u << 10)) {
        v->gl.DepthMask(GL_TRUE);
        v->gl.ClearDepthf(CLAMP((float)(st->za_color & 0xffff) / 65535.0f,
                                0.0f, 1.0f));
        mask |= GL_DEPTH_BUFFER_BIT;
    }
    if (mask) {
        v->gl.Clear(mask);
    }
    qatomic_inc(&v->fastfills);
}

static void v2_exec_read_front(Voodoo2GL *v, V2Cmd *cmd)
{
    size_t npix = (size_t)cmd->w * cmd->h;

    v2_ensure_fb(v, cmd->w, cmd->h);
    v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[v->front_idx]);
    /* Client-memory ReadPixels completes before returning. Desktop GL
     * supports BGRA. Keep the portable RGBA path for OpenGL ES. */
    v->gl.PixelStorei(GL_PACK_ALIGNMENT, 4);
    v->gl.ReadPixels(0, 0, cmd->w, cmd->h, v->is_gles ? GL_RGBA : GL_BGRA,
                     GL_UNSIGNED_BYTE, cmd->pixels);
    if (v->is_gles) {
        for (size_t i = 0; i < npix; i++) {
            uint32_t rgba = cmd->pixels[i];
            cmd->pixels[i] = 0xff000000u | ((rgba & 255) << 16) |
                             (rgba & 0xff00) | ((rgba >> 16) & 255);
        }
    } else {
        for (size_t i = 0; i < npix; i++) {
            cmd->pixels[i] |= 0xff000000u;
        }
    }
    qatomic_inc(&v->readbacks);
    if (cmd->ok_out) {
        *cmd->ok_out = true;
    }
}

static void *v2_gl_thread(void *opaque)
{
    Voodoo2GL *v = opaque;

    if (v2_egl_open(v) && v2_init_resources(v)) {
        v->ok = true;
    } else {
        v2_egl_close(v);
        v->ok = false;
    }
    qemu_event_set(&v->ready);
    if (!v->ok) {
        return NULL;
    }

    for (;;) {
        V2Cmd *cmd;

        qemu_mutex_lock(&v->lock);
        while (!v->head) {
            qemu_cond_wait(&v->cond, &v->lock);
        }
        cmd = v->head;
        v->head = cmd->next;
        if (!v->head) {
            v->tail = NULL;
        }
        qemu_mutex_unlock(&v->lock);

        switch (cmd->kind) {
        case V2CMD_CONFIG:
            v2_ensure_fb(v, cmd->w, cmd->h);
            break;
        case V2CMD_DRAW:
            v2_exec_draw(v, cmd);
            for (int t = 0; t < 2; t++) {
                g_free(cmd->tex_up[t].rgba);
            }
            break;
        case V2CMD_FASTFILL:
            v2_exec_fastfill(v, &cmd->st);
            break;
        case V2CMD_SWAP:
            v2_ensure_fb(v, cmd->w, cmd->h);
            v->front_idx ^= 1;
            v->back_idx ^= 1;
            v->swaps++;
            break;
        case V2CMD_LFB_UPLOAD: {
            int idx = (cmd->buf_idx == 0) ? v->front_idx : v->back_idx;
            v2_ensure_fb(v, cmd->w, cmd->h);
            v->gl.BindTexture(GL_TEXTURE_2D, v->color_tex[idx]);
            v->gl.PixelStorei(GL_UNPACK_ALIGNMENT, 4);
            v->gl.TexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, cmd->w, cmd->h,
                                GL_RGBA, GL_UNSIGNED_BYTE, cmd->pixels);
            g_free(cmd->pixels);
            break;
        }
        case V2CMD_READ_FRONT:
            v2_exec_read_front(v, cmd);
            if (cmd->notify) {
                qemu_bh_schedule(cmd->notify);
            }
            break;
        case V2CMD_INVALIDATE_TEX:
            for (int i = 0; i < V2_MAX_TEX_CACHE; i++) {
                if (v->texs[i].valid && v->texs[i].tmu == cmd->tmu_idx) {
                    v->texs[i].valid = false;
                }
            }
            break;
        case V2CMD_RESET:
            for (int i = 0; i < V2_MAX_TEX_CACHE; i++) {
                v->texs[i].valid = false;
            }
            v->front_idx = 0;
            v->back_idx = 1;
            if (v->fb_w && v->fb_h) {
                for (int i = 0; i < 2; i++) {
                    v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[i]);
                    v->gl.ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
                    v->gl.ClearDepthf(1.0f);
                    v->gl.Clear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
                }
            }
            break;
        case V2CMD_QUIT:
            for (int i = 0; i < V2_MAX_TEX_CACHE; i++) {
                if (v->texs[i].tex) {
                    v->gl.DeleteTextures(1, &v->texs[i].tex);
                }
            }
            v->gl.DeleteFramebuffers(2, v->fbo);
            v->gl.DeleteTextures(2, v->color_tex);
            v->gl.DeleteRenderbuffers(1, &v->depth_rb);
            v->gl.DeleteBuffers(1, &v->vbo);
            v->gl.DeleteVertexArrays(1, &v->vao);
            v->gl.DeleteProgram(v->generic.prog);
            for (unsigned i = 0; i < v->used; i++) {
                if (v->variants[i].program.prog) {
                    v->gl.DeleteProgram(v->variants[i].program.prog);
                }
            }
            v2_egl_close(v);
            if (cmd->done) {
                qemu_event_set(cmd->done);
            }
            g_free(cmd);
            return NULL;
        }

        if (cmd->done) {
            qemu_event_set(cmd->done);
        }
        g_free(cmd);
    }
}

static void v2_push(Voodoo2GL *v, V2Cmd *cmd, bool sync)
{
    QemuEvent done;

    if (sync) {
        qemu_event_init(&done, false);
        cmd->done = &done;
    }
    cmd->next = NULL;
    qemu_mutex_lock(&v->lock);
    if (v->tail) {
        v->tail->next = cmd;
    } else {
        v->head = cmd;
    }
    v->tail = cmd;
    qemu_cond_signal(&v->cond);
    qemu_mutex_unlock(&v->lock);
    if (sync) {
        qemu_event_wait(&done);
        qemu_event_destroy(&done);
    }
}

/* All non-draw operations are ordering barriers, including a front-buffer
 * read or an upload to the linear framebuffer. */
static void v2_flush_batch(Voodoo2GL *v)
{
    if (v->batch) {
        v2_push(v, v->batch, false);
        v->batch = NULL;
    }
}

static void v2_enqueue(Voodoo2GL *v, V2Cmd *cmd, bool sync)
{
    v2_flush_batch(v);
    v2_push(v, cmd, sync);
}

Voodoo2GL *voodoo2_gl_create(Voodoo2State *s)
{
    Voodoo2GL *v = g_new0(Voodoo2GL, 1);

    v->dev = s;
    qemu_mutex_init(&v->lock);
    qemu_cond_init(&v->cond);
    qemu_event_init(&v->ready, false);

    if (s->gl == ON_OFF_AUTO_OFF) {
        snprintf(v->info, sizeof(v->info), "disabled (gl=off)");
        info_report("voodoo2: host GL disabled (gl=off); using software 3D");
        return v;
    }

    qemu_thread_create(&v->thread, "voodoo2-gl", v2_gl_thread, v,
                       QEMU_THREAD_JOINABLE);
    qemu_event_wait(&v->ready);
    if (v->ok) {
        info_report("voodoo2: host GL active: %s", v->info);
    } else {
        qemu_thread_join(&v->thread);
        warn_report("voodoo2: host GL unavailable (%s); using software 3D",
                    v->info);
    }
    return v;
}

void voodoo2_gl_destroy(Voodoo2GL *v)
{
    if (!v) {
        return;
    }
    if (v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_QUIT;
        v2_enqueue(v, cmd, true);
        qemu_thread_join(&v->thread);
        v->ok = false;
    }
    qemu_event_destroy(&v->ready);
    qemu_cond_destroy(&v->cond);
    qemu_mutex_destroy(&v->lock);
    g_free(v);
}

void voodoo2_gl_reset(Voodoo2GL *v)
{
    if (v) {
        memset(v->cpu_texs, 0, sizeof(v->cpu_texs));
        v->cpu_tick = 0;
    }
    if (v && v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_RESET;
        v2_enqueue(v, cmd, true);
    }
}

bool voodoo2_gl_active(Voodoo2GL *v)
{
    return v && v->ok;
}

void voodoo2_gl_configure(Voodoo2GL *v, uint16_t w, uint16_t h)
{
    if (v && v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_CONFIG;
        cmd->w = w;
        cmd->h = h;
        v2_enqueue(v, cmd, false);
    }
}

static bool v2_cpu_tex_hit(Voodoo2GL *v, int tmu_idx, uint32_t base,
                           uint32_t fmt, uint32_t tlod, uint32_t gen,
                           uint16_t w, uint16_t h)
{
    V2CpuTexSlot *slot = NULL;
    uint64_t best_lru = UINT64_MAX;

    for (int i = 0; i < V2_MAX_TEX_CACHE; i++) {
        V2CpuTexSlot *e = &v->cpu_texs[i];
        if (e->valid && e->tmu == tmu_idx && e->base == base &&
            e->fmt == fmt && e->tlod == tlod && e->gen == gen &&
            e->w == w && e->h == h) {
            e->lru = ++v->cpu_tick;
            return true;
        }
        if (!e->valid && !slot) {
            slot = e;
        } else if (e->lru < best_lru && (!slot || slot->valid)) {
            best_lru = e->lru;
            slot = e;
        }
    }
    if (!slot) {
        slot = &v->cpu_texs[0];
    }
    slot->valid = true;
    slot->tmu = tmu_idx;
    slot->base = base;
    slot->fmt = fmt;
    slot->tlod = tlod;
    slot->gen = gen;
    slot->w = w;
    slot->h = h;
    slot->lru = ++v->cpu_tick;
    return false;
}

bool voodoo2_gl_draw_tri(Voodoo2GL *v, const Voodoo2DrawState *st,
                         const Voodoo2Vertex verts[3], const Voodoo2TMU tmu[2])
{
    V2Cmd *cmd;

    if (!v || !v->ok) {
        return false;
    }
    /* Keep primitives in guest order. Any texture write since the previous
     * triangle changes the generation, even when the registers match. */
    cmd = v->batch;
    if (cmd && cmd->nverts < V2_BATCH_TRIS * 3 &&
        cmd->generation[0] == tmu[0].tex_gen &&
        cmd->generation[1] == tmu[1].tex_gen &&
        !memcmp(&cmd->st, st, sizeof(*st))) {
        if (cmd->nverts == 12) {
            cmd = g_realloc(cmd, sizeof(*cmd) +
                            V2_BATCH_TRIS * 3 * sizeof(*verts));
            v->batch = cmd;
        }
        memcpy(cmd->v + cmd->nverts, verts, 3 * sizeof(*verts));
        cmd->nverts += 3;
        return true;
    }
    v2_flush_batch(v);
    cmd = g_malloc0(sizeof(*cmd) + 12 * sizeof(*verts));
    cmd->kind = V2CMD_DRAW;
    cmd->st = *st;
    cmd->generation[0] = tmu[0].tex_gen;
    cmd->generation[1] = tmu[1].tex_gen;
    cmd->nverts = 3;
    memcpy(cmd->v, verts, 3 * sizeof(*verts));
    if (st->fbz_color_path & (1u << 27)) {
        bool need_tmu1 = ((st->tex_mode[0] & (1u << 12)) == 0) ||
                         ((st->tex_mode[0] & (1u << 21)) == 0) ||
                         ((st->tex_mode[0] & (1u << 30)) != 0);
        for (int t = 0; t < 2; t++) {
            uint16_t tw = 0, th = 0;
            float smax = 256.0f, tmax = 256.0f;
            uint32_t lodmin, mip_base, fmt_key, tlod_key;
            if (t == 1 && !need_tmu1) {
                continue;
            }
            lodmin = MIN((st->t_lod[t] >> 2) & 0xfu, 8u);
            mip_base = voodoo2_mip_offset(&tmu[t], st->t_lod[t],
                                          st->tex_mode[t], lodmin);
            fmt_key = st->tex_mode[t] & 0x00000fe6u;
            tlod_key = st->t_lod[t] & 0x007c003cu;
            voodoo2_tex_dims(st->t_lod[t], &tw, &th);
            voodoo2_uv_bounds(st->t_lod[t], &smax, &tmax);
            cmd->tex_up[t].s_max = smax;
            cmd->tex_up[t].t_max = tmax;
            if (v2_cpu_tex_hit(v, t, mip_base, fmt_key, tlod_key,
                               tmu[t].tex_gen, tw, th)) {
                cmd->tex_up[t].valid = true;
                cmd->tex_up[t].reused = true;
                cmd->tex_up[t].base = mip_base;
                cmd->tex_up[t].fmt = fmt_key;
                cmd->tex_up[t].tlod = tlod_key;
                cmd->tex_up[t].gen = tmu[t].tex_gen;
                cmd->tex_up[t].w = tw;
                cmd->tex_up[t].h = th;
            } else {
                uint32_t *rgba = voodoo2_decode_tex_rgba(&tmu[t], st->tex_mode[t],
                                                         st->t_lod[t], st->tex_base[t],
                                                         &tw, &th);
                if (rgba) {
                    cmd->tex_up[t].valid = true;
                    cmd->tex_up[t].reused = false;
                    cmd->tex_up[t].base = mip_base;
                    cmd->tex_up[t].fmt = fmt_key;
                    cmd->tex_up[t].tlod = tlod_key;
                    cmd->tex_up[t].gen = tmu[t].tex_gen;
                    cmd->tex_up[t].w = tw;
                    cmd->tex_up[t].h = th;
                    cmd->tex_up[t].rgba = rgba;
                }
            }
        }
    }
    v->batch = cmd;
    return true;
}

void voodoo2_gl_fastfill(Voodoo2GL *v, const Voodoo2DrawState *st)
{
    if (v && v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_FASTFILL;
        cmd->st = *st;
        v2_enqueue(v, cmd, false);
    }
}

void voodoo2_gl_swap(Voodoo2GL *v, uint16_t w, uint16_t h)
{
    if (v && v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_SWAP;
        cmd->w = w;
        cmd->h = h;
        v2_enqueue(v, cmd, false);
    }
}

void voodoo2_gl_lfb_upload(Voodoo2GL *v, const Voodoo2DrawState *st,
                           uint32_t buf_idx, const uint32_t *rgba_fb,
                           uint16_t w, uint16_t h)
{
    V2Cmd *cmd;
    size_t bytes;

    if (!v || !v->ok || !w || !h) {
        return;
    }
    bytes = (size_t)w * h * 4;
    cmd = g_new0(V2Cmd, 1);
    cmd->kind = V2CMD_LFB_UPLOAD;
    cmd->st = *st;
    cmd->buf_idx = buf_idx;
    cmd->w = w;
    cmd->h = h;
    cmd->pixels = g_memdup2(rgba_fb, bytes);
    v2_enqueue(v, cmd, false);
}

bool voodoo2_gl_read_front(Voodoo2GL *v, uint32_t *dst_xrgb,
                           uint16_t w, uint16_t h, QEMUBH *notify,
                           QemuEvent *done)
{
    V2Cmd *cmd;
    bool ok = false;

    if (!v || !v->ok || !w || !h) {
        return false;
    }
    cmd = g_new0(V2Cmd, 1);
    cmd->kind = V2CMD_READ_FRONT;
    cmd->w = w;
    cmd->h = h;
    cmd->pixels = dst_xrgb;
    if (notify) {
        cmd->notify = notify;
        cmd->done = done;
        v2_enqueue(v, cmd, false);
        return true;
    }
    cmd->ok_out = &ok;
    v2_enqueue(v, cmd, true);
    return ok;
}

void voodoo2_gl_invalidate_tex(Voodoo2GL *v, int tmu_idx)
{
    if (v && v->ok) {
        V2Cmd *cmd = g_new0(V2Cmd, 1);
        cmd->kind = V2CMD_INVALIDATE_TEX;
        cmd->tmu_idx = tmu_idx;
        v2_enqueue(v, cmd, false);
    }
}

char *voodoo2_gl_format_stats(Voodoo2State *s)
{
    Voodoo2GL *v = s->v2gl;
    uint64_t gl_draws = v ? qatomic_read(&v->draws) : 0;
    uint64_t total = gl_draws + s->sw_draws;
    double pct = total ? (100.0 * (double)gl_draws / (double)total) : 0.0;

    return g_strdup_printf(
        "gl=%s (%s) drawn=%" PRIu64 " fallback=%" PRIu64
        " (%.2f%% offloaded) swaps=%" PRIu64 " fastfills=%" PRIu64
        " tex_up=%" PRIu64 " readbacks=%" PRIu64 " tris=%" PRIu64 " batches=%" PRIu64
        " variants=%u",
        (v && v->ok) ? "on" : "off",
        (v && v->info[0]) ? v->info : "none",
        gl_draws, s->sw_draws, pct, s->swaps,
        v ? qatomic_read(&v->fastfills) : 0, v ? qatomic_read(&v->tex_uploads) : 0,
        v ? qatomic_read(&v->readbacks) : 0, s->triangles_out,
        v ? qatomic_read(&v->batches) : 0, v ? qatomic_read(&v->compiled) : 0);
}

#else /* !__linux__ */

Voodoo2GL *voodoo2_gl_create(Voodoo2State *s)
{
    return NULL;
}

void voodoo2_gl_destroy(Voodoo2GL *gl) {}
void voodoo2_gl_reset(Voodoo2GL *gl) {}
bool voodoo2_gl_active(Voodoo2GL *gl) { return false; }
void voodoo2_gl_configure(Voodoo2GL *gl, uint16_t w, uint16_t h) {}
bool voodoo2_gl_draw_tri(Voodoo2GL *gl, const Voodoo2DrawState *st,
                         const Voodoo2Vertex v[3], const Voodoo2TMU tmu[2])
{
    return false;
}
void voodoo2_gl_fastfill(Voodoo2GL *gl, const Voodoo2DrawState *st) {}
void voodoo2_gl_swap(Voodoo2GL *gl, uint16_t w, uint16_t h) {}
void voodoo2_gl_lfb_upload(Voodoo2GL *gl, const Voodoo2DrawState *st,
                           uint32_t buf_idx, const uint32_t *rgba_fb,
                           uint16_t w, uint16_t h) {}
bool voodoo2_gl_read_front(Voodoo2GL *gl, uint32_t *dst_xrgb,
                           uint16_t w, uint16_t h, QEMUBH *notify,
                           QemuEvent *done) { return false; }
void voodoo2_gl_invalidate_tex(Voodoo2GL *gl, int tmu_idx) {}

char *voodoo2_gl_format_stats(Voodoo2State *s)
{
    return g_strdup_printf("gl=off (non-linux) drawn=0 fallback=%" PRIu64
                           " swaps=%" PRIu64 " tris=%" PRIu64,
                           s->sw_draws, s->swaps, s->triangles_out);
}
#endif
