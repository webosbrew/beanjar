// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_READBACK_H
#define VIEWER_READBACK_H
/* QEMU's dma-buf scanouts read back through memory, for a front end whose GL cannot import them
 * (docs/dev/architecture/viewer.md, "Versions and backends", "Another GPU's scanout"): its
 * context is on another GPU than the one QEMU renders on (a window on the display GPU, a VM given
 * RENDERNODE), and a tiled buffer does not cross GPUs. An EGL context of its own, on the EGL
 * device of the VM's render node, else the first EGL device that imports the buffer, draws each
 * frame into a buffer of its own and reads it into memory; the front end uploads that as it does
 * a 2D scanout.
 *
 * Each call makes its context current and gives the caller's back before it returns. */
#include <EGL/egl.h>

struct readback;

struct readback *readback_new(void);
void readback_free(struct readback *r);
/* The scanout in attrs (eglCreateImage's EGL_LINUX_DMA_BUF_EXT attributes, its fd still open)
 * imported, w x h: 0, or -1 if no EGL device takes it. node: the render node QEMU renders on
 * (vm-info.toml's render_node), tried first; NULL: none known. */
int readback_import(struct readback *r, const EGLint *attrs, int w, int h, const char *node);
/* The scanout as it is now into rgba (w x h x 4 bytes, the dma-buf's first row first): 0, or -1. */
int readback_read(struct readback *r, void *rgba);
/* The EGL device's render node (or "software"), for the log; "" before an import. */
const char *readback_device(const struct readback *r);
#endif
