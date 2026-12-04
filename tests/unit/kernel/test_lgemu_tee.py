#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile lgemu's /dev/tee0 (lgemu tee.c) against a controlled kernel API with a test TA: the
device offers registered memory; SHM_REGISTER takes a range that runs past the caller's mapping
without touching it; an invoke reads an input memref's bytes and writes back only what a TA that
succeeded produced; SHM_ALLOC's memory still goes to the TA as it is."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "guest/kernel/modules/lgemu"
UAPI = next((ROOT / "subprojects").glob("linux-*/include/uapi/linux/tee.h"), None)

FIXTURE = r"""
#ifndef FIXTURE_H
#define FIXTURE_H
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
typedef int64_t s64; typedef int32_t s32;
typedef uint8_t __u8; typedef uint16_t __u16; typedef uint32_t __u32; typedef uint64_t __u64;
typedef int32_t __s32; typedef int64_t __s64;
typedef unsigned short umode_t;
#define __user
#define __init
#define __exit
#define THIS_MODULE NULL
#define KBUILD_MODNAME "lgemu"
#define GFP_KERNEL 0
#define PAGE_SIZE 4096ul
#define PAGE_ALIGN(x) (((x) + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define max_t(t, a, b) ((t)(a) > (t)(b) ? (t)(a) : (t)(b))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define module_param(n, t, p)
#define MODULE_PARM_DESC(n, d)
#define EXPORT_SYMBOL_GPL(s)
#define pr_info(...) ((void)0)
#define pr_warn(...) ((void)0)
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
#define access_ok(p, n) ((uintptr_t)(p) + (n) >= (uintptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((long)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))

struct mutex {int held;};
#define DEFINE_MUTEX(m) struct mutex m = {0}
static inline void mutex_lock(struct mutex *m) {assert(!m->held); m->held = 1;}
static inline void mutex_unlock(struct mutex *m) {assert(m->held); m->held = 0;}

struct kref {int n;};
static inline void kref_init(struct kref *k) {k->n = 1;}
static inline void kref_get(struct kref *k) {k->n++;}
static inline int kref_put(struct kref *k, void (*rel)(struct kref *))
{if (--k->n) return 0; rel(k); return 1;}

#define IDR_MAX 64
struct idr {void *p[IDR_MAX];};
static inline void idr_init(struct idr *i) {memset(i, 0, sizeof(*i));}
static inline void idr_destroy(struct idr *i) {}
static inline int idr_alloc(struct idr *i, void *ptr, int start, int end, int gfp)
{for (int n = start; n < IDR_MAX; n++) if (!i->p[n]) {i->p[n] = ptr; return n;} return -ENOSPC;}
static inline void *idr_find(struct idr *i, int id) {return id >= 0 && id < IDR_MAX ? i->p[id] : NULL;}
static inline void *idr_remove(struct idr *i, int id)
{void *p = idr_find(i, id); if (p) i->p[id] = NULL; return p;}
static inline void *idr_next(struct idr *i, int *id)
{for (; *id < IDR_MAX; ++*id) if (i->p[*id]) return i->p[*id]; return NULL;}
#define idr_for_each_entry(i, e, id) for (id = 0; ((e) = idr_next(i, &id)) != NULL; ++id)

#define kzalloc(n, f) calloc(1, n)
#define kvzalloc(n, f) calloc(1, n)
#define kfree free
#define kvfree free
#define vmalloc_user(n) calloc(1, n)
#define vfree free

/* the caller's memory block: what copy_*_user may touch of it (user_lo..user_hi), and what they
 * did there; the runner's own ioctl arguments elsewhere (its stack) are always there */
extern char block[];
extern size_t block_size;
extern char *user_lo, *user_hi;
extern uintptr_t user_read_hi, user_write_lo, user_write_hi;
static inline int in_block(const void *p) {return (const char *)p >= block && (const char *)p < block + block_size;}
static inline int user_ok(const void *p, unsigned long n)
{return !in_block(p) || ((const char *)p >= user_lo && (const char *)p + n <= user_hi);}
static inline unsigned long copy_from_user(void *d, const void *s, unsigned long n)
{
    if (!user_ok(s, n)) return n;
    memcpy(d, s, n);
    if (in_block(s) && (uintptr_t)s + n > user_read_hi) user_read_hi = (uintptr_t)s + n;
    return 0;
}
static inline unsigned long copy_to_user(void *d, const void *s, unsigned long n)
{
    if (!user_ok(d, n)) return n;
    memcpy(d, s, n);
    if (!in_block(d)) return 0;
    if (!user_write_lo || (uintptr_t)d < user_write_lo) user_write_lo = (uintptr_t)d;
    if ((uintptr_t)d + n > user_write_hi) user_write_hi = (uintptr_t)d + n;
    return 0;
}
static inline void *memdup_user(const void *s, size_t n)
{void *d = malloc(n); if (copy_from_user(d, s, n)) {free(d); return ERR_PTR(-EFAULT);} return d;}

struct mm_struct {int count;};
struct task_struct {struct mm_struct *mm; char comm[16];};
extern struct task_struct *current;
static inline void mmgrab(struct mm_struct *mm) {mm->count++;}
static inline void mmdrop(struct mm_struct *mm) {assert(mm->count > 0); mm->count--;}

struct inode {int unused;};
struct file {void *private_data; const struct file_operations *f_op;};
struct vm_area_struct {unsigned long vm_start, vm_end, vm_pgoff;};
struct file_operations {
    void *owner;
    int (*open)(struct inode *, struct file *);
    int (*release)(struct inode *, struct file *);
    int (*mmap)(struct file *, struct vm_area_struct *);
    long (*unlocked_ioctl)(struct file *, unsigned int, unsigned long);
    long (*compat_ioctl)(struct file *, unsigned int, unsigned long);
};
#define compat_ptr_ioctl NULL
#define O_CLOEXEC 0
#define O_RDWR 2
static inline int remap_vmalloc_range(struct vm_area_struct *v, void *a, unsigned long p) {return 0;}
#define FILES 64
extern struct file files[FILES];
static inline int anon_inode_getfd(const char *name, const struct file_operations *fops, void *priv,
                                   int flags)
{
    for (int fd = 3; fd < FILES; fd++)
        if (!files[fd].f_op) {files[fd].f_op = fops; files[fd].private_data = priv; return fd;}
    return -EMFILE;
}

struct device {int unused;};
struct class {const char *name; char *(*devnode)(const struct device *, umode_t *);};
static inline int class_register(const struct class *c) {return 0;}
static inline void class_unregister(const struct class *c) {}
static inline struct device *device_create(const struct class *c, void *parent, dev_t d, void *data,
                                           const char *fmt, ...)
{static struct device dev; return &dev;}
static inline void device_destroy(const struct class *c, dev_t d) {}
#endif
"""

