// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The bare-metal board's secure store, read from a card entry's identity/sestore.toml at each boot
 * (docs/research/boot-to-webos.md, "ROCK Pi 4A: the card"). Only in the board's initramfs
 * (rk3399_kernel); a VM's store is compiled on the host (host/core/beanjar/vm/sestore.py) and
 * loaded by sestore-load.
 *
 *   board-sestore load IDENTITY      provisions the store from IDENTITY/sestore.toml into lgemu
 *                                    (/dev/lg/beanjar-sestore), as sestore-load does with a VM's
 *                                    snapshot; prints the item count and policy, never a value
 *   board-sestore bundle IDENTITY    writes the snapshot it would load to stdout (tests, checks)
 *
 * The snapshot is the one sestore.py's bundle(*effective(IDENTITY)) makes from the same file: the
 * same checks with the same messages (sestore.toml's root keys, `missing`, `items`, item names,
 * the text/hex/file sources, nul_terminated, the known items' formats, the 256-item limit), the
 * same synthetic model key when the policy is fallback and no model item is configured, and no
 * file at all is that fallback. The keys a VM's launch adds to its sestore.toml (the second
 * screen gateway's RSA key, the DVR key: sestore.ensure_ssg, ensure_dvr_key) are not made here:
 * the card's writer makes an entry's file with them, as a fresh VM's (runtime/botw.py).
 *
 * The TOML reader takes only what a valid sestore.toml can hold: comments, tables ([items],
 * [items.NAME]), keys (bare, quoted, dotted), strings (all four forms), booleans and inline
 * tables, with TOML 1.0's rules for them as Python's tomllib applies them (duplicate keys,
 * redefined tables, inline tables closed, control characters, escapes, UTF-8). A number, date,
 * array or array of tables, which no valid sestore.toml has, is "sestore.toml: unsupported TOML";
 * any other fault is "sestore.toml: invalid TOML". */
#define _GNU_SOURCE
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../../../include/webos-sestore.h"
#include "../../../include/webos-sestore-items.h"

#define CONFIG        "sestore.toml"
#define MAX_BYTES     WEBOS_SESTORE_MAX_VALUE
#define MAX_ITEMS     WEBOS_SESTORE_MAX_ITEMS
#define MAX_CONFIG    (64u << 20)
#define DVR_KEY_BYTES 16
/* sestore.DEFAULT_MODEL: the synthetic model key of a store with no model item */
static const char DEFAULT_MODEL[] = "cJbhRLJFZD9VYKzaaWeU7v1BUOafcEreZkElG7PI3+k=";
static const char *const MODELS[] = {SESTORE_ITEM_SDP_MODEL, SESTORE_ITEM_SDP_MODEL_A,
                                     SESTORE_ITEM_SDP_MODEL_D, SESTORE_ITEM_SDP_MODEL_R,
                                     "SDP_MODEL"};

/* --- errors: a message, then out (the process ends) --- */

static void die(const char *fmt, ...) __attribute__((noreturn, format(printf, 1, 2)));
static void die(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fputs("board-sestore: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    exit(1);
}

static void *xalloc(size_t n)
{
    void *p = calloc(1, n ? n : 1);
    if (!p)
        die("out of memory");
    return p;
}

/* --- the document tree --- */

enum { T_STR, T_BOOL, T_TABLE };
struct str {
    char *p;
    size_t n;
};
struct entry;
struct value {
    int type;
    struct str s;        /* T_STR: the string's UTF-8 bytes */
    int b;               /* T_BOOL */
    struct entry *first; /* T_TABLE: its keys in the order they were made */
    struct entry **last;
    size_t count;
};
struct entry {
    struct str key;
    struct value *v;
    struct entry *next;
};

static int same(struct str a, const char *b, size_t n)
{
    return a.n == n && !memcmp(a.p, b, n);
}

static struct value *table(void)
{
    struct value *t = xalloc(sizeof *t);
    t->type = T_TABLE;
    t->last = &t->first;
    return t;
}

static struct value *find(struct value *t, struct str k)
{
    for (struct entry *e = t->first; e; e = e->next)
        if (same(e->key, k.p, k.n))
            return e->v;
    return NULL;
}

static struct value *get(struct value *t, const char *k)
{
    return find(t, (struct str){(char *)k, strlen(k)});
}

static void put(struct value *t, struct str k, struct value *v)
{
    struct entry *e = xalloc(sizeof *e);
    e->key = k;
    e->v = v;
    *t->last = e;
    t->last = &e->next;
    t->count++;
}

/* --- tomllib's Flags: which namespaces are closed (FROZEN: an inline table, recursively;
 * EXPLICIT: declared by a header, or by dotted keys of an earlier section) --- */

#define FROZEN   1u
#define EXPLICIT 2u
struct key {
    struct str *part;
    size_t n;
};
struct flag {
    struct str key;
    unsigned flags, recursive;
    struct flag *child, *next;
};
struct pending {
    struct key key;
    struct pending *next;
};

static struct flag *flag_child(struct flag *f, struct str k, int make)
{
    for (struct flag *c = f->child; c; c = c->next)
        if (same(c->key, k.p, k.n))
            return c;
    if (!make)
        return NULL;
    struct flag *c = xalloc(sizeof *c);
    c->key = k;
    c->next = f->child;
    f->child = c;
    return c;
}

static void flag_set(struct flag *root, struct key k, unsigned flag, int recursive)
{
    struct flag *f = root;
    for (size_t i = 0; i < k.n; i++)
        f = flag_child(f, k.part[i], 1);
    if (recursive)
        f->recursive |= flag;
    else
        f->flags |= flag;
}

static int flag_is(struct flag *root, struct key k, unsigned flag)
{
    if (!k.n)
        return 0;
    struct flag *f = root;
    for (size_t i = 0; i + 1 < k.n; i++) {
        if (!(f = flag_child(f, k.part[i], 0)))
            return 0;
        if (f->recursive & flag)
            return 1;
    }
    f = flag_child(f, k.part[k.n - 1], 0);
    return f && ((f->flags | f->recursive) & flag);
}

/* --- the reader: tomllib's loads() for the subset --- */

static const char *src;
static size_t len;
static jmp_buf toml_error;
static int unsupported;

static void bad(void) __attribute__((noreturn));
static void bad(void)
{
    longjmp(toml_error, 1);
}

static void unsupported_toml(void) __attribute__((noreturn));
static void unsupported_toml(void)
{
    unsupported = 1;
    longjmp(toml_error, 1);
}

static int at(size_t pos)
{
    return pos < len ? (unsigned char)src[pos] : -1;
}

static int starts(size_t pos, const char *s)
{
    size_t n = strlen(s);
    return pos + n <= len && !memcmp(src + pos, s, n);
}

static size_t skip_ws(size_t pos)
{
    while (at(pos) == ' ' || at(pos) == '\t')
        pos++;
    return pos;
}

static int ctrl(int c)
{
    return (c >= 0 && c < 0x20) || c == 0x7f;
}

/* tomllib's ILLEGAL_*_CHARS: control characters but tab (and newline in multiline strings) */
static int illegal(int c, int multiline)
{
    return ctrl(c) && c != '\t' && !(multiline && c == '\n');
}

static size_t skip_until(size_t pos, const char *expect, int multiline, int error_on_eof)
{
    const char *hit = memmem(src + pos, len - pos, expect, strlen(expect));
    size_t end = hit ? (size_t)(hit - src) : len;
    if (!hit && error_on_eof)
        bad();
    for (size_t i = pos; i < end; i++)
        if (illegal((unsigned char)src[i], multiline))
            bad();
    return end;
}

static size_t skip_comment(size_t pos)
{
    return at(pos) == '#' ? skip_until(pos + 1, "\n", 0, 0) : pos;
}

struct buf {
    char *p;
    size_t n, cap;
};

static void add(struct buf *b, const char *p, size_t n)
{
    if (!n)
        return;
    if (b->n + n > b->cap) {
        b->cap = (b->n + n) * 2 + 16;
        if (!(b->p = realloc(b->p, b->cap)))
            die("out of memory");
    }
    memcpy(b->p + b->n, p, n);
    b->n += n;
}

static void add_utf8(struct buf *b, uint32_t c)
{
    char u[4];
    size_t n;
    if (c < 0x80)
        u[0] = (char)c, n = 1;
    else if (c < 0x800)
        u[0] = (char)(0xc0 | c >> 6), u[1] = (char)(0x80 | (c & 0x3f)), n = 2;
    else if (c < 0x10000)
        u[0] = (char)(0xe0 | c >> 12), u[1] = (char)(0x80 | ((c >> 6) & 0x3f)),
        u[2] = (char)(0x80 | (c & 0x3f)), n = 3;
    else
        u[0] = (char)(0xf0 | c >> 18), u[1] = (char)(0x80 | ((c >> 12) & 0x3f)),
        u[2] = (char)(0x80 | ((c >> 6) & 0x3f)), u[3] = (char)(0x80 | (c & 0x3f)), n = 4;
    add(b, u, n);
}

static int hexval(int c)
{
    return c >= '0' && c <= '9'   ? c - '0'
           : c >= 'a' && c <= 'f' ? c - 'a' + 10
           : c >= 'A' && c <= 'F' ? c - 'A' + 10
                                  : -1;
}

static size_t escape(size_t pos, int multiline, struct buf *out)
{
    int c = at(pos + 1);
    pos += 2;
    if (multiline && (c == ' ' || c == '\t' || c == '\n')) {
        if (c != '\n') {
            pos = skip_ws(pos);
            if (at(pos) < 0)
                return pos;
            if (at(pos) != '\n')
                bad();
            pos++;
        }
        while (at(pos) == ' ' || at(pos) == '\t' || at(pos) == '\n')
            pos++;
        return pos;
    }
    if (c == 'u' || c == 'U') {
        int n = c == 'u' ? 4 : 8;
        uint32_t v = 0;
        for (int i = 0; i < n; i++) {
            int h = hexval(at(pos + i));
            if (h < 0)
                bad();
            v = v << 4 | (uint32_t)h;
        }
        if ((v > 0xd7ff && v < 0xe000) || v > 0x10ffff)
            bad();
        add_utf8(out, v);
        return pos + n;
    }
    static const char from[] = "btnfr\"\\", to[] = "\b\t\n\f\r\"\\";
    const char *e = c > 0 ? strchr(from, c) : NULL;
    if (!e)
        bad();
    add(out, &to[e - from], 1);
    return pos;
}

static size_t basic_str(size_t pos, int multiline, struct str *s)
{
    struct buf out = {0};
    size_t start = pos;
    for (;;) {
        int c = at(pos);
        if (c < 0)
            bad();
        if (c == '"') {
            if (!multiline || starts(pos, "\"\"\"")) {
                add(&out, src + start, pos - start);
                *s = (struct str){out.p ? out.p : xalloc(1), out.n};
                return pos + (multiline ? 3 : 1);
            }
            pos++;
            continue;
        }
        if (c == '\\') {
            add(&out, src + start, pos - start);
            pos = start = escape(pos, multiline, &out);
            continue;
        }
        if (illegal(c, multiline))
            bad();
        pos++;
    }
}

static size_t literal_str(size_t pos, struct str *s)
{
    size_t end = skip_until(pos + 1, "'", 0, 1);
    *s = (struct str){(char *)src + pos + 1, end - pos - 1};
    return end + 1;
}

static size_t multiline_str(size_t pos, int literal, struct str *s)
{
    pos += 3;
    if (at(pos) == '\n')
        pos++;
    if (literal) {
        size_t end = skip_until(pos, "'''", 1, 1);
        *s = (struct str){(char *)src + pos, end - pos};
        pos = end + 3;
    } else {
        pos = basic_str(pos, 1, s);
    }
    /* up to two more quotes: the string's own, before the closing three */
    int delim = literal ? '\'' : '"';
    for (int i = 0; i < 2 && at(pos) == delim; i++, pos++) {
        struct buf b = {0};
        add(&b, s->p, s->n);
        add(&b, (char[]){(char)delim}, 1);
        *s = (struct str){b.p, b.n};
    }
    return pos;
}

static int bare(int c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
           c == '_';
}

static size_t key_part(size_t pos, struct str *s)
{
    int c = at(pos);
    if (c >= 0 && bare(c)) {
        size_t start = pos;
        while (at(pos) >= 0 && bare(at(pos)))
            pos++;
        *s = (struct str){(char *)src + start, pos - start};
        return pos;
    }
    if (c == '\'')
        return literal_str(pos, s);
    if (c == '"')
        return basic_str(pos + 1, 0, s);
    bad();
}

static void key_add(struct key *k, struct str s)
{
    struct str *p = xalloc((k->n + 1) * sizeof *p);
    if (k->n)
        memcpy(p, k->part, k->n * sizeof *p);
    p[k->n++] = s;
    k->part = p;
}

static struct key key_join(struct key a, struct key b, size_t bn)
{
    struct key k = {0};
    for (size_t i = 0; i < a.n; i++)
        key_add(&k, a.part[i]);
    for (size_t i = 0; i < bn; i++)
        key_add(&k, b.part[i]);
    return k;
}

static size_t parse_key(size_t pos, struct key *k)
{
    struct str s;
    *k = (struct key){0};
    pos = key_part(pos, &s);
    key_add(k, s);
    pos = skip_ws(pos);
    while (at(pos) == '.') {
        pos = skip_ws(pos + 1);
        pos = key_part(pos, &s);
        key_add(k, s);
        pos = skip_ws(pos);
    }
    return pos;
}

/* tomllib's NestedDict.get_or_create_nest: the tables along k, made where missing */
static struct value *nest(struct value *t, struct key k, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        struct value *v = find(t, k.part[i]);
        if (!v)
            put(t, k.part[i], v = table());
        if (v->type != T_TABLE)
            bad();
        t = v;
    }
    return t;
}

static size_t parse_value(size_t pos, struct value **out);

static size_t key_value(size_t pos, struct key *k, struct value **v)
{
    pos = parse_key(pos, k);
    if (at(pos) != '=')
        bad();
    return parse_value(skip_ws(pos + 1), v);
}

static size_t inline_table(size_t pos, struct value **out)
{
    struct value *t = table();
    struct flag flags = {0};
    *out = t;
    pos = skip_ws(pos + 1);
    if (at(pos) == '}')
        return pos + 1;
    for (;;) {
        struct key k;
        struct value *v;
        pos = key_value(pos, &k, &v);
        if (flag_is(&flags, k, FROZEN))
            bad();
        struct value *n = nest(t, k, k.n - 1);
        if (find(n, k.part[k.n - 1]))
            bad();
        put(n, k.part[k.n - 1], v);
        pos = skip_ws(pos);
        if (at(pos) == '}')
            return pos + 1;
        if (at(pos) != ',')
            bad();
        if (v->type == T_TABLE)
            flag_set(&flags, k, FROZEN, 1);
        pos = skip_ws(pos + 1);
    }
}

static size_t parse_value(size_t pos, struct value **out)
{
    int c = at(pos);
    struct value *v;
    if (c == '"' || c == '\'') {
        v = xalloc(sizeof *v);
        v->type = T_STR;
        *out = v;
        if (starts(pos, c == '"' ? "\"\"\"" : "'''"))
            return multiline_str(pos, c == '\'', &v->s);
        return c == '"' ? basic_str(pos + 1, 0, &v->s) : literal_str(pos, &v->s);
    }
    if (starts(pos, "true") || starts(pos, "false")) {
        v = xalloc(sizeof *v);
        v->type = T_BOOL;
        v->b = c == 't';
        *out = v;
        return pos + (v->b ? 4 : 5);
    }
    if (c == '{')
        return inline_table(pos, out);
    /* tomllib's other values: arrays, dates and times, numbers, inf and nan */
    if (c == '[' || (c >= '0' && c <= '9') || c == '+' || c == '-' || starts(pos, "inf") ||
        starts(pos, "nan"))
        unsupported_toml();
    bad();
}

static int utf8_valid(const unsigned char *p, size_t n)
{
    for (size_t i = 0; i < n;) {
        unsigned c = p[i], need, lo = 0x80, hi = 0xbf;
        if (c < 0x80) {
            i++;
            continue;
        }
        if (c >= 0xc2 && c <= 0xdf)
            need = 1;
        else if (c >= 0xe0 && c <= 0xef)
            need = 2, lo = c == 0xe0 ? 0xa0 : 0x80, hi = c == 0xed ? 0x9f : 0xbf;
        else if (c >= 0xf0 && c <= 0xf4)
            need = 3, lo = c == 0xf0 ? 0x90 : 0x80, hi = c == 0xf4 ? 0x8f : 0xbf;
        else
            return 0;
        if (i + need >= n)
            return 0;
        if (p[i + 1] < lo || p[i + 1] > hi)
            return 0;
        for (unsigned j = 2; j <= need; j++)
            if (p[i + j] < 0x80 || p[i + j] > 0xbf)
                return 0;
        i += need + 1;
    }
    return 1;
}

/* the document's root table; a fault ends the process with "invalid/unsupported TOML" */
static struct value *parse(char *text, size_t n)
{
    if (!utf8_valid((unsigned char *)text, n))
        die(CONFIG ": invalid TOML");
    size_t w = 0; /* "\r\n" is "\n", as tomllib reads it */
    for (size_t r = 0; r < n; r++)
        if (!(text[r] == '\r' && r + 1 < n && text[r + 1] == '\n'))
            text[w++] = text[r];
    src = text, len = w;
    struct value *root = table();
    struct flag flags = {0};
    struct pending *pending = NULL;
    struct key header = {0};
    if (setjmp(toml_error))
        die(CONFIG ": %s TOML", unsupported ? "unsupported" : "invalid");
    size_t pos = 0;
    for (;;) {
        pos = skip_ws(pos);
        int c = at(pos);
        if (c < 0)
            break;
        if (c == '\n') {
            pos++;
            continue;
        }
        if (bare(c) || c == '"' || c == '\'') {
            struct key k;
            struct value *v;
            pos = key_value(pos, &k, &v);
            for (size_t i = 1; i < k.n; i++) {
                struct key cont = key_join(header, k, i);
                if (flag_is(&flags, cont, EXPLICIT))
                    bad();
                struct pending *p = xalloc(sizeof *p);
                *p = (struct pending){cont, pending};
                pending = p;
            }
            struct key parent = key_join(header, k, k.n - 1);
            if (flag_is(&flags, parent, FROZEN))
                bad();
            struct value *t = nest(root, parent, parent.n);
            if (find(t, k.part[k.n - 1]))
                bad();
            if (v->type == T_TABLE)
                flag_set(&flags, key_join(header, k, k.n), FROZEN, 1);
            put(t, k.part[k.n - 1], v);
            pos = skip_ws(pos);
        } else if (c == '[') {
            for (; pending; pending = pending->next)
                flag_set(&flags, pending->key, EXPLICIT, 0);
            if (at(pos + 1) == '[')
                unsupported_toml(); /* an array of tables */
            pos = parse_key(skip_ws(pos + 1), &header);
            if (flag_is(&flags, header, EXPLICIT) || flag_is(&flags, header, FROZEN))
                bad();
            flag_set(&flags, header, EXPLICIT, 0);
            nest(root, header, header.n);
            if (at(pos) != ']')
                bad();
            pos = skip_ws(pos + 1);
        } else if (c != '#') {
            bad();
        }
        pos = skip_comment(pos);
        if (at(pos) < 0)
            break;
        if (at(pos) != '\n')
            bad();
        pos++;
    }
    return root;
}

/* --- sestore.py: the document, its items, the snapshot --- */

struct item {
    const char *name;
    unsigned char *value;
    size_t n;
};
static const char *identity;
static struct item items[MAX_ITEMS + 2];
static size_t nitems;
static char *document;
static size_t document_bytes;

/* sestore._private_read: a regular file of owner-only mode, at most limit bytes; NULL with errno
 * set, or with *why the message */
static unsigned char *private_read(const char *path, size_t limit, size_t *n, const char **why)
{
    *why = NULL;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    struct stat st;
    if (fd < 0)
        return NULL;
    if (fstat(fd, &st)) {
        int e = errno;
        close(fd);
        errno = e;
        return NULL;
    }
    if (S_ISDIR(st.st_mode)) { /* Python's fdopen refuses a directory before its check */
        close(fd);
        errno = EISDIR;
        return NULL;
    }
    if (!S_ISREG(st.st_mode) || (st.st_mode & 077)) {
        close(fd);
        *why = "expected a regular file with owner-only permissions";
        return NULL;
    }
    /* sized by the file, not by the limit (64 MiB for the config); grown if the file grows */
    size_t size = (size_t)st.st_size < limit ? (size_t)st.st_size + 1 : limit + 1;
    unsigned char *data = xalloc(size);
    size_t done = 0;
    while (done < limit + 1) {
        if (done == size) {
            unsigned char *all = xalloc(limit + 1);
            memcpy(all, data, done);
            explicit_bzero(data, done);
            free(data);
            data = all;
            size = limit + 1;
        }
        ssize_t r = read(fd, data + done, size - done);
        if (r < 0 && errno == EINTR)
            continue;
        if (r < 0) {
            int e = errno;
            close(fd);
            free(data);
            errno = e;
            return NULL;
        }
        if (!r)
            break;
        done += (size_t)r;
    }
    close(fd);
    if (done > limit) {
        explicit_bzero(data, done);
        free(data);
        *why = "file is too large";
        return NULL;
    }
    *n = done;
    return data;
}

static int name_ok(struct str s)
{
    if (!s.n || s.n > WEBOS_SESTORE_MAX_NAME)
        return 0;
    for (size_t i = 0; i < s.n; i++) {
        int c = (unsigned char)s.p[i];
        int alnum = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
        if (!alnum && (!i || (c != '_' && c != '-')))
            return 0;
    }
    return 1;
}

static int is_model(const char *name)
{
    for (size_t i = 0; i < sizeof MODELS / sizeof *MODELS; i++)
        if (!strcmp(name, MODELS[i]))
            return 1;
    return 0;
}

static int b64(int c)
{
    return (c >= 'A' && c <= 'Z')   ? c - 'A'
           : (c >= 'a' && c <= 'z') ? c - 'a' + 26
           : (c >= '0' && c <= '9') ? c - '0' + 52
           : c == '+'               ? 62
           : c == '/'               ? 63
                                    : -1;
}

/* sestore.validate_item; NULL when the value fits its item */
static const char *validate_item(const char *name, const unsigned char *v, size_t n)
{
    if (is_model(name)) {
        /* 44 canonical base64 characters of 32 bytes: 43 of the alphabet, the last of them with
         * its low two bits clear, then one '=' */
        int ok = n == 44 && v[43] == '=';
        for (size_t i = 0; ok && i < 43; i++)
            ok = b64(v[i]) >= 0;
        if (!ok || (b64(v[42]) & 3))
            return "expected 44 canonical base64 characters for a 32-byte model key";
    } else if (!strcmp(name, SESTORE_ITEM_SSG)) {
        if (!n || n > 1999 || memchr(v, 0, n))
            return "expected nonempty PEM text, at most 1999 bytes, without NUL";
    } else if (!strcmp(name, SESTORE_ITEM_DVR_KEY)) {
        if (n != DVR_KEY_BYTES)
            return "expected 16 bytes";
    } else if (!strcmp(name, SESTORE_ITEM_YOUTUBE)) {
        int ok = n && (v[n - 1] == 0 || v[n - 1] == '\n') && n <= 100;
        const unsigned char *semi = ok ? memchr(v, ';', n - 1) : NULL;
        ok = ok && semi && semi > v && semi < v + n - 2;
        for (size_t i = 0; ok && i + 1 < n; i++)
            ok = v[i] >= 0x21 && v[i] <= 0x7e;
        if (!ok)
            return "expected nonempty printable <part1>;<part2> followed by one NUL or LF, at "
                   "most 100 bytes";
    }
    return NULL;
}

static int hex_space(int c)
{
    return c == ' ' || (c >= '\t' && c <= '\r');
}

/* bytes.fromhex: pairs of hex digits, ASCII whitespace between them; -1 if not */
static long fromhex(struct str s, unsigned char *out)
{
    size_t n = 0;
    for (size_t i = 0; i < s.n;) {
        if (hex_space((unsigned char)s.p[i])) {
            i++;
            continue;
        }
        int hi = hexval((unsigned char)s.p[i]);
        int lo = i + 1 < s.n ? hexval((unsigned char)s.p[i + 1]) : -1;
        if (hi < 0 || lo < 0)
            return -1;
        if (n < MAX_BYTES + 1)
            out[n] = (unsigned char)(hi << 4 | lo);
        n++;
        i += 2;
    }
    return (long)n;
}

/* the path of a file source: pathlib's IDENTITY / PATH (an absolute PATH as it is), without empty
 * and "." components, as pathlib leaves them out */
static char *source_path(struct str s)
{
    struct buf b = {0};
    if (s.p[0] == '/')
        add(&b, "/", 1);
    else
        add(&b, identity, strlen(identity));
    for (size_t i = 0; i < s.n;) {
        size_t j = i;
        while (j < s.n && s.p[j] != '/')
            j++;
        if (j > i && !(j - i == 1 && s.p[i] == '.')) {
            if (b.n && b.p[b.n - 1] != '/')
                add(&b, "/", 1);
            add(&b, s.p + i, j - i);
        }
        i = j + 1;
    }
    add(&b, "", 1);
    return b.p;
}

static void item_error(const char *name, const char *why) __attribute__((noreturn));
static void item_error(const char *name, const char *why)
{
    die(CONFIG " item %s: %s", name, why);
}

static const char *const ITEM_KEYS[] = {"text", "hex", "file", "nul_terminated"};

static void load_item(struct entry *e)
{
    if (!name_ok(e->key))
        die(CONFIG ": invalid item name");
    char *name = strndup(e->key.p, e->key.n);
    struct value *t = e->v;
    if (t->type != T_TABLE)
        item_error(name, "unknown item property or non-table value");
    for (struct entry *f = t->first; f; f = f->next) {
        size_t k = 0;
        while (k < 4 && !same(f->key, ITEM_KEYS[k], strlen(ITEM_KEYS[k])))
            k++;
        if (k == 4)
            item_error(name, "unknown item property or non-table value");
    }
    const char *source = NULL;
    int sources = 0;
    for (size_t k = 0; k < 3; k++)
        if (get(t, ITEM_KEYS[k]))
            source = ITEM_KEYS[k], sources++;
    if (sources != 1)
        item_error(name, "expected exactly one of text, hex or file");
    struct value *v = get(t, source), *term = get(t, "nul_terminated");
    if (v->type != T_STR)
        item_error(name, "source must be a string");
    if (term && term->type != T_BOOL)
        item_error(name, "nul_terminated must be a boolean");
    unsigned char *value;
    size_t n;
    if (!strcmp(source, "text")) {
        value = xalloc(v->s.n + 1);
        memcpy(value, v->s.p, n = v->s.n);
    } else if (!strcmp(source, "hex")) {
        value = xalloc(MAX_BYTES + 2);
        long r = fromhex(v->s, value);
        if (r < 0)
            item_error(name, "invalid source encoding");
        if (r > MAX_BYTES) /* nul_terminated only adds to it */
            item_error(name, "item exceeds 65536 bytes");
        n = (size_t)r;
    } else {
        if (!v->s.n)
            item_error(name, "file path is empty");
        if (memchr(v->s.p, 0, v->s.n)) /* os.open's ValueError */
            item_error(name, "invalid source encoding");
        const char *why;
        char *path = source_path(v->s);
        unsigned char *data = private_read(path, MAX_BYTES, &n, &why);
        if (!data)
            item_error(name, why ? why : strerror(errno));
        value = xalloc(n + 2);
        memcpy(value, data, n);
        explicit_bzero(data, n);
        free(data);
    }
    if (term && term->b)
        value[n++] = 0;
    if (n > MAX_BYTES)
        item_error(name, "item exceeds 65536 bytes");
    const char *why = validate_item(name, value, n);
    if (why)
        item_error(name, why);
    items[nitems++] = (struct item){name, value, n};
}

/* sestore.effective(IDENTITY): the policy (1 fallback, 0 error) */
static unsigned load(int *from_file)
{
    char *path = source_path((struct str){CONFIG, strlen(CONFIG)});
    struct stat st;
    unsigned fallback = 1;
    *from_file = !lstat(path, &st);
    if (*from_file) {
        const char *why;
        unsigned char *data = private_read(path, MAX_CONFIG, &document_bytes, &why);
        if (!data)
            die(CONFIG ": %s", why ? why : strerror(errno));
        document = (char *)data;
        struct value *root = parse(document, document_bytes);
        for (struct entry *e = root->first; e; e = e->next)
            if (!same(e->key, "missing", 7) && !same(e->key, "items", 5))
                die(CONFIG ": unknown root property");
        struct value *missing = get(root, "missing"), *list = get(root, "items");
        if (missing && !(missing->type == T_STR &&
                         (same(missing->s, "fallback", 8) || same(missing->s, "error", 5))))
            die(CONFIG ": missing must be \"fallback\" or \"error\"");
        fallback = !missing || same(missing->s, "fallback", 8);
        if (list && list->type != T_TABLE)
            die(CONFIG ": items must be a table");
        if (list && list->count > MAX_ITEMS)
            die(CONFIG ": more than 256 items");
        for (struct entry *e = list ? list->first : NULL; e; e = e->next)
            load_item(e);
    }
    int model = 0;
    for (size_t i = 0; i < nitems; i++)
        model |= is_model(items[i].name);
    if (fallback && !model)
        items[nitems++] = (struct item){SESTORE_ITEM_SDP_MODEL, (unsigned char *)DEFAULT_MODEL,
                                        sizeof DEFAULT_MODEL - 1};
    return fallback;
}

static int by_name(const void *a, const void *b)
{
    return strcmp(((const struct item *)a)->name, ((const struct item *)b)->name);
}

/* sestore.bundle: the little-endian snapshot (include/webos-sestore.h), items by name */
static unsigned char *bundle(unsigned fallback, size_t *n)
{
    if (nitems > MAX_ITEMS)
        die("invalid policy or more than 256 items");
    qsort(items, nitems, sizeof *items, by_name);
    size_t size = sizeof(struct webos_sestore_header);
    for (size_t i = 0; i < nitems; i++)
        size += sizeof(struct webos_sestore_record) + items[i].n;
    unsigned char *out = xalloc(size), *p = out;
    struct webos_sestore_header h = {htole32(fallback), htole32((uint32_t)nitems)};
    memcpy(p, &h, sizeof h);
    p += sizeof h;
    for (size_t i = 0; i < nitems; i++) {
        struct webos_sestore_record r = {.bytes = htole32((uint32_t)items[i].n)};
        memcpy(r.id, items[i].name, strlen(items[i].name));
        memcpy(p, &r, sizeof r);
        p += sizeof r;
        memcpy(p, items[i].value, items[i].n);
        p += items[i].n;
    }
    *n = size;
    return out;
}

int main(int argc, char **argv)
{
    if (argc != 3 || (strcmp(argv[1], "load") && strcmp(argv[1], "bundle"))) {
        fprintf(stderr, "usage: board-sestore load|bundle IDENTITY\n");
        return 2;
    }
    identity = argv[2];
    int from_file;
    unsigned fallback = load(&from_file);
    size_t n;
    unsigned char *data = bundle(fallback, &n);
    if (document)
        explicit_bzero(document, document_bytes);
    if (!strcmp(argv[1], "bundle")) {
        int ok = fwrite(data, 1, n, stdout) == n && !fflush(stdout);
        explicit_bzero(data, n);
        if (!ok)
            die("cannot write the snapshot: %s", strerror(errno));
        return 0;
    }
    int fd = open(WEBOS_SESTORE_DEVICE, O_RDONLY | O_CLOEXEC);
    struct webos_sestore_load request = {.data = (uintptr_t)data, .bytes = (unsigned int)n};
    int failed = fd < 0 || ioctl(fd, WEBOS_SESTORE_LOAD, &request);
    int e = errno;
    explicit_bzero(data, n);
    if (failed)
        die("provisioning failed: %s", strerror(e));
    printf("%s, %zu item(s), missing = \"%s\"\n",
           from_file ? CONFIG : "no " CONFIG ", the fallback", nitems,
           fallback ? "fallback" : "error");
    return 0;
}
