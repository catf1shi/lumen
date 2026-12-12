/* mods/sd_loader/s5m2_heap.h -- Managed wholesale DRAM heap backed by RTOS SMU.
 *
 * Allocates a single contiguous 16 MiB slab from the official S5M2 V3.7 SMU pool
 * (eSMU_ATR_NORMAL=1, forward location=0x400) lazily on first use, translates PA
 * into cached Normal-WB VA, and slices it via 64-byte aligned Best-Fit with
 * neighbor coalescing and per-plugin owner accounting.
 *
 * All block headers live in external Tier-2 metadata (S5M2_HEAP_META_VA @
 * 0x102A50000) completely outside the SMU slab so payload overruns cannot
 * corrupt allocator state. An 'S5HP' magic guard preserves active allocations
 * across warm restarts / secondary DFS_Mount calls as long as SMU still holds
 * the exact same valid slab.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_HEAP_H
#define S5M2_HEAP_H

#include "core_api.h"

#define S5M2_HEAP_MAGIC      0x50483553u /* "S5HP" */
#define S5M2_HEAP_VER        1u
#define S5M2_HEAP_ALIGN      64u
#define S5M2_HEAP_SLAB_SIZE  (16u * 1024u * 1024u)
#define S5M2_HEAP_MAX_BLOCKS 512u
#define S5M2_HEAP_MAX_OWNERS 16u
#define S5M2_HEAP_OWNER_ANY  0xFFFFFFFFu

#define S5M2_HEAP_BLK_UNUSED 0u
#define S5M2_HEAP_BLK_FREE   1u
#define S5M2_HEAP_BLK_USED   2u

#define S5M2_SMU_ATR_NORMAL  1u
#define S5M2_SMU_LOC_FORWARD 0x400u

struct s5m2_heap_block {
    u64 offset;
    u64 size;
    u32 owner_slot;
    u32 state;
    u64 reserved;
};

struct s5m2_heap_state {
    u32 magic;
    u32 ver;
    u32 block_count;
    u32 active_blocks;
    u32 total_allocs;
    u32 total_frees;
    u32 reused_count;
    u32 reserved0;
    u64 smu_id;
    u64 slab_pa;
    u64 slab_va;
    u64 slab_size;
    u64 used_bytes;
    u64 peak_bytes;
    u64 owner_bytes[S5M2_HEAP_MAX_OWNERS];
    struct s5m2_heap_block blocks[S5M2_HEAP_MAX_BLOCKS];
};

struct s5m2_heap_ops {
    int  (*is_ready)(void);
    u64  (*smu_alloc)(u32 size, u32 attr, u32 loc);
    i64  (*smu_release)(u64 smu_id);
    u32  (*smu_is_valid)(u64 smu_id);
    u64  (*smu_get_pa)(u64 smu_id);
    u64  (*smu_get_size)(u64 smu_id);
    u64  (*pa_to_cached_va)(u64 pa, u32 warn);
    int  (*validate_va_pa)(u64 va, u64 pa, u64 size);
    u32  (*lock)(void);
    void (*unlock)(u32 token);
    void (*clean_dcache)(const void *va, u32 len);
};

static void heap_mem_zero(void *dst, u64 n)
{
    volatile u8 *d = (volatile u8 *)dst;
    u64 i;
    for (i = 0ULL; i < n; i++)
        d[i] = 0u;
}

static u32 heap_lock(const struct s5m2_heap_ops *ops)
{
    if (ops && ops->lock)
        return ops->lock();
    return 0u;
}

static void heap_unlock(const struct s5m2_heap_ops *ops, u32 token)
{
    if (ops && ops->unlock)
        ops->unlock(token);
}

static void heap_flush_meta(const struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops)
{
    if (ops && ops->clean_dcache)
        ops->clean_dcache(st, (u32)sizeof(*st));
}

static int heap_handle_bad(u64 val)
{
    return val == 0ULL || (val >> 48) == 0xFFFFULL;
}

