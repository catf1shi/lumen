/* mods/sd_loader/s5m2_kv.h -- Freestanding SD card A/B ping-pong KV store.
 *
 * Strictly FAT32 8.3 paths on SD slot 1:
 *   \LUMIX\UD_A.BIN   (Slot 1)
 *   \LUMIX\UD_B.BIN   (Slot 2)
 *
 * Guarantees:
 *   - Namespaced by normalized lowercase plugin stem (e.g. "lite60")
 *   - Ping-pong write to inactive slot with monotonic generation + IEEE CRC32
 *   - Full structural boundary walk on decode (no unaligned accesses, no malloc)
 *   - Strategy A double-slot atomic scrub when pruning disabled plugins
 */
#ifndef S5M2_KV_H
#define S5M2_KV_H

#include "lmod_check.h"

#define S5M2_KV_MAGIC       0x564B3553u /* "S5KV" */
#define S5M2_KV_VERSION     1u
#define S5M2_KV_HDR_BYTES   24u
#define S5M2_KV_MOD_BYTES   8u
#define S5M2_KV_REC_BYTES   4u
#define S5M2_KV_CRC_BYTES   4u

#define S5M2_KV_MAX_MODS    16u
#define S5M2_KV_MAX_ENTRIES 128u
#define S5M2_KV_NAME_MAX    16u
#define S5M2_KV_KEY_MAX     24u
#define S5M2_KV_TYPE_U32    1u
#define S5M2_KV_WIRE_MAX    8192u

#define S5M2_KV_OK          0
#define S5M2_KV_ERR_INVAL   (-1)
#define S5M2_KV_ERR_NOTFOUND (-2)
#define S5M2_KV_ERR_FULL    (-3)
#define S5M2_KV_ERR_IO      (-4)

typedef int (*s5m2_kv_read_fn)(const char *path, void *dst, u32 max_len, u32 *out_len);
typedef int (*s5m2_kv_write_fn)(const char *path, const void *src, u32 len);

struct s5m2_kv_mod {
    u8 used;
    u8 flags;
    u16 entry_count;
    char name[S5M2_KV_NAME_MAX];
};

struct s5m2_kv_entry {
    u8 used;
    u8 mod_idx;
    u8 val_type;
    u8 key_len;
    u32 val_u32;
    char key[S5M2_KV_KEY_MAX];
};

struct s5m2_kv_store {
    u8 initialized;
    u8 active_slot;   /* 0=none, 1=A, 2=B */
    u8 dirty;
    u8 reserved;
    u32 generation;
    u32 load_ok_slots; /* bit0=A, bit1=B */
    u32 flush_count;
    u32 pruned_mods;
    u32 mod_count;
    u32 entry_count;
    s5m2_kv_read_fn read_fn;
    s5m2_kv_write_fn write_fn;
    u8 *wire;
    u32 wire_cap;
    struct s5m2_kv_mod mods[S5M2_KV_MAX_MODS];
    struct s5m2_kv_entry entries[S5M2_KV_MAX_ENTRIES];
};

static const char *const S5M2_KV_SLOT_PATHS[2] = {
    "\\LUMIX\\UD_A.BIN",
    "\\LUMIX\\UD_B.BIN",
};

static void kv_zero(void *dst, u32 n)
{
    volatile u8 *p = (volatile u8 *)dst;
    u32 i;
    for (i = 0u; i < n; i++)
        p[i] = 0u;
}

static void kv_wr16(u8 *p, u16 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
}

static void kv_wr32(u8 *p, u32 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
    p[2] = (u8)((v >> 16) & 0xFFu);
    p[3] = (u8)((v >> 24) & 0xFFu);
}

static u32 kv_strlen(const char *s)
{
    u32 n = 0u;
    if (!s)
        return 0u;
    while (s[n] != '\0')
        n++;
    return n;
}

static int kv_streq(const char *a, const char *b)
{
    if (!a || !b)
        return 0;
    while (*a != '\0' && *b != '\0') {
        if (*a != *b)
            return 0;
        a++;
        b++;
    }
    return (*a == '\0' && *b == '\0');
}

