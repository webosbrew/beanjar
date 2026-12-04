/* SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors */
/* SPDX-License-Identifier: GPL-2.0-only */
/* The O22 family's secure-world requests over /dev/lg/se0 (se-tee.c), for security.c. */
#ifndef LG115X_SE_TEE_H
#define LG115X_SE_TEE_H

#include <linux/types.h>

/* the request window: the SE region's last 16 KiB, its last word the completion flag */
#define SE_TEE_WINDOW 0x4000
#define SE_TEE_FLAG   0x3ffc

/* The SE region (RWSM) as the client sees it: its memory, its physical base and size */
struct se_tee_rwsm {
    u8 *mem;
    u32 base, size;
};

/* Answers the request in the window (open, invoke, close), owner the file it came through;
 * under security.c's lock. */
void lx_se_tee_request(const struct se_tee_rwsm *r, const void *owner);
/* The file owner is closed: what it started stops. */
void lx_se_tee_release(const void *owner);
/* Every session ends (the module going). */
void lx_se_tee_exit(void);

#endif
