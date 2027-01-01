// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* GstCaps strings to codec parameters. */
#include "decode-priv.h"

#include <ctype.h>
#include <libavcodec/avcodec.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* ---- GstCaps strings ---- */

static void caps_clear(struct caps *c)
{
    for (unsigned i = 0; i < c->n; i++) {
        free(c->key[i]);
        free(c->type[i]);
        free(c->value[i]);
    }
    c->n = 0;
}

/* The first structure of a caps string: "name, key=(type)value, ...". */
static void caps_parse(struct caps *c, const char *s)
{
    memset(c, 0, sizeof *c);
    size_t n = strcspn(s, ",;");
    snprintf(c->name, sizeof c->name, "%.*s", (int)n, s);
    s += n;
    while (*s == ',' && c->n < 48) {
        s++;
        while (*s == ' ')
            s++;
        const char *eq = strchr(s, '=');
        if (!eq)
            break;
        const char *k = s, *ke = eq;
        while (ke > k && ke[-1] == ' ')
            ke--;
        s = eq + 1;
        while (*s == ' ')
            s++;
        const char *t = "", *te = t;
        if (*s == '(') {
            t = s + 1;
            te = strchr(t, ')');
            if (!te)
                break;
            s = te + 1;
        }
        const char *v = s;
        int depth = 0, quoted = 0;
        for (; *s; s++) {
            if (quoted) {
                if (*s == '\\' && s[1])
                    s++;
                else if (*s == '"')
                    quoted = 0;
                continue;
            }
            if (*s == '"')
                quoted = 1;
            else if (*s == '<' || *s == '{' || *s == '[')
                depth++;
            else if (*s == '>' || *s == '}' || *s == ']')
                depth--;
            else if (!depth && (*s == ',' || *s == ';'))
                break;
        }
        const char *ve = s;
        while (ve > v && ve[-1] == ' ')
            ve--;
        if (*v == '"' && ve > v + 1 && ve[-1] == '"') {
            v++;
            ve--;
        }
        c->key[c->n] = strndup(k, (size_t)(ke - k));
        c->type[c->n] = strndup(t, (size_t)(te - t));
        c->value[c->n] = strndup(v, (size_t)(ve - v));
        c->n++;
        if (*s == ';')
            break;
    }
}

static const char *caps_get(const struct caps *c, const char *key)
{
    for (unsigned i = 0; i < c->n; i++)
        if (!strcmp(c->key[i], key))
            return c->value[i];
    return NULL;
}

static int caps_int(const struct caps *c, const char *key, int def)
{
    const char *v = caps_get(c, key);
    return v ? atoi(v) : def;
}

static int caps_is(const struct caps *c, const char *key, const char *value)
{
    const char *v = caps_get(c, key);
    return v && !strcmp(v, value);
}

/* Hex digits to bytes, skipping anything else; returns the count. */
static size_t unhex(const char *s, const char *end, uint8_t *out)
{
    size_t n = 0;
    int hi = -1;
    for (; s < end && *s; s++) {
        int d = *s >= '0' && *s <= '9'   ? *s - '0'
                : *s >= 'a' && *s <= 'f' ? *s - 'a' + 10
                : *s >= 'A' && *s <= 'F' ? *s - 'A' + 10
                                         : -1;
        if (d < 0) {
            if (*s == ',')
                hi = -1;
            continue;
        }
        if (hi < 0)
            hi = d;
        else {
            if (out)
                out[n] = (uint8_t)(hi << 4 | d);
            n++;
            hi = -1;
        }
    }
    return n;
}

static uint8_t *extradata(const uint8_t *data, size_t size, int *out_size)
{
    uint8_t *e = av_mallocz(size + AV_INPUT_BUFFER_PADDING_SIZE);
    if (e && size)
        memcpy(e, data, size);
    *out_size = (int)size;
    return e;
}

/* codec_data=(buffer)hex as extradata */
static uint8_t *caps_buffer(const struct caps *c, const char *key, int *size)
{
    const char *v = caps_get(c, key);
    *size = 0;
    if (!v)
        return NULL;
    size_t n = unhex(v, v + strlen(v), NULL);
    uint8_t *tmp = malloc(n + 1);
    unhex(v, v + strlen(v), tmp);
    uint8_t *e = extradata(tmp, n, size);
    free(tmp);
    return e;
}

/* streamheader=(buffer)< h1, h2, h3 > as Xiph extradata: each header as a 16-bit big-endian
 * length and its bytes (what avpriv_split_xiph_headers reads when it starts 0x00 0x1e). */
