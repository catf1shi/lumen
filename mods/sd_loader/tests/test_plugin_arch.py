"""mods/sd_loader/tests/test_plugin_arch.py -- Host unit tests for L2 Core, A/B KV, and LITE60 plugin."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HAS_CC = shutil.which("cc") is not None or shutil.which("clang") is not None
HAS_CLANG = shutil.which("clang") is not None

KV_HOST_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "s5m2_kv.h"

static u8 g_disk_a[S5M2_KV_WIRE_MAX];
static u32 g_len_a = 0;
static u8 g_disk_b[S5M2_KV_WIRE_MAX];
static u32 g_len_b = 0;
static u8 g_wire[S5M2_KV_WIRE_MAX];

static int mem_read(const char *path, void *dst, u32 max_len, u32 *out_len)
{
    if (strcmp(path, "\\LUMIX\\UD_A.BIN") == 0) {
        if (g_len_a == 0 || g_len_a > max_len) return -1;
        memcpy(dst, g_disk_a, g_len_a);
        *out_len = g_len_a;
        return 0;
    }
    if (strcmp(path, "\\LUMIX\\UD_B.BIN") == 0) {
        if (g_len_b == 0 || g_len_b > max_len) return -1;
        memcpy(dst, g_disk_b, g_len_b);
        *out_len = g_len_b;
        return 0;
    }
    return -1;
}

static int mem_write(const char *path, const void *src, u32 len)
{
    if (len > sizeof(g_disk_a)) return -1;
    if (strcmp(path, "\\LUMIX\\UD_A.BIN") == 0) {
        memcpy(g_disk_a, src, len);
        g_len_a = len;
        return 0;
    }
    if (strcmp(path, "\\LUMIX\\UD_B.BIN") == 0) {
        memcpy(g_disk_b, src, len);
        g_len_b = len;
        return 0;
    }
    return -1;
}

int main(void)
{
    struct s5m2_kv_store kv;
    u32 val = 0;
    const char *keep[1] = { "LITE60.LMD" };
    const char *keep2[2] = { "LITE60.LMD", "CINEA2.LMD" };

    /* 1. Fresh boot -> write gen=1 to slot A */
    s5m2_kv_init(&kv, mem_read, mem_write, g_wire, sizeof(g_wire));
    assert(kv.active_slot == 0u && kv.generation == 0u);
    assert(s5m2_kv_set_u32(&kv, "LITE60.LMD", "boot_cnt", 1u) == S5M2_KV_OK);
    assert(s5m2_kv_set_u32(&kv, "OLDMOD.LMD", "flag", 99u) == S5M2_KV_OK);
    assert(s5m2_kv_flush(&kv) == S5M2_KV_OK);
    assert(kv.active_slot == 1u && kv.generation == 1u && g_len_a > 0u && g_len_b == 0u);

    /* 2. Reboot -> reads A (gen=1), updates and flushes gen=2 to slot B */
    s5m2_kv_init(&kv, mem_read, mem_write, g_wire, sizeof(g_wire));
    assert(kv.active_slot == 1u && kv.generation == 1u);
    assert(s5m2_kv_get_u32(&kv, "lite60", "boot_cnt", &val) == S5M2_KV_OK && val == 1u);
    assert(s5m2_kv_set_u32(&kv, "LITE60.LMD", "boot_cnt", 2u) == S5M2_KV_OK);
    assert(s5m2_kv_flush(&kv) == S5M2_KV_OK);
    assert(kv.active_slot == 2u && kv.generation == 2u && g_len_b > 0u);

    /* 3. Simulate power loss corrupting slot B -> cleanly falls back to slot A (gen=1) */
    g_disk_b[g_len_b - 1u] ^= 0x55u;
    s5m2_kv_init(&kv, mem_read, mem_write, g_wire, sizeof(g_wire));
    assert(kv.active_slot == 1u && kv.generation == 1u && kv.load_ok_slots == 1u);
    assert(s5m2_kv_get_u32(&kv, "LITE60.LMD", "boot_cnt", &val) == S5M2_KV_OK && val == 1u);

    /* 4. Strategy A prune removes OLDMOD from BOTH slot A and slot B */
    assert(s5m2_kv_prune_disabled(&kv, keep, 1u) == 1);
    assert(kv.generation == 3u);
    /* Verify both slots on disk have 0 bytes of "oldmod" */
    assert(kv_validate_wire(g_disk_a, g_len_a, &val) && val == 3u);
    assert(kv_validate_wire(g_disk_b, g_len_b, &val) && val == 2u);
    /* Verify neither slot contains oldmod */
    assert(memmem(g_disk_a, g_len_a, "oldmod", 6) == NULL);
    assert(memmem(g_disk_b, g_len_b, "oldmod", 6) == NULL);

    /* 5. Two simultaneous plugins (LITE60 + CINEA2) in A/B KV */
    assert(s5m2_kv_set_u32(&kv, "CINEA2.LMD", "style_id", 0x1Du) == S5M2_KV_OK);
    assert(s5m2_kv_set_u32(&kv, "CINEA2.LMD", "boot_cnt", 1u) == S5M2_KV_OK);
    assert(s5m2_kv_flush(&kv) == S5M2_KV_OK);
    s5m2_kv_init(&kv, mem_read, mem_write, g_wire, sizeof(g_wire));
    assert(s5m2_kv_get_u32(&kv, "LITE60.LMD", "boot_cnt", &val) == S5M2_KV_OK && val == 1u);
    assert(s5m2_kv_get_u32(&kv, "CINEA2.LMD", "style_id", &val) == S5M2_KV_OK && val == 0x1Du);
    assert(s5m2_kv_prune_disabled(&kv, keep2, 2u) == 0);
    assert(s5m2_kv_prune_disabled(&kv, keep, 1u) == 1);
    s5m2_kv_init(&kv, mem_read, mem_write, g_wire, sizeof(g_wire));
    assert(s5m2_kv_get_u32(&kv, "LITE60.LMD", "boot_cnt", &val) == S5M2_KV_OK && val == 1u);
    assert(s5m2_kv_get_u32(&kv, "CINEA2.LMD", "style_id", &val) != S5M2_KV_OK);

    printf("KV host test OK\n");
    return 0;
}
"""

HEAP_HOST_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "s5m2_heap.h"

#define FAKE_PA_BASE 0x42D0E0000ULL
#define FAKE_VA_OFF  0x300000000ULL

static u8 g_fake_dram[32u * 1024u * 1024u] __attribute__((aligned(64)));
static struct s5m2_heap_state g_heap_meta;
static int g_smu_ready = 1;
static u64 g_smu_handle = 0ULL;
static u64 g_smu_alloc_calls = 0ULL;
static u64 g_smu_rel_calls = 0ULL;
static int g_force_alloc_err = 0;
static int g_force_bad_pa = 0;
static u32 g_lock_depth = 0u;

static int fake_ready(void) { return g_smu_ready; }

static u64 fake_smu_alloc(u32 size, u32 attr, u32 loc)
{
    assert(g_lock_depth == 0u);
    g_smu_alloc_calls++;
    assert(attr == S5M2_SMU_ATR_NORMAL);
    assert(loc == S5M2_SMU_LOC_FORWARD);
    if (g_force_alloc_err)
        return 0xFFFF0000000000F0ULL;
    assert(size <= sizeof(g_fake_dram));
    g_smu_handle = 0x1100000000001234ULL;
    return g_smu_handle;
}

static i64 fake_smu_release(u64 smu_id)
{
    assert(g_lock_depth == 0u);
    g_smu_rel_calls++;
    if (smu_id == g_smu_handle) {
        g_smu_handle = 0ULL;
        return 0;
    }
    return -1;
}

static u32 fake_smu_is_valid(u64 smu_id)
{
    return (g_smu_handle != 0ULL && smu_id == g_smu_handle) ? 1u : 0u;
}

static u64 fake_smu_get_pa(u64 smu_id)
{
    if (!fake_smu_is_valid(smu_id))
        return 0xFFFF0000000000FFULL;
    return g_force_bad_pa ? 0x100000000ULL : FAKE_PA_BASE;
}

static u64 fake_smu_get_size(u64 smu_id)
{
    if (!fake_smu_is_valid(smu_id))
        return 0xFFFF0000000000FFULL;
    return (u64)S5M2_HEAP_SLAB_SIZE;
}

static u64 fake_pa_to_cached_va(u64 pa, u32 warn)
{
    (void)warn;
    if (pa == FAKE_PA_BASE)
        return (u64)g_fake_dram;
    return pa - FAKE_VA_OFF;
}

static int fake_validate_va_pa(u64 va, u64 pa, u64 size)
{
    if (pa < FAKE_PA_BASE || pa + size > 0x600000000ULL)
        return 0;
    return va == (u64)g_fake_dram;
}

static u32 fake_lock(void)
{
    assert(g_lock_depth == 0u);
    g_lock_depth++;
    return 0xA5u;
}

static void fake_unlock(u32 tok)
{
    assert(tok == 0xA5u);
    assert(g_lock_depth == 1u);
    g_lock_depth--;
}

static void fake_clean_dcache(const void *va, u32 len)
{
    (void)va;
    (void)len;
}

static const struct s5m2_heap_ops g_ops = {
    .is_ready = fake_ready,
    .smu_alloc = fake_smu_alloc,
    .smu_release = fake_smu_release,
    .smu_is_valid = fake_smu_is_valid,
    .smu_get_pa = fake_smu_get_pa,
    .smu_get_size = fake_smu_get_size,
    .pa_to_cached_va = fake_pa_to_cached_va,
    .validate_va_pa = fake_validate_va_pa,
    .lock = fake_lock,
    .unlock = fake_unlock,
    .clean_dcache = fake_clean_dcache,
};

