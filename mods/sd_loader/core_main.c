/* mods/sd_loader/core_main.c -- S5M2 V3.7 L2 Core Runtime (LUMEN.LMD, Slot 4 @ 0x102A00000).
 *
 * Loaded once from \LUMIX\LUMEN.LMD by Stage-1 sd_loader after DFS_Mount returns.
 * Responsibilities:
 *   1. Maintain S5M2_CORE_RT_VA ('S5CR') across same-boot DFS_Mount re-entries so
 *      rollback logs, deinit callbacks, and the 1.25 MiB Tier-2 code arena survive.
 *   2. Install idempotent SysPowerOffFinal hook (06+0x5087F0 -> cave 06+0x1690B0) that
 *      runs on_deinit(DEINIT_POWER_OFF), rolls back all patches, returns SMU slabs,
 *      restores itself, and resets Stage-1 done/consecutive_fail with zero SD I/O.
 *   3. Initialize S5M2_LEDGER_VA ('DKLG'), SMU wholesale heap ('S5HP'), A/B KV,
 *      and strictly load LMOD v1 (fixed slot) or LMOD v2 (zero-base relocatable)
 *      plugins listed in \LUMIX\MODS\LIST.TXT.
 */
#include "core_api.h"
#include "sd_session.h"
#include "s5m2_kv.h"
#include "s5m2_heap.h"
#include "s5m2_code_arena.h"
#include "s5m2_hook.h"
#include "s5m2_gset.h"
#include "s5m2_ui_mgr.h"

/* Official S5M2 V3.7 (06_compress_pr) SMU & OS synchronization symbols */
#define SMU_READY_FLAG_VA  0x11728D660ULL
#define FN_SMU_ALLOC       0x11D331930ULL
#define FN_SMU_RELEASE     0x11D331AC0ULL
#define FN_SMU_GET_ADDR    0x11D331E20ULL
#define FN_SMU_GET_SIZE    0x11D331F00ULL
#define FN_SMU_IS_VALID    0x11D337870ULL
#define FN_PA_TO_CACHED    0x11D1E87C0ULL
#define FN_OS_SPIN_LOCK    0x11CA376F4ULL
#define FN_OS_SPIN_UNLOCK  0x11CA36C0CULL
#define SMU_LOCK_ID        0x0Fu

/* P0.1: SysPowerOffFinal hook (06+0x5087F0) & PowerOff_FlushAndShutdown pre-EEPROM hook (06+0x5EDC10) */
#define PWROFF_HOOK_VA      0x11CF3E7F0ULL
#define PWROFF_TRAMP_VA     0x11CB9F0B0ULL
#define PWROFF_ORIG_INSN    0xA9BB53F3u /* stp x19, x20, [sp, #-0x50]! */
#define PWROFF_PRE_HOOK_VA  0x11D023C10ULL
#define PWROFF_PRE_TRAMP_VA 0x11CB9F0C0ULL
#define PWROFF_PRE_ORIG_INSN 0xF81F0FFEu /* str x30, [sp, #-0x10]! */

#define STAGE1_MAGIC_LMOD  0x5453444Cu /* "LDST" */
#define CORE_TOTAL_SLOTS   (LMOD_SLOT_COUNT - 1u + S5M2_PSLOT_COUNT + S5M2_LSLOT_COUNT)

_Static_assert(sizeof(struct s5m2_heap_state) <= S5M2_HEAP_META_SIZE,
               "s5m2_heap_state exceeds 20 KiB budget");
_Static_assert(sizeof(struct s5m2_core_rt) <= S5M2_CORE_RT_SIZE,
               "s5m2_core_rt exceeds 44 KiB budget");
_Static_assert(sizeof(struct s5m2_core_ledger) <= 16384u,
               "s5m2_core_ledger exceeds 16 KiB budget");
_Static_assert(sizeof(struct s5m2_hook_state) <= S5M2_HOOK_STATE_SIZE,
               "s5m2_hook_state exceeds 64 KiB budget");

static const struct lmod_api *s_host_api = 0;
static struct s5m2_core_ledger *s_ledger = (struct s5m2_core_ledger *)S5M2_LEDGER_VA;
static struct s5m2_heap_state *s_heap = (struct s5m2_heap_state *)S5M2_HEAP_META_VA;
static struct s5m2_core_rt *s_rt = (struct s5m2_core_rt *)S5M2_CORE_RT_VA;
static struct s5m2_hook_state *s_hook = (struct s5m2_hook_state *)S5M2_HOOK_STATE_VA;
static struct s5m2_ui_state *s_ui = (struct s5m2_ui_state *)S5M2_UI_STATE_VA;
static struct s5m2_kv_store s_kv;
static u32 s_current_owner = 0u;
static const char *s_current_name = "";
static char s_list_names[S5M2_CORE_MAX_PLUGINS][16];
static u8 s_list_enabled[S5M2_CORE_MAX_PLUGINS];
static u32 s_list_file_len = 0u;
static u32 s_legacy_slot_used[4];

static const u64 k_plugin_slot_va[CORE_TOTAL_SLOTS] = {
    LMOD_BASE06 + 0x1690B0ULL,
    LMOD_BASE06 + 0x1801A0ULL,
    LMOD_BASE06 + 0x1A7170ULL,
    LMOD_BASE06 + 0x1E40C0ULL,
    S5M2_PSLOT_BASE + 0u * S5M2_PSLOT_SIZE,
    S5M2_PSLOT_BASE + 1u * S5M2_PSLOT_SIZE,
    S5M2_PSLOT_BASE + 2u * S5M2_PSLOT_SIZE,
    S5M2_PSLOT_BASE + 3u * S5M2_PSLOT_SIZE,
    S5M2_LSLOT_BASE + 0u * S5M2_LSLOT_SIZE,
    S5M2_LSLOT_BASE + 1u * S5M2_LSLOT_SIZE,
    S5M2_LSLOT_BASE + 2u * S5M2_LSLOT_SIZE,
    S5M2_LSLOT_BASE + 3u * S5M2_LSLOT_SIZE,
};
static const u32 k_plugin_slot_cap[CORE_TOTAL_SLOTS] = {
    3920u, 3680u, 3728u, 3904u,
    S5M2_PSLOT_SIZE, S5M2_PSLOT_SIZE, S5M2_PSLOT_SIZE, S5M2_PSLOT_SIZE,
    S5M2_LSLOT_SIZE, S5M2_LSLOT_SIZE, S5M2_LSLOT_SIZE, S5M2_LSLOT_SIZE,
};

static void core_zero(void *dst, u32 n)
{
    volatile u8 *p = (volatile u8 *)dst;
    u32 i;
    for (i = 0u; i < n; i++)
        p[i] = 0u;
}

static void core_copy(void *dst, const void *src, u32 n)
{
    volatile u8 *d = (volatile u8 *)dst;
    const volatile u8 *s = (const volatile u8 *)src;
    u32 i;
    for (i = 0u; i < n; i++)
        d[i] = s[i];
}

static void core_log_append(const char *msg)
{
    u32 n = 0u, i = 0u;
    if (!msg)
        return;
    while (n < 255u && s_ledger->log[n] != '\0')
        n++;
    if (n > 0u && n < 254u)
        s_ledger->log[n++] = '\n';
    while (n < 254u && msg[i] != '\0')
        s_ledger->log[n++] = msg[i++];
    s_ledger->log[n] = '\0';
}

static void core_clean_dcache(const void *va, u32 len)
{
    u64 p = ((u64)va) & ~63ULL;
    u64 end = (((u64)va) + (u64)len + 63ULL) & ~63ULL;
    while (p < end) {
        __asm__ volatile("dc civac, %0" ::"r"(p) : "memory");
        p += 64ULL;
    }
    __asm__ volatile("dsb sy" ::: "memory");
}

static void core_flush_icache(const void *va, u32 len)
{
    core_clean_dcache(va, len);
    __asm__ volatile("ic ialluis\n dsb ish\n isb" ::: "memory");
}

static int core_overlaps(u64 va, u32 len, u64 lo, u64 hi)
{
    return va < hi && (va + (u64)len) > lo;
}

static int core_guarded_target(u64 va, u32 len)
{
    if (len == 0u || va < 0x100000000ULL || va > 0x200000000ULL - (u64)len)
        return 0;
    /* Persistent settings RAM copy (docs/128) */
    if (core_overlaps(va, len, 0x10F810000ULL, 0x10F916400ULL))
        return 0;
    /* Stage-1 sd_loader hook, code cave, and state block */
    if (core_overlaps(va, len, 0x11CF3484CULL, 0x11CF34850ULL))
        return 0;
    if (core_overlaps(va, len, 0x11CBAA040ULL, 0x11CBB0000ULL))
        return 0;
    if (core_overlaps(va, len, 0x102900000ULL, 0x102917000ULL))
        return 0;
    /* P0.1 Core power-off & pre-EEPROM-flush hooks + 16 B trampoline caves */
    if (core_overlaps(va, len, PWROFF_HOOK_VA, PWROFF_HOOK_VA + 4ULL))
        return 0;
    if (core_overlaps(va, len, PWROFF_TRAMP_VA, PWROFF_TRAMP_VA + 16ULL))
        return 0;
    if (core_overlaps(va, len, PWROFF_PRE_HOOK_VA, PWROFF_PRE_HOOK_VA + 4ULL))
        return 0;
    if (core_overlaps(va, len, PWROFF_PRE_TRAMP_VA, PWROFF_PRE_TRAMP_VA + 16ULL))
        return 0;
    /* 27_osddata unloaded 0xFF tail (docs/129 s10.2) */
    if (core_overlaps(va, len, 0x120D6A268ULL, 0x120F96000ULL))
        return 0;
    /* shared_commem.video ring */
    if (core_overlaps(va, len, 0x1C27E0000ULL, 0x1CDBE0000ULL))
        return 0;
    /* L2 Core + Ledger + Heap/RT + IO + Plugin arena + Hook state/tramp + UI state */
    if (core_overlaps(va, len, 0x102A00000ULL, 0x102C20000ULL))
        return 0;
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC &&
        s5m2_cave_overlaps_active(&s_hook->caves, va, len))
        return 0;
    return 1;
}

static int core_patch_internal(u64 va, const void *expect, const void *newb, u32 len, u8 is_zero_fill)
{
    const volatile u8 *cur = (const volatile u8 *)va;
    const u8 *exp_b = (const u8 *)expect;
    u32 i;

    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || !core_guarded_target(va, len) || newb == 0)
        return -1;
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC && s5m2_hook_overlaps_site(s_hook, va, len))
        return -1;
    if (is_zero_fill) {
        for (i = 0u; i < len; i++) {
            if (cur[i] != 0u)
                return -2;
        }
        if (s_rt->rb_used >= S5M2_ARENA_RB_MAX)
            return -3;
        s_rt->rb[s_rt->rb_used].va = va;
        s_rt->rb[s_rt->rb_used].len = len;
        s_rt->rb[s_rt->rb_used].backup_off = 0u;
        s_rt->rb[s_rt->rb_used].owner_slot = (u8)s_current_owner;
        s_rt->rb[s_rt->rb_used].is_zero = 1u;
        s_rt->rb_used++;
    } else {
        if (expect == 0)
            return -1;
        for (i = 0u; i < len; i++) {
            if (cur[i] != exp_b[i])
                return -2;
        }
        if (s_rt->rb_used >= S5M2_ARENA_RB_MAX || s_rt->backup_used + len > S5M2_ARENA_BACKUP_CAP)
            return -3;
        core_copy(&s_rt->backup_pool[s_rt->backup_used], (const void *)va, len);
        s_rt->rb[s_rt->rb_used].va = va;
        s_rt->rb[s_rt->rb_used].len = len;
        s_rt->rb[s_rt->rb_used].backup_off = s_rt->backup_used;
        s_rt->rb[s_rt->rb_used].owner_slot = (u8)s_current_owner;
        s_rt->rb[s_rt->rb_used].is_zero = 0u;
        s_rt->rb_used++;
        s_rt->backup_used += len;
    }

    core_copy((void *)va, newb, len);
    core_flush_icache((const void *)va, len);
    s_ledger->rollback_used = s_rt->rb_used;
    s_ledger->backup_used = s_rt->backup_used;
    if (s_current_owner < S5M2_CORE_MAX_PLUGINS)
        s_ledger->records[s_current_owner].patches_applied++;
    return 0;
}

static int api_patch_bytes(u64 va, const void *expect, const void *newb, u32 len)
{
    return core_patch_internal(va, expect, newb, len, 0u);
}

static int api_patch_zero_fill(u64 va, const void *newb, u32 len)
{
    return core_patch_internal(va, 0, newb, len, 1u);
}

static int api_patch_u32(u64 va, u32 expect_orig, u32 new_val)
{
    u8 e[4], n[4];
    kv_wr32(e, expect_orig);
    kv_wr32(n, new_val);
    return core_patch_internal(va, e, n, 4u, 0u);
}

