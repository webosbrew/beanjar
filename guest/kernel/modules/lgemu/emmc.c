// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* mmcblk0: the eMMC's whole-disk device, as LG's kernel lists it in /proc/partitions and
 * /sys/block (the MMC block driver's 179:0, "mmc" in /proc/devices), sized as the partition map
 * says the eMMC is (lgemu_partinfo_capacity, partinfo.c). Only where the VM has a map: without
 * /proc/partinfo there is no eMMC either.
 *
 * Clients read its size, not its contents: libluna-prefs's getAllSysProperties takes
 * storageCapacity from `grep 'mmcblk0\s*$' /proc/partitions` (the blocks column << 10, in bytes)
 * and gives no properties at all when the line is missing; memchute's EFS and
 * snapshot-boot-manager read /sys/block/mmcblk0 (size, stat, queue). The partitions' contents are
 * on their own disks, the /dev/mmcblk0pN nodes guest/initramfs/rootfs/init makes; so this disk has
 * no partitions of its own (two names for one disk), and its own blocks read as zeros and cannot
 * be written (a write fails with an I/O error). It is not flagged read-only: W21A's libhal_mmc
 * opens /dev/mmcblk0 O_RDWR, and an open for writing of a read-only disk fails. firmware.updatable
 * replaces the /dev/mmcblk0 node with its writable dm-linear device (bin/beanjar-emmc);
 * /proc/partitions keeps this one. Such a VM's /dev/mmcblk0 therefore does not answer the ioctls
 * below: LG's eMMC health reads (emmcd, LG's libkadaptor) find the chip's sysfs files (the sysfs
 * half works) but fail on the EXT_CSD ioctl, as the dm device is no MMC block device. No dm
 * workaround.
 *
 * The chip: the eMMC's registers, answered as a real 5.1 part would (emmcd reports its wear and
 * lifetime from them). Nothing in them is a real part's: the chip is made up (a SK Hynix
 * manufacturer ID, which emmcd's vendor switch knows, a product name no part carries) and its
 * serial number is derived from the VM's own identity (the MAC and serial number on the kernel
 * line, init passes them as emmc_seed=), so it is stable for a VM and differs between VMs.
 * - sysfs: an "mmc" bus with the card mmc0:0001 (the real kernel's names: cid, csd, cmdq_en, name,
 *   manfid, oemid, serial, date, hwrev, fwrev, life_time, pre_eol_info, ...), the disk's parent,
 *   so /sys/block/mmcblk0/device points at it. LG's libkadaptor reads cid, csd and cmdq_en there,
 *   Realtek's libkadaptor.so.1 /sys/block/mmcblk0/device/cid and csd.
 * - MMC_IOC_CMD / MMC_IOC_MULTI_CMD on the disk (the compat ioctl is the same, the structures
 *   have the same layout for 32-bit ARM userland): SEND_EXT_CSD (8), the EXT_CSD that life time
 *   and pre-EOL are read from; SEND_CSD (9), SEND_CID (10), SEND_STATUS (13), and SWITCH (6),
 *   which changes the EXT_CSD's cache control and power-off notification bytes (LG's PON calls).
 *   Any other command with no data is accepted (ready status), one with data fails with EINVAL.
 * - W21A's libhal_mmc has its own request numbers (0xb301 to 0xb310): the PON requests succeed,
 *   the EXT_CSD, CID and CSD requests fill the buffer, and the Hynix vendor command list answers.
 * CMDQ is not supported (cmdq_en reads 0), so LG's library does not send MMC_IOC_MULTI_CMD for
 * it. */
#define pr_fmt(fmt) KBUILD_MODNAME ": emmc: " fmt
#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/major.h>
#include <linux/device.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/string.h>
#include <linux/unaligned.h>
#include <linux/uaccess.h>
#include <uapi/linux/mmc/ioctl.h>
#include "lgemu.h"

static char *emmc_seed;
module_param(emmc_seed, charp, 0444);
MODULE_PARM_DESC(emmc_seed, "emmc: what the chip's serial number derives from (the VM's identity)");

