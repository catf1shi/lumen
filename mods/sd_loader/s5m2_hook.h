/* mods/sd_loader/s5m2_hook.h -- S5M2 V3.7 AArch64 Chained Dynamic Hook Engine,
 * 06_compress_pr Erratum 843419 Cave Allocator, Prologue Safety Decoder, and
 * Pre-Flight Component/Fingerprint Verifier.
 *
 * Design:
 *   - 2-level far-jump trampoline:
 *       target_va (4 B B/BL) -> 06 cave stub (16 B, within +-128 MiB)
 *       -> Tier-2 entry_tramp (24 B @ 0x102BF0000 + site*64)
 *       -> indirect load of site->head_handler_va -> Mod A -> Mod B -> orig
 *   - For hook_inline, orig_callee_va points to orig_replay_tramp (entry + 0x20),
 *     which executes the single safely-relocated orig_insn and branches to target_va + 4.
 *   - All mutable state ('S5HK') resides at S5M2_HOOK_STATE_VA (0x102BE0000, 64 KiB)
 *     and trampolines at S5M2_HOOK_TRAMP_VA (0x102BF0000, 64 KiB) so state survives
 *     Phase-2 DFS_Mount re-entry.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_HOOK_H
#define S5M2_HOOK_H

#include "core_api.h"

#define S5M2_HOOK_MAGIC        0x4B483553u /* "S5HK" */
#define S5M2_HOOK_VER          1u
#define S5M2_HOOK_MAX_SITES    128u
#define S5M2_HOOK_MAX_NODES    256u
#define S5M2_HOOK_TRAMP_STRIDE 64u
#define S5M2_HOOK_NONE         0xFFFFu
#define S5M2_HOOK_OWNER_ANY    0xFFFFFFFFu

#define S5M2_HOOK_KIND_INLINE  1u
#define S5M2_HOOK_KIND_BL      2u

#define S5M2_CAVE_MAX_REGIONS  40u
#define S5M2_CAVE_MAX_CHUNKS   256u
#define S5M2_CAVE_ALIGN        16u
#define S5M2_CAVE_OWNER_CORE   0xFFFEu
#define S5M2_CAVE_OWNER_ANY    0xFFFFu
#define S5M2_CAVE_GUARD_INSN   0x14000400u /* b +0x1000 */

struct s5m2_cave_region {
    u64 guard_va;
    u64 base_va;
    u32 size;
    u32 reserved;
};

struct s5m2_cave_chunk {
    u64 va;
    u32 size;
    u16 owner_slot;
    u16 active;
};

struct s5m2_cave_alloc {
    u32 region_count;
    u32 chunks_used;
    u32 bytes_used;
    u32 reserved;
    struct s5m2_cave_region regions[S5M2_CAVE_MAX_REGIONS];
    struct s5m2_cave_chunk chunks[S5M2_CAVE_MAX_CHUNKS];
};

struct s5m2_hook_site {
    u64 target_va;
    u64 cave_stub_va;
    u64 entry_tramp_va;
    u64 orig_callee_va;
    volatile u64 head_handler_va;
    u32 orig_insn;
    u32 patched_insn;
    u16 kind;
    u16 active;
    u16 head_idx;
    u16 tail_idx;
    u16 node_count;
    u16 reserved;
};

struct s5m2_hook_node {
    u64 handler_va;
    u64 next_out_ptr;
    u32 owner_slot;
    u16 site_idx;
    u16 prev_idx;
    u16 next_idx;
    u16 gen;
    u16 active;
    u16 reserved;
};

struct s5m2_hook_state {
    u32 magic;
    u32 ver;
    u32 active_sites;
    u32 active_nodes;
    u32 hook_installs;
    u32 hook_removes;
    u32 rejected_unsafe;
    u32 rejected_guarded;
    struct s5m2_cave_alloc caves;
    struct s5m2_hook_site sites[S5M2_HOOK_MAX_SITES];
    struct s5m2_hook_node nodes[S5M2_HOOK_MAX_NODES];
};

struct s5m2_hook_ops {
    u32 (*lock)(void);
    void (*unlock)(u32 token);
    int (*guarded_target)(u64 va, u32 len);
    void (*flush_icache)(const void *va, u32 len);
    void (*clean_dcache)(const void *va, u32 len);
    u64 tramp_pool_va;
    u32 tramp_pool_size;
    u32 reserved;
};

struct s5m2_comp_desc {
    u32 comp_id;
    u32 size;
    u64 base_va;
    u32 anchor_off;
    u32 anchor_insn;
};

static void hook_mem_zero(void *dst, u64 n)
{
    volatile u8 *p = (volatile u8 *)dst;
    u64 i;
    for (i = 0ULL; i < n; i++)
        p[i] = 0u;
}

static u32 hook_lock(const struct s5m2_hook_ops *ops)
{
    if (ops && ops->lock)
        return ops->lock();
    return 0u;
}

static void hook_unlock(const struct s5m2_hook_ops *ops, u32 tok)
{
    if (ops && ops->unlock)
        ops->unlock(tok);
}

static void hook_flush_ic(const struct s5m2_hook_ops *ops, u64 va, u32 len)
{
    if (ops && ops->flush_icache)
        ops->flush_icache((const void *)va, len);
}

static void hook_clean_dc(const struct s5m2_hook_ops *ops, const void *va, u32 len)
{
    if (ops && ops->clean_dcache)
        ops->clean_dcache(va, len);
}

/* ---- AArch64 instruction decoding & encoding ---- */

