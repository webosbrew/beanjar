// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The sinks' starvation watch (guest/layers/soc/src/video/src/esdec.c) against this machine's
 * GStreamer: elements torn down while its timer fires touch no freed memory (AddressSanitizer
 * reports one). Built with a short ES_STARVE_NS. With a case's number as argument: that one only.
 */
#include "../../../guest/layers/soc/src/video/src/esdec.h"
#include <stdio.h>
#include <stdlib.h>

#define ROUNDS 2000

static GMutex lock;
static GCond cond;
static gboolean hold_entry, hold_starved, reached, released;
static guint finalized, starved_calls;
static GThread *clock_thread, *finalize_thread;

static void reach_and_wait(void)
{
    g_mutex_lock(&lock);
    clock_thread = g_thread_self();
    reached = TRUE;
    g_cond_broadcast(&cond);
    while (!released)
        g_cond_wait(&cond, &lock);
    g_mutex_unlock(&lock);
}

/* ---- a system clock that can hold a callback which has started but done nothing yet ---- */

typedef struct {
    GstSystemClock parent;
} HeldClock;
typedef struct {
    GstSystemClockClass parent_class;
} HeldClockClass;

static GType held_clock_get_type(void);
G_DEFINE_TYPE(HeldClock, held_clock, GST_TYPE_SYSTEM_CLOCK)

static GstClockCallback watch_callback;
static gboolean returned;

static gboolean held_callback(GstClock *clock, GstClockTime t, GstClockID id, gpointer data)
{
    reach_and_wait();
    watch_callback(clock, t, id, data);
    g_mutex_lock(&lock);
    returned = TRUE;
    g_cond_broadcast(&cond);
    g_mutex_unlock(&lock);
    return TRUE;
}

static GstClockReturn held_wait_async(GstClock *clock, GstClockEntry *entry)
{
    if (hold_entry) {
        watch_callback = entry->func;
        entry->func = held_callback;
    }
    return GST_CLOCK_CLASS(held_clock_parent_class)->wait_async(clock, entry);
}

static void held_clock_class_init(HeldClockClass *klass)
{
    GST_CLOCK_CLASS(klass)->wait_async = held_wait_async;
}

static void held_clock_init(HeldClock *self)
{
}

/* ---- an element with a watch on a clock it holds, as adecsink holds its own ---- */

typedef struct {
    GstElement parent;
    GstClock *clock;
    struct es_starve *starve;
} Owner;
typedef struct {
    GstElementClass parent_class;
} OwnerClass;

static GType owner_get_type(void);
G_DEFINE_TYPE(Owner, owner, GST_TYPE_ELEMENT)

static void starved(GstElement *element)
{
    g_atomic_int_inc(&starved_calls);
    if (hold_starved)
        reach_and_wait();
    else
        g_usleep(g_random_int_range(0, 200));
    g_free(gst_element_get_name(element)); /* the owner is still there */
}

static void owner_finalize(GObject *obj)
{
    Owner *self = (Owner *)obj;
    es_starve_free(self->starve);
    gst_object_unref(self->clock);
    G_OBJECT_CLASS(owner_parent_class)->finalize(obj);
    g_mutex_lock(&lock);
    finalize_thread = g_thread_self();
    finalized++;
    g_cond_broadcast(&cond);
    g_mutex_unlock(&lock);
}

static void owner_class_init(OwnerClass *klass)
{
    G_OBJECT_CLASS(klass)->finalize = owner_finalize;
}

static void owner_init(Owner *self)
{
    self->starve = es_starve_new(GST_ELEMENT(self), starved);
}

/* The caller's reference, as the pipeline holds its clock. */
static GstClock *new_clock(void)
{
    GstClock *clock =
        g_object_new(held_clock_get_type(), "clock-type", GST_CLOCK_TYPE_MONOTONIC, NULL);
    gst_object_ref_sink(clock);
    return clock;
}

static Owner *playing_owner(GstClock *clock)
{
    Owner *o = g_object_new(owner_get_type(), NULL);
    gst_object_ref_sink(o);
    o->clock = gst_object_ref(clock);
    gst_element_set_clock(GST_ELEMENT(o), o->clock);
    gst_element_set_base_time(GST_ELEMENT(o), 0);
    gst_element_set_state(GST_ELEMENT(o), GST_STATE_PLAYING);
    return o;
}

