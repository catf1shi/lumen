/* mods/sd_loader/s5m2_code_arena.h -- Tier-2 1.25 MiB RWX Code Arena + Resident Core Runtime.
 *
 * Manages the hardware-verified RWX Tier-2 plugin space as two non-adjacent free ranges
 * skipping the 256 KiB Core I/O staging buffer at 0x102AA0000:
 *   Seg 0: [0x102A60000, 0x102AA0000) ( 256 KiB)
 *   Seg 1: [0x102AE0000, 0x102BE0000) (1024 KiB)
 * Total: 1,280 KiB (1.25 MiB).
 *
 * Every allocation is 4 KiB page-aligned so AArch64 ADRP (pg_hi21) + :lo12: instructions
 * stay strictly position-independent at any dynamic load_va, while R_AARCH64_ABS64 slots
 * are patched fail-closed by adding load_va.
 *
 * The surrounding struct s5m2_core_rt lives at S5M2_CORE_RT_VA (0x102A55000, 44 KiB) so
 * active rollback records, deinit callbacks, and code-arena allocations survive same-boot
 * secondary DFS_Mount re-entries (which wipe LUMEN.LMD's .bss).
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_CODE_ARENA_H
#define S5M2_CODE_ARENA_H

#include "core_api.h"

#define S5M2_CORE_RT_MAGIC     0x52433553u /* "S5CR" */
#define S5M2_CORE_RT_VER       1u

#define S5M2_ARENA_MAGIC       0x41444353u /* "SCDA" */
#define S5M2_ARENA_ALIGN       4096ULL
#define S5M2_ARENA_SEG0_BASE   S5M2_PSLOT_BASE
#define S5M2_ARENA_SEG0_SIZE   (256ULL * 1024ULL)
#define S5M2_ARENA_SEG1_BASE   S5M2_LSLOT_BASE
#define S5M2_ARENA_SEG1_SIZE   (1024ULL * 1024ULL)
#define S5M2_ARENA_MAX_BLOCKS  64u

#define S5M2_ARENA_BLK_UNUSED  0u
#define S5M2_ARENA_BLK_FREE    1u
#define S5M2_ARENA_BLK_USED    2u

#define S5M2_ARENA_RB_MAX      512u
#define S5M2_ARENA_BACKUP_CAP  24576u

struct s5m2_arena_block {
    u64 base;
    u64 size;
    u32 owner_slot;
    u32 state;
};

struct s5m2_code_arena {
    u32 magic;
    u32 block_count;
    u32 active_blocks;
    u32 used_bytes;
    u32 total_bytes;
    u32 reserved;
    struct s5m2_arena_block blocks[S5M2_ARENA_MAX_BLOCKS];
};

struct core_rb_entry {
    u64 va;
    u32 len;
    u32 backup_off;
    u8 owner_slot;
    u8 is_zero;
    u8 pad[6];
};

struct core_deinit_entry {
    u64 fn_va;
    u32 owner_slot;
    u32 active;
};

struct core_gset_entry {
    u64 eep_va;
    u64 live_va;
    u32 custom_val;
    u32 fallback_val;
    u32 last_want;
    u32 flags;
    u16 width;
    u16 preserve_mask;
    u8  owner_slot;
    u8  active;
    u8  rsvd[2];
    char owner_ns[16];
    char kv_key[16];
};

struct core_service_entry {
    char name[16];
    u64 ptr_va;
    u32 owner_slot;
    u32 active;
};