int main(void)
{
    struct s5m2_heap_stats st;
    u8 *p1, *p2, *p3, *p4, *p5, *p6;

    /* 1. Fail-closed checks before slab is acquired */
    assert(sizeof(struct s5m2_heap_state) <= S5M2_HEAP_META_SIZE);
    g_smu_ready = 0;
    assert(s5m2_heap_attach(&g_heap_meta, &g_ops) == 0);
    assert(s5m2_heap_alloc(&g_heap_meta, &g_ops, 0u, 1024u, 0u) == NULL);
    assert(g_smu_alloc_calls == 0ULL);

    g_smu_ready = 1;
    g_force_alloc_err = 1;
    assert(s5m2_heap_alloc(&g_heap_meta, &g_ops, 0u, 1024u, 0u) == NULL);
    assert(g_heap_meta.smu_id == 0ULL);
    g_force_alloc_err = 0;

    g_force_bad_pa = 1;
    assert(s5m2_heap_alloc(&g_heap_meta, &g_ops, 0u, 1024u, 0u) == NULL);
    assert(g_smu_handle == 0ULL && g_smu_rel_calls == 1ULL);
    g_force_bad_pa = 0;

    /* 2. Lazy 16 MiB slab alloc + S5M2_HEAP_ZERO + 64B align */
    memset(g_fake_dram, 0xCC, S5M2_HEAP_SLAB_SIZE);
    p1 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 0u, 4097u, S5M2_HEAP_ZERO);
    p2 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 1u, 1024u * 1024u, 0u);
    p3 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 0u, 512u * 1024u, S5M2_HEAP_ZERO);
    assert(p1 && p2 && p3);
    assert((((u64)p1) & 63ULL) == 0ULL);
    assert(p1[0] == 0u && p1[4096] == 0u && p1[4159] == 0u);

    /* Payload overrun immunity: fill entire p1 without touching external g_heap_meta */
    memset(p1, 0x77, 4160u);
    assert(g_heap_meta.magic == S5M2_HEAP_MAGIC);

    /* 3. Free p2 -> Best-Fit reuses 1 MiB hole; coalescing test */
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, S5M2_HEAP_OWNER_ANY, p2) == 0);
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, S5M2_HEAP_OWNER_ANY, p2) < 0); /* double free */
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, S5M2_HEAP_OWNER_ANY, p2 + 16u) < 0); /* unaligned */
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, 2u, p1) < 0); /* wrong owner */

    p4 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 2u, 256u * 1024u, S5M2_HEAP_ZERO);
    p5 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 2u, 768u * 1024u, S5M2_HEAP_ZERO);
    assert(p4 == p2 && p5 == p2 + 256u * 1024u);

    /* Coalesce left + right around p4/p5 + p1 + p3 */
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, 0u, p1) == 0);
    assert(s5m2_heap_free(&g_heap_meta, &g_ops, 0u, p3) == 0);
    assert(s5m2_heap_free_owner(&g_heap_meta, &g_ops, 2u) == 2u);
    assert(s5m2_heap_get_stats(&g_heap_meta, &g_ops, &st) == 0);
    assert(st.used_bytes == 0ULL && st.active_blocks == 0u && st.free_blocks == 1u);
    assert(st.largest_free == (u64)S5M2_HEAP_SLAB_SIZE);

    /* 4. 'S5HP' warm-reboot reuse guard */
    p6 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 3u, 2u * 1024u * 1024u, S5M2_HEAP_ZERO);
    assert(p6 != NULL);
    assert(s5m2_heap_attach(&g_heap_meta, &g_ops) == 1);
    assert(g_heap_meta.reused_count == 1u && g_heap_meta.active_blocks == 1u);

    /* Simulated cold SMU reset invalidates handle -> attaches cleanly from scratch */
    g_smu_handle = 0ULL;
    assert(s5m2_heap_attach(&g_heap_meta, &g_ops) == 0);
    assert(g_heap_meta.smu_id == 0ULL && g_heap_meta.active_blocks == 0u);

    /* 5. Allocate, reclaim by owner, release empty slab */
    p6 = (u8 *)s5m2_heap_alloc(&g_heap_meta, &g_ops, 4u, 8u * 1024u * 1024u, S5M2_HEAP_ZERO);
    assert(p6 != NULL && g_smu_handle != 0ULL);
    assert(s5m2_heap_free_owner(&g_heap_meta, &g_ops, 4u) == 1u);
    assert(s5m2_heap_release_if_empty(&g_heap_meta, &g_ops) == 1);
    assert(g_smu_handle == 0ULL && g_heap_meta.smu_id == 0ULL);

    printf("Heap host test OK\n");
    return 0;
}
"""


class KvHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_ab_pingpong_fallback_and_strategy_a_prune(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_kv.c"
            exe = td_p / "test_kv"
            src.write_text(KV_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "mods/sd_loader"),
                 str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("KV host test OK", res.stdout)


class HeapHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_smu_managed_heap_lifecycle_and_s5hp_guard(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_heap.c"
            exe = td_p / "test_heap"
            src.write_text(HEAP_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "mods/sd_loader"),
                 str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("Heap host test OK", res.stdout)


ARENA_HOST_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "s5m2_code_arena.h"
#include "lmod_check.h"

static u32 g_deinit_order[16];
static u32 g_deinit_reasons[16];
static u32 g_deinit_cnt = 0u;

static void deinit_a(u32 reason) {
    g_deinit_order[g_deinit_cnt] = 1u;
    g_deinit_reasons[g_deinit_cnt] = reason;
    g_deinit_cnt++;
}
static void deinit_b(u32 reason) {
    g_deinit_order[g_deinit_cnt] = 2u;
    g_deinit_reasons[g_deinit_cnt] = reason;
    g_deinit_cnt++;
}

int main(void)
{
    struct s5m2_core_rt rt;
    struct s5m2_code_arena *a = &rt.arena;
    u64 vas[12];
    u64 p_big, p_mid, p_fail, p_reuse;
    u8 blob[64];
    u8 reloc_bad[8];
    u8 reloc_good[8];
    u32 i;

    /* Struct budget sanity checks */
    assert(sizeof(struct s5m2_core_rt) <= S5M2_CORE_RT_SIZE);
    assert(sizeof(struct s5m2_core_ledger) <= 16384u);

    memset(&rt, 0, sizeof(rt));
    rt.magic = S5M2_CORE_RT_MAGIC;
    rt.ver = S5M2_CORE_RT_VER;
    s5m2_arena_init(a);
    assert(a->total_bytes == (256u + 1024u) * 1024u);
    assert(a->used_bytes == 0u && a->active_blocks == 0u && a->block_count == 2u);

    /* 1. Best-fit & 4 KiB page alignment across Seg 0 + Seg 1 */
    p_mid = s5m2_arena_alloc(a, 0u, 100u * 1024u); /* 100 KiB fits Seg 0 (256 KiB) */
    assert(p_mid == S5M2_ARENA_SEG0_BASE && (p_mid & 4095ULL) == 0ULL);
    p_big = s5m2_arena_alloc(a, 1u, 300u * 1024u); /* 300 KiB must go to Seg 1 (1 MiB) */
    assert(p_big == S5M2_ARENA_SEG1_BASE && (p_big & 4095ULL) == 0ULL);

    /* Free both and verify coalescing stays strictly separated across 0x102AA0000 gap */
    assert(s5m2_arena_free_owner(a, 0u) == 1u);
    assert(s5m2_arena_free_owner(a, 1u) == 1u);
    assert(a->used_bytes == 0u && a->block_count == 2u);

    /* 2. Allocate 12 simultaneous plugins (>8 old fixed slots) with zero overlap */
    for (i = 0u; i < 12u; i++) {
        vas[i] = s5m2_arena_alloc(a, i, 8192u);
        assert(vas[i] != 0ULL && (vas[i] & 4095ULL) == 0ULL);
        assert(!(vas[i] < S5M2_CORE_IO_VA + S5M2_CORE_IO_SIZE && vas[i] + 8192ULL > S5M2_CORE_IO_VA));
        for (u32 j = 0u; j < i; j++)
            assert(vas[i] + 8192ULL <= vas[j] || vas[j] + 8192ULL <= vas[i]);
    }
    assert(a->active_blocks == 12u && a->used_bytes == 12u * 8192u);
    for (i = 0u; i < 12u; i++)
        assert(s5m2_arena_free_owner(a, i) == 1u);
    assert(a->used_bytes == 0u && a->block_count == 2u);

    /* 3. Plugin 0 fails -> arena freed -> Plugin 1 reuses exact same base VA */
    p_fail = s5m2_arena_alloc(a, 0u, 4096u);
    assert(p_fail == S5M2_ARENA_SEG0_BASE);
    assert(s5m2_arena_free_owner(a, 0u) == 1u);
    p_reuse = s5m2_arena_alloc(a, 1u, 4096u);
    assert(p_reuse == p_fail);
    assert(s5m2_arena_free_owner(a, 1u) == 1u);

    /* 4. Legacy v1 fixed-slot reservation + overlap rejection */
    assert(s5m2_arena_reserve_fixed(a, 2u, S5M2_LSLOT_BASE, 75000u) == 1);
    assert(s5m2_arena_reserve_fixed(a, 3u, S5M2_LSLOT_BASE, 4096u) == 0); /* overlap denied */
    assert(s5m2_arena_free_owner(a, 2u) == 1u);
    assert(a->used_bytes == 0u && a->block_count == 2u);

    /* 5. ABS64 relocations: fail-closed on bad offsets, accurate +load_va on good offsets */
    memset(blob, 0, sizeof(blob));
    arena_wr_le64(blob + 16, 0x100ULL);
    arena_wr_le64(blob + 24, 0x240ULL);
    reloc_bad[0] = 16; reloc_bad[1] = 0; reloc_bad[2] = 0; reloc_bad[3] = 0;
    reloc_bad[4] = 60; reloc_bad[5] = 0; reloc_bad[6] = 0; reloc_bad[7] = 0; /* out of bounds */
    assert(s5m2_arena_apply_relocs(0x102A60000ULL, 64u, reloc_bad, 2u) < 0);
    assert(arena_rd_le64(blob + 16) == 0x100ULL); /* untouched on failure */

    memcpy(reloc_good, (const u8[]){16,0,0,0, 24,0,0,0}, 8u);
    {
        /* Pass host address via uint64 pointer-cast test using blob buffer */
        u64 base = (u64)(uintptr_t)blob;
        assert(s5m2_arena_apply_relocs(base, 64u, reloc_good, 2u) == 0);
        assert(arena_rd_le64(blob + 16) == base + 0x100ULL);
        assert(arena_rd_le64(blob + 24) == base + 0x240ULL);
    }

    /* 6. Reverse deinit order test */
    rt.deinit[0].fn_va = (u64)(uintptr_t)deinit_a; rt.deinit[0].owner_slot = 0u; rt.deinit[0].active = 1u;
    rt.deinit[2].fn_va = (u64)(uintptr_t)deinit_b; rt.deinit[2].owner_slot = 2u; rt.deinit[2].active = 1u;
    i = S5M2_CORE_MAX_PLUGINS;
    while (i > 0u) {
        i--;
        if (rt.deinit[i].active) {
            u64 fn_va = rt.deinit[i].fn_va;
            rt.deinit[i].active = 0u;
            ((s5m2_deinit_fn)(uintptr_t)fn_va)(S5M2_DEINIT_POWER_OFF);
        }
    }
    assert(g_deinit_cnt == 2u);
    assert(g_deinit_order[0] == 2u && g_deinit_reasons[0] == S5M2_DEINIT_POWER_OFF);
    assert(g_deinit_order[1] == 1u && g_deinit_reasons[1] == S5M2_DEINIT_POWER_OFF);

    /* 7. LMOD v2 header parser check */
    {
        u8 hdr_v2[64];
        struct lmod_hdr_any hv;
        memset(hdr_v2, 0, sizeof(hdr_v2));
        memcpy(hdr_v2, "LMOD", 4);
        hdr_v2[4] = 2u; /* abi_ver = 2 */
        hdr_v2[6] = (u8)(LMOD_FLAG_AUTO_RUN | LMOD_FLAG_RELOC);
        hdr_v2[8] = 0x74u; hdr_v2[9] = 0x03u;
        hdr_v2[12] = 1u;
        hdr_v2[0x1C] = 0x40u; /* code_size = 64 */
        hdr_v2[0x38] = 6u;    /* reloc_count = 6 */
        memcpy(hdr_v2 + 0x28, "TESTV2", 7);
        assert(lmod_parse_hdr_any(hdr_v2, 64u, &hv) == 0);
        assert(hv.abi_ver == 2u && hv.reloc_count == 6u && hv.load_va == 0ULL);
        hdr_v2[0x10] = 1u; /* non-zero load_va must fail for v2 */
        assert(lmod_parse_hdr_any(hdr_v2, 64u, &hv) == LMOD_E_ALIGN);
    }

    printf("CodeArena host test OK\n");
    return 0;
}
"""

HOOK_HOST_HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "s5m2_hook.h"
#include "lmod_check.h"

/* Simulated 4 KiB target code page + 2 cave pages + Tier-2 trampoline pool */
static u8 g_code_page[4096] __attribute__((aligned(4096)));
static u8 g_cave_near[4096] __attribute__((aligned(4096)));
static u8 g_cave_far[4096] __attribute__((aligned(4096)));
static u8 g_tramp_pool[S5M2_HOOK_TRAMP_SIZE] __attribute__((aligned(4096)));
static u8 g_comp_buf[4096] __attribute__((aligned(4096)));
static struct s5m2_hook_state g_hook;
static u32 g_lock_depth = 0u;

static u32 fake_lock(void) { g_lock_depth++; return 0x5Au; }
static void fake_unlock(u32 tok) { assert(tok == 0x5Au && g_lock_depth > 0u); g_lock_depth--; }
static int fake_guarded(u64 va, u32 len) {
    u64 lo = (u64)(uintptr_t)g_code_page;
    u64 hi = lo + sizeof(g_code_page);
    return va >= lo && (va + len) <= hi;
}
static void fake_flush_ic(const void *va, u32 len) { (void)va; (void)len; }
static void fake_clean_dc(const void *va, u32 len) { (void)va; (void)len; }