static void heap_reset_state(struct s5m2_heap_state *st)
{
    heap_mem_zero(st, (u64)sizeof(*st));
    st->magic = S5M2_HEAP_MAGIC;
    st->ver = S5M2_HEAP_VER;
}

/* Attach at Core startup: reuse existing slab across warm restarts/re-entry if SMU still owns it. */
static int s5m2_heap_attach(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops)
{
    u64 cand_id = 0ULL, cand_pa = 0ULL, cand_va = 0ULL, cand_sz = 0ULL;
    u32 tok;
    int can_reuse = 0;

    if (!st || !ops)
        return -1;

    tok = heap_lock(ops);
    if (st->magic == S5M2_HEAP_MAGIC && st->ver == S5M2_HEAP_VER && st->smu_id != 0ULL &&
        st->slab_va != 0ULL && st->slab_size >= (u64)S5M2_HEAP_SLAB_SIZE &&
        st->block_count > 0u && st->block_count <= S5M2_HEAP_MAX_BLOCKS) {
        cand_id = st->smu_id;
        cand_pa = st->slab_pa;
        cand_va = st->slab_va;
        cand_sz = st->slab_size;
        can_reuse = 1;
    }
    heap_unlock(ops, tok);

    if (can_reuse) {
        int smu_ok = 0;
        if (ops->is_ready && ops->is_ready() &&
            ops->smu_is_valid && ops->smu_is_valid(cand_id) != 0u &&
            ops->smu_get_pa && ops->smu_get_size && ops->pa_to_cached_va) {
            u64 live_pa = ops->smu_get_pa(cand_id);
            u64 live_sz = ops->smu_get_size(cand_id);
            u64 live_va = ops->pa_to_cached_va(live_pa, 0u);
            if (!heap_handle_bad(live_pa) && !heap_handle_bad(live_sz) &&
                live_pa == cand_pa && live_sz >= cand_sz && live_va == cand_va &&
                (!ops->validate_va_pa || ops->validate_va_pa(live_va, live_pa, cand_sz))) {
                smu_ok = 1;
            }
        }
        if (smu_ok) {
            tok = heap_lock(ops);
            if (st->magic == S5M2_HEAP_MAGIC && st->smu_id == cand_id)
                st->reused_count++;
            heap_unlock(ops, tok);
            heap_flush_meta(st, ops);
            return 1;
        }
    }

    tok = heap_lock(ops);
    heap_reset_state(st);
    heap_unlock(ops, tok);
    heap_flush_meta(st, ops);
    return 0;
}

static int s5m2_heap_ensure_slab(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops)
{
    u64 new_id, pa, sz, va;
    u32 tok;
    int already = 0;

    if (!st || !ops || !ops->is_ready || !ops->smu_alloc || !ops->smu_release ||
        !ops->smu_is_valid || !ops->smu_get_pa || !ops->smu_get_size || !ops->pa_to_cached_va)
        return -1;

    tok = heap_lock(ops);
    if (st->magic == S5M2_HEAP_MAGIC && st->ver == S5M2_HEAP_VER &&
        st->smu_id != 0ULL && st->slab_va != 0ULL && st->slab_size >= (u64)S5M2_HEAP_SLAB_SIZE &&
        st->block_count > 0u) {
        already = 1;
    }
    heap_unlock(ops, tok);
    if (already)
        return 0;

    if (!ops->is_ready())
        return -2;

    new_id = ops->smu_alloc(S5M2_HEAP_SLAB_SIZE, S5M2_SMU_ATR_NORMAL, S5M2_SMU_LOC_FORWARD);
    if (heap_handle_bad(new_id))
        return -3;
    if (ops->smu_is_valid(new_id) == 0u) {
        (void)ops->smu_release(new_id);
        return -4;
    }

    pa = ops->smu_get_pa(new_id);
    sz = ops->smu_get_size(new_id);
    if (heap_handle_bad(pa) || heap_handle_bad(sz) || sz < (u64)S5M2_HEAP_SLAB_SIZE) {
        (void)ops->smu_release(new_id);
        return -5;
    }

    va = ops->pa_to_cached_va(pa, 0u);
    if (va == 0ULL || (va & (u64)(S5M2_HEAP_ALIGN - 1u)) != 0ULL ||
        (ops->validate_va_pa && !ops->validate_va_pa(va, pa, (u64)S5M2_HEAP_SLAB_SIZE))) {
        (void)ops->smu_release(new_id);
        return -6;
    }

    tok = heap_lock(ops);
    if (st->magic == S5M2_HEAP_MAGIC && st->smu_id != 0ULL) {
        heap_unlock(ops, tok);
        (void)ops->smu_release(new_id);
        return 0;
    }
    if (st->magic != S5M2_HEAP_MAGIC || st->ver != S5M2_HEAP_VER)
        heap_reset_state(st);
    st->smu_id = new_id;
    st->slab_pa = pa;
    st->slab_va = va;
    st->slab_size = (u64)S5M2_HEAP_SLAB_SIZE;
    st->used_bytes = 0ULL;
    st->active_blocks = 0u;
    st->block_count = 1u;
    st->blocks[0].offset = 0ULL;
    st->blocks[0].size = (u64)S5M2_HEAP_SLAB_SIZE;
    st->blocks[0].owner_slot = S5M2_HEAP_OWNER_ANY;
    st->blocks[0].state = S5M2_HEAP_BLK_FREE;
    st->blocks[0].reserved = 0ULL;
    heap_unlock(ops, tok);

    heap_flush_meta(st, ops);
    return 0;
}

