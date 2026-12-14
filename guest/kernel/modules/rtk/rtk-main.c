// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* rtk.ko: Realtek's kernel drivers, as far as Realtek's KADP userland (libkadaptor, LG's build of
 * it) needs them to bring itself up. The first user is W19P (K5LP, RTD2872, webOS 4.10); the
 * interface is Realtek's and the same on K6LP and K8HP, so the chip's values are parameters, from
 * the chip table (guest/targets/soc/, through boot.conf's SOC_MODULES), not
 * compiled in.
 *
 * One physical store backs everything: zeroed pages by physical address ("PA"), allocated as they
 * are first touched and shared by every mapping of the same address. Two parts of it mean
 * something to the userland:
 *
 * - RBUS, the register window (rbus_phys, rbus_size), which /dev/auth's MAP puts into every KADP
 *   process. A register reads back what was last written; reg_init gives power-on values and
 *   clock90k the two registers of the 90 kHz system clock, which the module keeps current.
 * - DCU1 and DCU2, the memory /dev/auth's ALLOC and ALLOCAV and /dev/rtkmem's ALLOC hand out
 *   (dcu1_base ... dcu2_size), each block's PA in its first word as Realtek's allocator leaves it.
 *
 * The audio and video CPUs are not there: the module answers their RPCs itself (/dev/rpc*), with
 * an idle hardware's "done" of the size the caller's stub decodes, sizes given per firmware by the
 * rpc_* parameters. The other Realtek device nodes the userland opens (nodes=) accept every ioctl
 * without touching its argument, counted in /proc/rtk/ioctl, as mstar-utopia's /proc/utopia is;
 * a few of them are modelled (sys-misc's micom, rtkaudio's memory, CEC's wait, the scaler's VT
 * capture, the scaler's windows for the viewer: ucom_node, allocs, waits, vt, vsc, v4l2_vsc).
 *
 * /dev/gfx is Realtek's GAL gfx driver (rtk_kadp_gal_gfx.c: class and region "gal_gfx", a dynamic
 * major, the node "gfx"), here the graphics memory the soc layer's DILE_GAL maps (lgemu.ko's
 * gfx.c); its ioctls (KADP's GAL, which the shim replaces) are not answered.
 *
 * Every ioctl is the 32-bit userland's: the structures are its layouts, and compat_ioctl is the
 * same handler (all 32-bit KADPs so far; W22H's arm64 kernel serves the same). */
#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt
#include <linux/fb.h>
#include <linux/vmalloc.h>
#include <linux/anon_inodes.h>
#include <linux/bitmap.h>
#include <linux/compat.h>
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/kobject.h>
#include <linux/math64.h>
#include <linux/mm.h>
#include <linux/mman.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/proc_fs.h>
#include <linux/sched.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/string.h>
#include <linux/sysfs.h>
#include <linux/uaccess.h>
#include <linux/wait.h>
#include <linux/workqueue.h>
#include <linux/unaligned.h>

#include "lgemu-drv.h"
#include "lgemu-i2c.h"
#include "rtk-internal.h"
#include "../../../../include/webos-video.h"

/* ---- generic node parameters ---- */

static char *nodes[64];
static int nodes_count;
module_param_array(nodes, charp, &nodes_count, 0444);
MODULE_PARM_DESC(nodes, "device nodes whose every ioctl answers 0, counted (rtkaudio, vscdev, "
                        "mcp/core, ...)");

/* Nodes whose driver hands out memory by physical address (rtkaudio's RTKAUDIO_IOC_ALLOC/FREE,
 * which KADP's RTKAudio_Malloc then maps through /dev/rtkmem): node:alloc:free, the two ioctl
 * numbers. The alloc's argument is the size, by value, and it returns the block's PA (DCU1 first),
 * > 0; the free's is the PA. The blocks are the system's, not a file's: they are handed to other
 * processes and the audio CPU, and live until freed. */
static char *allocs[8];
static int allocs_count;
module_param_array(allocs, charp, &allocs_count, 0444);
MODULE_PARM_DESC(allocs, "ioctls that allocate and free memory by PA, node:alloc_cmd:free_cmd");

/* Ioctls that keep what one process sets for the others to get (rtkaudio's
 * RTKAUDIO_IOC_SET_STATUS/GET_STATUS on W17P, _IOW/_IOR('a', 6/7, int): the audio HAL's resource,
 * flow and input states that every KADP client shares, which tvservice's HAL_AUDIO reads back
 * before it walks them): node:get_cmd:set_cmd. The argument is {u32 index (< 8), u32 buffer,
 * u32 size}; get copies what the last set of that index stored, zeros past it (and for an index
 * never set: Realtek's driver starts them zeroed). */
static char *stores[4];
static int stores_count;
module_param_array(stores, charp, &stores_count, 0444);
MODULE_PARM_DESC(stores,
                 "ioctls that keep a blob per index for every process, node:get_cmd:set_cmd");
#define STORE_SLOTS 8
#define STORE_MAX   (64 << 10)

/* Ioctls that wait for an event no emulated hardware ever has (CEC's receive): node:cmd. They sleep
 * until a signal, or fail at once with O_NONBLOCK as Realtek's do when nothing came (-EFAULT). An
 * accept-all answer would hand the caller an empty event and it would ask again at once. */
static char *waits[16];
static int waits_count;
module_param_array(waits, charp, &waits_count, 0444);
MODULE_PARM_DESC(waits, "ioctls that wait for an event that never comes, node:cmd");
/* ARC on or off: KADP_VFE_ARC_Enable's _IOW('w', 0x8f, int) on /dev/vfedev (W19P), whose int
 * lgemu keeps as the sound output's "VFE ARC Enable" (lgemu snd.c, /proc/lgemu/sound_out) */
static char *arc_ioctl;
module_param(arc_ioctl, charp, 0444);
MODULE_PARM_DESC(arc_ioctl, "the ARC enable ioctl, node:cmd (W19P vfedev:0x4004778f); unset: not "
                            "recorded");
static char arc_node[16];
static u32 arc_cmd;

/* the CPUs KADP has RPC rings to (rtk-rpc.c), each a ring there and one back, four minors: three
 * (the audio CPU and the two video CPUs, rpc0..11) on K5LP and later; four on the older chips
 * (W16K, W16P, W17P), whose KADP also opens rpc12..15, the rings of the KCPU's TeeManager
 * (SECURE_SYSTEM, program 501) */
static unsigned int rpc_cpus = 3;
module_param(rpc_cpus, uint, 0444);
MODULE_PARM_DESC(rpc_cpus, "the CPUs with RPC rings, /dev/rpc0 to rpc<4n-1> (3 or 4; default 3)");

/* the TEE (tee.c): /dev/tee0, OP-TEE's user ABI, with the stand-in TAs of tee-ta.c */
static bool tee;
module_param(tee, bool, 0444);
MODULE_PARM_DESC(tee, "make /dev/tee0, the TEE with the stand-in TAs");

static int ioctl_show(char *buf, size_t size, const struct lgemu_count *e)
{
    return scnprintf(buf, size, "%s ioctl %#x: %lu\n", e->what, e->a, e->count);
}

DEFINE_LGEMU_COUNTS(ioctl_counts, 256, 64, ioctl_show);

void rtk_count_ioctl(const char *dev, unsigned int cmd)
{
    lgemu_count(&ioctl_counts, dev, cmd, 0);
}

/* an ioctl a modelled device does not know: counted, and logged the first time, with its answer */
long rtk_unhandled(const char *dev, unsigned int cmd, long ret)
{
    rtk_count_ioctl(dev, cmd);
    return lgemu_ioctl_unhandled(&ioctl_counts, dev, cmd, ret);
}

long rtk_mark_unhandled(const char *dev, unsigned int cmd, long ret)
{
    return lgemu_ioctl_unhandled(&ioctl_counts, dev, cmd, ret);
}

/* ---- the other device nodes: every ioctl 0, its argument untouched, counted ---- */

static const char *node_names[ARRAY_SIZE(nodes)];

static int node_open(struct inode *inode, struct file *file);

static DECLARE_WAIT_QUEUE_HEAD(never);

/* waits= and allocs=, parsed */
static struct {
    char node[NODE_NAME_LEN];
    u32 cmd;
} wait_rules[ARRAY_SIZE(waits)];
static struct {
    char node[NODE_NAME_LEN];
    u32 alloc, free;
} alloc_rules[ARRAY_SIZE(allocs)];
static struct {
    char node[NODE_NAME_LEN];
    u32 get, set;
    struct mutex lock;
    void *blob[STORE_SLOTS];
    u32 size[STORE_SLOTS];
} store_rules[ARRAY_SIZE(stores)];

static int node_rules_parse(void)
{
    if (arc_ioctl && lgemu_parse_named(arc_ioctl, arc_node, sizeof(arc_node), 0, &arc_cmd, 1)) {
        pr_err("arc_ioctl=%s: not node:cmd\n", arc_ioctl);
        return -EINVAL;
    }
    for (int i = 0; i < waits_count; i++) {
        if (lgemu_parse_named(waits[i], wait_rules[i].node, NODE_NAME_LEN, 0, &wait_rules[i].cmd,
                              1)) {
            pr_err("waits=%s: not node:cmd\n", waits[i]);
            return -EINVAL;
        }
    }
    for (int i = 0; i < allocs_count; i++) {
        u32 v[2];

        if (lgemu_parse_named(allocs[i], alloc_rules[i].node, NODE_NAME_LEN, 0, v, 2)) {
            pr_err("allocs=%s: not node:alloc_cmd:free_cmd\n", allocs[i]);
            return -EINVAL;
        }
        alloc_rules[i].alloc = v[0];
        alloc_rules[i].free = v[1];
    }
    for (int i = 0; i < stores_count; i++) {
        u32 v[2];

        if (lgemu_parse_named(stores[i], store_rules[i].node, NODE_NAME_LEN, 0, v, 2)) {
            pr_err("stores=%s: not node:get_cmd:set_cmd\n", stores[i]);
            return -EINVAL;
        }
        store_rules[i].get = v[0];
        store_rules[i].set = v[1];
        mutex_init(&store_rules[i].lock);
    }
    return 0;
}

static void stores_free(void)
{
    for (int i = 0; i < stores_count; i++)
        for (int j = 0; j < STORE_SLOTS; j++)
            kvfree(store_rules[i].blob[j]);
}

/* stores= for node and cmd: the rule's index, *set whether cmd is its set; -1 neither */
static int node_store(const char *node, unsigned int cmd, bool *set)
{
    for (int i = 0; i < stores_count; i++) {
        if (strcmp(store_rules[i].node, node))
            continue;
        if (cmd == store_rules[i].get || cmd == store_rules[i].set) {
            *set = cmd == store_rules[i].set;
            return i;
        }
    }
    return -1;
}

static long node_store_ioctl(int i, bool set, unsigned long arg)
{
    u32 a[3];
    void __user *buf;
    long ret = 0;

    if (copy_from_user(a, compat_ptr(arg), sizeof(a)))
        return -EFAULT;
    if (a[0] >= STORE_SLOTS || a[2] > STORE_MAX)
        return -EINVAL;
    buf = compat_ptr(a[1]);
    mutex_lock(&store_rules[i].lock);
    if (set) {
        void *blob = kvmalloc(a[2] ? a[2] : 1, GFP_KERNEL);

        if (!blob)
            ret = -ENOMEM;
        else if (copy_from_user(blob, buf, a[2])) {
            kvfree(blob);
            ret = -EFAULT;
        } else {
            kvfree(store_rules[i].blob[a[0]]);
            store_rules[i].blob[a[0]] = blob;
            store_rules[i].size[a[0]] = a[2];
        }
    } else {
        u32 n = min(a[2], store_rules[i].size[a[0]]);

        if (n && copy_to_user(buf, store_rules[i].blob[a[0]], n))
            ret = -EFAULT;
        else if (a[2] > n && clear_user(buf + n, a[2] - n))
            ret = -EFAULT;
    }
    mutex_unlock(&store_rules[i].lock);
    return ret;
}

/* whether node's ioctl cmd is one of waits= */
static bool node_waits(const char *node, unsigned int cmd)
{
    for (int i = 0; i < waits_count; i++)
        if (wait_rules[i].cmd == cmd && !strcmp(wait_rules[i].node, node))
            return true;
    return false;
}

/* allocs= for node and cmd: 1 alloc, 2 free, 0 neither */
static int node_alloc_kind(const char *node, unsigned int cmd)
{
    for (int i = 0; i < allocs_count; i++) {
        if (strcmp(alloc_rules[i].node, node))
            continue;
        if (cmd == alloc_rules[i].alloc)
            return 1;
        if (cmd == alloc_rules[i].free)
            return 2;
    }
    return 0;
}

/* ---- the audio decoder's mailbox (rtkaudio, W20H's librpccore) ----
 *
 * Realtek's librpccore (codec_rtk.c) drives the audio CPU's decoder through one ioctl on its own
 * /dev/rtkaudio file per decoder, adec_ioctl's command (W20H: _IOW('a', 6, u32), 0x40046106): the
 * argument is {u32 index, u32 msg, u32 msg_size}, index adec_ioctl's (13; the other indexes are
 * KADP's HAL settings, accepted as every other ioctl), msg a user {u32 op, u32 arg, u32 size}, arg
 * the op's payload or a plain value. Answered as an idle audio CPU would (static reading of W20H
 * 04.74.00.01's librpccore: CreateAudioDecoder, create_codec, its ring query helper):
 *   15 create the decoder: msg's {op, arg} become {S_OK, a new instance id}
 *   0  create its output agent ({-1, 7}, the request of libracodec's AUDIO_RPC_ToAgent_Create_0):
 *      the same, an id as rtk-rpc.c's Create gives one
 *   17, 18, 19  a decoder ring (an output, the input, the input's second): the payload, a
 *      PRIVATEINFO_RETURNVAL {instanceID, info[16]}, gets info[0] = the ring's size, info[1] = its
 *      64-byte header's PA, info[2] = its data's PA, memory as allocs= hands out, freed when the
 *      file closes; librpccore maps both through /dev/rtkmem
 *   21 the bitstream ring librpccore made itself (its header's PA in payload word 2): noted for
 *      rtk-adsp.c, the audio CPU's reader of it
 *   4  a PrivateInfo {instanceID, type, ...}, answered in place in word 1 (FUN_0001cdc4 reads it
 *      back): type 0x12 (GET_PCM_IN_PIN, librpccore's InitRingBuf for its half-tunnel type-7
 *      instance) the lowest AO input pin no one has (adsp-core.c), the file's until type 0x13 gives
 *      it back (word 2) or the file closes; with none free the call fails, as the audio CPU's
 *      assertion would. Other types are left alone.
 * Every other op (state, flush, focus, destroy: the caller reads nothing back) answers 0 and leaves
 * msg alone. ADEC_RING is ours: the audio CPU's own ring sizes are not known. */
static char *adec_ioctl;
module_param(adec_ioctl, charp, 0444);
MODULE_PARM_DESC(adec_ioctl, "the audio decoder's mailbox ioctl, node:cmd:index (W20H "
                             "rtkaudio:0x40046106:13); unset: accepted as any other");
static char adec_node[NODE_NAME_LEN];
static u32 adec_rule[2]; /* cmd, index */
#define ADEC_OK        0x10000000
#define ADEC_RING      (64 << 10)
#define ADEC_RING_HDR  64
#define ADEC_REPLY_MAX 72
#define ADEC_IDS       64

/* adec_table: the register that holds the PA of the audio CPU's page of decoder instances
 * (W20H 0xb8006074). librpccore's InitailizeComponent maps that page and appends an entry,
 * {instance id, pid, ...} big-endian, at {u32 max, u32 count}'s count, which it takes modulo max
 * (static reading of W20H 04.74.00.01's librpccore). On a set the audio CPU's firmware sets it
 * up; here it is one zeroed page, made at the first decoder, max what fits a page. Unset, the
 * register reads 0 and every create appends to whatever lies at PA 0, until the count runs off
 * the mapping (a crash a few decoders into a boot). */
static unsigned int adec_table;
module_param(adec_table, uint, 0444);
MODULE_PARM_DESC(adec_table, "the register holding the PA of the audio decoders' instance page "
                             "(W20H 0xb8006074); unset: none");
#define ADEC_TABLE_ENTRY 12
#define ADEC_TABLE_HEAD  8
static DECLARE_BITMAP(adec_ids, ADEC_IDS); /* in use; 0 never given */
static struct adsp_pins adec_pins;         /* under adec_lock */
static bool adsp_link_added;
#define ADEC_OP_BITSTREAM     0x15 /* InitRingBufferHeader of the input: {id, 0, header PA, ...} */
#define ADEC_OP_RUN           6    /* {pp, pin}: the AO reads the decoder's PCM (rtk-adsp.c) */
#define ADEC_OP_FLUSH         10
#define ADEC_INFO_PCM_IN_PIN  0x12
#define ADEC_INFO_PCM_PIN_OFF 0x13

struct adec_block {
    struct list_head link;
    struct file *file;
    u64 pa; /* a ring's memory, or 0 */
    u32 id; /* an instance id, or 0 */
};
static LIST_HEAD(adec_blocks);
static DEFINE_MUTEX(adec_lock);

static int adec_rule_parse(void)
{
    if (adec_ioctl &&
        lgemu_parse_named(adec_ioctl, adec_node, sizeof(adec_node), 0, adec_rule, 2)) {
        pr_err("adec_ioctl=%s: not node:cmd:index\n", adec_ioctl);
        return -EINVAL;
    }
    return 0;
}

static long adec_block(struct file *file, unsigned long size, u32 *pa)
{
    struct adec_block *b = kzalloc(sizeof(*b), GFP_KERNEL);
    long ret;

    if (!b)
        return -ENOMEM;
    ret = rtk_node_memory_ioctl(1, size);
    if (ret <= 0) {
        kfree(b);
        return ret ? ret : -ENOMEM;
    }
    b->file = file;
    b->pa = ret;
    *pa = ret;
    mutex_lock(&adec_lock);
    list_add(&b->link, &adec_blocks);
    mutex_unlock(&adec_lock);
    return 0;
}

/* under adec_lock */
static long adec_table_make(void)
{
    u32 *reg, head[2] = {(PAGE_SIZE - ADEC_TABLE_HEAD) / ADEC_TABLE_ENTRY, 0};
    long pa;

    if (!adec_table || !(reg = rtk_reg_ptr(adec_table)) || READ_ONCE(*reg))
        return 0;
    pa = rtk_node_memory_ioctl(1, PAGE_SIZE);
    if (pa <= 0)
        return pa ? pa : -ENOMEM;
    {
        static const u8 zero[PAGE_SIZE];

        if (rtk_store_rw(pa, (void *)zero, PAGE_SIZE, true) ||
            rtk_store_rw(pa, head, sizeof(head), true))
            return -EIO;
    }
    WRITE_ONCE(*reg, pa);
    return 0;
}

/* the lowest free instance id, the file's until it closes, so ids stay small over a boot as an
 * idle audio CPU's would (the real allocator's scheme is not known) */
static long adec_id(struct file *file, u32 *id)
{
    struct adec_block *b = kzalloc(sizeof(*b), GFP_KERNEL);
    unsigned long i;

    if (!b)
        return -ENOMEM;
    mutex_lock(&adec_lock);
    if (adec_table_make()) {
        mutex_unlock(&adec_lock);
        kfree(b);
        return -ENOMEM;
    }
    i = find_next_zero_bit(adec_ids, ADEC_IDS, 1);
    if (i >= ADEC_IDS) {
        mutex_unlock(&adec_lock);
        kfree(b);
        return -EBUSY;
    }
    set_bit(i, adec_ids);
    b->file = file;
    b->id = i;
    list_add(&b->link, &adec_blocks);
    mutex_unlock(&adec_lock);
    *id = i;
    return 0;
}

static void adec_release(struct file *file)
{
    struct adec_block *b, *n;

    mutex_lock(&adec_lock);
    adsp_pins_drop(&adec_pins, file);
    list_for_each_entry_safe(b, n, &adec_blocks, link)
    {
        if (b->file != file)
            continue;
        if (b->id)
            clear_bit(b->id, adec_ids);
        else
            rtk_node_memory_ioctl(2, b->pa);
        list_del(&b->link);
        kfree(b);
    }
    mutex_unlock(&adec_lock);
}

int rtk_adec_pin(struct file *file)
{
    int pin = -1;

    mutex_lock(&adec_lock);
    for (int i = 0; i < ADSP_AO_PINS; i++)
        if (adec_pins.owner[i] == file) {
            pin = i;
            break;
        }
    mutex_unlock(&adec_lock);
    return pin;
}

/* op 4, a PrivateInfo: its payload (len bytes) in reply, answered in place; 1 when it is to be
 * copied back */
static long adec_info(struct file *file, u32 *reply, u32 len)
{
    int pin;

    if (len < 3 * sizeof(u32))
        return 0;
    if (reply[1] == ADEC_INFO_PCM_IN_PIN) {
        mutex_lock(&adec_lock);
        pin = adsp_pin_get(&adec_pins, file);
        mutex_unlock(&adec_lock);
        if (pin < 0) {
            rtk_adec_note("adec", "GET_PCM_IN_PIN: none free");
            return -EBUSY;
        }
        reply[1] = pin;
        rtk_adec_note("adec", "GET_PCM_IN_PIN -> %d", pin);
        return 1;
    }
    if (reply[1] == ADEC_INFO_PCM_PIN_OFF) {
        bool ok;

        mutex_lock(&adec_lock);
        ok = adsp_pin_put(&adec_pins, reply[2], file);
        mutex_unlock(&adec_lock);
        rtk_adec_note("adec", "PCM pin %u off%s", reply[2], ok ? "" : ": not this decoder's");
    }
    return 0;
}

static long adec_mailbox(struct file *file, unsigned long arg)
{
    u32 a[3], m[3], reply[ADEC_REPLY_MAX / 4];
    void __user *msg;
    long ret;

    if (copy_from_user(a, compat_ptr(arg), sizeof(a)))
        return -EFAULT;
    if (a[0] != adec_rule[1] || a[2] < sizeof(m))
        return 0;
    msg = compat_ptr(a[1]);
    if (copy_from_user(m, msg, sizeof(m)))
        return -EFAULT;
    if (m[0] == 11 || m[0] == 16) { /* a plain value */
        rtk_adec_note("adec", "op %u value %#x", m[0], m[1]);
        return 0;
    }
    if (m[2] && m[2] <= sizeof(reply) && !(m[2] % 4)) {
        if (copy_from_user(reply, compat_ptr(m[1]), m[2]))
            return -EFAULT;
        rtk_adec_note("adec", "op %u %*ph", m[0], min_t(int, m[2], 48), reply);
    }
    switch (m[0]) {
    case 4:
        if (!m[2] || m[2] > sizeof(reply) || m[2] % 4)
            return 0;
        ret = adec_info(file, reply, m[2]);
        if (ret <= 0)
            return ret;
        return copy_to_user(compat_ptr(m[1]), reply, m[2]) ? -EFAULT : 0;
    case 15:
    case 0:
        ret = adec_id(file, &m[1]);
        if (ret)
            return ret;
        m[0] = ADEC_OK;
        rtk_adec_note("adec", "-> id %u", m[1]);
        return copy_to_user(msg, m, 2 * sizeof(u32)) ? -EFAULT : 0;
    case 17:
    case 18:
    case 19:
        if (m[2] < 4 * sizeof(u32) || m[2] > sizeof(reply))
            return 0;
        reply[1] = ADEC_RING;
        ret = adec_block(file, ADEC_RING_HDR, &reply[2]);
        if (!ret)
            ret = adec_block(file, ADEC_RING, &reply[3]);
        if (ret)
            return ret;
        rtk_adsp_ring(file, m[0], reply[2], reply[3], ADEC_RING);
        return copy_to_user(compat_ptr(m[1]), reply, m[2]) ? -EFAULT : 0;
    case ADEC_OP_BITSTREAM:
        if (m[2] >= 3 * sizeof(u32) && m[2] <= sizeof(reply))
            rtk_adsp_ring(file, m[0], reply[2], 0, 0);
        return 0;
    case ADEC_OP_RUN:
    case ADEC_OP_FLUSH:
        rtk_adsp_op(file, m[0]);
        return 0;
    }
    return 0;
}

static long node_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
    int kind;
    int idx = rtk_vsc_index(file->private_data);

    /* Counts retain the label pointer. V4L2 private_data is freed on close;
     * the read-only module parameter's matching name lives until unload. */
    rtk_count_ioctl(idx >= 0 ? rtk_vsc_counter_name(idx) : file->private_data, cmd);
    if (idx >= 0)
        return rtk_vsc_ioctl(file, cmd, arg);
    if (rtk_vsc_legacy_node(file->private_data))
        return rtk_vsc_legacy_ioctl(cmd, arg);
    if (adec_ioctl && cmd == adec_rule[0] && !strcmp(file->private_data, adec_node))
        return adec_mailbox(file, arg);
    {
        long ret;

        if (rtk_adsp_level_ioctl(file->private_data, cmd, arg, &ret))
            return ret;
    }
    kind = node_alloc_kind(file->private_data, cmd);
    if (kind)
        return rtk_node_memory_ioctl(kind, arg);
    {
        bool set;
        int i = node_store(file->private_data, cmd, &set);

        if (i >= 0)
            return node_store_ioctl(i, set, arg);
    }
    if (node_waits(file->private_data, cmd)) {
        if (file->f_flags & O_NONBLOCK)
            return -EFAULT;
        return wait_event_interruptible(never, false);
    }
    if (rtk_vt_node(file->private_data))
        return rtk_vt_ioctl(cmd, arg);
    if (rtk_ucom_command(file->private_data, cmd))
        return rtk_ucom_ioctl(cmd, arg);
    if (arc_ioctl && cmd == arc_cmd && !strcmp(file->private_data, arc_node)) {
        int on;

        if (get_user(on, (int __user *)compat_ptr(arg)))
            return -EFAULT;
        lgemu_snd_out_set("VFE ARC Enable", (long[]){on}, 1);
    }
    return 0;
}

/* ---- what is written to the nodes (Realtek's text commands: "fw@ gstinit ..." to /dev/rtkaudio,
 * the audio CPU's GST parser) ---- */

/* write_log: each write to the nodes= node it names, with its time, writer and text, kept for
 * /proc/rtk/writes (the last WRITE_LOG_N). Empty by default: off, writes are taken whole and
 * dropped, as before. A debug facility, set at run time (/sys/module/rtk/parameters/write_log; the
 * stockaudio layer names rtkaudio). The time is the monotonic clock's (CLOCK_MONOTONIC,
 * ktime_get_ns), the one the guest's userland stamps with too. */
static char write_log[NODE_NAME_LEN];
module_param_string(write_log, write_log, sizeof(write_log), 0644);
MODULE_PARM_DESC(write_log, "the node whose writes /proc/rtk/writes keeps (default none)");

static bool write_logged(const char *node)
{
    bool on;

    if (!READ_ONCE(write_log[0]))
        return false;
    kernel_param_lock(THIS_MODULE);
    on = !strcmp(strim(write_log), node); /* sysfs leaves echo's newline */
    kernel_param_unlock(THIS_MODULE);
    return on;
}

#define WRITE_LOG_N    512
#define WRITE_LOG_TEXT 160
static struct write_entry {
    u64 ns;
    const char *node; /* node_names[]: lives until unload */
    pid_t pid;
    char comm[TASK_COMM_LEN];
    u32 len; /* the whole write's */
    char text[WRITE_LOG_TEXT];
} write_entries[WRITE_LOG_N];
static u64 write_seq; /* entries ever logged */
static DEFINE_SPINLOCK(write_lock);

static void write_add(const char *node, char *text, size_t k, size_t n)
{
    struct write_entry *e;
    unsigned long flags;

    text[k] = '\0';
    for (size_t i = 0; i < k; i++)
        if (text[i] == '\n' || text[i] == '\r')
            text[i] = ' ';
        else if (text[i] == '\0' || (unsigned char)text[i] < 0x20)
            text[i] = '.';
    while (k && text[k - 1] == ' ')
        text[--k] = '\0';
    spin_lock_irqsave(&write_lock, flags);
    e = &write_entries[write_seq % WRITE_LOG_N];
    e->ns = ktime_get_ns();
    e->node = node;
    e->pid = task_tgid_nr(current);
    get_task_comm(e->comm, current);
    e->len = n;
    memcpy(e->text, text, k + 1);
    write_seq++;
    spin_unlock_irqrestore(&write_lock, flags);
}

static void write_record(const char *node, const char __user *buf, size_t n)
{
    char text[WRITE_LOG_TEXT];
    size_t k = min_t(size_t, n, sizeof(text) - 1);

    if (copy_from_user(text, buf, k))
        k = 0;
    write_add(node, text, k, n);
}

/* an event of the decoder mailbox's own in the same log, while its node is logged: label in the
 * node's column (the mailbox's ops, rtk-adsp.c's stand-in for the audio CPU) */
void rtk_adec_note(const char *label, const char *fmt, ...)
{
    char text[WRITE_LOG_TEXT];
    va_list ap;
    int k;

    if (!adec_ioctl || !write_logged(adec_node))
        return;
    va_start(ap, fmt);
    k = vscnprintf(text, sizeof(text), fmt, ap);
    va_end(ap);
    write_add(label, text, k, k);
}

/* /proc/rtk/writes: "<seconds.nanoseconds> <node> <pid> <comm> <length>: <text>", oldest first */
static int writes_show(struct seq_file *m, void *v)
{
    u64 first, last;
    unsigned long flags;

    spin_lock_irqsave(&write_lock, flags);
    last = write_seq;
    spin_unlock_irqrestore(&write_lock, flags);
    first = last > WRITE_LOG_N ? last - WRITE_LOG_N : 0;
    for (u64 i = first; i < last; i++) {
        struct write_entry e;

        spin_lock_irqsave(&write_lock, flags);
        e = write_entries[i % WRITE_LOG_N];
        spin_unlock_irqrestore(&write_lock, flags);
        seq_printf(m, "%llu.%09u %s %d %s %u: %s\n", e.ns / NSEC_PER_SEC,
                   (u32)(e.ns % NSEC_PER_SEC), e.node, e.pid, e.comm, e.len, e.text);
    }
    return 0;
}

static ssize_t node_write(struct file *file, const char __user *buf, size_t n, loff_t *pos)
{
    if (rtk_vsc_index(file->private_data) < 0 && write_logged(file->private_data))
        write_record(file->private_data, buf, n);
    if (adec_ioctl && rtk_vsc_index(file->private_data) < 0 &&
        !strcmp(file->private_data, adec_node)) { /* the audio CPU's fw@ commands */
        char text[WRITE_LOG_TEXT];
        size_t k = min_t(size_t, n, sizeof(text));

        if (!copy_from_user(text, buf, k))
            rtk_adsp_command(text, k);
    }
    return n;
}

/* ---- the devices ---- */

#define MINOR_AUTH   128
#define MINOR_RTKMEM 129
#define MINOR_MD     130
#define MINOR_NODE0  160
#define MINORS       (MINOR_NODE0 + ARRAY_SIZE(nodes))

/* A node's poll (its name from the minor: a scaler window's file keeps its window, not the name).
 * A scaler window reports its queued events (rtk-vsc.c). The other nodes model no data or events,
 * so they report nothing, as the hardware's do while none comes: an always-ready node turns a
 * thread that waits on it into a busy loop (W16K's libhal_rtd2999l SDEC thread on /dev/rtkdemux,
 * 300 ms at a time). Without any .poll, epoll would refuse them (EPERM) and poll() and select()
 * would see them always ready. */
static __poll_t node_poll(struct file *file, struct poll_table_struct *wait)
{
    const char *name = node_names[iminor(file_inode(file)) - MINOR_NODE0];

    if (rtk_vsc_index(name) >= 0)
        return rtk_vsc_poll(file, wait);
    return 0;
}

static int node_release(struct inode *inode, struct file *file)
{
    if (adec_ioctl && rtk_vsc_index(file->private_data) < 0) {
        rtk_adsp_release(file);
        adec_release(file);
    }
    return rtk_vsc_release(inode, file);
}

static const struct file_operations node_fops = {
    .owner = THIS_MODULE,
    .open = node_open,
    .release = node_release,
    .read = rtk_zero_read,
    .write = node_write,
    .poll = node_poll,
    .unlocked_ioctl = node_ioctl,
    .compat_ioctl = compat_ptr_ioctl,
};

static int node_open(struct inode *inode, struct file *file)
{
    const char *name = node_names[iminor(inode) - MINOR_NODE0];
    int idx = rtk_vsc_index(name);

    if (idx >= 0)
        return rtk_vsc_open(file, name, idx);
    file->private_data = (void *)name;
    return 0;
}

/* one character device over all the minors; open picks the device's operations by minor, as
 * Realtek's rpc_poll_open does */
static const struct file_operations *minor_fops(unsigned int minor)
{
    if (minor < 4 * rpc_cpus || minor == RPC_CTRL)
        return &rtk_rpc_fops;
    if (minor == MINOR_AUTH)
        return &rtk_auth_fops;
    if (minor == MINOR_RTKMEM)
        return &rtk_rtkmem_fops;
    if (minor == MINOR_MD)
        return &rtk_md_fops;
    if (minor >= MINOR_NODE0 && minor < MINOR_NODE0 + nodes_count)
        return &node_fops;
    return NULL;
}

static int rtk_open(struct inode *inode, struct file *file)
{
    const struct file_operations *fops = minor_fops(iminor(inode));

    if (!fops)
        return -ENODEV;
    replace_fops(file, fops_get(fops)); /* drops rtk_fops' module reference: take this one's */
    return fops->open(inode, file);
}

static const struct file_operations rtk_fops = {.owner = THIS_MODULE, .open = rtk_open};

static char *rtk_devnode(const struct device *dev, umode_t *mode)
{
    if (mode)
        *mode = 0666;
    return NULL;
}

static const struct class rtk_class = {.name = "rtk", .devnode = rtk_devnode};
static struct lgemu_cdev rtk_cdev;
static bool class_registered;
static DECLARE_BITMAP(devices_made, MINORS);

static int device_make(unsigned int minor, const char *name)
{
    struct device *d = device_create(&rtk_class, NULL, rtk_cdev.dev + minor, NULL, "%s", name);

    if (IS_ERR(d))
        return PTR_ERR(d);
    set_bit(minor, devices_made);
    return 0;
}

/* nodes= names; "a/b" is devtmpfs's /dev/a/b, a device named "a!b" */
static int nodes_parse(void)
{
    for (int i = 0; i < nodes_count; i++) {
        char *name = kstrdup(nodes[i], GFP_KERNEL);

        if (!name)
            return -ENOMEM;
        strreplace(name, '/', '!');
        node_names[i] = name;
    }
    return 0;
}

/* ---- /proc/rtk ---- */

static struct proc_dir_entry *proc_dir;

bool rtk_node_exists(const char *name)
{
    for (int i = 0; i < nodes_count; i++)
        if (!strcmp(nodes[i], name))
            return true;
    return false;
}

static bool v4l2_capture;
module_param(v4l2_capture, bool, 0444);
MODULE_PARM_DESC(v4l2_capture, "/dev/video60, the TV picture from the viewer (webos.capture)");

static void rtk_exit(void);

static int __init rtk_init(void)
{
    int err;

    rtk_clock_prepare();
    if (rpc_cpus < 3 || rpc_cpus > RPC_CPUS_MAX) {
        pr_err("rpc_cpus=%u: not 3 or 4\n", rpc_cpus);
        return -EINVAL;
    }
    err = rtk_memory_params_check();
    if (!err)
        err = rtk_dcu_setup();
    if (!err)
        err = rtk_registers_preset();
    if (!err)
        err = rtk_rpc_rules_parse();
    if (!err)
        err = nodes_parse();
    if (!err)
        err = node_rules_parse();
    if (!err)
        err = adec_rule_parse();
    if (!err)
        err = rtk_vt_setup();
    if (!err)
        err = rtk_fb_setup();
    if (!err)
        err = rtk_vsc_setup();
    if (err) {
        pr_err("the chip's parameters are missing or do not fit (%d)\n", err);
        goto fail;
    }

    err = rtk_store_file_create();
    if (err)
        goto fail;
    err = -ENOMEM;
    proc_dir = proc_mkdir("rtk", NULL);
    if (!proc_dir ||
        !proc_create_data("ioctl", 0444, proc_dir, &lgemu_counts_proc_ops, &ioctl_counts) ||
        !proc_create_single("writes", 0444, proc_dir, writes_show) || !rtk_rpc_proc_add(proc_dir) ||
        !rtk_adsp_proc_add(proc_dir))
        goto fail;

    err = rtk_boards_add();
    if (err)
        goto fail;

    err = rtk_pwms_make();
    if (err)
        goto fail;
    err = rtk_gpio_add();
    if (err)
        goto fail;

    err = rtk_gal_gfx_add();
    if (err)
        goto fail;
    if (tee) {
        err = rtk_tee_add(proc_dir);
        if (err)
            goto fail;
    }
    if (v4l2_capture) {
        err = lgemu_v4l2_capture_add();
        if (err)
            goto fail;
    }
    if (adec_ioctl) { /* the audio CPU stand-in's way to the host (rtk-adsplink.c) */
        err = rtk_adsp_link_add();
        if (err)
            goto fail;
        adsp_link_added = true;
    }
    err = lgemu_cdev_add(&rtk_cdev, 0, 0, MINORS, "rtk", &rtk_fops);
    if (err)
        goto fail;
    err = class_register(&rtk_class);
    if (err)
        goto fail;
    class_registered = true;

    for (unsigned int m = 0; m < 4 * rpc_cpus && !err; m++) {
        char name[8];

        snprintf(name, sizeof(name), "rpc%u", m);
        err = device_make(m, name);
    }
    if (!err)
        err = device_make(RPC_CTRL, "rpc100");
    if (!err)
        err = device_make(MINOR_AUTH, "auth");
    if (!err)
        err = device_make(MINOR_RTKMEM, "rtkmem");
    if (!err)
        err = device_make(MINOR_MD, "md0");
    for (int i = 0; i < nodes_count && !err; i++)
        err = device_make(MINOR_NODE0 + i, node_names[i]);
    if (err)
        goto fail;

    rtk_memory_log(nodes_count);
    return 0;

fail:
    rtk_exit();
    return err;
}

static void rtk_exit(void)
{
    unsigned int m;

    stores_free();
    rtk_fb_remove();
    lgemu_v4l2_capture_remove();
    rtk_tee_remove();
    rtk_gal_gfx_remove();
    for_each_set_bit(m, devices_made, MINORS) device_destroy(&rtk_class, rtk_cdev.dev + m);
    bitmap_zero(devices_made, MINORS);
    if (class_registered)
        class_unregister(&rtk_class);
    class_registered = false;
    lgemu_cdev_del(&rtk_cdev);
    proc_remove(proc_dir);
    proc_dir = NULL;
    rtk_boards_remove();
    rtk_gpio_remove();
    rtk_pwms_remove();
    rtk_clock_stop();
    rtk_store_file_close();
    for (size_t i = 0; i < ARRAY_SIZE(node_names); i++) {
        kfree(node_names[i]);
        node_names[i] = NULL;
    }
    if (adsp_link_added)
        rtk_adsp_link_remove();
    adsp_link_added = false;
    rtk_adsp_cleanup();
    rtk_rpc_cleanup();
    rtk_memory_cleanup();
}

static void __exit rtk_unload(void)
{
    rtk_exit();
}

module_init(rtk_init);
module_exit(rtk_unload);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Realtek's kernel drivers for its KADP userland, for the webOS emulator");