static int api_patch_u16(u64 va, u16 expect_orig, u16 new_val)
{
    u8 e[2], n[2];
    kv_wr16(e, expect_orig);
    kv_wr16(n, new_val);
    return core_patch_internal(va, e, n, 2u, 0u);
}

static int api_patch_u8(u64 va, u8 expect_orig, u8 new_val)
{
    return core_patch_internal(va, &expect_orig, &new_val, 1u, 0u);
}

static int api_rollback_owner(u32 owner_slot)
{
    u32 i, rolled = 0u;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC)
        return 0;
    i = s_rt->rb_used;
    while (i > 0u) {
        i--;
        if (s_rt->rb[i].owner_slot == (u8)owner_slot && s_rt->rb[i].len > 0u) {
            if (s_rt->rb[i].is_zero)
                core_zero((void *)s_rt->rb[i].va, s_rt->rb[i].len);
            else
                core_copy((void *)s_rt->rb[i].va,
                          &s_rt->backup_pool[s_rt->rb[i].backup_off], s_rt->rb[i].len);
            core_flush_icache((const void *)s_rt->rb[i].va, s_rt->rb[i].len);
            s_rt->rb[i].len = 0u;
            rolled++;
        }
    }
    while (s_rt->rb_used > 0u && s_rt->rb[s_rt->rb_used - 1u].len == 0u)
        s_rt->rb_used--;
    if (s_rt->rb_used == 0u)
        s_rt->backup_used = 0u;
    if (s_ledger && s_ledger->magic == S5M2_LEDGER_MAGIC) {
        s_ledger->rollback_used = s_rt->rb_used;
        s_ledger->backup_used = s_rt->backup_used;
    }
    return (int)rolled;
}

/* The spinlock only protects admission. Never hold it across a DFS call. */
static u32 smu_cb_lock(void);
static void smu_cb_unlock(u32 token);
static volatile u32 sd_exclusive;
static u32 sd_users;

static int sd_enter(void)
{
    u32 token = smu_cb_lock();
    int ok = !sd_exclusive && !s_rt->pwroff_in_progress;
    if (ok) ++sd_users;
    smu_cb_unlock(token);
    return ok;
}

static int sd_leave(int result)
{
    u32 token = smu_cb_lock();
    --sd_users;
    smu_cb_unlock(token);
    return result;
}

static int api_file_read(const char *path, void *dst, u32 max_len, u32 *out_len)
{
    if (!s_host_api || !s_host_api->file_read || !sd_enter())
        return -1;
    return sd_leave(s_host_api->file_read(path, dst, max_len, out_len));
}

static int api_file_write(const char *path, const void *src, u32 len)
{
    if (!s_host_api || !s_host_api->file_write || !sd_enter())
        return -1;
    return sd_leave(s_host_api->file_write(path, src, len));
}

static void api_log_line(const char *msg)
{
    core_log_append(msg);
}

static u32 api_get_gpio_keys(void)
{
    if (!s_host_api || !s_host_api->get_gpio_keys)
        return 0u;
    return s_host_api->get_gpio_keys();
}

static int api_kv_get_u32(const char *key, u32 *out_val)
{
    return s5m2_kv_get_u32(&s_kv, s_current_name, key, out_val);
}

static int api_kv_set_u32(const char *key, u32 val)
{
    if (!sd_enter()) return -1;
    return sd_leave(s5m2_kv_set_u32(&s_kv, s_current_name, key, val));
}

static int api_kv_get_u32_ns(const char *ns, const char *key, u32 *out_val)
{
    return s5m2_kv_get_u32(&s_kv, (ns && ns[0]) ? ns : s_current_name, key, out_val);
}

static int api_kv_set_u32_ns(const char *ns, const char *key, u32 val)
{
    if (!sd_enter()) return -1;
    return sd_leave(s5m2_kv_set_u32(&s_kv, (ns && ns[0]) ? ns : s_current_name, key, val));
}

static int api_kv_flush(void)
{
    if (!sd_enter()) return -1;
    int rc = s5m2_kv_flush(&s_kv);
    if (s_ui->magic == S5M2_UI_MAGIC)
        s_ui->kv_error = rc != 0;
    s_ledger->kv_active_slot = s_kv.active_slot;
    s_ledger->kv_generation = s_kv.generation;
    s_ledger->kv_flush_count = s_kv.flush_count;
    return sd_leave(rc);
}

typedef u64  (*fn_smu_alloc_t)(u32 size, u32 attr, u32 loc);
typedef i64  (*fn_smu_release_t)(u64 smu_id);
typedef u32  (*fn_smu_is_valid_t)(u64 smu_id);
typedef u64  (*fn_smu_u64_t)(u64 smu_id);
typedef u64  (*fn_pa_to_cached_t)(u64 pa, u32 warn);
typedef u32  (*fn_os_spin_lock_t)(u32 lock_id);
typedef void (*fn_os_spin_unlock_t)(u32 lock_id, u32 token);

static int smu_cb_is_ready(void)
{
    return (*(const volatile u32 *)SMU_READY_FLAG_VA) != 0u;
}

static u64 smu_cb_alloc(u32 size, u32 attr, u32 loc)
{
    return ((fn_smu_alloc_t)FN_SMU_ALLOC)(size, attr, loc);
}

static i64 smu_cb_release(u64 smu_id)
{
    return ((fn_smu_release_t)FN_SMU_RELEASE)(smu_id);
}

static u32 smu_cb_is_valid(u64 smu_id)
{
    return ((fn_smu_is_valid_t)FN_SMU_IS_VALID)(smu_id);
}

static u64 smu_cb_get_pa(u64 smu_id)
{
    return ((fn_smu_u64_t)FN_SMU_GET_ADDR)(smu_id);
}

static u64 smu_cb_get_size(u64 smu_id)
{
    return ((fn_smu_u64_t)FN_SMU_GET_SIZE)(smu_id);
}

static u64 smu_cb_pa_to_cached_va(u64 pa, u32 warn)
{
    return ((fn_pa_to_cached_t)FN_PA_TO_CACHED)(pa, warn);
}

static int smu_cb_validate_va_pa(u64 va, u64 pa, u64 size)
{
    return pa >= 0x42D0E0000ULL &&
           size <= 0x600000000ULL &&
           pa + size <= 0x600000000ULL &&
           va == pa - 0x300000000ULL;
}

static u32 smu_cb_lock(void)
{
    return ((fn_os_spin_lock_t)FN_OS_SPIN_LOCK)(SMU_LOCK_ID);
}

static void smu_cb_unlock(u32 token)
{
    ((fn_os_spin_unlock_t)FN_OS_SPIN_UNLOCK)(SMU_LOCK_ID, token);
}

static const struct s5m2_heap_ops k_smu_heap_ops = {
    .is_ready = smu_cb_is_ready,
    .smu_alloc = smu_cb_alloc,
    .smu_release = smu_cb_release,
    .smu_is_valid = smu_cb_is_valid,
    .smu_get_pa = smu_cb_get_pa,
    .smu_get_size = smu_cb_get_size,
    .pa_to_cached_va = smu_cb_pa_to_cached_va,
    .validate_va_pa = smu_cb_validate_va_pa,
    .lock = smu_cb_lock,
    .unlock = smu_cb_unlock,
    .clean_dcache = core_clean_dcache,
};

static void *api_heap_alloc(u64 size, u32 flags)
{
    return s5m2_heap_alloc(s_heap, &k_smu_heap_ops, s_current_owner, size, flags);
}

static int api_heap_free(void *ptr)
{
    return s5m2_heap_free(s_heap, &k_smu_heap_ops, S5M2_HEAP_OWNER_ANY, ptr);
}

static u32 api_heap_free_owner(u32 owner_slot)
{
    return s5m2_heap_free_owner(s_heap, &k_smu_heap_ops, owner_slot);
}

static int api_heap_get_stats(struct s5m2_heap_stats *out)
{
    return s5m2_heap_get_stats(s_heap, &k_smu_heap_ops, out);
}

static int api_register_deinit(s5m2_deinit_fn fn)
{
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || !fn || s_current_owner >= S5M2_CORE_MAX_PLUGINS)
        return -1;
    s_rt->deinit[s_current_owner].fn_va = (u64)fn;
    s_rt->deinit[s_current_owner].owner_slot = s_current_owner;
    s_rt->deinit[s_current_owner].active = 1u;
    return 0;
}

static const struct s5m2_hook_ops k_hook_ops = {
    .lock = smu_cb_lock,
    .unlock = smu_cb_unlock,
    .guarded_target = core_guarded_target,
    .flush_icache = core_flush_icache,
    .clean_dcache = core_clean_dcache,
    .tramp_pool_va = S5M2_HOOK_TRAMP_VA,
    .tramp_pool_size = S5M2_HOOK_TRAMP_SIZE,
    .reserved = 0u,
};

static void core_sync_hook_ledger(void)
{
    if (s_ledger && s_ledger->magic == S5M2_LEDGER_MAGIC &&
        s_hook && s_hook->magic == S5M2_HOOK_MAGIC) {
        s_ledger->hook_active_sites = s_hook->active_sites;
        s_ledger->hook_active_nodes = s_hook->active_nodes;
        s_ledger->cave_chunks_used = s_hook->caves.chunks_used;
        s_ledger->cave_bytes_used = s_hook->caves.bytes_used;
    }
}

static int api_hook_inline(u64 target_va, void *handler, u32 *out_handle, void **out_next)
{
    int rc = s5m2_hook_install(s_hook, &k_hook_ops, s_current_owner, S5M2_HOOK_KIND_INLINE,
                               target_va, (u64)handler, out_handle, (u64 *)out_next);
    core_sync_hook_ledger();
    return rc;
}

static int api_hook_bl(u64 bl_site_va, void *handler, u32 *out_handle, void **out_next)
{
    int rc = s5m2_hook_install(s_hook, &k_hook_ops, s_current_owner, S5M2_HOOK_KIND_BL,
                               bl_site_va, (u64)handler, out_handle, (u64 *)out_next);
    core_sync_hook_ledger();
    return rc;
}

static int api_hook_remove(u32 handle)
{
    int rc = s5m2_hook_remove(s_hook, &k_hook_ops, S5M2_HOOK_OWNER_ANY, handle);
    core_sync_hook_ledger();
    return rc;
}

static u32 api_hook_remove_owner(u32 owner_slot)
{
    u32 n = s5m2_hook_remove_owner(s_hook, &k_hook_ops, owner_slot);
    core_sync_hook_ledger();
    return n;
}

static int api_hook_get_stats(struct s5m2_hook_stats *out)
{
    return s5m2_hook_get_stats(s_hook, &k_hook_ops, out);
}

static u64 api_cave_alloc(u32 size, u64 near_va)
{
    u64 va;
    if (!s_hook || s_hook->magic != S5M2_HOOK_MAGIC)
        return 0ULL;
    va = s5m2_cave_alloc(&s_hook->caves, &k_hook_ops, (u16)s_current_owner, size, near_va);
    core_sync_hook_ledger();
    return va;
}

static int api_cave_free(u64 cave_va)
{
    u32 i;
    int rc;
    if (!s_hook || s_hook->magic != S5M2_HOOK_MAGIC || cave_va == 0ULL)
        return -1;
    for (i = 0u; i < S5M2_CAVE_MAX_CHUNKS; i++) {
        if (s_hook->caves.chunks[i].active && s_hook->caves.chunks[i].va == cave_va &&
            s_hook->caves.chunks[i].owner_slot == S5M2_CAVE_OWNER_CORE)
            return -2;
    }
    rc = s5m2_cave_free(&s_hook->caves, &k_hook_ops, S5M2_CAVE_OWNER_ANY, cave_va);
    core_sync_hook_ledger();
    return rc;
}

static int api_get_component_range(u32 comp_id, u64 *out_base, u32 *out_size)
{
    return s5m2_get_component_range(comp_id, out_base, out_size, 0, 0u);
}

static int api_verify_fingerprints(u32 comp_id, const struct s5m2_insn_fp *fps, u32 count)
{
    return s5m2_verify_fingerprints(s_hook, comp_id, fps, count, 0, 0u);
}

static void core_sync_gset_ledger(void)
{
    if (!s_ledger || s_ledger->magic != S5M2_LEDGER_MAGIC ||
        !s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC)
        return;
    s_rt->gsets_used = s5m2_gset_active_count(s_rt);
    s_ledger->gset_count = s_rt->gsets_used;
    s_ledger->gset_restored = s_rt->gset_restored;
    s_ledger->gset_synced = s_rt->gset_synced;
    s_ledger->gset_reverted = s_rt->gset_reverted;
}

static int gset_addr_valid(u64 va, u16 width)
{
    if (va == 0ULL)
        return 1;
    if (width == 1u)
        return va >= 0x100000000ULL && va <= 0x1FFFFFFFFULL;
    if (width == 2u)
        return (va & 1ULL) == 0ULL && va >= 0x100000000ULL && va <= 0x1FFFFFFFEULL;
    if (width == 4u)
        return (va & 3ULL) == 0ULL && va >= 0x100000000ULL && va <= 0x1FFFFFFFCULL;
    return 0;
}