static void heap_remove_block_at(struct s5m2_heap_state *st, u32 idx)
{
    u32 i;
    for (i = idx; i + 1u < st->block_count; i++)
        st->blocks[i] = st->blocks[i + 1u];
    st->block_count--;
    heap_mem_zero(&st->blocks[st->block_count], (u64)sizeof(st->blocks[0]));
}

static void heap_coalesce_around(struct s5m2_heap_state *st, u32 idx)
{
    if (idx + 1u < st->block_count &&
        st->blocks[idx].state == S5M2_HEAP_BLK_FREE &&
        st->blocks[idx + 1u].state == S5M2_HEAP_BLK_FREE) {
        st->blocks[idx].size += st->blocks[idx + 1u].size;
        heap_remove_block_at(st, idx + 1u);
    }
    if (idx > 0u &&
        st->blocks[idx - 1u].state == S5M2_HEAP_BLK_FREE &&
        st->blocks[idx].state == S5M2_HEAP_BLK_FREE) {
        st->blocks[idx - 1u].size += st->blocks[idx].size;
        heap_remove_block_at(st, idx);
    }
}

static void *s5m2_heap_alloc(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops,
                             u32 owner_slot, u64 size, u32 flags)
{
    u64 aligned, best_sz = ~(u64)0ULL, alloc_va = 0ULL;
    u32 tok, i, best_idx = S5M2_HEAP_MAX_BLOCKS;

    if (!st || !ops || size == 0ULL)
        return (void *)0;
    if (size > (u64)S5M2_HEAP_SLAB_SIZE)
        return (void *)0;

    aligned = (size + (u64)(S5M2_HEAP_ALIGN - 1u)) & ~((u64)(S5M2_HEAP_ALIGN - 1u));
    if (aligned == 0ULL || aligned > (u64)S5M2_HEAP_SLAB_SIZE)
        return (void *)0;

    if (s5m2_heap_ensure_slab(st, ops) != 0)
        return (void *)0;

    tok = heap_lock(ops);
    if (st->magic != S5M2_HEAP_MAGIC || st->smu_id == 0ULL || st->slab_va == 0ULL) {
        heap_unlock(ops, tok);
        return (void *)0;
    }
    for (i = 0u; i < st->block_count; i++) {
        if (st->blocks[i].state == S5M2_HEAP_BLK_FREE &&
            st->blocks[i].size >= aligned &&
            st->blocks[i].size < best_sz) {
            best_sz = st->blocks[i].size;
            best_idx = i;
            if (best_sz == aligned)
                break;
        }
    }
    if (best_idx >= st->block_count) {
        heap_unlock(ops, tok);
        return (void *)0;
    }

    if (best_sz - aligned >= (u64)S5M2_HEAP_ALIGN && st->block_count < S5M2_HEAP_MAX_BLOCKS) {
        u32 j;
        for (j = st->block_count; j > best_idx + 1u; j--)
            st->blocks[j] = st->blocks[j - 1u];
        st->blocks[best_idx + 1u].offset = st->blocks[best_idx].offset + aligned;
        st->blocks[best_idx + 1u].size = best_sz - aligned;
        st->blocks[best_idx + 1u].owner_slot = S5M2_HEAP_OWNER_ANY;
        st->blocks[best_idx + 1u].state = S5M2_HEAP_BLK_FREE;
        st->blocks[best_idx + 1u].reserved = 0ULL;
        st->blocks[best_idx].size = aligned;
        st->block_count++;
    }

    st->blocks[best_idx].state = S5M2_HEAP_BLK_USED;
    st->blocks[best_idx].owner_slot = owner_slot;
    alloc_va = st->slab_va + st->blocks[best_idx].offset;
    st->used_bytes += st->blocks[best_idx].size;
    if (st->used_bytes > st->peak_bytes)
        st->peak_bytes = st->used_bytes;
    st->active_blocks++;
    st->total_allocs++;
    if (owner_slot < S5M2_HEAP_MAX_OWNERS)
        st->owner_bytes[owner_slot] += st->blocks[best_idx].size;
    heap_unlock(ops, tok);

    if ((flags & S5M2_HEAP_ZERO) != 0u) {
        heap_mem_zero((void *)alloc_va, aligned);
        if (ops->clean_dcache)
            ops->clean_dcache((const void *)alloc_va, (u32)aligned);
    }
    heap_flush_meta(st, ops);
    return (void *)alloc_va;
}