static inline int s5m2_a64_insn_is_relocatable(u32 insn)
{
    if (insn == 0u)
        return 0; /* UDF #0 / uninitialized */
    if ((insn & 0x1F000000u) == 0x10000000u)
        return 0; /* ADR / ADRP */
    if ((insn & 0x7C000000u) == 0x14000000u)
        return 0; /* B / BL */
    if ((insn & 0xFF000000u) == 0x54000000u)
        return 0; /* B.cond / BC.cond */
    if ((insn & 0x7E000000u) == 0x34000000u)
        return 0; /* CBZ / CBNZ */
    if ((insn & 0x7E000000u) == 0x36000000u)
        return 0; /* TBZ / TBNZ */
    if ((insn & 0x3B000000u) == 0x18000000u)
        return 0; /* LDR / LDRSW / PRFM / SIMD-FP LDR (literal) */
    if ((insn & 0xFE000000u) == 0xD6000000u)
        return 0; /* BR / BLR / RET / ERET / DRPS */
    if ((insn & 0xFF000000u) == 0xD4000000u)
        return 0; /* SVC / HVC / SMC / BRK / HLT */
    return 1;
}

static inline int s5m2_a64_is_bl(u32 insn)
{
    return (insn & 0xFC000000u) == 0x94000000u;
}

static inline u64 s5m2_a64_decode_bl_target(u64 pc, u32 insn)
{
    u32 imm26 = insn & 0x03FFFFFFu;
    i64 soff = (imm26 & 0x02000000u) ? ((i64)imm26 - 0x04000000LL) : (i64)imm26;
    return (u64)((i64)pc + (soff << 2));
}

static inline int s5m2_a64_branch_in_range(u64 from_va, u64 to_va)
{
    i64 delta;
    if ((from_va & 3ULL) != 0ULL || (to_va & 3ULL) != 0ULL)
        return 0;
    delta = (i64)to_va - (i64)from_va;
    return delta >= -0x08000000LL && delta <= 0x07FFFFFCLL;
}

static inline u32 s5m2_a64_enc_branch(u64 from_va, u64 to_va, int is_bl)
{
    i64 delta = (i64)to_va - (i64)from_va;
    u32 imm26 = (u32)((delta >> 2) & 0x03FFFFFFLL);
    return (is_bl ? 0x94000000u : 0x14000000u) | imm26;
}

static inline u64 hook_u64_abs_diff(u64 a, u64 b)
{
    return (a >= b) ? (a - b) : (b - a);
}

/* ---- 06_compress_pr Erratum 843419 Cave Allocator ---- */

static inline void s5m2_cave_init_custom(struct s5m2_cave_alloc *ca,
                                         const struct s5m2_cave_region *regs,
                                         u32 nregs)
{
    u32 i;
    if (!ca)
        return;
    hook_mem_zero(ca, (u64)sizeof(*ca));
    if (!regs)
        return;
    if (nregs > S5M2_CAVE_MAX_REGIONS)
        nregs = S5M2_CAVE_MAX_REGIONS;
    ca->region_count = nregs;
    for (i = 0u; i < nregs; i++) {
        ca->regions[i].guard_va = regs[i].guard_va;
        ca->regions[i].base_va = regs[i].base_va;
        ca->regions[i].size = regs[i].size;
        ca->regions[i].reserved = 0u;
    }
}

/* 40 verified-free erratum 843419 zero caves spanning 06_compress_pr and 07_postboot1 .text
 * (excluding LITE60 0x132378/0x550028, PWROFF/Slot0 0x1690A0, Stage-1 0x174028,
 * Legacy Slots 1..3 0x180188/0x1A7158/0x1E40A8, Legacy CINEA2 0x818028, and Legacy 07 0x0A60B0/0x0AF078). */
