// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/*
 * portpair.ko: the guest's virtio-serial ports without QEMU, on a bare-metal board
 * (docs/research/boot-to-webos.md, "ROCK Pi 4A: video and sound"). Each port named by the module
 * parameter ports= is a pair of character devices joined by two byte rings:
 *
 *   /dev/lg/<name>        the guest's end, mode 0666: what webOS's processes open where a VM has
 *                         the virtio port (the media sinks' /dev/lg/webos.media.<n>, the scaler
 *                         HAL's webos.video)
 *   /dev/portpair/<name>  the host's end, mode 0600: what the media helper in the initial
 *                         namespace opens where a VM's helper dials QEMU's chardev socket
 *
 * The guest's end behaves as virtio_console's port does (drivers/char/virtio_console.c), which
 * the guest's writers rely on (guest/layers/soc/src/video/src/mediaport.c, libhal_lg115x's
 * hal-video.c): one opener at a time (EBUSY for the next); without a host end open, poll() says
 * POLLHUP (and POLLIN), read() returns 0, and write() blocks or fails with EAGAIN; with it,
 * writes take what fits and poll() says POLLOUT while there is room. A close of the guest's end
 * drops what the host sent it and not yet read.
 *
 * The host's end behaves as QEMU's chardev socket does for the helper: one opener at a time; it
 * never reads an end of file (the guest's opens and closes are not the host's business: the
 * session's own messages say when it starts and ends), what it writes while no guest has the port
 * open is dropped, and its close drops what the guest wrote and it had not read. A new host open
 * starts with empty rings.
 *
 * The rings (ring_kib= KiB each way, a power of two) are made at a port's first open and kept.
 */
#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt
#include <linux/fs.h>
#include <linux/kfifo.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/vmalloc.h>
#include <linux/wait.h>

#define MAX_PORTS 16

static char *ports[MAX_PORTS] = {
    "webos.video",   "webos.media.0", "webos.media.1", "webos.media.2", "webos.media.3",
    "webos.media.4", "webos.media.5", "webos.media.6", "webos.media.7",
};
static int nports = 9;
module_param_array(ports, charp, &nports, 0444);
MODULE_PARM_DESC(ports, "the ports' names (default: webos.video and webos.media.0 to .7)");
static unsigned int ring_kib = 1024;
module_param(ring_kib, uint, 0444);
MODULE_PARM_DESC(ring_kib, "each ring's size in KiB, a power of two (default 1024)");

struct port {
    struct mutex lock;
    wait_queue_head_t wait;
    bool guest_open, host_open;
    struct kfifo to_host, to_guest;
    void *mem;
    struct miscdevice guest, host;
    char guest_node[96], host_node[96];
};

static struct port *table;
static int made;

static struct port *of_misc(struct file *f, bool *host)
{
    struct miscdevice *m = f->private_data;
    for (int i = 0; i < made; i++) {
        if (m == &table[i].guest) {
            *host = false;
            return &table[i];
        }
        if (m == &table[i].host) {
            *host = true;
            return &table[i];
        }
    }
    return NULL;
}

/* With p->lock held: the rings, once. */
static int rings(struct port *p)
{
    size_t size = (size_t)ring_kib << 10;
    if (p->mem)
        return 0;
    p->mem = vzalloc(2 * size);
    if (!p->mem)
        return -ENOMEM;
    if (kfifo_init(&p->to_host, p->mem, size) || kfifo_init(&p->to_guest, p->mem + size, size)) {
        vfree(p->mem);
        p->mem = NULL;
        return -EINVAL;
    }
    return 0;
}

static int pp_open(struct inode *inode, struct file *f)
{
    bool host;
    struct port *p = of_misc(f, &host);
    int ret = 0;
    if (!p)
        return -ENODEV;
    mutex_lock(&p->lock);
    if (host ? p->host_open : p->guest_open)
        ret = -EBUSY;
    else
        ret = rings(p);
    if (!ret) {
        if (host) {
            p->host_open = true;
            kfifo_reset(&p->to_host);
            kfifo_reset(&p->to_guest);
        } else {
            p->guest_open = true;
        }
        f->private_data = (void *)((uintptr_t)p | host);
        /* a writer waiting for the host (or a host for its guest) may go on */
        wake_up_interruptible_all(&p->wait);
    }
    mutex_unlock(&p->lock);
    return ret;
}

/* The open file's port, and which end: the host's in the pointer's low bit (struct port is
 * aligned). */
static struct port *port_of(const struct file *f, bool *host)
{
    uintptr_t v = (uintptr_t)f->private_data;
    *host = v & 1;
    return (struct port *)(v & ~(uintptr_t)1);
}

static int pp_release(struct inode *inode, struct file *f)
{
    bool host;
    struct port *p = port_of(f, &host);
    mutex_lock(&p->lock);
    if (host) {
        p->host_open = false;
        kfifo_reset(&p->to_host);
    } else {
        p->guest_open = false;
        kfifo_reset(&p->to_guest);
    }
    wake_up_interruptible_all(&p->wait);
    mutex_unlock(&p->lock);
    return 0;
}

static ssize_t pp_read(struct file *f, char __user *buf, size_t count, loff_t *pos)
{
    bool host;
    struct port *p = port_of(f, &host);
    struct kfifo *ring = host ? &p->to_host : &p->to_guest;
    unsigned int copied = 0;
    int ret;
    if (!count)
        return 0;
    count = min_t(size_t, count, INT_MAX);
    for (;;) {
        mutex_lock(&p->lock);
        if (!kfifo_is_empty(ring)) {
            ret = kfifo_to_user(ring, buf, count, &copied);
            mutex_unlock(&p->lock);
            if (ret)
                return ret;
            wake_up_interruptible_all(&p->wait);
            return copied;
        }
        /* the guest's end with no host: end of file, as a virtio port without its host */
        if (!host && !p->host_open) {
            mutex_unlock(&p->lock);
            return 0;
        }
        mutex_unlock(&p->lock);
        if (f->f_flags & O_NONBLOCK)
            return -EAGAIN;
        ret = wait_event_interruptible(p->wait, !kfifo_is_empty(ring) ||
                                                    (!host && !READ_ONCE(p->host_open)));
        if (ret)
            return ret;
    }
}

static ssize_t pp_write(struct file *f, const char __user *buf, size_t count, loff_t *pos)
{
    bool host;
    struct port *p = port_of(f, &host);
    struct kfifo *ring = host ? &p->to_guest : &p->to_host;
    unsigned int copied = 0;
    int ret;
    if (!count)
        return 0;
    count = min_t(size_t, count, INT_MAX);
    for (;;) {
        mutex_lock(&p->lock);
        /* the host writing to a port no guest has open: nobody to read it */
        if (host && !p->guest_open) {
            mutex_unlock(&p->lock);
            return count;
        }
        if ((host || p->host_open) && !kfifo_is_full(ring)) {
            ret = kfifo_from_user(ring, buf, count, &copied);
            mutex_unlock(&p->lock);
            if (ret)
                return ret;
            wake_up_interruptible_all(&p->wait);
            return copied;
        }
        mutex_unlock(&p->lock);
        if (f->f_flags & O_NONBLOCK)
            return -EAGAIN;
        if (host)
            ret = wait_event_interruptible(p->wait,
                                           !kfifo_is_full(ring) || !READ_ONCE(p->guest_open));
        else
            ret =
                wait_event_interruptible(p->wait, READ_ONCE(p->host_open) && !kfifo_is_full(ring));
        if (ret)
            return ret;
    }
}

static __poll_t pp_poll(struct file *f, poll_table *wait)
{
    bool host;
    struct port *p = port_of(f, &host);
    __poll_t mask = 0;
    poll_wait(f, &p->wait, wait);
    mutex_lock(&p->lock);
    if (host) {
        if (!kfifo_is_empty(&p->to_host))
            mask |= EPOLLIN | EPOLLRDNORM;
        if (!p->guest_open || !kfifo_is_full(&p->to_guest))
            mask |= EPOLLOUT | EPOLLWRNORM;
    } else {
        if (!kfifo_is_empty(&p->to_guest) || !p->host_open)
            mask |= EPOLLIN | EPOLLRDNORM;
        if (p->host_open && !kfifo_is_full(&p->to_host))
            mask |= EPOLLOUT | EPOLLWRNORM;
        if (!p->host_open)
            mask |= EPOLLHUP;
    }
    mutex_unlock(&p->lock);
    return mask;
}

static const struct file_operations pp_fops = {
    .owner = THIS_MODULE,
    .open = pp_open,
    .release = pp_release,
    .read = pp_read,
    .write = pp_write,
    .poll = pp_poll,
    .llseek = noop_llseek,
};

static void unmake(void)
{
    while (made > 0) {
        struct port *p = &table[--made];
        misc_deregister(&p->host);
        misc_deregister(&p->guest);
        vfree(p->mem);
    }
    kfree(table);
    table = NULL;
}

static int __init portpair_init(void)
{
    int ret = 0;
    if (!ring_kib || (ring_kib & (ring_kib - 1)) || ring_kib > 65536) {
        pr_err("ring_kib=%u: a power of two up to 65536\n", ring_kib);
        return -EINVAL;
    }
    table = kcalloc(nports, sizeof *table, GFP_KERNEL);
    if (!table)
        return -ENOMEM;
    for (int i = 0; i < nports; i++) {
        struct port *p = &table[i];
        if (!ports[i] || !*ports[i] || strchr(ports[i], '/') || strlen(ports[i]) > 64) {
            pr_err("ports: \"%s\" is not a port name\n", ports[i] ? ports[i] : "");
            ret = -EINVAL;
            break;
        }
        mutex_init(&p->lock);
        init_waitqueue_head(&p->wait);
        snprintf(p->guest_node, sizeof p->guest_node, "lg/%s", ports[i]);
        snprintf(p->host_node, sizeof p->host_node, "portpair/%s", ports[i]);
        p->guest = (struct miscdevice){.minor = MISC_DYNAMIC_MINOR,
                                       .name = p->guest_node + 3,
                                       .nodename = p->guest_node,
                                       .mode = 0666,
                                       .fops = &pp_fops};
        p->host = (struct miscdevice){.minor = MISC_DYNAMIC_MINOR,
                                      .name = p->host_node,
                                      .nodename = p->host_node,
                                      .mode = 0600,
                                      .fops = &pp_fops};
        ret = misc_register(&p->guest);
        if (ret) {
            pr_err("%s: %d\n", p->guest_node, ret);
            break;
        }
        ret = misc_register(&p->host);
        if (ret) {
            pr_err("%s: %d\n", p->host_node, ret);
            misc_deregister(&p->guest);
            break;
        }
        made++;
    }
    if (ret) {
        unmake();
        return ret;
    }
    pr_info("%d ports, rings of %u KiB\n", made, ring_kib);
    return 0;
}

static void __exit portpair_exit(void)
{
    unmake();
}

module_init(portpair_init);
module_exit(portpair_exit);
MODULE_DESCRIPTION("virtio-serial-like port pairs for a board without QEMU");
MODULE_LICENSE("GPL");
