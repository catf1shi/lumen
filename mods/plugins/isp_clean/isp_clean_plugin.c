/* mods/isp_clean/isp_clean_plugin.c -- P2.5.1 ISP_CLEAN.LMD (LMOD v2 --reloc).
 *
 * Pure executable code-segment quality & recording-limit plugin built on Core ABI v8:
 *   - Batch 1 (5 stable IQ items): 3DNR Alpha, YNR, EdgeNR, CNR (OTF+OFL), Sharpening (IQ+Setup)
 *   - Batch 2 (5 EXP IQ items): Spatial NR (SPNR0+SPNR1), Hi/Lo Chroma, Skin+R2Y CNR,
 *                               Edge Dot + CRef Edge, 3DNR Weight Max
 *   - Independent (HEAT): 5.9K / 6K 25/30p 30-min recording limit removal
 *
 * Safety invariants:
 *   - ZERO writes to eep_* RAM copies (0x10F810000..0x10F9163FF)
 *   - Startup & per-toggle stock-word verification with a high-contrast diagnostic banner
 *   - Full rollback on DEINIT_POWER_OFF / DEINIT_UNLOAD with zero SD I/O
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#include "../../sd_loader/core_api.h"

#define ISP_ITEM_COUNT   11u
#define ISP_IQ_COUNT     10u
#define ISP_ROW_COUNT    13u /* Row0=Preset, Row1=Reassert, Row2..12=11 items */
#define ISP_B1_MASK      0x001Fu
#define ISP_ALL_IQ_MASK  0x03FFu

struct isp_site {
    u64 va;
    u32 stock_word;
    u32 patch_word;
};

#define VA_FDL_CUR_LANG_ID 0x1211786F0ULL

static int isp_is_zh_font(void)
{
#if defined(__aarch64__) && !defined(__APPLE__)
    return (*(const volatile u32 *)VA_FDL_CUR_LANG_ID == 2u) ? 1 : 0;
#else
    return 0;
#endif
}

struct isp_item_def {
    const u16 *name_zh_u16;
    const u16 *name_en_u16;
    const u16 *badge_u16;
    const u16 *desc_zh_u16;
    const u16 *desc_en_u16;
    const u16 *meta_zh_u16;
    const u16 *meta_en_u16;
    const u16 *on_label_u16;
    u8 badge_color;
    u8 is_warn;
    u8 site_start;
    u8 site_count;
};

