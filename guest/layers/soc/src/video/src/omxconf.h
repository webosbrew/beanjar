// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* gst-omx's registration (omxconf.c): one factory per section of gstomx.conf. */
#ifndef OMXCONF_H
#define OMXCONF_H
#include <gst/gst.h>

/* Registers a factory for each section of $GST_OMX_CONFIG_DIR (or /etc/xdg)/gstomx.conf, as
 * gst-omx does (conf_dir, if not NULL: that directory's gstomx.conf instead, whatever the
 * environment; component, if not NULL: only the sections of that component-name): the section's
 * name, at its rank, of a type "<type-name>-<factory>" derived from the class type_of returns for
 * the section's type-name (0: no such class, the section is left out). factory_init, if not NULL,
 * is that type's class_init with the factory's name, for what gst-omx takes per factory (a
 * section's sink-template-caps: the stock factory's templates, stock.h). also, if not NULL, is then
 * called with each registered section and its type, for the factories a vendor's plugin derives
 * from a section (rtkomx.c). The plugin is rescanned when the file changes. */
__attribute__((visibility("hidden"))) guint omx_conf_register(
    GstPlugin *plugin, const gchar *conf_dir, const gchar *component,
    GType (*type_of)(const gchar *factory, const gchar *type_name),
    void (*factory_init)(gpointer klass, const gchar *factory),
    void (*also)(GstPlugin *plugin, GKeyFile *conf, const gchar *section, GType type));

#endif
