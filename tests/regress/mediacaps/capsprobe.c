// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* capsprobe: what a GStreamer plugin file registers, as the firmware's own GStreamer reads it.
 * Run under qemu-arm on a mounted firmware root (tests/regress/media-caps-check.py):
 *
 *   capsprobe PLUGIN.so
 *
 * loads the one file with gst_plugin_load_file (its plugin_init registers its element types, and
 * gst_element_register reads each class's pad templates and metadata), and prints, one per line,
 * tab-separated:
 *
 *   P  plugin name  file
 *   F  factory  rank  long-name  klass
 *   G  factory  GType name  description  author
 *   T  factory  src|sink  always|sometimes|request  name template  caps (gst_caps_to_string)
 *   E  the load error
 *
 * No element is instantiated, so an element whose instance init needs the SoC (Realtek's
 * rvscale) is read too. GStreamer and GLib are the firmware's, opened with dlopen: nothing of them
 * is linked, so one binary, built with the webOS SDK's glibc 2.12, reads every release from
 * GStreamer 1.2.4 on. The structures used are GStreamer 1.x's public ABI (GstStaticPadTemplate,
 * GstStaticCaps, GList, GError). */

#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct List {
    void *data;
    struct List *next, *prev;
} List;
typedef struct {
    void *caps;
    const char *string;
    void *reserved[4];
} StaticCaps;
typedef struct {
    const char *name_template;
    int direction; /* GST_PAD_UNKNOWN, GST_PAD_SRC, GST_PAD_SINK */
    int presence;  /* GST_PAD_ALWAYS, GST_PAD_SOMETIMES, GST_PAD_REQUEST */
    StaticCaps static_caps;
} StaticPadTemplate;
typedef struct {
    unsigned domain;
    int code;
    char *message;
} Error;

static void *sym(void *lib, const char *name)
{
    void *p = dlsym(lib, name);
    if (!p) {
        printf("E\tno %s in the firmware's GStreamer\n", name);
        exit(2);
    }
    return p;
}

static const char *clean(const char *s)
{
    return s ? s : "";
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: capsprobe PLUGIN.so\n");
        return 2;
    }
    void *gst = dlopen("libgstreamer-1.0.so.0", RTLD_NOW | RTLD_GLOBAL);
    void *gobject = dlopen("libgobject-2.0.so.0", RTLD_NOW | RTLD_GLOBAL);
    if (!gst || !gobject) {
        printf("E\tcannot open the firmware's GStreamer: %s\n", dlerror());
        return 2;
    }
    void (*init)(int *, char ***) = sym(gst, "gst_init");
    void *(*load_file)(const char *, Error **) = sym(gst, "gst_plugin_load_file");
    const char *(*plugin_name)(void *) = sym(gst, "gst_plugin_get_name");
    void *(*registry_get)(void) = sym(gst, "gst_registry_get");
    List *(*features_of)(void *, const char *) =
        sym(gst, "gst_registry_get_feature_list_by_plugin");
    unsigned long (*factory_type)(void) = sym(gst, "gst_element_factory_get_type");
    int (*is_a)(void *, unsigned long) = sym(gobject, "g_type_check_instance_is_a");
    unsigned (*rank)(void *) = sym(gst, "gst_plugin_feature_get_rank");
    char *(*object_name)(void *) = sym(gst, "gst_object_get_name");
    const char *(*metadata)(void *, const char *) = sym(gst, "gst_element_factory_get_metadata");
    const List *(*templates)(void *) = sym(gst, "gst_element_factory_get_static_pad_templates");
    void *(*static_caps_get)(StaticCaps *) = sym(gst, "gst_static_caps_get");
    char *(*caps_to_string)(void *) = sym(gst, "gst_caps_to_string");
    unsigned long (*element_type)(void *) = sym(gst, "gst_element_factory_get_element_type");
    const char *(*type_name)(unsigned long) = sym(gobject, "g_type_name");

    init(NULL, NULL);
    Error *error = NULL;
    void *plugin = load_file(argv[1], &error);
    if (!plugin) {
        printf("E\t%s\n", error && error->message ? error->message : "not loaded");
        return 1;
    }
    const char *name = plugin_name(plugin);
    printf("P\t%s\t%s\n", name, argv[1]);
    unsigned long ftype = factory_type();
    for (List *l = features_of(registry_get(), name); l; l = l->next) {
        if (!is_a(l->data, ftype))
            continue;
        char *fname = object_name(l->data);
        printf("F\t%s\t%u\t%s\t%s\n", fname, rank(l->data), clean(metadata(l->data, "long-name")),
               clean(metadata(l->data, "klass")));
        printf("G\t%s\t%s\t%s\t%s\n", fname, clean(type_name(element_type(l->data))),
               clean(metadata(l->data, "description")), clean(metadata(l->data, "author")));
        for (const List *t = templates(l->data); t; t = t->next) {
            StaticPadTemplate *tmpl = t->data;
            static const char *const dirs[] = {"unknown", "src", "sink"};
            static const char *const presences[] = {"always", "sometimes", "request"};
            void *caps = static_caps_get(&tmpl->static_caps);
            printf("T\t%s\t%s\t%s\t%s\t%s\n", fname,
                   tmpl->direction >= 0 && tmpl->direction < 3 ? dirs[tmpl->direction] : "?",
                   tmpl->presence >= 0 && tmpl->presence < 3 ? presences[tmpl->presence] : "?",
                   clean(tmpl->name_template), caps ? caps_to_string(caps) : "");
        }
    }
    fflush(stdout);
    return 0;
}