static inline void s5m2_cave_init_v37(struct s5m2_cave_alloc *ca)
{
    static const struct s5m2_cave_region k_v37_caves[S5M2_CAVE_MAX_REGIONS] = {
        { 0x11CB2A300ULL, 0x11CB2A310ULL, 4064u, 0u }, /* 06+0x0F4300 */
        { 0x11CC64128ULL, 0x11CC64140ULL, 4048u, 0u }, /* 06+0x22E128 */
        { 0x11CDF1178ULL, 0x11CDF1190ULL, 4048u, 0u }, /* 06+0x3BB178 */
        { 0x11CE76160ULL, 0x11CE76170ULL, 4064u, 0u }, /* 06+0x440160 */
        { 0x11CF18020ULL, 0x11CF18030ULL, 4064u, 0u }, /* 06+0x4E2020 */
        { 0x11CF99058ULL, 0x11CF99070ULL, 4048u, 0u }, /* 06+0x563058 */
        { 0x11D0590C8ULL, 0x11D0590E0ULL, 4048u, 0u }, /* 06+0x6230C8 */
        { 0x11D0A9268ULL, 0x11D0A9280ULL, 4048u, 0u }, /* 06+0x673268 */
        { 0x11D1CA0D8ULL, 0x11D1CA0F0ULL, 4048u, 0u }, /* 06+0x7940D8 */
        { 0x11D268060ULL, 0x11D268070ULL, 4080u, 0u }, /* 06+0x832060 (within +-128 KiB of R2Y jbase) */
        { 0x11D27D020ULL, 0x11D27D030ULL, 4064u, 0u }, /* 06+0x847020 */
        { 0x11D368C10ULL, 0x11D368C20ULL, 4064u, 0u }, /* 06+0x932C10 */
        { 0x11D38DA88ULL, 0x11D38DAA0ULL, 4048u, 0u }, /* 06+0x957A88 */
        { 0x11D3EB160ULL, 0x11D3EB170ULL, 4064u, 0u }, /* 06+0x9B5160 */
        { 0x11D42B128ULL, 0x11D42B140ULL, 4048u, 0u }, /* 06+0x9F5128 */
        { 0x11D461EC0ULL, 0x11D461ED0ULL, 4064u, 0u }, /* 06+0xA2BEC0 */
        { 0x11D4ABEA8ULL, 0x11D4ABEC0ULL, 4048u, 0u }, /* 06+0xA75EA8 */
        { 0x11D4FB098ULL, 0x11D4FB0B0ULL, 4048u, 0u }, /* 06+0xAC5098 */
        { 0x11D5D7060ULL, 0x11D5D7070ULL, 4064u, 0u }, /* 06+0xBA1060 */
        { 0x11D764220ULL, 0x11D764230ULL, 4064u, 0u }, /* 06+0xD2E220 */
        { 0x11D81F230ULL, 0x11D81F240ULL, 4064u, 0u }, /* 06+0xDE9230 */
        { 0x11D868930ULL, 0x11D868940ULL, 4064u, 0u }, /* 06+0xE32930 */
        { 0x11D885608ULL, 0x11D885620ULL, 4048u, 0u }, /* 06+0xE4F608 */
        { 0x11D8F5AC8ULL, 0x11D8F5AE0ULL, 4048u, 0u }, /* 06+0xEBFAC8 */
        { 0x11D9178C8ULL, 0x11D9178E0ULL, 4048u, 0u }, /* 06+0xEE18C8 */
        { 0x11D9305E8ULL, 0x11D930600ULL, 4048u, 0u }, /* 06+0xEFA5E8 */
        { 0x11D950718ULL, 0x11D950730ULL, 4048u, 0u }, /* 06+0xF1A718 */
        { 0x11D960380ULL, 0x11D960390ULL, 4064u, 0u }, /* 06+0xF2A380 */
        { 0x11D986168ULL, 0x11D986180ULL, 4048u, 0u }, /* 06+0xF50168 */
        { 0x11D997D18ULL, 0x11D997D30ULL, 4048u, 0u }, /* 06+0xF61D18 */
        { 0x11D9E6520ULL, 0x11D9E6530ULL, 4064u, 0u }, /* 06+0xFB0520 */
        { 0x11DA91090ULL, 0x11DA910A0ULL, 4064u, 0u }, /* 06+0x105B090 */
        { 0x11DB071A0ULL, 0x11DB071B0ULL, 4064u, 0u }, /* 06+0x10D11A0 */
        { 0x11EE7E480ULL, 0x11EE7E490ULL, 4080u, 0u }, /* 07+0x0C8480 */
        { 0x11EE880B8ULL, 0x11EE880D0ULL, 4064u, 0u }, /* 07+0x0D20B8 */
        { 0x11EE9432CULL, 0x11EE94340ULL, 4064u, 0u }, /* 07+0x0DE32C */
        { 0x11EFA80E0ULL, 0x11EFA80F0ULL, 4080u, 0u }, /* 07+0x1F20E0 */
        { 0x11F0457D8ULL, 0x11F0457F0ULL, 4064u, 0u }, /* 07+0x28F7D8 */
        { 0x11F0484A0ULL, 0x11F0484B0ULL, 4080u, 0u }, /* 07+0x2924A0 */
        { 0x11F052C68ULL, 0x11F052C80ULL, 4064u, 0u }, /* 07+0x29CC68 */
    };
    s5m2_cave_init_custom(ca, k_v37_caves, S5M2_CAVE_MAX_REGIONS);
}

static inline int s5m2_cave_overlaps_active(const struct s5m2_cave_alloc *ca, u64 va, u32 len)
{
    u32 i;
    if (!ca || len == 0u)
        return 0;
    for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
        if (ca->chunks[i].active) {
            u64 lo = ca->chunks[i].va;
            u64 hi = lo + (u64)ca->chunks[i].size;
            if (va < hi && (va + (u64)len) > lo)
                return 1;
        }
    }
    return 0;
}

static inline u32 s5m2_cave_owner_count(const struct s5m2_cave_alloc *ca, u16 owner_slot)
{
    u32 i, cnt = 0u;
    if (!ca)
        return 0u;
    for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
        if (ca->chunks[i].active && ca->chunks[i].owner_slot == owner_slot)
            cnt++;
    }
    return cnt;
}

static int cave_bytes_all_zero(u64 va, u32 len)
{
    const volatile u8 *p = (const volatile u8 *)va;
    u32 i;
    for (i = 0u; i < len; i++) {
        if (p[i] != 0u)
            return 0;
    }
    return 1;
}

static u64 cave_find_slot_in_region(const struct s5m2_cave_alloc *ca,
                                    const struct s5m2_cave_region *reg,
                                    u32 aligned, u64 near_va)
{
    u64 reg_end, cand;

    if (!reg || reg->base_va == 0ULL || reg->size < aligned)
        return 0ULL;
    if (reg->guard_va != 0ULL) {
        if (*(const volatile u32 *)reg->guard_va != S5M2_CAVE_GUARD_INSN)
            return 0ULL;
    }
    reg_end = reg->base_va + (u64)reg->size;
    cand = (reg->base_va + (S5M2_CAVE_ALIGN - 1ULL)) & ~((u64)S5M2_CAVE_ALIGN - 1ULL);

    while (cand + (u64)aligned <= reg_end) {
        u32 i;
        u64 next_jump = 0ULL;
        for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
            if (!ca->chunks[i].active)
                continue;
            u64 clo = ca->chunks[i].va;
            u64 chi = clo + (u64)ca->chunks[i].size;
            if (cand < chi && (cand + (u64)aligned) > clo) {
                u64 aligned_hi = (chi + (S5M2_CAVE_ALIGN - 1ULL)) & ~((u64)S5M2_CAVE_ALIGN - 1ULL);
                if (aligned_hi > next_jump)
                    next_jump = aligned_hi;
            }
        }
        if (next_jump != 0ULL) {
            cand = next_jump;
            continue;
        }
        if (near_va != 0ULL && !s5m2_a64_branch_in_range(near_va, cand)) {
            cand += S5M2_CAVE_ALIGN;
            continue;
        }
        if (!cave_bytes_all_zero(cand, aligned)) {
            cand += S5M2_CAVE_ALIGN;
            continue;
        }
        return cand;
    }
    return 0ULL;
}