/* ---- the chip's registers (compiled on the host by tests/unit/kernel/test_lgemu_emmc.py) */
#define EXT_CSD_SIZE      512
#define EXT_CSD_CACHE_CTL 33
#define EXT_CSD_PON       34
/* the made-up chip */
#define CHIP_MID 0x90 /* SK Hynix, in emmcd's vendor switch */
#define CHIP_CBX 0x01 /* BGA */
#define CHIP_OID 0x4a
#define CHIP_PNM "HAG4a2" /* six characters, no part's */
#define CHIP_PRV 0x11
#define CHIP_MDT                                                                                   \
    0x67 /* June, 2020 (year nibble 7: 1997 + 7 + 16 for EXT_CSD revision 5 and up)                \
          */
#define MMC_STATUS_TRAN_READY 0x00000900

static u8 cid[16], csd[16], ext_csd[EXT_CSD_SIZE];
static u32 chip_serial;

/* CRC7 (x^7 + x^3 + 1) of n bytes, the register's last byte is crc << 1 | 1 */
static u8 crc7(const u8 *p, int n)
{
    u8 crc = 0;
    int i, bit;

    for (i = 0; i < n; i++) {
        for (bit = 7; bit >= 0; bit--) {
            u8 fb = ((crc >> 6) & 1) ^ ((p[i] >> bit) & 1);
            crc = (crc << 1) & 0x7f;
            if (fb)
                crc ^= 0x09;
        }
    }
    return crc;
}

/* bits [hi:lo] of a 128-bit register (bit 127 first in the array) */
static void set_bits(u8 *reg, int hi, int lo, u32 val)
{
    int n;

    for (n = lo; n <= hi; n++) {
        u8 *b = &reg[15 - n / 8];
        if ((val >> (n - lo)) & 1)
            *b |= 1 << (n % 8);
        else
            *b &= ~(1 << (n % 8));
    }
}

