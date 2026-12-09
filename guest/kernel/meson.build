# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The arm64 guest kernel, build/Image: configs/webos_virt_defconfig (a savedefconfig file; see
# docs/dev/architecture/build-and-boot.md, "Guest kernel"), with the patches of subprojects/linux.wrap. Built by its own
# Kbuild with CROSS_COMPILE from the arm64_cross_compile option (meson/kbuild.sh); it re-runs when
# the unpacked source, the defconfig or the script change, and make keeps the re-run incremental.
# Its second output is the tree's own usr/gen_init_cpio, which packs the initramfs (guest/initramfs/),
# its third the defconfig's own =m modules as modules_install lays them out, with the modules.dep
# that depmod generated (<release>/...), which the initramfs carries in /lib/modules.
# The out-of-tree modules in modules/ are built against its object tree.
#
# Nothing of it depends on the target: it is built once, in <shared_dir>/kernel/<key> (meson/shared.py),
# whose key is the compiler prefix, the defconfig's name and the source tree, and every target's
# build directory takes the result from there: linux-obj/ (the object tree), the outputs, and a
# directory per out-of-tree module. A changed input (the tree's wrap key, the defconfig, the script,
# the compiler's version, a module's sources) runs make again in the same directory, once.
arm64_gcc = get_option('arm64_cross_compile') + 'gcc'
find_program(arm64_gcc, native: true)
# the 32-bit vDSO's compiler (CONFIG_COMPAT_VDSO; meson/kbuild.sh)
find_program('arm-linux-gnueabi-gcc', native: true)
# kernel_debug: configs/debug.config over the defconfig, as a defconfig of its own name
kernel_defconfig = files('configs/webos_virt_defconfig')
kernel_defconfig_name = 'webos_virt_defconfig'
if get_option('kernel_debug')
  kernel_defconfig = custom_target('webos_virt_debug_defconfig',
    input: ['configs/webos_virt_defconfig', 'configs/debug.config'],
    output: 'webos_virt_debug_defconfig',
    command: ['sh', '-c', 'cat "$1" "$2" > "$3"', 'sh', '@INPUT0@', '@INPUT1@', '@OUTPUT@'])
  kernel_defconfig_name = 'webos_virt_debug_defconfig'
endif
kernel_root = shared_dir / 'kernel' / run_command(python, shared_py, 'key',
  'cross_compile ' + get_option('arm64_cross_compile'), 'defconfig ' + kernel_defconfig_name,
  'source ' + sources['linux']['dir'], check: true).stdout().strip()
kernel_obj = kernel_root / 'linux-obj'
# shared.py run, for the kernel and each module: the compiler's version is an input of all of them
kernel_shared = [python, shared_py, 'run', '--tool', arm64_gcc]
kernel_outputs = custom_target('kernel',
  output: ['Image', 'gen_init_cpio', 'kernel-modules'],
  depfile: 'kernel.d',
  depends: sources['linux']['stamp'],
  depend_files: [kbuild, files('configs/webos_virt_defconfig', 'configs/debug.config')],
  command: kernel_shared + ['--dir', kernel_root, '--depfile', '@DEPFILE@',
            '--input', sources['linux']['dir'] / '.wrap-key', kbuild, kernel_defconfig,
            '--file', kernel_root / 'Image', '@OUTPUT0@',
            '--file', kernel_root / 'gen_init_cpio', '@OUTPUT1@',
            '--tree', kernel_root / 'modules', '@OUTPUT2@', '--',
            kbuild, 'linux', sources['linux']['dir'], kernel_obj,
            get_option('arm64_cross_compile'), kernel_defconfig, kernel_root / 'Image',
            kernel_root / 'gen_init_cpio', kernel_root / 'modules'],
  console: true,
  build_by_default: true)
kernel = kernel_outputs[0]
gen_init_cpio = kernel_outputs[1]
kernel_modules = kernel_outputs[2]
published += [['file', kernel.full_path(), 'Image']]
publish_depends += kernel_outputs

subdir('modules/lgemu')
subdir('modules/media-pool')
subdir('modules/mstar-utopia')
subdir('modules/lg115x')
subdir('modules/rtk')
subdir('modules/mtk')
subdir('modules/btmtk_usb')
subdir('modules/webos_tv')
subdir('modules/dtv_soc')
subdir('modules/lgfs')

# The modules /init loads with modprobe (boot.conf's PERIPHERAL_MODULES): the kernel's own
# (kernel_modules) with the out-of-tree ones that load among them in extra/, and depmod's
# modules.dep over all of them. The initramfs carries this tree in /lib/modules.
peripheral_modules = custom_target('peripheral-modules',
  output: 'peripheral-modules',
  depends: [kernel_outputs, lgfs_ko],
  depend_files: [kbuild],
  command: [kbuild, 'tree', sources['linux']['dir'], kernel_obj, get_option('arm64_cross_compile'),
            kernel_modules, '@OUTPUT@', lgfs_ko],
  build_by_default: true)