static u64 cave_alloc_locked(struct s5m2_cave_alloc *ca, u16 owner_slot, u32 size, u64 near_va)
{
    u32 aligned, i, tried[S5M2_CAVE_MAX_REGIONS];
    int free_idx = -1;

    if (!ca || ca->region_count == 0u || size == 0u || size > 4064u)
        return 0ULL;
    aligned = (size + (S5M2_CAVE_ALIGN - 1u)) & ~(S5M2_CAVE_ALIGN - 1u);
    if (aligned == 0u || aligned > 4064u)
        return 0ULL;

    for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
        if (!ca->chunks[i].active) {
            free_idx = (int)i;
            break;
        }
    }
    if (free_idx < 0)
        return 0ULL;

    for (i = 0u; i < ca->region_count; i++)
        tried[i] = 0u;

    for (;;) {
        int best = -1;
        u64 best_dist = ~(u64)0ULL;
        u64 cand;

        for (i = 0u; i < ca->region_count; i++) {
            u64 d;
            if (tried[i])
                continue;
            d = (near_va != 0ULL) ? hook_u64_abs_diff(ca->regions[i].base_va, near_va) : (u64)i;
            if (best < 0 || d < best_dist) {
                best = (int)i;
                best_dist = d;
            }
        }
        if (best < 0)
            return 0ULL;
        tried[best] = 1u;

        /* Coarse fast skip if the entire region cannot reach near_va at all */
        if (near_va != 0ULL) {
            u64 rlo = ca->regions[best].base_va;
            u64 rhi = rlo + (u64)ca->regions[best].size;
            if (!s5m2_a64_branch_in_range(near_va, rlo) &&
                !s5m2_a64_branch_in_range(near_va, (rhi >= 4ULL) ? (rhi - 4ULL) : rlo)) {
                continue;
            }
        }

        cand = cave_find_slot_in_region(ca, &ca->regions[best], aligned, near_va);
        if (cand != 0ULL) {
            ca->chunks[free_idx].va = cand;
            ca->chunks[free_idx].size = aligned;
            ca->chunks[free_idx].owner_slot = owner_slot;
            ca->chunks[free_idx].active = 1u;
            ca->chunks_used++;
            ca->bytes_used += aligned;
            return cand;
        }
    }
}

static int cave_free_locked(struct s5m2_cave_alloc *ca, const struct s5m2_hook_ops *ops,
                            u16 caller_owner, u64 cave_va)
{
    u32 i;
    if (!ca || cave_va == 0ULL)
        return -1;
    for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
        if (ca->chunks[i].active && ca->chunks[i].va == cave_va) {
            if (caller_owner != S5M2_CAVE_OWNER_ANY &&
                ca->chunks[i].owner_slot != caller_owner)
                return -2;
            hook_mem_zero((void *)ca->chunks[i].va, (u64)ca->chunks[i].size);
            hook_flush_ic(ops, ca->chunks[i].va, ca->chunks[i].size);
            if (ca->chunks_used > 0u)
                ca->chunks_used--;
            if (ca->bytes_used >= ca->chunks[i].size)
                ca->bytes_used -= ca->chunks[i].size;
            else
                ca->bytes_used = 0u;
            ca->chunks[i].va = 0ULL;
            ca->chunks[i].size = 0u;
            ca->chunks[i].owner_slot = 0u;
            ca->chunks[i].active = 0u;
            return 0;
        }
    }
    return -3;
}

static inline u64 s5m2_cave_alloc(struct s5m2_cave_alloc *ca, const struct s5m2_hook_ops *ops,
                                  u16 owner_slot, u32 size, u64 near_va)
{
    u32 tok;
    u64 va;
    tok = hook_lock(ops);
    va = cave_alloc_locked(ca, owner_slot, size, near_va);
    hook_unlock(ops, tok);
    return va;
}

static inline int s5m2_cave_free(struct s5m2_cave_alloc *ca, const struct s5m2_hook_ops *ops,
                                 u16 caller_owner, u64 cave_va)
{
    u32 tok;
    int rc;
    tok = hook_lock(ops);
    rc = cave_free_locked(ca, ops, caller_owner, cave_va);
    hook_unlock(ops, tok);
    return rc;
}

static inline u32 s5m2_cave_free_owner(struct s5m2_cave_alloc *ca, const struct s5m2_hook_ops *ops,
                                       u16 owner_slot)
{
    u32 tok, i, freed = 0u;
    if (!ca)
        return 0u;
    tok = hook_lock(ops);
    i = S5M2_CAVE_MAX_CHUNKS;
    while (i > 0u) {
        i--;
        if (ca->chunks[i].active &&
            (owner_slot == S5M2_CAVE_OWNER_ANY || ca->chunks[i].owner_slot == owner_slot)) {
            if (cave_free_locked(ca, ops, S5M2_CAVE_OWNER_ANY, ca->chunks[i].va) == 0)
                freed++;
        }
    }
    hook_unlock(ops, tok);
    return freed;
}

static inline u32 s5m2_cave_free_all(struct s5m2_cave_alloc *ca, const struct s5m2_hook_ops *ops)
{
    return s5m2_cave_free_owner(ca, ops, S5M2_CAVE_OWNER_ANY);
}

/* ---- Chained Hook Engine ---- */