static u32 rd_u32(const u8 *p) {
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
static u64 rd_u64(const u8 *p) {
    return (u64)rd_u32(p) | ((u64)rd_u32(p + 4) << 32);
}
static void wr_u32(u8 *p, u32 v) {
    p[0] = (u8)(v & 0xFFu); p[1] = (u8)((v >> 8) & 0xFFu);
    p[2] = (u8)((v >> 16) & 0xFFu); p[3] = (u8)((v >> 24) & 0xFFu);
}

static void dummy_h1(void) {}
static void dummy_h2(void) {}
static void dummy_h3(void) {}

int main(void)
{
    struct s5m2_cave_region regs[3];
    struct s5m2_comp_desc comps[1];
    struct s5m2_hook_ops ops;
    struct s5m2_hook_stats stats;
    u64 c1, c2, c3, target_va, bl_va;
    u32 h1 = 0u, h2 = 0u, h3 = 0u, h_bl = 0u, orig_check = 0u;
    u64 next1 = 0ULL, next2 = 0ULL, next3 = 0ULL, next_bl = 0ULL;

    assert(sizeof(struct s5m2_hook_state) <= S5M2_HOOK_STATE_SIZE);
    assert(sizeof(struct s5m2_core_ledger) <= 16384u);

    /* 1. AArch64 prologue safety decoder matrix */
    assert(s5m2_a64_insn_is_relocatable(0x00000000u) == 0); /* UDF #0 */
    assert(s5m2_a64_insn_is_relocatable(0x10000040u) == 0); /* ADR */
    assert(s5m2_a64_insn_is_relocatable(0x90000000u) == 0); /* ADRP */
    assert(s5m2_a64_insn_is_relocatable(0x14000004u) == 0); /* B */
    assert(s5m2_a64_insn_is_relocatable(0x94000004u) == 0); /* BL */
    assert(s5m2_a64_insn_is_relocatable(0x54000020u) == 0); /* B.EQ */
    assert(s5m2_a64_insn_is_relocatable(0x34000020u) == 0); /* CBZ */
    assert(s5m2_a64_insn_is_relocatable(0x35000020u) == 0); /* CBNZ */
    assert(s5m2_a64_insn_is_relocatable(0x36000020u) == 0); /* TBZ */
    assert(s5m2_a64_insn_is_relocatable(0xB7000020u) == 0); /* TBNZ */
    assert(s5m2_a64_insn_is_relocatable(0x18000020u) == 0); /* LDR W literal */
    assert(s5m2_a64_insn_is_relocatable(0x58000020u) == 0); /* LDR X literal */
    assert(s5m2_a64_insn_is_relocatable(0x98000020u) == 0); /* LDRSW literal */
    assert(s5m2_a64_insn_is_relocatable(0xD8000020u) == 0); /* PRFM literal */
    assert(s5m2_a64_insn_is_relocatable(0x5C000020u) == 0); /* LDR D literal */
    assert(s5m2_a64_insn_is_relocatable(0xD61F0200u) == 0); /* BR x16 */
    assert(s5m2_a64_insn_is_relocatable(0xD65F03C0u) == 0); /* RET */
    assert(s5m2_a64_insn_is_relocatable(0xD4000001u) == 0); /* SVC #0 */

    assert(s5m2_a64_insn_is_relocatable(0xA9BA53F3u) == 1); /* stp x19, x20, [sp, #-0x60]! */
    assert(s5m2_a64_insn_is_relocatable(0xD10843FFu) == 1); /* sub sp, sp, #0x210 */
    assert(s5m2_a64_insn_is_relocatable(0x910003FDu) == 1); /* mov x29, sp */
    assert(s5m2_a64_insn_is_relocatable(0x9240DC01u) == 1); /* and x1, x0, #0xffffffffffffff */
    assert(s5m2_a64_insn_is_relocatable(0xF9000BFEu) == 1); /* str x30, [sp, #0x10] */
    assert(s5m2_a64_insn_is_relocatable(0xD503201Fu) == 1); /* nop */
    assert(s5m2_a64_insn_is_relocatable(0x910183E1u) == 1); /* add x1, sp, #0x60 */

    /* 2. Cave allocator tests (guard check, non-zero skip, zero-wipe on free, reuse) */
    memset(g_cave_near, 0, sizeof(g_cave_near));
    memset(g_cave_far, 0, sizeof(g_cave_far));
    wr_u32(g_cave_near, S5M2_CAVE_GUARD_INSN);
    wr_u32(g_cave_far, 0xDEADBEEFu); /* bad guard -> skipped */
    /* Mark first 16 B of g_cave_near usable area non-zero -> must skip to +0x20 */
    wr_u32(g_cave_near + 0x10, 0x11111111u);

    regs[0].guard_va = (u64)(uintptr_t)g_cave_far;
    regs[0].base_va  = (u64)(uintptr_t)(g_cave_far + 0x10);
    regs[0].size     = 2048u;
    regs[0].reserved = 0u;
    regs[1].guard_va = (u64)(uintptr_t)g_cave_near;
    regs[1].base_va  = (u64)(uintptr_t)(g_cave_near + 0x10);
    regs[1].size     = 2048u;
    regs[1].reserved = 0u;
    regs[2].guard_va = 0ULL;
    regs[2].base_va  = 0x200000000ULL; /* > 128 MiB away from code_page */
    regs[2].size     = 2048u;
    regs[2].reserved = 0u;

    memset(&ops, 0, sizeof(ops));
    ops.lock = fake_lock;
    ops.unlock = fake_unlock;
    ops.guarded_target = fake_guarded;
    ops.flush_icache = fake_flush_ic;
    ops.clean_dcache = fake_clean_dc;
    ops.tramp_pool_va = (u64)(uintptr_t)g_tramp_pool;
    ops.tramp_pool_size = sizeof(g_tramp_pool);

    s5m2_hook_init_with_caves(&g_hook, &ops, regs, 2u);
    c1 = s5m2_cave_alloc(&g_hook.caves, &ops, 1u, 12u, (u64)(uintptr_t)g_code_page);
    assert(c1 == (u64)(uintptr_t)(g_cave_near + 0x20)); /* aligned to 16, skipped dirty +0x10 */
    c2 = s5m2_cave_alloc(&g_hook.caves, &ops, 1u, 32u, (u64)(uintptr_t)g_code_page);
    assert(c2 == (u64)(uintptr_t)(g_cave_near + 0x30));
    assert(s5m2_cave_overlaps_active(&g_hook.caves, c1, 4u) == 1);
    assert(s5m2_cave_overlaps_active(&g_hook.caves, (u64)(uintptr_t)g_code_page, 4u) == 0);
    /* Write non-zero into c1 and verify free zeroes it and allows reuse */
    wr_u32((u8 *)(uintptr_t)c1, 0xCAFEBABEu);
    assert(s5m2_cave_free(&g_hook.caves, &ops, 2u, c1) < 0); /* wrong owner */
    assert(s5m2_cave_free(&g_hook.caves, &ops, 1u, c1) == 0);
    assert(rd_u32((u8 *)(uintptr_t)c1) == 0u);
    c3 = s5m2_cave_alloc(&g_hook.caves, &ops, 3u, 16u, (u64)(uintptr_t)g_code_page);
    assert(c3 == c1);
    assert(s5m2_cave_free_owner(&g_hook.caves, &ops, 1u) == 1u);
    assert(s5m2_cave_free_owner(&g_hook.caves, &ops, 3u) == 1u);
    assert(g_hook.caves.chunks_used == 0u);

    /* Out-of-range check on far cave only */
    {
        struct s5m2_cave_alloc far_only;
        s5m2_cave_init_custom(&far_only, &regs[2], 1u);
        assert(s5m2_cave_alloc(&far_only, &ops, 0u, 16u, (u64)(uintptr_t)g_code_page) == 0ULL);
    }

    /* 3. Chained inline & BL hook engine + 2-level trampolines + O(1) removal */
    memset(g_code_page, 0, sizeof(g_code_page));
    target_va = (u64)(uintptr_t)(g_code_page + 0x100);
    bl_va     = (u64)(uintptr_t)(g_code_page + 0x200);
    wr_u32(g_code_page + 0x100, 0xA9BA53F3u); /* stp x19, x20, [sp, #-0x60]! */
    wr_u32(g_code_page + 0x104, 0x90000000u); /* adrp x0, ... (unsafe for inline) */
    wr_u32(g_code_page + 0x200, 0x94000040u); /* bl +0x100 -> g_code_page + 0x300 */

    /* Guarded & unsafe rejections */
    assert(s5m2_hook_install(&g_hook, &ops, 0u, S5M2_HOOK_KIND_INLINE,
                             0x1000ULL, (u64)(uintptr_t)dummy_h1, &h1, &next1) == S5M2_HOOK_ERR_GUARDED);
    assert(s5m2_hook_install(&g_hook, &ops, 0u, S5M2_HOOK_KIND_INLINE,
                             target_va + 4ULL, (u64)(uintptr_t)dummy_h1, &h1, &next1) == S5M2_HOOK_ERR_UNSAFE);
    assert(s5m2_hook_install(&g_hook, &ops, 0u, S5M2_HOOK_KIND_BL,
                             target_va, (u64)(uintptr_t)dummy_h1, &h1, &next1) == S5M2_HOOK_ERR_UNSAFE);

    /* Install 3-node inline chain: h1 -> h2 -> h3 -> orig_replay_tramp */
    assert(s5m2_hook_install(&g_hook, &ops, 0u, S5M2_HOOK_KIND_INLINE,
                             target_va, (u64)(uintptr_t)dummy_h1, &h1, &next1) == S5M2_HOOK_OK);
    assert(s5m2_hook_install(&g_hook, &ops, 1u, S5M2_HOOK_KIND_INLINE,
                             target_va, (u64)(uintptr_t)dummy_h2, &h2, &next2) == S5M2_HOOK_OK);
    assert(s5m2_hook_install(&g_hook, &ops, 2u, S5M2_HOOK_KIND_INLINE,
                             target_va, (u64)(uintptr_t)dummy_h3, &h3, &next3) == S5M2_HOOK_OK);
    assert(s5m2_hook_install(&g_hook, &ops, 2u, S5M2_HOOK_KIND_INLINE,
                             target_va, (u64)(uintptr_t)dummy_h2, 0, 0) == S5M2_HOOK_ERR_DUP);
    assert(s5m2_hook_install(&g_hook, &ops, 2u, S5M2_HOOK_KIND_BL,
                             target_va, (u64)(uintptr_t)dummy_h3, 0, 0) == S5M2_HOOK_ERR_KIND);

    assert(g_hook.sites[0].head_handler_va == (u64)(uintptr_t)dummy_h1);
    assert(next1 == (u64)(uintptr_t)dummy_h2);
    assert(next2 == (u64)(uintptr_t)dummy_h3);
    assert(next3 == g_hook.sites[0].orig_callee_va);
    assert(g_hook.sites[0].cave_stub_va != 0ULL);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].cave_stub_va) == 0x58000050u);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].cave_stub_va + 4) == 0xD61F0200u);
    assert(rd_u64((u8 *)(uintptr_t)g_hook.sites[0].cave_stub_va + 8) == g_hook.sites[0].entry_tramp_va);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].entry_tramp_va) == 0x58000090u);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].entry_tramp_va + 4) == 0xF9400210u);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].entry_tramp_va + 8) == 0xD61F0200u);
    assert(rd_u32((u8 *)(uintptr_t)g_hook.sites[0].entry_tramp_va + 0x20) == 0xA9BA53F3u);
    assert(rd_u64((u8 *)(uintptr_t)g_hook.sites[0].entry_tramp_va + 0x30) == target_va + 4ULL);
    assert(s5m2_hook_overlaps_site(&g_hook, target_va, 4u) == 1);

    /* Transparent orig insn lookup over active hook */
    assert(s5m2_hook_get_orig_insn(&g_hook, target_va, &orig_check) == 1);
    assert(orig_check == 0xA9BA53F3u);

    /* O(1) middle remove (h2) -> h1 points to h3 */
    assert(s5m2_hook_remove(&g_hook, &ops, S5M2_HOOK_OWNER_ANY, h2) == S5M2_HOOK_OK);
    assert(s5m2_hook_remove(&g_hook, &ops, S5M2_HOOK_OWNER_ANY, h2) == S5M2_HOOK_ERR_NOT_FOUND);
    assert(next1 == (u64)(uintptr_t)dummy_h3);

    /* O(1) head remove (h1) -> head_handler_va updates to h3 */
    assert(s5m2_hook_remove(&g_hook, &ops, 0u, h1) == S5M2_HOOK_OK);
    assert(g_hook.sites[0].head_handler_va == (u64)(uintptr_t)dummy_h3);

    /* BL hook + remove_owner + remove_all */
    assert(s5m2_hook_install(&g_hook, &ops, 5u, S5M2_HOOK_KIND_BL,
                             bl_va, (u64)(uintptr_t)dummy_h1, &h_bl, &next_bl) == S5M2_HOOK_OK);
    assert(next_bl == (u64)(uintptr_t)(g_code_page + 0x300));
    assert(s5m2_hook_get_stats(&g_hook, &ops, &stats) == S5M2_HOOK_OK);
    assert(stats.active_sites == 2u && stats.active_nodes == 2u && stats.cave_chunks_used == 2u);

    assert(s5m2_hook_remove_owner(&g_hook, &ops, 2u) == 1u);
    assert(rd_u32(g_code_page + 0x100) == 0xA9BA53F3u); /* target_va restored */
    assert(s5m2_hook_remove_all(&g_hook, &ops) == 1u);
    assert(rd_u32(g_code_page + 0x200) == 0x94000040u); /* bl_va restored */
    assert(g_hook.active_sites == 0u && g_hook.active_nodes == 0u && g_hook.caves.chunks_used == 0u);

    /* 4. Fingerprint verifier (component anchor + offset/VA/mask + transparent hook + fail-closed) */
    memset(g_comp_buf, 0, sizeof(g_comp_buf));
    wr_u32(g_comp_buf + 0x00, 0xD5033BBFu);
    wr_u32(g_comp_buf + 0x40, 0xA9BA53F3u);
    wr_u32(g_comp_buf + 0x80, 0x9402A5AFu);
    comps[0].comp_id = S5M2_COMP_06_COMPRESS_PR;
    comps[0].size = sizeof(g_comp_buf);
    comps[0].base_va = (u64)(uintptr_t)g_comp_buf;
    comps[0].anchor_off = 0u;
    comps[0].anchor_insn = 0xD5033BBFu;

    {
        u64 b_out = 0ULL;
        u32 s_out = 0u;
        struct s5m2_insn_fp fps[2] = {
            { 0x40ULL, 0xA9BA53F3u, 0xFFFFFFFFu },
            { (u64)(uintptr_t)(g_comp_buf + 0x80), 0x94000000u, 0xFC000000u },
        };
        assert(s5m2_get_component_range(S5M2_COMP_06_COMPRESS_PR, &b_out, &s_out, comps, 1u) == 0);
        assert(b_out == (u64)(uintptr_t)g_comp_buf && s_out == sizeof(g_comp_buf));
        assert(s5m2_verify_fingerprints(&g_hook, S5M2_COMP_06_COMPRESS_PR, fps, 2u, comps, 1u) == 0);

        /* Also verify transparent original instruction lookup when site is hooked */
        assert(s5m2_hook_install(&g_hook, &ops, 0u, S5M2_HOOK_KIND_INLINE,
                                 target_va, (u64)(uintptr_t)dummy_h1, &h1, &next1) == S5M2_HOOK_OK);
        {
            struct s5m2_insn_fp live_fp[1] = { { target_va, 0xA9BA53F3u, 0xFFFFFFFFu } };
            assert(s5m2_verify_fingerprints(&g_hook, S5M2_COMP_ANY, live_fp, 1u, comps, 1u) == 0);
        }
        assert(s5m2_hook_remove_all(&g_hook, &ops) == 1u);

        fps[1].expected_insn = 0xDEADBEEFu;
        assert(s5m2_verify_fingerprints(&g_hook, S5M2_COMP_06_COMPRESS_PR, fps, 2u, comps, 1u) == -101);
    }

    /* 5. LMOD_FLAG_ONESHOT accepted for v2, rejected for v1 */
    {
        u8 hdr[64];
        struct lmod_hdr_any hv;
        memset(hdr, 0, sizeof(hdr));
        memcpy(hdr, "LMOD", 4);
        hdr[4] = 2u;
        hdr[6] = (u8)(LMOD_FLAG_AUTO_RUN | LMOD_FLAG_RELOC | LMOD_FLAG_ONESHOT);
        hdr[8] = 0x74u; hdr[9] = 0x03u;
        hdr[12] = 1u;
        hdr[0x1C] = 0x40u;
        memcpy(hdr + 0x28, "ONESH", 6);
        assert(lmod_parse_hdr_any(hdr, 64u, &hv) == 0);
        assert((hv.flags & LMOD_FLAG_ONESHOT) != 0u);
        hdr[4] = 1u;
        assert(lmod_parse_hdr_any(hdr, 64u, &hv) == LMOD_E_FLAGS);
    }

    printf("HookEngine host test OK\n");
    return 0;
}
"""

GSET_HOST_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#include "s5m2_gset.h"

static struct s5m2_core_rt g_rt;
static struct s5m2_kv_store g_kv;
static uint8_t g_wire[8192];
static uint8_t g_slot_a[8192];
static uint8_t g_slot_b[8192];
static uint32_t g_len_a = 0, g_len_b = 0;
static int g_flush_cnt = 0;

static int host_read(const char *path, void *dst, u32 max_len, u32 *out_len)
{
    if (strcmp(path, "\\LUMIX\\UD_A.BIN") == 0) {
        if (g_len_a == 0 || g_len_a > max_len) return -1;
        memcpy(dst, g_slot_a, g_len_a);
        *out_len = g_len_a;
        return 0;
    }
    if (strcmp(path, "\\LUMIX\\UD_B.BIN") == 0) {
        if (g_len_b == 0 || g_len_b > max_len) return -1;
        memcpy(dst, g_slot_b, g_len_b);
        *out_len = g_len_b;
        return 0;
    }
    return -1;
}

static int host_write(const char *path, const void *src, u32 len)
{
    if (len > sizeof(g_slot_a)) return -1;
    if (strcmp(path, "\\LUMIX\\UD_A.BIN") == 0) {
        memcpy(g_slot_a, src, len);
        g_len_a = len;
        return 0;
    }
    if (strcmp(path, "\\LUMIX\\UD_B.BIN") == 0) {
        memcpy(g_slot_b, src, len);
        g_len_b = len;
        return 0;
    }
    return -1;
}

static int host_kv_flush(void)
{
    g_flush_cnt++;
    return s5m2_kv_flush(&g_kv);
}

static void host_clean_dc(const void *va, u32 len) { (void)va; (void)len; }

static void init_rt_fresh(void)
{
    memset(&g_rt, 0, sizeof(g_rt));
    g_rt.magic = S5M2_CORE_RT_MAGIC;
    g_rt.ver = S5M2_CORE_RT_VER;
}

int main(void)
{
    struct s5m2_gset_ops ops = { 0, 0, host_clean_dc, 0, host_kv_flush };
    struct s5m2_guarded_setting d_qid, d_ps, d_live, d_u32;
    u16 eep_qid = 0x81F8u, live_qid = 0x81F8u;
    u8 eep_ps = 0x0Au;
    u8 live_ps = 0x0Au;
    u32 eep_u32 = 0xCAFE1001u;
    u32 kv_v = 999u;

    init_rt_fresh();
    (void)s5m2_kv_prune_disabled;
    s5m2_kv_init(&g_kv, host_read, host_write, g_wire, sizeof(g_wire));

    d_qid.kv_key = "gs_qid";
    d_qid.eep_va = (u64)(uintptr_t)&eep_qid;
    d_qid.live_va = (u64)(uintptr_t)&live_qid;
    d_qid.width = 2u;
    d_qid.preserve_mask = 0x8000u;
    d_qid.custom_val = 0x01F9u;
    d_qid.fallback_val = 0x01F8u;
    d_qid.flags = S5M2_GS_FLAG_RESTORE_ON_BOOT;

    d_ps.kv_key = "gs_ps_photo";
    d_ps.eep_va = (u64)(uintptr_t)&eep_ps;
    d_ps.live_va = 0ULL;
    d_ps.width = 1u;
    d_ps.preserve_mask = 0u;
    d_ps.custom_val = 0x1Du;
    d_ps.fallback_val = 0x0Au;
    d_ps.flags = S5M2_GS_FLAG_RESTORE_ON_BOOT;

    d_live.kv_key = "gs_ps_live0";
    d_live.eep_va = 0ULL;
    d_live.live_va = (u64)(uintptr_t)&live_ps;
    d_live.width = 1u;
    d_live.preserve_mask = 0u;
    d_live.custom_val = 0x1Du;
    d_live.fallback_val = 0x0Au;
    d_live.flags = S5M2_GS_FLAG_LIVE_ONLY;

    d_u32.kv_key = "gs_u32";
    d_u32.eep_va = (u64)(uintptr_t)&eep_u32;
    d_u32.live_va = 0ULL;
    d_u32.width = 4u;
    d_u32.preserve_mask = 0xF000u;
    d_u32.custom_val = 0xCAFE0ABCu;
    d_u32.fallback_val = 0xCAFE0001u;
    d_u32.flags = S5M2_GS_FLAG_RESTORE_ON_BOOT;

    /* 1. Initial registration on stock values + deduplication on re-entry */
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 0u, "LITE60.LMD", &d_qid) == S5M2_GS_OK);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 0u, "lite60", &d_qid) == S5M2_GS_OK);
    assert(g_rt.gsets_used == 1u);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 1u, "CINEA2.LMD", &d_ps) == S5M2_GS_OK);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 1u, "CINEA2.LMD", &d_live) == S5M2_GS_OK);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 2u, "MOD3.LMD", &d_u32) == S5M2_GS_OK);
    assert(g_rt.gsets_used == 4u);
    assert(g_flush_cnt == 0);

    /* 2. Edge-triggered sync on setter mutation */
    assert(s5m2_gset_sync(&g_rt, &g_kv, &ops, "lite60") == 0);
    assert(g_flush_cnt == 0);
    eep_qid = 0x81F9u;
    live_qid = 0x81F9u;
    assert(s5m2_gset_sync(&g_rt, &g_kv, &ops, "lite60") == 1);
    assert(g_flush_cnt == 1);
    assert(s5m2_gset_sync(&g_rt, &g_kv, &ops, "lite60") == 0);
    assert(g_flush_cnt == 1);
    assert(s5m2_kv_get_u32(&g_kv, "lite60", "gs_qid", &kv_v) == S5M2_KV_OK && kv_v == 0x01F9u);

    eep_ps = 0x1Du;
    live_ps = 0x1Du;
    eep_u32 = 0xCAFE1ABCu;
    assert(s5m2_gset_sync(&g_rt, &g_kv, &ops, 0) == 2); /* d_ps & d_u32, d_live skipped */
    assert(g_flush_cnt == 2);

    /* 3. Power-off block on sync + PRE_FLUSH revert preserves mask bits */
    g_rt.pwroff_in_progress = 1u;
    eep_qid = 0x81F9u;
    assert(s5m2_gset_sync(&g_rt, &g_kv, &ops, 0) == 0);
    assert(g_flush_cnt == 2);
    assert(s5m2_gset_revert(&g_rt, &ops, 0xFFFFFFFFu) == 5u); /* eep_qid, live_qid, eep_ps, live_ps, eep_u32 */
    assert(eep_qid == 0x81F8u && live_qid == 0x81F8u); /* bit 15 preserved */
    assert(eep_ps == 0x0Au && live_ps == 0x0Au);
    assert(eep_u32 == 0xCAFE1001u); /* preserve_mask bits preserved */

    /* 4. Simulate reboot WITH SD card: boot auto-restore kicks in */
    init_rt_fresh();
    (void)s5m2_kv_prune_disabled;
    s5m2_kv_init(&g_kv, host_read, host_write, g_wire, sizeof(g_wire));
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 0u, "LITE60.LMD", &d_qid) == S5M2_GS_RESTORED);
    assert(eep_qid == 0x81F9u && live_qid == 0x81F9u);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 1u, "CINEA2.LMD", &d_ps) == S5M2_GS_RESTORED);
    assert(eep_ps == 0x1Du);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 2u, "MOD3.LMD", &d_u32) == S5M2_GS_RESTORED);
    assert(eep_u32 == 0xCAFE1ABCu);

    /* 5. Revert again, then user switches to another stock value while card out -> no overwrite! */
    assert(s5m2_gset_revert(&g_rt, &ops, 0xFFFFFFFFu) >= 3u);
    eep_qid = 0x81FAu; /* another stock quality */
    eep_ps = 0x18u;    /* V-Log */
    init_rt_fresh();
    (void)s5m2_kv_prune_disabled;
    s5m2_kv_init(&g_kv, host_read, host_write, g_wire, sizeof(g_wire));
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 0u, "LITE60.LMD", &d_qid) == S5M2_GS_OK);
    assert(eep_qid == 0x81FAu);
    assert(s5m2_kv_get_u32(&g_kv, "lite60", "gs_qid", &kv_v) == S5M2_KV_OK && kv_v == 0u);
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 1u, "CINEA2.LMD", &d_ps) == S5M2_GS_OK);
    assert(eep_ps == 0x18u);

    /* 6. Unload specific owner reverts & removes only its own settings */
    assert(s5m2_gset_register(&g_rt, &g_kv, &ops, 2u, "MOD3.LMD", &d_u32) == S5M2_GS_RESTORED);
    assert(eep_u32 == 0xCAFE1ABCu);
    assert(s5m2_gset_revert(&g_rt, &ops, 2u) == 1u);
    assert(eep_u32 == 0xCAFE1001u);

    printf("GuardedSetting host test OK\n");
    return 0;
}
"""