static const struct s5m2_gset_ops k_gset_ops = {
    .lock = smu_cb_lock,
    .unlock = smu_cb_unlock,
    .clean_dcache = core_clean_dcache,
    .addr_valid = gset_addr_valid,
    .kv_flush = api_kv_flush,
};

static int api_register_guarded_setting(const struct s5m2_guarded_setting *desc)
{
    int rc = s5m2_gset_register(s_rt, &s_kv, &k_gset_ops,
                                s_current_owner, s_current_name, desc);
    core_sync_gset_ledger();
    return rc;
}

static int api_guarded_setting_sync(const char *ns)
{
    int rc = s5m2_gset_sync(s_rt, &s_kv, &k_gset_ops, ns);
    core_sync_gset_ledger();
    return rc;
}

static u32 core_revert_guarded_settings(u32 owner_filter)
{
    u32 rev = s5m2_gset_revert(s_rt, &k_gset_ops, owner_filter);
    core_sync_gset_ledger();
    return rev;
}

static u32 core_service_owner_count(u32 owner_slot)
{
    u32 i, cnt = 0u;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC)
        return 0u;
    for (i = 0u; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (s_rt->services[i].active && s_rt->services[i].owner_slot == owner_slot)
            cnt++;
    }
    return cnt;
}

static void core_service_unregister_owner(u32 owner_slot)
{
    u32 i;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC)
        return;
    for (i = 0u; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (s_rt->services[i].active && s_rt->services[i].owner_slot == owner_slot) {
            core_zero(&s_rt->services[i], (u32)sizeof(s_rt->services[i]));
        }
    }
    core_clean_dcache(s_rt->services, (u32)sizeof(s_rt->services));
}

static int api_service_register(const char *name, void *ptr)
{
    u32 i, nlen = 0u;
    int free_idx = -1;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || !name || !ptr)
        return -1;
    while (name[nlen] != '\0' && nlen + 1u < 16u)
        nlen++;
    if (nlen == 0u || name[nlen] != '\0' || kv_streq(name, SD_SESSION_SERVICE))
        return -1;
    for (i = 0u; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (s_rt->services[i].active) {
            if (kv_streq(s_rt->services[i].name, name)) {
                if (s_rt->services[i].owner_slot == s_current_owner) {
                    s_rt->services[i].ptr_va = (u64)ptr;
                    core_clean_dcache(&s_rt->services[i], (u32)sizeof(s_rt->services[i]));
                    return 0;
                }
                return -2;
            }
        } else if (free_idx < 0) {
            free_idx = (int)i;
        }
    }
    if (free_idx < 0)
        return -3;
    for (i = 0u; i <= nlen; i++)
        s_rt->services[free_idx].name[i] = name[i];
    for (; i < 16u; i++)
        s_rt->services[free_idx].name[i] = '\0';
    s_rt->services[free_idx].ptr_va = (u64)ptr;
    s_rt->services[free_idx].owner_slot = s_current_owner;
    s_rt->services[free_idx].active = 1u;
    core_clean_dcache(&s_rt->services[free_idx], (u32)sizeof(s_rt->services[free_idx]));
    return 0;
}

static int sd_session_begin(void)
{
    u32 token = smu_cb_lock();
    int ok = !sd_users && !sd_exclusive && !s_rt->kv_busy && !s_kv.dirty &&
             !s_rt->pwroff_in_progress && s_ui->open && !s_ui->kv_error;
    if (ok) {
        s_rt->kv_busy = 1;
        sd_exclusive = 1;
    }
    smu_cb_unlock(token);
    return ok ? 0 : -1;
}

static int sd_session_valid(void)
{
    return sd_exclusive && !s_rt->pwroff_in_progress && s_ui->open;
}

static void sd_session_redraw(void)
{
    if (s_rt->pwroff_in_progress || !s_ui->open) return;
    s_ui->dirty = 1;
    ++s_ui->desired_gen;
    (void)ui_wake_osd_task(s_ui);
}

static int sd_session_end(void)
{
    u32 token = smu_cb_lock();
    if (!sd_exclusive) {
        smu_cb_unlock(token);
        return -1;
    }
    s_rt->kv_busy = 0;
    sd_exclusive = 0;
    smu_cb_unlock(token);
    /* Replay guarded edges deferred by kv_busy, never from PRE_FLUSH. */
    if (s_rt->pwroff_in_progress) return -1;
    return api_guarded_setting_sync(0) < 0 || s_kv.dirty ? -1 : 0;
}

static const struct sd_session sd_session_ops = {
    sd_session_begin, sd_session_valid, sd_session_redraw, sd_session_end
};

static void *api_service_get(const char *name)
{
    u32 i;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || !name || name[0] == '\0')
        return 0;
    if (kv_streq(name, SD_SESSION_SERVICE)) return (void *)&sd_session_ops;
    for (i = 0u; i < S5M2_CORE_MAX_SERVICES; i++) {
        if (s_rt->services[i].active && kv_streq(s_rt->services[i].name, name))
            return (void *)s_rt->services[i].ptr_va;
    }
    return 0;
}

/* ---- ABI v8: Stage-2 Core Built-in OSD, Native Fn & Viewfinder HUD ---- */

static void core_sync_ui_ledger(void)
{
    if (!s_ledger || s_ledger->magic != S5M2_LEDGER_MAGIC ||
        !s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;
    s_ledger->ui_hooks_installed = s_ui->hooks_installed;
    s_ledger->ui_fn_injected = s_ui->fn_injected;
    s_ledger->ui_pages_count = s_ui->page_count;
    s_ledger->ui_open = s_ui->open;
    s_ledger->ui_frames_drawn = s_ui->frames_drawn;
    s_ledger->ui_keys_intercepted = s_ui->keys_intercepted;
    s_ledger->ui_fn_triggers = s_ui->fn_triggers;
    s_ledger->ui_diag_active = s_ui->diag_active;
}

static int core_ui_is_slot_osd(u8 slot)
{
    u16 cur = *(const volatile u16 *)(VA_FN_LIVE_REC_BASE + (u64)slot * 2ULL);
    return cur == S5M2_FN_ID_S5M2DK_OSD;
}

static int core_ui_find_mymenu_slot(void)
{
    return ui_mymenu_find_in_arr((const volatile u16 *)VA_MYMENU_LIVE_BASE,
                                 S5M2_MYMENU_ID_S5M2DK_OSD);
}

static void core_ui_mymenu_sync_kv(void)
{
    int idx;
    u32 val;
    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || s_rt->pwroff_in_progress != 0u)
        return;
    idx = ui_mymenu_find_in_arr((const volatile u16 *)VA_MYMENU_EEP_BASE,
                                S5M2_MYMENU_ID_S5M2DK_OSD);
    val = (idx >= 0) ? (u32)idx : 0xFFu;
    (void)api_kv_set_u32_ns("s5m2dk", "mm_osd_idx", val);
    (void)api_kv_flush();
}

static void core_ui_mymenu_revert_stock(void)
{
    if (ui_mymenu_compact_remove((volatile u16 *)VA_MYMENU_EEP_BASE, S5M2_MYMENU_ID_S5M2DK_OSD) > 0u)
        core_clean_dcache((const void *)VA_MYMENU_EEP_BASE, S5M2_MYMENU_SLOT_CNT * 2u);
    if (ui_mymenu_compact_remove((volatile u16 *)VA_MYMENU_LIVE_BASE, S5M2_MYMENU_ID_S5M2DK_OSD) > 0u)
        core_clean_dcache((const void *)VA_MYMENU_LIVE_BASE, S5M2_MYMENU_SLOT_CNT * 2u);
}

static const struct s5m2_core_ledger *core_ui_get_ledger(void)
{
    return s_ledger;
}

static int core_write_list_txt(void)
{
    char buf[512];
    u32 pos = 0u, i, j, target_len;
    if (!s_ledger || s_ledger->magic != S5M2_LEDGER_MAGIC)
        return -1;
    for (i = 0u; i < s_ledger->listed_count && i < S5M2_CORE_MAX_PLUGINS; i++) {
        const struct s5m2_core_plugin_record *rec = &s_ledger->records[i];
        int is_core = ((rec->reserved[0] & S5M2_PLG_REC_CORE) != 0u) ||
                      ui_is_protected_mod_name(rec->name);
        int enabled = is_core || ((rec->reserved[0] & S5M2_PLG_REC_DESIRED_OFF) == 0u);
        if (!enabled) {
            if (pos + 2u >= sizeof(buf))
                return -1;
            buf[pos++] = '#';
            buf[pos++] = ' ';
        }
        for (j = 0u; j < 16u && rec->name[j] != '\0'; j++) {
            if (pos + 1u >= sizeof(buf))
                return -1;
            buf[pos++] = rec->name[j];
        }
        if (pos + 1u >= sizeof(buf))
            return -1;
        buf[pos++] = '\n';
    }
    target_len = s_list_file_len;
    if (target_len >= sizeof(buf))
        target_len = (u32)(sizeof(buf) - 1u);
    if (pos < target_len) {
        u32 rem = target_len - pos;
        if (rem == 1u) {
            buf[pos++] = '\n';
        } else {
            buf[pos++] = '#';
            while (pos + 1u < target_len)
                buf[pos++] = ' ';
            buf[pos++] = '\n';
        }
    }
    if (api_file_write("\\LUMIX\\MODS\\LIST.TXT", buf, pos) != 0)
        return -2;
    s_list_file_len = pos;
    return 0;
}

static int core_ui_toggle_mod(u32 rec_idx)
{
    struct s5m2_core_plugin_record *rec;
    u8 old_flags;
    if (!s_ledger || s_ledger->magic != S5M2_LEDGER_MAGIC ||
        rec_idx >= s_ledger->listed_count || rec_idx >= S5M2_CORE_MAX_PLUGINS)
        return -1;
    if (s_rt->pwroff_in_progress) return -1;
    rec = &s_ledger->records[rec_idx];
    if ((rec->reserved[0] & S5M2_PLG_REC_CORE) != 0u ||
        ui_is_protected_mod_name(rec->name))
        return 0;
    old_flags = rec->reserved[0];
    rec->reserved[0] = (u8)(old_flags ^ S5M2_PLG_REC_DESIRED_OFF);
    if (core_write_list_txt() != 0) {
        rec->reserved[0] = old_flags;
        return -2;
    }
    s_list_enabled[rec_idx] = ((rec->reserved[0] & S5M2_PLG_REC_DESIRED_OFF) == 0u) ? 1u : 0u;
    core_clean_dcache(s_ledger, (u32)sizeof(*s_ledger));
    return 0;
}

static const struct s5m2_ui_mgr_ops k_ui_mgr_ops = {
    .kv_set_u32_ns = api_kv_set_u32_ns,
    .kv_flush = api_kv_flush,
    .gset_sync = api_guarded_setting_sync,
    .is_slot_osd = core_ui_is_slot_osd,
    .find_mymenu_slot = core_ui_find_mymenu_slot,
    .request_redraw = ui_request_redraw,
    .get_ledger = core_ui_get_ledger,
    .toggle_mod = core_ui_toggle_mod,
};

static int core_ui_patch_u64(u64 va, u64 expect_orig, u64 new_val)
{
    u8 e[8], n[8];
    ui_fn_wr64(e, expect_orig);
    ui_fn_wr64(n, new_val);
    return core_patch_internal(va, e, n, 8u, 0u);
}

static const struct s5m2_fn_patch_ops k_ui_fn_ops = {
    .patch_u64 = core_ui_patch_u64,
    .hook_inline = api_hook_inline,
    .register_gset = api_register_guarded_setting,
    .gset_sync = api_guarded_setting_sync,
};

static const struct s5m2_mm_patch_ops k_ui_mm_ops = {
    .patch_u64 = core_ui_patch_u64,
    .patch_u32 = api_patch_u32,
    .hook_inline = api_hook_inline,
    .hook_bl = api_hook_bl,
    .clean_dcache = core_clean_dcache,
};

typedef u64 (*mm_orig_0_t)(void);
typedef u64 (*mm_orig_1_t)(u64 a0);
typedef u64 (*mm_orig_2_t)(u64 a0, u64 a1);

static void hk_ui_mymenu_exec(void)
{
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC &&
        *(const volatile u16 *)VA_MYMENU_CUR_SEL_ID == S5M2_MYMENU_ID_S5M2DK_OSD) {
        ui_reset_navigation(s_ui);
        s_ui->open = 1u;
        s_ui->close_pending = 0u;
        s_ui->close_to_lv = 0u;
        s_ui->close_clean_cnt = 0u;
        s_ui->close_req_sent = 0u;
        s_ui->focus_pane = S5M2_UI_FOCUS_LIST;
        s_ui->fn_triggers++;
        s_ui->desired_gen++;
        s_ui->dirty = 1u;
        ui_trace_push(s_ui, S5M2_UI_EV_MYMENU_OPEN, 1u, 0u,
                      (u64)*(const volatile u16 *)VA_MYMENU_CUR_SEL_ID);
        core_sync_ui_ledger();
        (void)ui_wake_osd_task(s_ui);
        return;
    }
    if (s_ui && s_ui->orig_mymenu_exec)
        ((void (*)(void))s_ui->orig_mymenu_exec)();
}