static inline void s5m2_hook_init_with_caves(struct s5m2_hook_state *st,
                                             const struct s5m2_hook_ops *ops,
                                             const struct s5m2_cave_region *regs,
                                             u32 nregs)
{
    if (!st)
        return;
    hook_mem_zero(st, (u64)sizeof(*st));
    st->magic = S5M2_HOOK_MAGIC;
    st->ver = S5M2_HOOK_VER;
    if (regs)
        s5m2_cave_init_custom(&st->caves, regs, nregs);
    else
        s5m2_cave_init_v37(&st->caves);
    if (ops && ops->tramp_pool_va != 0ULL && ops->tramp_pool_size > 0u) {
        hook_mem_zero((void *)ops->tramp_pool_va, (u64)ops->tramp_pool_size);
        hook_flush_ic(ops, ops->tramp_pool_va, ops->tramp_pool_size);
    }
    hook_clean_dc(ops, st, (u32)sizeof(*st));
}

static inline void s5m2_hook_init(struct s5m2_hook_state *st, const struct s5m2_hook_ops *ops)
{
    s5m2_hook_init_with_caves(st, ops, 0, 0u);
}

static int hook_find_site_locked(const struct s5m2_hook_state *st, u64 target_va)
{
    u32 i;
    for (i = 0u; i < S5M2_HOOK_MAX_SITES; i++) {
        if (st->sites[i].active && st->sites[i].target_va == target_va)
            return (int)i;
    }
    return -1;
}

static int hook_alloc_site_locked(const struct s5m2_hook_state *st)
{
    u32 i;
    for (i = 0u; i < S5M2_HOOK_MAX_SITES; i++) {
        if (!st->sites[i].active)
            return (int)i;
    }
    return -1;
}

static int hook_alloc_node_locked(const struct s5m2_hook_state *st)
{
    u32 i;
    for (i = 0u; i < S5M2_HOOK_MAX_NODES; i++) {
        if (!st->nodes[i].active)
            return (int)i;
    }
    return -1;
}

static inline u32 hook_make_handle(u16 idx, u16 gen)
{
    return ((u32)gen << 16) | (u32)(idx + 1u);
}

static void hook_write_u64_ptr(const struct s5m2_hook_ops *ops, u64 ptr_slot_va, u64 val)
{
    if (ptr_slot_va == 0ULL)
        return;
    *(volatile u64 *)ptr_slot_va = val;
    hook_clean_dc(ops, (const void *)ptr_slot_va, 8u);
}

static void hook_emit_trampolines(const struct s5m2_hook_ops *ops,
                                  struct s5m2_hook_site *site,
                                  u64 entry_va)
{
    volatile u32 *e32 = (volatile u32 *)entry_va;
    volatile u64 *e64 = (volatile u64 *)(entry_va + 0x10ULL);

    /* Level 2a: indirect jump via atomic 64-bit load of site->head_handler_va */
    e32[0] = 0x58000090u; /* ldr x16, [pc, #16] */
    e32[1] = 0xF9400210u; /* ldr x16, [x16] */
    e32[2] = 0xD61F0200u; /* br  x16 */
    e32[3] = 0xD503201Fu; /* nop */
    *e64 = (u64)(&site->head_handler_va);

    /* Level 2b (for inline hooks): replay safely-relocated orig_insn, then branch to target_va + 4 */
    if (site->kind == S5M2_HOOK_KIND_INLINE) {
        volatile u32 *r32 = (volatile u32 *)(entry_va + 0x20ULL);
        volatile u64 *r64 = (volatile u64 *)(entry_va + 0x30ULL);
        r32[0] = site->orig_insn;
        r32[1] = 0x58000070u; /* ldr x16, [pc, #12] */
        r32[2] = 0xD61F0200u; /* br  x16 */
        r32[3] = 0xD503201Fu; /* nop */
        *r64 = site->target_va + 4ULL;
    }
    hook_flush_ic(ops, entry_va, S5M2_HOOK_TRAMP_STRIDE);
}

static void hook_emit_cave_stub(const struct s5m2_hook_ops *ops, u64 cave_va, u64 entry_va)
{
    volatile u32 *c32 = (volatile u32 *)cave_va;
    volatile u64 *c64 = (volatile u64 *)(cave_va + 8ULL);
    c32[0] = 0x58000050u; /* ldr x16, [pc, #8] */
    c32[1] = 0xD61F0200u; /* br  x16 */
    *c64 = entry_va;
    hook_flush_ic(ops, cave_va, 16u);
}

