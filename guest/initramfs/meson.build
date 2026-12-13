# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The initramfs, build/initramfs.cpio.gz: the files of initramfs.list (/init and the rest of
# rootfs/, copied as they are; static busybox, busybox/; the pointer bridge, the pumps and the boot
# splash, src/, with its picture from host/ui/data/icon.svg;
# the kernel modules, guest/kernel/modules). Nothing in it comes from the firmware,
# one firmware target or one install: it is the same for every VM and user, and every layer comes from the launcher's host share. It is
# packed by the kernel's own usr/gen_init_cpio (guest/kernel/meson.build) from that list, expanded by
# meson/initramfs.py; the expanded list is build/guest-<chip>-<release>/initramfs/initramfs.list. Every input is a
# real dependency (a program, a file of rootfs/ through the depfile), so any of them
# changing repacks it, and nothing else does.
subdir('busybox')
subdir('src')
gzip = find_program('gzip', native: true)
# the boot splash's picture (src/splash.c), rendered from the logo here, never in the guest
rsvg_convert = find_program('rsvg-convert', native: true, required: true)   # librsvg2-bin
splash_ppm = custom_target('splash-ppm',
  input: top / 'host' / 'ui' / 'data' / 'icon.svg',
  output: 'splash.ppm',
  depend_files: files(top / 'meson' / 'splash.py'),
  command: [python, top / 'meson' / 'splash.py', '--icon', '@INPUT@', '--rsvg-convert', rsvg_convert,
            '--out', '@OUTPUT@'])
initramfs_args = [
  '--var', 'BUSYBOX', busybox,
  '--var', 'VIRTIO_POINTER', virtio_bins['virtio-pointer'],
  '--var', 'VIRTIO_TOUCH', virtio_bins['virtio-touch'],
  '--var', 'VIRTIO_IR', virtio_bins['virtio-ir'],
  '--var', 'VIRTIO_TUNER', virtio_bins['virtio-tuner'],
  '--var', 'VIRTIO_VIDEO', virtio_bins['virtio-video'],
  '--var', 'VIRTIO_SOUND', virtio_bins['virtio-sound'],
  '--var', 'VIRTIO_MIC', virtio_bins['virtio-mic'],
  '--var', 'VIRTIO_ADSP', virtio_bins['virtio-adsp'],
  '--var', 'VIRTIO_MEMINFO', virtio_bins['virtio-meminfo'],
  '--var', 'VIRTIO_CAPTURE', virtio_bins['virtio-capture'],
  '--var', 'VIRTIO_SHELL', virtio_bins['virtio-shell'],
  '--var', 'GOP_PRESENT', virtio_bins['gop-present'],
  '--var', 'SPLASH', virtio_bins['splash'],
  '--var', 'SESTORE_LOAD', virtio_bins['sestore-load'],
  '--var', 'DM_LINEAR', virtio_bins['dm-linear'],
  '--var', 'NETNS_LINK', virtio_bins['netns-link'],
  '--var', 'CAD_WATCH', virtio_bins['cad-watch'],
  '--var', 'BOARD_INPUT', virtio_bins['board-input'],
  '--var', 'SPLASH_PPM', splash_ppm,
  # the out-of-tree kernel modules (guest/kernel/modules/<name>), each with a `file` line in
  # initramfs.list
  '--var', 'LGEMU_KO', lgemu_ko,
  '--var', 'MEDIA_POOL_KO', media_pool_ko,
  '--var', 'MSTAR_UTOPIA_KO', mstar_utopia_ko,
  '--var', 'LG115X_KO', lg115x_ko,
  '--var', 'RTK_KO', rtk_ko,
  '--var', 'MTK_KO', mtk_ko,
  '--var', 'BTMTK_USB_KO', btmtk_usb_ko,
  '--var', 'WEBOS_TV_KO', webos_tv_ko,
  '--var', 'DTV_SOC_KO', dtv_soc_ko,
  # the kernel's own modules and lgfs.ko with modules.dep (guest/kernel/meson.build,
  # peripheral_modules), a `tree` line in initramfs.list
  '--var', 'KERNEL_MODULES', peripheral_modules,
]
initramfs = custom_target('initramfs',
  input: 'initramfs.list',
  output: ['initramfs.list', 'initramfs.cpio.gz'],
  depfile: 'initramfs.d',
  command: [python, initramfs_py, '--list', '@INPUT@', '--src', meson.current_source_dir() / 'rootfs',
            '--out-list', '@OUTPUT0@', '--cpio', '@OUTPUT1@', '--depfile', '@DEPFILE@',
            '--gen-init-cpio', gen_init_cpio, '--gzip', gzip] + initramfs_args,
  build_by_default: true)