static uint8_t *caps_xiph(const struct caps *c, int *size)
{
    const char *v = caps_get(c, "streamheader");
    *size = 0;
    if (!v)
        return NULL;
    size_t len = strlen(v);
    uint8_t *out = malloc(len + 16), *o = out;
    const char *p = v;
    while (*p) {
        while (*p && !isxdigit((unsigned char)*p))
            p++;
        const char *e = p;
        while (*e && isxdigit((unsigned char)*e))
            e++;
        if (e == p)
            break;
        size_t n = unhex(p, e, NULL);
        o[0] = (uint8_t)(n >> 8);
        o[1] = (uint8_t)n;
        unhex(p, e, o + 2);
        o += 2 + n;
        p = e;
    }
    uint8_t *x = extradata(out, (size_t)(o - out), size);
    free(out);
    return x;
}

/* An int array field ("< 0, 1, 2 >", elements possibly "(int)0"): the count read, at most max. */
static int caps_ints(const struct caps *c, const char *key, int *out, int max)
{
    const char *v = caps_get(c, key);
    int n = 0;
    while (v && *v && n < max) {
        if (*v == '(') { /* a type name */
            while (*v && *v != ')')
                v++;
            if (*v)
                v++;
            continue;
        }
        if ((*v >= '0' && *v <= '9') || *v == '-') {
            char *end;
            out[n++] = (int)strtol(v, &end, 10);
            v = end;
        } else
            v++;
    }
    return n;
}

/* An AudioSpecificConfig (ISO 14496-3) for a raw AAC stream whose caps carry none: the object
 * type from "profile" (LC without it), the rate and the channel configuration 1 to 7 (8 channels
 * is configuration 7; 0 or any other count needs a program config element, which the caps do
 * not hold). NULL when it cannot be built. */
static uint8_t *caps_asc(const struct caps *c, int rate, int channels, int *size)
{
    static const int rates[] = {96000, 88200, 64000, 48000, 44100, 32000, 24000,
                                22050, 16000, 12000, 11025, 8000,  7350};
    const char *prof = caps_get(c, "profile");
    int aot = !prof                   ? 2
              : !strcmp(prof, "main") ? 1
              : !strcmp(prof, "ssr")  ? 3
              : !strcmp(prof, "ltp")  ? 4
                                      : 2;
    int idx = 15;
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; i++)
        if (rates[i] == rate)
            idx = (int)i;
    int config = channels == 8 ? 7 : channels;
    *size = 0;
    if (rate <= 0 || rate >= 1 << 24 || config < 1 || config > 7)
        return NULL;
    uint8_t b[8];
    unsigned long long bits = (unsigned long long)aot << 4 | (unsigned)idx;
    int n = 9;
    if (idx == 15) {
        bits = bits << 24 | (unsigned)rate;
        n += 24;
    }
    bits = bits << 4 | (unsigned)config;
    n += 4;
    bits <<= 8 * 8 - n; /* left-aligned in 64 bits */
    for (int i = 0; i < 8; i++)
        b[i] = (uint8_t)(bits >> (56 - 8 * i));
    return extradata(b, (size_t)(n + 7) / 8, size);
}

/* An OpusHead (RFC 7845) from the caps' channels, rate and channel-mapping fields, for an Opus
 * stream without codec_data: FFmpeg's decoder takes only mono or stereo without one. Families
 * 0 (mono, stereo) and 1 (Vorbis channel order, up to 8 channels, the stream and coupled counts of
 * RFC 7845's table unless the caps give them); the caps' own channel-mapping wins. NULL when the
 * caps do not describe a stream. */
static uint8_t *caps_opus_head(const struct caps *c, int rate, int channels, int *size)
{
    static const uint8_t streams[] = {0, 1, 1, 2, 2, 3, 4, 5, 5};
    static const uint8_t coupled[] = {0, 0, 1, 1, 2, 2, 2, 2, 3};
    static const uint8_t order[9][8] = {{0},
                                        {0},
                                        {0, 1},
                                        {0, 2, 1},
                                        {0, 1, 2, 3},
                                        {0, 4, 1, 2, 3},
                                        {0, 4, 1, 2, 3, 5},
                                        {0, 4, 1, 2, 3, 5, 6},
                                        {0, 6, 1, 2, 3, 4, 5, 7}};
    int family = caps_int(c, "channel-mapping-family", channels > 2 ? 1 : 0);
    *size = 0;
    if (channels < 1 || channels > 8 || rate <= 0 || family < 0 || family > 255 ||
        (family == 0 && channels > 2))
        return NULL;
    uint8_t h[19 + 2 + 8];
    memcpy(h, "OpusHead", 8);
    h[8] = 1;
    h[9] = (uint8_t)channels;
    h[10] = h[11] = 0; /* pre-skip */
    h[12] = (uint8_t)rate;
    h[13] = (uint8_t)(rate >> 8);
    h[14] = (uint8_t)(rate >> 16);
    h[15] = (uint8_t)(rate >> 24);
    h[16] = h[17] = 0; /* output gain */
    h[18] = (uint8_t)family;
    size_t n = 19;
    if (family) {
        int map[8], count = caps_ints(c, "channel-mapping", map, 8);
        h[n++] = (uint8_t)caps_int(c, "stream-count", streams[channels]);
        h[n++] = (uint8_t)caps_int(c, "coupled-count", coupled[channels]);
        for (int i = 0; i < channels; i++)
            h[n++] = count == channels ? (uint8_t)map[i] : order[channels][i];
        if (family != 1 && count != channels)
            return NULL; /* a table of one's own needs its mapping in the caps */
    }
    return extradata(h, n, size);
}

