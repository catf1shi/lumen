/* mods/sd_loader/test_hook_a.c -- P1.2 verification plugin A (HEAD of hook chains).
 *
 * Exercises:
 *   - Pre-flight get_component_range() + verify_fingerprints()
 *   - Negative safety checks: ADRP/CBZ/BL prologue rejection (-5), non-BL rejection (-5),
 *     redline guard rejection (-2), duplicate handler rejection (-6)
 *   - cave_alloc() / cave_free() lifecycle
 *   - Synchronous 3-node chain + O(1) middle/head/last removal + stale-handle rejection
 *     on benign leaf FN_SMU_IS_VALID (0x11D337870)
 *   - Persistent live chained hooks on gpio_read_pin (0x11D212970, inline) and
 *     ioif_pwrsw_poll's BL site (0x11D1692B4, bl)
 */
#include "../core_api.h"

#define HKTS_MAGIC 0x53544B48u /* "HKTS" */
#define HKTS_OFF   0x100ULL

#define VA_GPIO_READ_PIN   0x11D212970ULL /* stp x19, x20, [sp, #-0x60]! (0xA9BA53F3) */
#define VA_GPIO_HW_BL_SITE 0x11D212AF8ULL /* bl hw_gpio_read (0x9420228A) */
#define VA_SMU_IS_VALID    0x11D337870ULL /* and x1, x0, #0xffffffffffffff (0x9240DC01) */
#define VA_UNSAFE_ADRP     0x11CA376F4ULL /* adrp x16, ... */
#define VA_UNSAFE_CBZ      0x11CF342D4ULL /* cbz w2, ... */

struct p12_hook_telemetry {
    u32 magic;
    u32 a_init_done;
    u32 b_init_done;
    u32 neg_guards_ok;
    u32 selftest_ok;
    u32 selftest_seq;
    u32 a_inline_cnt;
    u32 b_inline_cnt;
    u32 a_bl_cnt;
    u32 b_bl_cnt;
    u32 sync_trace_armed;
    u32 sync_order;
    u32 fp_b_ok;
    u32 cave_test_ok;
    u64 cave_va_0;
    u64 cave_va_1;
    u32 a_deinit_ran;
    u32 b_deinit_ran;
};

typedef u32 (*fn_gpio_read_t)(u32 pin);
typedef u32 (*fn_gpio_hw_read_t)(u32 hw_id, void *out_val);
typedef u32 (*fn_smu_valid_t)(u64 id);

static const struct s5m2_core_api *s_api = 0;
static volatile fn_gpio_read_t s_next_inline = 0;
static volatile fn_gpio_hw_read_t s_next_bl = 0;
static u32 s_hk_inline = 0u;
static u32 s_hk_bl = 0u;
static u32 s_done = 0u;

static volatile fn_smu_valid_t s_st_next1 = 0;
static volatile fn_smu_valid_t s_st_next2 = 0;
static volatile fn_smu_valid_t s_st_next3 = 0;
static volatile u32 s_st_armed = 0u;
static volatile u32 s_st_seq = 0u;

static volatile struct p12_hook_telemetry *get_tel(void)
{
    if (!s_api || s_api->persist_va == 0ULL || s_api->persist_size < HKTS_OFF + sizeof(struct p12_hook_telemetry))
        return 0;
    return (volatile struct p12_hook_telemetry *)(s_api->persist_va + HKTS_OFF);
}

static u64 decode_b_or_bl_target(u64 pc, u32 insn)
{
    u32 imm26 = insn & 0x03FFFFFFu;
    i64 soff = (imm26 & 0x02000000u) ? ((i64)imm26 - 0x04000000LL) : (i64)imm26;
    return (u64)((i64)pc + (soff << 2));
}

__attribute__((noinline)) static u32 st_hook_1(u64 id)
{
    if (s_st_armed)
        s_st_seq = (s_st_seq << 4) | 1u;
    return s_st_next1(id);
}

__attribute__((noinline)) static u32 st_hook_2(u64 id)
{
    if (s_st_armed)
        s_st_seq = (s_st_seq << 4) | 2u;
    return s_st_next2(id);
}