/* All 30 independently verified 06_compress_pr_raw.bin instruction sites (zero eep_* touch) */
static const struct isp_site k_sites[30] = {
    /* [0] Item 0 (B1): 3DNR Alpha (temporal NR -> current frame only) */
    { 0x11DA61544ULL, 0x39400023u, 0x52800023u }, /* ldrb w3, [x1] -> mov w3, #1 */
    /* [1] Item 1 (B1): YNR (R2Y Luma NR -> off) */
    { 0x11DABEEE8ULL, 0xB92F0003u, 0xB92F001Fu }, /* str w3, [x0, #0x2f00] -> str wzr */
    /* [2] Item 2 (B1): EdgeNR (R2Y edge smoothing -> off, RMW-safe) */
    { 0x11DABF030ULL, 0x39400023u, 0x52800003u }, /* ldrb w3, [x1] -> mov w3, #0 */
    /* [3..8] Item 3 (B1): CNR (OTF + OFL CSPREN/CGDKEN/MCEN -> off) */
    { 0x11DA69C78ULL, 0x33000002u, 0xD503201Fu },
    { 0x11DA69C94ULL, 0x33000062u, 0xD503201Fu },
    { 0x11DA69CA4ULL, 0x33000062u, 0xD503201Fu },
    { 0x11DA698E4ULL, 0x33000003u, 0xD503201Fu },
    { 0x11DA69908ULL, 0x33000062u, 0xD503201Fu },
    { 0x11DA69918ULL, 0x33000062u, 0xD503201Fu },
    /* [9..17] Item 4 (B1): Sharpening High/Med/Low IQ + B25 Setup path -> all off */
    { 0x11DABF634ULL, 0x38246862u, 0x3824687Fu },
    { 0x11DABFE44ULL, 0x38246862u, 0x3824687Fu },
    { 0x11DAC0670ULL, 0x38246862u, 0x3824687Fu },
    { 0x11DABF2A8ULL, 0x382B6982u, 0x382B699Fu },
    { 0x11DABFAB8ULL, 0x382B6982u, 0x382B699Fu },
    { 0x11DAC02D4ULL, 0x382A6962u, 0x382A697Fu },
    { 0x11DABF494ULL, 0xB92F8020u, 0xB92F803Fu },
    { 0x11DABFCA4ULL, 0xB9300020u, 0xB930003Fu },
    { 0x11DAC04D4ULL, 0xB9308020u, 0xB930803Fu },
    /* [18..19] Item 5 (EXP): Spatial NR (SPNR0EN + SPNR1EN -> off) */
    { 0x11DA61254ULL, 0x39400022u, 0x52800002u },
    { 0x11DA6126CULL, 0x39400422u, 0x52800002u },
    /* [20..21] Item 6 (EXP): Hi/Lo Chroma Suppression (IQ + Setup -> off) */
    { 0x11DAC1698ULL, 0x33000062u, 0xD503201Fu },
    { 0x11DAC1488ULL, 0x39400022u, 0x52800002u },
    /* [22..23] Item 7 (EXP): Skin Smoothing + R2Y Chroma NR -> off */
    { 0x11DAC4F44ULL, 0xB9330002u, 0xB933001Fu },
    { 0x11DAC11D4ULL, 0xB9340002u, 0xB934001Fu },
    /* [24..25] Item 8 (EXP): Edge Dot Noise + CRef Edge Adjustment -> off */
    { 0x11DAC09B8ULL, 0xB9310003u, 0xB931001Fu },
    { 0x11DAC0ECCULL, 0xB9321402u, 0xB932141Fu },
    /* [26..28] Item 9 (EXP): 3DNR Weight code-path force max (255,255,255,255) */
    { 0x11DA60E04ULL, 0x33081C62u, 0x12800002u },
    { 0x11DA60E2CULL, 0x33081C62u, 0x12800002u },
    { 0x11DA60E54ULL, 0x33081C22u, 0x12800002u },
    /* [29] Item 10 (HEAT): 5.9K / 6K 25/30p 30-min recording limit removal */
    { 0x11CF7F9B4ULL, 0x1A801294u, 0xD503201Fu },
};

