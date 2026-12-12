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
    X(void, Finish, (void)) \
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

typedef struct V2Cmd {
    int kind;
    struct V2Cmd *next;
    uint16_t w, h;
    Voodoo2DrawState st;
    Voodoo2Vertex v[3];
    int tmu_idx;
    uint32_t buf_idx;
    uint32_t *pixels;
    bool *ok_out;
    QemuEvent *done;
    struct {
        bool valid;
        uint32_t base;
        uint32_t fmt;
        uint32_t tlod;
        uint32_t gen;
        uint16_t w, h;
        uint32_t *rgba;
    } tex_up[2];
} V2Cmd;

#define V2_MAX_TEX_CACHE 128

struct Voodoo2GL {
    Voodoo2State *dev;
    QemuThread thread;
    QemuMutex lock;
    QemuCond cond;
    QemuEvent ready;
    V2Cmd *head, *tail;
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
    GLuint vao, vbo, prog;

    GLint u_fbsize, u_fbz_cp, u_fbz_mode, u_alpha_mode, u_fog_mode;
    GLint u_color0, u_color1, u_fog_color, u_chroma_key;
    GLint u_tex_en, u_tex_mode, u_tex0, u_tex1, u_fog_table;

    V2TexEntry texs[V2_MAX_TEX_CACHE];
    uint32_t cur_tex_gen[2];
    uint64_t tick;
    uint32_t *tmp_rgba;
    size_t tmp_rgba_cap;

