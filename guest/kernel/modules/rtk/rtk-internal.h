/* SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors */
/* SPDX-License-Identifier: GPL-2.0-only */
/* Private interfaces between rtk.ko's source units. State and module parameters
 * stay with their implementation; these are not exported kernel symbols. */
#ifndef RTK_INTERNAL_H
#define RTK_INTERNAL_H

#include <linux/fs.h>
#include <linux/types.h>

#include "adsp-core.h"

#define NODE_NAME_LEN 32
#define RPC_CPUS_MAX  4 /* rtk-main.c's rpc_cpus: four minors each, below RPC_CTRL */
#define RPC_CTRL      100

struct proc_dir_entry;

/* Generic node registration owns the immutable node list and ioctl table. */
bool rtk_node_exists(const char *name);
void rtk_count_ioctl(const char *dev, unsigned int cmd);
long rtk_unhandled(const char *dev, unsigned int cmd, long ret);
long rtk_mark_unhandled(const char *dev, unsigned int cmd, long ret);

/* Memory's state remains private; VT/control use the same physical backing. */
int rtk_memory_params_check(void);
int rtk_dcu_setup(void);
int rtk_store_file_create(void);
void rtk_store_file_close(void);
void rtk_memory_cleanup(void);
void rtk_memory_log(int nodes_count);
u64 rtk_dcu_take(int i, unsigned long pages);
u32 *rtk_reg_ptr(u32 addr);
long rtk_node_memory_ioctl(int kind, unsigned long arg);
int rtk_store_rw(u64 pa, void *buf, size_t len, bool write); /* the store's memory at pa */
ssize_t rtk_zero_read(struct file *file, char __user *buf, size_t n, loff_t *pos);
extern const struct file_operations rtk_auth_fops, rtk_rtkmem_fops, rtk_md_fops;

int rtk_rpc_rules_parse(void);
bool rtk_rpc_proc_add(struct proc_dir_entry *dir);
void rtk_rpc_cleanup(void);
extern const struct file_operations rtk_rpc_fops;

/* the decoder mailbox's log (rtk-main.c) and the audio CPU's output stand-in (rtk-adsp.c) */
__printf(2, 3) void rtk_adec_note(const char *label, const char *fmt, ...);
/* a ring the mailbox made (data_pa, size: op 17..19) or was given (op 21: 0, 0) */
void rtk_adsp_ring(struct file *f, u32 op, u32 hdr_pa, u32 data_pa, u32 size);
void rtk_adsp_release(struct file *f);
void rtk_adsp_op(struct file *f, u32 op);
/* the AO pin the file's decoder has (rtk-main.c's GET_PCM_IN_PIN), -1 none */
int rtk_adec_pin(struct file *f);
/* "fw@ ..." written to the decoder's node */
void rtk_adsp_command(const char *text, size_t len);
/* an RPC to the audio CPU (rtk-rpc.c): the flash pins' */
void rtk_adsp_rpc(u32 program, u32 procedure, const __be32 *args, u32 nargs);
/* the AO level's ioctl: 1 (and *ret) when answered */
int rtk_adsp_level_ioctl(const char *node, unsigned int cmd, unsigned long arg, long *ret);
void rtk_adsp_cleanup(void);
/* /proc/rtk/dout, the digital output's mode */
bool rtk_adsp_proc_add(struct proc_dir_entry *dir);
/* its sessions' messages from the host (rtk-adsplink.c's writes): one whole WSM2 message, or a
 * channel no port was free for; and the pump gone */
void rtk_adsp_receive(u32 channel, const u8 *msg, u32 len);
void rtk_adsp_refused(u32 channel);
void rtk_adsp_link_down(void);
/* the way to the host (rtk-adsplink.c) */
int rtk_adsp_link_add(void);
void rtk_adsp_link_remove(void);
bool rtk_adsp_link_up(void);
u32 rtk_adsp_link_room(void);
int rtk_adsp_send(u32 channel, const void *msg, u32 len);

int rtk_vsc_setup(void);
int rtk_vsc_index(const char *name);
const char *rtk_vsc_counter_name(int idx); /* module-lifetime canonical label */
bool rtk_vsc_legacy_node(const char *name);
int rtk_vsc_open(struct file *file, const char *name, int idx);
int rtk_vsc_release(struct inode *inode, struct file *file);
__poll_t rtk_vsc_poll(struct file *file, struct poll_table_struct *wait);
long rtk_vsc_ioctl(struct file *file, unsigned int cmd, unsigned long arg);
long rtk_vsc_legacy_ioctl(unsigned int cmd, unsigned long arg);

int rtk_vt_setup(void);
bool rtk_vt_node(const char *name);
long rtk_vt_ioctl(unsigned int cmd, unsigned long arg);

void rtk_clock_prepare(void);
void rtk_clock_start(void);
void rtk_clock_stop(void);
int rtk_registers_preset(void);
int rtk_boards_add(void);
void rtk_boards_remove(void);
int rtk_gpio_add(void);
void rtk_gpio_remove(void);
int rtk_pwms_make(void);
void rtk_pwms_remove(void);
bool rtk_ucom_command(const char *name, unsigned int cmd);
long rtk_ucom_ioctl(unsigned int cmd, unsigned long arg);

int rtk_fb_setup(void);
void rtk_fb_remove(void);
int rtk_gal_gfx_add(void);
void rtk_gal_gfx_remove(void);
/* tee=1: the stand-in TAs (tee-ta.c) behind lgemu.ko's /dev/tee0, which they add */
int rtk_tee_add(struct proc_dir_entry *dir);
void rtk_tee_remove(void);

#endif
