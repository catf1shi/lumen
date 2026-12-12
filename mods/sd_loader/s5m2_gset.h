/* mods/sd_loader/s5m2_gset.h -- S5M2 Core ABI v6 Guarded-Setting Engine.
 *
 * Implements the three-stage safe persistence lifecycle for L3 plugins:
 *   1. Boot-time auto-restore from SD card A/B KV when EEPROM holds stock fallback
 *      (with non-overwrite guard if user switched to another setting without the card).
 *   2. Runtime edge-triggered sync to A/B KV triggered by P1.2 hooks on native setters
 *      (zero spinlock held across SD I/O; hard blocked during power-off).
 *   3. Power-off PRE_FLUSH zero-SD-I/O revert of EEPROM & live settings back to stock.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_GSET_H
#define S5M2_GSET_H

#include "core_api.h"
#include "s5m2_kv.h"
#include "s5m2_code_arena.h"

struct s5m2_gset_ops {
    u32  (*lock)(void);
    void (*unlock)(u32 token);
    void (*clean_dcache)(const void *va, u32 len);
    int  (*addr_valid)(u64 va, u16 width);
    int  (*kv_flush)(void);
};

static inline u32 s5m2_gset_read_masked(u64 va, u16 width, u16 preserve_mask)
{
    u32 raw = 0u;
    if (width == 1u)
        raw = (u32)(*(const volatile u8 *)va);
    else if (width == 2u)
        raw = (u32)(*(const volatile u16 *)va);
    else
        raw = *(const volatile u32 *)va;
    return raw & ~(u32)preserve_mask;
}

static inline void s5m2_gset_write_masked(const struct s5m2_gset_ops *ops,
                                          u64 va, u16 width, u16 preserve_mask, u32 val)
{
    u32 mask = (u32)preserve_mask;
    if (width == 1u) {
        u8 raw = *(const volatile u8 *)va;
        *(volatile u8 *)va = (u8)((raw & (u8)mask) | ((u8)val & (u8)(~mask)));
    } else if (width == 2u) {
        u16 raw = *(const volatile u16 *)va;
        *(volatile u16 *)va = (u16)((raw & (u16)mask) | ((u16)val & (u16)(~mask)));
    } else {
        u32 raw = *(const volatile u32 *)va;
        *(volatile u32 *)va = (raw & mask) | (val & ~mask);
    }
    if (ops && ops->clean_dcache)
        ops->clean_dcache((const void *)va, (u32)width);
}

static inline u32 s5m2_gset_active_count(const struct s5m2_core_rt *rt)
{
    u32 i, cnt = 0u;
    if (!rt || rt->magic != S5M2_CORE_RT_MAGIC)
        return 0u;
    for (i = 0u; i < S5M2_CORE_MAX_GSETS; i++) {
        if (rt->gsets[i].active)
            cnt++;
    }
    return cnt;
}

static inline int s5m2_gset_register(struct s5m2_core_rt *rt,
                                     struct s5m2_kv_store *kv,
                                     const struct s5m2_gset_ops *ops,
                                     u32 owner_slot,
                                     const char *raw_owner_name,
                                     const struct s5m2_guarded_setting *desc)
{
    char norm_ns[16];
    char key_buf[16];
    u32 i, klen = 0u, cur = 0u, kv_val = 0u;
    int slot = -1, kv_rc;
    struct core_gset_entry *g;

    if (!rt || rt->magic != S5M2_CORE_RT_MAGIC || !kv || !ops || !desc)
        return -1;
    if (desc->width != 1u && desc->width != 2u && desc->width != 4u)
        return -1;
    if (desc->eep_va == 0ULL && desc->live_va == 0ULL)
        return -1;
    if (ops->addr_valid) {
        if (!ops->addr_valid(desc->eep_va, desc->width) ||
            !ops->addr_valid(desc->live_va, desc->width))
            return -1;
    }

    kv_normalize_name(raw_owner_name, norm_ns, sizeof(norm_ns));
    if (norm_ns[0] == '\0')
        return -1;

    if ((desc->flags & S5M2_GS_FLAG_LIVE_ONLY) == 0u) {
        if (desc->eep_va == 0ULL || !desc->kv_key || desc->kv_key[0] == '\0')
            return -1;
    }
    if (desc->kv_key) {
        while (desc->kv_key[klen] != '\0' && klen + 1u < sizeof(key_buf)) {
            key_buf[klen] = desc->kv_key[klen];
            klen++;
        }
        if (desc->kv_key[klen] != '\0')
            return -1;
    }
    key_buf[klen] = '\0';

    for (i = 0u; i < S5M2_CORE_MAX_GSETS; i++) {
        if (rt->gsets[i].active) {
            if (kv_streq(rt->gsets[i].owner_ns, norm_ns) &&
                kv_streq(rt->gsets[i].kv_key, key_buf)) {
                slot = (int)i;
                break;
            }
        } else if (slot < 0) {
            slot = (int)i;
        }
    }
    if (slot < 0)
        return -3;

    g = &rt->gsets[slot];
    kv_zero(g, (u32)sizeof(*g));
    g->eep_va = desc->eep_va;
    g->live_va = desc->live_va;
    g->custom_val = desc->custom_val & ~(u32)desc->preserve_mask;
    g->fallback_val = desc->fallback_val & ~(u32)desc->preserve_mask;
    g->flags = desc->flags;
    g->width = desc->width;
    g->preserve_mask = desc->preserve_mask;
    g->owner_slot = (u8)owner_slot;
    g->active = 1u;
    for (i = 0u; i < sizeof(g->owner_ns) && norm_ns[i] != '\0'; i++)
        g->owner_ns[i] = norm_ns[i];
    for (i = 0u; i < sizeof(g->kv_key) && key_buf[i] != '\0'; i++)
        g->kv_key[i] = key_buf[i];

    rt->gsets_used = s5m2_gset_active_count(rt);

    if ((desc->flags & S5M2_GS_FLAG_LIVE_ONLY) != 0u)
        return S5M2_GS_OK;

    cur = s5m2_gset_read_masked(g->eep_va, g->width, g->preserve_mask);
    kv_rc = s5m2_kv_get_u32(kv, g->owner_ns, g->kv_key, &kv_val);

    if ((desc->flags & S5M2_GS_FLAG_RESTORE_ON_BOOT) != 0u &&
        kv_rc == S5M2_KV_OK && kv_val == g->custom_val) {
        if (cur == g->fallback_val) {
            s5m2_gset_write_masked(ops, g->eep_va, g->width, g->preserve_mask, g->custom_val);
            if (g->live_va != 0ULL)
                s5m2_gset_write_masked(ops, g->live_va, g->width, g->preserve_mask, g->custom_val);
            g->last_want = g->custom_val;
            rt->gset_restored++;
            return S5M2_GS_RESTORED;
        }
        if (cur == g->custom_val) {
            g->last_want = g->custom_val;
            return S5M2_GS_OK;
        }
        /* User changed to another stock setting while card was absent: respect it */
        g->last_want = 0u;
        (void)s5m2_kv_set_u32(kv, g->owner_ns, g->kv_key, 0u);
        if (ops->kv_flush)
            (void)ops->kv_flush();
        return S5M2_GS_OK;
    }

    if (cur == g->custom_val) {
        g->last_want = g->custom_val;
        if (kv_rc != S5M2_KV_OK || kv_val != g->custom_val) {
            (void)s5m2_kv_set_u32(kv, g->owner_ns, g->kv_key, g->custom_val);
            if (ops->kv_flush)
                (void)ops->kv_flush();
        }
    } else {
        g->last_want = 0u;
    }
    return S5M2_GS_OK;
}