static void build_registers(u64 size)
{
    u64 sectors = size >> SECTOR_SHIFT;
    u32 seed = 0x811c9dc5;
    const char *s;
    int i;

    /* FNV-1a of the VM's identity: the serial number is per VM and stable */
    for (s = emmc_seed ? emmc_seed : ""; *s; s++)
        seed = (seed ^ (u8)*s) * 0x01000193;
    chip_serial = seed ?: 1;

    memset(cid, 0, sizeof(cid));
    set_bits(cid, 127, 120, CHIP_MID);
    set_bits(cid, 113, 112, CHIP_CBX);
    set_bits(cid, 111, 104, CHIP_OID);
    for (i = 0; i < 6; i++)
        set_bits(cid, 103 - 8 * i, 96 - 8 * i, CHIP_PNM[i]);
    set_bits(cid, 55, 48, CHIP_PRV);
    set_bits(cid, 47, 16, chip_serial);
    set_bits(cid, 15, 8, CHIP_MDT);
    cid[15] = crc7(cid, 15) << 1 | 1;

    memset(csd, 0, sizeof(csd));
    set_bits(csd, 127, 126, 3);    /* CSD_STRUCTURE: version in EXT_CSD */
    set_bits(csd, 125, 122, 4);    /* SPEC_VERS */
    set_bits(csd, 119, 112, 0x27); /* TAAC */
    set_bits(csd, 111, 104, 0x01); /* NSAC */
    set_bits(csd, 103, 96, 0x32);  /* TRAN_SPEED */
    set_bits(csd, 95, 84, 0x8f5);  /* CCC */
    set_bits(csd, 83, 80, 9);      /* READ_BL_LEN */
    set_bits(csd, 73, 62, 0xfff);  /* C_SIZE: capacity from EXT_CSD */
    set_bits(csd, 61, 59, 6);      /* VDD_R_CURR_MIN */
    set_bits(csd, 58, 56, 6);
    set_bits(csd, 55, 53, 6);
    set_bits(csd, 52, 50, 6);
    set_bits(csd, 49, 47, 7);    /* C_SIZE_MULT */
    set_bits(csd, 46, 42, 0x1f); /* ERASE_GRP_SIZE */
    set_bits(csd, 41, 37, 0x1f); /* ERASE_GRP_MULT */
    set_bits(csd, 36, 32, 0x0f); /* WP_GRP_SIZE */
    set_bits(csd, 31, 31, 1);    /* WP_GRP_ENABLE */
    set_bits(csd, 28, 26, 2);    /* R2W_FACTOR */
    set_bits(csd, 25, 22, 9);    /* WRITE_BL_LEN */
    csd[15] = crc7(csd, 15) << 1 | 1;

    memset(ext_csd, 0, sizeof(ext_csd));
    ext_csd[155] = 1;    /* PARTITION_SETTING_COMPLETED */
    ext_csd[160] = 0x07; /* PARTITIONING_SUPPORT */
    ext_csd[168] = 0x20; /* RPMB_SIZE_MULT: 4 MiB */
    ext_csd[192] = 8;    /* EXT_CSD_REV: eMMC 5.1 */
    ext_csd[194] = 2;    /* CSD_STRUCTURE */
    ext_csd[196] = 0x57; /* DEVICE_TYPE: HS, HS52, DDR52 1.8 V, HS200 and HS400 1.8 V */
    ext_csd[197] = 0x1f; /* DRIVER_STRENGTH */
    ext_csd[199] = 0x03; /* PARTITION_SWITCH_TIME */
    put_unaligned_le32(min_t(u64, sectors, U32_MAX), &ext_csd[212]); /* SEC_COUNT */
    ext_csd[217] = 0x11;                                             /* S_A_TIMEOUT */
    ext_csd[221] = 0x10;                                             /* HC_WP_GRP_SIZE */
    ext_csd[222] = 0x01;                                             /* REL_WR_SEC_C */
    ext_csd[223] = 0x06;                                             /* ERASE_TIMEOUT_MULT */
    ext_csd[224] = 0x01;                                             /* HC_ERASE_GRP_SIZE */
    ext_csd[225] = 0x06;                                             /* ACC_SIZE */
    ext_csd[226] = 0x20;                                             /* BOOT_SIZE_MULT: 4 MiB */
    ext_csd[231] = 0x55;                                             /* SEC_FEATURE_SUPPORT */
    ext_csd[232] = 0x02;                                             /* TRIM_MULT */
    ext_csd[241] = 0x0a;                                             /* INI_TIMEOUT_AP */
    ext_csd[247] = 0xff;                                             /* POWER_OFF_LONG_TIME */
    ext_csd[248] = 0x0a;                                             /* GENERIC_CMD6_TIME */
    put_unaligned_le32(0x1000, &ext_csd[249]);                       /* CACHE_SIZE, Kib */
    ext_csd[267] = 0x01;                                             /* PRE_EOL_INFO: normal */
    ext_csd[268] = 0x01; /* DEVICE_LIFE_TIME_EST_TYP_A: 0 to 10 % used */
    ext_csd[269] = 0x01; /* DEVICE_LIFE_TIME_EST_TYP_B */
    ext_csd[502] = 0x01; /* BKOPS_SUPPORT */
    ext_csd[503] = 0x01; /* HPI_FEATURES */
    ext_csd[504] = 0x01; /* S_CMD_SET */
}

/* ---- end of the chip's registers */

static DEFINE_MUTEX(ext_csd_lock);

/* the card's sysfs home: bus "mmc", device mmc0:0001, the disk's parent */
static void card_release(struct device *dev)
{
}

static struct bus_type mmc_bus = {.name = "mmc"};
static struct device card = {.init_name = "mmc0:0001", .release = card_release};
static bool bus_registered, card_registered;

static ssize_t cid_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "%*phN\n", 16, cid);
}
static DEVICE_ATTR_RO(cid);

static ssize_t csd_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "%*phN\n", 16, csd);
}
static DEVICE_ATTR_RO(csd);

static ssize_t cmdq_en_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0\n");
}
static DEVICE_ATTR_RO(cmdq_en);

static ssize_t type_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "MMC\n");
}
static DEVICE_ATTR_RO(type);

static ssize_t name_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "%s\n", CHIP_PNM);
}
static DEVICE_ATTR_RO(name);

static ssize_t manfid_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%06x\n", CHIP_MID);
}
static DEVICE_ATTR_RO(manfid);

