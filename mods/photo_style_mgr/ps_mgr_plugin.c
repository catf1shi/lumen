/* mods/photo_style_mgr/ps_mgr_plugin.c -- Single-Writer Photo Style Manager (PS_MGR.LMD).
 *
 * Deployed at \LUMIX\MODS\PS_MGR.LMD (LMOD v2 relocatable) before Photo Style plugins
 * in \LUMIX\MODS\LIST.TXT. Owns all shared firmware touchpoints in 05/06/07/12 once:
 *   - 10 P1.2 chained dynamic hooks (6 in 06_compress_pr, 4 in 07_postboot1)
 *   - Table-driven dynamic code-cave stubs via api->cave_alloc()
 *   - Resident relocated UI/ISP/EXIF/Tone/Color tables in .bss
 *   - Core ABI v6 Guarded-Setting runtime sync + pre-flush deep sweep
 *
 * Exposes s5m2_ps_mgr_api via Core ABI v7 service_register("ps_mgr", ...).
 */
#include "ps_mgr_tables.h"

#define VA_FN_SET_PHOTO_STYLE 0x11CFA85A0ULL
#define VA_FN_SET_EEP_PS      0x11CFA2AE0ULL
#define VA_FN_IS_VIDEO_MODE   0x11D008240ULL
#define G_CUR_LANG_VA         0x1212D91B0ULL

#define OFF06_R2Y_V2_B        0x00814690ULL
#define R2Y_V2_B_ORIG         0x17FFF7BFu
#define OFF06_R2Y_JTAB_BASE   0x01E70FD0ULL
#define OFF06_TONE_MAP_BASE   0x01CF98A0ULL

typedef u64 (*fn_elig_t)(u64 style_id, u64 a1, u64 a2, u64 a3);
typedef u32 (*fn_pred_t)(u32 style_id);
typedef u32 (*fn_exif_t)(u16 *out0, u16 *out1, u32 style_id, u64 a3);
typedef u64 (*fn_set_ps_t)(u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5, u64 a6, u64 a7);
typedef u32 (*fn_str_char_t)(u32 rid, u32 idx);
typedef const u16 *(*fn_str_ptr_t)(u32 rid);
typedef u64 (*fn_glyph_load_t)(u32 gid, u32 op, u64 a2, u64 a3);
typedef u32 (*fn_is_vid_t)(void);

struct ps_registered_style {
    struct s5m2_ps_desc desc;
    u32 color_idx;
    u32 tone_case_id;
    u32 active;
    u32 icon_start, icon_size;
    u64 path_a_stub;
    const struct s5m2_ps_desc *source;
    u32 owner;
    u16 original_jump;
    u16 exif_row;
};

static const struct s5m2_core_api *s_api = 0;
static u32 s_installed = 0u;
static u32 s_style_count = 0u;
static struct ps_registered_style s_styles[S5M2_PS_MAX_STYLES];

/* Runtime tables referenced directly by P1.2 handlers & mid-function caves */
static u32 s_tone_max_id = 0x5Eu;
static u32 s_tone_next_desc = 0x5Fu;
static u32 s_tone_next_case = 0x24u;
static struct ps_tone_case_rec s_tone_cases[S5M2_PS_MAX_STYLES];
static u32 s_exif_tab_cnt = 26u;
static u32 s_next_color_idx = COLOR_TAB_STOCK_CNT;
static struct ps_pathb_tables s_pathb;
static u64 s_sync_mask = 0x400019400ULL;
static u16 s_r2y_blk_tab[COLOR_TAB_CAP];
static struct ps_pedestal_rec s_pedestal_tab[64];
static u16 s_exp_shift_tab[64];
static u64 s_cinelike_mask = 0ULL;
static u64 s_vlog_mask = 0ULL;
static u64 s_show_bypass_mask = 0ULL;

/* P1.2 original next-callee pointers and hook handles */
static fn_elig_t       s_orig_elig = 0;
static fn_pred_t       s_orig_is_cl06 = 0;
static fn_pred_t       s_orig_is_vl06 = 0;
static fn_exif_t       s_orig_exif = 0;
static fn_set_ps_t     s_orig_set_ps = 0;
static fn_set_ps_t     s_orig_set_eep_ps = 0;
static fn_str_char_t   s_orig_str_char = 0;
static fn_str_ptr_t    s_orig_str_ptr = 0;
static fn_glyph_load_t s_orig_glyph_load = 0;
static fn_pred_t       s_orig_is_cl07 = 0;

static u32 s_hk_handles[10];

static int find_style_index(u16 style_id)
{
    u32 i;
    for (i = 0u; i < s_style_count; i++) {
        if (s_styles[i].desc.style_id == style_id)
            return (int)i;
    }
    return -1;
}

static const struct ps_registered_style *find_style_by_title_rid(u32 rid)
{
    u32 i;
    u16 r16 = (u16)(rid & 0xFFFFu);
    for (i = 0u; i < s_style_count; i++) {
        if (s_styles[i].active && s_styles[i].desc.rid_title == r16)
            return &s_styles[i];
    }
    return 0;
}

static int is_registered_gid(u16 gid)
{
    u32 i;
    for (i = 0u; i < s_style_count; i++) {
        const struct s5m2_ps_desc *d;
        if (!s_styles[i].active)
            continue;
        d = &s_styles[i].desc;
        if (gid == d->gid_small || gid == d->gid_large ||
            (d->gid_small_fr != 0u && gid == d->gid_small_fr) ||
            (d->gid_large_fr != 0u && gid == d->gid_large_fr) ||
            (d->gid_qmenu != 0u && gid == d->gid_qmenu))
            return 1;
    }
    return 0;
}

/* ---- 10 P1.2 Chained Dynamic Hook Handlers ---- */