__attribute__((noinline)) static u32 st_hook_3(u64 id)
{
    if (s_st_armed)
        s_st_seq = (s_st_seq << 4) | 3u;
    return s_st_next3(id);
}

__attribute__((noinline)) static u32 hk_a_inline(u32 pin)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    u32 ret;
    if (tel) {
        tel->a_inline_cnt++;
        if (tel->sync_trace_armed)
            tel->sync_order = (tel->sync_order << 4) | 1u;
    }
    ret = s_next_inline(pin);
    if (tel && tel->sync_trace_armed)
        tel->sync_order = (tel->sync_order << 4) | 4u;
    return ret;
}

__attribute__((noinline)) static u32 hk_a_bl(u32 hw_id, void *out_val)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    if (tel)
        tel->a_bl_cnt++;
    return s_next_bl(hw_id, out_val);
}

static void on_deinit(u32 reason)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    (void)reason;
    if (tel && reason == S5M2_DEINIT_POWER_OFF) {
        tel->a_deinit_ran++;
        if (s_api && s_api->clean_dcache)
            s_api->clean_dcache((const void *)tel, (u32)sizeof(*tel));
    }
}

static int run_sync_3node_selftest(volatile struct p12_hook_telemetry *tel)
{
    u32 h1 = 0u, h2 = 0u, h3 = 0u;
    u32 seq1, seq2, seq3;
    fn_smu_valid_t fn = (fn_smu_valid_t)VA_SMU_IS_VALID;

    if (s_api->hook_inline(VA_SMU_IS_VALID, (void *)st_hook_1, &h1, (void **)(void *)&s_st_next1) != 0 ||
        s_api->hook_inline(VA_SMU_IS_VALID, (void *)st_hook_2, &h2, (void **)(void *)&s_st_next2) != 0 ||
        s_api->hook_inline(VA_SMU_IS_VALID, (void *)st_hook_3, &h3, (void **)(void *)&s_st_next3) != 0)
        return 0;

    /* Duplicate handler on same site must be rejected with S5M2_HOOK_ERR_DUP (-6) */
    if (s_api->hook_inline(VA_SMU_IS_VALID, (void *)st_hook_2, 0, 0) != S5M2_HOOK_ERR_DUP) {
        (void)s_api->hook_remove(h3);
        (void)s_api->hook_remove(h2);
        (void)s_api->hook_remove(h1);
        return 0;
    }

    s_st_seq = 0u;
    s_st_armed = 1u;
    (void)fn(0ULL);
    s_st_armed = 0u;
    seq1 = s_st_seq; /* expect 0x123 */

    /* O(1) middle removal (h2) */
    if (s_api->hook_remove(h2) != 0)
        return 0;
    if (s_api->hook_remove(h2) != S5M2_HOOK_ERR_NOT_FOUND)
        return 0;

    s_st_seq = 0u;
    s_st_armed = 1u;
    (void)fn(0ULL);
    s_st_armed = 0u;
    seq2 = s_st_seq; /* expect 0x13 */

    /* O(1) head removal (h1) */
    if (s_api->hook_remove(h1) != 0)
        return 0;

    s_st_seq = 0u;
    s_st_armed = 1u;
    (void)fn(0ULL);
    s_st_armed = 0u;
    seq3 = s_st_seq; /* expect 0x3 */

    /* Last node removal (h3) must restore 0x9240DC01 */
    if (s_api->hook_remove(h3) != 0)
        return 0;
    if (*(const volatile u32 *)VA_SMU_IS_VALID != 0x9240DC01u)
        return 0;

    tel->selftest_seq = (seq1 << 16) | (seq2 << 8) | seq3;
    return (seq1 == 0x123u && seq2 == 0x13u && seq3 == 0x3u) ? 1 : 0;
}