published += [['file', initramfs[1].full_path(), 'initramfs.cpio.gz']]
publish_depends += initramfs

# The experimental x86-64 guest kernel's initramfs, build/x86_64/initramfs.cpio.gz
# (guest/kernel/meson.build, x86_64_kernel): the same list and rootfs/, with the x86-64 builds of
# busybox, the programs of src/ and the kernel modules.
if x86_64_kernel
  initramfs_x86_64_args = ['--var', 'BUSYBOX', busybox_x86_64, '--var', 'SPLASH_PPM', splash_ppm,
                           '--var', 'KERNEL_MODULES', x86_64_peripheral_modules]
  foreach name, bin : virtio_bins_x86_64
    initramfs_x86_64_args += ['--var', name.to_upper().replace('-', '_'), bin]
  endforeach
  foreach name, ko : x86_64_ko
    if name != 'lgfs'   # in KERNEL_MODULES' extra/
      initramfs_x86_64_args += ['--var', name.to_upper().replace('-', '_') + '_KO', ko]
    endif
  endforeach
  initramfs_x86_64 = custom_target('initramfs-x86_64',
    input: 'initramfs.list',
    output: ['initramfs-x86_64.list', 'initramfs-x86_64.cpio.gz'],
    depfile: 'initramfs-x86_64.d',
    command: [python, initramfs_py, '--list', '@INPUT@', '--src', meson.current_source_dir() / 'rootfs',
              '--out-list', '@OUTPUT0@', '--cpio', '@OUTPUT1@', '--depfile', '@DEPFILE@',
              '--gen-init-cpio', gen_init_cpio, '--gzip', gzip] + initramfs_x86_64_args,
    build_by_default: true)
  published += [['file', initramfs_x86_64[1].full_path(), 'x86_64/initramfs.cpio.gz']]
  publish_depends += initramfs_x86_64
endif