static const struct isp_item_def k_items[ISP_ITEM_COUNT] = {
    { u"3DNR 时域降噪", u"3DNR Alpha", u"B1",
      u"关闭多帧时域混合，消除暗部拖影与塑料涂抹感，仅取当前帧。",
      u"Disable temporal multi-frame blend to remove dark motion smear.",
      u"0x11DA61544 · TDNR.ALPHASEL=1", u"0x11DA61544 | TDNR.ALPHASEL=1", u"ON",
      S5M2_OSD_BADGE_GREEN, 0u, 0u, 1u },
    { u"YNR 亮度降噪", u"YNR Luma NR", u"B1",
      u"关闭 R2Y 亮度通道降噪，保留高 ISO 精细纹理与微反差。",
      u"Disable R2Y luminance NR to preserve fine ISO grain & micro-contrast.",
      u"0x11DABEEE8 · F_R2Y.NRCTL=0", u"0x11DABEEE8 | F_R2Y.NRCTL=0", u"ON",
      S5M2_OSD_BADGE_GREEN, 0u, 1u, 1u },
    { u"EdgeNR 边缘平滑", u"EdgeNR Smooth", u"B1",
      u"关闭边缘自适应平滑滤波，避免发丝与细节被机内抹平。",
      u"Disable adaptive edge smoothing to keep hair and foliage crisp.",
      u"0x11DABF030 · F_R2Y.EGSMEN=0", u"0x11DABF030 | F_R2Y.EGSMEN=0", u"ON",
      S5M2_OSD_BADGE_GREEN, 0u, 2u, 1u },
    { u"CNR 彩噪抑制", u"CNR Chroma NR", u"B1",
      u"同步关闭实时取景(OTF)与离线编码(OFL)色度降噪及中值滤波。",
      u"Disable both OTF and OFL chroma NR + median color smoothing.",
      u"0x11DA69C78..918 · 6 sites", u"0x11DA69C78..918 | 6 sites", u"ON",
      S5M2_OSD_BADGE_GREEN, 0u, 3u, 6u },
    { u"三频锐化抑制", u"Sharpening", u"B1",
      u"关闭高/中/低三频机内锐化及 B25 Setup 路径，消除白边晕轮。",
      u"Disable Hi/Med/Lo sharpening & B25 setup path to kill edge halos.",
      u"0x11DABF634..C04D4 · 9 sites", u"0x11DABF634..C04D4 | 9 sites", u"ON",
      S5M2_OSD_BADGE_GREEN, 0u, 9u, 9u },
    { u"Spatial 空间降噪", u"Spatial NR", u"EXP",
      u"实验项：同步关闭 TDNR SPNR0EN 与 SPNR1EN 双路空域 2D 降噪。",
      u"EXP: Disable both TDNR SPNR0EN and SPNR1EN spatial 2D NR stages.",
      u"0x11DA61254 / 0x11DA6126C · 2 sites", u"0x11DA61254 / 0x11DA6126C | 2 sites", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 18u, 2u },
    { u"高光阴影彩噪", u"Hi/Lo Chroma", u"EXP",
      u"实验项：关闭高光与极暗部色度压制，保留极端区域原始色彩。",
      u"EXP: Disable highlight/shadow chroma suppression in extreme luma.",
      u"0x11DAC1698 / 0x11DAC1488 · 2 sites", u"0x11DAC1698 / 0x11DAC1488 | 2 sites", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 20u, 2u },
    { u"肤色平滑抑制", u"Skin + R2Y CNR", u"EXP",
      u"实验项：关闭肤色自适应平滑(SLPFCTL)与 R2Y 彩噪抑制(OCDCORC)。",
      u"EXP: Disable skin smoothing (SLPFCTL) and R2Y chroma suppression.",
      u"0x11DAC4F44 / 0x11DAC11D4 · 2 sites", u"0x11DAC4F44 / 0x11DAC11D4 | 2 sites", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 22u, 2u },
    { u"边缘点噪滤镜", u"EdgeDot + CRef", u"EXP",
      u"实验项：关闭边缘点噪滤镜(EGDTCTL)与色彩参考边缘调整(EGCRVCTL)。",
      u"EXP: Disable edge dot filter (EGDTCTL) & chroma-ref edge adj.",
      u"0x11DAC09B8 / 0x11DAC0ECC · 2 sites", u"0x11DAC09B8 / 0x11DAC0ECC | 2 sites", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 24u, 2u },
    { u"3DNR 权重拉满", u"3DNR Weight Max", u"EXP",
      u"实验项：纯代码路径将 3DNR RGB 权重强制置为 255（绝不写 eep_fix）。",
      u"EXP: Force 3DNR RGB weights to 255 in code (zero eep_fix touch).",
      u"0x11DA60E04..E54 · 3 sites", u"0x11DA60E04..E54 | 3 sites", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 26u, 3u },
    { u"解除 30 分钟限制", u"No 30m Limit", u"HEAT",
      u"解除 5.9K/6K 25/30p 30分钟硬上限。请注意机身散热，硬件过热保护仍生效。",
      u"Remove 5.9K/6K 25/30p 30-min cap. Hardware thermal guard stays active.",
      u"0x11CF7F9B4 · RecTimeLimit_Func", u"0x11CF7F9B4 | RecTimeLimit_Func", u"ON",
      S5M2_OSD_BADGE_AMBER, 1u, 29u, 1u },
};

static const struct s5m2_core_api *s_api = 0;
static u32 s_initialized = 0u;
static u32 s_active_mask = 0u;
static u32 s_verified_mask = 0u;
static u32 s_reassert = 1u;
static u16 s_pill_buf[36];
static u16 s_meta_buf[64];