    uint64_t draws;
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
    "out float v_oow;\n"
    "void main() {\n"
    "    float x_ndc = (a_pos.x / (u_fbsize.x * 0.5)) - 1.0;\n"
    "    float y_ndc = (a_pos.y / (u_fbsize.y * 0.5)) - 1.0;\n"
    "    float z_ndc = clamp(a_pos.z / 65535.0, 0.0, 1.0) * 2.0 - 1.0;\n"
    "    gl_Position = vec4(x_ndc, y_ndc, z_ndc, 1.0);\n"
    "    v_col = a_col;\n"
    "    v_tex0 = a_tex0;\n"
    "    v_tex1 = a_tex1;\n"
    "    v_oow = a_pos.w;\n"
    "}\n";

static const char *v2_fs_src =
    "in vec4 v_col;\n"
    "in vec4 v_tex0;\n"
    "in vec4 v_tex1;\n"
    "in float v_oow;\n"
    "uniform int u_fbz_cp;\n"
    "uniform int u_fbz_mode;\n"
    "uniform int u_alpha_mode;\n"
    "uniform int u_fog_mode;\n"
    "uniform vec4 u_color0;\n"
    "uniform vec4 u_color1;\n"
    "uniform vec4 u_fog_color;\n"
    "uniform vec4 u_chroma_key;\n"
    "uniform int u_tex_en;\n"
    "uniform int u_tex_mode;\n"
    "uniform sampler2D u_tex0;\n"
    "uniform sampler2D u_tex1;\n"
    "uniform float u_fog_table[64];\n"
    "out vec4 frag_color;\n"
    "void main() {\n"
    "    vec4 tex = vec4(1.0);\n"
    "    if ((u_tex_en & 1) != 0) {\n"
    "        vec2 uv0 = v_tex0.xy / max(v_tex0.w, 1e-9);\n"
    "        tex = texture(u_tex0, uv0 / 256.0);\n"
    "    }\n"
    "    if ((u_tex_en & 2) != 0) {\n"
    "        vec2 uv1 = v_tex1.xy / max(v_tex1.w, 1e-9);\n"
    "        vec4 t1 = texture(u_tex1, uv1 / 256.0);\n"
    "        tex = mix(tex, tex * t1, 1.0);\n"
    "    }\n"
    "    if ((u_fbz_mode & 2) != 0) {\n"
    "        vec3 diff = abs(tex.rgb - u_chroma_key.rgb);\n"
    "        if (all(lessThan(diff, vec3(0.02)))) discard;\n"
    "    }\n"
    "    int rgb_sel = u_fbz_cp & 3;\n"
    "    int a_sel = (u_fbz_cp >> 2) & 3;\n"
    "    int cc_local = (u_fbz_cp >> 4) & 1;\n"
    "    int cca_local = (u_fbz_cp >> 5) & 3;\n"
    "    vec3 c_other = (rgb_sel == 0) ? v_col.rgb : (rgb_sel == 1) ? tex.rgb : u_color1.rgb;\n"
    "    vec3 c_local = ((u_fbz_cp & (1 << 7)) != 0 && tex.a >= 0.5) ? u_color0.rgb : ((cc_local == 0) ? v_col.rgb : u_color0.rgb);\n"
    "    float a_other = (a_sel == 0) ? v_col.a : (a_sel == 1) ? tex.a : u_color1.a;\n"
    "    float a_local = (cca_local == 0) ? v_col.a : u_color0.a;\n"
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
    "    if ((u_fbz_cp & (1 << 16)) != 0) rgb = vec3(1.0) - rgb;\n"
    "    float alpha = a_other;\n"
    "    int am_sel = (u_fbz_cp >> 19) & 7;\n"
    "    if ((u_fbz_cp & (1 << 17)) != 0) alpha = 0.0;\n"
    "    if ((u_fbz_cp & (1 << 18)) != 0) alpha -= a_local;\n"
    "    float afac = (am_sel == 1 || am_sel == 3) ? a_local : (am_sel == 2) ? a_other :\n"
    "                 (am_sel == 4) ? tex.a : 0.0;\n"
    "    if ((u_fbz_cp & (1 << 22)) == 0) afac = 1.0 - afac;\n"
    "    alpha *= afac;\n"
    "    if ((u_fbz_cp & (1 << 23)) != 0 || (u_fbz_cp & (1 << 24)) != 0) alpha += a_local;\n"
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
    "    if ((u_fog_mode & 1) != 0) {\n"
    "        float fog_f = clamp(v_oow * 0.0005, 0.0, 1.0);\n"
    "        if ((u_fog_mode & 4) != 0) fog_f = 1.0 - v_col.a;\n"
    "        else if ((u_fog_mode & 2) != 0) fog_f = u_fog_color.a;\n"
    "        rgb = mix(rgb, u_fog_color.rgb, fog_f);\n"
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

static bool v2_init_resources(Voodoo2GL *v)
{
    GLuint vs = v2_compile_shader(v, GL_VERTEX_SHADER, v2_vs_src);
    GLuint fs = v2_compile_shader(v, GL_FRAGMENT_SHADER, v2_fs_src);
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
    v->prog = v->gl.CreateProgram();
    v->gl.AttachShader(v->prog, vs);
    v->gl.AttachShader(v->prog, fs);
    v->gl.LinkProgram(v->prog);
    v->gl.DeleteShader(vs);
    v->gl.DeleteShader(fs);
    v->gl.GetProgramiv(v->prog, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[512];
        v->gl.GetProgramInfoLog(v->prog, sizeof(log), NULL, log);
        warn_report("voodoo2: program link failed: %s", log);
        return false;
    }

    v->u_fbsize = v->gl.GetUniformLocation(v->prog, "u_fbsize");
    v->u_fbz_cp = v->gl.GetUniformLocation(v->prog, "u_fbz_cp");
    v->u_fbz_mode = v->gl.GetUniformLocation(v->prog, "u_fbz_mode");
    v->u_alpha_mode = v->gl.GetUniformLocation(v->prog, "u_alpha_mode");
    v->u_fog_mode = v->gl.GetUniformLocation(v->prog, "u_fog_mode");
    v->u_color0 = v->gl.GetUniformLocation(v->prog, "u_color0");
    v->u_color1 = v->gl.GetUniformLocation(v->prog, "u_color1");
    v->u_fog_color = v->gl.GetUniformLocation(v->prog, "u_fog_color");
    v->u_chroma_key = v->gl.GetUniformLocation(v->prog, "u_chroma_key");
    v->u_tex_en = v->gl.GetUniformLocation(v->prog, "u_tex_en");
    v->u_tex_mode = v->gl.GetUniformLocation(v->prog, "u_tex_mode");
    v->u_tex0 = v->gl.GetUniformLocation(v->prog, "u_tex0");
    v->u_tex1 = v->gl.GetUniformLocation(v->prog, "u_tex1");
    v->u_fog_table = v->gl.GetUniformLocation(v->prog, "u_fog_table");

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
    case 1: return is_src ? GL_SRC_ALPHA : GL_DST_ALPHA;
    case 2: return is_src ? GL_DST_COLOR : GL_SRC_COLOR;
    case 3: return GL_DST_ALPHA;
    case 4: return GL_ONE;
    case 5: return is_src ? GL_ONE_MINUS_SRC_ALPHA : GL_ONE_MINUS_DST_ALPHA;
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
    GLenum filt;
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
    filt = (fmt & 0x60) ? GL_LINEAR : GL_NEAREST;
    ws = (fmt & 0x400) ? GL_CLAMP_TO_EDGE : GL_REPEAT;
    wt = (fmt & 0x800) ? GL_CLAMP_TO_EDGE : GL_REPEAT;
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filt);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filt);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, ws);
    v->gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, wt);
    v->gl.PixelStorei(GL_UNPACK_ALIGNMENT, 4);
    v->gl.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA,
                     GL_UNSIGNED_BYTE, rgba);
    v->tex_uploads++;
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