static u64 hk_elig(u64 style_id, u64 a1, u64 a2, u64 a3)
{
    u32 i;
    u16 sid = (u16)(style_id & 0xFFFFu);
    for (i = 0u; i < s_style_count; i++) {
        if (s_styles[i].active && s_styles[i].desc.style_id == sid) {
            style_id = (u64)s_styles[i].desc.elig_proxy_id;
            break;
        }
    }
    return s_orig_elig ? s_orig_elig(style_id, a1, a2, a3) : 0ULL;
}

static u32 hk_is_cinelike_06(u32 style_id)
{
    if (style_id < 64u && ((s_cinelike_mask >> style_id) & 1ULL) != 0ULL)
        return 1u;
    return s_orig_is_cl06 ? s_orig_is_cl06(style_id) : 0u;
}

static u32 hk_is_vlog_06(u32 style_id)
{
    if (style_id < 64u && ((s_vlog_mask >> style_id) & 1ULL) != 0ULL)
        return 1u;
    return s_orig_is_vl06 ? s_orig_is_vl06(style_id) : 0u;
}

static u32 hk_exif_writer(u16 *out0, u16 *out1, u32 style_id, u64 a3)
{
    u32 i;
    u16 sid = (u16)(style_id & 0xFFu);
    for (i = 0u; i < s_style_count; i++) {
        if (s_styles[i].active && s_styles[i].desc.style_id == sid) {
            u16 code = s_styles[i].desc.exif_code;
            if (out0)
                *out0 = code;
            if (out1)
                *out1 = code;
            return (u32)code;
        }
    }
    return s_orig_exif ? s_orig_exif(out0, out1, style_id, a3) : 0u;
}

static u64 hk_set_photo_style(u64 a0, u64 a1, u64 a2, u64 a3,
                              u64 a4, u64 a5, u64 a6, u64 a7)
{
    u64 rc = s_orig_set_ps ? s_orig_set_ps(a0, a1, a2, a3, a4, a5, a6, a7) : 0ULL;
    if (s_api && s_api->guarded_setting_sync)
        (void)s_api->guarded_setting_sync(0);
    return rc;
}

static u64 hk_set_eep_photo_style(u64 a0, u64 a1, u64 a2, u64 a3,
                                  u64 a4, u64 a5, u64 a6, u64 a7)
{
    u64 rc = s_orig_set_eep_ps ? s_orig_set_eep_ps(a0, a1, a2, a3, a4, a5, a6, a7) : 0ULL;
    if (s_api && s_api->guarded_setting_sync)
        (void)s_api->guarded_setting_sync(0);
    return rc;
}

static u32 hk_str_char(u32 rid, u32 idx)
{
    const struct ps_registered_style *st = find_style_by_title_rid(rid);
    if (st) {
        const struct s5m2_ps_title_desc *t = &st->desc.title;
        u32 pos = idx & 0xFFu;
        if (t->lang_off && t->lang_len) {
            u8 lang = *(const volatile u8 *)G_CUR_LANG_VA;
            if (lang >= 29u)
                lang = 1u;
            if (pos >= t->lang_len[lang])
                return 0u;
            return (u32)t->pool[t->lang_off[lang] + pos];
        }
        if (pos >= t->universal_len)
            return 0u;
        return (u32)t->pool[pos];
    }
    return s_orig_str_char ? s_orig_str_char(rid, idx) : 0u;
}

static const u16 *hk_str_ptr(u32 rid)
{
    const struct ps_registered_style *st = find_style_by_title_rid(rid);
    if (st) {
        const struct s5m2_ps_title_desc *t = &st->desc.title;
        if (t->lang_off) {
            u8 lang = *(const volatile u8 *)G_CUR_LANG_VA;
            if (lang >= 29u)
                lang = 1u;
            return &t->pool[t->lang_off[lang]];
        }
        return t->pool;
    }
    return s_orig_str_ptr ? s_orig_str_ptr(rid) : 0;
}

static u64 hk_glyph_load(u32 gid, u32 op, u64 a2, u64 a3)
{
    if ((op & 0xFFu) != 3u && is_registered_gid((u16)(gid & 0xFFFFu)))
        return 0ULL;
    return s_orig_glyph_load ? s_orig_glyph_load(gid, op, a2, a3) : 0ULL;
}

static u32 hk_is_cinelike_07(u32 raw_id)
{
    u32 id = raw_id & 0xFFu;
    if (id < 64u && ((s_cinelike_mask >> id) & 1ULL) != 0ULL)
        return 1u;
    return s_orig_is_cl07 ? s_orig_is_cl07(raw_id) : 0u;
}

static int install_p12_hooks(const struct s5m2_core_api *api)
{
    struct { u64 target; void *handler; void **orig_out; } hooks[10] = {
        { BASE06 + OFF06_ELIG_HOOK,      (void *)hk_elig,               (void **)&s_orig_elig },
        { BASE06 + OFF06_IS_CINELIKE,    (void *)hk_is_cinelike_06,     (void **)&s_orig_is_cl06 },
        { BASE06 + OFF06_IS_VLOG,        (void *)hk_is_vlog_06,         (void **)&s_orig_is_vl06 },
        { BASE06 + OFF06_EXIF_FN,        (void *)hk_exif_writer,        (void **)&s_orig_exif },
        { VA_FN_SET_PHOTO_STYLE,         (void *)hk_set_photo_style,    (void **)&s_orig_set_ps },
        { VA_FN_SET_EEP_PS,              (void *)hk_set_eep_photo_style,(void **)&s_orig_set_eep_ps },
        { BASE07 + OFF07_STR_CHAR_FN,    (void *)hk_str_char,           (void **)&s_orig_str_char },
        { BASE07 + OFF07_STR_PTR_FN,     (void *)hk_str_ptr,            (void **)&s_orig_str_ptr },
        { BASE07 + OFF07_GLYPH_LOAD_FN,  (void *)hk_glyph_load,         (void **)&s_orig_glyph_load },
        { BASE07 + OFF07_IS_CINELIKE,    (void *)hk_is_cinelike_07,     (void **)&s_orig_is_cl07 },
    };
    u32 i;
    for (i = 0u; i < 10u; i++) {
        if (s_hk_handles[i] == 0u) {
            int rc = api->hook_inline(hooks[i].target, hooks[i].handler,
                                      &s_hk_handles[i], hooks[i].orig_out);
            if (rc != 0)
                return -400 - (int)i;
        }
    }
    return 0;
}