static inline int s5m2_hook_install(struct s5m2_hook_state *st,
                                    const struct s5m2_hook_ops *ops,
                                    u32 owner_slot,
                                    u16 kind,
                                    u64 target_va,
                                    u64 handler_va,
                                    u32 *out_handle,
                                    u64 *out_next)
{
    u32 tok;
    int s_idx, n_idx;

    if (!st || st->magic != S5M2_HOOK_MAGIC || !ops)
        return S5M2_HOOK_ERR_STATE;
    if (kind != S5M2_HOOK_KIND_INLINE && kind != S5M2_HOOK_KIND_BL)
        return S5M2_HOOK_ERR_KIND;
    if (target_va == 0ULL || handler_va == 0ULL || (target_va & 3ULL) != 0ULL ||
        (handler_va & 3ULL) != 0ULL)
        return S5M2_HOOK_ERR_ARG;
    if (out_next && (((u64)out_next) & 7ULL) != 0ULL)
        return S5M2_HOOK_ERR_ARG;
    if (ops->guarded_target && !ops->guarded_target(target_va, 4u)) {
        tok = hook_lock(ops);
        st->rejected_guarded++;
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_GUARDED;
    }

    tok = hook_lock(ops);
    if (st->magic != S5M2_HOOK_MAGIC) {
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_STATE;
    }
    if (s5m2_cave_overlaps_active(&st->caves, target_va, 4u)) {
        st->rejected_guarded++;
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_GUARDED;
    }

    s_idx = hook_find_site_locked(st, target_va);
    if (s_idx >= 0) {
        struct s5m2_hook_site *site = &st->sites[s_idx];
        u16 cur;
        if (site->kind != kind) {
            hook_unlock(ops, tok);
            return S5M2_HOOK_ERR_KIND;
        }
        cur = site->head_idx;
        while (cur != S5M2_HOOK_NONE) {
            if (st->nodes[cur].handler_va == handler_va) {
                hook_unlock(ops, tok);
                return S5M2_HOOK_ERR_DUP;
            }
            cur = st->nodes[cur].next_idx;
        }
        n_idx = hook_alloc_node_locked(st);
        if (n_idx < 0) {
            hook_unlock(ops, tok);
            return S5M2_HOOK_ERR_FULL;
        }

        /* Initialize new tail node's next pointer BEFORE linking it into the live chain */
        {
            struct s5m2_hook_node *node = &st->nodes[n_idx];
            u16 old_tail = site->tail_idx;
            node->handler_va = handler_va;
            node->next_out_ptr = (u64)out_next;
            node->owner_slot = owner_slot;
            node->site_idx = (u16)s_idx;
            node->prev_idx = old_tail;
            node->next_idx = S5M2_HOOK_NONE;
            node->gen++;
            if (node->gen == 0u)
                node->gen = 1u;
            node->active = 1u;
            hook_write_u64_ptr(ops, node->next_out_ptr, site->orig_callee_va);

            if (old_tail != S5M2_HOOK_NONE) {
                st->nodes[old_tail].next_idx = (u16)n_idx;
                hook_write_u64_ptr(ops, st->nodes[old_tail].next_out_ptr, handler_va);
            } else {
                site->head_idx = (u16)n_idx;
                site->head_handler_va = handler_va;
                hook_clean_dc(ops, (const void *)&site->head_handler_va, 8u);
            }
            site->tail_idx = (u16)n_idx;
            site->node_count++;
            st->active_nodes++;
            st->hook_installs++;
            if (out_handle)
                *out_handle = hook_make_handle((u16)n_idx, node->gen);
        }
        hook_clean_dc(ops, st, (u32)sizeof(*st));
        hook_unlock(ops, tok);
        return S5M2_HOOK_OK;
    }

    /* New site */
    {
        u32 orig_insn = *(const volatile u32 *)target_va;
        u64 orig_callee_va, entry_va, cave_va = 0ULL, jump_dest;
        u32 patched_insn;
        struct s5m2_hook_site *site;
        struct s5m2_hook_node *node;

        if (kind == S5M2_HOOK_KIND_INLINE) {
            if (!s5m2_a64_insn_is_relocatable(orig_insn)) {
                st->rejected_unsafe++;
                hook_unlock(ops, tok);
                return S5M2_HOOK_ERR_UNSAFE;
            }
        } else {
            if (!s5m2_a64_is_bl(orig_insn)) {
                st->rejected_unsafe++;
                hook_unlock(ops, tok);
                return S5M2_HOOK_ERR_UNSAFE;
            }
        }

        s_idx = hook_alloc_site_locked(st);
        n_idx = hook_alloc_node_locked(st);
        if (s_idx < 0 || n_idx < 0) {
            hook_unlock(ops, tok);
            return S5M2_HOOK_ERR_FULL;
        }
        if (ops->tramp_pool_va == 0ULL ||
            (u64)((u32)s_idx + 1u) * S5M2_HOOK_TRAMP_STRIDE > (u64)ops->tramp_pool_size) {
            hook_unlock(ops, tok);
            return S5M2_HOOK_ERR_FULL;
        }

        entry_va = ops->tramp_pool_va + (u64)s_idx * S5M2_HOOK_TRAMP_STRIDE;
        orig_callee_va = (kind == S5M2_HOOK_KIND_INLINE)
                             ? (entry_va + 0x20ULL)
                             : s5m2_a64_decode_bl_target(target_va, orig_insn);

        /* Prefer 2-level jump through a 16 B cave near target_va; fall back to 1-level if in +-128 MiB */
        cave_va = cave_alloc_locked(&st->caves, S5M2_CAVE_OWNER_CORE, 16u, target_va);
        if (cave_va != 0ULL) {
            jump_dest = cave_va;
        } else if (s5m2_a64_branch_in_range(target_va, entry_va)) {
            jump_dest = entry_va;
        } else {
            hook_unlock(ops, tok);
            return S5M2_HOOK_ERR_RANGE;
        }

        patched_insn = s5m2_a64_enc_branch(target_va, jump_dest, kind == S5M2_HOOK_KIND_BL);

        site = &st->sites[s_idx];
        node = &st->nodes[n_idx];

        site->target_va = target_va;
        site->cave_stub_va = cave_va;
        site->entry_tramp_va = entry_va;
        site->orig_callee_va = orig_callee_va;
        site->head_handler_va = handler_va;
        site->orig_insn = orig_insn;
        site->patched_insn = patched_insn;
        site->kind = kind;
        site->active = 1u;
        site->head_idx = (u16)n_idx;
        site->tail_idx = (u16)n_idx;
        site->node_count = 1u;
        site->reserved = 0u;

        node->handler_va = handler_va;
        node->next_out_ptr = (u64)out_next;
        node->owner_slot = owner_slot;
        node->site_idx = (u16)s_idx;
        node->prev_idx = S5M2_HOOK_NONE;
        node->next_idx = S5M2_HOOK_NONE;
        node->gen++;
        if (node->gen == 0u)
            node->gen = 1u;
        node->active = 1u;

        /* Publish downstream trampolines & pointers BEFORE patching target_va */
        hook_write_u64_ptr(ops, node->next_out_ptr, orig_callee_va);
        hook_clean_dc(ops, (const void *)&site->head_handler_va, 8u);
        hook_emit_trampolines(ops, site, entry_va);
        if (cave_va != 0ULL)
            hook_emit_cave_stub(ops, cave_va, entry_va);

        *(volatile u32 *)target_va = patched_insn;
        hook_flush_ic(ops, target_va, 4u);

        st->active_sites++;
        st->active_nodes++;
        st->hook_installs++;
        if (out_handle)
            *out_handle = hook_make_handle((u16)n_idx, node->gen);
        hook_clean_dc(ops, st, (u32)sizeof(*st));
    }
    hook_unlock(ops, tok);
    return S5M2_HOOK_OK;
}