static int s5m2_heap_free(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops,
                          u32 caller_owner, void *ptr)
{
    u64 addr = (u64)ptr, off;
    u32 tok, i;

    if (!st || !ops || !ptr)
        return -1;
    if ((addr & (u64)(S5M2_HEAP_ALIGN - 1u)) != 0ULL)
        return -2;

    tok = heap_lock(ops);
    if (st->magic != S5M2_HEAP_MAGIC || st->smu_id == 0ULL || st->slab_va == 0ULL ||
        addr < st->slab_va || addr >= st->slab_va + st->slab_size) {
        heap_unlock(ops, tok);
        return -3;
    }

    off = addr - st->slab_va;
    for (i = 0u; i < st->block_count; i++) {
        if (st->blocks[i].offset == off) {
            u64 bsz;
            u32 owner;
            if (st->blocks[i].state != S5M2_HEAP_BLK_USED) {
                heap_unlock(ops, tok);
                return -4;
            }
            owner = st->blocks[i].owner_slot;
            if (caller_owner != S5M2_HEAP_OWNER_ANY && owner != caller_owner) {
                heap_unlock(ops, tok);
                return -5;
            }
            bsz = st->blocks[i].size;
            st->blocks[i].state = S5M2_HEAP_BLK_FREE;
            st->blocks[i].owner_slot = S5M2_HEAP_OWNER_ANY;
            if (st->used_bytes >= bsz)
                st->used_bytes -= bsz;
            else
                st->used_bytes = 0ULL;
            if (st->active_blocks > 0u)
                st->active_blocks--;
            st->total_frees++;
            if (owner < S5M2_HEAP_MAX_OWNERS) {
                if (st->owner_bytes[owner] >= bsz)
                    st->owner_bytes[owner] -= bsz;
                else
                    st->owner_bytes[owner] = 0ULL;
            }
            heap_coalesce_around(st, i);
            heap_unlock(ops, tok);
            heap_flush_meta(st, ops);
            return 0;
        }
    }

    heap_unlock(ops, tok);
    return -6;
}