/* ---- Shared HLG Exclusion, GBASE5 Icon Binding & Guarded-Setting Lifecycle ---- */

static int apply_hlg_exclusion_once(const struct s5m2_core_api *api)
{
    static const struct { u32 off; u8 rn; u8 old_imm; u8 new_imm; } k_hlg[8] = {
        { 0x56BDF4u,  1u, 0x0Au, 0x09u }, { 0x56BE18u, 19u, 0x0Bu, 0x0Au },
        { 0x56C110u,  0u, 0x0Au, 0x09u }, { 0x56C15Cu,  0u, 0x0Au, 0x09u },
        { 0x56C224u,  0u, 0x0Bu, 0x0Au }, { 0x56C234u,  1u, 0x0Au, 0x09u },
        { 0x8A91DCu,  0u, 0x0Au, 0x09u }, { 0x8A930Cu,  1u, 0x0Au, 0x09u },
    };
    u32 i;
    for (i = 0u; i < 8u; i++) {
        if (rd32(BASE06 + k_hlg[i].off) == enc_cmp_imm(k_hlg[i].rn, k_hlg[i].new_imm))
            continue;
        if (api->patch_u32(BASE06 + k_hlg[i].off,
                           enc_cmp_imm(k_hlg[i].rn, k_hlg[i].old_imm),
                           enc_cmp_imm(k_hlg[i].rn, k_hlg[i].new_imm)) != 0)
            return -601;
    }
    if (rd32(BASE07 + OFF07_HLG_CHECK) != enc_cmp_imm(1u, 0x09u) &&
        api->patch_u32(BASE07 + OFF07_HLG_CHECK,
                       enc_cmp_imm(1u, 0x0Au), enc_cmp_imm(1u, 0x09u)) != 0)
        return -602;
    return 0;
}

static int bind_gbase5_slot(const struct s5m2_core_api *api, u16 gid, u64 buf_va, u64 meta_va)
{
    u8 old16[16], new16[16];
    u64 gva;
    if (gid == 0u)
        return 0;
    gva = BASE07 + OFF07_GBASE5 + (u64)gid * 16ULL;
    if (rd64(gva) == buf_va && rd64(gva + 8) == meta_va)
        return 0;
    copy_from_dram(old16, gva, 16u);
    wr64_buf(new16 + 0u, buf_va);
    wr64_buf(new16 + 8u, meta_va);
    return api->patch_bytes(gva, old16, new16, 16u);
}

static int install_r2y_path_a(const struct s5m2_core_api *api, const struct s5m2_ps_desc *d,
                              struct ps_registered_style *st)
{
    u8 code[16];
    u64 jbase = BASE06 + OFF06_R2Y_JBASE;
    u64 jslot = BASE06 + OFF06_R2Y_JTAB_BASE + (u64)d->style_id * 2ULL;
    u64 target, cube_va = (u64)d->r2y_lut_17, stub;
    i64 word_off;
    u16 orig_slot;

    if ((d->flags & S5M2_PS_FLAG_R2Y_PATH_V2) != 0u) {
        u32 raw_b = rd32(BASE06 + OFF06_R2Y_V2_B);
        int off_b = (int)(raw_b & 0x03FFFFFFu);
        if (off_b & (1 << 25))
            off_b -= (1 << 26);
        target = BASE06 + (u64)((i64)OFF06_R2Y_V2_B + 4 * off_b);
    } else {
        target = BASE06 + OFF06_R2Y_VLOG_MERGE;
    }

    orig_slot = rd16(jslot);
    stub = st->path_a_stub;
    if (!stub || orig_slot == st->original_jump) {
        st->original_jump = orig_slot;
        stub = api->cave_alloc(16u, jbase);
    } else if (jbase + (i64)(short)orig_slot * 4 != stub) {
        return -612;
    }
    if (stub == 0ULL)
        return -610;
    word_off = ((i64)stub - (i64)jbase) / 4;
    if (word_off < -32768 || word_off > 32767)
        return -611;

    wr32_buf(code + 0u, enc_adrp(stub + 0ULL, cube_va, 20u));
    wr32_buf(code + 4u, enc_add_imm(20u, 20u, (u32)(cube_va & 0xFFFu), 1));
    wr32_buf(code + 8u, enc_b(stub + 8ULL, target));
    copy_local((u8 *)stub, code, 12u);
    api->flush_icache((const void *)stub, 12u);

    st->path_a_stub = stub;
    if (orig_slot == (u16)word_off)
        return 0;
    return api->patch_u16(jslot, orig_slot, (u16)word_off);
}

static int reg_ps_u8(const struct s5m2_core_api *api, const char *kv_key,
                     u64 eep_va, u64 live_va, u16 custom_val, u32 fallback_val, u32 flags)
{
    struct s5m2_guarded_setting gs;
    gs.kv_key = kv_key;
    gs.eep_va = eep_va;
    gs.live_va = live_va;
    gs.width = 1u;
    gs.preserve_mask = 0u;
    gs.custom_val = (u32)custom_val;
    gs.fallback_val = fallback_val;
    gs.flags = flags;
    return api->register_guarded_setting(&gs);
}