SERVICE_AND_CAVE07_HOST_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "core_api.h"
#include "s5m2_code_arena.h"
#include "s5m2_hook.h"

static struct s5m2_core_rt g_rt;
static u32 g_owner = 0;

static int h_service_reg(const char *name, void *ptr)
{
    u32 i, nlen = 0;
    int free_idx = -1;
    if (!name || !ptr) return -1;
    while (name[nlen] != '\0' && nlen + 1u < 16u) nlen++;
    if (nlen == 0 || name[nlen] != '\0') return -1;
    for (i = 0; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (g_rt.services[i].active) {
            if (strcmp(g_rt.services[i].name, name) == 0) {
                if (g_rt.services[i].owner_slot == g_owner) {
                    g_rt.services[i].ptr_va = (u64)(uintptr_t)ptr;
                    return 0;
                }
                return -2;
            }
        } else if (free_idx < 0) {
            free_idx = (int)i;
        }
    }
    if (free_idx < 0) return -3;
    memcpy(g_rt.services[free_idx].name, name, nlen + 1u);
    g_rt.services[free_idx].ptr_va = (u64)(uintptr_t)ptr;
    g_rt.services[free_idx].owner_slot = g_owner;
    g_rt.services[free_idx].active = 1u;
    return 0;
}

static void *h_service_get(const char *name)
{
    u32 i;
    if (!name || name[0] == '\0') return NULL;
    for (i = 0; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (g_rt.services[i].active && strcmp(g_rt.services[i].name, name) == 0)
            return (void *)(uintptr_t)g_rt.services[i].ptr_va;
    }
    return NULL;
}

static void h_service_unload(u32 owner)
{
    u32 i;
    for (i = 0; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (g_rt.services[i].active && g_rt.services[i].owner_slot == owner)
            memset(&g_rt.services[i], 0, sizeof(g_rt.services[i]));
    }
}

