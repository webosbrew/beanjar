// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The secure world behind /dev/lg/se0 as the O22 family's client asks it (libkadaptor 2.0.1's
 * teec_* and ca_*, statically in kadpd, se_kadpd and gal_renderd too; W22O 13.30.56 on, W23O,
 * W24G, W24O, W25G, W25O, W26O): docs/research/video/capture-histogram.md, "O22 family: the
 * secure element".
 *
 * A request is written into the window (the SE region's last 16 KiB) and RUN_TZ_OP runs it:
 *
 *   +0x00 w0 the request: 0 open, 1 invoke, 2 close
 *   +0x04 w1 an invoke's command
 *   +0x0c w3 the session (an open answers it: the TA's taid, as the client requires)
 *   +0x10 w4 the result, +0x14 w5 its origin (answered)
 *   +0x20 four parameters of 32 bytes: type @+0, a @+8, b @+0x10 (u64); a value (types 1..3) a
 *         and b; a temporary memref (5..7) its physical address in the SE region and its size
 *   +0x28 an open's TA UUID, its canonical (big-endian) bytes
 *
 * All verified from W24G 33.20.23's and W24O 23.23.30's client. The stock driver answers through
 * the secure world and the flag word; here the request is answered before RUN_TZ_OP returns and
 * the flag stays 0.
 *
 * TAs: pqeuta (picture-quality histogram, libpqeca's romeo_thread, UUID
 * b9e46c38-618e-11ee-8c99-0242ac120002) stood in for from lgemu's capture histogram
 * (capture-histogram.c, lgemu-drv.h); every other UUID answers its open
 * TEEC_ERROR_ITEM_NOT_FOUND from the TEE, as an absent TA: keymanager3, securitymanager, HDCP 2,
 * the DRM modules and the rest get no secure world, and no device keys. */
#define pr_fmt(fmt) KBUILD_MODNAME ": se: " fmt
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/sched.h>
#include <linux/string.h>
#include <linux/unaligned.h>

#include "lgemu-drv.h"
#include "lgemu-tee.h"
#include "se-tee.h"

#define REQ_OPEN   0
#define REQ_INVOKE 1
#define REQ_CLOSE  2
#define W_REQUEST  0x00
#define W_COMMAND  0x04
#define W_SESSION  0x0c
#define W_RESULT   0x10
#define W_ORIGIN   0x14
#define W_PARAMS   0x20
#define W_PARAM    0x20 /* a parameter's slot */
#define W_UUID     0x28
#define PARAMS     4
#define SESSIONS   16

/* GlobalPlatform's parameter types, as the client writes them */
#define T_VALUE_IN  1
#define T_VALUE_OUT 2
#define T_VALUE_IO  3
#define T_MEMREF_IN 5
#define T_MEMREF_IO 7

struct se_ta {
    const char *name;
    u8 uuid[16];
    /* the session id an open answers: the TA's index in the client's UUID table (uta_uuid), which
     * ca_invoke_command requires (is_valid_ca_session: the id must equal the UUID's taid, or it
     * returns -EINVAL without a request; verified in W24G 33.20.23's libkadaptor). Not 0. */
    u32 taid;
    u32 (*open)(void);
    u32 (*invoke)(u32 cmd, struct lgemu_ta_param *p, const void *owner);
    void (*close)(void);
};

/* one session a TA, its id the TA's taid */
static struct {
    u32 id;
    const struct se_ta *ta;
} sessions[SESSIONS];

/* UUIDs whose open was logged */
static u8 seen[32][16];
static unsigned int seen_count;

static void log_open(const u8 *uuid, const char *what)
{
    unsigned int i;

    for (i = 0; i < seen_count; i++)
        if (!memcmp(seen[i], uuid, 16))
            return;
    if (seen_count < ARRAY_SIZE(seen))
        memcpy(seen[seen_count++], uuid, 16);
    pr_info("TA %pUb (%s): %s\n", uuid, current->comm, what);
}

/* ---- pqeuta ---- */

/* Verified from pqeuta_o22.ta: commands 0 INIT, 10 START (a 0x34-byte message: the preset byte at
 * 0, the capture's Y and C addresses at 0x20 and 0x24, refused when 0), 8 GET (one 1540-byte block,
 * its index the buffer's first word), 9 UNINIT; any other is "Invalid session_cmd",
 * BAD_PARAMETERS. Here START starts lgemu's histogram and takes its latest blocks, GET hands one
 * out. romeo_thread runs INIT, START, GET and UNINIT every iteration, so UNINIT leaves the
 * histogram running (a restart would discard its data); the session's close stops it, as does
 * closing the file that started it (a process gone). The capture addresses are only checked: the
 * blocks are lgemu's. */
#define PQ_INIT     0
#define PQ_GET      8
#define PQ_UNINIT   9
#define PQ_START    10
#define PQ_START_SZ 0x34

static struct {
    bool started, preset_set, data;
    u32 preset;
    const void *owner; /* the file whose START started it */
    u8 blocks[LGEMU_HIST_BLOCKS * LGEMU_HIST_BLOCK];
} pq;

static void pq_stop(void)
{
    lgemu_capture_histogram_stop(&pq.started);
    pq.preset_set = false;
    pq.owner = NULL;
}

static u32 pq_open(void)
{
    return TEEC_SUCCESS;
}

static u32 pq_start(struct lgemu_ta_param *p, const void *owner)
{
    u8 *msg = p[0].buf;
    u32 preset;
    unsigned int i;
    int err;

    if (p[0].size != PQ_START_SZ)
        return TEEC_ERROR_BAD_PARAMETERS;
    preset = msg[0]; /* a byte: romeo_thread puts it over romeo_msg's first byte only */
    if (!get_unaligned_le32(msg + 0x20))
        return 0xffffffffu; /* the real TA's */
    if (!get_unaligned_le32(msg + 0x24))
        return 0xfffffffeu;
    if (!lgemu_capture_histogram_count(preset))
        return TEEC_ERROR_BAD_PARAMETERS; /* our choice: the real TA does not check */
    lgemu_capture_histogram_start(&pq.started);
    pq.owner = owner;
    /* a preset schedules the next update: only a change sets it, or no update would come */
    if (!pq.preset_set || pq.preset != preset) {
        lgemu_capture_histogram_preset(&pq.started, preset);
        pq.preset = preset;
        pq.preset_set = true;
    }
    err = lgemu_capture_histogram_blocks(&pq.started, pq.blocks, LGEMU_HIST_BLOCKS);
    if (!err != pq.data) /* logged as it changes */
        pr_info("pqeuta: %s\n", err ? "no histogram data" : "histogram data");
    pq.data = !err;
    if (err) { /* no data yet: empty blocks */
        memset(pq.blocks, 0, sizeof(pq.blocks));
        for (i = 0; i < LGEMU_HIST_BLOCKS; i++)
            put_unaligned_le32(i, pq.blocks + i * LGEMU_HIST_BLOCK);
    }
    return TEEC_SUCCESS;
}

static u32 pq_command(u32 cmd, struct lgemu_ta_param *p, const void *owner)
{
    u32 index;

    if (cmd != PQ_INIT && cmd != PQ_GET && cmd != PQ_UNINIT && cmd != PQ_START)
        return TEEC_ERROR_BAD_PARAMETERS;
    if (p[0].type < T_MEMREF_IN || p[0].type > T_MEMREF_IO)
        return TEEC_ERROR_BAD_PARAMETERS;
    switch (cmd) {
    case PQ_START:
        return pq_start(p, owner);
    case PQ_GET:
        if (p[0].size < LGEMU_HIST_BLOCK)
            return TEEC_ERROR_BAD_PARAMETERS;
        index = get_unaligned_le32(p[0].buf);
        if (index >= LGEMU_HIST_BLOCKS)
            return TEEC_ERROR_BAD_PARAMETERS; /* our choice: the real TA does not check */
        memcpy(p[0].buf, pq.blocks + index * LGEMU_HIST_BLOCK, LGEMU_HIST_BLOCK);
        return TEEC_SUCCESS;
    case PQ_UNINIT: /* every iteration: the shared histogram keeps running between them */
        return TEEC_SUCCESS;
    }
    return TEEC_SUCCESS; /* INIT */
}

/* each (command, result) logged the first time, with the first parameter's type and size */
static u32 pq_invoke(u32 cmd, struct lgemu_ta_param *p, const void *owner)
{
    static u32 logged[16][2];
    static unsigned int count;
    u32 ret = pq_command(cmd, p, owner);
    unsigned int i;

    for (i = 0; i < count; i++)
        if (logged[i][0] == cmd && logged[i][1] == ret)
            return ret;
    if (count < ARRAY_SIZE(logged)) {
        logged[count][0] = cmd;
        logged[count++][1] = ret;
        pr_info("pqeuta command %u (%s): param 0 type %u size %zu: %#x\n", cmd, current->comm,
                p[0].type, p[0].size, ret);
    }
    return ret;
}

static const struct se_ta tas[] = {
    {.name = "pqeuta",
     .uuid = {0xb9, 0xe4, 0x6c, 0x38, 0x61, 0x8e, 0x11, 0xee, 0x8c, 0x99, 0x02, 0x42, 0xac, 0x12,
              0x00, 0x02},
     .taid = 10, /* uta_uuid's entry 10 in every build that has pqeuta */
     .open = pq_open,
     .invoke = pq_invoke,
     .close = pq_stop},
};

/* ---- the window ---- */

static int session_of(u32 id)
{
    int i;

    for (i = 0; i < SESSIONS; i++)
        if (id && sessions[i].id == id)
            return i;
    return -1;
}

static u32 open_session(const u8 *w, u32 *id, u32 *origin)
{
    const u8 *uuid = w + W_UUID;
    const struct se_ta *ta = NULL;
    unsigned int i;
    int slot = -1;
    u32 ret;

    for (i = 0; i < ARRAY_SIZE(tas); i++)
        if (!memcmp(tas[i].uuid, uuid, 16))
            ta = &tas[i];
    if (!ta) {
        log_open(uuid, "no TA, item not found");
        return TEEC_ERROR_ITEM_NOT_FOUND;
    }
    *origin = TEEC_ORIGIN_TRUSTED_APP;
    *id = ta->taid;
    if (session_of(ta->taid) >= 0) /* open already: the same session */
        return TEEC_SUCCESS;
    for (i = 0; i < SESSIONS && slot < 0; i++)
        if (!sessions[i].id)
            slot = i;
    if (slot < 0)
        return TEEC_ERROR_OUT_OF_MEMORY;
    ret = ta->open();
    if (ret) {
        *id = 0;
        return ret;
    }
    sessions[slot].ta = ta;
    sessions[slot].id = ta->taid;
    log_open(uuid, ta->name);
    return TEEC_SUCCESS;
}

/* the parameters of an invoke; a memref must lie in the SE region, as pqeuta checks */
static u32 params_of(const struct se_tee_rwsm *r, const u8 *w, struct lgemu_ta_param *p)
{
    unsigned int i;

    for (i = 0; i < PARAMS; i++) {
        const u8 *s = w + W_PARAMS + i * W_PARAM;
        u64 a = get_unaligned_le64(s + 8), b = get_unaligned_le64(s + 0x10);

        memset(&p[i], 0, sizeof(p[i]));
        p[i].type = get_unaligned_le32(s);
        if (p[i].type >= T_VALUE_IN && p[i].type <= T_VALUE_IO) {
            p[i].a = a;
            p[i].b = b;
        } else if (p[i].type >= T_MEMREF_IN && p[i].type <= T_MEMREF_IO) {
            if (a < r->base || b > r->size || a - r->base > r->size - b)
                return TEEC_ERROR_BAD_PARAMETERS;
            p[i].buf = r->mem + (a - r->base);
            p[i].size = b;
        } else if (p[i].type) {
            return TEEC_ERROR_BAD_PARAMETERS;
        }
    }
    return TEEC_SUCCESS;
}

void lx_se_tee_request(const struct se_tee_rwsm *r, const void *owner)
{
    u8 *w = r->mem + r->size - SE_TEE_WINDOW;
    u32 request = get_unaligned_le32(w + W_REQUEST), id = get_unaligned_le32(w + W_SESSION);
    u32 ret = TEEC_ERROR_BAD_PARAMETERS, origin = TEEC_ORIGIN_TEE;
    struct lgemu_ta_param p[PARAMS];
    int s;

    switch (request) {
    case REQ_OPEN:
        id = 0;
        ret = open_session(w, &id, &origin);
        break;
    case REQ_INVOKE:
        s = session_of(id);
        if (s < 0)
            break;
        ret = params_of(r, w, p);
        if (ret)
            break;
        ret = sessions[s].ta->invoke(get_unaligned_le32(w + W_COMMAND), p, owner);
        origin = TEEC_ORIGIN_TRUSTED_APP;
        break;
    case REQ_CLOSE:
        s = session_of(id);
        if (s < 0)
            break;
        if (sessions[s].ta->close)
            sessions[s].ta->close();
        sessions[s].id = 0;
        ret = TEEC_SUCCESS;
        break;
    }
    put_unaligned_le32(id, w + W_SESSION);
    put_unaligned_le32(ret, w + W_RESULT);
    put_unaligned_le32(origin, w + W_ORIGIN);
}

void lx_se_tee_release(const void *owner)
{
    if (owner && pq.owner == owner)
        pq_stop();
}

void lx_se_tee_exit(void)
{
    unsigned int i;

    for (i = 0; i < SESSIONS; i++)
        if (sessions[i].id && sessions[i].ta->close)
            sessions[i].ta->close();
    memset(sessions, 0, sizeof(sessions));
    pq_stop();
}