static void kv_normalize_name(const char *raw, char *out, u32 cap)
{
    u32 n = 0u;
    if (!out || cap == 0u)
        return;
    out[0] = '\0';
    if (!raw)
        return;
    while (raw[n] != '\0' && n + 1u < cap) {
        char c = raw[n];
        if (c >= 'A' && c <= 'Z')
            c = (char)(c + 32);
        out[n++] = c;
    }
    out[n] = '\0';
    if (n > 4u && out[n - 4u] == '.' && out[n - 3u] == 'l' &&
        out[n - 2u] == 'm' && out[n - 1u] == 'd') {
        out[n - 4u] = '\0';
    } else if (n > 5u && out[n - 5u] == '.' && out[n - 4u] == 'l' &&
               out[n - 3u] == 'm' && out[n - 2u] == 'o' && out[n - 1u] == 'd') {
        out[n - 5u] = '\0';
    }
}

static void kv_reset_ram(struct s5m2_kv_store *kv)
{
    kv_zero(kv->mods, (u32)sizeof(kv->mods));
    kv_zero(kv->entries, (u32)sizeof(kv->entries));
    kv->mod_count = 0u;
    kv->entry_count = 0u;
}

static int kv_find_or_create_mod(struct s5m2_kv_store *kv, const char *norm_name)
{
    u32 i;
    int free_idx = -1;
    if (!norm_name || norm_name[0] == '\0')
        return -1;
    for (i = 0u; i < S5M2_KV_MAX_MODS; i++) {
        if (kv->mods[i].used) {
            if (kv_streq(kv->mods[i].name, norm_name))
                return (int)i;
        } else if (free_idx < 0) {
            free_idx = (int)i;
        }
    }
    if (free_idx < 0)
        return -1;
    kv->mods[free_idx].used = 1u;
    kv->mods[free_idx].flags = 0u;
    kv->mods[free_idx].entry_count = 0u;
    for (i = 0u; i + 1u < S5M2_KV_NAME_MAX && norm_name[i] != '\0'; i++)
        kv->mods[free_idx].name[i] = norm_name[i];
    kv->mods[free_idx].name[i] = '\0';
    kv->mod_count++;
    return free_idx;
}

static int kv_put_internal(struct s5m2_kv_store *kv, int mod_idx, const char *key,
                           u32 val, int mark_dirty)
{
    u32 i, klen;
    int free_idx = -1;
    if (mod_idx < 0 || (u32)mod_idx >= S5M2_KV_MAX_MODS || !kv->mods[mod_idx].used || !key)
        return S5M2_KV_ERR_INVAL;
    klen = kv_strlen(key);
    if (klen == 0u || klen >= S5M2_KV_KEY_MAX)
        return S5M2_KV_ERR_INVAL;

    for (i = 0u; i < S5M2_KV_MAX_ENTRIES; i++) {
        if (kv->entries[i].used) {
            if (kv->entries[i].mod_idx == (u8)mod_idx && kv_streq(kv->entries[i].key, key)) {
                kv->entries[i].val_u32 = val;
                if (mark_dirty)
                    kv->dirty = 1u;
                return S5M2_KV_OK;
            }
        } else if (free_idx < 0) {
            free_idx = (int)i;
        }
    }
    if (free_idx < 0)
        return S5M2_KV_ERR_FULL;

    kv->entries[free_idx].used = 1u;
    kv->entries[free_idx].mod_idx = (u8)mod_idx;
    kv->entries[free_idx].val_type = S5M2_KV_TYPE_U32;
    kv->entries[free_idx].key_len = (u8)klen;
    kv->entries[free_idx].val_u32 = val;
    for (i = 0u; i < klen; i++)
        kv->entries[free_idx].key[i] = key[i];
    kv->entries[free_idx].key[klen] = '\0';
    kv->mods[mod_idx].entry_count++;
    kv->entry_count++;
    if (mark_dirty)
        kv->dirty = 1u;
    return S5M2_KV_OK;
}