int main(void)
{
    struct s5m2_cave_alloc ca;
    int dummy_a = 1, dummy_b = 2;
    u32 i, c07 = 0, has_r2y_cave = 0;

    /* 1. Verify struct budgets & ABI v7 service registry */
    assert(sizeof(struct s5m2_core_rt) <= S5M2_CORE_RT_SIZE);
    memset(&g_rt, 0, sizeof(g_rt));
    g_rt.magic = S5M2_CORE_RT_MAGIC;

    assert(h_service_get("ps_mgr") == NULL);
    g_owner = 0u;
    assert(h_service_reg("ps_mgr", &dummy_a) == 0);
    assert(h_service_get("ps_mgr") == &dummy_a);
    /* Same owner re-registration updates idempotently */
    assert(h_service_reg("ps_mgr", &dummy_b) == 0);
    assert(h_service_get("ps_mgr") == &dummy_b);
    /* Different owner collision rejected */
    g_owner = 1u;
    assert(h_service_reg("ps_mgr", &dummy_a) == -2);
    assert(h_service_get("ps_mgr") == &dummy_b);
    /* Invalid args rejected */
    assert(h_service_reg("", &dummy_a) == -1);
    assert(h_service_reg("too_long_service_name_16", &dummy_a) == -1);
    /* Unload clears owner's services */
    h_service_unload(1u);
    assert(h_service_get("ps_mgr") == &dummy_b);
    h_service_unload(0u);
    assert(h_service_get("ps_mgr") == NULL);

    /* 2. Verify 40 caves incl. 06+0x832060 and 7x 07_postboot1 caves */
    s5m2_cave_init_v37(&ca);
    assert(ca.region_count == 40u);
    for (i = 0; i < ca.region_count; i++) {
        if (ca.regions[i].guard_va == 0x11D268060ULL)
            has_r2y_cave = 1;
        if (ca.regions[i].guard_va >= 0x11EDB6000ULL && ca.regions[i].guard_va < 0x11F3F6000ULL)
            c07++;
    }
    assert(has_r2y_cave == 1u);
    assert(c07 == 7u);

    printf("ServiceAndCave07 host test OK\n");
    return 0;
}
"""


class ServiceAndCave07HostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_abi_v7_service_registry_and_cave_regions(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_svc.c"
            exe = td_p / "test_svc"
            src.write_text(SERVICE_AND_CAVE07_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-Wno-int-conversion",
                 "-I", str(ROOT / "mods/sd_loader"), str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("ServiceAndCave07 host test OK", res.stdout)

    def test_v37_new_caves_zero_in_firmware(self):
        import struct
        f06 = ROOT / "work/dec_v37_full/06_compress_pr_raw.bin"
        f07 = ROOT / "work/dec_v37_full/07_postboot1_r.bin"
        if not f06.is_file() or not f07.is_file():
            self.skipTest("Local decrypted V3.7 binaries not present")
        b06 = f06.read_bytes()
        b07 = f07.read_bytes()
        base06, base07 = 0x11CA36000, 0x11EDB6000
        # 06+0x832060 + 7x 07_postboot1 caves
        checks = [
            (b06, base06, 0x11D268060, 0x11D268070, 4080),
            (b07, base07, 0x11EE7E480, 0x11EE7E490, 4080),
            (b07, base07, 0x11EE880B8, 0x11EE880D0, 4064),
            (b07, base07, 0x11EE9432C, 0x11EE94340, 4064),
            (b07, base07, 0x11EFA80E0, 0x11EFA80F0, 4080),
            (b07, base07, 0x11F0457D8, 0x11F0457F0, 4064),
            (b07, base07, 0x11F0484A0, 0x11F0484B0, 4080),
            (b07, base07, 0x11F052C68, 0x11F052C80, 4064),
        ]
        for buf, base, gva, bva, sz in checks:
            goff = gva - base
            boff = bva - base
            self.assertEqual(struct.unpack_from("<I", buf, goff)[0], 0x14000400, f"bad guard {gva:#x}")
            self.assertTrue(all(x == 0 for x in buf[boff:boff + sz]), f"nonzero cave {bva:#x}")


class CodeArenaAndPoweroffHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_code_arena_relocs_and_poweroff_contract(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_arena.c"
            exe = td_p / "test_arena"
            src.write_text(ARENA_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-Wno-int-conversion",
                 "-I", str(ROOT / "mods/sd_loader"), str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("CodeArena host test OK", res.stdout)


class HookEngineHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_hook_engine_decoder_caves_and_fingerprints(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_hook.c"
            exe = td_p / "test_hook"
            src.write_text(HOOK_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-Wno-int-conversion",
                 "-I", str(ROOT / "mods/sd_loader"), str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("HookEngine host test OK", res.stdout)


class GuardedSettingHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CC, "C compiler required")
    def test_guarded_setting_lifecycle_and_safety_guards(self):
        cc = shutil.which("cc") or shutil.which("clang")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "test_gset.c"
            exe = td_p / "test_gset"
            src.write_text(GSET_HOST_HARNESS, encoding="utf-8")
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", "-Wno-int-conversion",
                 "-I", str(ROOT / "mods/sd_loader"), str(src), "-o", str(exe)],
                check=True,
            )
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("GuardedSetting host test OK", res.stdout)


@unittest.skipUnless(HAS_CLANG, "clang required")
class PluginBuildTests(unittest.TestCase):
    def test_build_core_and_lite60_lmd(self):
        from tools.packaging.build_lmod import build, info

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            core_out = td_p / "LUMEN.LMD"
            lite_out = td_p / "LITE60.LMD"
            lite_v2 = td_p / "LITE60_V2.LMD"
            frozen = os.environ.get("S5M2_FROZEN_CORE")
            if frozen:
                core_out = Path(frozen)
                self.assertEqual(hashlib.sha256(core_out.read_bytes()).hexdigest(),
                                 "2002ac0ca606bf57f6580a78a63df0c98dbcf3e2069a5e715dd89f588e922153")
            else:
                build(ROOT / "mods/sd_loader/core_main.c", "LUMEN", 4, core_out, 0x0374, None)
            build(ROOT / "mods/plugins/mp4lite_4k60/lite60_plugin.c", "LITE60", 5, lite_out, 0x0374, None)
            build(ROOT / "mods/plugins/mp4lite_4k60/lite60_plugin.c", "LITE60", None, lite_v2, 0x0374, None, reloc=True)

            core_info = info(core_out)
            lite_info = info(lite_out)
            lite_v2_info = info(lite_v2)
            self.assertIn("slot=4 load_va=0x102a00000", core_info)
            self.assertIn("slot=5 load_va=0x102a60000", lite_info)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", lite_v2_info)
            self.assertLess(core_out.stat().st_size, 131072)
            self.assertLess(lite_out.stat().st_size, 16384)
            self.assertEqual(lite_v2.stat().st_size, lite_out.stat().st_size)

    def test_build_p12_hook_and_oneshot_plugins(self):
        from tools.packaging.build_lmod import build, info

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            hook_a = td_p / "HOOKA.LMD"
            hook_b = td_p / "HOOKB.LMD"
            onesh = td_p / "ONESH.LMD"
            fp_bad = td_p / "FPBAD.LMD"
            build(ROOT / "mods/sd_loader/tests/test_hook_a.c", "HOOKA", None, hook_a, 0x0374, None, reloc=True)
            build(ROOT / "mods/sd_loader/tests/test_hook_b.c", "HOOKB", None, hook_b, 0x0374, None, reloc=True)
            build(ROOT / "mods/sd_loader/tests/test_oneshot_plugin.c", "ONESH", None, onesh, 0x0374, None, reloc=True, oneshot=True)
            build(ROOT / "mods/sd_loader/tests/test_fp_fail_plugin.c", "FPBAD", None, fp_bad, 0x0374, None, reloc=True)

            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(hook_a))
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(hook_b))
            self.assertIn("ABI=2 fw=0x0374 reloc=1 oneshot=1 load_va=dynamic", info(onesh))
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(fp_bad))
            with self.assertRaises(ValueError):
                build(ROOT / "mods/sd_loader/tests/test_oneshot_plugin.c", "ONESH", 5, td_p / "BAD.LMD", 0x0374, None, reloc=False, oneshot=True)

    def test_build_heap_test_plugins_v1_and_v2(self):
        from tools.packaging.build_lmod import build, info

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            pass_v1 = td_p / "HEAPTS_V1.LMD"
            pass_v2 = td_p / "HEAPTS_V2.LMD"
            fail_v2 = td_p / "HEAPFL_V2.LMD"
            build(ROOT / "mods/sd_loader/tests/test_heap_plugin.c", "HEAPTS", 6, pass_v1, 0x0374, None)
            build(ROOT / "mods/sd_loader/tests/test_heap_plugin.c", "HEAPTS", None, pass_v2, 0x0374, None, reloc=True)
            build(ROOT / "mods/sd_loader/tests/test_heap_fail_plugin.c", "HEAPFL", None, fail_v2, 0x0374, None, reloc=True)
            self.assertIn("slot=6 load_va=0x102a70000", info(pass_v1))
            v2_info = info(pass_v2)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic relocs=6", v2_info)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(fail_v2))

            # Corrupt CRC / reloc offset must be rejected by info()
            bad = bytearray(pass_v2.read_bytes())
            bad[-1] ^= 0x01
            bad_path = td_p / "BAD.LMD"
            bad_path.write_bytes(bad)
            with self.assertRaises(ValueError):
                info(bad_path)

    def test_build_cinea2_lmd_synthetic_v1_and_v2(self):
        from mods.plugins.cinelike_a2.build_plugin import build_cinea2_lmd
        from tools.packaging.build_lmod import info

        with tempfile.TemporaryDirectory() as td:
            cinea2_v1 = Path(td) / "CINEA2_V1.LMD"
            cinea2_v2 = Path(td) / "CINEA2_V2.LMD"
            build_cinea2_lmd(cinea2_v1, slot=9, synthetic=True)
            build_cinea2_lmd(cinea2_v2, synthetic=True, reloc=True)
            self.assertIn("slot=9 load_va=0x102ae0000", info(cinea2_v1))
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(cinea2_v2))
            self.assertLess(cinea2_v2.stat().st_size, 131072)

    def test_build_cinea2_lmd_real_assets_v2(self):
        from mods.plugins.cinelike_a2.build_plugin import build_cinea2_lmd
        from tools.packaging.build_lmod import info

        dec_v37 = ROOT / "work/dec_v37_full"
        dec_s1 = ROOT / "work/dec_s1m2e_full"
        if not (dec_v37 / "07_postboot1_r.bin").is_file() or not (dec_s1 / "06_compress_pr_raw.bin").is_file():
            self.skipTest("Local decrypted V3.7/S1M2E assets not present")
        with tempfile.TemporaryDirectory() as td:
            cinea2_out = Path(td) / "CINEA2.LMD"
            build_cinea2_lmd(cinea2_out, dec_v37=dec_v37, dec_s1m2e=dec_s1, reloc=True)
            record = (dec_s1 / "06_compress_pr_raw.bin").read_bytes()[0x1E9330C:0x1E93730]
            self.assertEqual(hashlib.sha256(record).hexdigest()[:12], "103f83fe6c57")
            self.assertEqual(cinea2_out.read_bytes().count(record), 1)
            cinea2_info = info(cinea2_out)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", cinea2_info)
            self.assertLess(cinea2_out.stat().st_size, 131072)

    @unittest.skipUnless((ROOT / "mods/plugins/arri_logc3/build_plugin.py").is_file(), "arri_logc3 plugin not present")
    def test_build_logc3_lmd_synthetic_v1_and_v2(self):
        from mods.plugins.arri_logc3.build_plugin import build_logc3_lmd
        from tools.packaging.build_lmod import info

        with tempfile.TemporaryDirectory() as td:
            logc3_v1 = Path(td) / "LOGC3_V1.LMD"
            logc3_v2 = Path(td) / "LOGC3_V2.LMD"
            build_logc3_lmd(logc3_v1, slot=10, synthetic=True)
            build_logc3_lmd(logc3_v2, synthetic=True, reloc=True)
            self.assertIn("slot=10 load_va=0x102b20000", info(logc3_v1))
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(logc3_v2))
            self.assertLess(logc3_v2.stat().st_size, 131072)

    @unittest.skipUnless((ROOT / "mods/plugins/arri_logc3/build_plugin.py").is_file(), "arri_logc3 plugin not present")
    def test_build_logc3_lmd_real_assets_v2(self):
        from mods.plugins.arri_logc3.build_plugin import build_logc3_lmd
        from tools.packaging.build_lmod import info

        dec_v37 = ROOT / "work/dec_v37_full"
        dec_s1 = ROOT / "work/dec_s1m2e_full"
        if not (dec_v37 / "07_postboot1_r.bin").is_file() or not (dec_s1 / "06_compress_pr_raw.bin").is_file():
            self.skipTest("Local decrypted V3.7/S1M2E assets not present")
        with tempfile.TemporaryDirectory() as td:
            logc3_out = Path(td) / "LOGC3.LMD"
            build_logc3_lmd(logc3_out, dec_v37=dec_v37, dec_s1m2e=dec_s1, reloc=True)
            logc3_info = info(logc3_out)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", logc3_info)
            self.assertLess(logc3_out.stat().st_size, 131072)

    def test_build_ps_mgr_lmd_reloc(self):
        from mods.photo_style_mgr.build_plugin import build_ps_mgr_lmd
        from tools.packaging.build_lmod import info

        with tempfile.TemporaryDirectory() as td:
            ps_out = Path(td) / "PS_MGR.LMD"
            build_ps_mgr_lmd(ps_out, reloc=True)
            ps_info = info(ps_out)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", ps_info)
            self.assertLess(ps_out.stat().st_size, 65536)

    def test_photo_style_child_rebind(self):
        # Run the real registration code with a writable model of the stock tables.
        # Move every child asset, roll back its firmware sites, and re-enter with a
        # different owner. Keep a second style resident throughout.
        src = r'''
#include <assert.h>
#include <string.h>
#include "mods/photo_style_mgr/ps_mgr_caves.h"
static u8 ram06[0x2000000], ram07[0x560000];
#undef BASE06
#undef BASE07
#define BASE06 ((u64)ram06)
#define BASE07 ((u64)ram07)
#include "mods/photo_style_mgr/ps_mgr_tables.h"
#define clean_dcache_line(va) ((void)(va))
#include "mods/photo_style_mgr/ps_mgr_plugin.c"

static unsigned patches, caves;
static const struct {const void *p; u32 n;} flushed_tables[] = {
    {&s_pathb,sizeof(s_pathb)}, {s_r2y_blk_tab,sizeof(s_r2y_blk_tab)},
    {s_exp_shift_tab,sizeof(s_exp_shift_tab)}, {s_pedestal_tab,sizeof(s_pedestal_tab)},
    {&s_sync_mask,8}, {&s_vlog_mask,8}, {&s_cinelike_mask,8},
    {s_tone_cases,sizeof(s_tone_cases)}, {s_styles,sizeof(s_styles)},
    {s_qmenu_title_tab,sizeof(s_qmenu_title_tab)},
};
static u32 flush_mask;
static struct { u64 va; u32 owner, len; u8 old[16]; } backups[64];
static void flush(const void *p, u32 n) {
    assert(p && n);
    for (unsigned i=0; i<sizeof(flushed_tables)/sizeof(flushed_tables[0]); i++)
        if (p == flushed_tables[i].p && n == flushed_tables[i].n)
            flush_mask |= 1u << i;
}
static u64 cave(u32 n, u64 near) {
    assert(n == 16); return near + 0x1000 + 16 * (++caves);
}
static int patch(u64 va, const void *old, const void *val, u32 len) {
    assert(memcmp((void *)va, old, len) == 0);
    assert(patches < 64 && len <= 16);
    backups[patches].va = va; backups[patches].owner = s_api->owner_slot;
    backups[patches].len = len; memcpy(backups[patches].old, old, len);
    memcpy((void *)va, val, len); patches++; return 0;
}
static int rollback(u32 owner) {
    int restored = 0;
    for (unsigned i = patches; i > 0; ) {
        --i;
        if (backups[i].owner == owner && backups[i].len) {
            memcpy((void *)backups[i].va, backups[i].old, backups[i].len);
            backups[i].len = 0; ++restored;
        }
    }
    return restored;
}
static int p8(u64 va, u8 a, u8 b) { return patch(va, &a, &b, 1); }
static int p16(u64 va, u16 a, u16 b) { return patch(va, &a, &b, 2); }
static int get(const char *k, u32 *v) { *v = 0; return 0; }
static int set(const char *k, u32 v) { return 0; }
static int done(void) { return 0; }
static void donor(u8 *tab, unsigned stride) {
    wr16_buf(tab, 15); wr16_buf(tab + stride, 0xffff);
}
struct assets {
    u8 cube[0xe64c], color[0x424], curves[0xd0], cmds[1];
    u32 coords[1]; u16 title[2]; signed char map[32];
};
static struct assets generations[3];
static struct s5m2_ps_desc describe(unsigned generation, u16 sid) {
    struct assets *a = &generations[generation];
    struct s5m2_ps_desc d = {0};
    d.struct_size = sizeof(d); d.style_id = sid; d.exif_code = sid;
    d.r2y_lut_17 = a->cube; d.r2y_lut_size = sizeof(a->cube);
    d.color_rec_424 = a->color; a->color[0] = generation + 1;
    d.title.pool = a->title; d.title.universal_len = 1;
    d.anchor_style_id = d.parent_template_id = 15;
    d.gid_small = sid; d.gid_large = sid + 64;
    d.rid_title = 0x100 + sid + generation;
    d.tone.mode = sid == 29 ? S5M2_PS_TONE_4LEVEL_CINELIKE : S5M2_PS_TONE_SINGLE_LOG;
    d.tone.curve_size = sizeof(a->curves); d.tone.curve_count = 1;
    d.tone.curves_blob = a->curves; d.tone.tone_map_4x8 = a->map;
    d.icon_small = (struct s5m2_ps_icon_desc){1,1,1,1,7,a->cmds,a->coords};
    a->cmds[0] = generation + 1; d.icon_large = d.icon_small;
    d.flags = sid == 29 ? S5M2_PS_FLAG_CINELIKE_DR :
                          S5M2_PS_FLAG_R2Y_PATH_VLOG | S5M2_PS_FLAG_VLOG_FAMILY;
    d.flags |= S5M2_PS_FLAG_PATHB_LUT | S5M2_PS_FLAG_DEDICATED_OWNER;
    if (sid == 31) d.flags |= S5M2_PS_FLAG_LOG_PARAMS;
    d.r2y_blk_offset = sid == 29 ? 16 : 95;
    d.exp_shift_ev = sid == 29 ? 256 : 555;
    return d;
}
int main(void) {
    struct s5m2_core_api api = {.api_ver=7, .patch_bytes=patch, .patch_u8=p8,
        .patch_u16=p16, .clean_dcache=flush, .flush_icache=flush, .cave_alloc=cave,
        .kv_get_u32=get, .kv_set_u32=set, .kv_flush=done};
    api.rollback_owner = rollback;
    s_api = &api; s_installed = 1;
    donor(s_main_tab,16); donor(s_short_tab,16); donor(s_parent_tab,32);
    donor(s_q_icon64_tab,64); donor(s_q_title64_tab,64);
    for (int i=0; i<6; i++) donor(s_u16_tabs[i],4);
    for (int i=0; i<2; i++) {
        wr32_buf(s_pb_tabs[i], 0xffffffff); donor(s_info_tabs[i],6);
    }
    donor(s_qmenu_grid_tab,8); donor(s_qmenu_title_tab,4);
    donor(s_pb12_sm_tab,4); donor(s_q_lbl8_tab,8);
    ram06[OFF06_TONE_MAP_BASE + 28] = ram06[OFF06_TONE_MAP_BASE + 30] = 16;
    struct s5m2_ps_desc a = describe(0,29), l = describe(1,31), next = describe(2,29);
    api.owner_slot = 2; assert(ps_mgr_register_style(&a) == 0);
    api.owner_slot = 3; assert(ps_mgr_register_style(&l) == 0);
    assert(s_pathb.cache_ids[20] == 0x10013 && s_pathb.cache_ids[21] == 0x10014);
    assert(!s_pathb.log_params[20] && s_pathb.log_params[21]);
    assert(s_tone_cases[0].color_idx == 20 && s_r2y_blk_tab[16] == 0);
    assert(s_sync_mask == 0x4a0019400ULL && s_vlog_mask == (1ULL << 31));
    assert(s_exp_shift_tab[29] == 256 && s_r2y_blk_tab[20] == 16);
    u32 key;
    next.r2y_pathb_cache_id = 0x1000c; assert(cache_key_for(&next,&key) < 0);
    next.r2y_pathb_cache_id = 0x10014; assert(cache_key_for(&next,&key) < 0);
    next.r2y_pathb_cache_id = 0;
    struct s5m2_ps_desc other = describe(0,32);
    other.r2y_pathb_cache_id = 0x10020;
    s_styles[1].desc.r2y_pathb_cache_id = other.r2y_pathb_cache_id;
    assert(cache_key_for(&other,&key) < 0);
    s_styles[1].desc.r2y_pathb_cache_id = 0x10014;
    unsigned prior = patches;
    assert(ps_mgr_register_style(&l) == 0 && patches == prior && caves == 2);
    ps_mgr_detach_style(&a, 3);
    assert(s_styles[0].active);
    ps_mgr_detach_style(&a, 2);
    assert(!s_styles[0].active && !s_pathb.cubes[20] && !s_styles[0].desc.title.pool);
    assert(!rd64((u64)s_tone_desc + 95 * 0x48 + 8));
    assert(s_pathb.cubes[21] == (u64)l.r2y_lut_17);
    assert(rollback(2) == 4);
    memset(&generations[0], 0xa5, sizeof(generations[0]));
    flush_mask = 0;
    next.exp_shift_ev = 0x101; next.r2y_blk_offset = 17;
    next.pedestal = (struct s5m2_ps_pedestal_desc){1,2,3,4};
    api.owner_slot = 4; assert(ps_mgr_register_style(&next) == 0);
    assert(s_exp_shift_tab[29] == 0x101 && s_r2y_blk_tab[20] == 17);
    assert(s_pedestal_tab[29].enable && s_pedestal_tab[29].w2 == 4);
    assert(s_style_count == 2 && s_exif_tab_cnt == 28 && s_tone_next_desc == 100);
    assert(s_styles[0].active && s_styles[0].desc.title.pool == next.title.pool);
    assert(s_pathb.cubes[20] == (u64)next.r2y_lut_17 && s_color_tab[20*0x424] == 3);
    assert(rd64((u64)s_tone_desc + 95*0x48 + 8) == (u64)next.tone.curves_blob);
    assert(s_tone_cases[0].color_idx == 20 && s_pathb.cache_ids[20] == 0x10013);
    assert(s_sync_mask == 0x4a0019400ULL && !s_pathb.log_params[20]);
    assert(ram06[OFF06_TONE_MAP_BASE + 28] == 0x25 && caves == 3);
    u64 a_stub = s_styles[0].path_a_stub;
    assert(rd32(a_stub) == enc_adrp(a_stub,(u64)next.r2y_lut_17,20));
    assert(rd32(a_stub + 4) == enc_add_imm(20,20,(u64)next.r2y_lut_17 & 4095,1));
    assert(rd16((u64)find_u16_tab_row(s_qmenu_title_tab,4,48,29)+2) == next.rid_title);
    u64 icon = rd64(BASE07 + OFF07_GBASE5 + 29*16);
    assert(icon && *(u8 *)(icon+24) == 3);
    assert(flush_mask == (1u << (sizeof(flushed_tables)/sizeof(flushed_tables[0]))) - 1);
    assert(patches == prior + 4);
    memset(&generations[0], 0, sizeof(generations[0]));
    a = describe(0,29);
    /* A reordered LIST may introduce the new owner before unloading the old. */
    api.owner_slot = 5;
    assert(ps_mgr_register_style(&a) == 0);
    assert(s_styles[0].owner == 5 && s_pathb.cubes[20] == (u64)a.r2y_lut_17);
    ps_mgr_detach_style(&next, 4);
    assert(rollback(4) == 0 && s_styles[0].active && caves == 4);
    assert(ram06[OFF06_TONE_MAP_BASE + 28] == 0x25);
    assert(rd16(BASE06 + OFF06_R2Y_JTAB_BASE + 29 * 2) != 0);
    assert(rd64(BASE07 + OFF07_GBASE5 + 29 * 16) == icon);
    assert(s_styles[1].active && s_pathb.cubes[21] == (u64)l.r2y_lut_17);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "rebind.c").write_text(src)
            subprocess.run(["cc", "-O1", "-I", str(ROOT), str(tmp / "rebind.c"),
                            "-o", str(tmp / "rebind")], check=True)
            subprocess.run([str(tmp / "rebind")], check=True)

    def test_ps_mgr_isp_caves_and_stock_continuations(self):
        import struct
        if not HAS_CLANG:
            self.skipTest("clang required")
        dec06 = Path("work/dec_v37_full/06_compress_pr_raw.bin")
        if dec06.is_file():
            raw06 = dec06.read_bytes()
            self.assertEqual(struct.unpack_from("<I", raw06, 0x80E430)[0], 0x39473A60)

        src = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "mods/photo_style_mgr/ps_mgr_caves.h"

struct rec {
    uint64_t site_va;
    uint32_t orig_insn;
    uint64_t stub_va;
    uint32_t stub_len;
    uint8_t bytes[256];
};
static struct rec g_recs[48];
static int g_nrec = 0;
static uint8_t g_cave[65536];
static uint32_t g_off = 0;

static uint64_t mock_cave_alloc(uint32_t size, uint64_t near_va) {
    uint32_t a = (size + 15u) & ~15u;
    uint64_t va = (uint64_t)(uintptr_t)&g_cave[g_off];
    g_off += a;
    (void)near_va;
    return va;
}
static void mock_flush(const void *p, uint32_t len) {
    g_recs[g_nrec].stub_va = (uint64_t)(uintptr_t)p;
    g_recs[g_nrec].stub_len = len;
    memcpy(g_recs[g_nrec].bytes, p, len);
}
static int mock_patch_u32(uint64_t va, uint32_t oldv, uint32_t newv) {
    g_recs[g_nrec].site_va = va;
    g_recs[g_nrec].orig_insn = oldv;
    (void)newv;
    g_nrec++;
    return 0;
}

int main(void) {
    struct s5m2_core_api api;
    uint32_t tone_max = 0x5Eu, exif_cnt = 26u;
    struct ps_tone_case_rec tone_cases[8];
    struct ps_pathb_tables pathb = {0};
    uint64_t sync_mask = 0x4a0019400ULL, show_mask = 0, vlog_mask = 0, cl_mask = 0;
    struct ps_pedestal_rec ped[64];
    uint16_t exp_shift[64], r2y_blk[28];

    memset(&api, 0, sizeof(api));
    api.cave_alloc = mock_cave_alloc;
    api.flush_icache = mock_flush;
    api.patch_u32 = mock_patch_u32;

    if (install_ps_mid_caves(&api, &tone_max, tone_cases, &exif_cnt,
                             &pathb, &sync_mask, ped, &show_mask, &vlog_mask,
                             exp_shift, &cl_mask, r2y_blk) != 0)
        return 1;
    printf("NREC=%d\n", g_nrec);
    for (int i = 0; i < g_nrec; i++) {
            printf("CAVE site=0x%llx stub=0x%llx orig=0x%08x len=%u hex=",
                   (unsigned long long)g_recs[i].site_va,
                   (unsigned long long)g_recs[i].stub_va,
                   g_recs[i].orig_insn, g_recs[i].stub_len);
            for (uint32_t j = 0; j < g_recs[i].stub_len; j++)
                printf("%02x", g_recs[i].bytes[j]);
            printf("\n");
    }
    return 0;
}
'''
        sys.path.insert(0, str(ROOT / "work/capstone"))
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
        with tempfile.TemporaryDirectory() as td:
            c_path = Path(td) / "blk_test.c"
            exe_path = Path(td) / "blk_test"
            c_path.write_text(src)
            subprocess.check_call(["cc", "-I.", str(c_path), "-o", str(exe_path)])
            out = subprocess.check_output([str(exe_path)], text=True)
        lines = out.strip().splitlines()
        recs = {}
        for line in lines[1:]:
            kv = dict(tok.split("=", 1) for tok in line.split()[1:])
            recs[int(kv["site"], 16) - 0x11CA36000] = kv
        self.assertEqual(len(recs), 31)
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        md.detail = True
        def code(off, size):
            rec = recs[off]
            if dec06.is_file():
                self.assertEqual(int(rec["orig"], 16), struct.unpack_from("<I", raw06, off)[0])
            return list(md.disasm(bytes.fromhex(rec["hex"])[:size], int(rec["stub"], 16)))
        def asm(off, size):
            return [(i.mnemonic, i.op_str) for i in code(off, size)]

        cube = asm(0x8104E4, 0x4c)
        self.assertEqual(cube[16:18], [("ldr", "w0, [x17, x0, lsl #2]"), ("str", "w0, [x25, #0x30]")])
        self.assertEqual([operands for op, operands in cube if op == "str"][:3],
                         ["x16, [x20, #0x68]", "x1, [x20, #0x70]", "x1, [x20, #0x78]"])
        self.assertIn(("ldrb", "w16, [x17, x0]"), asm(0x80DF00, 0x28))
        self.assertEqual(asm(0x984708, 0x34)[10:12], [("mov", "w0, #1"), ("mov", "w2, #0")])
        self.assertIn(("ldrh", "w0, [x17, #2]"), asm(0x4B1018, 0x70))
        sync = code(0x984060, 32)
        for insn in sync:
            self.assertFalse({"x4", "w4"} & {insn.reg_name(r) for r in insn.regs_access()[1]})
        self.assertEqual(sync[0].op_str, "w1, w1, #0xff")
        self.assertEqual(sync[5].op_str, "x2, [x2]")
        b2b = asm(0x7FC0A4, 36)
        self.assertEqual(b2b[0], ("ldrb", "w0, [x21, #8]"))
        self.assertEqual(b2b[7], ("mov", "w0, #0xf"))
        if dec06.is_file():
            block = list(md.disasm(raw06[0x7FC0BC:0x7FC14C], 0x7FC0BC))
            self.assertEqual([i.operands[1].mem.disp for i in block if i.mnemonic == "strh"],
                             list(range(0x7c, 0x9e, 2)))
        for off, ctx, scratch, value in [(0x7E13D0, 25, 1, 2), (0x7E4D44, 24, 1, 2),
                                          (0x7EBEB4, 22, 0, 20), (0x7FB540, 21, 1, 22)]:
            instructions = code(off, 40)
            self.assertEqual(instructions[0].op_str, f"w{scratch}, [x{ctx}, #0xb]")
            self.assertEqual(instructions[1].op_str, f"w{scratch}, w{scratch}, #0x1f")
            self.assertEqual(instructions[6].op_str, f"w{value}, w{value}, #0x80")
            self.assertEqual(instructions[7].mnemonic, "sxth")
            self.assertEqual(instructions[8].bytes, int(recs[off]["orig"], 16).to_bytes(4, "little"))
            self.assertFalse(any(i.update_flags for i in instructions))
        # On the host the backing buffer is outside B's 128 MiB window.
        # Check the encoded displacement modulo that window at every continuation.
        paths = {0x8104E4: {0x1c: 0x8104E8, 0x48: 0x80DF00},
                 0x80DF00: {0x18: 0x80DF04, 0x24: 0x80FA5C},
                 0x984708: {0x24: 0x98470C, 0x30: 0x984718},
                 0x7FC0A4: {0x20: 0x7FC0A8},
                 0x984060: {0x18: 0x98407C, 0x1c: 0x9840A4}}
        for off in (0x7E13D0, 0x7E4D44, 0x7EBEB4, 0x7FB540):
            paths[off] = {0x24: off + 4}
        for off, continuations in paths.items():
            for offset, target in continuations.items():
                words = bytes.fromhex(recs[off]["hex"])
                branch, = struct.unpack_from("<I", words, offset)
                pc = int(recs[off]["stub"], 16) + offset
                self.assertEqual(branch, 0x14000000 | (((0x11CA36000 + target - pc) // 4) & 0x3FFFFFF))
        if dec06.is_file():
            # Real-time LUT writes precede the Log-parameter site. No plugin
            # branch intercepts these writes or the upstream special-mode tests.
            self.assertFalse(any(0x80DEB8 <= off < 0x80DF00 for off in recs))
            for off in (0x7E7394, 0x7F678C, 0x802F48, 0x8037B0):
                gate = list(md.disasm(raw06[off:off+8], off))
                self.assertIn("#9]", gate[0].op_str)
                self.assertIn(gate[1].mnemonic, ("cbz", "cbnz"))
            self.assertEqual(list(md.disasm(raw06[0x984BF0:0x984BF4], 0x984BF0))[0].op_str,
                             "#0x983490")
        kv = recs[0x80E430]
        self.assertEqual(int(kv["orig"], 16), 0x39473A60)
        raw = bytes.fromhex(kv["hex"])
        self.assertEqual(len(raw), 0x70)
        # +0x38: str w0, [x25, #0x13e0]; +0x5c: str w16, [x25, #0x13e4]
        self.assertEqual(struct.unpack_from("<I", raw, 0x38)[0], 0xB913E320)
        self.assertEqual(struct.unpack_from("<I", raw, 0x5C)[0], 0xB913E730)
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        stub_va = int(kv["stub"], 16)
        insns = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(raw[:-8], stub_va)]
        self.assertIn("str w16, [x25, #0x13e4]", insns)
        exp_b = 0x14000000 | ((((0x11D244488 - (stub_va + 0x60)) // 4)) & 0x03FFFFFF)
        self.assertEqual(struct.unpack_from("<I", raw, 0x60)[0], exp_b)

    def test_build_isp_clean_lmd_reloc(self):
        from mods.plugins.isp_clean.build_plugin import build_isp_clean_lmd
        from tools.packaging.build_lmod import info

        with tempfile.TemporaryDirectory() as td:
            isp_out = Path(td) / "ISPCLEAN.LMD"
            build_isp_clean_lmd(isp_out, reloc=True)
            isp_info = info(isp_out)
            self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", isp_info)
            self.assertLess(isp_out.stat().st_size, 16384)


class OsdUiAndIspCleanHostTests(unittest.TestCase):
    @unittest.skipUnless(HAS_CLANG, "clang required")
    def test_category_mount_interaction_and_owner_lifecycle(self):
        here = Path(__file__).parent
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / "test_category"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(here / "test_category_host.c"), str(here / "test_category_plugin.c"),
                            "-o", str(exe)], check=True)
            result = subprocess.run([str(exe)], check=True, text=True, stdout=subprocess.PIPE)
            self.assertIn("Category API OK", result.stdout)

    @unittest.skipUnless(HAS_CLANG, "clang required")
    def test_standalone_category_plugin_build(self):
        from tools.packaging.build_lmod import TARGET_FW, build, info

        here = Path(__file__).parent
        with tempfile.TemporaryDirectory() as td:
            core = Path(td) / "LUMEN.LMD"
            plugin = Path(td) / "CATTEST.LMD"
            build(here.parent / "core_main.c", "LUMEN", 4, core, TARGET_FW, None)
            before = core.read_bytes()
            build(here / "test_category_plugin.c", "CATTEST", None, plugin, TARGET_FW, None, reloc=True)
            self.assertIn("ABI=2", info(plugin))
            self.assertIn("Test details".encode("utf-16-le"), plugin.read_bytes())
            self.assertNotIn("Test details".encode("utf-16-le"), before)
            self.assertNotIn(b"CATTEST", before)
            self.assertEqual(core.read_bytes(), before)

    @unittest.skipUnless(HAS_CLANG, "clang required")
    def test_lumen_achromatic_palette_and_contrast(self):
        # Exercise compiled paints and callbacks, including the independent
        # VG_CLEAR_COLOR path. Floating point here is host-only.
        src = r'''
#include <assert.h>
#include <math.h>
#include <string.h>
#include "mods/sd_loader/s5m2_ui_mgr.h"
#include "mods/plugins/isp_clean/isp_clean_plugin.c"

static double luminance(u32 rgba) {
    u32 gray = rgba >> 24;
    assert((rgba >> 8) == gray * 0x010101u);
    double v = gray / 255.0;
    return v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4);
}

static double ratio(u32 fg, u32 bg) {
    assert((fg & 255) == 255 && (bg & 255) == 255);
    double a = luminance(fg) + 0.05, b = luminance(bg) + 0.05;
    return a > b ? a / b : b / a;
}

int main(void) {
    for (int dark = 0; dark <= 1; dark++) {
        const struct ui_palette *c = &ui_palettes[dark];
        u32 paints[sizeof(*c) / sizeof(u32)];
        memcpy(paints, c, sizeof(paints));
        for (unsigned i = 0; i < sizeof(paints)/sizeof(*paints); i++)
            luminance(ui_rgba_to_vg(paints[i]));
        float clear;
        memcpy(&clear, &ui_panel_f32[dark], sizeof(clear));
        assert(clear == (c->panel >> 24) / 255.0f);
        assert(ratio(c->ink, c->panel) >= 4.5 && ratio(c->panel, c->active) >= 4.5);
        assert(ratio(c->muted, c->rail) >= 4.5 && ratio(c->muted, c->track) >= 4.5);
        assert(ratio(c->dim, c->panel) >= 4.5 && ratio(c->ink, c->raised) >= 4.5);
        assert(ratio(c->active, c->raised) >= 3 && ratio(c->thumb, c->off) >= 3);
        assert(ratio(c->active, c->off) >= 3 && ratio(c->edge, c->raised) >= 3);
        assert(ratio(c->edge, c->rail) >= 3 && ratio(c->edge, c->track) >= 3);
        for (int focused = 0; focused <= 1; focused++) {
            u32 bg = focused ? c->focus : c->panel;
            assert(ratio(c->ink, bg) >= 4.5 && ratio(c->muted, bg) >= 4.5);
            assert(ratio(c->active, bg) >= 3 && ratio(c->off, bg) >= 3);
            assert(ratio(c->symbol, bg) >= 3);
        }
    }
    assert(ui_hud_ink(0x123456feu, S5M2_HUD_TEXT) == S5M2_HUD_TEXT);
    assert(ui_hud_ink(S5M2_HUD_DOT(0xfe), S5M2_HUD_TEXT) == S5M2_HUD_DOT(0xff));
    assert(ratio(COL_HUD_EDGE, COL_HUD_BG) >= 3);
    for (unsigned mask = 0; mask <= 0x7ff; mask++) {
        u16 text[64];
        u32 dot = 0, ink = 0, pill = 0;
        s_active_mask = mask;
        isp_page_get_status_pill(text, 64, &pill);
        assert(isp_hud_format(text, 64, &dot, &ink) > 0);
        assert(ratio(pill, COL_HUD_BG) >= 4.5 && ratio(dot, COL_HUD_BG) >= 3);
        assert(ratio(ink, COL_HUD_BG) >= 4.5);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / "palette"
            subprocess.run(["clang", "-I", str(ROOT), "-x", "c", "-", "-lm", "-o", str(exe)],
                           input=src, text=True, check=True)
            subprocess.run([str(exe)], check=True)

    def test_pure_int_f32_parity_and_ui_mgr_host(self):
        import struct
        if not HAS_CLANG:
            self.skipTest("clang required")
        src = r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "mods/sd_loader/s5m2_ui_mgr.h"
#include "mods/sd_loader/s5m2_gset.h"
#include "mods/plugins/isp_clean/isp_clean_plugin.c"

static struct s5m2_ui_state g_ui;
static int g_kv_writes = 0;
static u32 g_last_alpha = 99u;
static u32 g_last_hud = 99u;
static u32 g_last_combo = 99u;
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, option_open) == 67288,
               "update QEMU modal-state probe with the UI layout");
static int g_quick_calls = 0;
static int g_toggle_calls = 0;
static int g_reset_calls = 0;
static int g_slot14_osd = 0;
static int g_mod_toggles = 0;
static u32 g_last_mod_idx = 99u;
static struct s5m2_core_ledger g_ledger;

_Static_assert(__builtin_offsetof(struct s5m2_core_api, osd_set_open) == 352, "v8/v9 API end");
_Static_assert(__builtin_offsetof(struct s5m2_core_api, osd_place_rows) == 360, "v10 API tail");
_Static_assert(__builtin_offsetof(struct s5m2_core_api, osd_mount) == 368, "v11 API tail");
_Static_assert(S5M2_CORE_API_VER >= 11 && UI_MOUNT == 15 && UI_MODULES == 4 &&
               UI_GUARD == 5 && UI_STATUS == 6, "QEMU v11 probe");
_Static_assert(sizeof(struct s5m2_osd_page_desc) == 56, "v8 descriptor");
_Static_assert(sizeof(struct s5m2_osd_item_view) == 64, "v9 view");
_Static_assert(sizeof(struct s5m2_osd_mount) == 72, "v11 descriptor");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, page_count) == 64 &&
               __builtin_offsetof(struct s5m2_ui_state, hud_count) == 68 &&
               __builtin_offsetof(struct s5m2_ui_state, pages) == 200 &&
               sizeof(struct s5m2_ui_page_slot) == 64 &&
               __builtin_offsetof(struct s5m2_ui_state, huds) == 712 &&
               sizeof(((struct s5m2_ui_state *)0)->huds) == 128, "page and HUD cleanup probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, mounts) == 67336 &&
               __builtin_offsetof(struct s5m2_ui_mount_set, count) == 0 &&
               sizeof(struct s5m2_ui_mount_set) == 872 &&
               sizeof(((struct s5m2_ui_state *)0)->mounts) == 6976 &&
               __builtin_offsetof(struct s5m2_ui_state, tree_count) == 74536, "mount cleanup probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, last_mode) == 67324, "mode probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, vg_ready) == 864, "VG probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, last_vg_text_rc) == 65648, "FDL probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, subpage) == 67296, "page probe");
_Static_assert(__builtin_offsetof(struct s5m2_ui_state, dark) == 67312, "theme probe");
_Static_assert(__builtin_offsetof(struct s5m2_core_plugin_record, reserved) == 37 &&
               S5M2_PLG_REC_DESIRED_OFF == (1u << 2), "Flash Fast pending-enable probe");
static u32 choice = 1, commits, theme, fail_flush, page_resets;
static u32 isp_cnt(void) { return 13; }
static u32 pg_cnt(void) { return 10u; }
static int pg_item(u32 idx, struct s5m2_osd_item_view *out) {
    static const u16 *const options[] = {u"A", u"B", u"C"};
    out->val_kind = S5M2_OSD_VAL_TOGGLE;
    if (idx == 3) {
        out->val_kind = S5M2_OSD_VAL_PRESET;
        out->options = options; out->option_count = 3; out->current_option = choice;
    }
    out->name_u16 = u"Item";
    return 0;
}
static int pg_act(u32 idx, u32 kind) {
    (void)idx;
    if (kind >= S5M2_OSD_ACT_SELECT) { choice = kind - S5M2_OSD_ACT_SELECT; commits++; }
    else if (kind == S5M2_OSD_ACT_QUICK) g_quick_calls++;
    else if (kind == S5M2_OSD_ACT_RESET) g_reset_calls++;
    else if (kind == S5M2_OSD_ACT_RESET_PAGE) page_resets++;
    else g_toggle_calls++;
    return 0;
}
static int mock_kv_set(const char *ns, const char *key, u32 val) {
    (void)ns;
    g_kv_writes++;
    if (!strcmp(ns, "s5m2dk") && !strcmp(key, "theme")) theme = val;
    if (strcmp(key, "osd_alpha") == 0) g_last_alpha = val;
    if (strcmp(key, "osd_hud") == 0) g_last_hud = val;
    if (strcmp(key, "osd_combo") == 0) g_last_combo = val;
    return 0;
}
static int mock_kv_flush(void) { return fail_flush; }
static int mock_is_slot_osd(u8 slot) { return (slot == 0x14u) ? g_slot14_osd : 0; }
static const struct s5m2_core_ledger *mock_get_ledger(void) { return &g_ledger; }
static int mock_toggle_mod(u32 rec_idx) {
    g_mod_toggles++;
    g_last_mod_idx = rec_idx;
    if (rec_idx < g_ledger.listed_count)
        g_ledger.records[rec_idx].reserved[0] ^= S5M2_PLG_REC_DESIRED_OFF;
    return 0;
}

static const struct s5m2_osd_page_desc k_pg = {
    u"ISP Clean", u"Test", pg_cnt, pg_item, pg_act, 0, 0
};
static const struct s5m2_ui_mgr_ops k_ops = {
    mock_kv_set, mock_kv_flush, 0, mock_is_slot_osd, 0, 0, mock_get_ledger, mock_toggle_mod
};

int main(void) {
    /* 1. Verify IEEE-754 f32 pure-integer conversion & arithmetic */
    int ints[] = {0, 1, -1, 2, -2, 17, -99, 255, 640, 960, -960, 4095, -4096};
    for (size_t i = 0; i < sizeof(ints)/sizeof(ints[0]); i++) {
        float fv = (float)ints[i];
        uint32_t exp_b = 0;
        memcpy(&exp_b, &fv, 4);
        uint32_t got_b = s5m2_f32_from_i32(ints[i]);
        if (got_b != exp_b) {
            fprintf(stderr, "f32_from_i32(%d): exp %08x got %08x\n", ints[i], exp_b, got_b);
            return 1;
        }
    }
    float a = 0.875f, b = 18.25f, c = 960.0f;
    uint32_t ab, bb, cb, mb, sb;
    memcpy(&ab, &a, 4); memcpy(&bb, &b, 4); memcpy(&cb, &c, 4);
    float mul_f = a * b, sub_f = c - mul_f - 56.0f;
    memcpy(&mb, &mul_f, 4); memcpy(&sb, &sub_f, 4);
    if (s5m2_f32_mul(ab, bb) != mb) {
        fprintf(stderr, "f32_mul mismatch: %08x vs %08x\n", s5m2_f32_mul(ab, bb), mb);
        return 2;
    }
    if (s5m2_f32_sub(s5m2_f32_sub(cb, mb), s5m2_f32_from_i32(56)) != sb) {
        fprintf(stderr, "f32_sub mismatch\n");
        return 3;
    }

    /* 2. UI state machine & KeyPacket anti-passthrough */
    memset(&g_ledger, 0, sizeof(g_ledger));
    g_ledger.magic = S5M2_LEDGER_MAGIC;
    g_ledger.listed_count = 3u;
    g_ledger.loaded_count = 2u;
    strcpy(g_ledger.records[0].name, "PS_MGR.LMD");
    g_ledger.records[0].status = S5M2_PLG_OK;
    g_ledger.records[0].reserved[0] = S5M2_PLG_REC_CORE;
    strcpy(g_ledger.records[1].name, "CINEA2.LMD");
    g_ledger.records[1].status = S5M2_PLG_OK;
    strcpy(g_ledger.records[2].name, "LOGC3.LMD");
    g_ledger.records[2].status = S5M2_PLG_DISABLED;
    g_ledger.records[2].reserved[0] = S5M2_PLG_REC_DESIRED_OFF;

    memset(&g_ui, 0, sizeof(g_ui));
    g_ui.magic = S5M2_UI_MAGIC;
    g_ui.hud_enabled = 1u;
    if (ui_register_page(&g_ui,&g_ledger,3,&k_pg)) return 70;
    g_ui.subpage = UI_PLUGIN;
    g_ui.focus_pane = S5M2_UI_FOCUS_LIST;

    struct s5m2_key_packet pkt;
    memset(&pkt, 0, sizeof(pkt));
    pkt.switches[0] = 0x5Au; /* Power switch / mode dial must survive scrub */
    pkt.switches[15] = 0xA5u;
    pkt.bank0.state = S5M2_K0_UP;
    pkt.bank0.press = S5M2_K0_UP;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 0) return 4;
    if (pkt.bank0.press != S5M2_K0_UP) return 5; /* Passthrough when closed */

    /* DISP + Q while closed must NOT trigger OSD (combo hotkey removed; passes through untouched) */
    memset(&pkt, 0, sizeof(pkt));
    pkt.switches[0] = 0x5Au; pkt.switches[15] = 0xA5u;
    pkt.bank0.state = S5M2_K0_DISP | S5M2_K0_Q_MENU;
    pkt.bank0.press = S5M2_K0_Q_MENU;
    pkt.ctrl_dial_delta = 3;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 0 || g_ui.open != 0u) return 6;
    if (pkt.bank0.press != S5M2_K0_Q_MENU || pkt.ctrl_dial_delta != 3) return 7;
    if (pkt.switches[0] != 0x5Au || pkt.switches[15] != 0xA5u) return 8;

    /* Open OSD programmatically (simulating native Fn / My Menu entry) */
    g_ui.open = 1u;
    memset(&pkt, 0, sizeof(pkt));
    pkt.switches[0] = 0x5Au; pkt.switches[15] = 0xA5u;
    pkt.bank0.press = S5M2_K0_DOWN;
    pkt.ctrl_dial_delta = 5;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 1 || g_ui.selected_row != 1u) return 8;
    if (pkt.bank0.press != 0u || pkt.ctrl_dial_delta != 0) return 8;
    if (pkt.switches[0] != 0x5Au || pkt.switches[15] != 0xA5u) return 8;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_UP;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_ui.selected_row != 0u || g_ui.dirty != 1u) return 8;

    /* Pure release / idle hold packet does not mark dirty (prevents release flicker) */
    g_ui.dirty = 0u;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.release = S5M2_K0_UP;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 1 || pkt.bank0.release != 0u) return 8;
    if (g_ui.dirty != 0u) return 8;

    /* Navigate UP wraps to row 9, DOWN wraps to row 0 */
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_UP;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_ui.selected_row != 9u) return 9;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_DOWN;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_ui.selected_row != 0u) return 10;

    g_ui.selected_row = 3;
    pkt.bank0.press = S5M2_K0_SET; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    if (!g_ui.option_open || g_ui.option_cursor != 1 || commits) return 71;
    pkt.bank0.press = S5M2_K0_DOWN; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    if (choice != 1 || g_ui.option_cursor != 2 || g_ui.selected_row != 3) return 72;
    pkt.bank1.press = S5M2_K1_RETURN; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    if (!g_ui.open || g_ui.option_open || commits) return 73;
    pkt.bank2.press = S5M2_K2_JOY_CENTER; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    pkt.bank1.repeat = S5M2_K1_FRONT_DIAL_L; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    pkt.bank0.press = S5M2_K0_SET; ui_process_key_packet(&g_ui,&pkt,&k_ops);
    if (choice != 0 || commits != 1 || g_ui.option_open || !g_ui.open) return 74;
    g_ui.selected_row = 0;

    /* SET toggles row 0 */
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_SET;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_toggle_calls != 1) return 11;

    /* Q cycles Quick Preset when Q is NOT bound to 0x0130 */
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_Q_MENU;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_quick_calls != 1 || g_ui.open != 1u) return 12;

    /* A legacy page with no placement stays reachable under Extensions. */
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); return 100; } } while (0)
#define KEY(k) do { memset(&pkt,0,sizeof(pkt)); pkt.bank0.press = S5M2_K0_##k; \
    CHECK(ui_process_key_packet(&g_ui,&pkt,&k_ops) && !pkt.bank0.press); } while (0)
    KEY(DISP);
    CHECK(!g_ui.translucent && g_last_alpha == 99 && !g_ui.dialog);
    CHECK(ui_row_count(&g_ui,UI_EXTENSIONS,&k_ops) == 5);
    struct ui_row row;
    CHECK(!ui_get_row(&g_ui,UI_EXTENSIONS,4,&row,&k_ops) && row.index == UI_PLUGIN);
    CHECK(!ui_get_row(&g_ui,UI_DISPLAY,0,&row,&k_ops) && row.disabled);
    CHECK(!ui_get_row(&g_ui,UI_SHOOT,1,&row,&k_ops) && row.disabled);
    CHECK(!ui_get_row(&g_ui,UI_QUALITY,1,&row,&k_ops) && row.index == UI_MODULES);
    CHECK(!ui_get_row(&g_ui,UI_PLUGIN,1,&row,&k_ops) && !row.item.options);

    /* Owner lookup, atomic registration, rejection and sparse page slots. */
    g_ledger.listed_count = 6;
    strcpy(g_ledger.records[3].name,"ISPCLEAN.LMD");
    strcpy(g_ledger.records[4].name,"FLSHFST.LMD");
    strcpy(g_ledger.records[5].name,"SHUTTER.LMD");
    const struct s5m2_osd_reset reset = {.prompt={u"Reset?"}};
    const struct s5m2_osd_mount flash[] = {
        {.category=UI_SHOOT, .order=100, .kind=S5M2_OSD_SUBPAGE, .count=5,
         .title={u"Speed"}, .reset=&reset},
        {.category=UI_DISPLAY, .order=100, .first=5, .count=1}
    };
    const struct s5m2_osd_mount sound = {.category=UI_SHOOT,.order=200,.count=1};
    const struct s5m2_osd_mount invalid[] = {
        {.category=UI_SHOOT,.count=1}, {.category=UI_DISPLAY,.first=9,.count=5}
    };
    CHECK(ui_mount(&g_ui,&g_ledger,42,isp_menu,5) == -1);
    CHECK(ui_mount(&g_ui,&g_ledger,3,isp_menu,5) == -2);
    g_ui.pages[0].desc.get_count = isp_cnt;
    CHECK(!ui_mount(&g_ui,&g_ledger,3,isp_menu,5));
    CHECK(ui_mount(&g_ui,&g_ledger,3,invalid,2) == -2 && g_ui.mounts[0].count == 5);
    g_ui.pages[4] = g_ui.pages[0]; g_ui.pages[4].owner_slot = 4;
    g_ui.pages[6] = g_ui.pages[0]; g_ui.pages[6].owner_slot = 5;
    CHECK(ui_mount(&g_ui,&g_ledger,4,isp_menu,5) == -3); /* conflicting inline reset */
    CHECK(!ui_mount(&g_ui,&g_ledger,5,&sound,1) && !ui_mount(&g_ui,&g_ledger,4,flash,2));
    CHECK(ui_row_count(&g_ui,UI_QUALITY,&k_ops) == 4);
    CHECK(ui_row_count(&g_ui,UI_SHOOT,&k_ops) == 3);
    CHECK(ui_row_count(&g_ui,UI_DISPLAY,&k_ops) == 2);
    CHECK(ui_row_count(&g_ui,UI_EXTENSIONS,&k_ops) == 4);
    CHECK(!ui_get_row(&g_ui,UI_SHOOT,2,&row,&k_ops) && row.index == 12);
    CHECK(!ui_get_row(&g_ui,UI_DISPLAY,0,&row,&k_ops) && row.index == 5 && !row.disabled);
    CHECK(!ui_get_row(&g_ui,UI_QUALITY,1,&row,&k_ops) && row.meter_count == 5);
    CHECK(row.index == UI_MOUNT+1 && row.icon == S5M2_ICON_BASIC);
    CHECK(!ui_get_row(&g_ui,UI_MOUNT+2,4,&row,&k_ops) && row.index == 11);
    CHECK(!ui_get_row(&g_ui,UI_SHOOT,0,&row,&k_ops) && row.index == UI_MOUNT+4);

    ui_reset_navigation(&g_ui);
    KEY(DOWN); KEY(SET);
    CHECK(g_ui.subpage == UI_MOUNT+1 && !g_ui.selected_row);
    KEY(DELETE); CHECK(!g_ui.subpage && g_ui.selected_row == 1);
    KEY(DISP); CHECK(g_ui.dialog == DLG_CATEGORY && !g_ui.accept);
    KEY(SET); CHECK(!page_resets);
    KEY(DISP); KEY(RIGHT); KEY(SET); CHECK(page_resets == 1 && !g_reset_calls);
    KEY(DELETE); KEY(DOWN); KEY(RIGHT); KEY(SET);
    CHECK(g_ui.subpage == UI_MOUNT+4);
    KEY(DISP); KEY(RIGHT); KEY(SET); CHECK(page_resets == 2);
    KEY(DELETE); KEY(DELETE); KEY(DOWN); KEY(SET); KEY(DOWN);
    CHECK(g_ui.active_tab == UI_DISPLAY && g_ui.selected_row == 1);
    fail_flush = 1; KEY(RIGHT);
    CHECK(!g_ui.dark && !theme && g_ui.notice == MSG_ERROR);
    fail_flush = 0; KEY(RIGHT);
    CHECK(g_ui.dark && theme && g_kv_writes == 3);
    KEY(RIGHT); CHECK(g_kv_writes == 3);
    KEY(DELETE); KEY(DOWN); KEY(RIGHT); KEY(SET);
    CHECK(g_ui.subpage == UI_MODULES && !g_mod_toggles);
    CHECK(ui_row_count(&g_ui,UI_MODULES,&k_ops) == 5);
    CHECK(ui_is_protected_mod_name("pS_mGr.LmD") && ui_is_protected_mod_name("LUMEN.LMD"));
    CHECK(!ui_get_row(&g_ui,UI_MODULES,0,&row,&k_ops) && row.index == 1 && row.item.is_on);
    CHECK(!ui_get_row(&g_ui,UI_MODULES,1,&row,&k_ops) && row.index == 2 && !row.item.is_on);
    KEY(SET); CHECK(g_mod_toggles == 1 && g_last_mod_idx == 1);
    CHECK(!ui_get_row(&g_ui,UI_MODULES,0,&row,&k_ops) && !row.item.is_on && row.item.val_u16);
    KEY(DISP); CHECK(g_ui.dialog == DLG_RESTART && !g_ui.accept);
    KEY(RIGHT); KEY(DELETE); CHECK(g_ui.open && !g_ui.dialog);
    KEY(SET); CHECK(g_mod_toggles == 2 && !ui_header_action(&g_ui,UI_MODULES,&k_ops));
    KEY(DOWN); KEY(SET); CHECK(g_mod_toggles == 3 && g_last_mod_idx == 2);
    CHECK(!ui_get_row(&g_ui,UI_MODULES,1,&row,&k_ops) && row.item.is_on && row.item.val_u16);
    KEY(DELETE); KEY(DOWN); KEY(SET); CHECK(g_ui.subpage == UI_GUARD);
    KEY(DELETE); KEY(DOWN); KEY(SET); CHECK(g_ui.subpage == UI_STATUS);
    KEY(DISP); CHECK(g_ui.diag_active);
    KEY(DISP); CHECK(!g_ui.diag_active);
    KEY(DELETE); KEY(DOWN); KEY(SET);
    CHECK(g_ui.dialog == DLG_RESET && !g_ui.accept);
    KEY(RIGHT); KEY(SET);
    CHECK(g_reset_calls == 3 && g_ui.dark && g_mod_toggles == 3 && g_ui.notice == MSG_RESET);
    KEY(DELETE); KEY(DOWN);
    CHECK(g_ui.active_tab == UI_QUALITY && g_ui.selected_row == 1);
    KEY(UP); KEY(UP); CHECK(g_ui.active_tab == UI_DISPLAY && g_ui.selected_row == 1);
    ui_unregister_owner(&g_ui,&g_ledger,4);
    CHECK(!g_ui.pages[4].active && !g_ui.mounts[4].count);
    CHECK(g_ui.mounts[0].count == 5 && g_ui.mounts[6].count == 1);
    CHECK(!ui_get_row(&g_ui,UI_DISPLAY,0,&row,&k_ops) && row.disabled);
    KEY(SET); CHECK(g_ui.selected_row == 1);
    KEY(UP); CHECK(g_ui.selected_row == 2);
#undef KEY
#undef CHECK

    /* When Q IS bound to 0x0130, pressing Q closes OSD */
    g_slot14_osd = 1;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_Q_MENU;
    ui_process_key_packet(&g_ui, &pkt, &k_ops);
    if (g_ui.open != 0u) return 17;

    /* Shutter S1 half-press exits OSD and passes ONLY SHUTTER_HALF bit through to camera */
    g_ui.open = 1u;
    g_ui.dirty = 0u;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_SHUTTER_HALF | S5M2_K0_UP;
    pkt.bank0.state = S5M2_K0_SHUTTER_HALF | S5M2_K0_UP;
    pkt.ctrl_dial_delta = 4;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 1 || g_ui.open != 0u || g_ui.dirty != 1u) return 28;
    if (pkt.bank0.press != S5M2_K0_SHUTTER_HALF || pkt.bank0.state != S5M2_K0_SHUTTER_HALF || pkt.ctrl_dial_delta != 0) return 29;

    /* Shutter S2 full-press exits OSD and scrubs SHUTTER_FULL so camera returns safely without shooting */
    g_ui.open = 1u;
    g_ui.dirty = 0u;
    memset(&pkt, 0, sizeof(pkt));
    pkt.bank0.press = S5M2_K0_SHUTTER_FULL;
    pkt.bank0.state = S5M2_K0_SHUTTER_FULL;
    if (ui_process_key_packet(&g_ui, &pkt, &k_ops) != 1 || g_ui.open != 0u || g_ui.dirty != 1u) return 30;
    if (pkt.bank0.press != 0u || pkt.bank0.state != 0u) return 31;

    /* 4. Verify dense 23-slot My Menu array compact-remove & indexed re-insert */
    static u16 mm[S5M2_MYMENU_SLOT_CNT];
    for (int m = 0; m < (int)S5M2_MYMENU_SLOT_CNT; m++) mm[m] = 0xFFFFu;
    mm[0] = 0x0010u; mm[1] = S5M2_MYMENU_ID_S5M2DK_OSD; mm[2] = 0x0022u;
    if (ui_mymenu_find_in_arr(mm, S5M2_MYMENU_ID_S5M2DK_OSD) != 1) return 21;
    if (ui_mymenu_count_arr(mm) != 3u) return 22;
    if (ui_mymenu_compact_remove(mm, S5M2_MYMENU_ID_S5M2DK_OSD) != 1u) return 23;
    if (mm[0] != 0x0010u || mm[1] != 0x0022u || mm[2] != 0xFFFFu || ui_mymenu_count_arr(mm) != 2u) return 24;
    if (ui_mymenu_insert_at(mm, S5M2_MYMENU_ID_S5M2DK_OSD, 1u) != 1) return 25;
    if (mm[0] != 0x0010u || mm[1] != S5M2_MYMENU_ID_S5M2DK_OSD || mm[2] != 0x0022u || mm[3] != 0xFFFFu) return 26;
    for (int m = 0; m < (int)S5M2_MYMENU_SLOT_CNT; m++) mm[m] = (u16)(0x0100u + m);
    if (ui_mymenu_insert_at(mm, S5M2_MYMENU_ID_S5M2DK_OSD, 0u) != 0) return 27;

    /* 5. Verify 64-slot Guarded-Setting capacity for 26 Fn slots + 21 PS/Video slots = 47 slots */
    static struct s5m2_core_rt rt;
    static struct s5m2_kv_store kv;
    static u8 host_io[8192];
    static u16 fake_eep[33];
    static u16 fake_live[33];
    memset(&rt, 0, sizeof(rt));
    rt.magic = S5M2_CORE_RT_MAGIC;
    s5m2_kv_init(&kv, 0, 0, host_io, sizeof(host_io));
    struct s5m2_gset_ops gs_ops = {0, 0, 0, 0, 0};
    for (int s = 0; s < 48; s++) {
        char kbuf[16];
        snprintf(kbuf, sizeof(kbuf), "gs_t%02d", s);
        fake_eep[s % 33] = 0x0036u;
        fake_live[s % 33] = 0x0036u;
        struct s5m2_guarded_setting gs = {
            kbuf, (u64)(uintptr_t)&fake_eep[s % 33], (u64)(uintptr_t)&fake_live[s % 33],
            2u, 0u, 0x0130u, 0x0036u, S5M2_GS_FLAG_RESTORE_ON_BOOT
        };
        if (s5m2_gset_register(&rt, &kv, &gs_ops, 0xFEu, "s5m2dk", &gs) < 0) return 18;
    }
    if (rt.gsets_used != 48u) return 19;

    /* 6. Verify 0xFC GR0-only output-scoped layer vote & trace ring */
    g_ui.magic = S5M2_UI_MAGIC;
    g_ui.vote_active_out = 0xFFu;
    g_ui.layer_hidden = 0u;
    g_ui.trace_seq = 0u;
    g_ui.trace_head = 0u;
    ui_set_layer_vote(&g_ui, 1u);
    if (g_ui.layer_hidden != 1u || g_ui.vote_active_out != 0u || g_ui.vote_saved_val != S5M2_DISP_VOTE_ALLOW_ALL)
        return 32;
    if (g_ui.trace_seq != 1u || g_ui.trace[0].ev != S5M2_UI_EV_VOTE_SET || g_ui.trace[0].arg0 != 0xFCu)
        return 33;
    ui_set_layer_vote(&g_ui, 0u);
    if (g_ui.layer_hidden != 0u || g_ui.vote_active_out != 0xFFu || g_ui.trace_seq != 2u ||
        g_ui.trace[1].ev != S5M2_UI_EV_VOTE_RESTORE || g_ui.trace[1].arg0 != S5M2_DISP_VOTE_ALLOW_ALL)
        return 34;

    printf("OSD UI & GuardedSetting 64-slot host test OK\n");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            c_path = Path(td) / "test_ui_host.c"
            exe = Path(td) / "test_ui_host"
            c_path.write_text(src)
            subprocess.run(["clang", "-Wall", "-Wextra", "-I", str(ROOT), str(c_path), "-o", str(exe)], check=True)
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
            self.assertIn("OSD UI & GuardedSetting 64-slot host test OK", res.stdout)

    def test_static_binary_audit_p13_and_isp_clean(self):
        import re, struct
        dec_v37 = ROOT / "work/dec_v37_full"
        if not (dec_v37 / "05_program.bin").is_file() or not (dec_v37 / "06_compress_pr_raw.bin").is_file():
            self.skipTest("Local decrypted V3.7 binaries not present")
        p05 = (dec_v37 / "05_program.bin").read_bytes()
        p06 = (dec_v37 / "06_compress_pr_raw.bin").read_bytes()
        p07 = (dec_v37 / "07_postboot1_r.bin").read_bytes()

        def rd32(va: int) -> int:
            if 0x10F926000 <= va < 0x10F926000 + len(p05) - 0x200:
                return struct.unpack_from("<I", p05, va - 0x10F926000 + 0x200)[0]
            if 0x11CA36000 <= va < 0x11CA36000 + len(p06):
                return struct.unpack_from("<I", p06, va - 0x11CA36000)[0]
            if 0x11EDB6000 <= va < 0x11EDB6000 + len(p07):
                return struct.unpack_from("<I", p07, va - 0x11EDB6000)[0]
            raise AssertionError(f"VA out of range: {hex(va)}")

        isp_src = (ROOT / "mods/plugins/isp_clean/isp_clean_plugin.c").read_text()
        sites = re.findall(r"\{\s*0x([0-9A-Fa-f]+)ULL,\s*0x([0-9A-Fa-f]+)u,\s*0x([0-9A-Fa-f]+)u\s*\}", isp_src)
        self.assertEqual(len(sites), 30)
        for va_s, stock_s, patch_s in sites:
            va = int(va_s, 16)
            stock = int(stock_s, 16)
            patch = int(patch_s, 16)
            self.assertNotEqual(stock, patch)
            # Zero eep_* RAM copy touch
            self.assertFalse(0x10F810000 <= va < 0x10F916400, f"eep_* violation at {hex(va)}")
            self.assertEqual(rd32(va), stock, f"Stock mismatch at {hex(va)}")

        # Zero VA_G_OSD_FORCE_REDRAW (0x1212D9C78) writes in sd_loader & verify 0x11EF3BC80 BL word
        for p in sorted((ROOT / "mods/sd_loader").glob("*.[ch]")):
            txt = p.read_text()
            self.assertNotIn("0x1212D9C78", txt, f"Forbidden 0x1212D9C78 reference in {p.name}")
            self.assertNotIn("VA_G_OSD_FORCE_REDRAW", txt, f"Forbidden VA_G_OSD_FORCE_REDRAW in {p.name}")
        self.assertEqual(rd32(0x11D008258) | (rd32(0x11D00825C) << 32), 0x115D9B150)
        self.assertEqual(rd32(0x11EF3BC80), 0x9770A6A0, "OSD mailbox recv BL mismatch at 0x11EF3BC80")


if __name__ == "__main__":
    unittest.main()