static void setup_guarded_settings_for(u16 style_id, const char *log_name)
{
    const struct s5m2_core_api *api = s_api;
    int rc_main, rc_vidsep;

    if (!api || api->api_ver < 6u || !api->register_guarded_setting)
        return;

    rc_main = reg_ps_u8(api, "gs_ps_main", 0x10F81F0CBULL, 0ULL,
                        style_id, 0x00u, S5M2_GS_FLAG_RESTORE_ON_BOOT);
    rc_vidsep = reg_ps_u8(api, "gs_ps_vidsep", 0x10F81F6B5ULL, 0ULL,
                          style_id, 0x00u, S5M2_GS_FLAG_RESTORE_ON_BOOT);
    (void)reg_ps_u8(api, "gs_ps_ia", 0x10F82048DULL, 0ULL,
                    style_id, 0x00u, S5M2_GS_FLAG_RESTORE_ON_BOOT);
    (void)reg_ps_u8(api, "gs_ps_flt", 0x10F81F0CCULL, 0ULL,
                    style_id, 0x00u, S5M2_GS_FLAG_RESTORE_ON_BOOT);
    (void)reg_ps_u8(api, "gs_ps_lut_p", 0x10F8200EFULL, 0ULL,
                    style_id, 0x0Au, S5M2_GS_FLAG_RESTORE_ON_BOOT);
    (void)reg_ps_u8(api, "gs_ps_lut_v", 0x10F8200F0ULL, 0ULL,
                    style_id, 0x0Au, S5M2_GS_FLAG_RESTORE_ON_BOOT);

    (void)reg_ps_u8(api, "gs_ps_live_sel", 0ULL, 0x11608D9ECULL,
                    style_id, 0x00u, S5M2_GS_FLAG_LIVE_ONLY);
    (void)reg_ps_u8(api, "gs_ps_live_eff", 0ULL, 0x11608D9F7ULL,
                    style_id, 0x00u, S5M2_GS_FLAG_LIVE_ONLY);
    (void)reg_ps_u8(api, "gs_ps_live_cac", 0ULL, 0x116091ADFULL,
                    style_id, 0x00u, S5M2_GS_FLAG_LIVE_ONLY);
    (void)reg_ps_u8(api, "gs_ps_live_v2", 0ULL, 0x116090E08ULL,
                    style_id, 0x00u, S5M2_GS_FLAG_LIVE_ONLY);

    if (rc_main == S5M2_GS_RESTORED || rc_vidsep == S5M2_GS_RESTORED) {
        u32 is_vid = (((fn_is_vid_t)VA_FN_IS_VIDEO_MODE)() & 0xFFu) != 0u;
        u32 vid_sep = (*(const volatile u8 *)(0x11608CBE0ULL + 0x5D11ULL)) == 1u;
        u32 use_vid = (is_vid && vid_sep) ? 1u : 0u;
        if ((rc_main == S5M2_GS_RESTORED && !use_vid) ||
            (rc_vidsep == S5M2_GS_RESTORED && use_vid)) {
            static const u64 k_live_vas[4] = {
                0x11608D9ECULL, 0x11608D9F7ULL, 0x116091ADFULL, 0x116090E08ULL,
            };
            u32 k;
            for (k = 0u; k < 4u; k++) {
                *(volatile u8 *)k_live_vas[k] = (u8)style_id;
                clean_dcache_line(k_live_vas[k]);
            }
            if (use_vid) {
                *(volatile u8 *)0x1160920C9ULL = (u8)style_id;
                clean_dcache_line(0x1160920C9ULL);
            }
            if (api->log_line && log_name)
                api->log_line(log_name);
        }
    }
}

static void record_style_kv(const struct s5m2_core_api *api, const struct s5m2_ps_desc *d)
{
    u32 boots = 0u;
    if (api->kv_get_u32("boot_cnt", &boots) != 0)
        boots = 0u;
    (void)api->kv_set_u32("boot_cnt", boots + 1u);
    (void)api->kv_set_u32("enabled", 1u);
    (void)api->kv_set_u32("style_id", (u32)d->style_id);
    (void)api->kv_set_u32("rid_title", (u32)d->rid_title);
    (void)api->kv_set_u32("rid_sm", (u32)d->rid_small);
    (void)api->kv_set_u32("rid_lg", (u32)d->rid_large);
    (void)api->kv_flush();
}

/* ---- Style Registration Service Implementation ---- */

/* Reuse menu, tone, color and icon storage across owner generations. No pointer
 * into the departing child is read to locate its replacement. */
static int icon_region(u32 slot, u32 size, u32 *offset)
{
    u32 pos = 0, i;
    for (i = 0; i < s_style_count; i++) {
        const struct ps_registered_style *other = &s_styles[i];
        if (i != slot && pos < other->icon_start + other->icon_size &&
            pos + size > other->icon_start) {
            pos = other->icon_start + other->icon_size;
            i = (u32)-1;
        }
    }
    if (size > ICON_POOL_CAP || pos > ICON_POOL_CAP - size)
        return -1;
    *offset = pos;
    return 0;
}

static int cache_key_for(const struct s5m2_ps_desc *d, u32 *key)
{
    u32 i, id = d->r2y_pathb_cache_id;
    if (!id && !(d->flags & S5M2_PS_FLAG_PATHB_LUT)) {
        *key = 0;
        return 0;
    }
    if (!d->color_rec_424 || d->r2y_lut_size != 3u * 0x4CC4u)
        return -1;
    if (!id) {
        id = 0x10100u + d->style_id;
        if (d->style_id == 0x1D)
            id = 0x10013u;
        if (d->style_id == 0x1F)
            id = 0x10014u;
    }
    if (id < 0x10013u || id > 0x1FFFFu ||
        (id == 0x10013u) != (d->style_id == 0x1Du) ||
        (id == 0x10014u) != (d->style_id == 0x1Fu))
        return -1;
    for (i = 0; i < s_style_count; i++)
        if (s_styles[i].desc.style_id != d->style_id && s_styles[i].desc.r2y_pathb_cache_id == id)
            return -1;
    *key = id;
    return 0;
}