static inline int s5m2_gset_sync(struct s5m2_core_rt *rt,
                                 struct s5m2_kv_store *kv,
                                 const struct s5m2_gset_ops *ops,
                                 const char *ns)
{
    char norm_ns[16];
    int filter_ns = 0, dirty = 0;
    u32 tok = 0u, i;

    if (!rt || rt->magic != S5M2_CORE_RT_MAGIC || !kv || !ops || rt->pwroff_in_progress != 0u)
        return 0;

    if (ns && ns[0] != '\0') {
        kv_normalize_name(ns, norm_ns, sizeof(norm_ns));
        filter_ns = 1;
    }

    if (ops->lock)
        tok = ops->lock();
    if (rt->kv_busy != 0u) {
        if (ops->unlock)
            ops->unlock(tok);
        return -1;
    }
    rt->kv_busy = 1u;
    if (ops->unlock)
        ops->unlock(tok);

    for (i = 0u; i < S5M2_CORE_MAX_GSETS; i++) {
        struct core_gset_entry *g = &rt->gsets[i];
        u32 cur, want;
        if (!g->active || (g->flags & S5M2_GS_FLAG_LIVE_ONLY) != 0u || g->eep_va == 0ULL)
            continue;
        if (filter_ns && !kv_streq(g->owner_ns, norm_ns))
            continue;
        cur = s5m2_gset_read_masked(g->eep_va, g->width, g->preserve_mask);
        want = (cur == g->custom_val) ? g->custom_val : 0u;
        if (want != g->last_want) {
            g->last_want = want;
            (void)s5m2_kv_set_u32(kv, g->owner_ns, g->kv_key, want);
            dirty++;
        }
    }

    if (dirty > 0) {
        if (ops->kv_flush)
            (void)ops->kv_flush();
        rt->gset_synced += (u32)dirty;
    }

    if (ops->lock)
        tok = ops->lock();
    rt->kv_busy = 0u;
    if (ops->unlock)
        ops->unlock(tok);
    return dirty;
}

static inline u32 s5m2_gset_revert(struct s5m2_core_rt *rt,
                                   const struct s5m2_gset_ops *ops,
                                   u32 owner_filter)
{
    u32 i = S5M2_CORE_MAX_GSETS, reverted = 0u;
    if (!rt || rt->magic != S5M2_CORE_RT_MAGIC)
        return 0u;
    while (i > 0u) {
        struct core_gset_entry *g;
        i--;
        g = &rt->gsets[i];
        if (!g->active)
            continue;
        if (owner_filter != 0xFFFFFFFFu && (u32)g->owner_slot != owner_filter)
            continue;
        if (g->eep_va != 0ULL) {
            if (s5m2_gset_read_masked(g->eep_va, g->width, g->preserve_mask) == g->custom_val) {
                s5m2_gset_write_masked(ops, g->eep_va, g->width, g->preserve_mask, g->fallback_val);
                reverted++;
            }
        }
        if (g->live_va != 0ULL) {
            if (s5m2_gset_read_masked(g->live_va, g->width, g->preserve_mask) == g->custom_val) {
                s5m2_gset_write_masked(ops, g->live_va, g->width, g->preserve_mask, g->fallback_val);
                reverted++;
            }
        }
        if (owner_filter != 0xFFFFFFFFu)
            g->active = 0u;
    }
    if (reverted > 0u)
        rt->gset_reverted += reverted;
    rt->gsets_used = s5m2_gset_active_count(rt);
    return reverted;
}

#endif /* S5M2_GSET_H */