static void isp_u16_append(u16 *dst, u32 *pos, u32 cap, const u16 *s)
{
    u32 i = 0u;
    while (s[i] != 0u && *pos + 1u < cap) {
        dst[*pos] = s[i];
        (*pos)++;
        i++;
    }
    dst[*pos] = 0u;
}

static void isp_u16_append_ascii(u16 *dst, u32 *pos, u32 cap, const char *s)
{
    u32 i = 0u;
    while (s[i] != '\0' && *pos + 1u < cap) {
        dst[*pos] = (u16)(u8)s[i];
        (*pos)++;
        i++;
    }
    dst[*pos] = 0u;
}

static void isp_u16_append_u32(u16 *dst, u32 *pos, u32 cap, u32 v)
{
    u16 tmp[12];
    u32 n = 0u;
    if (v == 0u) {
        if (*pos + 1u < cap)
            dst[(*pos)++] = (u16)'0';
        dst[*pos] = 0u;
        return;
    }
    while (v > 0u && n < 12u) {
        tmp[n++] = (u16)('0' + (v % 10u));
        v /= 10u;
    }
    while (n > 0u && *pos + 1u < cap)
        dst[(*pos)++] = tmp[--n];
    dst[*pos] = 0u;
}

static u32 isp_count_iq_active(void)
{
    u32 i, cnt = 0u;
    for (i = 0u; i < ISP_IQ_COUNT; i++) {
        if ((s_active_mask & (1u << i)) != 0u)
            cnt++;
    }
    return cnt;
}

static int isp_verify_all_sites(void)
{
    u32 item, k;
    int all_ok = 1;
    s_verified_mask = 0u;

    for (item = 0u; item < ISP_ITEM_COUNT; item++) {
        u32 start = k_items[item].site_start;
        u32 cnt = k_items[item].site_count;
        int item_ok = 1;
        for (k = 0u; k < cnt; k++) {
            const struct isp_site *st = &k_sites[start + k];
            u32 cur = *(const volatile u32 *)st->va;
            if (cur != st->stock_word && cur != st->patch_word) {
                if (all_ok && s_api && s_api->osd_report_error) {
                    const u16 *nm = isp_is_zh_font() ? k_items[item].name_zh_u16 : k_items[item].name_en_u16;
                    s_api->osd_report_error(nm, st->va, st->stock_word, cur, -5);
                }
                item_ok = 0;
                all_ok = 0;
            }
        }
        if (item_ok)
            s_verified_mask |= (1u << item);
    }
    return all_ok ? 0 : -5;
}

static int isp_set_item(u32 item, int enable, int silent_err)
{
    u32 start, cnt, k;
    if (item >= ISP_ITEM_COUNT)
        return -1;
    if ((s_verified_mask & (1u << item)) == 0u) {
        if (!silent_err && s_api && s_api->osd_report_error) {
            const struct isp_site *st = &k_sites[k_items[item].site_start];
            const u16 *nm = isp_is_zh_font() ? k_items[item].name_zh_u16 : k_items[item].name_en_u16;
            s_api->osd_report_error(nm, st->va, st->stock_word,
                                    *(const volatile u32 *)st->va, -5);
        }
        return -5;
    }

    start = k_items[item].site_start;
    cnt = k_items[item].site_count;

    for (k = 0u; k < cnt; k++) {
        const struct isp_site *st = &k_sites[start + k];
        u32 expect = enable ? st->stock_word : st->patch_word;
        u32 target = enable ? st->patch_word : st->stock_word;
        u32 cur = *(const volatile u32 *)st->va;
        if (cur == target)
            continue;
        if (cur != expect) {
            /* Rollback previously flipped sites in this item */
            while (k > 0u) {
                k--;
                {
                    const struct isp_site *rb = &k_sites[start + k];
                    *(volatile u32 *)rb->va = enable ? rb->stock_word : rb->patch_word;
                    if (s_api && s_api->flush_icache)
                        s_api->flush_icache((const void *)rb->va, 4u);
                }
            }
            if (!silent_err && s_api && s_api->osd_report_error) {
                const u16 *nm = isp_is_zh_font() ? k_items[item].name_zh_u16 : k_items[item].name_en_u16;
                s_api->osd_report_error(nm, st->va, expect, cur, -5);
            }
            return -5;
        }
        *(volatile u32 *)st->va = target;
        if (s_api && s_api->flush_icache)
            s_api->flush_icache((const void *)st->va, 4u);
        if (*(const volatile u32 *)st->va != target) {
            if (!silent_err && s_api && s_api->osd_report_error) {
                const u16 *nm = isp_is_zh_font() ? k_items[item].name_zh_u16 : k_items[item].name_en_u16;
                s_api->osd_report_error(nm, st->va, target,
                                        *(const volatile u32 *)st->va, -6);
            }
            return -6;
        }
    }

    if (enable)
        s_active_mask |= (1u << item);
    else
        s_active_mask &= ~(1u << item);
    return 0;
}