static int hook_remove_node_locked(struct s5m2_hook_state *st,
                                   const struct s5m2_hook_ops *ops,
                                   u16 n_idx)
{
    struct s5m2_hook_node *node = &st->nodes[n_idx];
    struct s5m2_hook_site *site = &st->sites[node->site_idx];
    u16 prev_idx = node->prev_idx;
    u16 next_idx = node->next_idx;

    if (prev_idx == S5M2_HOOK_NONE && next_idx == S5M2_HOOK_NONE) {
        /* Last node on this site: restore original instruction, wipe trampolines & cave stub */
        site->head_handler_va = site->orig_callee_va;
        hook_clean_dc(ops, (const void *)&site->head_handler_va, 8u);
        *(volatile u32 *)site->target_va = site->orig_insn;
        hook_flush_ic(ops, site->target_va, 4u);
        if (site->cave_stub_va != 0ULL)
            (void)cave_free_locked(&st->caves, ops, S5M2_CAVE_OWNER_ANY, site->cave_stub_va);
        if (site->entry_tramp_va != 0ULL) {
            hook_mem_zero((void *)site->entry_tramp_va, S5M2_HOOK_TRAMP_STRIDE);
            hook_flush_ic(ops, site->entry_tramp_va, S5M2_HOOK_TRAMP_STRIDE);
        }
        hook_mem_zero(site, (u64)sizeof(*site));
        if (st->active_sites > 0u)
            st->active_sites--;
    } else if (prev_idx == S5M2_HOOK_NONE) {
        /* Head removal with surviving next */
        site->head_handler_va = st->nodes[next_idx].handler_va;
        hook_clean_dc(ops, (const void *)&site->head_handler_va, 8u);
        site->head_idx = next_idx;
        st->nodes[next_idx].prev_idx = S5M2_HOOK_NONE;
        if (site->node_count > 0u)
            site->node_count--;
    } else {
        /* Middle or tail removal */
        u64 new_next = (next_idx != S5M2_HOOK_NONE)
                           ? st->nodes[next_idx].handler_va
                           : site->orig_callee_va;
        hook_write_u64_ptr(ops, st->nodes[prev_idx].next_out_ptr, new_next);
        st->nodes[prev_idx].next_idx = next_idx;
        if (next_idx != S5M2_HOOK_NONE)
            st->nodes[next_idx].prev_idx = prev_idx;
        else
            site->tail_idx = prev_idx;
        if (site->node_count > 0u)
            site->node_count--;
    }

    node->handler_va = 0ULL;
    node->next_out_ptr = 0ULL;
    node->owner_slot = 0u;
    node->site_idx = S5M2_HOOK_NONE;
    node->prev_idx = S5M2_HOOK_NONE;
    node->next_idx = S5M2_HOOK_NONE;
    node->active = 0u;
    if (st->active_nodes > 0u)
        st->active_nodes--;
    st->hook_removes++;
    return S5M2_HOOK_OK;
}

static inline int s5m2_hook_remove(struct s5m2_hook_state *st,
                                   const struct s5m2_hook_ops *ops,
                                   u32 caller_owner,
                                   u32 handle)
{
    u32 raw_idx, tok;
    u16 gen, n_idx;
    int rc;

    if (!st || st->magic != S5M2_HOOK_MAGIC || !ops)
        return S5M2_HOOK_ERR_STATE;
    raw_idx = (handle & 0xFFFFu);
    gen = (u16)(handle >> 16);
    if (raw_idx == 0u || raw_idx > S5M2_HOOK_MAX_NODES || gen == 0u)
        return S5M2_HOOK_ERR_NOT_FOUND;
    n_idx = (u16)(raw_idx - 1u);

    tok = hook_lock(ops);
    if (!st->nodes[n_idx].active || st->nodes[n_idx].gen != gen) {
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_NOT_FOUND;
    }
    if (caller_owner != S5M2_HOOK_OWNER_ANY && st->nodes[n_idx].owner_slot != caller_owner) {
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_ARG;
    }
    rc = hook_remove_node_locked(st, ops, n_idx);
    hook_clean_dc(ops, st, (u32)sizeof(*st));
    hook_unlock(ops, tok);
    return rc;
}

static inline u32 s5m2_hook_remove_owner(struct s5m2_hook_state *st,
                                         const struct s5m2_hook_ops *ops,
                                         u32 owner_slot)
{
    u32 tok, i, removed = 0u;
    if (!st || st->magic != S5M2_HOOK_MAGIC || !ops)
        return 0u;
    tok = hook_lock(ops);
    i = S5M2_HOOK_MAX_NODES;
    while (i > 0u) {
        i--;
        if (st->nodes[i].active &&
            (owner_slot == S5M2_HOOK_OWNER_ANY || st->nodes[i].owner_slot == owner_slot)) {
            if (hook_remove_node_locked(st, ops, (u16)i) == S5M2_HOOK_OK)
                removed++;
        }
    }
    hook_clean_dc(ops, st, (u32)sizeof(*st));
    hook_unlock(ops, tok);
    return removed;
}

static inline u32 s5m2_hook_remove_all(struct s5m2_hook_state *st, const struct s5m2_hook_ops *ops)
{
    return s5m2_hook_remove_owner(st, ops, S5M2_HOOK_OWNER_ANY);
}