struct s5m2_core_rt {
    u32 magic;
    u32 ver;
    u32 pwroff_hook_installed;
    u32 pwroff_in_progress;
    u32 pwroff_calls;
    u32 pwroff_last_mode;
    u32 pwroff_deinit_ran;
    u32 pwroff_rolled_patches;
    u32 pwroff_heap_freed;
    u32 rb_used;
    u32 backup_used;
    u32 kv_busy;
    u32 gsets_used;
    u32 gset_restored;
    u32 gset_synced;
    u32 gset_reverted;
    struct core_deinit_entry deinit[S5M2_CORE_MAX_PLUGINS];
    struct core_gset_entry gsets[S5M2_CORE_MAX_GSETS];
    struct core_service_entry services[S5M2_CORE_MAX_SERVICES];
    struct s5m2_code_arena arena;
    struct core_rb_entry rb[S5M2_ARENA_RB_MAX];
    u8 backup_pool[S5M2_ARENA_BACKUP_CAP];
};

static inline u64 arena_align_up(u64 v, u64 a)
{
    return (v + a - 1ULL) & ~(a - 1ULL);
}

static inline u32 arena_rd_le32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static inline u64 arena_rd_le64(const u8 *p)
{
    return (u64)arena_rd_le32(p) | ((u64)arena_rd_le32(p + 4) << 32);
}

static inline void arena_wr_le64(u8 *p, u64 v)
{
    u32 i;
    for (i = 0u; i < 8u; i++)
        p[i] = (u8)((v >> (i * 8u)) & 0xFFu);
}

static inline int s5m2_arena_find_slot(const struct s5m2_code_arena *a)
{
    u32 i;
    if (!a)
        return -1;
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        if (a->blocks[i].state == S5M2_ARENA_BLK_UNUSED)
            return (int)i;
    }
    return -1;
}

static inline void s5m2_arena_recount(struct s5m2_code_arena *a)
{
    u32 i, cnt = 0u, act = 0u, used = 0u;
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        if (a->blocks[i].state != S5M2_ARENA_BLK_UNUSED) {
            cnt++;
            if (a->blocks[i].state == S5M2_ARENA_BLK_USED) {
                act++;
                used += (u32)a->blocks[i].size;
            }
        }
    }
    a->block_count = cnt;
    a->active_blocks = act;
    a->used_bytes = used;
}

static inline void s5m2_arena_coalesce(struct s5m2_code_arena *a)
{
    u32 i, j;
    int merged;

    do {
        merged = 0;
        for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
            if (a->blocks[i].state != S5M2_ARENA_BLK_FREE || a->blocks[i].size == 0ULL)
                continue;
            for (j = 0u; j < S5M2_ARENA_MAX_BLOCKS; j++) {
                if (i == j || a->blocks[j].state != S5M2_ARENA_BLK_FREE || a->blocks[j].size == 0ULL)
                    continue;
                /* Adjacent ONLY when base+size strictly equals next base (never merges across 0x102AA0000 IO gap) */
                if (a->blocks[i].base + a->blocks[i].size == a->blocks[j].base) {
                    a->blocks[i].size += a->blocks[j].size;
                    a->blocks[j].base = 0ULL;
                    a->blocks[j].size = 0ULL;
                    a->blocks[j].owner_slot = 0u;
                    a->blocks[j].state = S5M2_ARENA_BLK_UNUSED;
                    merged = 1;
                    break;
                }
            }
            if (merged)
                break;
        }
    } while (merged);

    s5m2_arena_recount(a);
}

static inline void s5m2_arena_init_ranges(struct s5m2_code_arena *a,
                                          u64 seg0_base, u64 seg0_size,
                                          u64 seg1_base, u64 seg1_size)
{
    u32 i;
    if (!a)
        return;
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        a->blocks[i].base = 0ULL;
        a->blocks[i].size = 0ULL;
        a->blocks[i].owner_slot = 0u;
        a->blocks[i].state = S5M2_ARENA_BLK_UNUSED;
    }
    a->magic = S5M2_ARENA_MAGIC;
    a->reserved = 0u;
    a->total_bytes = 0u;
    if (seg0_size > 0ULL) {
        a->blocks[0].base = seg0_base;
        a->blocks[0].size = seg0_size;
        a->blocks[0].state = S5M2_ARENA_BLK_FREE;
        a->total_bytes += (u32)seg0_size;
    }
    if (seg1_size > 0ULL) {
        u32 idx = (seg0_size > 0ULL) ? 1u : 0u;
        a->blocks[idx].base = seg1_base;
        a->blocks[idx].size = seg1_size;
        a->blocks[idx].state = S5M2_ARENA_BLK_FREE;
        a->total_bytes += (u32)seg1_size;
    }
    s5m2_arena_recount(a);
}