static void flush_isp_tables(const struct s5m2_core_api *api)
{
    api->clean_dcache(&s_pathb, sizeof(s_pathb));
    api->clean_dcache(s_tone_cases, sizeof(s_tone_cases));
    api->clean_dcache(s_r2y_blk_tab, sizeof(s_r2y_blk_tab));
    api->clean_dcache(s_pedestal_tab, sizeof(s_pedestal_tab));
    api->clean_dcache(s_exp_shift_tab, sizeof(s_exp_shift_tab));
    api->clean_dcache(&s_cinelike_mask, sizeof(s_cinelike_mask));
    api->clean_dcache(&s_vlog_mask, sizeof(s_vlog_mask));
    api->clean_dcache(&s_sync_mask, sizeof(s_sync_mask));
    api->clean_dcache(&s_show_bypass_mask, sizeof(s_show_bypass_mask));
}

static void ps_mgr_detach_style(const struct s5m2_ps_desc *desc, u32 owner)
{
    u16 sid = desc->style_id;
    int idx = find_style_index(sid);
    if (idx < 0)
        return;
    struct ps_registered_style *st = &s_styles[idx];
    if (st->source != desc || st->owner != owner)
        return;
    st->active = 0;
    st->source = 0;
    st->path_a_stub = 0;
    u64 bit = 1ULL << sid;
    s_sync_mask &= ~bit;
    s_cinelike_mask &= ~bit;
    s_vlog_mask &= ~bit;
    s_show_bypass_mask &= ~bit;
    s_exp_shift_tab[sid] = 0;
    s_pedestal_tab[sid].enable = 0;
    if (st->color_idx >= COLOR_TAB_STOCK_CNT) {
        s_pathb.cubes[st->color_idx] = 0;
        s_pathb.cache_ids[st->color_idx] = 0;
        s_pathb.log_params[st->color_idx] = 0;
        s_r2y_blk_tab[st->color_idx] = 0;
    }
    if (st->tone_case_id) {
        struct ps_tone_case_rec *tc = &s_tone_cases[st->tone_case_id - 0x24];
        u32 size = st->desc.tone.mode == S5M2_PS_TONE_4LEVEL_CINELIKE ? 4 * 0x48 : 0x48;
        u8 *rows = s_tone_desc + tc->base_desc * 0x48;
        tc->mode = 0;
        zero_local(rows, size);
        s_api->clean_dcache(rows, size);
    }
    /* Keep only scalar identity/shape for reusing reserved slots. */
    u32 mode = st->desc.tone.mode;
    zero_local((u8 *)&st->desc.title, sizeof(st->desc) - __builtin_offsetof(struct s5m2_ps_desc, title));
    st->desc.tone.mode = mode;
    st->desc.log_name = 0;
    st->desc.r2y_lut_17 = 0;
    st->desc.color_rec_424 = 0;
    s_api->clean_dcache(st, sizeof(*st));
    flush_isp_tables(s_api);
}

