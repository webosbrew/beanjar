// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* QEMU's dma-buf scanouts read back through memory (readback.h). */
#include "readback.h"
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifndef EGL_DRM_RENDER_NODE_FILE_EXT
#define EGL_DRM_RENDER_NODE_FILE_EXT 0x3377
#endif
#define MAX_DEVICES 16

struct readback {
    EGLDisplay display;
    EGLContext context;
    EGLImageKHR image;
    GLuint tex, out, fbo, program[2]; /* program: sampler2D, samplerExternalOES */
    int external, w, h;
    char device[PATH_MAX];
    PFNEGLCREATEIMAGEKHRPROC create_image;
    PFNEGLDESTROYIMAGEKHRPROC destroy_image;
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC image_target;
};

/* the caller's context, given back by restore */
struct saved {
    EGLDisplay display;
    EGLSurface draw, read;
    EGLContext context;
};
static struct saved save(void)
{
    return (struct saved){eglGetCurrentDisplay(), eglGetCurrentSurface(EGL_DRAW),
                          eglGetCurrentSurface(EGL_READ), eglGetCurrentContext()};
}
static void restore(const struct saved *s)
{
    if (s->display != EGL_NO_DISPLAY)
        eglMakeCurrent(s->display, s->draw, s->read, s->context);
}

struct readback *readback_new(void)
{
    struct readback *r = calloc(1, sizeof *r);
    r->display = EGL_NO_DISPLAY;
    r->context = EGL_NO_CONTEXT;
    r->image = EGL_NO_IMAGE_KHR;
    return r;
}

/* the context's objects and the image gone; r->display kept (current: r's context) */
static void drop_image(struct readback *r)
{
    if (r->image != EGL_NO_IMAGE_KHR)
        r->destroy_image(r->display, r->image);
    r->image = EGL_NO_IMAGE_KHR;
    if (r->tex)
        glDeleteTextures(1, &r->tex);
    if (r->out)
        glDeleteTextures(1, &r->out);
    if (r->fbo)
        glDeleteFramebuffers(1, &r->fbo);
    r->tex = r->out = r->fbo = 0;
}

static void close_display(struct readback *r)
{
    if (r->display == EGL_NO_DISPLAY)
        return;
    struct saved s = save();
    if (eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, r->context)) {
        drop_image(r);
        for (int i = 0; i < 2; i++)
            if (r->program[i])
                glDeleteProgram(r->program[i]);
        glFinish(); /* no job of this context running when its display closes (core.c wv_finish) */
    }
    eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(r->display, r->context);
    eglTerminate(r->display);
    restore(&s);
    r->program[0] = r->program[1] = 0;
    r->display = EGL_NO_DISPLAY;
    r->context = EGL_NO_CONTEXT;
    r->device[0] = 0;
}

void readback_free(struct readback *r)
{
    if (!r)
        return;
    close_display(r);
    free(r);
}

const char *readback_device(const struct readback *r)
{
    return r->device;
}

static GLuint shader(GLenum type, const char *source)
{
    GLuint obj = glCreateShader(type);
    glShaderSource(obj, 1, &source, NULL);
    glCompileShader(obj);
    GLint ok;
    glGetShaderiv(obj, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        glDeleteShader(obj);
        return 0;
    }
    return obj;
}

/* the picture drawn as it is: the dma-buf's first row at the framebuffer's row 0 */
static GLuint program(int external)
{
    GLuint vs = shader(GL_VERTEX_SHADER, "attribute vec2 pos; varying vec2 uv;"
                                         "void main(){gl_Position=vec4(pos,0.,1.);"
                                         "uv=(pos+1.)*.5;}");
    GLuint fs =
        shader(GL_FRAGMENT_SHADER, external ? "#extension GL_OES_EGL_image_external : require\n"
                                              "precision mediump float; varying vec2 uv;"
                                              "uniform samplerExternalOES frame;"
                                              "void main(){gl_FragColor=texture2D(frame,uv);}"
                                            : "precision mediump float; varying vec2 uv;"
                                              "uniform sampler2D frame;"
                                              "void main(){gl_FragColor=texture2D(frame,uv);}");
    GLuint p = 0;
    if (vs && fs) {
        p = glCreateProgram();
        glAttachShader(p, vs);
        glAttachShader(p, fs);
        glBindAttribLocation(p, 0, "pos");
        glLinkProgram(p);
        GLint ok;
        glGetProgramiv(p, GL_LINK_STATUS, &ok);
        if (!ok) {
            glDeleteProgram(p);
            p = 0;
        } else {
            glUseProgram(p);
            glUniform1i(glGetUniformLocation(p, "frame"), 0);
        }
    }
    if (vs)
        glDeleteShader(vs);
    if (fs)
        glDeleteShader(fs);
    return p;
}