static int isp_save_kv(void)
{
    if (!s_api || !s_api->kv_set_u32_ns || !s_api->kv_flush)
        return -1;
    if (s_api->kv_set_u32_ns("ispclean", "mask", s_active_mask) ||
        s_api->kv_set_u32_ns("ispclean", "reassert", s_reassert))
        return -1;
    return s_api->kv_flush();
}

static const u16 *const preset_names[] = {u"Stock", u"Safe B1", u"Max B1+B2"};
static const u16 *const zh_presets[] = {u"原厂", u"Safe B1", u"Max B1+B2"};
static const u32 preset_masks[] = {0, ISP_B1_MASK, ISP_ALL_IQ_MASK};

static u32 isp_current_preset(void)
{
    for (u32 i = 0; i < 3; ++i)
        if ((s_active_mask & ISP_ALL_IQ_MASK) == preset_masks[i]) return i;
    return 3;
}

/* Update only changed sites. A mode edge and a page reset leave the
 * independent time-limit bit untouched. Restore the previous KV shadow
 * as well as the live sites on failure. */
static int isp_apply(u32 mask, u32 keep)
{
    u32 old = s_active_mask, old_keep = s_reassert;
    if (old == mask && old_keep == keep) return 0;
    for (u32 i = 0; i < ISP_ITEM_COUNT; ++i)
        if (((old ^ mask) & (1u << i)) && isp_set_item(i, (mask >> i) & 1u, 0))
            goto undo;
    s_reassert = keep;
    if (isp_save_kv() == 0) {
        if (s_api->osd_clear_error) s_api->osd_clear_error();
        return 0;
    }
    s_reassert = old_keep;
    if (s_api->kv_set_u32_ns) {
        (void)s_api->kv_set_u32_ns("ispclean", "mask", old);
        (void)s_api->kv_set_u32_ns("ispclean", "reassert", old_keep);
    }
undo:
    for (u32 i = 0; i < ISP_ITEM_COUNT; ++i)
        if ((s_active_mask ^ old) & (1u << i))
            (void)isp_set_item(i, (old >> i) & 1u, 0);
    return -1;
}

static void isp_on_deinit(u32 reason)
{
    u32 i, k;
    (void)reason;
    /* Zero SD I/O: restore all 30 code-segment instructions to stock_word */
    for (i = 0u; i < ISP_ITEM_COUNT; i++) {
        u32 start = k_items[i].site_start;
        u32 cnt = k_items[i].site_count;
        for (k = 0u; k < cnt; k++) {
            const struct isp_site *st = &k_sites[start + k];
            if (*(const volatile u32 *)st->va == st->patch_word) {
                *(volatile u32 *)st->va = st->stock_word;
                if (s_api && s_api->flush_icache)
                    s_api->flush_icache((const void *)st->va, 4u);
            }
        }
    }
    s_active_mask = 0u;
    s_initialized = 0u;
}

/* ---- Core ABI v8 OSD Page & HUD Callbacks ---- */

static u32 isp_page_get_count(void)
{
    return ISP_ROW_COUNT;
}

static u32 isp_page_get_active_count(void)
{
    return isp_count_iq_active();
}

