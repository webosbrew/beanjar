// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* W15H's LX video elements in one plugin, as its stock libgstomx-1.0.so (plugin "omx", LG's
 * lg-gstreamer-openmax-il-plugin) holds omx_lxvideodec and omx_lxvideosink, where M16P's and M16's
 * firmware have a file each: lxvideodec.c and lxvideosink.c built with LX_OMX_BUNDLE, each
 * registering its own elements from here. */
#include <gst/gst.h>

gboolean lxvideodec_register(GstPlugin *plugin);
gboolean lxvideosink_register(GstPlugin *plugin);

static gboolean plugin_init(GstPlugin *plugin)
{
    return lxvideodec_register(plugin) && lxvideosink_register(plugin);
}

#define PACKAGE "beanjar"
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, omx,
                  "LG's LX video decoder and sink for the emulator", plugin_init, "1.0", "LGPL",
                  PACKAGE, "Beanjar")