static int ps_mgr_register_style(const struct s5m2_ps_desc *desc)
{
    const struct s5m2_core_api *api = s_api;
    struct ps_registered_style *st;
    u64 sm_buf, sm_meta, lg_buf, lg_meta, qm_buf, qm_meta;
    u32 color_idx = 0x10u, case_id = 0u, j, k, i;
    int existing;
    u32 slot, icon_bytes, cursor, key;

    if (!api || !s_installed || !desc || desc->struct_size != sizeof(*desc))
        return -1;
    if (desc->style_id == 0u || desc->style_id >= 64u || !desc->r2y_lut_17 || !desc->title.pool)
        return -2;

    existing = find_style_index(desc->style_id);
    if (existing < 0 && find_u16_tab_row(s_main_tab, 16, MAIN_TAB_CAP, desc->style_id))
        return -608; /* never adopt a stock style */
    if (existing < 0 && s_style_count >= S5M2_PS_MAX_STYLES)
        return -3;

    int new_generation = existing < 0 || !s_styles[existing].active ||
                         s_styles[existing].source != desc || s_styles[existing].owner != api->owner_slot;
    slot = existing < 0 ? s_style_count : (u32)existing;
    st = &s_styles[slot];
    if (cache_key_for(desc, &key))
        return -604;
    if (existing >= 0 && (st->desc.tone.mode != desc->tone.mode ||
        (st->color_idx >= COLOR_TAB_STOCK_CNT) != (desc->color_rec_424 != 0) ||
        st->desc.exif_code != desc->exif_code))
        return -605;
    icon_bytes = fmt11_size(&desc->icon_small) + fmt11_size(&desc->icon_large);
    if (desc->icon_qmenu.w)
        icon_bytes += fmt11_size(&desc->icon_qmenu);
    if (icon_region(slot, icon_bytes, &cursor))
        return -620;
    u32 icon_start = cursor;

    u32 levels = 0, base_desc = s_tone_next_desc;
    if (desc->tone.mode == S5M2_PS_TONE_4LEVEL_CINELIKE)
        levels = 4;
    else if (desc->tone.mode == S5M2_PS_TONE_SINGLE_LOG)
        levels = 1;
    if (existing < 0 && (s_exif_tab_cnt + 2 > EXIF_TAB_CAP ||
        (desc->color_rec_424 && s_next_color_idx >= COLOR_TAB_CAP)))
        return -624;
    if (levels) {
        case_id = existing < 0 ? s_tone_next_case : st->tone_case_id;
        if (existing >= 0)
            base_desc = s_tone_cases[case_id - 0x24].base_desc;
        if (!desc->tone.curves_blob || (levels == 4 && !desc->tone.tone_map_4x8) ||
            base_desc + levels > TONE_DESC_CAP || case_id - 0x24 >= S5M2_PS_MAX_STYLES)
            return -625;
    }

    /* LIST order can change while the previous owner is still resident. Transfer
     * its dedicated firmware entries first. A later Core unload of that owner
     * must neither undo the new bindings nor reclaim their Path A cave. */
    if (existing >= 0 && st->active && st->owner != api->owner_slot) {
        if (!(st->desc.flags & S5M2_PS_FLAG_DEDICATED_OWNER) || !api->rollback_owner)
            return -606;
        for (i = 0; i < s_style_count; i++)
            if (i != slot && s_styles[i].active && s_styles[i].owner == st->owner)
                return -606;
        if (api->rollback_owner(st->owner) < 0)
            return -607;
        ps_mgr_detach_style(st->source, st->owner);
    }
    if (levels) {
        u16 tm = desc->tone_map_idx ? desc->tone_map_idx : (u16)(desc->style_id - 1);
        u64 va = BASE06 + OFF06_TONE_MAP_BASE + tm;
        if (*(const volatile u8 *)va != case_id + 1 &&
            api->patch_u8(va, 0x10, (u8)(case_id + 1)) != 0)
            return -626;
    }

    /* Build resident OpenVG fmt=11 icons and bind GBASE5 slots */
    if (alloc_fmt11_icon(api, &desc->icon_small, &cursor, &sm_buf, &sm_meta) != 0 ||
        alloc_fmt11_icon(api, &desc->icon_large, &cursor, &lg_buf, &lg_meta) != 0)
        return -620;
    if (desc->icon_qmenu.w != 0u) {
        if (alloc_fmt11_icon(api, &desc->icon_qmenu, &cursor, &qm_buf, &qm_meta) != 0)
            return -621;
    } else {
        qm_buf = sm_buf;
        qm_meta = sm_meta;
    }
    if (bind_gbase5_slot(api, desc->gid_small, sm_buf, sm_meta) != 0 ||
        bind_gbase5_slot(api, desc->gid_small_fr, sm_buf, sm_meta) != 0 ||
        bind_gbase5_slot(api, desc->gid_large, lg_buf, lg_meta) != 0 ||
        bind_gbase5_slot(api, desc->gid_large_fr, lg_buf, lg_meta) != 0 ||
        bind_gbase5_slot(api, desc->gid_qmenu, qm_buf, qm_meta) != 0)
        return -622;

    /* R2Y Path A cave + jump table slot */
    if (install_r2y_path_a(api, desc, st) != 0)
        return -623;

    if ((desc->flags & S5M2_PS_FLAG_EXCLUDE_HLG) != 0u) {
        if (apply_hlg_exclusion_once(api) != 0)
            return -629;
    }

    /* Populate shared 05/06/07/12 Photo Style & Q.Menu tables */
    {
        int ins_before = (desc->flags & S5M2_PS_FLAG_INSERT_BEFORE) != 0u;
        if (insert_style_row(s_main_tab, MAIN_TAB_CAP, desc->anchor_style_id, desc->style_id, ins_before) != 0 ||
            insert_style_row(s_short_tab, SHORT_TAB_CAP, desc->anchor_style_id, desc->style_id, ins_before) != 0)
            return -630;
    }


    {
        const u16 u16_rids[6] = {
            desc->rid_large, desc->rid_small, desc->rid_large,
            desc->rid_title, desc->rid_small, desc->rid_small,
        };
        u8 row4[4], row6[6], row8[8], row12[12], row64[64];
        const u8 *tpl;

        for (i = 0u; i < 6u; i++) {
            wr16_buf(row4 + 0u, desc->style_id);
            wr16_buf(row4 + 2u, u16_rids[i]);
            if (append_u16_tab_row(s_u16_tabs[i], 4u, UI_SMALL_CAP, row4) != 0)
                return -632;
        }

        tpl = find_u16_tab_row(s_parent_tab, 0x20u, UI_SMALL_CAP, desc->parent_template_id);
        if (!tpl)
            return -633;
        copy_local(row64, tpl, 0x20u);
        wr16_buf(row64 + 0u, desc->style_id);
        wr16_buf(row64 + 2u, desc->rid_small);
        if (append_u16_tab_row(s_parent_tab, 0x20u, UI_SMALL_CAP, row64) != 0)
            return -634;

        wr32_buf(row12 + 0u, (u32)desc->exif_code);
        wr16_buf(row12 + 4u, desc->rid_small);
        wr16_buf(row12 + 6u, desc->rid_small);
        wr16_buf(row12 + 8u, 0xFFFFu);
        wr16_buf(row12 + 10u, 0u);
        if (append_u32_tab_row(s_pb_tabs[0], 12u, 36u, row12) != 0)
            return -635;

        wr32_buf(row12 + 0u, (u32)desc->exif_code);
        wr16_buf(row12 + 4u, 0xFFFFu);
        wr16_buf(row12 + 6u, desc->rid_title);
        wr16_buf(row12 + 8u, 0xFFFFu);
        wr16_buf(row12 + 10u, 0u);
        if (append_u32_tab_row(s_pb_tabs[1], 12u, 36u, row12) != 0)
            return -636;

        for (i = 0u; i < 2u; i++) {
            wr16_buf(row6 + 0u, desc->style_id);
            wr16_buf(row6 + 2u, (i == 0u) ? desc->rid_large : desc->rid_small);
            wr16_buf(row6 + 4u, desc->rid_title);
            if (append_u16_tab_row(s_info_tabs[i], 6u, UI_SMALL_CAP, row6) != 0)
                return -637;
        }

        wr16_buf(row8 + 0u, desc->style_id);
        wr16_buf(row8 + 2u, desc->rid_small);
        wr16_buf(row8 + 4u, desc->rid_title);
        wr16_buf(row8 + 6u, 0x0402u);
        if (append_u16_tab_row(s_qmenu_grid_tab, 8u, UI_SMALL_CAP, row8) != 0)
            return -638;

        wr16_buf(row4 + 0u, desc->style_id);
        wr16_buf(row4 + 2u, desc->rid_title);
        if (append_u16_tab_row(s_qmenu_title_tab, 4u, UI_SMALL_CAP, row4) != 0)
            return -639;

        wr16_buf(row4 + 0u, desc->style_id);
        wr16_buf(row4 + 2u, desc->rid_small);
        if (append_u16_tab_row(s_pb12_sm_tab, 4u, 36u, row4) != 0)
            return -640;

        tpl = find_u16_tab_row(s_q_title64_tab, 64u, UI_SMALL_CAP, desc->parent_template_id);
        if (!tpl)
            return -641;
        copy_local(row64, tpl, 64u);
        wr16_buf(row64 + 0x00u, desc->style_id);
        wr16_buf(row64 + 0x20u, desc->rid_title);
        if (append_u16_tab_row(s_q_title64_tab, 64u, UI_SMALL_CAP, row64) != 0)
            return -642;

        tpl = find_u16_tab_row(s_q_icon64_tab, 64u, UI_SMALL_CAP, desc->parent_template_id);
        if (!tpl)
            return -643;
        copy_local(row64, tpl, 64u);
        wr16_buf(row64 + 0x00u, desc->style_id);
        wr16_buf(row64 + 0x10u, desc->rid_qmenu ? desc->rid_qmenu : desc->rid_small);
        if (append_u16_tab_row(s_q_icon64_tab, 64u, UI_SMALL_CAP, row64) != 0)
            return -644;

        wr16_buf(row8 + 0u, desc->style_id);
        wr16_buf(row8 + 2u, 0x02BCu);
        wr16_buf(row8 + 4u, desc->rid_title);
        wr16_buf(row8 + 6u, 0xFFFFu);
        if (append_u16_tab_row(s_q_lbl8_tab, 8u, UI_SMALL_CAP, row8) != 0)
            return -645;
    }

    if (existing < 0) {
        st->exif_row = (u16)s_exif_tab_cnt++;
        wr32_buf(s_exif_style_tab + s_exif_tab_cnt * 4u, 0);
    }
    wr16_buf(s_exif_style_tab + st->exif_row * 4u, desc->style_id);
    wr16_buf(s_exif_style_tab + st->exif_row * 4u + 2, desc->exif_code);

    /* Optional 0x424 color table record & R2Y Path B registration */
    if (desc->color_rec_424) {
        color_idx = existing >= 0 ? st->color_idx : s_next_color_idx++;
        copy_local(s_color_tab + color_idx * COLOR_REC_SIZE, desc->color_rec_424, COLOR_REC_SIZE);
        api->clean_dcache(s_color_tab + color_idx * COLOR_REC_SIZE, COLOR_REC_SIZE);
        s_pathb.cubes[color_idx] = key ? (u64)desc->r2y_lut_17 : 0;
        s_pathb.cache_ids[color_idx] = key;
        s_pathb.log_params[color_idx] = (desc->flags & S5M2_PS_FLAG_LOG_PARAMS) != 0;
        s_r2y_blk_tab[color_idx] = desc->r2y_blk_offset;
    }

    if (levels) {
        for (j = 0; j < levels; j++) {
            u32 did = base_desc + j;
            u8 *row = &s_tone_desc[did * 0x48u];
            wr32_buf(row, did);
            wr32_buf(row + 4, 0);
            for (k = 0; k < 8; k++) {
                int curve = levels == 4 ? desc->tone.tone_map_4x8[j * 8 + k] : (k ? -1 : 0);
                u64 va = 0;
                if (curve >= 0 && (u32)curve < desc->tone.curve_count)
                    va = (u64)(desc->tone.curves_blob + (u32)curve * desc->tone.curve_size);
                wr64_buf(row + 8 + k * 8, va);
            }
        }
        if (existing < 0) {
            s_tone_next_desc += levels;
            s_tone_next_case++;
            s_tone_max_id = s_tone_next_desc - 1;
        }
        api->clean_dcache(&s_tone_desc[base_desc * 0x48], levels * 0x48);
        struct ps_tone_case_rec *tc = &s_tone_cases[case_id - 0x24];
        tc->color_idx = (u16)color_idx;
        tc->base_desc = (u16)base_desc;
        tc->mode = (u16)desc->tone.mode;
    }

    /* Update runtime capability bitmasks & ISP per-style tables */
    u64 bit = 1ULL << desc->style_id;
    s_sync_mask |= bit;
    s_cinelike_mask &= ~bit;
    s_vlog_mask &= ~bit;
    s_show_bypass_mask &= ~bit;
    if ((desc->flags & S5M2_PS_FLAG_CINELIKE_DR) != 0u)
        s_cinelike_mask |= (1ULL << desc->style_id);
    if ((desc->flags & S5M2_PS_FLAG_VLOG_FAMILY) != 0u)
        s_vlog_mask |= (1ULL << desc->style_id);
    if ((desc->flags & S5M2_PS_FLAG_BYPASS_SHOW_BIT) != 0u)
        s_show_bypass_mask |= (1ULL << desc->style_id);
    s_exp_shift_tab[desc->style_id] = desc->exp_shift_ev;
    s_pedestal_tab[desc->style_id].enable = desc->pedestal.enable;
    if (desc->pedestal.enable != 0u) {
        s_pedestal_tab[desc->style_id].enable = 1u;
        s_pedestal_tab[desc->style_id].w0 = desc->pedestal.w0;
        s_pedestal_tab[desc->style_id].w1 = desc->pedestal.w1;
        s_pedestal_tab[desc->style_id].w2 = desc->pedestal.w2;
    }

    api->clean_dcache(s_main_tab, sizeof(s_main_tab));
    api->clean_dcache(s_short_tab, sizeof(s_short_tab));
    api->clean_dcache(s_exif_style_tab, sizeof(s_exif_style_tab));
    api->clean_dcache(s_u16_tabs, sizeof(s_u16_tabs));
    api->clean_dcache(s_parent_tab, sizeof(s_parent_tab));
    api->clean_dcache(s_pb_tabs, sizeof(s_pb_tabs));
    api->clean_dcache(s_info_tabs, sizeof(s_info_tabs));
    api->clean_dcache(s_qmenu_grid_tab, sizeof(s_qmenu_grid_tab));
    api->clean_dcache(s_qmenu_title_tab, sizeof(s_qmenu_title_tab));
    api->clean_dcache(s_pb12_sm_tab, sizeof(s_pb12_sm_tab));
    api->clean_dcache(s_q_title64_tab, sizeof(s_q_title64_tab));
    api->clean_dcache(s_q_icon64_tab, sizeof(s_q_icon64_tab));
    api->clean_dcache(s_q_lbl8_tab, sizeof(s_q_lbl8_tab));

    /* Commit active descriptor before P1.2 hooks inspect s_styles[] */
    copy_local((u8 *)&st->desc, (const u8 *)desc, (u32)sizeof(*desc));
    st->icon_start = icon_start;
    st->icon_size = icon_bytes;
    st->source = desc;
    st->owner = api->owner_slot;
    st->desc.r2y_pathb_cache_id = key;
    st->color_idx = color_idx;
    st->tone_case_id = case_id;
    st->active = 1u;
    if (existing < 0)
        s_style_count++;

    api->clean_dcache(s_styles, sizeof(s_styles));
    api->clean_dcache(&s_tone_max_id, 64u);
    api->clean_dcache(&s_exif_tab_cnt, 64u);
    flush_isp_tables(api);

    /* Register caller's Guarded Settings (attributed to caller's owner_slot/namespace) */
    setup_guarded_settings_for(desc->style_id, desc->log_name);
    if (new_generation)
        record_style_kv(api, desc);
    return 0;
}

