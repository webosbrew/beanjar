// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* mstar-utopia.ko's stand-in TA behind lgemu.ko's /dev/tee0 (lgemu/tee.c): MStar's secure video
 * path TA (SVP, UUID c305a84a-b4a5-11e8-96f8-529269fb1459, W18A's /lib/optee_armtz), with svp_ta=1.
 *
 * W18A's board HAL (libhal_msd96alvx's HAL_VSC_VDO_Disconnect) runs the SVP mute sequence at
 * every video disconnect, clear content included and with no gate: libkadaptor's
 * Mstar_DRM_SVP_TEEInit (TEEC_InitializeContext), Mstar_DRM_SVP_OpenSession (TEEC_OpenSession of
 * this UUID into a zeroed session on the stack), Set_Mute_Flag(1), Set_Scaler_Status(0) where the
 * scaler was secure, TEEC_CloseSession. None of the results is checked, and libteec's
 * TEEC_InvokeCommand and TEEC_CloseSession read session->ctx->fd: with the TA answering
 * TEEC_ERROR_ITEM_NOT_FOUND (no TA) the session stays zero and tvservice's videosinkmanage thread
 * faults at 0 when a web video ends, after which no video sink registers again. A real set has the
 * TA, whose sessions open.
 *
 * Only what clear playback sends is answered. The client's commands (Mstar_DRM_SVP_*):
 *   15 Set_Mute_Flag (p0 value in: 1 mute, 0 unmute; p1 value out)      success, kept
 *   16 Set_Scaler_Status (p0 value in: the scaler's secure state)        success, kept
 *   13 Close                                                             success
 *   5 Set_Reformatter, 6 Get_Secure_Buffer_Handle, 7 GetAUInformation, 8 FlushSecureDecryptBuffer,
 *   9 CopyToSecureDecryptBuffer, 10 MoveContentToCPB, 11 LOCK, 12 UNLOCK, 14 SetConfig and any
 *   other: TEEC_ERROR_NOT_SUPPORTED. These are the secure buffers of protected content (DRM),
 *   which the emulator does not have; no secure memory, key or decryption is modelled.
 * Every other UUID is TEEC_ERROR_ITEM_NOT_FOUND, as with no TA. /proc/mstar-utopia/optee counts
 * each (TA, command, result) (the mailbox TEE's is .../tee); the first call of each command is
 * logged with its parameter types. */
#include <linux/module.h>
#include <linux/proc_fs.h>
#include <linux/sched.h>
#include <linux/slab.h>
#include <linux/tee.h>
#include <linux/unaligned.h>

#include "lgemu-drv.h"
#include "lgemu-tee.h"
#include "private.h"

static bool svp_ta;
module_param(svp_ta, bool, 0444);
MODULE_PARM_DESC(svp_ta, "MStar's SVP TA (the secure video path's mute and scaler flags) behind "
                         "lgemu.ko's /dev/tee0");

#define OPEN 0xffffffffu /* the "command" of a session's open, in the counts */

enum svp_cmd {
    SVP_CLOSE = 13,
    SVP_SET_MUTE_FLAG = 15,
    SVP_SET_SCALER_STATUS = 16,
};

static int tee_show(char *buf, size_t size, const struct lgemu_count *e)
{
    if (e->a == OPEN)
        return scnprintf(buf, size, "%s open: %lu (%#x)\n", e->what, e->count, e->b);
    return scnprintf(buf, size, "%s command %u: %lu (%#x)\n", e->what, e->a, e->count, e->b);
}

DEFINE_LGEMU_COUNTS(tee_counts, 32, 64, tee_show); /* (TA, command, result) */

/* ---- the TA ---- */
static u32 seen[24];
static unsigned int seen_count;

/* whether what is new (logged once); under tee.c's lock */
static bool first(u32 what)
{
    for (unsigned int i = 0; i < seen_count; i++)
        if (seen[i] == what)
            return false;
    if (seen_count < ARRAY_SIZE(seen))
        seen[seen_count++] = what;
    return true;
}

static u32 types_of(const struct lgemu_ta_param *p)
{
    return p[0].type | p[1].type << 4 | p[2].type << 8 | p[3].type << 12;
}

/* a session's flags, as the secure world keeps them for the scaler */
struct svp_session {
    u32 mute, scaler;
};

static u32 svp_open(void **state, struct lgemu_ta_param *p)
{
    struct svp_session *s = kzalloc(sizeof(*s), GFP_KERNEL);

    if (!s)
        return TEEC_ERROR_OUT_OF_MEMORY;
    *state = s;
    lgemu_count(&tee_counts, "svp", OPEN, TEEC_SUCCESS);
    return TEEC_SUCCESS;
}

static u32 svp_invoke(void *state, u32 cmd, struct lgemu_ta_param *p)
{
    struct svp_session *s = state;
    u32 types = types_of(p), ret;

    switch (cmd) {
    case SVP_SET_MUTE_FLAG:
    case SVP_SET_SCALER_STATUS:
        if (p[0].type != TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT) {
            ret = TEEC_ERROR_BAD_PARAMETERS;
            break;
        }
        if (cmd == SVP_SET_MUTE_FLAG)
            s->mute = p[0].a;
        else
            s->scaler = p[0].a;
        ret = TEEC_SUCCESS;
        break;
    case SVP_CLOSE:
        ret = TEEC_SUCCESS;
        break;
    default:
        ret = TEEC_ERROR_NOT_SUPPORTED;
    }
    lgemu_count(&tee_counts, "svp", cmd, ret);
    if (first(cmd))
        pr_info("tee: svp command %u (%s): params %#x, a %u: %#x\n", cmd, current->comm, types,
                p[0].a, ret);
    return ret;
}

static void svp_close(void *state)
{
    kfree(state);
}
/* ---- end of the TA ---- */

static const struct lgemu_ta tas[] = {
    {.name = "svp",
     .uuid = {0xc3, 0x05, 0xa8, 0x4a, 0xb4, 0xa5, 0x11, 0xe8, 0x96, 0xf8, 0x52, 0x92, 0x69, 0xfb,
              0x14, 0x59},
     .open = svp_open,
     .invoke = svp_invoke,
     .close = svp_close},
};

static const struct lgemu_ta *ta_find(const u8 *uuid)
{
    for (size_t i = 0; i < ARRAY_SIZE(tas); i++)
        if (!memcmp(tas[i].uuid, uuid, 16))
            return &tas[i];
    return NULL;
}

/* a UUID with no TA: counted under its first word, logged once a UUID (as far as the table goes) */
static void ta_unknown(const u8 *uuid)
{
    u32 word = get_unaligned_be32(uuid);

    lgemu_count(&tee_counts, "no TA", word, TEEC_ERROR_ITEM_NOT_FOUND);
    if (first(word | 1))
        pr_info("tee: no TA %pUb (%s): item not found\n", uuid, current->comm);
}

static const struct lgemu_tee_tas mstar_tas = {.find = ta_find, .unknown = ta_unknown};
static bool added;

int svp_ta_add(struct proc_dir_entry *dir)
{
    int err;

    if (!svp_ta)
        return 0;
    if (!proc_create_data("optee", 0444, dir, &lgemu_counts_proc_ops, &tee_counts))
        return -ENOMEM;
    err = lgemu_tee_add(&mstar_tas);
    added = !err;
    if (!err)
        pr_info("tee: /dev/tee0 with MStar's SVP TA\n");
    return err;
}

void svp_ta_remove(void)
{
    if (added)
        lgemu_tee_remove(&mstar_tas);
    added = false;
}