static int kv_validate_wire(const u8 *buf, u32 len, u32 *out_gen)
{
    u32 gen, body_bytes, body_end, off, seen_entries = 0u, m, r;
    u16 mod_cnt, ent_cnt;

    if (len < S5M2_KV_HDR_BYTES + S5M2_KV_CRC_BYTES)
        return 0;
    if (lmod_read_le32(buf) != S5M2_KV_MAGIC)
        return 0;
    if (lmod_read_le16(buf + 0x04u) != S5M2_KV_VERSION)
        return 0;
    gen = lmod_read_le32(buf + 0x08u);
    mod_cnt = lmod_read_le16(buf + 0x0Cu);
    ent_cnt = lmod_read_le16(buf + 0x0Eu);
    body_bytes = lmod_read_le32(buf + 0x10u);

    if (mod_cnt > S5M2_KV_MAX_MODS || ent_cnt > S5M2_KV_MAX_ENTRIES)
        return 0;
    if (body_bytes > len - S5M2_KV_HDR_BYTES - S5M2_KV_CRC_BYTES)
        return 0;
    if (S5M2_KV_HDR_BYTES + body_bytes + S5M2_KV_CRC_BYTES != len)
        return 0;

    body_end = S5M2_KV_HDR_BYTES + body_bytes;
    if (lmod_crc32(buf, body_end) != lmod_read_le32(buf + body_end))
        return 0;

    off = S5M2_KV_HDR_BYTES;
    for (m = 0u; m < mod_cnt; m++) {
        u8 nlen;
        u16 kv_cnt;
        u32 sec_bytes, sec_end;
        if (off + S5M2_KV_MOD_BYTES > body_end)
            return 0;
        nlen = buf[off + 0u];
        kv_cnt = lmod_read_le16(buf + off + 2u);
        sec_bytes = lmod_read_le32(buf + off + 4u);
        off += S5M2_KV_MOD_BYTES;
        if (nlen == 0u || nlen >= S5M2_KV_NAME_MAX || off + nlen > body_end)
            return 0;
        off += nlen;
        if (sec_bytes > body_end - off)
            return 0;
        sec_end = off + sec_bytes;
        for (r = 0u; r < kv_cnt; r++) {
            u8 klen, vtype;
            u16 vlen;
            if (off + S5M2_KV_REC_BYTES > sec_end)
                return 0;
            klen = buf[off + 0u];
            vtype = buf[off + 1u];
            vlen = lmod_read_le16(buf + off + 2u);
            off += S5M2_KV_REC_BYTES;
            if (klen == 0u || klen >= S5M2_KV_KEY_MAX || vtype != S5M2_KV_TYPE_U32 || vlen != 4u)
                return 0;
            if ((u32)klen + (u32)vlen > sec_end - off)
                return 0;
            off += (u32)klen + (u32)vlen;
            seen_entries++;
        }
        if (off != sec_end)
            return 0;
    }
    if (off != body_end || seen_entries != ent_cnt)
        return 0;
    if (out_gen)
        *out_gen = gen;
    return 1;
}

static int kv_decode_wire(struct s5m2_kv_store *kv, const u8 *buf, u32 len)
{
    u32 gen = 0u, off, m, r;
    u16 mod_cnt;

    if (!kv_validate_wire(buf, len, &gen))
        return -1;
    kv_reset_ram(kv);
    mod_cnt = lmod_read_le16(buf + 0x0Cu);
    off = S5M2_KV_HDR_BYTES;

    for (m = 0u; m < mod_cnt; m++) {
        char mname[S5M2_KV_NAME_MAX];
        u8 nlen = buf[off + 0u];
        u16 kv_cnt = lmod_read_le16(buf + off + 2u);
        u32 i;
        int midx;
        off += S5M2_KV_MOD_BYTES;
        for (i = 0u; i < nlen; i++)
            mname[i] = (char)buf[off + i];
        mname[nlen] = '\0';
        off += nlen;
        midx = kv_find_or_create_mod(kv, mname);
        for (r = 0u; r < kv_cnt; r++) {
            char key[S5M2_KV_KEY_MAX];
            u8 klen = buf[off + 0u];
            u16 vlen = lmod_read_le16(buf + off + 2u);
            u32 val;
            off += S5M2_KV_REC_BYTES;
            for (i = 0u; i < klen; i++)
                key[i] = (char)buf[off + i];
            key[klen] = '\0';
            off += klen;
            val = lmod_read_le32(buf + off);
            off += vlen;
            if (midx >= 0)
                (void)kv_put_internal(kv, midx, key, val, 0);
        }
    }
    kv->generation = gen;
    kv->dirty = 0u;
    return 0;
}