static struct s5m2_ps_mgr_api s_ps_mgr_api = {
    .magic = S5M2_PS_MGR_MAGIC,
    .api_ver = S5M2_PS_MGR_API_VER,
    .register_style = ps_mgr_register_style,
    .detach_style = ps_mgr_detach_style,
};

static void ps_mgr_on_deinit(u32 reason)
{
    static const u64 k_u8_main_slots[11] = {
        0x10F81F0CBULL, 0x10F81F6B5ULL, 0x10F82048DULL, 0x10F81F0CCULL,
        0x11608D9ECULL, 0x11608D9F7ULL, 0x116091ADFULL, 0x116090E08ULL,
        0x1160920C9ULL, 0x116092EA1ULL, 0x116091AE0ULL,
    };
    static const u64 k_u8_lut_slots[2] = { 0x10F8200EFULL, 0x10F8200F0ULL };
    static const u64 k_my_ps_bases[4] = {
        0x10F81F2F5ULL, 0x10F81F854ULL, 0x10F81F610ULL, 0x10F81F9EFULL,
    };
    u32 s, i, j;

    if (reason != S5M2_DEINIT_PRE_FLUSH && reason != S5M2_DEINIT_POWER_OFF)
        return;

    for (s = 0u; s < s_style_count; s++) {
        u16 sid;
        if (!s_styles[s].active)
            continue;
        sid = s_styles[s].desc.style_id;
        for (i = 0u; i < 11u; i++) {
            volatile u8 *p = (volatile u8 *)k_u8_main_slots[i];
            if (*p == (u8)sid) {
                *p = 0x00u;
                clean_dcache_line(k_u8_main_slots[i]);
            }
        }
        for (i = 0u; i < 2u; i++) {
            volatile u8 *p = (volatile u8 *)k_u8_lut_slots[i];
            if (*p == (u8)sid) {
                *p = 0x0Au;
                clean_dcache_line(k_u8_lut_slots[i]);
            }
        }
        for (j = 0u; j < 4u; j++) {
            for (i = 0u; i < 10u; i++) {
                u64 va = k_my_ps_bases[j] + (u64)i;
                volatile u8 *p = (volatile u8 *)va;
                if (*p == (u8)sid) {
                    *p = 0x0Au;
                    clean_dcache_line(va);
                }
            }
        }
        for (i = 0u; i <= 0x28u; i++) {
            u64 va_g = 0x11608CBE0ULL + 0x114C2ULL + (u64)i * 0x308ULL;
            u64 va_m = 0x110935456ULL + (u64)i * 0x308ULL;
            volatile u16 *pg = (volatile u16 *)va_g;
            volatile u16 *pm = (volatile u16 *)va_m;
            if (*pg == sid) {
                *pg = 0x0Au;
                clean_dcache_line(va_g);
            }
            if (*pm == sid) {
                *pm = 0x0Au;
                clean_dcache_line(va_m);
            }
        }
    }
}

