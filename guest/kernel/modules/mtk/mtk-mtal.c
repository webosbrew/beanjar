// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* /dev/mtal: MediaTek's MTAL, one ioctl per MT* function of libmtal.so. Each function packs its
 * arguments as 32-bit words into an MTAL_IOCTL_<n>ARG_T on its stack and passes the command
 * _IOW(block, nr, that size) (MTVDO_Init: 0x40041100, no argument); the kdriver's mtal_ioctl
 * dispatches on the type byte to its block's handler (mtal_ioctl_mt<block>), which copies the
 * outputs to the pointers among the words. The answer is the MT_RESULT_T, MTR_OK 0, which
 * mtal_ioctl_result passes on; a negative one is printed and returned.
 *
 * Modelled: the SIF (I2C) block's transfers, on lgemu.ko's devices; the sound engine's OSD volume
 * (LGSE FN009), for lgemu.ko's sound model; the scaler's video windows (VDO), for the host viewer,
 * with the panel and video getters the HAL reads on the way. Every other command answers MTR_OK
 * with its outputs untouched, and is counted in /proc/mtk/ioctl. */
#include <linux/compat.h>
#include <linux/module.h>
#include <linux/uaccess.h>

#include "lgemu-i2c.h"
#include "mtk.h"
#include "../../../../include/webos-video.h"

/* ---- SIF: the board's I2C buses ---- */

/* MTSIF_WriteMultipleSubAddr and MTSIF_ReadMultipleSubAddr (W15L's libmtal.so 0x52b7c, 0x52c7c):
 * MTAL_IOCTL_8ARG_T of (channel, clock divider, device address (8-bit), the sub address (a user
 * pointer to its bytes, as they go on the wire), the sub address's length, buffer, byte count),
 * each a word. LG's HAL_I2C_Read/Write call them with RELEASE.cfg's [i2c] channel less one (the
 * NVM's 1 is SIF channel 0, the micom's 3 channel 2; seen on the emulator). */
#define SIF_WRITE 0x40200c0b
#define SIF_READ  0x40200c0c
#define SIF_MAX   4096

static char *i2c[8];
static int i2c_count;
module_param_array(i2c, charp, &i2c_count, 0444);
MODULE_PARM_DESC(i2c, "the board's I2C devices on MTAL's SIF buses, device:channel:address "
                      "(8-bit; RELEASE.cfg's [i2c] lines): micom, nvm, amp, tuner");

static bool sif_trace;
module_param(sif_trace, bool, 0644);
MODULE_PARM_DESC(sif_trace, "log every SIF transfer (debugging)");

static struct {
    enum lgemu_i2c_device dev;
    u32 channel, addr;
} i2c_map[ARRAY_SIZE(i2c)];

static enum lgemu_i2c_device sif_device(u32 channel, u32 addr)
{
    for (int i = 0; i < i2c_count; i++)
        if (i2c_map[i].channel == channel && i2c_map[i].addr == (addr & 0xfe))
            return i2c_map[i].dev;
    return LGEMU_I2C_NONE;
}

static long sif_xfer(unsigned int cmd, void __user *uarg)
{
    u32 a[7];
    u8 sub[4];
    enum lgemu_i2c_device dev;
    int ret;

    if (copy_from_user(a, uarg, sizeof(a)))
        return -EFAULT;
    if (sif_trace)
        pr_info("mtk: SIF %s channel %u device %#x, %u sub address bytes, %u bytes\n",
                cmd == SIF_READ ? "read" : "write", a[0], a[2], a[4], a[6]);
    if (a[4] > sizeof(sub) || a[6] > SIF_MAX)
        return -EINVAL;
    if (a[4] && copy_from_user(sub, compat_ptr(a[3]), a[4]))
        return -EFAULT;
    dev = sif_device(a[0], a[2]);
    if (dev == LGEMU_I2C_NONE) {
        pr_info_ratelimited("mtk: SIF %s channel %u device %#x: no device\n",
                            cmd == SIF_READ ? "read" : "write", a[0], a[2]);
        return -EIO;
    }
    ret = lgemu_i2c_user_xfer(dev, (a[2] & 0xff) >> 1, sub, a[4], compat_ptr(a[5]), a[6],
                              cmd == SIF_READ);
    /* MTR_OK; HAL_I2C_Read/Write retry on anything else */
    return ret < 0 ? (ret == -EREMOTEIO ? -EIO : ret) : 0;
}