static u64 hk_ui_mymenu_add(u64 a0)
{
    u64 rc = (s_ui && s_ui->orig_mymenu_add) ? ((mm_orig_1_t)s_ui->orig_mymenu_add)(a0) : 0ULL;
    core_ui_mymenu_sync_kv();
    return rc;
}

static u64 hk_ui_mymenu_sort(u64 a0, u64 a1)
{
    u64 rc = (s_ui && s_ui->orig_mymenu_sort) ? ((mm_orig_2_t)s_ui->orig_mymenu_sort)(a0, a1) : 0ULL;
    core_ui_mymenu_sync_kv();
    return rc;
}

static u64 hk_ui_mymenu_del(u64 a0)
{
    u64 rc = (s_ui && s_ui->orig_mymenu_del) ? ((mm_orig_1_t)s_ui->orig_mymenu_del)(a0) : 0ULL;
    core_ui_mymenu_sync_kv();
    return rc;
}

static u64 hk_ui_mymenu_del_all(void)
{
    u64 rc = (s_ui && s_ui->orig_mymenu_del_all) ? ((mm_orig_0_t)s_ui->orig_mymenu_del_all)() : 0ULL;
    core_ui_mymenu_sync_kv();
    return rc;
}

#define VA_GMW_LOCK         0x11EEFC030ULL
#define VA_GMW_UNLOCK       0x11EEFC060ULL
#define VA_GMW_WAIT_LATCH   0x11EE5D0B0ULL
#define VA_GMW_MAKE_CURRENT 0x11EE59B30ULL
#define VA_GMW_LCD_DESC     0x1212836A0ULL

typedef u32 (*fn_gmw_render_and_swap_t)(void);
typedef int (*fn_rtos_mbx_recv_t)(u32 mbx_id, void *msg32, int timeout);

static void ui_owner_present_once(void)
{
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC || s_ui->owner_reentry_guard != 0u)
        return;
    s_ui->owner_reentry_guard = 1u;
    if (s_ui->open != 0u) {
        void *lcd_surf = *(void *const volatile *)VA_GMW_LCD_EGL_SURFACE;
        void *gmw_ctx = *(void *const volatile *)VA_GMW_EGL_CONTEXT;
        void *gmw_dpy = *(void *const volatile *)VA_GMW_EGL_DISPLAY;
        if (lcd_surf && gmw_ctx && gmw_dpy) {
            u32 rc;
            ((void (*)(void))VA_GMW_LOCK)();
            if (*(void *const volatile *)VA_GMW_LCD_WIN_PTR != 0 &&
                (((fn_egl_get_surf_t)VA_EGL_GET_CUR_SURF)(S5_EGL_DRAW) != lcd_surf ||
                 ((fn_egl_get_ptr_t)VA_EGL_GET_CUR_CTX)() != gmw_ctx)) {
                ((void (*)(void *))VA_GMW_MAKE_CURRENT)((void *)VA_GMW_LCD_DESC);
            }
            *(volatile u8 *)VA_GMW_DISP_DIRTY_0 = 1u;
            rc = ((fn_gmw_render_and_swap_t)VA_GMW_RENDER_AND_SWAP)();
            s_ui->last_gmw_rc = rc;
            ((void (*)(void))VA_GMW_UNLOCK)();
            if ((rc & 1u) != 0u) {
                ((void (*)(u32))VA_GMW_WAIT_LATCH)(1u);
                if (s_ui->rendered_gen > s_ui->submitted_gen)
                    s_ui->submitted_gen = s_ui->rendered_gen;
                if (s_ui->rendered_gen > s_ui->presented_gen)
                    s_ui->presented_gen = s_ui->rendered_gen;
            }
        }
    } else if (s_ui->close_pending != 0u &&
               s_ui->close_clean_cnt < 2u && s_ui->close_req_sent < 2u) {
        ui_request_stock_close_repaint(s_ui);
    }
    core_sync_ui_ledger();
    s_ui->owner_reentry_guard = 0u;
}

static void ui_owner_service_pending(void)
{
    u32 pass;
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;
    ui_trace_push(s_ui, S5M2_UI_EV_OWNER_SERVICE, (u8)s_ui->open,
                  (u8)ui_get_lcd_output_id(), (u64)s_ui->close_pending);
    for (pass = 0u; pass < 2u; pass++) {
        if (s_ui->open != 0u) {
            u32 before = s_ui->rendered_gen;
            if (s_ui->desired_gen == s_ui->rendered_gen)
                break;
            ui_owner_present_once();
            if (s_ui->rendered_gen == before)
                break;
        } else if (s_ui->close_pending != 0u) {
            ui_owner_present_once();
            break;
        } else {
            break;
        }
    }
}

static int hk_ui_osd_mbx_recv(u32 mbx_id, void *msg32, int timeout)
{
    fn_rtos_mbx_recv_t orig = (s_ui && s_ui->orig_mbx_recv)
                                  ? (fn_rtos_mbx_recv_t)s_ui->orig_mbx_recv
                                  : (fn_rtos_mbx_recv_t)VA_OSD_MBX_RECV_ORIG;
    for (;;) {
        int rc = orig(mbx_id, msg32, timeout);
        if (rc == 0 && msg32 != 0 && s_ui && s_ui->magic == S5M2_UI_MAGIC &&
            mbx_id == *(const volatile u32 *)VA_OSD_MBX_PTR) {
            const volatile u32 *w = (const volatile u32 *)msg32;
            u32 msg_id = w[2];
            u64 payload = ((u64)w[5] << 32) | (u64)w[4];
            if (msg_id == S5M2_OSD_MSG_WAKE && payload == S5M2_OSD_MSG_TAG_MAGIC) {
                s_ui->wake_pending = 0u;
                s_ui->mbx_wakes_handled++;
                ui_trace_push(s_ui, S5M2_UI_EV_MBX_MSG_RECV, (u8)s_ui->open, 0u, payload);
                ui_owner_service_pending();
                continue;
            }
            if (s_ui->open != 0u && s_ui->desired_gen != s_ui->rendered_gen) {
                s_ui->wake_pending = 0u;
                ui_owner_service_pending();
            }
        }
        return rc;
    }
}

static void hk_ui_process_key(u32 is_init, struct s5m2_key_packet *pkt)
{
    int consumed = 0;
    u8 was_open = (s_ui && s_ui->magic == S5M2_UI_MAGIC) ? (u8)s_ui->open : 0u;
    if ((is_init & 0xFFu) == 0u && pkt != 0 && s_ui && s_ui->magic == S5M2_UI_MAGIC) {
        if (sd_exclusive) {
            ui_scrub_key_packet(pkt);
        } else {
            consumed = ui_process_key_packet(s_ui, pkt, &k_ui_mgr_ops);
        }
    }
    if (s_ui && s_ui->orig_process_key)
        ((void (*)(u32, struct s5m2_key_packet *))s_ui->orig_process_key)(is_init, pkt);
    /* S5M2 V3.7 shooting mode and video flag, observed on V/P/A/S/M.
     * Sample from the existing key task. Never touch SD from VG or shutdown. */
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC && !sd_exclusive && !s_rt->pwroff_in_progress && !is_init && pkt) {
        const volatile u8 *mode = (const volatile u8 *)0x115D9B150ULL;
        u32 current = mode[0] | ((mode[6] & 1u) << 8);
        if (s_ui->mode_valid && current != s_ui->last_mode && ui_mode_changed(s_ui))
            s_ui->notice = MSG_ERROR;
        s_ui->last_mode = current;
        s_ui->mode_valid = 1;
    }
    if (consumed) {
        s_ui->desired_gen++;
        if (was_open && s_ui->open == 0u) {
            s_ui->close_pending = 1u;
            s_ui->close_to_lv = (pkt != 0 && (pkt->bank0.press & S5M2_K0_SHUTTER_HALF) != 0u) ? 1u : 0u;
            s_ui->close_clean_cnt = 0u;
            s_ui->close_req_sent = 0u;
        }
        ui_trace_push(s_ui, S5M2_UI_EV_KEY_CONSUMED, (u8)s_ui->open, 0u,
                      (u64)s_ui->close_pending);
        core_sync_ui_ledger();
        (void)ui_wake_osd_task(s_ui);
    } else if (s_ui && s_ui->magic == S5M2_UI_MAGIC &&
               ((s_ui->open != 0u && s_ui->desired_gen != s_ui->rendered_gen) ||
                s_ui->close_pending != 0u) &&
               s_ui->wake_pending == 0u) {
        (void)ui_wake_osd_task(s_ui);
    }
}

static u32 hk_ui_gmw_swap(void)
{
    u32 rc;
    u32 out = ui_get_lcd_output_id();
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC) {
        ui_trace_push(s_ui, S5M2_UI_EV_GMW_SWAP_ENTER, (u8)s_ui->open, (u8)out,
                      (u64)*(const volatile u8 *)VA_GMW_DISP_DIRTY_0);
        if (s_ui->open != 0u && s_ui->desired_gen != s_ui->rendered_gen)
            *(volatile u8 *)VA_GMW_DISP_DIRTY_0 = 1u;
    }
    rc = (s_ui && s_ui->orig_gmw_swap)
             ? ((fn_gmw_render_and_swap_t)s_ui->orig_gmw_swap)()
             : 0u;
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC) {
        s_ui->last_gmw_rc = rc;
        out = ui_get_lcd_output_id();
        if (s_ui->open != 0u) {
            if (s_ui->rendered_gen != 0u)
                ui_set_layer_vote(s_ui, 1u);
            if ((rc & 1u) != 0u && s_ui->rendered_gen > s_ui->submitted_gen)
                s_ui->submitted_gen = s_ui->rendered_gen;
        } else {
            if (s_ui->layer_hidden != 0u &&
                (s_ui->close_pending == 0u || s_ui->close_clean_cnt > 0u)) {
                ui_set_layer_vote(s_ui, 0u);
            }
            if (s_ui->close_pending != 0u) {
                if (s_ui->close_clean_cnt >= 2u) {
                    s_ui->close_pending = 0u;
                    s_ui->rendered_gen = s_ui->desired_gen;
                } else if (s_ui->close_clean_cnt == 1u && s_ui->close_req_sent < 2u) {
                    ui_request_stock_close_repaint(s_ui);
                }
            }
        }
        ui_trace_push(s_ui, S5M2_UI_EV_GMW_SWAP_EXIT, (u8)s_ui->open, (u8)out, (u64)rc);
        core_sync_ui_ledger();
    }
    return rc;
}

static u32 hk_ui_egl_swap(void *dpy, void *surf)
{
    u32 rc = ui_render_on_swap(s_ui, dpy, surf, &k_ui_mgr_ops);
    core_sync_ui_ledger();
    return rc;
}

static void hk_ui_gmw_vg_deinit(void)
{
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC) {
        u32 i;
        ui_set_layer_vote(s_ui, 0u);
        s_ui->vg_ctx = 0;
        s_ui->rect_path = 0;
        s_ui->fill_paint = 0;
        s_ui->vg_ready = 0u;
        s_ui->last_lcd_surf = 0;
        s_ui->last_win0 = 0;
        s_ui->last_front_buf = 0ULL;
        s_ui->last_back_buf = 0ULL;
        s_ui->rendered_gen = 0u;
        s_ui->submitted_gen = 0u;
        s_ui->presented_gen = 0u;
        s_ui->close_clean_cnt = 0u;
        s_ui->close_req_sent = 0u;
        s_ui->deinit_count++;
        for (i = 0u; i < S5M2_UI_TEXT_CACHE_CAP; i++) {
            s_ui->text_cache[i].used = 0u;
            s_ui->text_cache[i].path = 0;
        }
        ui_trace_push(s_ui, S5M2_UI_EV_GMW_DEINIT, (u8)s_ui->open, 0u,
                      (u64)s_ui->deinit_count);
    }
    if (s_ui && s_ui->orig_gmw_vg_deinit)
        ((void (*)(void))s_ui->orig_gmw_vg_deinit)();
}

static u64 hk_ui_fn_setter_rec(u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5)
{
    u64 rc = (s_ui && s_ui->orig_fn_setter_rec)
                 ? ((fn_fn_setter_rec_t)s_ui->orig_fn_setter_rec)(a0, a1, a2, a3, a4, a5)
                 : 0ULL;
    (void)api_guarded_setting_sync("s5m2dk");
    return rc;
}

static u32 core_ui_owner_count(u32 owner_slot)
{
    u32 i, cnt = 0u;
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return 0u;
    for (i = 0u; i < S5M2_OSD_MAX_PAGES; i++) {
        if (s_ui->pages[i].active && s_ui->pages[i].owner_slot == owner_slot)
            cnt++;
    }
    for (i = 0u; i < S5M2_OSD_MAX_HUDS; i++) {
        if (s_ui->huds[i].active && s_ui->huds[i].owner_slot == owner_slot)
            cnt++;
    }
    return cnt;
}