static void isp_page_get_status_pill(u16 *out_u16, u32 max_chars, u32 *out_rgba)
{
    u32 pos = 0u;
    u32 iq = isp_count_iq_active();
    int zh = isp_is_zh_font();
    out_u16[0] = 0u;
    if (iq > 0u) {
        isp_u16_append_ascii(out_u16, &pos, max_chars, "ISP ON ");
        isp_u16_append_u32(out_u16, &pos, max_chars, iq);
        isp_u16_append_ascii(out_u16, &pos, max_chars, "/10");
        if (out_rgba)
            *out_rgba = S5M2_HUD_DOT(0xff);
    } else {
        isp_u16_append(out_u16, &pos, max_chars, zh ? u"ISP 关闭" : u"ISP OFF");
        if (out_rgba)
            *out_rgba = S5M2_HUD_MUTED;
    }
}

static int isp_page_get_item(u32 idx, struct s5m2_osd_item_view *out)
{
    u32 iq = isp_count_iq_active();
    if (!out || idx >= ISP_ROW_COUNT)
        return -1;

    if (idx == 0u) {
        u32 pos = 0u;
        int zh = isp_is_zh_font();
        s_pill_buf[0] = 0u;
        if (iq == 0u)
            isp_u16_append(s_pill_buf, &pos, 36u, zh ? u"关闭" : u"OFF");
        else if ((s_active_mask & ISP_ALL_IQ_MASK) == ISP_B1_MASK)
            isp_u16_append_ascii(s_pill_buf, &pos, 36u, "Safe B1");
        else if ((s_active_mask & ISP_ALL_IQ_MASK) == ISP_ALL_IQ_MASK)
            isp_u16_append_ascii(s_pill_buf, &pos, 36u, "Max B1+B2");
        else
            isp_u16_append_ascii(s_pill_buf, &pos, 36u, "Custom");

        pos = 0u;
        s_meta_buf[0] = 0u;
        isp_u16_append_ascii(s_meta_buf, &pos, 64u, "ACTIVE: ");
        isp_u16_append_u32(s_meta_buf, &pos, 64u, iq);
        isp_u16_append(s_meta_buf, &pos, 64u, zh ? u"/10 · 30m=" : u"/10 | 30m=");
        isp_u16_append_ascii(s_meta_buf, &pos, 64u, (s_active_mask & (1u << 10)) ? "ON" : "OFF");

        out->name_u16 = zh ? u"处理预设" : u"Processing preset";
        out->badge_u16 = u"QUICK";
        out->badge_color = S5M2_OSD_BADGE_CYAN;
        out->val_u16 = s_pill_buf;
        out->val_kind = S5M2_OSD_VAL_PRESET;
        if (s_api->api_ver >= 9) {
            out->option_count = 3;
            out->current_option = isp_current_preset();
            out->options = zh ? zh_presets : preset_names;
            out->val_u16 = out->current_option < 3 ? out->options[out->current_option]
                                : (zh ? u"自定义" : u"Custom");
        }
        out->desc_u16 = zh
                            ? u"按 SET 选择预设，Q 快速切换。"
                            : u"SET selects a preset. Q cycles presets.";
        out->meta_u16 = s_meta_buf;
        return 0;
    }

    if (idx == 1u) {
        int zh = isp_is_zh_font();
        out->name_u16 = zh ? u"切换模式时保持设置" : u"Keep settings across modes";
        out->badge_u16 = u"GUARD";
        out->badge_color = S5M2_OSD_BADGE_GREEN;
        out->val_u16 = s_reassert ? (zh ? u"开" : u"ON") : (zh ? u"关" : u"OFF");
        out->val_kind = S5M2_OSD_VAL_TOGGLE;
        out->is_on = (u8)(s_reassert ? 1u : 0u);
        out->is_warn = 0u;
        out->desc_u16 = zh
                            ? u"关闭后切换拍摄模式会恢复原厂画质处理。"
                            : u"When off, changing shooting mode restores stock processing.";
        out->meta_u16 = u"SDK HOOK + ZERO eep_fix";
        return 0;
    }

    {
        u32 item = idx - 2u;
        const struct isp_item_def *d = &k_items[item];
        int zh = isp_is_zh_font();
        u8 on = ((s_active_mask & (1u << item)) != 0u) ? 1u : 0u;
        static const u16 *const labels[ISP_IQ_COUNT][2] = {
            {u"Disable temporal NR",u"关闭时域降噪"}, {u"Disable luma NR",u"关闭亮度降噪"},
            {u"Disable edge smoothing",u"关闭边缘平滑"}, {u"Disable chroma NR",u"关闭彩噪抑制"},
            {u"Disable sharpening",u"关闭三频锐化"}, {u"Disable spatial NR",u"关闭空间降噪"},
            {u"Disable highlight/shadow chroma NR",u"关闭高光阴影彩噪抑制"},
            {u"Disable skin smoothing",u"关闭肤色平滑"},
            {u"Disable edge dot filter",u"关闭边缘点噪滤镜"},
            {u"Maximize 3DNR weight",u"最大化 3DNR 权重"}
        };
        out->name_u16 = item < ISP_IQ_COUNT ? labels[item][zh] :
                        (zh ? d->name_zh_u16 : d->name_en_u16);
        out->badge_u16 = d->badge_u16;
        out->badge_color = d->badge_color;
        out->val_u16 = on ? (zh ? u"开" : u"ON") : (zh ? u"关" : u"OFF");
        out->val_kind = S5M2_OSD_VAL_TOGGLE;
        out->is_on = on;
        out->is_warn = d->is_warn;
        out->desc_u16 = zh ? d->desc_zh_u16 : d->desc_en_u16;
        out->meta_u16 = zh ? d->meta_zh_u16 : d->meta_en_u16;
        return 0;
    }
}