/* ---- AUDDEC: the sound engine's OSD (master) volume ---- */

/* MTAUDDEC_LGSEFN000 (W15L's libmtal.so 0x2a6b8): MTAL_IOCTL_5ARG_T of (MTAL's LGSE function
 * index, a user pointer to the function's data, the option (its count of words), the flag (1: the
 * variables), 0). HAL_AUDIO_LGSE_SetFN009 (libhal_mtka5lr 0x3dc38) maps LG's FN009 to index 5 and
 * passes tvservice's {level, volume}, option 2, flag 1: the level from the model's volume curve
 * (0x7F00 at volume 100), the OSD volume 0 to 100. tvservice's speaker volume and its user mute
 * both come here (API_AUDIO_SetMute sets the speaker volume 0; HAL_AUDIO_SetSPKOutMute is never
 * called), so volume 0 is the speaker mute. The level goes to lgemu's TV volume (lgemu snd.c),
 * the stand-in for the DSP's volume after the PCM. */
#define AUD_LGSE_FN000 0x4014015f
#define LGSE_FN009     5
#define LGSE_VARIABLES 1

static void lgse_fn000(void __user *uarg)
{
    u32 a[5], var[2];

    if (copy_from_user(a, uarg, sizeof(a)) || a[0] != LGSE_FN009 || a[2] != 2 ||
        a[3] != LGSE_VARIABLES || copy_from_user(var, compat_ptr(a[1]), sizeof(var)))
        return;
    lgemu_snd_osd_level(var[0] & 0xffff);
    lgemu_snd_speaker_mute(var[1] == 0);
}

/* ---- VDO: the scaler's windows ----
 *
 * LG's HAL_VSC_* (libhal_mtka5lr) under tvservice's DIL_VSC_*, window 0 MAIN and 1 SUB, each one
 * MTAL call with the window as MTAL's path: Open and Close are MTVDO_SetEnable {path, on};
 * Connect and Disconnect MTVDECEX_SetVSCSrcPipeline {path, input type (3: VDEC), port, 1 or 0};
 * SetInputRegion and SetOutputRegion MTVDO_SetSrcRegion and SetOutRegion {path, a user pointer to
 * u32 {x, y, w, h}}, the output in the panel's pixels (HAL_VSC_Initialize sets {0, 0, panel}),
 * the input in the source's; SetWinBlank MTVDO_SetBg then MTVDO_SetMode {path, 1 blank, 0 not}.
 * Each change goes to lgemu.ko (lgemu_video_window), as mstar-utopia.ko's XC and rtk.ko's VSC do.
 *
 * The getters the HAL reads on the way, from its stack, which an answer without outputs would leave
 * as it was: MTPMX_PANEL_GetResolution {&w, &h} (the panel: W15L's FHD), PANEL_GetCurrentIndex
 * (&index; 31 is a UHD panel, whose output regions the HAL doubles), and SetInputRegion's video
 * questions, all "no" (0): MTVDECEX_IsOversampleTiming {path, &u8}, GetOversampleDependent
 * (&u32), MTVDO_GetTDTVGetTag3D {path, &u32} (5 and 8 are 3D formats the HAL doubles a side of). */
#define VDO_SET_ENABLE      0x40081103
#define VDO_SET_MODE        0x40081105
#define VDO_SET_SRC_REGION  0x4008110d
#define VDO_SET_OUT_REGION  0x4008110f
#define VDEC_SET_PIPELINE   0x40101083
#define PMX_GET_RESOLUTION  0x40080d13
#define PMX_GET_PANEL_INDEX 0x40040d23
#define VDEC_IS_OVERSAMPLE  0x40081026
#define VDEC_OVERSAMPLE_DEP 0x40041028
#define VDO_GET_TAG3D       0x40081144
#define VIDEO_INPUT_VDEC    3 /* include/webos-video.h's, and LG's VSC input type */
#define PANEL_W             1920
#define PANEL_H             1080

static DEFINE_MUTEX(vdo_lock);
static struct lgemu_video_window vdo_win[2];

static int put_u32(u32 uptr, u32 v)
{
    return put_user(v, (u32 __user *)compat_ptr(uptr)) ? -EFAULT : 0;
}

