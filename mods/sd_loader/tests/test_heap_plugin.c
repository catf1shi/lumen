/* mods/sd_loader/test_heap_plugin.c -- L3 verification plugin for P0.1 + P1.1 + P3.1.
 *
 * Exercises:
 *   - LMOD v2 R_AARCH64_ABS64 static pointer relocation across function/rodata/bss
 *   - Core ABI v4 register_deinit(DEINIT_POWER_OFF) callback -> writes 'DEIN' + reason to persist_va
 *   - Core ABI v3 lazy 16 MiB SMU slab allocation, alignment, zeroing, Best-Fit coalescing,
 *     and retained 1 MiB slab buffer verified across same-boot re-entry ('S5HP' guard)
 */
#include "../core_api.h"

#define HEAPTS_MAGIC 0x50333148u /* "H13P" */
#define DEIN_MAGIC   0x4E494544u /* "DEIN" */
#define MIB (1024ULL * 1024ULL)

static volatile u64 s_kept_ptr = 0ULL;
static volatile u32 s_kept_size = 0u;
static volatile u32 s_entry_runs = 0u;
static const struct s5m2_core_api *s_saved_api = 0;
static u64 s_bss_probe = 0ULL;

static const char k_reloc_tag[] = "ABS64_OK";
static const char k_reloc_tag2[] = "OTHER";

static u32 reloc_probe_fn(u32 x)
{
    return x ^ 0x5A5Au;
}

static u32 reloc_probe_fn2(u32 x)
{
    return x ^ 0xA5A5u;
}

struct reloc_ptrs {
    u32 (*fn)(u32);
    const char *str;
    u64 *bss_slot;
};

static u64 s_bss_probe2 = 0ULL;
static volatile u32 s_reloc_idx = 0u;
static const struct reloc_ptrs k_reloc_ptrs[2] = {
    { .fn = reloc_probe_fn, .str = k_reloc_tag, .bss_slot = &s_bss_probe },
    { .fn = reloc_probe_fn2, .str = k_reloc_tag2, .bss_slot = &s_bss_probe2 },
};

static void wr32_v(u64 addr, u32 v)
{
    *(volatile u32 *)addr = v;
}

static u32 rd32_v(u64 addr)
{
    return *(const volatile u32 *)addr;
}

static void on_deinit(u32 reason)
{
    if (s_saved_api && s_saved_api->persist_va != 0ULL && s_saved_api->persist_size >= 16u) {
        if (reason == S5M2_DEINIT_PRE_FLUSH) {
            wr32_v(s_saved_api->persist_va + 12ULL, 0x46455250u); /* "PREF" */
        } else {
            wr32_v(s_saved_api->persist_va + 0ULL, DEIN_MAGIC);
            wr32_v(s_saved_api->persist_va + 4ULL, reason);
            wr32_v(s_saved_api->persist_va + 8ULL, s_entry_runs);
        }
        if (s_saved_api->clean_dcache)
            s_saved_api->clean_dcache((const void *)s_saved_api->persist_va, 16u);
    }
}