static int isp_page_on_action(u32 idx, u32 action_kind)
{
    u32 other = s_active_mask & ~ISP_ALL_IQ_MASK;
    if (action_kind == S5M2_OSD_ACT_RESET) return isp_apply(0,1);
    if (action_kind == S5M2_OSD_ACT_RESET_PAGE) return isp_apply(other,1);
    if (action_kind == S5M2_OSD_ACT_MODE_CHANGED)
        return !s_initialized || s_reassert ? 0 : isp_apply(other,0);
    if (action_kind >= S5M2_OSD_ACT_SELECT) {
        u32 n = action_kind - S5M2_OSD_ACT_SELECT;
        return idx || n >= 3 ? -1 : isp_apply(other | preset_masks[n], s_reassert);
    }
    if (action_kind == S5M2_OSD_ACT_QUICK || !idx) {
        u32 n = isp_current_preset();
        return isp_apply(other | preset_masks[n < 2 ? n+1 : 0], s_reassert);
    }
    if (idx == 1) return isp_apply(s_active_mask,!s_reassert);
    if (idx < ISP_ROW_COUNT) return isp_apply(s_active_mask ^ (1u << (idx-2)),s_reassert);
    return -1;
}

static int isp_hud_format(u16 *out_u16, u32 max_chars, u32 *out_dot_rgba, u32 *out_text_rgba)
{
    u32 pos = 0u;
    u32 iq = isp_count_iq_active();
    out_u16[0] = 0u;
    if (iq > 0u) {
        isp_u16_append_ascii(out_u16, &pos, max_chars, "ISP CLEAN ");
        isp_u16_append_u32(out_u16, &pos, max_chars, iq);
        isp_u16_append_ascii(out_u16, &pos, max_chars, "/10");
        if (s_active_mask & (1u << 10))
            isp_u16_append_ascii(out_u16, &pos, max_chars, "  NO30M");
    } else if (s_active_mask & (1u << 10)) {
        isp_u16_append(out_u16, &pos, max_chars, isp_is_zh_font() ? u"ISP STOCK · NO 30M" : u"ISP STOCK | NO 30M");
    } else {
        isp_u16_append_ascii(out_u16, &pos, max_chars, "ISP STOCK");
    }
    if (out_dot_rgba)
        *out_dot_rgba = iq || (s_active_mask & (1u << 10)) ? S5M2_HUD_DOT(0xff) : S5M2_HUD_MUTED;
    if (out_text_rgba) *out_text_rgba = S5M2_HUD_TEXT;
    return (int)pos;
}