static long vdo_ioctl(unsigned int cmd, void __user *uarg)
{
    u32 a[4], r[4];
    struct lgemu_video_window *w;
    u32 event;

    switch (cmd) {
    case PMX_GET_RESOLUTION:
        if (copy_from_user(a, uarg, 2 * sizeof(u32)))
            return -EFAULT;
        return put_u32(a[0], PANEL_W) ?: put_u32(a[1], PANEL_H);
    case PMX_GET_PANEL_INDEX:
    case VDEC_OVERSAMPLE_DEP:
        return put_user(0u, (u32 __user *)uarg) ? -EFAULT : 0;
    case VDEC_IS_OVERSAMPLE:
        if (copy_from_user(a, uarg, 2 * sizeof(u32)))
            return -EFAULT;
        return put_user((u8)0, (u8 __user *)compat_ptr(a[1])) ? -EFAULT : 0;
    case VDO_GET_TAG3D:
        if (copy_from_user(a, uarg, 2 * sizeof(u32)))
            return -EFAULT;
        return put_u32(a[1], 0);
    }
    if (copy_from_user(a, uarg, (cmd == VDEC_SET_PIPELINE ? 4 : 2) * sizeof(u32)))
        return -EFAULT;
    if (a[0] >= ARRAY_SIZE(vdo_win))
        return 0;
    if ((cmd == VDO_SET_SRC_REGION || cmd == VDO_SET_OUT_REGION) &&
        copy_from_user(r, compat_ptr(a[1]), sizeof(r)))
        return -EFAULT;
    mutex_lock(&vdo_lock);
    w = &vdo_win[a[0]];
    switch (cmd) {
    case VDO_SET_ENABLE:
        w->open = a[1] != 0;
        event = a[1] ? WEBOS_VIDEO_REGISTER : WEBOS_VIDEO_UNREGISTER;
        break;
    case VDEC_SET_PIPELINE:
        w->connected = a[3] != 0;
        w->input = a[1];
        w->input_port = a[2];
        event = a[3] ? WEBOS_VIDEO_CONNECT : WEBOS_VIDEO_DISCONNECT;
        break;
    case VDO_SET_OUT_REGION:
        w->x = r[0];
        w->y = r[1];
        w->w = r[2];
        w->h = r[3];
        w->has_rect = r[2] && r[3];
        event = WEBOS_VIDEO_RECT;
        break;
    case VDO_SET_SRC_REGION:
        w->crop_x = r[0];
        w->crop_y = r[1];
        w->crop_w = r[2];
        w->crop_h = r[3];
        event = WEBOS_VIDEO_RECT;
        break;
    default: /* VDO_SET_MODE */
        w->mute = a[1] != 0;
        event = WEBOS_VIDEO_MUTE;
        break;
    }
    lgemu_video_window(a[0], w, event);
    mutex_unlock(&vdo_lock);
    return 0;
}

long mtk_mtal_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
    void __user *uarg = compat_ptr(arg);

    mtk_count_ioctl("mtal", cmd);
    switch (cmd) {
    case SIF_WRITE:
    case SIF_READ:
        return sif_xfer(cmd, uarg);
    case AUD_LGSE_FN000:
        lgse_fn000(uarg);
        return 0;
    case VDO_SET_ENABLE:
    case VDO_SET_MODE:
    case VDO_SET_SRC_REGION:
    case VDO_SET_OUT_REGION:
    case VDEC_SET_PIPELINE:
    case PMX_GET_RESOLUTION:
    case PMX_GET_PANEL_INDEX:
    case VDEC_IS_OVERSAMPLE:
    case VDEC_OVERSAMPLE_DEP:
    case VDO_GET_TAG3D:
        return vdo_ioctl(cmd, uarg);
    }
    return mtk_mark_unhandled("mtal", cmd, 0);
}

int mtk_mtal_setup(void)
{
    lgemu_video_screen(PANEL_W, PANEL_H);
    for (int i = 0; i < i2c_count; i++) {
        unsigned int n[2];

        if (lgemu_i2c_parse(i2c[i], &i2c_map[i].dev, n, 2) || n[1] > 0xff)
            return -EINVAL;
        i2c_map[i].channel = n[0];
        i2c_map[i].addr = n[1] & 0xfe;
    }
    return 0;
}