# The experimental x86-64 guest kernel (vm.toml's hardware.guest_kernel = "x86-64", the q35 machine
# under KVM; docs/dev/architecture/qemu-user-bridge.md), build/x86_64/bzImage: the same source
# tree and the same defconfig with configs/x86_64.config over it, built with ARCH=x86_64 by the
# build machine's own compiler, and the out-of-tree modules above built against it, each from the same sources. On
# an x86-64 build machine only (option x86_64_kernel), never with kernel_debug; once in
# <shared_dir>/kernel/<key> as the arm64 kernel is. guest/initramfs makes its initramfs from these.
x86_64_kernel = get_option('x86_64_kernel').disable_auto_if(
  build_machine.cpu_family() != 'x86_64' or get_option('kernel_debug')).allowed()
if x86_64_kernel
  x86_64_defconfig = custom_target('webos_virt_x86_64_defconfig',
    input: ['configs/webos_virt_defconfig', 'configs/x86_64.config'],
    output: 'webos_virt_x86_64_defconfig',
    command: ['sh', '-c', 'cat "$1" "$2" > "$3"', 'sh', '@INPUT0@', '@INPUT1@', '@OUTPUT@'])
  x86_64_gcc = 'gcc'
  find_program(x86_64_gcc, native: true)
  x86_64_env = {'GUEST_ARCH': 'x86_64'}
  x86_64_root = shared_dir / 'kernel' / run_command(python, shared_py, 'key',
    'arch x86_64', 'cross_compile ', 'defconfig webos_virt_x86_64_defconfig',
    'source ' + sources['linux']['dir'], check: true).stdout().strip()
  x86_64_obj = x86_64_root / 'linux-obj'
  x86_64_shared = [python, shared_py, 'run', '--tool', x86_64_gcc]
  x86_64_outputs = custom_target('kernel-x86_64',
    output: ['bzImage', 'gen_init_cpio-x86_64', 'kernel-modules-x86_64'],
    depfile: 'kernel-x86_64.d',
    depends: sources['linux']['stamp'],
    depend_files: [kbuild, files('configs/webos_virt_defconfig', 'configs/x86_64.config')],
    env: x86_64_env,
    command: x86_64_shared + ['--dir', x86_64_root, '--depfile', '@DEPFILE@',
              '--input', sources['linux']['dir'] / '.wrap-key', kbuild, x86_64_defconfig,
              '--file', x86_64_root / 'bzImage', '@OUTPUT0@',
              '--file', x86_64_root / 'gen_init_cpio', '@OUTPUT1@',
              '--tree', x86_64_root / 'modules', '@OUTPUT2@', '--',
              kbuild, 'linux', sources['linux']['dir'], x86_64_obj, '', x86_64_defconfig,
              x86_64_root / 'bzImage', x86_64_root / 'gen_init_cpio', x86_64_root / 'modules'],
    console: true,
    build_by_default: true)
  published += [['file', x86_64_outputs[0].full_path(), 'x86_64/bzImage']]
  publish_depends += x86_64_outputs
  # the out-of-tree modules: [name, its sources (the arm64 build's inputs), the modules whose
  # Module.symvers it needs], in build order
  x86_64_ko = {}
  foreach m : [['lgemu', lgemu_inputs, []],
               ['media-pool', media_pool_inputs, []],
               ['mstar-utopia', mstar_utopia_inputs, ['lgemu']],
               ['lg115x', lg115x_inputs, ['lgemu']],
               ['rtk', rtk_inputs, ['lgemu']],
               ['mtk', mtk_inputs, ['lgemu']],
               ['btmtk_usb', btmtk_usb_inputs, []],
               ['webos_tv', webos_tv_inputs, ['lgemu']],
               ['dtv_soc', dtv_soc_inputs, ['webos_tv']],
               ['lgfs', lgfs_inputs, []]]
    name = m[0]
    after = ['--after', x86_64_root]
    symvers = []
    depends = [sources['linux']['stamp'], x86_64_outputs]
    foreach dep : m[2]
      after += ['--after', x86_64_root / dep]
      symvers += x86_64_root / dep / 'obj' / 'Module.symvers'
      depends += x86_64_ko[dep]
    endforeach
    x86_64_ko += {name: custom_target(name + '-x86_64',
      output: name + '-x86_64.ko',
      depfile: name + '-x86_64.ko.d',
      depends: depends,
      depend_files: m[1],
      env: x86_64_env,
      command: x86_64_shared + ['--dir', x86_64_root / name] + after + ['--depfile', '@DEPFILE@',
                '--input', m[1], '--file', x86_64_root / name / (name + '.ko'), '@OUTPUT@', '--',
                kbuild, 'module', sources['linux']['dir'], x86_64_obj, '',
                meson.current_source_dir() / 'modules' / name, x86_64_root / name / 'obj',
                x86_64_root / name / (name + '.ko')] + symvers,
      console: true,
      build_by_default: true)}
  endforeach
  x86_64_peripheral_modules = custom_target('peripheral-modules-x86_64',
    output: 'peripheral-modules-x86_64',
    depends: [x86_64_outputs, x86_64_ko['lgfs']],
    depend_files: [kbuild],
    env: x86_64_env,
    command: [kbuild, 'tree', sources['linux']['dir'], x86_64_obj, '', x86_64_outputs[2], '@OUTPUT@',
              x86_64_ko['lgfs']],
    build_by_default: true)