static void core_ui_recount_locked(void)
{
    u32 i, pc = 0u, hc = 0u;
    for (i = 0u; i < S5M2_OSD_MAX_PAGES; i++) {
        if (s_ui->pages[i].active)
            pc++;
    }
    for (i = 0u; i < S5M2_OSD_MAX_HUDS; i++) {
        if (s_ui->huds[i].active)
            hc++;
    }
    s_ui->page_count = pc;
    s_ui->hud_count = hc;
    core_sync_ui_ledger();
}

static void core_ui_unregister_owner(u32 owner_slot)
{
    ui_unregister_owner(s_ui,s_ledger,owner_slot);
    core_ui_recount_locked();
}

static int api_osd_register_page(const struct s5m2_osd_page_desc *desc)
{
    int rc = ui_register_page(s_ui,s_ledger,s_current_owner,desc);
    if (!rc) core_ui_recount_locked();
    return rc;
}

/* v10 callers have already registered a page. Leave it in Extensions. */
static int api_osd_legacy(const struct s5m2_osd_placement *items, u32 count)
{
    (void)items;
    (void)count;
    return 0;
}

static int api_osd_mount(const struct s5m2_osd_mount *items, u32 count)
{
    return ui_mount(s_ui,s_ledger,s_current_owner,items,count);
}

static int api_osd_register_hud(const struct s5m2_osd_hud_desc *desc)
{
    u32 i;
    int slot = -1;
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC || !desc || !desc->format_hud)
        return -1;
    for (i = 0u; i < S5M2_OSD_MAX_HUDS; i++) {
        if (s_ui->huds[i].active) {
            if (s_ui->huds[i].owner_slot == s_current_owner) {
                slot = (int)i;
                break;
            }
        } else if (slot < 0) {
            slot = (int)i;
        }
    }
    if (slot < 0)
        return -3;
    s_ui->huds[slot].owner_slot = s_current_owner;
    core_copy(&s_ui->huds[slot].desc, desc, (u32)sizeof(*desc));
    __asm__ volatile("dmb ishst" ::: "memory");
    s_ui->huds[slot].active = 1u;
    core_ui_recount_locked();
    return 0;
}

static void api_osd_report_error(const u16 *title_u16, u64 va, u32 expect_val, u32 actual_val, int rc)
{
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;
    ui_u16_copy(s_ui->diag_title, S5M2_UI_DIAG_TITLE_CAP, title_u16);
    s_ui->diag_va = va;
    s_ui->diag_expect = expect_val;
    s_ui->diag_actual = actual_val;
    s_ui->diag_rc = rc;
    __asm__ volatile("dmb ishst" ::: "memory");
    s_ui->diag_active = 1u;
    core_sync_ui_ledger();
}

static void api_osd_clear_error(void)
{
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;
    s_ui->diag_active = 0u;
    s_ui->diag_rc = 0;
    core_sync_ui_ledger();
}

static int api_osd_is_open(void)
{
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return 0;
    return s_ui->open ? 1 : 0;
}

static void api_osd_set_open(int open)
{
    u32 want;
    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;
    want = open ? 1u : 0u;
    ui_reset_navigation(s_ui);
    s_ui->open = want;
    if (want != 0u) {
        s_ui->close_pending = 0u;
        s_ui->close_to_lv = 0u;
        s_ui->close_clean_cnt = 0u;
        s_ui->close_req_sent = 0u;
    } else {
        s_ui->close_pending = 1u;
        s_ui->close_to_lv = 0u;
        s_ui->close_clean_cnt = 0u;
        s_ui->close_req_sent = 0u;
    }
    s_ui->desired_gen++;
    s_ui->dirty = 1u;
    ui_trace_push(s_ui, S5M2_UI_EV_API_SET_OPEN, (u8)want, 0u, (u64)want);
    core_sync_ui_ledger();
    (void)ui_wake_osd_task(s_ui);
}

static void core_ui_prepare(void)
{
    u32 kv_v = 0u;

    if (s_ui->magic != S5M2_UI_MAGIC || s_ui->ver != S5M2_UI_STATE_VER) {
        core_zero(s_ui, (u32)sizeof(*s_ui));
        s_ui->magic = S5M2_UI_MAGIC;
        s_ui->ver = S5M2_UI_STATE_VER;
        s_ui->hud_enabled = 0u;
        s_ui->fallback_combo = S5M2_UI_COMBO_DISP_Q;
        s_ui->focus_pane = S5M2_UI_FOCUS_LIST;
        s_ui->vote_active_out = 0xFFu;
    }
    s_ui->hud_enabled = 0u;
    s_ui->dark = api_kv_get_u32_ns("s5m2dk", "theme", &kv_v) == S5M2_KV_OK && kv_v == 1u;
    if (api_kv_get_u32_ns("s5m2dk", "mm_osd_idx", &kv_v) == S5M2_KV_OK &&
        kv_v < S5M2_MYMENU_SLOT_CNT) {
        if (ui_mymenu_insert_at((volatile u16 *)VA_MYMENU_EEP_BASE,
                                S5M2_MYMENU_ID_S5M2DK_OSD, kv_v))
            core_clean_dcache((const void *)VA_MYMENU_EEP_BASE, S5M2_MYMENU_SLOT_CNT * 2u);
        if (ui_mymenu_insert_at((volatile u16 *)VA_MYMENU_LIVE_BASE,
                                S5M2_MYMENU_ID_S5M2DK_OSD, kv_v))
            core_clean_dcache((const void *)VA_MYMENU_LIVE_BASE, S5M2_MYMENU_SLOT_CNT * 2u);
    }

    core_clean_dcache(s_ui, (u32)sizeof(*s_ui));
    core_sync_ui_ledger();
}

static void core_ui_install_hooks(void)
{
    u32 prev_owner = s_current_owner;
    const char *prev_name = s_current_name;

    if (!s_ui || s_ui->magic != S5M2_UI_MAGIC)
        return;

    if (!s_ui->hooks_installed) {
        int rc_fn, rc_mm;
        s_current_owner = S5M2_OWNER_CORE;
        s_current_name = "s5m2dk";

        if (api_hook_inline(VA_PROCESS_KEY_EVENT, (void *)hk_ui_process_key,
                            &s_ui->hk_handles[0], (void **)&s_ui->orig_process_key) == 0 &&
            api_hook_inline(VA_GMW_RENDER_AND_SWAP, (void *)hk_ui_gmw_swap,
                            &s_ui->hk_handles[1], (void **)&s_ui->orig_gmw_swap) == 0 &&
            api_hook_inline(VA_EGL_SWAP_BUFFERS, (void *)hk_ui_egl_swap,
                            &s_ui->hk_handles[2], (void **)&s_ui->orig_egl_swap) == 0 &&
            api_hook_inline(VA_GMW_VG_DEINIT, (void *)hk_ui_gmw_vg_deinit,
                            &s_ui->hk_handles[7], (void **)&s_ui->orig_gmw_vg_deinit) == 0 &&
            api_hook_bl(VA_OSD_MBX_RECV_BL, (void *)hk_ui_osd_mbx_recv,
                        &s_ui->hk_mbx_recv, (void **)&s_ui->orig_mbx_recv) == 0) {
            s_ui->hooks_installed = 1u;
        } else {
            if (s_ui->hk_handles[0]) { (void)api_hook_remove(s_ui->hk_handles[0]); s_ui->hk_handles[0] = 0u; }
            if (s_ui->hk_handles[1]) { (void)api_hook_remove(s_ui->hk_handles[1]); s_ui->hk_handles[1] = 0u; }
            if (s_ui->hk_handles[2]) { (void)api_hook_remove(s_ui->hk_handles[2]); s_ui->hk_handles[2] = 0u; }
            if (s_ui->hk_handles[7]) { (void)api_hook_remove(s_ui->hk_handles[7]); s_ui->hk_handles[7] = 0u; }
            if (s_ui->hk_mbx_recv) { (void)api_hook_remove(s_ui->hk_mbx_recv); s_ui->hk_mbx_recv = 0u; }
            core_log_append("ui hooks failed");
        }

        rc_fn = ui_fn_inject_tables(s_ui, &k_ui_fn_ops, (void *)hk_ui_fn_setter_rec);
        if (rc_fn != 0)
            core_log_append("ui fn inject failed");

        rc_mm = ui_mymenu_inject_tables(s_ui, &k_ui_mm_ops,
                                        (void *)hk_ui_mymenu_exec,
                                        (void *)hk_ui_mymenu_add,
                                        (void *)hk_ui_mymenu_sort,
                                        (void *)hk_ui_mymenu_del,
                                        (void *)hk_ui_mymenu_del_all);
        if (rc_mm != 0)
            core_log_append("ui mymenu inject failed");

        s_current_owner = prev_owner;
        s_current_name = prev_name;
    }
    core_clean_dcache(s_ui, (u32)sizeof(*s_ui));
    core_sync_ui_ledger();
}

static struct s5m2_core_api s_core_api = {
    .magic = S5M2_CORE_API_MAGIC,
    .api_ver = S5M2_CORE_API_VER,
    .fw_ver = LMOD_TARGET_FW,
    .owner_slot = 0u,
    .persist_va = S5M2_PERSIST_VA,
    .persist_size = S5M2_PERSIST_SIZE,
    .reserved0 = 0u,
    .patch_bytes = api_patch_bytes,
    .patch_zero_fill = api_patch_zero_fill,
    .patch_u32 = api_patch_u32,
    .patch_u16 = api_patch_u16,
    .patch_u8 = api_patch_u8,
    .rollback_owner = api_rollback_owner,
    .flush_icache = core_flush_icache,
    .clean_dcache = core_clean_dcache,
    .file_read = api_file_read,
    .file_write = api_file_write,
    .log_line = api_log_line,
    .get_gpio_keys = api_get_gpio_keys,
    .kv_get_u32 = api_kv_get_u32,
    .kv_set_u32 = api_kv_set_u32,
    .kv_flush = api_kv_flush,
    .heap_alloc = api_heap_alloc,
    .heap_free = api_heap_free,
    .heap_free_owner = api_heap_free_owner,
    .heap_get_stats = api_heap_get_stats,
    .register_deinit = api_register_deinit,
    .hook_inline = api_hook_inline,
    .hook_bl = api_hook_bl,
    .hook_remove = api_hook_remove,
    .hook_remove_owner = api_hook_remove_owner,
    .hook_get_stats = api_hook_get_stats,
    .cave_alloc = api_cave_alloc,
    .cave_free = api_cave_free,
    .get_component_range = api_get_component_range,
    .verify_fingerprints = api_verify_fingerprints,
    .kv_get_u32_ns = api_kv_get_u32_ns,
    .kv_set_u32_ns = api_kv_set_u32_ns,
    .register_guarded_setting = api_register_guarded_setting,
    .guarded_setting_sync = api_guarded_setting_sync,
    .service_register = api_service_register,
    .service_get = api_service_get,
    .osd_register_page = api_osd_register_page,
    .osd_register_hud = api_osd_register_hud,
    .osd_report_error = api_osd_report_error,
    .osd_clear_error = api_osd_clear_error,
    .osd_is_open = api_osd_is_open,
    .osd_set_open = api_osd_set_open,
    .osd_place_rows = api_osd_legacy,
    .osd_mount = api_osd_mount,
};

/* ---- P0.1: Warm Power-Off / Sleep Self-Cleanup (Zero SD I/O) ---- */
static u32 enc_branch(u64 from_va, u64 to_va)
{
    i64 delta = (i64)to_va - (i64)from_va;
    return 0x14000000u | ((u32)(delta >> 2) & 0x03FFFFFFu);
}

static void core_unload_owner(u32 owner, u32 reason)
{
    core_ui_unregister_owner(owner);
    core_service_unregister_owner(owner);
    if (reason == S5M2_DEINIT_UNLOAD)
        (void)core_revert_guarded_settings(owner);
    if (owner < S5M2_CORE_MAX_PLUGINS && s_rt && s_rt->magic == S5M2_CORE_RT_MAGIC) {
        if (s_rt->deinit[owner].active && s_rt->deinit[owner].fn_va != 0ULL) {
            u64 fn_va = s_rt->deinit[owner].fn_va;
            s_rt->deinit[owner].active = 0u;
            s_rt->deinit[owner].fn_va = 0ULL;
            ((s5m2_deinit_fn)fn_va)(reason);
        } else {
            s_rt->deinit[owner].active = 0u;
            s_rt->deinit[owner].fn_va = 0ULL;
        }
    }
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC)
        (void)s5m2_hook_remove_owner(s_hook, &k_hook_ops, owner);
    (void)api_rollback_owner(owner);
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC)
        (void)s5m2_cave_free_owner(&s_hook->caves, &k_hook_ops, (u16)owner);
    (void)s5m2_heap_free_owner(s_heap, &k_smu_heap_ops, owner);
    (void)s5m2_heap_release_if_empty(s_heap, &k_smu_heap_ops);
    if (s_rt && s_rt->magic == S5M2_CORE_RT_MAGIC)
        (void)s5m2_arena_free_owner(&s_rt->arena, owner);
    core_sync_hook_ledger();
    core_sync_gset_ledger();
}