int mod_main(const struct s5m2_core_api *api)
{
    struct s5m2_heap_stats st;
    void *p_a, *p_b, *p_c, *p_d, *p_e, *p_keep;
    u64 va;

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 4u)
        return -1;
    if (!api->heap_alloc || !api->heap_free || !api->heap_free_owner ||
        !api->heap_get_stats || !api->register_deinit)
        return -2;

    /* Verify R_AARCH64_ABS64 relocated pointers resolve to current load_va */
    {
        const struct reloc_ptrs *rp = &k_reloc_ptrs[s_reloc_idx & 1u];
        if (!rp->fn || !rp->str || !rp->bss_slot)
            return -3;
        if (rp->fn(0x1234u) != (0x1234u ^ 0x5A5Au))
            return -4;
        if (rp->str[0] != 'A' || rp->str[6] != 'O' || rp->str[7] != 'K')
            return -5;
        *rp->bss_slot = 0xCAFEBABE12345678ULL;
        if (s_bss_probe != 0xCAFEBABE12345678ULL)
            return -6;
    }

    s_saved_api = api;
    s_entry_runs++;
    if (api->register_deinit(on_deinit) != 0)
        return -7;

    /* Re-entry path (same-boot secondary DFS_Mount call with 'S5HP' preserved) */
    if (s_kept_ptr != 0ULL) {
        if (s_kept_size != (u32)(1ULL * MIB))
            return -20;
        if (rd32_v(s_kept_ptr) != HEAPTS_MAGIC ||
            rd32_v(s_kept_ptr + (u64)s_kept_size - 4ULL) != (HEAPTS_MAGIC ^ 0xA5A55A5Au))
            return -21;
        if (api->heap_get_stats(&st) != 0)
            return -22;
        if (st.reused_count < 1u || st.slab_size != 16ULL * MIB ||
            st.used_bytes != 1ULL * MIB || st.active_blocks != 1u)
            return -23;
        if (api->log_line)
            api->log_line("heapts warm ok");
        return 0;
    }

    /* 1. Multi-MiB allocations & zero-init checks */
    p_a = api->heap_alloc(4ULL * MIB, S5M2_HEAP_ZERO);
    p_b = api->heap_alloc(2ULL * MIB, 0u);
    p_c = api->heap_alloc(128ULL * 1024ULL, S5M2_HEAP_ZERO);
    if (!p_a || !p_b || !p_c)
        return -10;

    va = (u64)p_a;
    if ((va & 63ULL) != 0ULL || ((u64)p_b & 63ULL) != 0ULL || ((u64)p_c & 63ULL) != 0ULL)
        return -11;
    if (va < 0x120000000ULL || va >= 0x200000000ULL)
        return -12;
    if (rd32_v(va) != 0u || rd32_v(va + 4ULL * MIB - 4ULL) != 0u)
        return -13;

    /* 2. Multi-MiB cached write/readback across 4 MiB boundary */
    wr32_v(va, 0x11223344u);
    wr32_v(va + 2ULL * MIB, 0x55667788u);
    wr32_v(va + 4ULL * MIB - 4ULL, 0x99AABBCCu);
    if (api->clean_dcache)
        api->clean_dcache(p_a, (u32)(4ULL * MIB));
    if (rd32_v(va) != 0x11223344u ||
        rd32_v(va + 2ULL * MIB) != 0x55667788u ||
        rd32_v(va + 4ULL * MIB - 4ULL) != 0x99AABBCCu)
        return -14;

    /* 3. Free middle 2 MiB block, allocate two 1 MiB blocks inside hole (Best-Fit) */
    if (api->heap_free(p_b) != 0)
        return -15;
    if (api->heap_free(p_b) >= 0)
        return -16;

    p_d = api->heap_alloc(1ULL * MIB, S5M2_HEAP_ZERO);
    p_e = api->heap_alloc(1ULL * MIB, S5M2_HEAP_ZERO);
    if (!p_d || !p_e || p_d != p_b || (u64)p_e != (u64)p_b + 1ULL * MIB)
        return -17;

    /* 4. Free all temporary blocks -> verify coalescing back to 16 MiB free */
    if (api->heap_free(p_a) != 0 || api->heap_free(p_c) != 0 ||
        api->heap_free(p_d) != 0 || api->heap_free(p_e) != 0)
        return -18;
    if (api->heap_get_stats(&st) != 0)
        return -19;
    if (st.used_bytes != 0ULL || st.active_blocks != 0u || st.free_blocks != 1u ||
        st.largest_free != 16ULL * MIB)
        return -24;

    /* 5. Allocate retained 1 MiB buffer verified across re-entry / warm restart */
    p_keep = api->heap_alloc(1ULL * MIB, S5M2_HEAP_ZERO);
    if (!p_keep)
        return -25;
    va = (u64)p_keep;
    wr32_v(va, HEAPTS_MAGIC);
    wr32_v(va + 1ULL * MIB - 4ULL, HEAPTS_MAGIC ^ 0xA5A55A5Au);
    if (api->clean_dcache)
        api->clean_dcache(p_keep, (u32)(1ULL * MIB));
    s_kept_ptr = va;
    s_kept_size = (u32)(1ULL * MIB);

    if (api->heap_get_stats(&st) != 0)
        return -26;
    if (st.slab_size != 16ULL * MIB || st.used_bytes != 1ULL * MIB || st.active_blocks != 1u)
        return -27;

    if (api->log_line)
        api->log_line("heapts ok");
    (void)api->kv_set_u32("pass", 1u);
    (void)api->kv_set_u32("slab_va_hi", (u32)(st.slab_va >> 32));
    (void)api->kv_set_u32("slab_va_lo", (u32)(st.slab_va & 0xFFFFFFFFULL));
    (void)api->kv_set_u32("used", (u32)st.used_bytes);
    (void)api->kv_flush();
    return 0;
}