endif


# The bare-metal ROCK Pi 4A kernel (option rk3399_kernel, off by default), build/rk3399/: the same
# source tree and defconfig with configs/rk3399.config over it (the board's clocks, PMIC, UART,
# GMAC, IP autoconfiguration and NFS built in), the board's device tree
# rockchip/rk3399-rock-pi-4a.dtb, and the out-of-tree modules above built against it, each from the
# same sources; once in <shared_dir>/kernel/<key> as the guest kernel is. guest/initramfs makes its
# initramfs from these; scripts/botw/stage puts them where U-Boot fetches them.
rk3399_kernel = get_option('rk3399_kernel').disable_if(get_option('kernel_debug')).allowed()
if rk3399_kernel
  rk3399_defconfig = custom_target('webos_rk3399_defconfig',
    input: ['configs/webos_virt_defconfig', 'configs/rk3399.config'],
    output: 'webos_rk3399_defconfig',
    command: ['sh', '-c', 'cat "$1" "$2" > "$3"', 'sh', '@INPUT0@', '@INPUT1@', '@OUTPUT@'])
  rk3399_dtb = 'rockchip/rk3399-rock-pi-4a.dtb'
  rk3399_root = shared_dir / 'kernel' / run_command(python, shared_py, 'key',
    'cross_compile ' + get_option('arm64_cross_compile'), 'defconfig webos_rk3399_defconfig',
    'dtb ' + rk3399_dtb, 'source ' + sources['linux']['dir'], check: true).stdout().strip()
  rk3399_obj = rk3399_root / 'linux-obj'
  rk3399_outputs = custom_target('kernel-rk3399',
    output: ['Image-rk3399', 'gen_init_cpio-rk3399', 'kernel-modules-rk3399', 'rk3399-rock-pi-4a.dtb'],
    depfile: 'kernel-rk3399.d',
    depends: sources['linux']['stamp'],
    depend_files: [kbuild, files('configs/webos_virt_defconfig', 'configs/rk3399.config')],
    command: kernel_shared + ['--dir', rk3399_root, '--depfile', '@DEPFILE@',
              '--input', sources['linux']['dir'] / '.wrap-key', kbuild, rk3399_defconfig,
              '--file', rk3399_root / 'Image', '@OUTPUT0@',
              '--file', rk3399_root / 'gen_init_cpio', '@OUTPUT1@',
              '--tree', rk3399_root / 'modules', '@OUTPUT2@',
              '--file', rk3399_root / 'board.dtb', '@OUTPUT3@', '--',
              kbuild, 'linux', sources['linux']['dir'], rk3399_obj,
              get_option('arm64_cross_compile'), rk3399_defconfig, rk3399_root / 'Image',
              rk3399_root / 'gen_init_cpio', rk3399_root / 'modules', rk3399_dtb,
              rk3399_root / 'board.dtb'],
    console: true,
    build_by_default: true)
  # the netboot's kernel, gzip'd: U-Boot's booti unpacks it (kernel_comp_addr_r), so less goes over TFTP
  rk3399_image_gz = custom_target('Image-rk3399-gz',
    input: rk3399_outputs[0],
    output: 'Image-rk3399.gz',
    command: ['sh', '-c', '"$1" -9n < "$2" > "$3"', 'sh', find_program('gzip', native: true),
              '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
  published += [['file', rk3399_outputs[0].full_path(), 'rk3399/Image'],
                ['file', rk3399_image_gz.full_path(), 'rk3399/Image.gz'],
                ['file', rk3399_outputs[3].full_path(), 'rk3399/rk3399-rock-pi-4a.dtb']]
  publish_depends += rk3399_outputs
  publish_depends += rk3399_image_gz
  rk3399_ko = {}
  # portpair.ko (modules/portpair): the guest's virtio-serial ports without QEMU, the board's alone
  portpair_inputs = kbuild + [files('modules/portpair/Kbuild', 'modules/portpair/portpair.c')]
  foreach m : [['lgemu', lgemu_inputs, []],
               ['media-pool', media_pool_inputs, []],
               ['mstar-utopia', mstar_utopia_inputs, ['lgemu']],
               ['lg115x', lg115x_inputs, ['lgemu']],
               ['rtk', rtk_inputs, ['lgemu']],
               ['mtk', mtk_inputs, ['lgemu']],
               ['btmtk_usb', btmtk_usb_inputs, []],
               ['webos_tv', webos_tv_inputs, ['lgemu']],
               ['dtv_soc', dtv_soc_inputs, ['webos_tv']],
               ['lgfs', lgfs_inputs, []],
               ['portpair', portpair_inputs, []]]
    name = m[0]
    after = ['--after', rk3399_root]
    symvers = []
    depends = [sources['linux']['stamp'], rk3399_outputs]
    foreach dep : m[2]
      after += ['--after', rk3399_root / dep]
      symvers += rk3399_root / dep / 'obj' / 'Module.symvers'
      depends += rk3399_ko[dep]
    endforeach
    rk3399_ko += {name: custom_target(name + '-rk3399',
      output: name + '-rk3399.ko',
      depfile: name + '-rk3399.ko.d',
      depends: depends,
      depend_files: m[1],
      command: kernel_shared + ['--dir', rk3399_root / name] + after + ['--depfile', '@DEPFILE@',
                '--input', m[1], '--file', rk3399_root / name / (name + '.ko'), '@OUTPUT@', '--',
                kbuild, 'module', sources['linux']['dir'], rk3399_obj, get_option('arm64_cross_compile'),
                meson.current_source_dir() / 'modules' / name, rk3399_root / name / 'obj',
                rk3399_root / name / (name + '.ko')] + symvers,
      console: true,
      build_by_default: true)}
  endforeach
  rk3399_peripheral_modules = custom_target('peripheral-modules-rk3399',
    output: 'peripheral-modules-rk3399',
    depends: [rk3399_outputs, rk3399_ko['lgfs']],
    depend_files: [kbuild],
    command: [kbuild, 'tree', sources['linux']['dir'], rk3399_obj, get_option('arm64_cross_compile'),
              rk3399_outputs[2], '@OUTPUT@', rk3399_ko['lgfs']],
    build_by_default: true)
  # The board's own SSH server, build/rk3399/dropbear: Dropbear static for arm64 (glibc's static
  # getpwnam reads /etc/passwd itself), key-only, with guest/tools/ssh's options and
  # localoptions-board.h. /init starts it on a netboot in the initial namespace
  # (guest/initramfs/rootfs/init); scripts/botw/stage puts it into the NFS directory beside the
  # authorized keys. Built once in <shared_dir>/ssh/<key> as the guest's SSH programs are.
  board_ssh_env = {'HOST': 'aarch64-linux-gnu', 'CC': arm64_gcc, 'CFLAGS': '-O2',
                   'CONFIGURE_FLAGS': '--enable-static', 'STRIP': get_option('arm64_cross_compile') + 'strip'}
  board_ssh_script = files('../tools/ssh/build-ssh.sh')
  board_ssh_opts = files('../tools/ssh/localoptions.h', '../tools/ssh/localoptions-board.h')
  board_ssh_key_lines = ['source ' + sources['dropbear']['dir'], 'board static']
  foreach k, v : board_ssh_env
    board_ssh_key_lines += k + ' ' + v
  endforeach
  board_ssh_root = shared_dir / 'ssh' / run_command(python, shared_py, 'key', board_ssh_key_lines,
                                                    check: true).stdout().strip()
  board_dropbear = custom_target('dropbear-rk3399',
    output: 'dropbear-rk3399',
    depfile: 'dropbear-rk3399.d',
    depends: sources['dropbear']['stamp'],
    depend_files: [board_ssh_script, board_ssh_opts],
    env: board_ssh_env,
    command: kernel_shared + ['--dir', board_ssh_root, '--depfile', '@DEPFILE@',
              '--input', sources['dropbear']['dir'] / '.wrap-key', board_ssh_script, board_ssh_opts,
              '--file', board_ssh_root / 'out/dropbear', '@OUTPUT@', '--',
              board_ssh_script, 'dropbear', sources['dropbear']['dir'], board_ssh_root / 'obj',
              board_ssh_root / 'out', board_ssh_opts, '--', 'dropbear'],
    console: true,
    build_by_default: true)
  published += [['file', board_dropbear.full_path(), 'rk3399/dropbear']]
  publish_depends += board_dropbear
endif