int mod_main(const struct s5m2_core_api *api)
{
    int rc;
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 7u ||
        !api->service_register || !api->hook_inline || !api->cave_alloc)
        return -1;
    s_api = api;

    if (api->register_deinit)
        (void)api->register_deinit(ps_mgr_on_deinit);

    if (s_installed != 0u) {
        rc = verify_05_anchors();
        if (rc == 0) {
            rc = reapply_05_if_needed(api);
            if (rc != 0)
                return rc;
        }
        rc = api->service_register(S5M2_PS_MGR_SERVICE_NAME, &s_ps_mgr_api);
        if (rc != 0)
            return rc;
        if (api->log_line)
            api->log_line("ps_mgr active");
        return 0;
    }

    rc = verify_all_stock_anchors();
    if (rc != 0)
        return rc;

    rc = init_stock_tables(api, &s_tone_max_id, &s_exif_tab_cnt);
    if (rc != 0)
        return rc;

    rc = apply_table_repoints(api);
    if (rc != 0)
        return rc;

    rc = install_p12_hooks(api);
    if (rc != 0)
        return rc;

    rc = install_ps_mid_caves(api,
                              &s_tone_max_id, s_tone_cases, &s_exif_tab_cnt,
                              &s_pathb, &s_sync_mask, s_pedestal_tab,
                              &s_show_bypass_mask, &s_vlog_mask,
                              s_exp_shift_tab, &s_cinelike_mask,
                              s_r2y_blk_tab);
    if (rc != 0)
        return rc;

    s_installed = 1u;
    rc = api->service_register(S5M2_PS_MGR_SERVICE_NAME, &s_ps_mgr_api);
    if (rc != 0)
        return rc;
    if (api->log_line)
        api->log_line("ps_mgr ready");
    return 0;
}