STUB_DRV_H = r"""
#include "fixture.h"
struct lgemu_cdev {dev_t dev;};
static inline int lgemu_cdev_add(struct lgemu_cdev *c, unsigned int major, unsigned int minor,
                                 unsigned int count, const char *name,
                                 const struct file_operations *fops)
{return 0;}
static inline void lgemu_cdev_del(struct lgemu_cdev *c) {}
"""

RUNNER = r"""
#include "fixture.h"
#include "tee.c"

#define FILL 21560 /* what the TA writes: preset 3's 14 blocks of 1540 */
#define WANT 24640 /* what the client declares: 16 blocks */
char block[2 * WANT];
size_t block_size = sizeof(block);
char *user_lo, *user_hi;
uintptr_t user_read_hi, user_write_lo, user_write_hi;
struct file files[FILES];
static struct mm_struct mm_a, mm_b;
static struct task_struct task = {.mm = &mm_a, .comm = "runner"};
struct task_struct *current = &task;

/* the test TA: 1 copies p0 (in) to p1 (out); 2 writes FILL bytes of 0xab to p0 (out); 3 asks for
 * more than p0 has (short buffer); 4 writes p0 and fails */
static u32 t_invoke(void *state, u32 cmd, struct lgemu_ta_param *p)
{
    switch (cmd) {
    case 1:
        if (p[1].size < p[0].size) return TEEC_ERROR_SHORT_BUFFER;
        memcpy(p[1].buf, p[0].buf, p[0].size);
        p[1].size = p[0].size;
        return TEEC_SUCCESS;
    case 2:
        if (p[0].size < FILL) {p[0].size = FILL; return TEEC_ERROR_SHORT_BUFFER;}
        memset(p[0].buf, 0xab, FILL);
        p[0].size = FILL;
        return TEEC_SUCCESS;
    case 3:
        p[0].size += 100;
        return TEEC_ERROR_SHORT_BUFFER;
    case 4:
        memset(p[0].buf, 0xcd, p[0].size);
        return TEEC_ERROR_GENERIC;
    }
    return TEEC_ERROR_NOT_SUPPORTED;
}
static const struct lgemu_ta ta = {.name = "test", .uuid = {1, 2, 3}, .invoke = t_invoke};
static const struct lgemu_ta *t_find(const u8 *uuid) {return !memcmp(uuid, ta.uuid, 16) ? &ta : NULL;}
static void t_unknown(const u8 *uuid) {}
static const struct lgemu_tee_tas tas = {.find = t_find, .unknown = t_unknown};

static struct file dev;
static long io(unsigned int cmd, void *arg) {return tee_ioctl(&dev, cmd, (unsigned long)arg);}
static void use(void *lo, size_t n) {user_lo = lo; user_hi = (char *)lo + n;}
static void reset(void) {user_read_hi = user_write_lo = user_write_hi = 0;}

static int reg(void *addr, u64 len, u32 flags, int *id)
{
    struct tee_ioctl_shm_register_data d = {.addr = (uintptr_t)addr, .length = len, .flags = flags};
    int fd = (int)io(TEE_IOC_SHM_REGISTER, &d);

    if (fd >= 0) {assert(d.length == len); *id = d.id;}
    return fd;
}
static void put(int fd) {files[fd].f_op->release(NULL, &files[fd]); files[fd].f_op = NULL;}

/* the argument buffer and the user memory around it live in one block */
struct inv {
    struct tee_ioctl_invoke_arg a;
    struct tee_ioctl_param p[2];
};
static u32 invoke_ret(struct inv *v, u32 sess, u32 func, u32 n)
{
    struct tee_ioctl_buf_data b = {.buf_ptr = (uintptr_t)v, .buf_len = sizeof(v->a) + n * sizeof(v->p[0])};

    v->a.session = sess; v->a.func = func; v->a.num_params = n;
    assert(io(TEE_IOC_INVOKE, &b) == 0);
    return v->a.ret;
}

int main(void)
{
    struct tee_ioctl_version_data ver;
    char *mem = block;
    struct inv *v = (struct inv *)mem;
    char *buf = mem + 4096; /* the caller's buffer: FILL bytes, then the end of its memory */
    int id, fd, fd2, id2;
    u32 sess;

    assert(!lgemu_tee_add(&tas));
    assert(!tee_open(NULL, &dev));
    use(mem, block_size);
    assert(!io(TEE_IOC_VERSION, &ver));
    assert(ver.impl_id == TEE_IMPL_ID_OPTEE);
    assert(ver.gen_caps == (TEE_GEN_CAP_GP | TEE_GEN_CAP_REG_MEM));

    {
        struct {
            struct tee_ioctl_open_session_arg a;
        } o = {0};
        struct tee_ioctl_buf_data b = {.buf_ptr = (uintptr_t)&o, .buf_len = sizeof(o)};

        o.a.uuid[0] = 1; o.a.uuid[1] = 2; o.a.uuid[2] = 3;
        assert(io(TEE_IOC_OPEN_SESSION, &b) == 0 && o.a.ret == TEEC_SUCCESS);
        sess = o.a.session;
    }

    /* the client registers WANT bytes; only FILL of them are its memory */
    use(mem, 4096 + FILL);
    reset();
    fd = reg(buf, WANT, 0, &id);
    assert(fd >= 0 && mm_a.count == 1);
    assert(!user_read_hi); /* nothing of the range */
    assert(reg(buf, WANT, 1, &id2) == -EINVAL); /* no input flags */
    assert(reg(buf, 0, 0, &id2) == -EINVAL);

    /* an output memref over all of it: nothing read from it, FILL bytes back, none past them */
    memset(buf, 0, FILL);
    memset(v, 0, sizeof(*v));
    v->p[0] = (struct tee_ioctl_param){.attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, .a = 0, .b = WANT, .c = id};
    reset();
    assert(invoke_ret(v, sess, 2, 1) == TEEC_SUCCESS);
    assert(v->a.ret_origin == TEEC_ORIGIN_TRUSTED_APP && v->p[0].b == FILL);
    assert(user_read_hi <= (uintptr_t)mem + sizeof(*v));
    assert(user_write_lo == (uintptr_t)mem && user_write_hi == (uintptr_t)buf + FILL);
    for (int i = 0; i < FILL; i++) assert((u8)buf[i] == 0xab);

    /* a TA's short buffer or failure writes nothing back */
    memset(buf, 0x11, FILL);
    v->p[0].b = 1000;
    reset();
    assert(invoke_ret(v, sess, 2, 1) == TEEC_ERROR_SHORT_BUFFER && v->p[0].b == FILL);
    assert(user_write_hi <= (uintptr_t)mem + sizeof(*v));
    v->p[0].attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INOUT; v->p[0].b = 64;
    reset();
    assert(invoke_ret(v, sess, 4, 1) == TEEC_ERROR_GENERIC);
    assert(user_write_hi <= (uintptr_t)mem + sizeof(*v));
    reset();
    assert(invoke_ret(v, sess, 3, 1) == TEEC_ERROR_SHORT_BUFFER && v->p[0].b == 164);
    assert(user_write_hi <= (uintptr_t)mem + sizeof(*v));
    assert((u8)buf[0] == 0x11 && (u8)buf[FILL - 1] == 0x11);

    /* an input memref brings its bytes in (at an offset), an output in other memory gets them */
    fd2 = reg(buf + 2048, 512, 0, &id2);
    assert(fd2 >= 0 && mm_a.count == 2);
    for (int i = 0; i < 256; i++) buf[100 + i] = (char)i;
    v->p[0] = (struct tee_ioctl_param){.attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT, .a = 100, .b = 256, .c = id};
    v->p[1] = (struct tee_ioctl_param){.attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, .a = 0, .b = 512, .c = id2};
    assert(invoke_ret(v, sess, 1, 2) == TEEC_SUCCESS && v->p[1].b == 256);
    assert(!memcmp(buf + 2048, buf + 100, 256));
    /* past the registered range, or an input past the caller's memory: bad parameters */
    v->p[1].a = 300;
    assert(invoke_ret(v, sess, 1, 2) == TEEC_ERROR_BAD_PARAMETERS && v->a.ret_origin == TEEC_ORIGIN_TEE);
    v->p[1].a = 0;
    v->p[0].a = FILL - 10;
    assert(invoke_ret(v, sess, 1, 2) == TEEC_ERROR_BAD_PARAMETERS);
    v->p[0].a = 100;
    /* another address space's registration is not this caller's memory */
    task.mm = &mm_b;
    assert(invoke_ret(v, sess, 1, 2) == TEEC_ERROR_BAD_PARAMETERS);
    task.mm = &mm_a;

    /* SHM_ALLOC's memory goes to the TA as it is */
    {
        struct tee_ioctl_shm_alloc_data a = {.size = 256};
        int afd = (int)io(TEE_IOC_SHM_ALLOC, &a);
        struct tee_shm *shm;

        assert(afd >= 0);
        shm = files[afd].private_data;
        assert(shm->va && !shm->mm);
        v->p[1] = (struct tee_ioctl_param){.attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, .a = 0, .b = 256, .c = a.id};
        assert(invoke_ret(v, sess, 1, 2) == TEEC_SUCCESS);
        assert(!memcmp(shm->va, buf + 100, 256));
        put(afd);
    }

    /* a released registration is gone with its address space reference */
    put(fd2);
    assert(mm_a.count == 1);
    v->p[1].c = id2;
    assert(invoke_ret(v, sess, 1, 2) == TEEC_ERROR_BAD_PARAMETERS);
    put(fd);
    assert(mm_a.count == 0);
    tee_release(NULL, &dev);
    lgemu_tee_remove(&tas);
    printf("ok\n");
    return 0;
}
"""