void core_on_preflush_c(void);
void core_on_preflush_asm(void);
void core_on_poweroff_c(u32 mode);
void core_on_poweroff_asm(void);

static void core_remove_tramp_hook(u64 hook_va, u64 tramp_va, u32 orig_insn)
{
    *(volatile u32 *)hook_va = orig_insn;
    core_flush_icache((const void *)hook_va, 4u);
    core_zero((void *)tramp_va, 16u);
    core_flush_icache((const void *)tramp_va, 16u);
}

__asm__(
    ".section .text,\"ax\",%progbits\n"
    ".globl core_on_preflush_asm\n"
    ".type core_on_preflush_asm,%function\n"
    ".p2align 2\n"
    "core_on_preflush_asm:\n"
    "    sub  sp, sp, #0xa0\n"
    "    stp  x0, x1, [sp, #0x00]\n"
    "    stp  x2, x3, [sp, #0x10]\n"
    "    stp  x4, x5, [sp, #0x20]\n"
    "    stp  x6, x7, [sp, #0x30]\n"
    "    stp  x8, x9, [sp, #0x40]\n"
    "    stp  x10, x11, [sp, #0x50]\n"
    "    stp  x12, x13, [sp, #0x60]\n"
    "    stp  x14, x15, [sp, #0x70]\n"
    "    stp  x17, x18, [sp, #0x80]\n"
    "    stp  x29, x30, [sp, #0x90]\n"
    "    bl   core_on_preflush_c\n"
    "    ldp  x0, x1, [sp, #0x00]\n"
    "    ldp  x2, x3, [sp, #0x10]\n"
    "    ldp  x4, x5, [sp, #0x20]\n"
    "    ldp  x6, x7, [sp, #0x30]\n"
    "    ldp  x8, x9, [sp, #0x40]\n"
    "    ldp  x10, x11, [sp, #0x50]\n"
    "    ldp  x12, x13, [sp, #0x60]\n"
    "    ldp  x14, x15, [sp, #0x70]\n"
    "    ldp  x17, x18, [sp, #0x80]\n"
    "    ldp  x29, x30, [sp, #0x90]\n"
    "    add  sp, sp, #0xa0\n"
    "    movz x16, #(0x11D023C10 & 0xffff)\n"
    "    movk x16, #((0x11D023C10 >> 16) & 0xffff), lsl #16\n"
    "    movk x16, #((0x11D023C10 >> 32) & 0xffff), lsl #32\n"
    "    br   x16\n"
    ".size core_on_preflush_asm, . - core_on_preflush_asm\n"
    ".globl core_on_poweroff_asm\n"
    ".type core_on_poweroff_asm,%function\n"
    ".p2align 2\n"
    "core_on_poweroff_asm:\n"
    "    sub  sp, sp, #0xa0\n"
    "    stp  x0, x1, [sp, #0x00]\n"
    "    stp  x2, x3, [sp, #0x10]\n"
    "    stp  x4, x5, [sp, #0x20]\n"
    "    stp  x6, x7, [sp, #0x30]\n"
    "    stp  x8, x9, [sp, #0x40]\n"
    "    stp  x10, x11, [sp, #0x50]\n"
    "    stp  x12, x13, [sp, #0x60]\n"
    "    stp  x14, x15, [sp, #0x70]\n"
    "    stp  x17, x18, [sp, #0x80]\n"
    "    stp  x29, x30, [sp, #0x90]\n"
    "    and  w0, w0, #0xff\n"
    "    bl   core_on_poweroff_c\n"
    "    ldp  x0, x1, [sp, #0x00]\n"
    "    ldp  x2, x3, [sp, #0x10]\n"
    "    ldp  x4, x5, [sp, #0x20]\n"
    "    ldp  x6, x7, [sp, #0x30]\n"
    "    ldp  x8, x9, [sp, #0x40]\n"
    "    ldp  x10, x11, [sp, #0x50]\n"
    "    ldp  x12, x13, [sp, #0x60]\n"
    "    ldp  x14, x15, [sp, #0x70]\n"
    "    ldp  x17, x18, [sp, #0x80]\n"
    "    ldp  x29, x30, [sp, #0x90]\n"
    "    add  sp, sp, #0xa0\n"
    "    movz x16, #(0x11CF3E7F0 & 0xffff)\n"
    "    movk x16, #((0x11CF3E7F0 >> 16) & 0xffff), lsl #16\n"
    "    movk x16, #((0x11CF3E7F0 >> 32) & 0xffff), lsl #32\n"
    "    br   x16\n"
    ".size core_on_poweroff_asm, . - core_on_poweroff_asm\n"
    ".text\n");

void core_on_preflush_c(void)
{
    u32 i;

    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || s_rt->pwroff_in_progress != 0u)
        return;

    /* Block any concurrent setter hook from doing SD I/O during shutdown */
    s_rt->pwroff_in_progress = 1u;

    /* Revert all registered guarded settings + dense My Menu slot in eep_ow & live RAM before NAND flush */
    (void)core_revert_guarded_settings(0xFFFFFFFFu);
    core_ui_mymenu_revert_stock();
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC)
        ui_set_layer_vote(s_ui, 0u);

    /* Run before PowerOff_FlushAndShutdown snapshots & flushes eep_ow; keep active flags for DEINIT_POWER_OFF */
    i = S5M2_CORE_MAX_PLUGINS;
    while (i > 0u) {
        i--;
        if (s_rt->deinit[i].active != 0u && s_rt->deinit[i].fn_va != 0ULL)
            ((s5m2_deinit_fn)s_rt->deinit[i].fn_va)(S5M2_DEINIT_PRE_FLUSH);
    }

    core_remove_tramp_hook(PWROFF_PRE_HOOK_VA, PWROFF_PRE_TRAMP_VA, PWROFF_PRE_ORIG_INSN);
}

void core_on_poweroff_c(u32 mode)
{
    u32 i, deinit_ran = 0u, hooks_removed = 0u, rolled = 0u, heap_freed = 0u;
    volatile u32 *stage1 = (volatile u32 *)LMOD_STATE_VA;

    if (!s_rt || s_rt->magic != S5M2_CORE_RT_MAGIC || s_rt->pwroff_in_progress >= 2u)
        return;
    s_rt->pwroff_in_progress = 2u;

    /* Defensive fallback in case shutdown bypassed PowerOff_FlushAndShutdown */
    (void)core_revert_guarded_settings(0xFFFFFFFFu);
    core_ui_mymenu_revert_stock();

    /* 1. Reverse-order plugin deinit(DEINIT_POWER_OFF) -- zero SD I/O */
    i = S5M2_CORE_MAX_PLUGINS;
    while (i > 0u) {
        i--;
        if (s_rt->deinit[i].active != 0u && s_rt->deinit[i].fn_va != 0ULL) {
            u64 fn_va = s_rt->deinit[i].fn_va;
            s_rt->deinit[i].active = 0u;
            s_rt->deinit[i].fn_va = 0ULL;
            ((s5m2_deinit_fn)fn_va)(S5M2_DEINIT_POWER_OFF);
            deinit_ran++;
        }
    }

    /* 0b. Disarm UI overlay/hooks before removing trampolines & rolling back Fn pointers */
    if (s_ui && s_ui->magic == S5M2_UI_MAGIC) {
        s_ui->open = 0u;
        s_ui->hud_enabled = 0u;
        ui_set_layer_vote(s_ui, 0u);
        s_ui->hooks_installed = 0u;
        s_ui->fn_injected = 0u;
        s_ui->mymenu_injected = 0u;
        s_ui->magic = 0u;
        core_zero(s_ui->mounts,sizeof(s_ui->mounts));
        core_zero(s_ui->pages,sizeof(s_ui->pages));
        core_zero(s_ui->huds,sizeof(s_ui->huds));
        s_ui->tree_count = s_ui->page_count = s_ui->hud_count = 0;
        core_clean_dcache(s_ui, (u32)sizeof(*s_ui));
    }

    /* 1b. Remove all dynamic chained hooks & wipe Stage-2 trampolines BEFORE rb[] rollback */
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC) {
        hooks_removed = s5m2_hook_remove_all(s_hook, &k_hook_ops);
        core_zero((void *)S5M2_HOOK_TRAMP_VA, S5M2_HOOK_MAX_SITES * S5M2_HOOK_TRAMP_STRIDE);
        core_flush_icache((const void *)S5M2_HOOK_TRAMP_VA,
                          S5M2_HOOK_MAX_SITES * S5M2_HOOK_TRAMP_STRIDE);
    }

    /* 2. Reverse-order full rollback of every active firmware patch */
    i = s_rt->rb_used;
    while (i > 0u) {
        i--;
        if (s_rt->rb[i].len > 0u) {
            if (s_rt->rb[i].is_zero)
                core_zero((void *)s_rt->rb[i].va, s_rt->rb[i].len);
            else
                core_copy((void *)s_rt->rb[i].va,
                          &s_rt->backup_pool[s_rt->rb[i].backup_off], s_rt->rb[i].len);
            core_flush_icache((const void *)s_rt->rb[i].va, s_rt->rb[i].len);
            s_rt->rb[i].len = 0u;
            rolled++;
        }
    }
    s_rt->rb_used = 0u;
    s_rt->backup_used = 0u;

    /* 2b. Wipe all cave stubs AFTER rb[] restored every branch site */
    if (s_hook && s_hook->magic == S5M2_HOOK_MAGIC) {
        (void)s5m2_cave_free_all(&s_hook->caves, &k_hook_ops);
        s_hook->magic = 0u;
        core_clean_dcache(s_hook, (u32)sizeof(*s_hook));
    }

    /* 3. Reclaim all managed DRAM heap allocations & release 16 MiB SMU slab */
    for (i = 0u; i < S5M2_CORE_MAX_PLUGINS; i++)
        heap_freed += s5m2_heap_free_owner(s_heap, &k_smu_heap_ops, i);
    (void)s5m2_heap_release_if_empty(s_heap, &k_smu_heap_ops);
    s_heap->magic = 0u;

    /* 4. Unhook PowerOff_FlushAndShutdown & SysPowerOffFinal and wipe both 16 B caves */
    core_remove_tramp_hook(PWROFF_PRE_HOOK_VA, PWROFF_PRE_TRAMP_VA, PWROFF_PRE_ORIG_INSN);
    core_remove_tramp_hook(PWROFF_HOOK_VA, PWROFF_TRAMP_VA, PWROFF_ORIG_INSN);

    /* 5. Reset code arena, update ledger telemetry, and disarm runtime state */
    s5m2_arena_init(&s_rt->arena);
    s_rt->pwroff_calls++;
    s_rt->pwroff_last_mode = mode;
    s_rt->pwroff_deinit_ran += deinit_ran;
    s_rt->pwroff_rolled_patches += rolled;
    s_rt->pwroff_heap_freed += heap_freed;

    if (s_ledger && s_ledger->magic == S5M2_LEDGER_MAGIC) {
        s_ledger->loaded_count = 0u;
        s_ledger->rollback_used = 0u;
        s_ledger->backup_used = 0u;
        s_ledger->heap_slab_va = 0ULL;
        s_ledger->heap_slab_pa = 0ULL;
        s_ledger->heap_slab_size = 0ULL;
        s_ledger->heap_used_bytes = 0ULL;
        s_ledger->heap_active_blocks = 0u;
        s_ledger->pwroff_hook_installed = 0u;
        s_ledger->pwroff_calls = s_rt->pwroff_calls;
        s_ledger->pwroff_last_mode = s_rt->pwroff_last_mode;
        s_ledger->pwroff_deinit_ran = s_rt->pwroff_deinit_ran;
        s_ledger->pwroff_rolled_patches = s_rt->pwroff_rolled_patches;
        s_ledger->pwroff_heap_freed = s_rt->pwroff_heap_freed;
        s_ledger->arena_used_bytes = 0u;
        s_ledger->arena_active_blocks = 0u;
        s_ledger->hook_active_sites = 0u;
        s_ledger->hook_active_nodes = 0u;
        s_ledger->cave_chunks_used = 0u;
        s_ledger->cave_bytes_used = 0u;
        s_ledger->pwroff_hooks_removed += hooks_removed;
        s_ledger->gset_count = 0u;
        s_ledger->gset_restored = s_rt->gset_restored;
        s_ledger->gset_synced = s_rt->gset_synced;
        s_ledger->gset_reverted = s_rt->gset_reverted;
        s_ledger->ui_hooks_installed = 0u;
        s_ledger->ui_fn_injected = 0u;
        s_ledger->ui_pages_count = 0u;
        s_ledger->ui_open = 0u;
        s_ledger->ui_frames_drawn = 0u;
        s_ledger->ui_keys_intercepted = 0u;
        s_ledger->ui_fn_triggers = 0u;
        s_ledger->ui_diag_active = 0u;
    }

    core_zero(s_rt->gsets, (u32)sizeof(s_rt->gsets));
    core_zero(s_rt->services, (u32)sizeof(s_rt->services));
    s_rt->gsets_used = 0u;
    s_rt->kv_busy = 0u;
    s_rt->pwroff_hook_installed = 0u;
    s_rt->pwroff_in_progress = 0u;
    s_rt->magic = 0u;

    /* 6. Clear Stage-1 done + consecutive_fail so next boot reloads cleanly */
    if (stage1[0] == STAGE1_MAGIC_LMOD) {
        stage1[0x08u / 4u] = 0u;   /* st->done */
        stage1[0x120u / 4u] = 0u;  /* st->consecutive_fail */
        core_clean_dcache((const void *)LMOD_STATE_VA, 0x140u);
    }

    core_clean_dcache(s_heap, (u32)sizeof(*s_heap));
    core_clean_dcache(s_rt, (u32)sizeof(*s_rt));
    core_clean_dcache(s_ledger, (u32)sizeof(*s_ledger));
    __asm__ volatile("dsb sy\n ic ialluis\n dsb ish\n isb" ::: "memory");
}