static ssize_t oemid_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%04x\n", CHIP_OID);
}
static DEVICE_ATTR_RO(oemid);

static ssize_t serial_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%08x\n", chip_serial);
}
static DEVICE_ATTR_RO(serial);

static ssize_t date_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "%02d/%04d\n", CHIP_MDT >> 4, 1997 + (CHIP_MDT & 0xf) + 16);
}
static DEVICE_ATTR_RO(date);

static ssize_t hwrev_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%x\n", CHIP_PRV >> 4);
}
static DEVICE_ATTR_RO(hwrev);

static ssize_t fwrev_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%x\n", CHIP_PRV & 0xf);
}
static DEVICE_ATTR_RO(fwrev);

static ssize_t life_time_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%02x 0x%02x\n", ext_csd[268], ext_csd[269]);
}
static DEVICE_ATTR_RO(life_time);

static ssize_t pre_eol_info_show(struct device *d, struct device_attribute *a, char *buf)
{
    return sysfs_emit(buf, "0x%02x\n", ext_csd[267]);
}
static DEVICE_ATTR_RO(pre_eol_info);

static struct attribute *card_attrs[] = {
    &dev_attr_cid.attr,          &dev_attr_csd.attr,
    &dev_attr_cmdq_en.attr,      &dev_attr_type.attr,
    &dev_attr_name.attr,         &dev_attr_manfid.attr,
    &dev_attr_oemid.attr,        &dev_attr_serial.attr,
    &dev_attr_date.attr,         &dev_attr_hwrev.attr,
    &dev_attr_fwrev.attr,        &dev_attr_life_time.attr,
    &dev_attr_pre_eol_info.attr, NULL,
};
ATTRIBUTE_GROUPS(card);

/* ---- MMC_IOC_CMD: what a real driver answers for the commands LG's libraries send ---- */

static void put_response(u32 *resp, const u8 *reg)
{
    int i;

    /* R2: the register as four big-endian words, the sysfs view of it */
    for (i = 0; i < 4; i++)
        resp[i] = get_unaligned_be32(reg + 4 * i);
}

static int emmc_cmd(struct mmc_ioc_cmd __user *uic)
{
    struct mmc_ioc_cmd ic;
    u8 *buf = NULL;
    int err = 0;

    if (copy_from_user(&ic, uic, sizeof(ic)))
        return -EFAULT;
    memset(ic.response, 0, sizeof(ic.response));
    switch (ic.opcode) {
    case 8: /* SEND_EXT_CSD */
        if (ic.write_flag || ic.blksz != EXT_CSD_SIZE || ic.blocks != 1 || !ic.data_ptr)
            return -EINVAL;
        buf = kmalloc(EXT_CSD_SIZE, GFP_KERNEL);
        if (!buf)
            return -ENOMEM;
        mutex_lock(&ext_csd_lock);
        memcpy(buf, ext_csd, EXT_CSD_SIZE);
        mutex_unlock(&ext_csd_lock);
        if (copy_to_user(u64_to_user_ptr(ic.data_ptr), buf, EXT_CSD_SIZE))
            err = -EFAULT;
        kfree(buf);
        ic.response[0] = MMC_STATUS_TRAN_READY;
        break;
    case 9: /* SEND_CSD */
        put_response(ic.response, csd);
        break;
    case 10: /* SEND_CID */
        put_response(ic.response, cid);
        break;
    case 6: { /* SWITCH: write byte (access mode 3) of the power-off and cache bytes */
        u32 access = ic.arg >> 24, index = (ic.arg >> 16) & 0xff, value = (ic.arg >> 8) & 0xff;

        if (access != 3 || (index != EXT_CSD_CACHE_CTL && index != EXT_CSD_PON))
            return -EINVAL;
        mutex_lock(&ext_csd_lock);
        ext_csd[index] = value;
        mutex_unlock(&ext_csd_lock);
        ic.response[0] = MMC_STATUS_TRAN_READY;
        break;
    }
    case 13: /* SEND_STATUS */
        ic.response[0] = MMC_STATUS_TRAN_READY;
        break;
    default:
        /* e.g. the opcode 0 with flags 0x20000 and 0x30000 that Realtek's libkadaptor sends first:
         * a command with no data is accepted as a card would (the controller answers ready), one
         * with data is refused */
        if (ic.blocks)
            return -EINVAL;
        ic.response[0] = MMC_STATUS_TRAN_READY;
        break;
    }
    if (!err && copy_to_user(&uic->response, ic.response, sizeof(ic.response)))
        err = -EFAULT;
    return err;
}