/* ---- the layout of an Opus stream, as the target's decoder picks it ---- */

/* The guest's media elements name their target's rule in the stream's caps (OPUS_LAYOUT_FIELD), and
 * where the decoder takes fewer channels than a stream names, OPUS_MAX_FIELD; which target takes
 * which rule is theirs to know (docs/research/opus-layouts.md). The "fixed table" is RFC 7845's
 * Vorbis-order table of caps_opus_head, by the channel count. The app's header is codec_data, or
 * else the buffers of streamheader joined.
 *
 * header-channels: the fixed table; the channels (byte 9) and rate (bytes 12..13, 48000 or 44100)
 * of a usable header, else the caps'.
 *
 * sink-channels: the fixed table by the caps' channels; stereo without a header.
 *
 * table: the fixed table by the caps' channels; 4 and more than 6 are refused (no sound), and a
 * first buffer starting "OpusHead" is dropped unread.
 *
 * header: a header of 19 bytes or more decides streams, coupled count and mapping, the output in
 * the fixed table's channel order; shorter or none: the fixed table.
 *
 * Without a rule: codec_data as it is, else the caps' own layout or the fixed table. Caps without
 * channels are stereo under every rule, as the decoder's default is. */
#define OPUS_LAYOUT_FIELD "beanjar-opus-layout"
#define OPUS_MAX_FIELD    "beanjar-opus-max-channels"

/* The OpusHead of the header's own layout, or NULL with *why for one the decoder rejects. */
static uint8_t *caps_opus_from_header(const uint8_t *h, int len, int *size, const char **why)
{
    int channels = h[9], family = h[18];
    int streams = 1, coupled = channels - 1;
    uint8_t map[8] = {0, 1};
    *size = 0;
    *why = "";
    if (channels < 1 || channels > 8)
        *why = "channel count";
    else if (!family) {
        if (channels > 2)
            *why = "family 0 with more than 2 channels";
    } else if (len < 21 + channels)
        *why = "cut off before its mapping ends";
    else {
        streams = h[19];
        coupled = h[20];
        memcpy(map, h + 21, (size_t)channels);
        if (streams < 1 || streams > 8)
            *why = "stream count";
        else if (coupled > streams)
            *why = "more coupled streams than streams";
        for (int i = 0; !**why && i < channels; i++)
            if (map[i] != 255 && map[i] >= streams + coupled)
                *why = "mapping entry";
    }
    if (**why)
        return NULL;
    uint8_t out[19 + 2 + 8];
    memcpy(out, h, 19);
    memcpy(out, "OpusHead", 8);
    size_t n = 19;
    if (family) {
        out[18] = 1; /* the mapping is read in Vorbis order, whatever the header calls it */
        out[n++] = (uint8_t)streams;
        out[n++] = (uint8_t)coupled;
        memcpy(out + n, map, (size_t)channels);
        n += (size_t)channels;
    }
    return extradata(out, n, size);
}

/* "6 channels, 4 streams (2 coupled), mapping 0 4 1 2 3 5, from the fixed table" */
static void opus_note(struct codec_params *p, const char *source)
{
    const uint8_t *h = p->extradata;
    int size = p->extradata_size;
    if (!h || size < 19 || size < (h[18] ? 21 + h[9] : 19))
        return;
    int channels = h[9];
    int streams = h[18] ? h[19] : 1, coupled = h[18] ? h[20] : channels - 1;
    int o = snprintf(p->note, sizeof p->note, "%d channels, %d streams (%d coupled), mapping",
                     channels, streams, coupled);
    for (int i = 0; i < channels && o > 0 && (size_t)o < sizeof p->note; i++)
        o += snprintf(p->note + o, sizeof p->note - (size_t)o, " %d", h[18] ? h[21 + i] : i);
    if (o > 0 && (size_t)o < sizeof p->note)
        snprintf(p->note + o, sizeof p->note - (size_t)o, ", from the %s", source);
}