# The bare-metal ROCK Pi 4A kernel's initramfs, build/rk3399/initramfs.cpio.xz (guest/kernel/meson.build,
# rk3399_kernel): the same list, rootfs/, busybox and programs as the guest's (the same arm64), with the
# kernel modules built against that kernel, and the board's own segments after it.
if rk3399_kernel
  initramfs_rk3399_args = initramfs_args
  foreach name, ko : rk3399_ko
    if name not in ['lgfs', 'portpair']   # in KERNEL_MODULES' extra/; the board's list's
      initramfs_rk3399_args += ['--var', name.to_upper().replace('-', '_') + '_KO', ko]
    endif
  endforeach
  initramfs_rk3399_args += ['--var', 'KERNEL_MODULES', rk3399_peripheral_modules]
  initramfs_rk3399 = custom_target('initramfs-rk3399',
    input: 'initramfs.list',
    output: ['initramfs-rk3399.list', 'initramfs-rk3399.cpio.gz'],
    depfile: 'initramfs-rk3399.d',
    command: [python, initramfs_py, '--list', '@INPUT@', '--src', meson.current_source_dir() / 'rootfs',
              '--out-list', '@OUTPUT0@', '--cpio', '@OUTPUT1@', '--depfile', '@DEPFILE@',
              '--gen-init-cpio', gen_init_cpio, '--gzip', gzip] + initramfs_rk3399_args,
    build_by_default: true)
  # the board's own programs (board.list), and epkfs with rk3399_epkfs (meson/epkfs-cpio.py): cpio
  # segments appended to it, so the guest's own list and its initramfs stay as they are
  board_card = custom_target('board-card',
    input: 'src/board-card.c',
    output: 'board-card',
    depfile: 'board-card.d',
    command: [arm64_cc] + arm64_cflags + ['-MD', '-MF', '@DEPFILE@', '-o', '@OUTPUT@', '@INPUT@'])
  board_sestore = custom_target('board-sestore',
    input: 'src/board-sestore.c',
    output: 'board-sestore',
    depfile: 'board-sestore.d',
    command: [arm64_cc] + arm64_cflags + ['-MD', '-MF', '@DEPFILE@', '-o', '@OUTPUT@', '@INPUT@'])
  # the master volume and mute (src/board-volume.c), with the viewer's parser and gain in it
  board_volume = custom_target('board-volume',
    input: 'src/board-volume.c',
    output: 'board-volume',
    depfile: 'board-volume.d',
    command: [arm64_cc] + arm64_cflags + ['-MD', '-MF', '@DEPFILE@', '-o', '@OUTPUT@', '@INPUT@',
                                          '-lm'])
  initramfs_board = custom_target('initramfs-board',
    input: 'board.list',
    output: ['initramfs-board.list', 'initramfs-board.cpio.gz'],
    depfile: 'initramfs-board.d',
    command: [python, initramfs_py, '--list', '@INPUT@', '--src', meson.current_source_dir() / 'board',
              '--out-list', '@OUTPUT0@', '--cpio', '@OUTPUT1@', '--depfile', '@DEPFILE@',
              '--gen-init-cpio', gen_init_cpio, '--gzip', gzip, '--var', 'BOARD_CARD', board_card,
              '--var', 'BOARD_SESTORE', board_sestore, '--var', 'BOARD_VOLUME', board_volume,
              '--var', 'PORTPAIR_KO', rk3399_ko['portpair']],
    build_by_default: true)
  # The media helper (host/helpers/media-helper) for the board: the VM host's program, built for
  # arm64 against beanjar-vendor's arm64 ffmpeg-helper (packaging/vendor.toml), the FFmpeg the arm64
  # hosts' helper loads, with its library closure in a segment of its own (meson/media-helper-cpio.py)
  helper_ffmpeg = run_command(python, top / 'meson' / 'vendor.py', 'tree', 'arm64', 'ffmpeg-helper',
                              check: true).stdout().strip()
  helper_sources = [top / 'host/helpers/media-helper/media-helper.c', top / 'host/media/ipc.c',
                    top / 'host/media/ivserver.c', top / 'host/media/sandbox.c']
  foreach s : fs.read(top / 'host/media/decode/sources.txt').split(' ')
    if s.strip() != ''
      helper_sources += top / 'host/media/decode' / s.strip()
    endif
  endforeach
  board_media_helper = custom_target('media-helper-rk3399',
    output: 'media-helper-rk3399',
    depfile: 'media-helper-rk3399.d',
    command: [arm64_cc, '-std=gnu11', '-O2', '-g0', '-Wall', '-Wextra', '-Werror', '-pthread',
              '-I' + helper_ffmpeg / 'include', '-MD', '-MF', '@DEPFILE@', '-o', '@OUTPUT@'] +
             helper_sources +
             ['-L' + helper_ffmpeg / 'lib', '-lavcodec', '-lavutil', '-lswresample', '-lm'])
  board_segments_media = [custom_target('initramfs-media-helper',
    output: 'initramfs-media-helper.cpio.gz',
    depfile: 'initramfs-media-helper.d',
    command: [python, top / 'meson' / 'media-helper-cpio.py', '--program', board_media_helper,
              '--ffmpeg', helper_ffmpeg, '--cache', meson.current_build_dir() / 'media-helper-debs',
              '--package', 'libdav1d7', '--package', 'libva2', '--package', 'libva-drm2',
              '--package', 'libudev1', '--package', 'libdrm2',
              '--out', '@OUTPUT@', '--depfile', '@DEPFILE@', '--gen-init-cpio', gen_init_cpio,
              '--gzip', gzip],
    build_by_default: true)]
  board_segments = [initramfs_rk3399[1], initramfs_board[1]] + board_segments_media
  if get_option('rk3399_epkfs') != ''
    board_segments += custom_target('initramfs-epkfs',
      output: 'initramfs-epkfs.cpio.gz',
      depfile: 'initramfs-epkfs.d',
      command: [python, top / 'meson' / 'epkfs-cpio.py', '--deb', get_option('rk3399_epkfs'),
                '--cache', meson.current_build_dir() / 'epkfs-debs', '--out', '@OUTPUT@',
                '--depfile', '@DEPFILE@', '--gen-init-cpio', gen_init_cpio, '--gzip', gzip],
      build_by_default: true)
  endif
  # one xz stream of the archives one after the other, which the kernel unpacks in order (the
  # compressed segments merely concatenated, it unpacked the first only); xz with a CRC32 check, the
  # one the kernel's decompressor takes
  xz = find_program('xz', native: true)
  initramfs_rk3399_board = custom_target('initramfs-rk3399-board',
    input: board_segments,
    output: 'initramfs-rk3399-board.cpio.xz',
    command: ['sh', '-c', 'gz=$1 xz=$2 out=$3; shift 3; "$gz" -dc "$@" | "$xz" -6 --check=crc32 > "$out"',
              'sh', gzip, xz, '@OUTPUT@', '@INPUT@'],
    build_by_default: true)
  published += [['file', initramfs_rk3399_board.full_path(), 'rk3399/initramfs.cpio.xz']]
  publish_depends += initramfs_rk3399_board
endif
