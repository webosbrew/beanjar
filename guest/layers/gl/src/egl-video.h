// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef EGL_VIDEO_H
#define EGL_VIDEO_H
/* The video under the OSD on a bare-metal board, in libegl-kms.so (egl-video.c): egl-kms is the
 * board's "viewer" of the media helper (guest/initramfs/board/bin/board-media), as the host's
 * viewer is a VM's. Its pictures (DRM PRIME NV12 from the board's decoders, or software planes)
 * are EGL images drawn with GLES into egl-kms's composite, under the compositor's buffer, at the
 * windows of the scaler's table (webos.video), each picture when the guest's pipeline clock says,
 * through the viewer's own code (host/viewer/core/media.c, video.c). The media audio goes to
 * webOS's ALSA. Never in a VM: a virtio-gpu display has its host viewer. */

/* the media helper's viewer sockets on the board (devtmpfs: the initial namespace's /dev is
 * webOS's too) */
#define EV_DIR "/dev/beanjar-media"

/* Whether to show video on the DRM device of driver: not virtio-gpu, not EGL_KMS_VIDEO=0, and the
 * helper's socket directory there. */
int ev_wanted(const char *driver);
/* With the composite's context current: the media and window modules, and the audio thread. */
int ev_gl_init(void);
/* With the context current: the window table and the picture due now; 1 when what is drawn
 * changed (a new picture, a window moved, shown or hidden). */
int ev_update(void);
/* A window is shown (the video needs drawing under the OSD). */
int ev_active(void);
/* With the context current and the output's framebuffer bound: the shown windows' pictures (black
 * where none yet) over the whole w x h output; the rest is left as it is. Leaves blending off and
 * the viewport the whole output. */
void ev_draw(int w, int h);
#endif