/* A GLES 2 context on device, current: 0, or -1 (nothing left open). */
static int open_display(struct readback *r, EGLDeviceEXT device, const char *name)
{
    PFNEGLGETPLATFORMDISPLAYEXTPROC platform_display =
        (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    EGLDisplay display =
        platform_display ? platform_display(EGL_PLATFORM_DEVICE_EXT, device, NULL) : EGL_NO_DISPLAY;
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, NULL, NULL))
        return -1;
    const char *ext = eglQueryString(display, EGL_EXTENSIONS);
    EGLConfig config = (EGLConfig)0; /* EGL_NO_CONFIG_KHR */
    if (!ext || !strstr(ext, "EGL_EXT_image_dma_buf_import") ||
        !strstr(ext, "EGL_KHR_surfaceless_context") || !eglBindAPI(EGL_OPENGL_ES_API)) {
        eglTerminate(display);
        return -1;
    }
    if (!strstr(ext, "EGL_KHR_no_config_context")) {
        static const EGLint attrs[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_SURFACE_TYPE, 0,
                                       EGL_NONE};
        EGLint n = 0;
        if (!eglChooseConfig(display, attrs, &config, 1, &n) || n < 1) {
            eglTerminate(display);
            return -1;
        }
    }
    static const EGLint context_attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attrs);
    if (context == EGL_NO_CONTEXT) {
        eglTerminate(display);
        return -1;
    }
    if (!eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context)) {
        eglDestroyContext(display, context);
        eglTerminate(display);
        return -1;
    }
    r->display = display;
    r->context = context;
    r->create_image = (PFNEGLCREATEIMAGEKHRPROC)eglGetProcAddress("eglCreateImageKHR");
    r->destroy_image = (PFNEGLDESTROYIMAGEKHRPROC)eglGetProcAddress("eglDestroyImageKHR");
    r->image_target =
        (PFNGLEGLIMAGETARGETTEXTURE2DOESPROC)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    const char *gl_ext = (const char *)glGetString(GL_EXTENSIONS);
    r->program[0] = program(0);
    r->program[1] = gl_ext && strstr(gl_ext, "GL_OES_EGL_image_external") ? program(1) : 0;
    snprintf(r->device, sizeof r->device, "%s", name);
    if (!r->create_image || !r->destroy_image || !r->image_target || !r->program[0]) {
        close_display(r);
        return -1;
    }
    return 0;
}

/* The image of attrs on r's context (current), w x h, with its texture and framebuffer: 0, or -1
 * (nothing of it left). */
static int import(struct readback *r, const EGLint *attrs, int w, int h)
{
    drop_image(r);
    r->image = r->create_image(r->display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attrs);
    if (r->image == EGL_NO_IMAGE_KHR)
        return -1;
    while (glGetError() != GL_NO_ERROR)
        ;
    glGenTextures(1, &r->tex);
    glBindTexture(GL_TEXTURE_2D, r->tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    r->image_target(GL_TEXTURE_2D, r->image);
    r->external = 0;
    if (glGetError() != GL_NO_ERROR) { /* external only (NVIDIA's EGL, a linear dma-buf) */
        if (!r->program[1]) {
            drop_image(r);
            return -1;
        }
        glBindTexture(GL_TEXTURE_EXTERNAL_OES, r->tex);
        glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        r->image_target(GL_TEXTURE_EXTERNAL_OES, r->image);
        r->external = 1;
        if (glGetError() != GL_NO_ERROR) {
            drop_image(r);
            return -1;
        }
    }
    glGenTextures(1, &r->out);
    glBindTexture(GL_TEXTURE_2D, r->out);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &r->fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, r->fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, r->out, 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        drop_image(r);
        return -1;
    }
    r->w = w;
    r->h = h;
    return 0;
}

/* Whether path is the device file node is: the same device number */
static int same_node(const char *path, const char *node)
{
    struct stat a, b;
    return path && node && !stat(path, &a) && !stat(node, &b) && a.st_rdev == b.st_rdev;
}

int readback_import(struct readback *r, const EGLint *attrs, int w, int h, const char *node)
{
    struct saved s = save();
    int ok = -1;
    if (r->display != EGL_NO_DISPLAY &&
        eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, r->context))
        ok = import(r, attrs, w, h);
    if (ok) {
        /* the device that takes it: the VM's render node's, then the others (not software) */
        close_display(r);
        PFNEGLQUERYDEVICESEXTPROC query_devices =
            (PFNEGLQUERYDEVICESEXTPROC)eglGetProcAddress("eglQueryDevicesEXT");
        PFNEGLQUERYDEVICESTRINGEXTPROC device_string =
            (PFNEGLQUERYDEVICESTRINGEXTPROC)eglGetProcAddress("eglQueryDeviceStringEXT");
        EGLDeviceEXT devices[MAX_DEVICES];
        EGLint n = 0;
        if (query_devices && device_string && query_devices(MAX_DEVICES, devices, &n)) {
            for (int pass = 0; pass < 2 && ok; pass++)
                for (EGLint i = 0; i < n && ok; i++) {
                    const char *ext = device_string(devices[i], EGL_EXTENSIONS);
                    if (ext && strstr(ext, "EGL_MESA_device_software"))
                        continue;
                    const char *file = ext && strstr(ext, "EGL_EXT_device_drm_render_node")
                                           ? device_string(devices[i], EGL_DRM_RENDER_NODE_FILE_EXT)
                                           : NULL;
                    if (same_node(file, node) != !pass) /* pass 0: the node; 1: the rest */
                        continue;
                    if (open_display(r, devices[i], file ? file : "an EGL device"))
                        continue;
                    ok = import(r, attrs, w, h);
                    if (ok)
                        close_display(r);
                }
        }
    }
    restore(&s);
    return ok;
}

int readback_read(struct readback *r, void *rgba)
{
    static const GLfloat xy[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    if (r->image == EGL_NO_IMAGE_KHR)
        return -1;
    struct saved s = save();
    if (!eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, r->context)) {
        restore(&s);
        return -1;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, r->fbo);
    glViewport(0, 0, r->w, r->h);
    glDisable(GL_BLEND);
    glUseProgram(r->program[r->external]);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(r->external ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D, r->tex);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, xy);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    glReadPixels(0, 0, r->w, r->h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    int ok = glGetError() == GL_NO_ERROR ? 0 : -1;
    restore(&s);
    return ok;
}