static int emmc_multi_cmd(struct mmc_ioc_multi_cmd __user *umc)
{
    u64 n, i;
    int err;

    if (get_user(n, &umc->num_of_cmds))
        return -EFAULT;
    if (!n || n > MMC_IOC_MAX_CMDS)
        return -EINVAL;
    for (i = 0; i < n; i++) {
        err = emmc_cmd(&umc->cmds[i]);
        if (err)
            return err;
    }
    return 0;
}

/* LG's own request numbers on /dev/mmcblk0 (webOS 6, W21A's libhal_mmc.so: HAL_MMC_*; 0xb3xx with
 * no size or direction bits). It reads the CID as four words with the manufacturer ID in the top
 * byte of the first, so the words are the register's big-endian ones in the CPU's order, as the
 * sysfs file prints them. The Micron vendor path (0xb30b) is not answered: the chip is Hynix's. */
#define LG_IOC_PON_ON     0xb301
#define LG_IOC_PON_SHORT  0xb302
#define LG_IOC_PON_LONG   0xb303
#define LG_IOC_GET_EXTCSD 0xb304
#define LG_IOC_GET_CID    0xb307
#define LG_IOC_GET_CSD    0xb30f
/* 0xb310: a list of up to eight 32-byte commands (u32 opcode, argument, data pointer, flags, ...;
 * an opcode of 0 ends it). For a Hynix chip (MID 0x90), which libhal_mmc's SMART report asks of the
 * vendor after the JEDEC bytes, the list is CMD60 (the vendor's unlock, twice, 0x534d4900 and
 * 0x48525054), then CMD8 whose 512-byte answer is the vendor's health page. The page is zeros
 * (emmcd's Hynix parser reads only counters from it: erase counts of 0 and no failure). */
#define LG_IOC_VENDOR_CMDS 0xb310
#define LG_VENDOR_ENTRIES  8
#define LG_VENDOR_ENTRY    32

static int put_words(u32 __user *to, const u8 *reg)
{
    int i;

    for (i = 0; i < 4; i++)
        if (put_user(get_unaligned_be32(reg + 4 * i), to + i))
            return -EFAULT;
    return 0;
}

static int vendor_cmds(void __user *list)
{
    u8 req[LG_VENDOR_ENTRIES * LG_VENDOR_ENTRY];
    int i;

    if (copy_from_user(req, list, sizeof(req)))
        return -EFAULT;
    for (i = 0; i < LG_VENDOR_ENTRIES; i++) {
        const u8 *e = req + i * LG_VENDOR_ENTRY;
        u32 opcode = get_unaligned_le32(e);

        if (!opcode)
            break;
        if (opcode == 60) /* the vendor's unlock: accepted */
            continue;
        if (opcode == 8) { /* the vendor's page: 512 zero bytes at the user pointer */
            void __user *to = (void __user *)(unsigned long)get_unaligned_le32(e + 8);

            if (clear_user(to, EXT_CSD_SIZE))
                return -EFAULT;
            continue;
        }
        return -EINVAL;
    }
    return 0;
}

