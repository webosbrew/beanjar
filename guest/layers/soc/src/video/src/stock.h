// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The stock surface of the plugin file being built: every element factory LG's own file registers
 * in the firmware the chip's gst_stock names, with its GType's name, rank, metadata and pad
 * templates (STOCK_TABLE: guest/layers/soc/src/video/stock/<gst_stock>/<plugin>.h, written by
 * scripts/media-stock-tables from that firmware's own file, read by its own GStreamer). A stand-in
 * declares what the stock element declares, read from here, never typed by hand; the media caps
 * check (tests/regress/media-caps-check.py) compares the two for every target. */
#ifndef STOCK_H
#define STOCK_H
#include <gst/gst.h>
#include <gst/base/gstbasesink.h>
#include <string.h>

struct stock_template {
    const char *name;
    GstPadDirection direction;
    GstPadPresence presence;
    const char *caps;
};

struct stock_factory {
    const char *name;      /* the factory */
    const char *type_name; /* its GType's name in the stock plugin */
    guint rank;
    const char *long_name, *klass, *description, *author;
    const struct stock_template *templates;
    guint n_templates;
};

#ifndef STOCK_TABLE
#error                                                                                             \
    "STOCK_TABLE: the chip's gst_stock table of this plugin (guest/layers/soc/src/video/meson.build)"
#endif
#include STOCK_TABLE

/* The stock factory called name, NULL where the stock plugin has none */
static inline const struct stock_factory *stock_factory(const char *name)
{
    for (guint i = 0; i < G_N_ELEMENTS(stock_factories); i++)
        if (!strcmp(stock_factories[i].name, name))
            return &stock_factories[i];
    return NULL;
}

/* The first stock factory whose GType is type_name, or gst-omx's per-factory type of it
 * ("<type_name>-<factory>"); NULL where there is none */
static inline const struct stock_factory *stock_factory_of_type(const char *type_name)
{
    size_t n = strlen(type_name);
    for (guint i = 0; i < G_N_ELEMENTS(stock_factories); i++) {
        const char *t = stock_factories[i].type_name;
        if (!strncmp(t, type_name, n) && (t[n] == '\0' || t[n] == '-'))
            return &stock_factories[i];
    }
    return NULL;
}

/* The stock template of a direction, NULL where it has none */
static inline const struct stock_template *stock_template(const struct stock_factory *f,
                                                          GstPadDirection direction)
{
    for (guint i = 0; i < f->n_templates; i++)
        if (f->templates[i].direction == direction)
            return &f->templates[i];
    return NULL;
}

/* An element class with the factory's pad templates (in the stock order) and metadata */
static inline void stock_class_init(GstElementClass *element, const struct stock_factory *f)
{
    for (guint i = 0; i < f->n_templates; i++) {
        const struct stock_template *t = &f->templates[i];
        GstCaps *caps = gst_caps_from_string(t->caps);
        gst_element_class_add_pad_template(
            element, gst_pad_template_new(t->name, t->direction, t->presence, caps));
        gst_caps_unref(caps);
    }
    gst_element_class_set_static_metadata(element, f->long_name, f->klass, f->description,
                                          f->author);
}

static inline void stock_subclass_init(gpointer klass, gpointer data)
{
    stock_class_init(GST_ELEMENT_CLASS(klass), data);
}

/* The factory registered at its stock rank, of a subtype of parent whose class takes the factory's
 * templates (in place of parent's of the same name) and metadata. The subtype has the stock GType
 * name; where a type has that name already (a factory before it of the same stock type: an
 * element's factory is its type's, so each factory needs its own), "<name>-<factory>", as gst-omx
 * names its per-factory types. */
static inline gboolean stock_register(GstPlugin *plugin, const struct stock_factory *f,
                                      GType parent, GInstanceInitFunc instance_init)
{
    gchar *name = g_type_from_name(f->type_name) ? g_strdup_printf("%s-%s", f->type_name, f->name)
                                                 : g_strdup(f->type_name);
    GType t = g_type_from_name(name);
    if (!t) {
        GTypeQuery q;
        g_type_query(parent, &q);
        const GTypeInfo info = {
            .class_size = q.class_size,
            .class_init = stock_subclass_init,
            .class_data = f,
            .instance_size = q.instance_size,
            .instance_init = instance_init,
        };
        t = g_type_register_static(parent, name, &info, 0);
    }
    g_free(name);
    return gst_element_register(plugin, f->name, f->rank, t);
}

/* An abstract sink that drops what it takes, for the stock sinks that show nothing: LG's dump sink
 * (W15H's omx_lxdumpsink, which writes the frames to a file) and Realtek's dvofakesink.
 * stock_register gives each its stock template and metadata. Its name is the plugin's own
 * (ESSINK_TYPE_NAME), as two plugins in one process may each have one. */
#ifdef ESSINK_TYPE_NAME
static inline GType stock_discard_sink_get_type(void)
{
    static gsize type;
    if (g_once_init_enter(&type)) {
        /* the firmware's sizes: its GStreamer may be newer than the headers */
        GTypeQuery q;
        g_type_query(GST_TYPE_BASE_SINK, &q);
        GType t = g_type_register_static_simple(GST_TYPE_BASE_SINK, "Discard" ESSINK_TYPE_NAME,
                                                q.class_size, NULL, q.instance_size, NULL,
                                                G_TYPE_FLAG_ABSTRACT);
        g_once_init_leave(&type, t);
    }
    return type;
}
#endif
#endif