static int kv_encode_wire(struct s5m2_kv_store *kv, u32 next_gen, u32 *out_len)
{
    u32 off = S5M2_KV_HDR_BYTES, m, e, body_bytes, crc;
    u16 mod_cnt = 0u, ent_cnt = 0u;

    for (m = 0u; m < S5M2_KV_MAX_MODS; m++) {
        u32 nlen, mod_hdr_off, sec_start, sec_bytes, i;
        u16 m_cnt = 0u;
        if (!kv->mods[m].used || kv->mods[m].entry_count == 0u)
            continue;
        nlen = kv_strlen(kv->mods[m].name);
        if (nlen == 0u || nlen >= S5M2_KV_NAME_MAX)
            continue;
        if (off + S5M2_KV_MOD_BYTES + nlen + S5M2_KV_CRC_BYTES > kv->wire_cap)
            return S5M2_KV_ERR_FULL;
        mod_hdr_off = off;
        off += S5M2_KV_MOD_BYTES;
        for (i = 0u; i < nlen; i++)
            kv->wire[off++] = (u8)kv->mods[m].name[i];
        sec_start = off;
        for (e = 0u; e < S5M2_KV_MAX_ENTRIES; e++) {
            u32 klen;
            if (!kv->entries[e].used || kv->entries[e].mod_idx != (u8)m)
                continue;
            klen = kv->entries[e].key_len;
            if (off + S5M2_KV_REC_BYTES + klen + 4u + S5M2_KV_CRC_BYTES > kv->wire_cap)
                return S5M2_KV_ERR_FULL;
            kv->wire[off + 0u] = (u8)klen;
            kv->wire[off + 1u] = S5M2_KV_TYPE_U32;
            kv_wr16(kv->wire + off + 2u, 4u);
            off += S5M2_KV_REC_BYTES;
            for (i = 0u; i < klen; i++)
                kv->wire[off++] = (u8)kv->entries[e].key[i];
            kv_wr32(kv->wire + off, kv->entries[e].val_u32);
            off += 4u;
            m_cnt++;
            ent_cnt++;
        }
        sec_bytes = off - sec_start;
        kv->wire[mod_hdr_off + 0u] = (u8)nlen;
        kv->wire[mod_hdr_off + 1u] = kv->mods[m].flags;
        kv_wr16(kv->wire + mod_hdr_off + 2u, m_cnt);
        kv_wr32(kv->wire + mod_hdr_off + 4u, sec_bytes);
        mod_cnt++;
    }

    body_bytes = off - S5M2_KV_HDR_BYTES;
    kv_zero(kv->wire, S5M2_KV_HDR_BYTES);
    kv_wr32(kv->wire + 0x00u, S5M2_KV_MAGIC);
    kv_wr16(kv->wire + 0x04u, S5M2_KV_VERSION);
    kv_wr32(kv->wire + 0x08u, next_gen);
    kv_wr16(kv->wire + 0x0Cu, mod_cnt);
    kv_wr16(kv->wire + 0x0Eu, ent_cnt);
    kv_wr32(kv->wire + 0x10u, body_bytes);
    crc = lmod_crc32(kv->wire, off);
    kv_wr32(kv->wire + off, crc);
    if (out_len)
        *out_len = off + S5M2_KV_CRC_BYTES;
    return S5M2_KV_OK;
}

static int kv_flush_slot(struct s5m2_kv_store *kv, u8 target_slot)
{
    u32 next_gen = kv->generation + 1u;
    u32 wire_len = 0u;
    int rc;

    if (!kv->write_fn)
        return S5M2_KV_ERR_IO;
    rc = kv_encode_wire(kv, next_gen, &wire_len);
    if (rc != S5M2_KV_OK)
        return rc;
    if (kv->write_fn(S5M2_KV_SLOT_PATHS[(target_slot == 2u) ? 1u : 0u], kv->wire, wire_len) != 0)
        return S5M2_KV_ERR_IO;

    kv->generation = next_gen;
    kv->active_slot = target_slot;
    kv->dirty = 0u;
    kv->flush_count++;
    return S5M2_KV_OK;
}

static void s5m2_kv_init(struct s5m2_kv_store *kv, s5m2_kv_read_fn rfn,
                         s5m2_kv_write_fn wfn, u8 *wire_buf, u32 wire_cap)
{
    u32 ok_mask = 0u, gen_a = 0u, gen_b = 0u, len_a = 0u, len_b = 0u, win_len = 0u;
    u8 win_slot = 0u;

    kv_zero(kv, (u32)sizeof(*kv));
    kv->initialized = 1u;
    kv->read_fn = rfn;
    kv->write_fn = wfn;
    kv->wire = wire_buf;
    kv->wire_cap = wire_cap;

    if (!rfn || !wire_buf || wire_cap < S5M2_KV_HDR_BYTES + S5M2_KV_CRC_BYTES)
        return;

    if (rfn(S5M2_KV_SLOT_PATHS[0], wire_buf, wire_cap, &len_a) == 0 &&
        kv_validate_wire(wire_buf, len_a, &gen_a)) {
        ok_mask |= 1u;
    }
    if (rfn(S5M2_KV_SLOT_PATHS[1], wire_buf, wire_cap, &len_b) == 0 &&
        kv_validate_wire(wire_buf, len_b, &gen_b)) {
        ok_mask |= 2u;
    }
    kv->load_ok_slots = ok_mask;
    if (ok_mask == 0u)
        return;

    if (ok_mask == 1u)
        win_slot = 1u;
    else if (ok_mask == 2u)
        win_slot = 2u;
    else
        win_slot = (gen_b >= gen_a) ? 2u : 1u;

    win_len = len_b;
    if (win_slot == 1u) {
        if (rfn(S5M2_KV_SLOT_PATHS[0], wire_buf, wire_cap, &win_len) != 0)
            return;
    }
    if (kv_decode_wire(kv, wire_buf, win_len) == 0)
        kv->active_slot = win_slot;
}