static void arm(Owner *o)
{
    GstSegment segment;
    gst_segment_init(&segment, GST_FORMAT_TIME);
    es_starve_arm(o->starve, &segment, gst_clock_get_time(o->clock));
}

static void drop(Owner *o)
{
    gst_element_set_state(GST_ELEMENT(o), GST_STATE_NULL);
    gst_object_unref(o);
}

static gboolean wait_until(const gboolean *flag, const guint *count, guint want)
{
    gint64 until = g_get_monotonic_time() + 5 * G_TIME_SPAN_SECOND;
    gboolean ok = TRUE;
    g_mutex_lock(&lock);
    while (ok && (flag ? !*flag : *count < want))
        ok = g_cond_wait_until(&cond, &lock, until);
    g_mutex_unlock(&lock);
    return ok;
}

static void release(void)
{
    g_mutex_lock(&lock);
    released = TRUE;
    g_cond_broadcast(&cond);
    g_mutex_unlock(&lock);
}

/* The element goes after the clock thread has called the watch and before the watch reads anything:
 * unscheduling does not wait for it. */
static gboolean freed_as_the_timer_fires(void)
{
    hold_entry = TRUE;
    GstClock *clock = new_clock();
    Owner *o = playing_owner(clock);
    arm(o);
    if (!wait_until(&reached, NULL, 0))
        return FALSE;
    drop(o);
    release();
    /* finalized by drop(): the callback held no reference yet */
    gboolean ok = wait_until(&returned, NULL, 0) && finalized == 1 && starved_calls == 0;
    gst_object_unref(clock);
    return ok;
}

/* The element is dropped while the starved callback runs: it stays until the callback is done, and
 * is not finalized on the clock thread, which would join itself in disposing the clock whose last
 * reference the element holds by then. */
static gboolean freed_during_the_callback(void)
{
    hold_starved = TRUE;
    GstClock *clock = new_clock();
    Owner *o = playing_owner(clock);
    arm(o);
    if (!wait_until(&reached, NULL, 0))
        return FALSE;
    drop(o);
    gboolean early = finalized != 0;
    if (!early) /* now the element's is the last: its finalize disposes the clock */
        gst_object_unref(clock);
    release();
    if (!wait_until(NULL, &finalized, 1))
        return FALSE;
    if (early)
        gst_object_unref(clock);
    return !early && finalize_thread != clock_thread;
}

/* Elements dropped, re-armed and reset around the moment the timer is due. */
static gboolean stress(void)
{
    GstClock *clock = new_clock();
    for (guint i = 0; i < ROUNDS; i++) {
        Owner *o = playing_owner(clock);
        arm(o);
        g_usleep(g_random_int_range(0, 2 * ES_STARVE_NS / GST_USECOND));
        switch (i % 4) {
        case 1:
            arm(o);
            g_usleep(g_random_int_range(0, 2 * ES_STARVE_NS / GST_USECOND));
            break;
        case 2:
            es_starve_reset(o->starve, FALSE);
            break;
        }
        drop(o);
    }
    gboolean ok = wait_until(NULL, &finalized, ROUNDS);
    printf("# %u of %u elements starved\n", g_atomic_int_get(&starved_calls), ROUNDS);
    gst_object_unref(clock);
    return ok && starved_calls > 0;
}

int main(int argc, char **argv)
{
    static const struct {
        const char *name;
        gboolean (*run)(void);
    } cases[] = {
        {"an element freed as the timer fires", freed_as_the_timer_fires},
        {"an element freed during the starved callback", freed_during_the_callback},
        {"elements torn down around the deadline", stress},
    };
    gst_init(&argc, &argv);
    int only = argc > 1 ? atoi(argv[1]) : 0, failed = 0;
    printf("1..%d\n", only ? 1 : (int)G_N_ELEMENTS(cases));
    for (int i = 0, n = 0; i < (int)G_N_ELEMENTS(cases); i++) {
        if (only && only != i + 1)
            continue;
        hold_entry = hold_starved = reached = released = returned = FALSE;
        finalized = starved_calls = 0;
        fflush(stdout);
        gboolean ok = cases[i].run();
        printf("%sok %d - %s\n", ok ? "" : "not ", ++n, cases[i].name);
        failed += !ok;
    }
    return failed;
}