@pytest.mark.skipif(
    UAPI is None, reason="no unpacked kernel source: subprojects/linux-*/include/uapi/linux/tee.h"
)
def test_tee_registered_memory(tmp_path):
    deep = tmp_path / "src"
    deep.mkdir()
    shutil.copy(MODULE / "tee.c", deep)
    shutil.copy(MODULE / "lgemu-tee.h", deep)
    (deep / "lgemu-drv.h").write_text(STUB_DRV_H)
    (deep / "lgemu.h").write_text('#include "fixture.h"\n')
    linux = tmp_path / "linux"
    (linux / "sched").mkdir(parents=True)
    for name in (
        "anon_inodes",
        "compat",
        "device",
        "file",
        "fs",
        "idr",
        "kref",
        "mm",
        "module",
        "mutex",
        "sched",
        "sched/mm",
        "slab",
        "uaccess",
        "vmalloc",
        "types",
    ):
        (linux / f"{name}.h").write_text('#include "fixture.h"\n')
    (linux / "tee.h").write_text('#include "fixture.h"\n#include "uapi-tee.h"\n')
    text = UAPI.read_text().replace("#include <linux/types.h>", "")
    (tmp_path / "uapi-tee.h").write_text(text)
    (tmp_path / "fixture.h").write_text(FIXTURE)
    (deep / "runner.c").write_text(RUNNER)
    exe = tmp_path / "runner"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-I",
            str(tmp_path),
            "-I",
            str(deep),
            "-o",
            str(exe),
            str(deep / "runner.c"),
        ],
        check=True,
    )
    assert subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout == "ok\n"