static int s5m2_kv_get_u32(struct s5m2_kv_store *kv, const char *raw_mod,
                           const char *key, u32 *out_val)
{
    char norm[S5M2_KV_NAME_MAX];
    u32 i;
    int midx = -1;
    if (!kv || !raw_mod || !key || !out_val)
        return S5M2_KV_ERR_INVAL;
    kv_normalize_name(raw_mod, norm, sizeof(norm));
    for (i = 0u; i < S5M2_KV_MAX_MODS; i++) {
        if (kv->mods[i].used && kv_streq(kv->mods[i].name, norm)) {
            midx = (int)i;
            break;
        }
    }
    if (midx < 0)
        return S5M2_KV_ERR_NOTFOUND;
    for (i = 0u; i < S5M2_KV_MAX_ENTRIES; i++) {
        if (kv->entries[i].used && kv->entries[i].mod_idx == (u8)midx &&
            kv_streq(kv->entries[i].key, key)) {
            *out_val = kv->entries[i].val_u32;
            return S5M2_KV_OK;
        }
    }
    return S5M2_KV_ERR_NOTFOUND;
}

static int s5m2_kv_set_u32(struct s5m2_kv_store *kv, const char *raw_mod,
                           const char *key, u32 val)
{
    char norm[S5M2_KV_NAME_MAX];
    int midx;
    if (!kv || !raw_mod || !key)
        return S5M2_KV_ERR_INVAL;
    kv_normalize_name(raw_mod, norm, sizeof(norm));
    midx = kv_find_or_create_mod(kv, norm);
    if (midx < 0)
        return S5M2_KV_ERR_FULL;
    return kv_put_internal(kv, midx, key, val, 1);
}

static int s5m2_kv_flush(struct s5m2_kv_store *kv)
{
    u8 target;
    if (!kv)
        return S5M2_KV_ERR_INVAL;
    target = (kv->active_slot == 1u) ? 2u : 1u;
    return kv_flush_slot(kv, target);
}

static int s5m2_kv_prune_disabled(struct s5m2_kv_store *kv,
                                  const char *const *enabled_names, u32 enabled_count)
{
    u32 m, e, pruned = 0u;
    if (!kv)
        return 0;
    for (m = 0u; m < S5M2_KV_MAX_MODS; m++) {
        int keep = 0;
        if (!kv->mods[m].used)
            continue;
        for (e = 0u; e < enabled_count; e++) {
            char norm[S5M2_KV_NAME_MAX];
            if (!enabled_names || !enabled_names[e])
                continue;
            kv_normalize_name(enabled_names[e], norm, sizeof(norm));
            if (kv_streq(kv->mods[m].name, norm)) {
                keep = 1;
                break;
            }
        }
        if (!keep) {
            for (e = 0u; e < S5M2_KV_MAX_ENTRIES; e++) {
                if (kv->entries[e].used && kv->entries[e].mod_idx == (u8)m) {
                    kv->entries[e].used = 0u;
                    if (kv->entry_count > 0u)
                        kv->entry_count--;
                }
            }
            kv->mods[m].used = 0u;
            kv->mods[m].entry_count = 0u;
            kv->mods[m].name[0] = '\0';
            if (kv->mod_count > 0u)
                kv->mod_count--;
            kv->dirty = 1u;
            pruned++;
        }
    }
    kv->pruned_mods += pruned;
    /* Strategy A: scrub both A and B slots if any disabled mod was pruned */
    if (pruned > 0u) {
        u8 first = (kv->active_slot == 1u) ? 2u : 1u;
        u8 second = (first == 1u) ? 2u : 1u;
        if (kv_flush_slot(kv, first) == S5M2_KV_OK)
            (void)kv_flush_slot(kv, second);
    }
    return (int)pruned;
}

#endif /* S5M2_KV_H */
