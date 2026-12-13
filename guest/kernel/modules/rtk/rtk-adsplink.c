// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The audio CPU stand-in's way to the host: RTK_ADSP_DEVICE (include/rtk-adsp-link.h), which the
 * initramfs's pump (guest/initramfs/src/virtio-adsp.c) holds open and carries to webos.media.<n>
 * ports. Reads take the frames rtk-adsp.c queued (a byte stream); each write is one frame the
 * host sent back, handed to rtk-adsp.c. One opener at a time; the queue is made when it opens,
 * so queueing (rtk_adsp_send, from rtk-adsp.c's timer work) allocates nothing. */

#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#include "rtk-internal.h"
#include "../../../../include/rtk-adsp-link.h"

#define LINK_QUEUE (2u << 20) /* bytes queued for the pump */

static DEFINE_SPINLOCK(link_lock);
static DECLARE_WAIT_QUEUE_HEAD(link_wait);
static u8 *link_buf; /* LINK_QUEUE bytes, circular; NULL: no pump */
static u32 link_head, link_len;
static atomic_t link_users = ATOMIC_INIT(0);

/* under link_lock */
static void link_put(const void *data, u32 n)
{
    u32 tail = (link_head + link_len) % LINK_QUEUE, first = min(n, LINK_QUEUE - tail);

    memcpy(link_buf + tail, data, first);
    memcpy(link_buf, (const u8 *)data + first, n - first);
    link_len += n;
}

bool rtk_adsp_link_up(void)
{
    return READ_ONCE(link_buf) != NULL;
}

u32 rtk_adsp_link_room(void)
{
    unsigned long flags;
    u32 room = 0;

    spin_lock_irqsave(&link_lock, flags);
    if (link_buf)
        room = LINK_QUEUE - link_len;
    spin_unlock_irqrestore(&link_lock, flags);
    return room;
}

int rtk_adsp_send(u32 channel, const void *msg, u32 len)
{
    struct rtk_adsp_frame f = {.channel = channel, .len = len};
    unsigned long flags;
    int ret = 0;

    if (!len || len > RTK_ADSP_FRAME_MAX)
        return -EINVAL;
    spin_lock_irqsave(&link_lock, flags);
    if (!link_buf)
        ret = -ENOTCONN;
    else if (LINK_QUEUE - link_len < sizeof(f) + len)
        ret = -ENOSPC;
    else {
        link_put(&f, sizeof(f));
        link_put(msg, len);
    }
    spin_unlock_irqrestore(&link_lock, flags);
    if (!ret)
        wake_up_interruptible(&link_wait);
    return ret;
}

static int link_open(struct inode *inode, struct file *file)
{
    u8 *buf;
    unsigned long flags;

    if (atomic_inc_return(&link_users) != 1) {
        atomic_dec(&link_users);
        return -EBUSY;
    }
    buf = kvmalloc(LINK_QUEUE, GFP_KERNEL);
    if (!buf) {
        atomic_dec(&link_users);
        return -ENOMEM;
    }
    spin_lock_irqsave(&link_lock, flags);
    link_head = link_len = 0;
    link_buf = buf;
    spin_unlock_irqrestore(&link_lock, flags);
    return 0;
}

static int link_release(struct inode *inode, struct file *file)
{
    unsigned long flags;
    u8 *buf;

    spin_lock_irqsave(&link_lock, flags);
    buf = link_buf;
    link_buf = NULL;
    link_head = link_len = 0;
    spin_unlock_irqrestore(&link_lock, flags);
    rtk_adsp_link_down(); /* its sessions end: their ports are the pump's, closed with it */
    kvfree(buf);
    atomic_dec(&link_users);
    return 0;
}

static ssize_t link_read(struct file *file, char __user *ubuf, size_t n, loff_t *pos)
{
    unsigned long flags;
    u8 *bounce;
    u32 got, first;
    int ret;

    if (!n)
        return 0;
    if (!READ_ONCE(link_len)) {
        if (file->f_flags & O_NONBLOCK)
            return -EAGAIN;
        ret = wait_event_interruptible(link_wait, READ_ONCE(link_len));
        if (ret)
            return ret;
    }
    n = min_t(size_t, n, LINK_QUEUE);
    bounce = kvmalloc(n, GFP_KERNEL);
    if (!bounce)
        return -ENOMEM;
    spin_lock_irqsave(&link_lock, flags);
    got = link_buf ? min_t(u32, n, link_len) : 0;
    first = min(got, LINK_QUEUE - link_head);
    if (got) {
        memcpy(bounce, link_buf + link_head, first);
        memcpy(bounce + first, link_buf, got - first);
        link_head = (link_head + got) % LINK_QUEUE;
        link_len -= got;
    }
    spin_unlock_irqrestore(&link_lock, flags);
    ret = got && copy_to_user(ubuf, bounce, got) ? -EFAULT : (int)got;
    kvfree(bounce);
    return ret;
}

/* one frame: its header, then its message (none: a refusal) */
static ssize_t link_write(struct file *file, const char __user *ubuf, size_t n, loff_t *pos)
{
    struct rtk_adsp_frame f;
    u8 *msg;

    if (n < sizeof(f) || copy_from_user(&f, ubuf, sizeof(f)))
        return -EINVAL;
    if (f.len != n - sizeof(f) || f.len > RTK_ADSP_FRAME_MAX)
        return -EINVAL;
    if (!f.len) {
        rtk_adsp_refused(f.channel);
        return n;
    }
    msg = kvmalloc(f.len, GFP_KERNEL);
    if (!msg)
        return -ENOMEM;
    if (copy_from_user(msg, ubuf + sizeof(f), f.len)) {
        kvfree(msg);
        return -EFAULT;
    }
    rtk_adsp_receive(f.channel, msg, f.len);
    kvfree(msg);
    return n;
}

static __poll_t link_poll(struct file *file, struct poll_table_struct *wait)
{
    poll_wait(file, &link_wait, wait);
    return (READ_ONCE(link_len) ? EPOLLIN | EPOLLRDNORM : 0) | EPOLLOUT | EPOLLWRNORM;
}

static const struct file_operations link_fops = {
    .owner = THIS_MODULE,
    .open = link_open,
    .release = link_release,
    .read = link_read,
    .write = link_write,
    .poll = link_poll,
    .llseek = noop_llseek,
};

static struct miscdevice link_device = {
    .minor = MISC_DYNAMIC_MINOR,
    .name = "rtk-adsp",
    .fops = &link_fops,
    .mode = 0600,
};

int rtk_adsp_link_add(void)
{
    return misc_register(&link_device);
}

void rtk_adsp_link_remove(void)
{
    misc_deregister(&link_device);
}