static inline void s5m2_arena_init(struct s5m2_code_arena *a)
{
    s5m2_arena_init_ranges(a, S5M2_ARENA_SEG0_BASE, S5M2_ARENA_SEG0_SIZE,
                           S5M2_ARENA_SEG1_BASE, S5M2_ARENA_SEG1_SIZE);
}

static inline u64 s5m2_arena_alloc(struct s5m2_code_arena *a, u32 owner_slot, u64 raw_size)
{
    u64 need;
    u32 i;
    int best = -1;
    u64 best_sz = 0ULL;

    if (!a || a->magic != S5M2_ARENA_MAGIC || raw_size == 0ULL)
        return 0ULL;

    need = arena_align_up(raw_size, S5M2_ARENA_ALIGN);
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        if (a->blocks[i].state != S5M2_ARENA_BLK_FREE || a->blocks[i].size < need)
            continue;
        if (best < 0 || a->blocks[i].size < best_sz ||
            (a->blocks[i].size == best_sz && a->blocks[i].base < a->blocks[best].base)) {
            best = (int)i;
            best_sz = a->blocks[i].size;
        }
    }
    if (best < 0)
        return 0ULL;

    if (a->blocks[best].size > need) {
        int split = s5m2_arena_find_slot(a);
        if (split < 0)
            return 0ULL;
        a->blocks[split].base = a->blocks[best].base + need;
        a->blocks[split].size = a->blocks[best].size - need;
        a->blocks[split].owner_slot = 0u;
        a->blocks[split].state = S5M2_ARENA_BLK_FREE;
    }

    a->blocks[best].size = need;
    a->blocks[best].owner_slot = owner_slot;
    a->blocks[best].state = S5M2_ARENA_BLK_USED;
    s5m2_arena_recount(a);
    return a->blocks[best].base;
}

static inline int s5m2_arena_reserve_fixed(struct s5m2_code_arena *a, u32 owner_slot,
                                           u64 fixed_va, u64 raw_size)
{
    u64 req_start, req_end;
    u32 i;

    if (!a || a->magic != S5M2_ARENA_MAGIC || raw_size == 0ULL ||
        (fixed_va & (S5M2_ARENA_ALIGN - 1ULL)) != 0ULL)
        return 0;

    req_start = fixed_va;
    req_end = req_start + arena_align_up(raw_size, S5M2_ARENA_ALIGN);
    if (req_end < req_start)
        return 0;

    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        u64 b_start, b_end;
        u64 head_sz, tail_sz;

        if (a->blocks[i].state != S5M2_ARENA_BLK_FREE)
            continue;
        b_start = a->blocks[i].base;
        b_end = b_start + a->blocks[i].size;
        if (req_start < b_start || req_end > b_end)
            continue;

        head_sz = req_start - b_start;
        tail_sz = b_end - req_end;
        if (head_sz > 0ULL && s5m2_arena_find_slot(a) < 0)
            return 0;

        /* Temporarily take two slots if both head and tail remain */
        if (head_sz > 0ULL && tail_sz > 0ULL) {
            int s_head = s5m2_arena_find_slot(a);
            int s_tail = -1;
            if (s_head < 0)
                return 0;
            a->blocks[s_head].base = b_start;
            a->blocks[s_head].size = head_sz;
            a->blocks[s_head].owner_slot = 0u;
            a->blocks[s_head].state = S5M2_ARENA_BLK_FREE;
            s_tail = s5m2_arena_find_slot(a);
            if (s_tail < 0) {
                a->blocks[s_head].base = 0ULL;
                a->blocks[s_head].size = 0ULL;
                a->blocks[s_head].state = S5M2_ARENA_BLK_UNUSED;
                return 0;
            }
            a->blocks[s_tail].base = req_end;
            a->blocks[s_tail].size = tail_sz;
            a->blocks[s_tail].owner_slot = 0u;
            a->blocks[s_tail].state = S5M2_ARENA_BLK_FREE;
        } else if (head_sz > 0ULL) {
            int s_head = s5m2_arena_find_slot(a);
            if (s_head < 0)
                return 0;
            a->blocks[s_head].base = b_start;
            a->blocks[s_head].size = head_sz;
            a->blocks[s_head].owner_slot = 0u;
            a->blocks[s_head].state = S5M2_ARENA_BLK_FREE;
        } else if (tail_sz > 0ULL) {
            int s_tail = s5m2_arena_find_slot(a);
            if (s_tail < 0)
                return 0;
            a->blocks[s_tail].base = req_end;
            a->blocks[s_tail].size = tail_sz;
            a->blocks[s_tail].owner_slot = 0u;
            a->blocks[s_tail].state = S5M2_ARENA_BLK_FREE;
        }

        a->blocks[i].base = req_start;
        a->blocks[i].size = req_end - req_start;
        a->blocks[i].owner_slot = owner_slot;
        a->blocks[i].state = S5M2_ARENA_BLK_USED;
        s5m2_arena_recount(a);
        return 1;
    }
    return 0;
}