static inline int s5m2_hook_get_stats(const struct s5m2_hook_state *st,
                                      const struct s5m2_hook_ops *ops,
                                      struct s5m2_hook_stats *out)
{
    u32 tok;
    if (!st || !out)
        return S5M2_HOOK_ERR_ARG;
    hook_mem_zero(out, (u64)sizeof(*out));
    tok = hook_lock(ops);
    if (st->magic != S5M2_HOOK_MAGIC) {
        hook_unlock(ops, tok);
        return S5M2_HOOK_ERR_STATE;
    }
    out->active_sites = st->active_sites;
    out->active_nodes = st->active_nodes;
    out->cave_regions = st->caves.region_count;
    out->cave_chunks_used = st->caves.chunks_used;
    out->cave_bytes_used = st->caves.bytes_used;
    out->hook_installs = st->hook_installs;
    out->hook_removes = st->hook_removes;
    out->rejected_unsafe = st->rejected_unsafe;
    out->rejected_guarded = st->rejected_guarded;
    hook_unlock(ops, tok);
    return S5M2_HOOK_OK;
}

static inline int s5m2_hook_get_orig_insn(const struct s5m2_hook_state *st, u64 va, u32 *out_insn)
{
    u32 i;
    if (!out_insn)
        return 0;
    if (st && st->magic == S5M2_HOOK_MAGIC) {
        for (i = 0u; i < S5M2_HOOK_MAX_SITES; i++) {
            if (st->sites[i].active && st->sites[i].target_va == va) {
                *out_insn = st->sites[i].orig_insn;
                return 1;
            }
        }
    }
    *out_insn = *(const volatile u32 *)va;
    return 0;
}

static inline u32 s5m2_hook_owner_count(const struct s5m2_hook_state *st, u32 owner_slot)
{
    u32 i, cnt = 0u;
    if (!st || st->magic != S5M2_HOOK_MAGIC)
        return 0u;
    for (i = 0u; i < S5M2_HOOK_MAX_NODES; i++) {
        if (st->nodes[i].active && st->nodes[i].owner_slot == owner_slot)
            cnt++;
    }
    return cnt;
}

static inline int s5m2_hook_overlaps_site(const struct s5m2_hook_state *st, u64 va, u32 len)
{
    u32 i;
    if (!st || st->magic != S5M2_HOOK_MAGIC || len == 0u)
        return 0;
    for (i = 0u; i < S5M2_HOOK_MAX_SITES; i++) {
        if (st->sites[i].active) {
            u64 lo = st->sites[i].target_va;
            u64 hi = lo + 4ULL;
            if (va < hi && (va + (u64)len) > lo)
                return 1;
        }
    }
    return 0;
}

/* ---- Pre-Flight Component Range & Multi-Point Fingerprint Verifier ---- */

static inline const struct s5m2_comp_desc *s5m2_find_comp(u32 comp_id,
                                                          const struct s5m2_comp_desc *custom,
                                                          u32 ncustom)
{
    static const struct s5m2_comp_desc k_v37_comps[4] = {
        { S5M2_COMP_05_PROGRAM,     0x001A5200u, 0x10F926000ULL, 0u, 0xD53800A0u },
        { S5M2_COMP_06_COMPRESS_PR, 0x0225C580u, 0x11CA36000ULL, 0u, 0xD5033BBFu },
        { S5M2_COMP_07_POSTBOOT1,   0x0063FE00u, 0x11EDB6000ULL, 0u, 0x913E4210u },
        { S5M2_COMP_27_OSDDATA,     0x00F94268u, 0x11FDD6000ULL, 0u, 0x00000001u },
    };
    const struct s5m2_comp_desc *tbl = custom ? custom : k_v37_comps;
    u32 n = custom ? ncustom : 4u;
    u32 i;
    for (i = 0u; i < n; i++) {
        if (tbl[i].comp_id == comp_id)
            return &tbl[i];
    }
    return 0;
}

static inline int s5m2_get_component_range(u32 comp_id, u64 *out_base, u32 *out_size,
                                           const struct s5m2_comp_desc *custom, u32 ncustom)
{
    const struct s5m2_comp_desc *d = s5m2_find_comp(comp_id, custom, ncustom);
    u32 word;
    if (!d)
        return -1;
    word = *(const volatile u32 *)(d->base_va + (u64)d->anchor_off);
    if (word != d->anchor_insn)
        return -2;
    if (out_base)
        *out_base = d->base_va;
    if (out_size)
        *out_size = d->size;
    return 0;
}

static inline int s5m2_verify_fingerprints(const struct s5m2_hook_state *st,
                                           u32 comp_id,
                                           const struct s5m2_insn_fp *fps,
                                           u32 count,
                                           const struct s5m2_comp_desc *custom,
                                           u32 ncustom)
{
    const struct s5m2_comp_desc *d = 0;
    u32 k;

    if (!fps || count == 0u)
        return -1;
    if (comp_id != S5M2_COMP_ANY) {
        d = s5m2_find_comp(comp_id, custom, ncustom);
        if (!d)
            return -2;
        if (*(const volatile u32 *)(d->base_va + (u64)d->anchor_off) != d->anchor_insn)
            return -3;
    }

    for (k = 0u; k < count; k++) {
        u64 va = fps[k].va;
        u32 mask, actual = 0u;
        if (d) {
            if (va < 0x100000000ULL)
                va = d->base_va + va;
            if (va < d->base_va || d->size < 4u || va > d->base_va + (u64)d->size - 4ULL)
                return -(100 + (int)k);
        } else if (va < 0x100000000ULL) {
            return -(100 + (int)k);
        }
        if ((va & 3ULL) != 0ULL)
            return -(100 + (int)k);
        (void)s5m2_hook_get_orig_insn(st, va, &actual);
        mask = fps[k].mask ? fps[k].mask : 0xFFFFFFFFu;
        if ((actual & mask) != (fps[k].expected_insn & mask))
            return -(100 + (int)k);
    }
    return 0;
}

#endif /* S5M2_HOOK_H */