static u32 s5m2_heap_free_owner(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops,
                                u32 owner_slot)
{
    u32 tok, i, w = 0u, freed = 0u;

    if (!st || !ops)
        return 0u;

    tok = heap_lock(ops);
    if (st->magic != S5M2_HEAP_MAGIC || st->smu_id == 0ULL || st->block_count == 0u) {
        heap_unlock(ops, tok);
        return 0u;
    }

    for (i = 0u; i < st->block_count; i++) {
        if (st->blocks[i].state == S5M2_HEAP_BLK_USED &&
            st->blocks[i].owner_slot == owner_slot) {
            u64 bsz = st->blocks[i].size;
            st->blocks[i].state = S5M2_HEAP_BLK_FREE;
            st->blocks[i].owner_slot = S5M2_HEAP_OWNER_ANY;
            if (st->used_bytes >= bsz)
                st->used_bytes -= bsz;
            else
                st->used_bytes = 0ULL;
            if (st->active_blocks > 0u)
                st->active_blocks--;
            st->total_frees++;
            freed++;
        }
    }
    if (owner_slot < S5M2_HEAP_MAX_OWNERS)
        st->owner_bytes[owner_slot] = 0ULL;

    /* Single-pass compact adjacent free blocks */
    for (i = 0u; i < st->block_count; i++) {
        if (w > 0u &&
            st->blocks[w - 1u].state == S5M2_HEAP_BLK_FREE &&
            st->blocks[i].state == S5M2_HEAP_BLK_FREE) {
            st->blocks[w - 1u].size += st->blocks[i].size;
        } else {
            if (w != i)
                st->blocks[w] = st->blocks[i];
            w++;
        }
    }
    for (i = w; i < st->block_count; i++)
        heap_mem_zero(&st->blocks[i], (u64)sizeof(st->blocks[0]));
    st->block_count = w;
    heap_unlock(ops, tok);

    if (freed > 0u)
        heap_flush_meta(st, ops);
    return freed;
}

static int s5m2_heap_release_if_empty(struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops)
{
    u64 rel_id = 0ULL;
    u32 tok;

    if (!st || !ops || !ops->smu_release)
        return -1;

    tok = heap_lock(ops);
    if (st->magic == S5M2_HEAP_MAGIC && st->smu_id != 0ULL &&
        st->active_blocks == 0u && st->used_bytes == 0ULL) {
        rel_id = st->smu_id;
        st->smu_id = 0ULL;
        st->slab_pa = 0ULL;
        st->slab_va = 0ULL;
        st->slab_size = 0ULL;
        st->block_count = 0u;
        heap_mem_zero(st->blocks, (u64)sizeof(st->blocks));
    }
    heap_unlock(ops, tok);

    if (rel_id == 0ULL)
        return 0;

    (void)ops->smu_release(rel_id);
    heap_flush_meta(st, ops);
    return 1;
}

static int s5m2_heap_get_stats(const struct s5m2_heap_state *st, const struct s5m2_heap_ops *ops,
                               struct s5m2_heap_stats *out)
{
    u32 tok, i;
    u64 max_free = 0ULL;
    u32 free_cnt = 0u;

    if (!st || !ops || !out)
        return -1;
    heap_mem_zero(out, (u64)sizeof(*out));

    tok = heap_lock(ops);
    if (st->magic != S5M2_HEAP_MAGIC) {
        heap_unlock(ops, tok);
        return -2;
    }
    out->slab_va = st->slab_va;
    out->slab_pa = st->slab_pa;
    out->slab_size = st->slab_size;
    out->used_bytes = st->used_bytes;
    out->peak_bytes = st->peak_bytes;
    out->smu_id = st->smu_id;
    out->active_blocks = st->active_blocks;
    out->reused_count = st->reused_count;
    for (i = 0u; i < st->block_count; i++) {
        if (st->blocks[i].state == S5M2_HEAP_BLK_FREE) {
            free_cnt++;
            if (st->blocks[i].size > max_free)
                max_free = st->blocks[i].size;
        }
    }
    out->free_blocks = free_cnt;
    out->largest_free = max_free;
    heap_unlock(ops, tok);
    return 0;
}

#endif /* S5M2_HEAP_H */