static int core_install_tramp_hook(u64 hook_va, u64 tramp_va, u32 orig_insn, u64 handler_va)
{
    u32 hook_insn = *(const volatile u32 *)hook_va;
    u32 br_insn = enc_branch(hook_va, tramp_va);
    volatile u32 *tramp32 = (volatile u32 *)tramp_va;
    volatile u64 *tramp64 = (volatile u64 *)(tramp_va + 8ULL);

    if (hook_insn == orig_insn) {
        u32 i;
        for (i = 0u; i < 4u; i++) {
            if (tramp32[i] != 0u)
                return 0;
        }
        tramp32[0] = 0x58000050u; /* ldr x16, [pc, #8] */
        tramp32[1] = 0xD61F0200u; /* br x16 */
        *tramp64 = handler_va;
        core_flush_icache((const void *)tramp_va, 16u);
        *(volatile u32 *)hook_va = br_insn;
        core_flush_icache((const void *)hook_va, 4u);
        return 1;
    }
    if (hook_insn == br_insn) {
        /* Re-entry on same boot: keep trampoline pointing at active Core image */
        *tramp64 = handler_va;
        core_flush_icache((const void *)tramp_va, 16u);
        return 1;
    }
    return 0;
}

static void core_install_poweroff_hook(void)
{
    if (core_install_tramp_hook(PWROFF_HOOK_VA, PWROFF_TRAMP_VA,
                                PWROFF_ORIG_INSN, (u64)(void *)core_on_poweroff_asm))
        s_rt->pwroff_hook_installed = 1u;
    (void)core_install_tramp_hook(PWROFF_PRE_HOOK_VA, PWROFF_PRE_TRAMP_VA,
                                  PWROFF_PRE_ORIG_INSN, (u64)(void *)core_on_preflush_asm);
}

/* ---- LIST.TXT & manifest helpers ---- */
static int is_valid_83_name(const char *s)
{
    u32 stem = 0u, ext = 0u, seen_dot = 0u, i = 0u;
    if (!s || s[0] == '\0')
        return 0;
    for (i = 0u; s[i] != '\0'; i++) {
        char c = s[i];
        if (c == '.') {
            if (seen_dot || stem == 0u)
                return 0;
            seen_dot = 1u;
            continue;
        }
        if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return 0;
        if (!seen_dot) {
            stem++;
            if (stem > 8u)
                return 0;
        } else {
            ext++;
            if (ext > 3u)
                return 0;
        }
    }
    if (seen_dot && ext == 0u)
        return 0;
    return stem > 0u && i <= 12u;
}

static int is_valid_mod_lmd_name(const char *s)
{
    u32 n = 0u;
    if (!is_valid_83_name(s))
        return 0;
    while (s[n] != '\0')
        n++;
    if (n > 4u && s[n - 4u] == '.' && s[n - 3u] == 'L' &&
        s[n - 2u] == 'M' && s[n - 1u] == 'D')
        return 1;
    if (n > 5u && s[n - 5u] == '.' && s[n - 4u] == 'L' &&
        s[n - 3u] == 'M' && s[n - 2u] == 'O' && s[n - 1u] == 'D')
        return 1;
    return 0;
}

static u32 parse_list_txt(const u8 *buf, u32 len)
{
    u32 pos = 0u, count = 0u;
    s_list_file_len = len;
    if (len >= 3u && buf[0] == 0xEFu && buf[1] == 0xBBu && buf[2] == 0xBFu)
        pos = 3u;

    while (pos < len && count < S5M2_CORE_MAX_PLUGINS) {
        char tok[16];
        u32 tlen = 0u, start, end, k;
        int skip = 0, dup = 0, commented = 0;

        while (pos < len && (buf[pos] == '\r' || buf[pos] == '\n'))
            pos++;
        if (pos >= len)
            break;
        start = pos;
        while (pos < len && buf[pos] != '\r' && buf[pos] != '\n')
            pos++;
        end = pos;

        while (start < end && (buf[start] == ' ' || buf[start] == '\t'))
            start++;
        if (start >= end)
            continue;
        if (buf[start] == '#') {
            commented = 1;
            start++;
            while (start < end && (buf[start] == ' ' || buf[start] == '\t' || buf[start] == '#'))
                start++;
        }
        if (start >= end)
            continue;
        for (k = start; k < end; k++) {
            if (buf[k] == '#' || (commented && (buf[k] == ' ' || buf[k] == '\t'))) {
                end = k;
                break;
            }
        }
        while (end > start && (buf[end - 1u] == ' ' || buf[end - 1u] == '\t'))
            end--;
        if (start >= end)
            continue;

        for (k = start; k < end; k++) {
            char c = (char)buf[k];
            if (c >= 'a' && c <= 'z')
                c = (char)(c - 32);
            if (tlen >= 15u) {
                skip = 1;
                break;
            }
            tok[tlen++] = c;
        }
        tok[tlen] = '\0';
        if (skip || !(commented ? is_valid_mod_lmd_name(tok) : is_valid_83_name(tok)))
            continue;

        for (k = 0u; k < count; k++) {
            if (kv_streq(s_list_names[k], tok)) {
                dup = 1;
                break;
            }
        }
        if (dup)
            continue;

        for (k = 0u; k <= tlen; k++)
            s_list_names[count][k] = tok[k];
        s_list_enabled[count] = (!commented || ui_is_protected_mod_name(tok)) ? 1u : 0u;
        count++;
    }
    return count;
}

static void build_mod_path(const char *name, char *out, u32 cap)
{
    static const char prefix[] = "\\LUMIX\\MODS\\";
    u32 i = 0u, j = 0u;
    while (prefix[i] != '\0' && i + 1u < cap) {
        out[i] = prefix[i];
        i++;
    }
    while (name[j] != '\0' && i + 1u < cap) {
        out[i++] = name[j++];
    }
    out[i] = '\0';
}

static void append_str(char *buf, u32 *pos, u32 cap, const char *s)
{
    while (*s != '\0' && *pos + 1u < cap)
        buf[(*pos)++] = *s++;
    buf[*pos] = '\0';
}