static int emmc_ioctl(struct block_device *bdev, blk_mode_t mode, unsigned int cmd,
                      unsigned long arg)
{
    if (cmd >> 8 == 0xb3 && !capable(CAP_SYS_RAWIO))
        return -EPERM;
    switch (cmd) {
    case LG_IOC_PON_ON:
    case LG_IOC_PON_SHORT:
    case LG_IOC_PON_LONG:
        return 0;
    case LG_IOC_GET_EXTCSD: {
        u8 *buf = kmalloc(EXT_CSD_SIZE, GFP_KERNEL);
        int err;

        if (!buf)
            return -ENOMEM;
        mutex_lock(&ext_csd_lock);
        memcpy(buf, ext_csd, EXT_CSD_SIZE);
        mutex_unlock(&ext_csd_lock);
        err = copy_to_user((void __user *)arg, buf, EXT_CSD_SIZE) ? -EFAULT : 0;
        kfree(buf);
        return err;
    }
    case LG_IOC_VENDOR_CMDS:
        return vendor_cmds((void __user *)arg);
    case LG_IOC_GET_CID:
        return put_words((void __user *)arg, cid);
    case LG_IOC_GET_CSD:
        return put_words((void __user *)arg, csd);
    case MMC_IOC_CMD:
    case MMC_IOC_MULTI_CMD:
        break;
    default:
        return -ENOTTY;
    }
    if (cmd == MMC_IOC_CMD)
        return emmc_cmd(compat_ptr(arg));
    return emmc_multi_cmd(compat_ptr(arg));
}

static int card_add(void)
{
    int err = bus_register(&mmc_bus);

    if (err)
        return err;
    bus_registered = true;
    card.bus = &mmc_bus;
    card.groups = card_groups;
    err = device_register(&card);
    if (err) {
        put_device(&card);
        bus_unregister(&mmc_bus);
        bus_registered = false;
        return err;
    }
    card_registered = true;
    return 0;
}

static void card_del(void)
{
    if (card_registered)
        device_unregister(&card);
    card_registered = false;
    if (bus_registered)
        bus_unregister(&mmc_bus);
    bus_registered = false;
}

static struct gendisk *emmc;
static bool major_registered;

static void emmc_submit_bio(struct bio *bio)
{
    if (bio_op(bio) == REQ_OP_READ) {
        zero_fill_bio(bio);
        bio_endio(bio);
    } else {
        bio_io_error(bio);
    }
}

static const struct block_device_operations emmc_fops = {
    .owner = THIS_MODULE,
    .submit_bio = emmc_submit_bio,
    .ioctl = emmc_ioctl,
    .compat_ioctl = emmc_ioctl,
};

int lgemu_emmc_init(void)
{
    struct queue_limits lim = {.features = BLK_FEAT_SYNCHRONOUS};
    u64 size = lgemu_partinfo_capacity();
    int err;

    if (!size) {
        pr_info("no partition map: no mmcblk0\n");
        return 0;
    }
    /* /proc/devices's "179 mmc", as on a set; the disk's own numbers do not depend on it */
    major_registered = register_blkdev(MMC_BLOCK_MAJOR, "mmc") == 0;
    emmc = blk_alloc_disk(&lim, NUMA_NO_NODE);
    if (IS_ERR(emmc)) {
        err = PTR_ERR(emmc);
        emmc = NULL;
        goto out_major;
    }
    emmc->major = MMC_BLOCK_MAJOR;
    emmc->first_minor = 0;
    emmc->minors = 1;
    emmc->flags |= GENHD_FL_NO_PART;
    emmc->fops = &emmc_fops;
    strscpy(emmc->disk_name, "mmcblk0", DISK_NAME_LEN);
    set_capacity(emmc, size >> SECTOR_SHIFT);
    build_registers(size);
    err = card_add();
    if (err)
        pr_warn("no mmc card in sysfs (%d)\n", err);
    err = device_add_disk(err ? NULL : &card, emmc, NULL);
    if (err) {
        card_del();
        put_disk(emmc);
        emmc = NULL;
        goto out_major;
    }
    pr_info("mmcblk0: %llu KiB\n", size >> 10);
    return 0;

out_major:
    if (major_registered)
        unregister_blkdev(MMC_BLOCK_MAJOR, "mmc");
    major_registered = false;
    /* the rest of the module does not need it: webOS starts, only without the disk */
    pr_warn("cannot add mmcblk0 (%d)\n", err);
    return 0;
}

void lgemu_emmc_exit(void)
{
    if (emmc) {
        del_gendisk(emmc);
        put_disk(emmc);
        emmc = NULL;
    }
    card_del();
    if (major_registered)
        unregister_blkdev(MMC_BLOCK_MAJOR, "mmc");
    major_registered = false;
}