/* An Opus stream's extradata (p->extradata: its codec_data, if any) by its caps' rule. */
static void caps_opus(const struct caps *c, struct codec_params *p)
{
    static const struct caps plain; /* no mapping fields: caps_opus_head's table alone */
    const char *rule = caps_get(c, OPUS_LAYOUT_FIELD);
    if (!rule) {
        const char *source = p->extradata ? "header" : "fixed table";
        if (caps_get(c, "channel-mapping") && !p->extradata)
            source = "caps";
        if (!p->extradata && p->channels > 0) {
            p->extradata = caps_opus_head(c, p->rate, p->channels, &p->extradata_size);
            if (!p->extradata)
                p->id = AV_CODEC_ID_NONE;
        }
        opus_note(p, source);
        return;
    }
    av_free(p->extradata);
    p->extradata = NULL;
    p->extradata_size = 0;
    int len = 0;
    uint8_t *h = caps_buffer(c, caps_get(c, "codec_data") ? "codec_data" : "streamheader", &len);
    int channels = p->channels > 0 ? p->channels : 2;
    const char *source = "fixed table";
    if (!strcmp(rule, "header") && len >= 19) {
        const char *why;
        p->extradata = caps_opus_from_header(h, len, &p->extradata_size, &why);
        if (!p->extradata) {
            p->id = AV_CODEC_ID_NONE;
            snprintf(p->note, sizeof p->note, "the header is rejected: %s", why);
        } else {
            p->channels = p->extradata[9];
            opus_note(p, "header");
        }
        av_free(h);
        return;
    }
    if (!strcmp(rule, "header-channels") && len >= 14) {
        int rate = h[12] | h[13] << 8;
        if ((rate == 48000 || rate == 44100) && h[9]) {
            channels = h[9];
            p->rate = 48000;
        }
    } else if (!strcmp(rule, "sink-channels")) {
        source = "sink";
        if (!len)
            channels = 2;
    }
    av_free(h);
    if (!strcmp(rule, "table")) {
        p->drop_head = 1;
        if (channels == 4 || channels > 6) {
            p->id = AV_CODEC_ID_NONE;
            snprintf(p->note, sizeof p->note, "the DSP has no layout for %d channels", channels);
            return;
        }
    }
    int max = caps_int(c, OPUS_MAX_FIELD, 0);
    if (max > 0 && channels > max)
        channels = max;
    p->channels = channels;
    p->extradata =
        caps_opus_head(&plain, p->rate > 0 ? p->rate : 48000, channels, &p->extradata_size);
    if (!p->extradata) {
        p->id = AV_CODEC_ID_NONE;
        snprintf(p->note, sizeof p->note, "no layout for %d channels", channels);
        return;
    }
    opus_note(p, source);
}

/* Whether a buffer starts a LOAS frame (11-bit sync 0x2b7, 13-bit length) of its own length. */
static int has_loas(const uint8_t *d, int size)
{
    return size > 3 && d[0] == 0x56 && (d[1] & 0xe0) == 0xe0 &&
           ((d[1] & 0x1f) << 8 | d[2]) == size - 3;
}

int caps_prepare(struct codec_params *p, uint8_t **data, int size, uint8_t **owned)
{
    *owned = NULL;
    if (p->drop_head) { /* the stream's first buffer alone */
        p->drop_head = 0;
        if (size >= 8 && !memcmp(*data, "OpusHead", 8))
            return 0;
    }
    if (p->loas) {
        if (size <= 0 || size > 0x1fff || has_loas(*data, size))
            return size > 0x1fff ? 0 : size;
        uint8_t *w = av_mallocz((size_t)size + 3 + AV_INPUT_BUFFER_PADDING_SIZE);
        if (!w)
            return 0;
        w[0] = 0x56;
        w[1] = (uint8_t)(0xe0 | size >> 8);
        w[2] = (uint8_t)size;
        memcpy(w + 3, *data, (size_t)size);
        *owned = *data = w;
        return size + 3;
    }
    if (p->skip) {
        if (size <= p->skip)
            return 0;
        *data += p->skip;
        size -= p->skip;
    }
    int w = p->conv_width;
    if (!w || !p->conv_shift)
        return size;
    uint8_t *d = *data;
    for (int i = 0; i + w <= size; i += w) {
        uint32_t v = 0;
        for (int k = 0; k < w; k++)
            v = v << 8 | d[i + (p->conv_be ? k : w - 1 - k)];
        v <<= p->conv_shift; /* the bits shifted out above the width are dropped */
        for (int k = 0; k < w; k++)
            d[i + (p->conv_be ? w - 1 - k : k)] = (uint8_t)(v >> (8 * k));
    }
    return size - size % w;
}

/* channel-mask=(bitmask)0x...: GStreamer's positions, which are WAVE's (and FFmpeg's) up to the
 * rear centre; its sides are bits 10 and 11 (bit 9 the second LFE, not taken). 0 for no mask, or
 * one that does not name `channels` positions. */
static uint64_t caps_channel_mask(const struct caps *c, int channels)
{
    const char *v = caps_get(c, "channel-mask");
    if (!v)
        return 0;
    const char *hex = strstr(v, "0x");
    if (!hex)
        return 0;
    uint64_t gst = strtoull(hex, NULL, 16);
    if (gst & ~0xdffull)
        return 0;
    uint64_t mask = (gst & 0x1ff) | (gst >> 10 & 3) << 9;
    int n = 0;
    for (uint64_t m = mask; m; m &= m - 1)
        n++;
    return n == channels ? mask : 0;
}