static void v2_exec_draw(Voodoo2GL *v, V2Cmd *cmd)
{
    const Voodoo2DrawState *st = &cmd->st;
    uint32_t target = (st->fbz_mode >> 14) & 3;
    int fbo_idx = (target == 0) ? v->front_idx : v->back_idx;
    float vbuf[3 * 16];
    float c0[4], c1[4], fc[4], ck[4], fogt[64];
    int tex_en = 0;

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
        v->gl.Enable(GL_SCISSOR_TEST);
        v->gl.Scissor(x0, y0, MAX(0, x1 - x0), MAX(0, y1 - y0));
    } else {
        v->gl.Disable(GL_SCISSOR_TEST);
    }

    if (st->fbz_mode & (1u << 4)) {
        v->gl.Enable(GL_DEPTH_TEST);
        v->gl.DepthFunc(v2_gl_cmp((st->fbz_mode >> 5) & 7));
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

    v->gl.UseProgram(v->prog);
    v->gl.Uniform2f(v->u_fbsize, (float)v->fb_w, (float)v->fb_h);
    v->gl.Uniform1i(v->u_fbz_cp, (GLint)st->fbz_color_path);
    v->gl.Uniform1i(v->u_fbz_mode, (GLint)st->fbz_mode);
    v->gl.Uniform1i(v->u_alpha_mode, (GLint)st->alpha_mode);
    v->gl.Uniform1i(v->u_fog_mode, (GLint)st->fog_mode);

    v2_unpack_rgb565_color(st->color0, c0);
    v2_unpack_rgb565_color(st->color1, c1);
    v2_unpack_rgb565_color(st->fog_color, fc);
    v2_unpack_rgb565_color(st->chroma_key, ck);
    v->gl.Uniform4f(v->u_color0, c0[0], c0[1], c0[2], c0[3]);
    v->gl.Uniform4f(v->u_color1, c1[0], c1[1], c1[2], c1[3]);
    v->gl.Uniform4f(v->u_fog_color, fc[0], fc[1], fc[2], fc[3]);
    v->gl.Uniform4f(v->u_chroma_key, ck[0], ck[1], ck[2], ck[3]);
    for (int i = 0; i < 64; i++) {
        fogt[i] = st->fog_table[i] / 255.0f;
    }
    v->gl.Uniform1fv(v->u_fog_table, 64, fogt);

    if (st->fbz_color_path & (1u << 27)) {
        for (int t = 0; t < 2; t++) {
            if (cmd->tex_up[t].valid && cmd->tex_up[t].rgba) {
                GLuint tx = v2_bind_tex(v, t, cmd->tex_up[t].base,
                                        cmd->tex_up[t].fmt, cmd->tex_up[t].tlod,
                                        cmd->tex_up[t].gen, cmd->tex_up[t].w,
                                        cmd->tex_up[t].h, cmd->tex_up[t].rgba);
                v->gl.ActiveTexture(t == 0 ? GL_TEXTURE0 : GL_TEXTURE1);
                v->gl.BindTexture(GL_TEXTURE_2D, tx);
                v->gl.Uniform1i(t == 0 ? v->u_tex0 : v->u_tex1, t);
                tex_en |= (1 << t);
            }
        }
    }
    v->gl.Uniform1i(v->u_tex_en, tex_en);
    v->gl.Uniform1i(v->u_tex_mode, (GLint)st->tex_mode[0]);

    for (int i = 0; i < 3; i++) {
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
    v->gl.BufferData(GL_ARRAY_BUFFER, sizeof(vbuf), vbuf, GL_DYNAMIC_DRAW);
    v->gl.DrawArrays(GL_TRIANGLES, 0, 3);
    v->draws++;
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
    v->fastfills++;
}

static void v2_exec_read_front(Voodoo2GL *v, V2Cmd *cmd)
{
    size_t npix = (size_t)cmd->w * cmd->h;

    v2_ensure_fb(v, cmd->w, cmd->h);
    if (npix > v->tmp_rgba_cap) {
        g_free(v->tmp_rgba);
        v->tmp_rgba = g_new(uint32_t, npix);
        v->tmp_rgba_cap = npix;
    }
    v->gl.BindFramebuffer(GL_FRAMEBUFFER, v->fbo[v->front_idx]);
    v->gl.Finish();
    v->gl.PixelStorei(GL_PACK_ALIGNMENT, 4);
    v->gl.ReadPixels(0, 0, cmd->w, cmd->h, GL_RGBA, GL_UNSIGNED_BYTE,
                     v->tmp_rgba);
    for (size_t i = 0; i < npix; i++) {
        uint32_t rgba = v->tmp_rgba[i];
        uint32_t r = rgba & 0xff;
        uint32_t g = (rgba >> 8) & 0xff;
        uint32_t b = (rgba >> 16) & 0xff;
        cmd->pixels[i] = 0xff000000u | (r << 16) | (g << 8) | b;
    }
    v->readbacks++;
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
            v->gl.DeleteProgram(v->prog);
            g_free(v->tmp_rgba);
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

static void v2_enqueue(Voodoo2GL *v, V2Cmd *cmd, bool sync)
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

bool voodoo2_gl_draw_tri(Voodoo2GL *v, const Voodoo2DrawState *st,
                         const Voodoo2Vertex verts[3], const Voodoo2TMU tmu[2])
{
    V2Cmd *cmd;

    if (!v || !v->ok) {
        return false;
    }
    cmd = g_new0(V2Cmd, 1);
    cmd->kind = V2CMD_DRAW;
    cmd->st = *st;
    memcpy(cmd->v, verts, sizeof(cmd->v));
    if (st->fbz_color_path & (1u << 27)) {
        for (int t = 0; t < 2; t++) {
            uint16_t tw = 0, th = 0;
            uint32_t *rgba;
            if (t == 1 && !(st->tex_mode[0] & (1u << 30))) {
                continue;
            }
            rgba = voodoo2_decode_tex_rgba(&tmu[t], st->tex_mode[t],
                                           st->t_lod[t], st->tex_base[t],
                                           &tw, &th);
            if (rgba) {
                cmd->tex_up[t].valid = true;
                cmd->tex_up[t].base = st->tex_base[t];
                cmd->tex_up[t].fmt = st->tex_mode[t];
                cmd->tex_up[t].tlod = st->t_lod[t];
                cmd->tex_up[t].gen = tmu[t].tex_gen;
                cmd->tex_up[t].w = tw;
                cmd->tex_up[t].h = th;
                cmd->tex_up[t].rgba = rgba;
            }
        }
    }
    v2_enqueue(v, cmd, false);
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
                           uint16_t w, uint16_t h)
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
    uint64_t gl_draws = v ? v->draws : 0;
    uint64_t total = gl_draws + s->sw_draws;
    double pct = total ? (100.0 * (double)gl_draws / (double)total) : 0.0;

    return g_strdup_printf(
        "gl=%s (%s) drawn=%" PRIu64 " fallback=%" PRIu64
        " (%.2f%% offloaded) swaps=%" PRIu64 " fastfills=%" PRIu64
        " tex_up=%" PRIu64 " readbacks=%" PRIu64 " tris=%" PRIu64,
        (v && v->ok) ? "on" : "off",
        (v && v->info[0]) ? v->info : "none",
        gl_draws, s->sw_draws, pct, s->swaps,
        v ? v->fastfills : 0, v ? v->tex_uploads : 0,
        v ? v->readbacks : 0, s->triangles_out);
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
                           uint16_t w, uint16_t h) { return false; }
void voodoo2_gl_invalidate_tex(Voodoo2GL *gl, int tmu_idx) {}

char *voodoo2_gl_format_stats(Voodoo2State *s)
{
    return g_strdup_printf("gl=off (non-linux) drawn=0 fallback=%" PRIu64
                           " swaps=%" PRIu64 " tris=%" PRIu64,
                           s->sw_draws, s->swaps, s->triangles_out);
}
#endif