static void append_u32(char *buf, u32 *pos, u32 cap, u32 v)
{
    char tmp[12];
    u32 n = 0u;
    if (v == 0u) {
        if (*pos + 1u < cap)
            buf[(*pos)++] = '0';
        buf[*pos] = '\0';
        return;
    }
    while (v > 0u && n < sizeof(tmp)) {
        tmp[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n > 0u && *pos + 1u < cap)
        buf[(*pos)++] = tmp[--n];
    buf[*pos] = '\0';
}

static void write_core_log(void)
{
    char out[256];
    u32 pos = 0u;
    append_str(out, &pos, sizeof(out), "S5M2_CORE_V1 listed=");
    append_u32(out, &pos, sizeof(out), s_ledger->listed_count);
    append_str(out, &pos, sizeof(out), " loaded=");
    append_u32(out, &pos, sizeof(out), s_ledger->loaded_count);
    append_str(out, &pos, sizeof(out), " failed=");
    append_u32(out, &pos, sizeof(out), s_ledger->failed_count);
    append_str(out, &pos, sizeof(out), " kv_slot=");
    append_u32(out, &pos, sizeof(out), s_ledger->kv_active_slot);
    append_str(out, &pos, sizeof(out), " kv_gen=");
    append_u32(out, &pos, sizeof(out), s_ledger->kv_generation);
    append_str(out, &pos, sizeof(out), " arena=");
    append_u32(out, &pos, sizeof(out), s_ledger->arena_used_bytes);
    append_str(out, &pos, sizeof(out), " pwroff=");
    append_u32(out, &pos, sizeof(out), s_ledger->pwroff_hook_installed);
    append_str(out, &pos, sizeof(out), " hooks=");
    append_u32(out, &pos, sizeof(out), s_ledger->hook_active_nodes);
    append_str(out, &pos, sizeof(out), " oneshot=");
    append_u32(out, &pos, sizeof(out), s_ledger->oneshot_reclaimed);
    append_str(out, &pos, sizeof(out), " gset=");
    append_u32(out, &pos, sizeof(out), s_ledger->gset_count);
    append_str(out, &pos, sizeof(out), "/");
    append_u32(out, &pos, sizeof(out), s_ledger->gset_restored);
    append_str(out, &pos, sizeof(out), "/");
    append_u32(out, &pos, sizeof(out), s_ledger->gset_synced);
    append_str(out, &pos, sizeof(out), " ui=");
    append_u32(out, &pos, sizeof(out), s_ledger->ui_hooks_installed);
    append_str(out, &pos, sizeof(out), "/");
    append_u32(out, &pos, sizeof(out), s_ledger->ui_fn_injected);
    append_str(out, &pos, sizeof(out), "/");
    append_u32(out, &pos, sizeof(out), s_ledger->ui_pages_count);
    append_str(out, &pos, sizeof(out), "\n");
    (void)api_file_write("\\LUMIX\\CORE.LOG", out, pos);
}

struct prev_plugin_rec {
    char name[16];
    u64 load_va;
    u32 code_size;
    u32 crc32;
    u32 status;
    u32 patches_applied;
    u8 rec_flags;
    u8 pad[3];
};

int mod_main(const struct lmod_api *host_api)
{
    u8 *io = (u8 *)S5M2_CORE_IO_VA;
    u32 list_len = 0u, i, j, prev_count = 0u;
    const char *enabled_ptrs[S5M2_CORE_MAX_PLUGINS + 1u];
    struct prev_plugin_rec prev_recs[S5M2_CORE_MAX_PLUGINS];
    volatile u32 *sent = (volatile u32 *)LMOD_SENTINEL_VA;

    if (!host_api || !host_api->file_read || !host_api->file_write)
        return -1;

    /* Stage the manifest before resetting the ledger, KV or UI. A failed
     * read on a live Core must not look like removing every plugin. The
     * first S5M2_KV_WIRE_MAX bytes are reused by kv_init below. */
    u8 *list = io + S5M2_KV_WIRE_MAX;
    _Static_assert(S5M2_KV_WIRE_MAX + 4096u <= S5M2_CORE_IO_SIZE, "LIST staging");
    if (host_api->file_read("\\LUMIX\\MODS\\LIST.TXT", list, 4096u, &list_len) || !list_len) {
        if (s_host_api && s_rt->magic == S5M2_CORE_RT_MAGIC)
            return 0;
        list_len = 0u;
    }

    if (s_ledger->magic == S5M2_LEDGER_MAGIC) {
        prev_count = s_ledger->listed_count;
        if (prev_count > S5M2_CORE_MAX_PLUGINS)
            prev_count = S5M2_CORE_MAX_PLUGINS;
        for (i = 0u; i < prev_count; i++) {
            for (j = 0u; j < 16u; j++)
                prev_recs[i].name[j] = s_ledger->records[i].name[j];
            prev_recs[i].load_va = s_ledger->records[i].load_va;
            prev_recs[i].code_size = s_ledger->records[i].code_size;
            prev_recs[i].crc32 = s_ledger->records[i].crc32;
            prev_recs[i].status = s_ledger->records[i].status;
            prev_recs[i].patches_applied = s_ledger->records[i].patches_applied;
            prev_recs[i].rec_flags = s_ledger->records[i].reserved[0];
        }
    }

    s_host_api = host_api;
    if (s_rt->magic != S5M2_CORE_RT_MAGIC) {
        core_zero(s_rt, (u32)sizeof(*s_rt));
        s_rt->magic = S5M2_CORE_RT_MAGIC;
        s_rt->ver = S5M2_CORE_RT_VER;
        s5m2_arena_init(&s_rt->arena);
        core_zero((void *)S5M2_PERSIST_VA, S5M2_PERSIST_SIZE);
    }
    if (s_hook->magic != S5M2_HOOK_MAGIC) {
        s5m2_hook_init(s_hook, &k_hook_ops);
    }

    core_zero(s_ledger, (u32)sizeof(*s_ledger));
    core_zero(s_legacy_slot_used, (u32)sizeof(s_legacy_slot_used));
    s_ledger->magic = S5M2_LEDGER_MAGIC;
    s_ledger->core_ver = 1u;
    s_ledger->rollback_used = s_rt->rb_used;
    s_ledger->backup_used = s_rt->backup_used;
    s_ledger->pwroff_calls = s_rt->pwroff_calls;
    s_ledger->pwroff_last_mode = s_rt->pwroff_last_mode;
    s_ledger->pwroff_deinit_ran = s_rt->pwroff_deinit_ran;
    s_ledger->pwroff_rolled_patches = s_rt->pwroff_rolled_patches;
    s_ledger->pwroff_heap_freed = s_rt->pwroff_heap_freed;
    s_ledger->gset_restored = s_rt->gset_restored;
    s_ledger->gset_synced = s_rt->gset_synced;
    s_ledger->gset_reverted = s_rt->gset_reverted;

    /* 0. Install idempotent warm power-off self-cleanup hook & attach SMU heap */
    core_install_poweroff_hook();
    s_ledger->pwroff_hook_installed = s_rt->pwroff_hook_installed;
    (void)s5m2_heap_attach(s_heap, &k_smu_heap_ops);

    /* 1. Initialize SD card A/B ping-pong KV */
    s5m2_kv_init(&s_kv, api_file_read, api_file_write, io, S5M2_KV_WIRE_MAX);
    s_ledger->kv_active_slot = s_kv.active_slot;
    s_ledger->kv_generation = s_kv.generation;
    s_ledger->kv_flush_count = s_kv.flush_count;

    /* 1b. Prepare persistent UI state so L3 plugins can register OSD pages/HUDs */
    core_ui_prepare();

    /* 2. Parse \LUMIX\MODS\LIST.TXT strictly */
    if (list_len) {
        s_ledger->list_found = 1u;
        s_ledger->listed_count = parse_list_txt(list, list_len);
    }

    /* 2b. Unload any previously resident owner whose slot was removed, disabled, or changed name */
    for (i = 0u; i < prev_count; i++) {
        if (prev_recs[i].status == S5M2_PLG_OK &&
            (i >= s_ledger->listed_count || !s_list_enabled[i] ||
             !kv_streq(prev_recs[i].name, s_list_names[i]))) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
        }
    }

    /* 3. Load and initialize plugins in exact LIST.TXT order */
    for (i = 0u; i < s_ledger->listed_count; i++) {
        char path[40];
        u32 got = 0u, expected_len, crc_len;
        int parse_rc;
        u64 load_va = 0ULL;
        u32 already_resident = 0u;
        struct lmod_hdr_any hdr;
        struct s5m2_core_plugin_record *rec = &s_ledger->records[i];

        for (j = 0u; j < 16u; j++)
            rec->name[j] = s_list_names[i][j];
        enabled_ptrs[i] = s_list_names[i];
        if (ui_is_protected_mod_name(s_list_names[i]))
            rec->reserved[0] |= S5M2_PLG_REC_CORE;
        if (!s_list_enabled[i]) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_DISABLED;
            rec->reserved[0] |= S5M2_PLG_REC_DESIRED_OFF;
            continue;
        }

        build_mod_path(s_list_names[i], path, sizeof(path));
        if (api_file_read(path, io, S5M2_CORE_IO_SIZE, &got) != 0) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_OPEN;
            s_ledger->failed_count++;
            continue;
        }
        if (got < LMOD_HDR_SIZE) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_SIZE;
            s_ledger->failed_count++;
            continue;
        }
        parse_rc = lmod_parse_hdr_any(io, got, &hdr);
        if (parse_rc < 0) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_HDR;
            s_ledger->failed_count++;
            continue;
        }
        expected_len = LMOD_HDR_SIZE + hdr.code_size + hdr.reloc_count * 4u;
        crc_len = hdr.code_size + hdr.reloc_count * 4u;
        if (got != expected_len) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_SIZE;
            s_ledger->failed_count++;
            continue;
        }
        if (lmod_crc32(io + LMOD_HDR_SIZE, crc_len) != hdr.crc32) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_CRC;
            s_ledger->failed_count++;
            continue;
        }

        if (i < prev_count && prev_recs[i].status == S5M2_PLG_OK &&
            kv_streq(prev_recs[i].name, s_list_names[i]) &&
            prev_recs[i].code_size == hdr.code_size &&
            prev_recs[i].crc32 == hdr.crc32) {
            if ((prev_recs[i].rec_flags & S5M2_PLG_REC_ONESHOT_DONE) != 0u) {
                rec->load_va = 0ULL;
                rec->code_size = hdr.code_size;
                rec->crc32 = hdr.crc32;
                rec->init_rc = 0;
                rec->status = S5M2_PLG_OK;
                rec->reserved[0] = S5M2_PLG_REC_ONESHOT_DONE;
                rec->patches_applied = prev_recs[i].patches_applied;
                s_ledger->loaded_count++;
                s_ledger->oneshot_reclaimed++;
                core_log_append("oneshot cached");
                continue;
            }
            if (hdr.abi_ver == LMOD_ABI_VER) {
                if (prev_recs[i].load_va >= 0x110000000ULL) {
                    already_resident = 1u;
                    load_va = prev_recs[i].load_va;
                } else if (s5m2_arena_find_owner_base(&s_rt->arena, i) == prev_recs[i].load_va) {
                    already_resident = 1u;
                    load_va = prev_recs[i].load_va;
                }
            } else if (s5m2_arena_find_owner_base(&s_rt->arena, i) == prev_recs[i].load_va &&
                       prev_recs[i].load_va != 0ULL) {
                already_resident = 1u;
                load_va = prev_recs[i].load_va;
            }
        }

        if (!already_resident) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);

            if (hdr.abi_ver == LMOD_ABI_VER) {
                struct lmod_hdr_view v1_hdr;
                int slot;
                v1_hdr.load_va = hdr.load_va;
                v1_hdr.entry_off = hdr.entry_off;
                v1_hdr.code_size = hdr.code_size;
                v1_hdr.bss_size = hdr.bss_size;
                v1_hdr.crc32 = hdr.crc32;
                v1_hdr.target_fw = hdr.target_fw;
                v1_hdr.min_api_ver = hdr.min_api_ver;
                v1_hdr.flags = hdr.flags;
                slot = lmod_check_slot(&v1_hdr, k_plugin_slot_va, k_plugin_slot_cap, CORE_TOTAL_SLOTS);
                if (slot < 0) {
                    rec->status = S5M2_PLG_ERR_SLOT;
                    s_ledger->failed_count++;
                    continue;
                }
                if (slot < 4) {
                    if (s_legacy_slot_used[slot] != 0u) {
                        rec->status = S5M2_PLG_ERR_SLOT;
                        s_ledger->failed_count++;
                        continue;
                    }
                    s_legacy_slot_used[slot] = 1u;
                } else {
                    if (!s5m2_arena_reserve_fixed(&s_rt->arena, i, hdr.load_va,
                                                  (u64)hdr.code_size + (u64)hdr.bss_size)) {
                        rec->status = S5M2_PLG_ERR_SLOT;
                        s_ledger->failed_count++;
                        continue;
                    }
                }
                load_va = hdr.load_va;
            } else {
                load_va = s5m2_arena_alloc(&s_rt->arena, i,
                                           (u64)hdr.code_size + (u64)hdr.bss_size);
                if (load_va == 0ULL) {
                    rec->status = S5M2_PLG_ERR_SLOT;
                    s_ledger->failed_count++;
                    continue;
                }
            }

            core_copy((void *)load_va, io + LMOD_HDR_SIZE, hdr.code_size);
            if (hdr.abi_ver == LMOD_ABI_VER_V2 && hdr.reloc_count > 0u) {
                if (s5m2_arena_apply_relocs(load_va, hdr.code_size,
                                            io + LMOD_HDR_SIZE + hdr.code_size,
                                            hdr.reloc_count) != 0) {
                    core_zero((void *)load_va, hdr.code_size);
                    core_unload_owner(i, S5M2_DEINIT_UNLOAD);
                    rec->status = S5M2_PLG_ERR_HDR;
                    s_ledger->failed_count++;
                    continue;
                }
            }
            core_zero((void *)(load_va + hdr.code_size), hdr.bss_size);
            core_flush_icache((const void *)load_va, hdr.code_size);
        }

        rec->load_va = load_va;
        rec->code_size = hdr.code_size;
        rec->crc32 = hdr.crc32;

        s_current_owner = i;
        s_current_name = s_list_names[i];
        s_core_api.owner_slot = i;
        rec->init_rc = ((s5m2_plugin_entry_fn)(load_va + hdr.entry_off))(&s_core_api);
        if (rec->init_rc != 0) {
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
            rec->status = S5M2_PLG_ERR_INIT;
            s_ledger->failed_count++;
            core_log_append("plugin init failed");
        } else {
            rec->status = S5M2_PLG_OK;
            s_ledger->loaded_count++;
            if (core_service_owner_count(i) > 0u)
                rec->reserved[0] |= S5M2_PLG_REC_CORE;
            if ((hdr.flags & LMOD_FLAG_ONESHOT) != 0u &&
                hdr.abi_ver == LMOD_ABI_VER_V2 &&
                s_rt->deinit[i].active == 0u &&
                core_service_owner_count(i) == 0u &&
                core_ui_owner_count(i) == 0u &&
                s5m2_hook_owner_count(s_hook, i) == 0u &&
                s5m2_cave_owner_count(&s_hook->caves, (u16)i) == 0u) {
                u64 free_sz = arena_align_up((u64)hdr.code_size + (u64)hdr.bss_size, S5M2_ARENA_ALIGN);
                core_zero((void *)load_va, (u32)free_sz);
                core_flush_icache((const void *)load_va, (u32)free_sz);
                (void)s5m2_arena_free_owner(&s_rt->arena, i);
                rec->load_va = 0ULL;
                rec->reserved[0] |= S5M2_PLG_REC_ONESHOT_DONE;
                s_ledger->oneshot_reclaimed++;
                core_log_append("oneshot reclaimed");
            } else {
                core_log_append("plugin ok");
            }
        }
    }

    /* 3b. Reclaim heap allocations of any disabled/missing/failed owner slots and release empty slab */
    for (i = 0u; i < S5M2_CORE_MAX_PLUGINS; i++) {
        if (i >= s_ledger->listed_count || s_ledger->records[i].status != S5M2_PLG_OK)
            core_unload_owner(i, S5M2_DEINIT_UNLOAD);
    }
    {
        struct s5m2_heap_stats hs;
        if (s5m2_heap_get_stats(s_heap, &k_smu_heap_ops, &hs) == 0) {
            s_ledger->heap_slab_va = hs.slab_va;
            s_ledger->heap_slab_pa = hs.slab_pa;
            s_ledger->heap_slab_size = hs.slab_size;
            s_ledger->heap_used_bytes = hs.used_bytes;
            s_ledger->heap_active_blocks = hs.active_blocks;
            s_ledger->heap_reused_count = hs.reused_count;
        }
    }
    s_ledger->rollback_used = s_rt->rb_used;
    s_ledger->backup_used = s_rt->backup_used;
    s_ledger->arena_used_bytes = s_rt->arena.used_bytes;
    s_ledger->arena_active_blocks = s_rt->arena.active_blocks;
    /* Resolve offline rows only after the complete ledger is available. */
    ui_reindex(s_ui,s_ledger);
    /* 3c. Install Core UI/Fn hooks AFTER L3 plugins so PS_MGR stock anchor checks succeed */
    core_ui_install_hooks();

    core_sync_hook_ledger();
    core_sync_gset_ledger();
    core_sync_ui_ledger();

    /* 4. Strategy A prune disabled plugin namespaces (keep Core's own "s5m2dk" UI/Fn KV) */
    enabled_ptrs[s_ledger->listed_count] = "s5m2dk";
    if (list_len)
        (void)s5m2_kv_prune_disabled(&s_kv, enabled_ptrs, s_ledger->listed_count + 1u);
    s_ledger->kv_active_slot = s_kv.active_slot;
    s_ledger->kv_generation = s_kv.generation;
    s_ledger->kv_flush_count = s_kv.flush_count;
    s_ledger->kv_pruned_mods = s_kv.pruned_mods;

    write_core_log();

    sent[0] = 0x4C4D4F44u; /* 'LMOD' */
    sent[1] = 0x5335444Bu; /* 'S5DK' */
    sent[2] = s_ledger->loaded_count;
    sent[3] = s_ledger->kv_generation;
    sent[4] = s_ledger->kv_active_slot;
    sent[5] = s_ledger->failed_count;
    sent[6] = s_ledger->rollback_used;
    sent[7] = s_ledger->backup_used;

    core_clean_dcache((const void *)sent, 64u);
    core_clean_dcache(s_heap, (u32)sizeof(*s_heap));
    core_clean_dcache(s_rt, (u32)sizeof(*s_rt));
    core_clean_dcache(s_ledger, (u32)sizeof(*s_ledger));
    return 0;
}