int mod_main(const struct s5m2_core_api *api)
{
    static const struct s5m2_insn_fp k_fps[3] = {
        { VA_GPIO_READ_PIN,   0xA9BA53F3u, 0xFFFFFFFFu },
        { VA_GPIO_HW_BL_SITE, 0x9420228Au, 0xFFFFFFFFu },
        { VA_SMU_IS_VALID,    0x9240DC01u, 0xFFFFFFFFu },
    };
    volatile struct p12_hook_telemetry *tel;
    u64 c06_base = 0ULL, cave_tmp = 0ULL;
    u32 c06_sz = 0u, neg_mask = 0u, i;
    volatile u8 *p;

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 5u)
        return -1;
    if (!api->hook_inline || !api->hook_bl || !api->hook_remove ||
        !api->cave_alloc || !api->cave_free || !api->verify_fingerprints ||
        !api->get_component_range || !api->register_deinit)
        return -2;

    s_api = api;
    if (api->register_deinit(on_deinit) != 0)
        return -3;
    if (s_done)
        return 0;

    tel = get_tel();
    if (!tel)
        return -4;
    p = (volatile u8 *)tel;
    for (i = 0u; i < (u32)sizeof(*tel); i++)
        p[i] = 0u;
    tel->magic = HKTS_MAGIC;

    if (api->get_component_range(S5M2_COMP_06_COMPRESS_PR, &c06_base, &c06_sz) != 0 ||
        c06_base != 0x11CA36000ULL || c06_sz == 0u)
        return -5;
    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, k_fps, 3u) != 0)
        return -6;

    /* Negative safety checks */
    if (api->hook_inline(VA_UNSAFE_ADRP, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_UNSAFE)
        neg_mask |= (1u << 0);
    if (api->hook_inline(VA_UNSAFE_CBZ, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_UNSAFE)
        neg_mask |= (1u << 1);
    if (api->hook_inline(VA_GPIO_HW_BL_SITE, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_UNSAFE)
        neg_mask |= (1u << 2);
    if (api->hook_bl(VA_GPIO_READ_PIN, (void *)hk_a_bl, 0, 0) == S5M2_HOOK_ERR_UNSAFE)
        neg_mask |= (1u << 3);
    if (api->hook_inline(0x10F810000ULL, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_GUARDED)
        neg_mask |= (1u << 4);
    if (api->hook_inline(0x11CF3E7F0ULL, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_GUARDED)
        neg_mask |= (1u << 5);
    if (api->hook_inline(0x102A00000ULL, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_GUARDED)
        neg_mask |= (1u << 6);
    if (api->hook_inline(0x102BE0000ULL, (void *)hk_a_inline, 0, 0) == S5M2_HOOK_ERR_GUARDED)
        neg_mask |= (1u << 7);
    tel->neg_guards_ok = neg_mask;
    if (neg_mask != 0xFFu)
        return -7;

    /* Cave allocator test */
    cave_tmp = api->cave_alloc(32u, VA_GPIO_READ_PIN);
    if (cave_tmp == 0ULL || api->cave_free(cave_tmp) != 0)
        return -8;
    tel->cave_test_ok = 1u;

    /* Synchronous 3-node chain + O(1) removal self-test */
    tel->selftest_ok = (u32)run_sync_3node_selftest(tel);
    if (!tel->selftest_ok)
        return -9;

    /* Install persistent live chained hooks (HEAD of chains) */
    if (api->hook_inline(VA_GPIO_READ_PIN, (void *)hk_a_inline, &s_hk_inline,
                         (void **)(void *)&s_next_inline) != 0)
        return -10;
    if (api->hook_bl(VA_GPIO_HW_BL_SITE, (void *)hk_a_bl, &s_hk_bl,
                     (void **)(void *)&s_next_bl) != 0)
        return -11;

    tel->cave_va_0 = decode_b_or_bl_target(VA_GPIO_READ_PIN, *(const volatile u32 *)VA_GPIO_READ_PIN);
    tel->cave_va_1 = decode_b_or_bl_target(VA_GPIO_HW_BL_SITE, *(const volatile u32 *)VA_GPIO_HW_BL_SITE);
    tel->a_init_done = 1u;
    if (api->clean_dcache)
        api->clean_dcache((const void *)tel, (u32)sizeof(*tel));

    s_done = 1u;
    if (api->log_line)
        api->log_line("hooka ok");
    return 0;
}