void caps_codec(const char *string, struct codec_params *p)
{
    struct caps c;
    caps_parse(&c, string);
    memset(p, 0, sizeof *p);
    p->id = AV_CODEC_ID_NONE;
    p->width = caps_int(&c, "width", 0);
    p->height = caps_int(&c, "height", 0);
    p->rate = caps_int(&c, "rate", 0);
    p->channels = caps_int(&c, "channels", 0);
    p->block_align = caps_int(&c, "block_align", 0);
    p->bit_rate = caps_int(&c, "bitrate", 0);
    p->bits = caps_int(&c, "depth", 0);
    const char *n = c.name;
    int mpeg = caps_int(&c, "mpegversion", 0);
    p->split = caps_is(&c, "alignment", "nal") ||
               (caps_get(&c, "parsed") && caps_is(&c, "parsed", "false"));
    if (!strcmp(n, "video/x-h264"))
        p->id = AV_CODEC_ID_H264;
    else if (!strcmp(n, "video/x-h265") || !strcmp(n, "video/x-hevc"))
        p->id = AV_CODEC_ID_HEVC;
    else if (!strcmp(n, "video/x-h266"))
        p->id = AV_CODEC_ID_VVC;
    else if (!strcmp(n, "video/x-cavs"))
        p->id = AV_CODEC_ID_CAVS;
    else if (!strcmp(n, "video/x-gst_ff-avs")) /* the element name of FFmpeg's "avs" codec */
        p->id = AV_CODEC_ID_AVS;
    else if (!strcmp(n, "video/x-vp6"))
        p->id = AV_CODEC_ID_VP6;
    else if (!strcmp(n, "video/x-vp6-flash"))
        p->id = AV_CODEC_ID_VP6F;
    else if (!strcmp(n, "video/vc1"))
        p->id = caps_is(&c, "format", "WMV3") ? AV_CODEC_ID_WMV3 : AV_CODEC_ID_VC1;
    else if (!strcmp(n, "video/x-vp8"))
        p->id = AV_CODEC_ID_VP8;
    else if (!strcmp(n, "video/x-vp9"))
        p->id = AV_CODEC_ID_VP9;
    else if (!strcmp(n, "video/x-av1"))
        p->id = AV_CODEC_ID_AV1;
    else if (!strcmp(n, "video/mpeg"))
        p->id = mpeg == 4   ? AV_CODEC_ID_MPEG4
                : mpeg == 1 ? AV_CODEC_ID_MPEG1VIDEO
                            : AV_CODEC_ID_MPEG2VIDEO;
    else if (!strcmp(n, "video/x-divx"))
        p->id = caps_int(&c, "divxversion", 5) == 3 ? AV_CODEC_ID_MSMPEG4V3 : AV_CODEC_ID_MPEG4;
    else if (!strcmp(n, "video/x-xvid") || !strcmp(n, "video/x-3ivx"))
        p->id = AV_CODEC_ID_MPEG4;
    else if (!strcmp(n, "video/x-h263"))
        p->id = AV_CODEC_ID_H263;
    else if (!strcmp(n, "video/x-flash-video"))
        p->id = AV_CODEC_ID_FLV1;
    else if (!strcmp(n, "image/jpeg"))
        p->id = AV_CODEC_ID_MJPEG;
    else if (!strcmp(n, "video/x-wmv")) {
        const char *f = caps_get(&c, "format");
        p->id = f && (!strcmp(f, "WVC1") || !strcmp(f, "WMVA")) ? AV_CODEC_ID_VC1
                : caps_int(&c, "wmvversion", 3) == 3            ? AV_CODEC_ID_WMV3
                : caps_int(&c, "wmvversion", 3) == 2            ? AV_CODEC_ID_WMV2
                                                                : AV_CODEC_ID_WMV1;
    } else if (!strcmp(n, "video/x-msmpeg")) {
        int v = caps_int(&c, "msmpegversion", 43);
        p->id = v == 41   ? AV_CODEC_ID_MSMPEG4V1
                : v == 42 ? AV_CODEC_ID_MSMPEG4V2
                          : AV_CODEC_ID_MSMPEG4V3;
    } else if (!strcmp(n, "video/x-pn-realvideo"))
        p->id = caps_int(&c, "rmversion", 4) == 3 ? AV_CODEC_ID_RV30 : AV_CODEC_ID_RV40;
    else if (!strcmp(n, "audio/mpeg")) {
        if (mpeg == 1) {
            int layer = caps_int(&c, "layer", 3);
            p->id = layer == 1 ? AV_CODEC_ID_MP1 : layer == 2 ? AV_CODEC_ID_MP2 : AV_CODEC_ID_MP3;
        } else if (caps_is(&c, "stream-format", "loas") || caps_is(&c, "stream-format", "latm")) {
            p->id = AV_CODEC_ID_AAC_LATM; /* plain aac fails on it ("invalid band type") */
            p->loas = caps_is(&c, "stream-format", "latm");
        } else
            p->id = AV_CODEC_ID_AAC;
    } else if (!strcmp(n, "audio/x-ac3") || !strcmp(n, "audio/ac3") ||
               !strcmp(n, "audio/x-private1-ac3"))
        p->id = AV_CODEC_ID_AC3;
    else if (!strcmp(n, "audio/x-eac3"))
        p->id = AV_CODEC_ID_EAC3;
    else if (!strncmp(n, "audio/x-dts", 11) || !strcmp(n, "audio/x-private1-dts"))
        p->id = AV_CODEC_ID_DTS;
    else if (!strcmp(n, "audio/x-vorbis"))
        p->id = AV_CODEC_ID_VORBIS;
    else if (!strcmp(n, "audio/x-opus"))
        p->id = AV_CODEC_ID_OPUS;
    else if (!strcmp(n, "audio/x-flac"))
        p->id = AV_CODEC_ID_FLAC;
    else if (!strcmp(n, "audio/x-alaw"))
        p->id = AV_CODEC_ID_PCM_ALAW;
    else if (!strcmp(n, "audio/x-mulaw"))
        p->id = AV_CODEC_ID_PCM_MULAW;
    else if (!strcmp(n, "audio/AMR"))
        p->id = AV_CODEC_ID_AMR_NB;
    else if (!strcmp(n, "audio/AMR-WB"))
        p->id = AV_CODEC_ID_AMR_WB;
    else if (!strcmp(n, "audio/x-wma")) {
        int v = caps_int(&c, "wmaversion", 2);
        p->id = v == 1   ? AV_CODEC_ID_WMAV1
                : v == 2 ? AV_CODEC_ID_WMAV2
                : v == 3 ? AV_CODEC_ID_WMAPRO
                : v == 4 ? AV_CODEC_ID_WMALOSSLESS
                         : AV_CODEC_ID_NONE;
    } else if (!strcmp(n, "audio/x-alac"))
        p->id = AV_CODEC_ID_ALAC;
    else if (!strcmp(n, "audio/x-adpcm")) {
        /* by GStreamer's "layout" (gst-libav's gstavcodecmap.c, the wav and qt demuxers); in this
         * function so that scripts/media-helper-decoders sees each id */
        static const struct {
            const char *layout;
            enum AVCodecID id;
        } adpcm[] = {
            {"quicktime", AV_CODEC_ID_ADPCM_IMA_QT},
            {"dvi", AV_CODEC_ID_ADPCM_IMA_WAV},
            {"ima", AV_CODEC_ID_ADPCM_IMA_WAV},
            {"dk3", AV_CODEC_ID_ADPCM_IMA_DK3},
            {"dk4", AV_CODEC_ID_ADPCM_IMA_DK4},
            {"oki", AV_CODEC_ID_ADPCM_IMA_OKI},
            {"westwood", AV_CODEC_ID_ADPCM_IMA_WS},
            {"smjpeg", AV_CODEC_ID_ADPCM_IMA_SMJPEG},
            {"amv", AV_CODEC_ID_ADPCM_IMA_AMV},
            {"iss", AV_CODEC_ID_ADPCM_IMA_ISS},
            {"ea-eacs", AV_CODEC_ID_ADPCM_IMA_EA_EACS},
            {"ea-sead", AV_CODEC_ID_ADPCM_IMA_EA_SEAD},
            {"microsoft", AV_CODEC_ID_ADPCM_MS},
            {"4xm", AV_CODEC_ID_ADPCM_4XM},
            {"xa", AV_CODEC_ID_ADPCM_XA},
            {"adx", AV_CODEC_ID_ADPCM_ADX},
            {"ea", AV_CODEC_ID_ADPCM_EA},
            {"ct", AV_CODEC_ID_ADPCM_CT},
            {"swf", AV_CODEC_ID_ADPCM_SWF},
            {"yamaha", AV_CODEC_ID_ADPCM_YAMAHA},
            {"sbpro2", AV_CODEC_ID_ADPCM_SBPRO_2},
            {"sbpro3", AV_CODEC_ID_ADPCM_SBPRO_3},
            {"sbpro4", AV_CODEC_ID_ADPCM_SBPRO_4},
            {"ea-r1", AV_CODEC_ID_ADPCM_EA_R1},
            {"ea-r3", AV_CODEC_ID_ADPCM_EA_R3},
            {"ea-maxis-xa", AV_CODEC_ID_ADPCM_EA_MAXIS_XA},
            {"ea-xas", AV_CODEC_ID_ADPCM_EA_XAS},
            {"thp", AV_CODEC_ID_ADPCM_THP},
            {"g726", AV_CODEC_ID_ADPCM_G726},
        };
        const char *layout = caps_get(&c, "layout");
        for (unsigned i = 0; layout && i < sizeof adpcm / sizeof *adpcm; i++)
            if (!strcmp(layout, adpcm[i].layout))
                p->id = adpcm[i].id;
        if (p->id == AV_CODEC_ID_ADPCM_IMA_WAV && !p->bits)
            p->bits = 4; /* the decoder will not open without the code size, which caps lack */
    } else if (!strcmp(n, "audio/x-pn-realaudio")) {
        int v = caps_int(&c, "raversion", 0);
        p->id = v == 1   ? AV_CODEC_ID_RA_144
                : v == 2 ? AV_CODEC_ID_RA_288
                : v == 8 ? AV_CODEC_ID_COOK
                         : AV_CODEC_ID_NONE;
    } else if (!strcmp(n, "audio/x-private-ts-lpcm")) /* Blu-ray: each buffer has its header */
        p->id = AV_CODEC_ID_PCM_BLURAY;
    else if (!strcmp(n, "audio/x-private1-lpcm")) { /* DVD: first_access (2 bytes), header, data */
        p->id = AV_CODEC_ID_PCM_DVD;
        p->skip = 2;
    } else if (!strcmp(n, "audio/x-lpcm") || !strcmp(n, "audio/x-lpcm-1") ||
               !strcmp(n, "audio/x-private-lg-lpcm")) {
        /* big-endian samples of "width" bits, as GStreamer's dvdlpcmdec reads audio/x-lpcm */
        int w = caps_int(&c, "width", caps_int(&c, "depth", 16));
        p->id = w == 16              ? AV_CODEC_ID_PCM_S16BE
                : w == 24 || w == 20 ? AV_CODEC_ID_PCM_S24BE
                : w == 32            ? AV_CODEC_ID_PCM_S32BE
                                     : AV_CODEC_ID_NONE;
    } else if (!strcmp(n, "audio/x-raw")) {
        const char *f = caps_get(&c, "format");
        static const struct {
            const char *name;
            enum AVCodecID id;
        } pcm[] = {
            {"S16LE", AV_CODEC_ID_PCM_S16LE}, {"S16BE", AV_CODEC_ID_PCM_S16BE},
            {"U8", AV_CODEC_ID_PCM_U8},       {"S8", AV_CODEC_ID_PCM_S8},
            {"S24LE", AV_CODEC_ID_PCM_S24LE}, {"S24BE", AV_CODEC_ID_PCM_S24BE},
            {"S32LE", AV_CODEC_ID_PCM_S32LE}, {"S32BE", AV_CODEC_ID_PCM_S32BE},
            {"F32LE", AV_CODEC_ID_PCM_F32LE}, {"F32BE", AV_CODEC_ID_PCM_F32BE},
            {"F64LE", AV_CODEC_ID_PCM_F64LE}, {"F64BE", AV_CODEC_ID_PCM_F64BE},
            {"U16LE", AV_CODEC_ID_PCM_U16LE}, {"U16BE", AV_CODEC_ID_PCM_U16BE},
            {"U24LE", AV_CODEC_ID_PCM_U24LE}, {"U24BE", AV_CODEC_ID_PCM_U24BE},
            {"U32LE", AV_CODEC_ID_PCM_U32LE}, {"U32BE", AV_CODEC_ID_PCM_U32BE},
        };
        /* the formats whose samples sit in the low bits of their container: shifted up to the
         * top for the decoder of the whole container (caps_prepare) */
        static const struct {
            const char *name;
            enum AVCodecID id;
            int width, be, shift;
        } padded[] = {
            {"S24_32LE", AV_CODEC_ID_PCM_S32LE, 4, 0, 8},
            {"S24_32BE", AV_CODEC_ID_PCM_S32BE, 4, 1, 8},
            {"S20LE", AV_CODEC_ID_PCM_S24LE, 3, 0, 4},
            {"S20BE", AV_CODEC_ID_PCM_S24BE, 3, 1, 4},
            {"S18LE", AV_CODEC_ID_PCM_S24LE, 3, 0, 6},
            {"S18BE", AV_CODEC_ID_PCM_S24BE, 3, 1, 6},
        };
        for (unsigned i = 0; f && i < sizeof pcm / sizeof pcm[0]; i++)
            if (!strcmp(f, pcm[i].name))
                p->id = pcm[i].id;
        for (unsigned i = 0; f && i < sizeof padded / sizeof padded[0]; i++)
            if (!strcmp(f, padded[i].name)) {
                p->id = padded[i].id;
                p->conv_width = padded[i].width;
                p->conv_be = padded[i].be;
                p->conv_shift = padded[i].shift;
            }
        if (!caps_is(&c, "layout", "interleaved") && caps_get(&c, "layout"))
            p->id = AV_CODEC_ID_NONE;
        p->channel_mask = caps_channel_mask(&c, p->channels);
    }
    if (p->id == AV_CODEC_ID_VORBIS || p->id == AV_CODEC_ID_FLAC) {
        if (p->id == AV_CODEC_ID_VORBIS)
            p->extradata = caps_xiph(&c, &p->extradata_size);
        else {
            /* GStreamer's first FLAC header is 0x7f "FLAC" 1 0 n n, then "fLaC" and STREAMINFO */
            int size;
            uint8_t *x = caps_xiph(&c, &size);
            if (x && size > 2 + 9 + 4) {
                int first = x[0] << 8 | x[1];
                if (first > 9)
                    p->extradata = extradata(x + 2 + 9, (size_t)first - 9, &p->extradata_size);
            }
            av_free(x);
        }
    } else if (caps_get(&c, "codec_data"))
        p->extradata = caps_buffer(&c, "codec_data", &p->extradata_size);
    if (p->id == AV_CODEC_ID_AAC && !p->extradata && caps_is(&c, "stream-format", "raw")) {
        p->extradata = caps_asc(&c, p->rate, p->channels, &p->extradata_size);
        if (!p->extradata) /* nothing for the decoder to start from: no decoder, cleanly */
            p->id = AV_CODEC_ID_NONE;
    } else if (p->id == AV_CODEC_ID_OPUS) {
        caps_opus(&c, p);
    } else if (p->id == AV_CODEC_ID_ALAC && p->extradata_size == 24) {
        /* the magic cookie alone: FFmpeg wants the whole 'alac' atom (size, "alac", version) */
        uint8_t atom[36] = {0, 0, 0, 36, 'a', 'l', 'a', 'c'};
        memcpy(atom + 12, p->extradata, 24);
        av_free(p->extradata);
        p->extradata = extradata(atom, sizeof atom, &p->extradata_size);
    }
    caps_clear(&c);
}