static struct s5m2_osd_page_desc s_isp_page = {
    .tab_title = u"ISP Clean",
    .tab_sub = u"NR / Sharp / 30m Limit",
    .get_count = isp_page_get_count,
    .get_item = isp_page_get_item,
    .on_action = isp_page_on_action,
    .get_active_count = isp_page_get_active_count,
    .get_status_pill = isp_page_get_status_pill,
};

static const struct s5m2_osd_hud_desc k_isp_hud = {
    .format_hud = isp_hud_format,
};

static const struct s5m2_osd_reset processing_reset = {
    .prompt = {u"Reset processing?",u"重置画质处理？"},
    .detail = {u"Keep the recording time limit setting",u"恢复原厂处理，保留录制时限设置"}
};

static const struct s5m2_osd_mount isp_menu[] = {
    {.category=S5M2_OSD_QUALITY, .order=100, .first=0, .count=1,
     .icon=S5M2_ICON_ADJUST, .layout=S5M2_OSD_WIDE, .flags=S5M2_OSD_HEADING,
     .reset=&processing_reset},
    {.category=S5M2_OSD_QUALITY, .order=200, .kind=S5M2_OSD_SUBPAGE, .first=2, .count=5,
     .icon=S5M2_ICON_BASIC, .title={u"Basic processing",u"基础处理"},
     .summary=S5M2_OSD_SUMMARY_METER},
    {.category=S5M2_OSD_QUALITY, .order=300, .kind=S5M2_OSD_SUBPAGE, .first=7, .count=5,
     .icon=S5M2_ICON_CHIP, .title={u"Advanced processing",u"进阶处理"},
     .summary=S5M2_OSD_SUMMARY_METER},
    {.category=S5M2_OSD_QUALITY, .order=400, .first=1, .count=1,
     .icon=S5M2_ICON_SHIELD, .flags=S5M2_OSD_MODE_EDGE},
    {.category=S5M2_OSD_SHOOT, .order=300, .first=12, .count=1, .icon=S5M2_ICON_TIMER,
     .title={u"Remove 6K time limit",u"解除 6K 录制时限"}, .note={u"5.9K / 6K  25p, 30p"}}
};

int mod_main(const struct s5m2_core_api *api)
{
    u32 kv_mask = 0u, kv_reas = 1u, i;

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 8u)
        return -1;
    s_api = api;
    s_isp_page.tab_sub = isp_is_zh_font() ? u"降噪 / 锐度 / 时长" : u"NR / Sharp / 30m Limit";

    (void)isp_verify_all_sites();

    if (!s_initialized) {
        if (api->kv_get_u32 && api->kv_get_u32("mask", &kv_mask) == 0)
            kv_mask &= ((1u << ISP_ITEM_COUNT) - 1u);
        else
            kv_mask = 0u;
        if (api->kv_get_u32 && api->kv_get_u32("reassert", &kv_reas) == 0)
            s_reassert = kv_reas ? 1u : 0u;
        else
            s_reassert = 1u;

        s_active_mask = 0u;
        for (i = 0u; i < ISP_ITEM_COUNT; i++) {
            if ((kv_mask & (1u << i)) != 0u)
                (void)isp_set_item(i, 1, 0);
        }
        s_initialized = 1u;
    }

    if (api->register_deinit && api->register_deinit(isp_on_deinit) != 0)
        return -2;
    if (api->osd_register_page && api->osd_register_page(&s_isp_page) != 0)
        return -3;
    if (api->api_ver >= 11 && api->osd_mount &&
        api->osd_mount(isp_menu,sizeof(isp_menu)/sizeof(isp_menu[0]))) return -5;
    if (api->osd_register_hud && api->osd_register_hud(&k_isp_hud) != 0)
        return -4;

    if (api->log_line)
        api->log_line("ISP_CLEAN ok");
    return 0;
}