static inline u32 s5m2_arena_free_owner(struct s5m2_code_arena *a, u32 owner_slot)
{
    u32 i, freed = 0u;
    if (!a || a->magic != S5M2_ARENA_MAGIC)
        return 0u;
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        if (a->blocks[i].state == S5M2_ARENA_BLK_USED &&
            a->blocks[i].owner_slot == owner_slot) {
            a->blocks[i].state = S5M2_ARENA_BLK_FREE;
            a->blocks[i].owner_slot = 0u;
            freed++;
        }
    }
    if (freed > 0u)
        s5m2_arena_coalesce(a);
    return freed;
}

static inline u64 s5m2_arena_find_owner_base(const struct s5m2_code_arena *a, u32 owner_slot)
{
    u32 i;
    if (!a || a->magic != S5M2_ARENA_MAGIC)
        return 0ULL;
    for (i = 0u; i < S5M2_ARENA_MAX_BLOCKS; i++) {
        if (a->blocks[i].state == S5M2_ARENA_BLK_USED &&
            a->blocks[i].owner_slot == owner_slot)
            return a->blocks[i].base;
    }
    return 0ULL;
}

static inline int s5m2_arena_apply_relocs(u64 load_va, u32 code_size,
                                          const u8 *reloc_bytes, u32 reloc_count)
{
    u32 i;
    if (load_va == 0ULL || code_size < 8u || (code_size & 3u) != 0u)
        return -1;
    if (reloc_count == 0u)
        return 0;
    if (!reloc_bytes)
        return -1;

    /* Pass 1: fail-closed full validation before mutating any payload word */
    for (i = 0u; i < reloc_count; i++) {
        u32 off = arena_rd_le32(reloc_bytes + (u64)i * 4ULL);
        if ((off & 7u) != 0u || (u64)off + 8ULL > (u64)code_size)
            return -1;
    }

    /* Pass 2: add dynamic load_va to each R_AARCH64_ABS64 slot */
    for (i = 0u; i < reloc_count; i++) {
        u32 off = arena_rd_le32(reloc_bytes + (u64)i * 4ULL);
        u8 *slot_p = (u8 *)(load_va + (u64)off);
        u64 val = arena_rd_le64(slot_p);
        arena_wr_le64(slot_p, val + load_va);
    }
    return 0;
}

#endif /* S5M2_CODE_ARENA_H */