/* The codecs a software-only decoder takes (a VM's hwdec=none; docs/research/
 * media-helper-isolation.md, "The current build and a minimal one"): what broadcast, streaming
 * and common files use, and nothing else of caps_codec's table, so that a guest reaches fewer of
 * FFmpeg's decoders. Refused: WMV and VC-1, RealVideo and RealAudio, MSMPEG4, FLV, H.263, MJPEG,
 * VP6, CAVS and AVS, DTS, AMR, WMA, ALAC, ADPCM, the DVD and Blu-ray LPCM, A-law and mu-law.
 * A new codec follows the same rule: in only if broadcast, streaming or common files use it. */
int caps_software_only(enum AVCodecID id)
{
    switch (id) {
    case AV_CODEC_ID_H264:
    case AV_CODEC_ID_HEVC:
    case AV_CODEC_ID_VP8:
    case AV_CODEC_ID_VP9:
    case AV_CODEC_ID_AV1: /* through libdav1d only */
    case AV_CODEC_ID_MPEG1VIDEO:
    case AV_CODEC_ID_MPEG2VIDEO:
    case AV_CODEC_ID_MPEG4:
    case AV_CODEC_ID_AAC:
    case AV_CODEC_ID_AAC_LATM: /* broadcast */
    case AV_CODEC_ID_VVC:      /* broadcast and streaming */
    case AV_CODEC_ID_AC3:
    case AV_CODEC_ID_EAC3:
    case AV_CODEC_ID_MP1:
    case AV_CODEC_ID_MP2:
    case AV_CODEC_ID_MP3:
    case AV_CODEC_ID_OPUS:
    case AV_CODEC_ID_VORBIS:
    case AV_CODEC_ID_FLAC:
    case AV_CODEC_ID_PCM_S16LE:
    case AV_CODEC_ID_PCM_S16BE:
    case AV_CODEC_ID_PCM_U8:
    case AV_CODEC_ID_PCM_S8:
    case AV_CODEC_ID_PCM_S24LE:
    case AV_CODEC_ID_PCM_S24BE:
    case AV_CODEC_ID_PCM_S32LE:
    case AV_CODEC_ID_PCM_S32BE:
    case AV_CODEC_ID_PCM_F32LE:
    case AV_CODEC_ID_PCM_F32BE:
    case AV_CODEC_ID_PCM_F64LE:
    case AV_CODEC_ID_PCM_F64BE:
    case AV_CODEC_ID_PCM_U16LE:
    case AV_CODEC_ID_PCM_U16BE:
    case AV_CODEC_ID_PCM_U24LE:
    case AV_CODEC_ID_PCM_U24BE:
    case AV_CODEC_ID_PCM_U32LE:
    case AV_CODEC_ID_PCM_U32BE:
        return 1;
    default:
        return 0;
    }
}
