/* mods/sd_loader/test_hook_b.c -- P1.2 verification plugin B (TAIL of hook chains).
 *
 * Loaded after HOOKA.LMD via LIST.TXT. Exercises:
 *   - Transparent original-instruction fingerprint verification over HOOKA's active hooks
 *   - Tail-chaining hook_inline() + hook_bl() behind HOOKA
 *   - Kind mismatch rejection (-4) when trying hook_bl on an inline-hooked site
 *   - Synchronous invocation of gpio_read_pin(0x89) confirming deterministic
 *     A_pre(1) -> B_pre(2) -> orig -> B_post(3) -> A_post(4) order (0x1234)
 */
#include "../core_api.h"

#define HKTS_MAGIC 0x53544B48u /* "HKTS" */
#define HKTS_OFF   0x100ULL

#define VA_GPIO_READ_PIN   0x11D212970ULL
#define VA_GPIO_HW_BL_SITE 0x11D212AF8ULL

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

static const struct s5m2_core_api *s_api = 0;
static volatile fn_gpio_read_t s_next_inline = 0;
static volatile fn_gpio_hw_read_t s_next_bl = 0;
static u32 s_hk_inline = 0u;
static u32 s_hk_bl = 0u;
static u32 s_done = 0u;

static volatile struct p12_hook_telemetry *get_tel(void)
{
    if (!s_api || s_api->persist_va == 0ULL || s_api->persist_size < HKTS_OFF + sizeof(struct p12_hook_telemetry))
        return 0;
    return (volatile struct p12_hook_telemetry *)(s_api->persist_va + HKTS_OFF);
}

__attribute__((noinline)) static u32 hk_b_inline(u32 pin)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    u32 ret;
    if (tel) {
        tel->b_inline_cnt++;
        if (tel->sync_trace_armed)
            tel->sync_order = (tel->sync_order << 4) | 2u;
    }
    ret = s_next_inline(pin);
    if (tel && tel->sync_trace_armed)
        tel->sync_order = (tel->sync_order << 4) | 3u;
    return ret;
}

__attribute__((noinline)) static u32 hk_b_bl(u32 hw_id, void *out_val)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    if (tel)
        tel->b_bl_cnt++;
    return s_next_bl(hw_id, out_val);
}

static void on_deinit(u32 reason)
{
    volatile struct p12_hook_telemetry *tel = get_tel();
    (void)reason;
    if (tel && reason == S5M2_DEINIT_POWER_OFF) {
        tel->b_deinit_ran++;
        if (s_api && s_api->clean_dcache)
            s_api->clean_dcache((const void *)tel, (u32)sizeof(*tel));
    }
}

int mod_main(const struct s5m2_core_api *api)
{
    static const struct s5m2_insn_fp k_fps[2] = {
        { VA_GPIO_READ_PIN,   0xA9BA53F3u, 0xFFFFFFFFu },
        { VA_GPIO_HW_BL_SITE, 0x9420228Au, 0xFFFFFFFFu },
    };
    volatile struct p12_hook_telemetry *tel;

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 5u)
        return -1;
    if (!api->hook_inline || !api->hook_bl || !api->verify_fingerprints || !api->register_deinit)
        return -2;

    s_api = api;
    if (api->register_deinit(on_deinit) != 0)
        return -3;
    if (s_done)
        return 0;

    tel = get_tel();
    if (!tel || tel->magic != HKTS_MAGIC || !tel->a_init_done)
        return -4;

    /* Must transparently see HOOKA's original instructions even though HOOKA already patched both sites */
    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, k_fps, 2u) != 0)
        return -5;
    tel->fp_b_ok = 1u;

    /* Kind mismatch on inline-hooked site must return S5M2_HOOK_ERR_KIND (-4) */
    if (api->hook_bl(VA_GPIO_READ_PIN, (void *)hk_b_bl, 0, 0) != S5M2_HOOK_ERR_KIND)
        return -6;

    /* Tail-chain behind HOOKA */
    if (api->hook_inline(VA_GPIO_READ_PIN, (void *)hk_b_inline, &s_hk_inline,
                         (void **)(void *)&s_next_inline) != 0)
        return -7;
    if (api->hook_bl(VA_GPIO_HW_BL_SITE, (void *)hk_b_bl, &s_hk_bl,
                     (void **)(void *)&s_next_bl) != 0)
        return -8;

    /* Synchronously call gpio_read_pin(0x89) once to verify A_pre(1)->B_pre(2)->orig->B_post(3)->A_post(4) */
    tel->sync_order = 0u;
    tel->sync_trace_armed = 1u;
    (void)((fn_gpio_read_t)VA_GPIO_READ_PIN)(0x89u);
    tel->sync_trace_armed = 0u;
    if (tel->sync_order != 0x1234u)
        return -9;

    tel->b_init_done = 1u;
    if (api->clean_dcache)
        api->clean_dcache((const void *)tel, (u32)sizeof(*tel));

    s_done = 1u;
    if (api->log_line)
        api->log_line("hookb ok");
    return 0;
}
