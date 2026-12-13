// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef RTK_ADSP_LINK_H
#define RTK_ADSP_LINK_H
#ifdef __KERNEL__
#include <linux/types.h>
#else
#include <stdint.h>
#endif
/* rtk.ko's audio CPU stand-in (guest/kernel/modules/rtk/rtk-adsp.c) and the host's decoder and
 * mixer, through the initramfs's pump (guest/initramfs/src/virtio-adsp.c): the kernel cannot write
 * a virtio port, so it writes WSM2 messages (include/webos-media.h) to RTK_ADSP_DEVICE, each
 * behind a frame header naming its session's channel, and the pump carries each session over a
 * webos.media.<n> port of its own: the first free one at the session's OPEN, given back at its
 * CLOSE (or when the device or the pump closes). What the host answers on a port comes back the
 * same way, one whole WSM2 message per frame, one frame per write. A frame of length 0 from the
 * pump is a refusal: no port was free for that channel's OPEN, and the session is over. */
#define RTK_ADSP_DEVICE    "/dev/rtk-adsp"
#define RTK_ADSP_FRAME_MAX (1u << 20) /* a frame's message, bytes at most */
struct rtk_adsp_frame {
    uint32_t channel; /* the session: never 0, not reused while the device is open */
    uint32_t len;     /* the WSM2 message's bytes that follow (header and payload); 0: refused */
};
#endif
