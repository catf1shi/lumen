/* mods/photo_style_mgr/ps_mgr_tables.h -- Shared Photo Style UI/ISP tables & anchor management.
 *
 * Included by ps_mgr_plugin.c. Holds all relocated firmware tables once in .bss,
 * validates stock S5M2 V3.7 anchors fail-closed, and exposes helpers to append/insert
 * new Photo Styles without extra firmware patches.
 */
#ifndef PS_MGR_TABLES_H
#define PS_MGR_TABLES_H

#include "ps_mgr_caves.h"

/* 05_program anchors */
#define OFF05_MAIN_TAB      0x000C5C78ULL
#define OFF05_SHORT_TAB     0x000C5E58ULL
#define MAIN_TAB_OLD_VA     (BASE05 + OFF05_MAIN_TAB)
#define SHORT_TAB_OLD_VA    (BASE05 + OFF05_SHORT_TAB)
#define OFF05_SHORT_LIT     0x000D0EE0ULL

/* 06_compress_pr anchors */
#define OFF06_ELIG_HOOK     0x0056BD70ULL
#define ORIG_56BD70         0xA9BE53F3u
#define OFF06_IS_VLOG       0x0056C260ULL
#define ORIG_IS_VLOG        0x51002800u
#define OFF06_IS_CINELIKE   0x0056C270ULL
#define ORIG_IS_CINELIKE    0x51003C00u
#define OFF06_EXIF_FN       0x004A0A60ULL
#define ORIG_06_EXIF_FN     0x12001C42u
#define OFF06_EXIF_TAB      0x01D13C68ULL
#define OFF06_EXIF_TAB_LIT  0x00572D98ULL

#define OFF06_TONE_DESC     0x01CEBB88ULL
#define OFF06_TONE_LIMIT    0x004B025Cu
#define OFF06_COLOR_TAB     0x01CF3D70ULL
#define OFF06_COLOR_TAB_LIT 0x008117E8ULL
#define COLOR_TAB_STOCK_CNT 20u
#define COLOR_REC_SIZE      0x424u

/* 07_postboot1 & 12_postboot1 anchors */
#define OFF07_HLG_CHECK     0x001109E8ULL
#define OFF07_IS_CINELIKE   0x00110A10ULL
#define ORIG_07_ISCL_W0     0x12001C00u
#define OFF07_STR_CHAR_FN   0x0017A060ULL
#define OFF07_STR_PTR_FN    0x0017A130ULL
#define OFF07_GLYPH_LOAD_FN 0x0017A240ULL
#define ORIG_07_STR_FN      0xA9BE53F3u
#define ORIG_07_GLYPH_FN    0xA9BD53F3u

#define OFF07_GBASE5        0x00507AF0ULL
#define OFF07_PARENT_TAB    0x003C7000ULL
#define OFF07_PB_ICON_TAB   0x00547958ULL
#define OFF07_PB_TEXT_TAB   0x00547A60ULL
#define OFF07_PB_TEXT_LIT   0x001E5CC8ULL
#define OFF07_INFO_LG_TAB   0x00548B08ULL
#define OFF07_INFO_LG_LIT   0x001EA540ULL
#define OFF07_INFO_SM_TAB   0x00549EB0ULL
#define OFF07_INFO_SM_LIT   0x002176A8ULL

#define OFF07_QMENU_GRID_TAB        0x0035FCA0ULL
#define OFF07_QMENU_TITLE_TAB       0x005559E0ULL
#define OFF07_Q_TITLE64_TAB         0x0037DBB0ULL
#define OFF07_Q_TITLE64_LIT         0x002732A0ULL
#define OFF07_Q_ICON64_TAB          0x0038D730ULL
#define OFF07_Q_ICON64_LIT          0x001B2938ULL
#define OFF07_Q_LBL8_TAB            0x003B8130ULL
#define OFF07_Q_LBL8_LIT            0x001B2940ULL
#define OFF07_PB12_SM_LIT           0x00165C00ULL

#define OFF12_QMENU_GRID_LIT_A      0x00254C18ULL
#define OFF12_QMENU_GRID_LIT_B      0x00255290ULL
#define OFF12_SM_ICON_TAB           0x00255410ULL
#define OFF12_QMENU_STRIP_ICON_LIT  0x00267D78ULL
#define OFF12_QMENU_STRIP_TITLE_LIT 0x00267D80ULL

#define MAIN_TAB_CAP  40u
#define SHORT_TAB_CAP 28u
#define TONE_DESC_CAP 128u
#define COLOR_TAB_CAP 28u
#define EXIF_TAB_CAP  40u
#define UI_SMALL_CAP  48u
#define ICON_POOL_CAP 32768u

/* Shared resident tables (zero-initialized in .bss) */
static u8 s_main_tab[MAIN_TAB_CAP * 16u] __attribute__((aligned(8)));
static u8 s_short_tab[SHORT_TAB_CAP * 16u] __attribute__((aligned(8)));
static u8 s_tone_desc[TONE_DESC_CAP * 0x48u] __attribute__((aligned(8)));
static u8 s_color_tab[COLOR_TAB_CAP * COLOR_REC_SIZE] __attribute__((aligned(8)));
static u8 s_exif_style_tab[EXIF_TAB_CAP * 4u] __attribute__((aligned(8)));

static u8 s_u16_tabs[6][UI_SMALL_CAP * 4u] __attribute__((aligned(8)));
static u8 s_parent_tab[UI_SMALL_CAP * 0x20u] __attribute__((aligned(8)));
static u8 s_pb_tabs[2][36u * 12u] __attribute__((aligned(8)));
static u8 s_info_tabs[2][UI_SMALL_CAP * 6u] __attribute__((aligned(8)));
static u8 s_qmenu_grid_tab[UI_SMALL_CAP * 8u] __attribute__((aligned(8)));
static u8 s_qmenu_title_tab[UI_SMALL_CAP * 4u] __attribute__((aligned(8)));
static u8 s_pb12_sm_tab[36u * 4u] __attribute__((aligned(8)));
static u8 s_q_title64_tab[UI_SMALL_CAP * 64u] __attribute__((aligned(8)));
static u8 s_q_icon64_tab[UI_SMALL_CAP * 64u] __attribute__((aligned(8)));
static u8 s_q_lbl8_tab[UI_SMALL_CAP * 8u] __attribute__((aligned(8)));

static u8 s_icon_pool[ICON_POOL_CAP] __attribute__((aligned(8)));


static const u32 k_main_lits_05[6] = {
    0x0C52A0u, 0x0C6300u, 0x0CA8E0u, 0x0CE330u, 0x0D0B10u, 0x0E19F0u,
};
static const u32 k_main_lits_06[15] = {
    0x10F3A0u, 0x189F40u, 0x192FA0u, 0x19D870u, 0x19FEC8u,
    0x19FF38u, 0x1B5910u, 0x22DA38u, 0x22DD88u, 0x230478u,
    0x239CA0u, 0x23A720u, 0x621850u, 0x855218u, 0x86EDF0u,
};
static const u32 k_short_lits_06[5] = {
    0x10F3A8u, 0x19E178u, 0x19E710u, 0x855270u, 0x86EE28u,
};
static const u32 k_tone_lits[3] = { 0x4B0240u, 0x4B05F8u, 0x7FE3A8u };

struct ps_u16_tab_ref {
    u32 src_off;
    u8 lit_count;
    u32 lits[4];
};
static const struct ps_u16_tab_ref k_u16_tabs_07[6] = {
    { 0x548A98u, 1u, { 0x1FA4D0u, 0u, 0u, 0u } },
    { 0x54D2F8u, 1u, { 0x23EA78u, 0u, 0u, 0u } },
    { 0x553AB0u, 1u, { 0x26AF18u, 0u, 0u, 0u } },
    { 0x553B48u, 2u, { 0x24D3A8u, 0x26A4C8u, 0u, 0u } },
    { 0x553C98u, 4u, { 0x268158u, 0x2693C0u, 0x26A4D0u, 0x26A8D0u } },
    { 0x555140u, 1u, { 0x27DD48u, 0u, 0u, 0u } },
};
static const u32 k_parent_lits_07[3] = { 0x39BB68u, 0x39BBA8u, 0x3B7FF8u };
static const u32 k_pb_icon_lits_07[3] = { 0x1DD9B8u, 0x1DDA28u, 0x1DDDE0u };

static u16 rd16(u64 va)
{
    const volatile u8 *p = (const volatile u8 *)va;
    return (u16)((u32)p[0] | ((u32)p[1] << 8));
}

static u32 rd32(u64 va)
{
    const volatile u8 *p = (const volatile u8 *)va;
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static u64 rd64(u64 va)
{
    return (u64)rd32(va) | ((u64)rd32(va + 4ULL) << 32);
}

static void copy_from_dram(u8 *dst, u64 src_va, u32 len)
{
    const volatile u8 *s = (const volatile u8 *)src_va;
    volatile u8 *d = (volatile u8 *)dst;
    u32 i;
    for (i = 0u; i < len; i++)
        d[i] = s[i];
}

static void copy_local(u8 *dst, const u8 *src, u32 len)
{
    u32 i;
    for (i = 0u; i < len; i++)
        dst[i] = src[i];
}

static void zero_local(u8 *dst, u32 len)
{
    u32 i;
    for (i = 0u; i < len; i++)
        dst[i] = 0u;
}

static void clean_dcache_line(u64 va)
{
    u64 line = va & ~63ULL;
    __asm__ volatile("dc civac, %0\n dsb sy" ::"r"(line) : "memory");
}

static int verify_05_anchors(void)
{
    u32 i;
    if (rd16(MAIN_TAB_OLD_VA + 29ULL * 16ULL) != 0xFFFFu ||
        rd16(SHORT_TAB_OLD_VA + 18ULL * 16ULL) != 0xFFFFu)
        return -10;
    for (i = 0u; i < 6u; i++) {
        if (rd64(BASE05 + k_main_lits_05[i]) != MAIN_TAB_OLD_VA)
            return -11;
    }
    if (rd64(BASE05 + OFF05_SHORT_LIT) != SHORT_TAB_OLD_VA)
        return -12;
    return 0;
}

static int verify_all_stock_anchors(void)
{
    u32 i, j;
    int rc05 = verify_05_anchors();
    if (rc05 != 0)
        return rc05;

    for (i = 0u; i < 15u; i++) {
        if (rd64(BASE06 + k_main_lits_06[i]) != MAIN_TAB_OLD_VA)
            return -20;
    }
    for (i = 0u; i < 5u; i++) {
        if (rd64(BASE06 + k_short_lits_06[i]) != SHORT_TAB_OLD_VA)
            return -21;
    }
    for (i = 0u; i < 3u; i++) {
        if (rd64(BASE06 + k_tone_lits[i]) != BASE06 + OFF06_TONE_DESC)
            return -22;
    }
    if (rd32(BASE06 + OFF06_TONE_LIMIT) != enc_cmp_imm(0u, 0x5Eu) ||
        rd32(BASE06 + OFF06_TONE_BHI) != ORIG_TONE_BHI ||
        rd32(BASE06 + OFF06_TONE_SWITCH) != ORIG_TONE_SWITCH)
        return -23;
    if (rd64(BASE06 + OFF06_COLOR_TAB_LIT) != BASE06 + OFF06_COLOR_TAB)
        return -24;
    if (rd64(BASE06 + OFF06_EXIF_TAB_LIT) != BASE06 + OFF06_EXIF_TAB ||
        rd32(BASE06 + OFF06_EXIF_TAB_CNT) != ORIG_EXIF_TAB_CNT)
        return -25;
    if (rd32(BASE06 + OFF06_ELIG_HOOK) != ORIG_56BD70 ||
        rd32(BASE06 + OFF06_IS_VLOG) != ORIG_IS_VLOG ||
        rd32(BASE06 + OFF06_IS_CINELIKE) != ORIG_IS_CINELIKE ||
        rd32(BASE06 + OFF06_EXIF_FN) != ORIG_06_EXIF_FN ||
        rd32(BASE06 + OFF06_R2Y_B_DISP) != ORIG_R2Y_B_DISP ||
        rd32(BASE06 + OFF06_SYNC_FAMILY) != ORIG_SYNC_FAMILY ||
        rd32(BASE06 + OFF06_CINE_B2B) != ORIG_CINE_B2B ||
        rd32(BASE06 + OFF06_R2Y_B_LOGP) != ORIG_R2Y_B_LOGP ||
        rd32(BASE06 + OFF06_R2Y_BLK_HOOK) != ORIG_R2Y_BLK_HOOK ||
        rd32(BASE06 + OFF06_PEDESTAL_HOOK) != ORIG_PEDESTAL_HOOK ||
        rd32(BASE06 + OFF06_ISP_BLD1) != ORIG_ISP_BLD1 ||
        rd32(BASE06 + OFF06_ISP_BLD2) != ORIG_ISP_BLD2 ||
        rd32(BASE06 + OFF06_EXP_SHIFT) != ORIG_EXP_SHIFT ||
        rd32(BASE06 + OFF06_DR1_SITE) != ORIG_DR1_SITE ||
        rd32(BASE06 + OFF06_DR2_SITE) != ORIG_DR2_SITE ||
        rd32(BASE06 + OFF06_DR3_SITE) != ORIG_DR34_SITE ||
        rd32(BASE06 + OFF06_DR4_SITE) != ORIG_DR34_SITE ||
        rd32(BASE06 + OFF06_SHOW_FN_LDRB) != ORIG_SHOW_FN_LDRB ||
        rd32(BASE06 + OFF06_SHOW_EFF_LDRB) != ORIG_SHOW_W0_LDRB ||
        rd32(BASE06 + OFF06_SHOW_CHK_LDRB) != ORIG_SHOW_W0_LDRB)
        return -26;
    for (i = 0; i < sizeof(k_log_interp) / sizeof(k_log_interp[0]); i++)
        if (rd32(BASE06 + k_log_interp[i].off) != k_log_interp[i].original)
            return -28;
    for (i = 0u; i < 8u; i++) {
        u32 r = k_ps_cinelike_dr_sites[i].reg;
        if (rd32(BASE06 + k_ps_cinelike_dr_sites[i].off) != enc_sub_imm(r, r, 0x0Fu, 0))
            return -27;
    }

    if (rd32(BASE07 + OFF07_STR_CHAR_FN) != ORIG_07_STR_FN ||
        rd32(BASE07 + OFF07_STR_PTR_FN) != ORIG_07_STR_FN ||
        rd32(BASE07 + OFF07_GLYPH_LOAD_FN) != ORIG_07_GLYPH_FN ||
        rd32(BASE07 + OFF07_IS_CINELIKE) != ORIG_07_ISCL_W0)
        return -30;
    for (i = 0u; i < 6u; i++) {
        u64 old_va = BASE07 + k_u16_tabs_07[i].src_off;
        for (j = 0u; j < k_u16_tabs_07[i].lit_count; j++) {
            if (rd64(BASE07 + k_u16_tabs_07[i].lits[j]) != old_va)
                return -31;
        }
    }
    for (i = 0u; i < 3u; i++) {
        if (rd64(BASE07 + k_parent_lits_07[i]) != BASE07 + OFF07_PARENT_TAB ||
            rd64(BASE07 + k_pb_icon_lits_07[i]) != BASE07 + OFF07_PB_ICON_TAB)
            return -32;
    }
    if (rd64(BASE07 + OFF07_PB_TEXT_LIT) != BASE07 + OFF07_PB_TEXT_TAB ||
        rd64(BASE07 + OFF07_INFO_LG_LIT) != BASE07 + OFF07_INFO_LG_TAB ||
        rd64(BASE07 + OFF07_INFO_SM_LIT) != BASE07 + OFF07_INFO_SM_TAB ||
        rd64(BASE12 + OFF12_QMENU_GRID_LIT_A) != BASE07 + OFF07_QMENU_GRID_TAB ||
        rd64(BASE12 + OFF12_QMENU_GRID_LIT_B) != BASE07 + OFF07_QMENU_GRID_TAB ||
        rd64(BASE12 + OFF12_QMENU_STRIP_ICON_LIT) != BASE07 + 0x00555140ULL ||
        rd64(BASE12 + OFF12_QMENU_STRIP_TITLE_LIT) != BASE07 + OFF07_QMENU_TITLE_TAB ||
        rd64(BASE07 + OFF07_PB12_SM_LIT) != BASE12 + OFF12_SM_ICON_TAB ||
        rd64(BASE07 + OFF07_Q_TITLE64_LIT) != BASE07 + OFF07_Q_TITLE64_TAB ||
        rd64(BASE07 + OFF07_Q_ICON64_LIT) != BASE07 + OFF07_Q_ICON64_TAB ||
        rd64(BASE07 + OFF07_Q_LBL8_LIT) != BASE07 + OFF07_Q_LBL8_TAB)
        return -33;
    return 0;
}

static int copy_terminated_u16_tab(u64 src_va, u32 stride, u8 *dst, u32 cap_rows)
{
    u32 n = 0u;
    while (rd16(src_va + (u64)n * (u64)stride) != 0xFFFFu) {
        if (n + 2u > cap_rows)
            return -1;
        copy_from_dram(dst + n * stride, src_va + (u64)n * (u64)stride, stride);
        n++;
    }
    copy_from_dram(dst + n * stride, src_va + (u64)n * (u64)stride, stride);
    return 0;
}

static int copy_terminated_u32_tab(u64 src_va, u32 stride, u8 *dst, u32 cap_rows)
{
    u32 n = 0u;
    while (rd32(src_va + (u64)n * (u64)stride) != 0xFFFFFFFFu) {
        if (n + 2u > cap_rows)
            return -1;
        copy_from_dram(dst + n * stride, src_va + (u64)n * (u64)stride, stride);
        n++;
    }
    copy_from_dram(dst + n * stride, src_va + (u64)n * (u64)stride, stride);
    return 0;
}

static int init_stock_tables(const struct s5m2_core_api *api, u32 *out_tone_max, u32 *out_exif_cnt)
{
    u32 i, j, k;

    if (copy_terminated_u16_tab(MAIN_TAB_OLD_VA, 16u, s_main_tab, MAIN_TAB_CAP) != 0 ||
        copy_terminated_u16_tab(SHORT_TAB_OLD_VA, 16u, s_short_tab, SHORT_TAB_CAP) != 0)
        return -50;

    copy_from_dram(s_tone_desc, BASE06 + OFF06_TONE_DESC, 95u * 0x48u);
    for (j = 95u; j < TONE_DESC_CAP; j++) {
        u8 *row = &s_tone_desc[j * 0x48u];
        wr32_buf(row + 0u, j);
        wr32_buf(row + 4u, 0u);
        for (k = 0u; k < 8u; k++)
            wr64_buf(row + 8u + k * 8u, 0ULL);
    }
    *out_tone_max = 0x5Eu;

    copy_from_dram(s_color_tab, BASE06 + OFF06_COLOR_TAB, COLOR_TAB_STOCK_CNT * COLOR_REC_SIZE);

    copy_from_dram(s_exif_style_tab, BASE06 + OFF06_EXIF_TAB, 26u * 4u);
    wr32_buf(s_exif_style_tab + 26u * 4u, 0u);
    *out_exif_cnt = 26u;

    for (i = 0u; i < 6u; i++) {
        if (copy_terminated_u16_tab(BASE07 + k_u16_tabs_07[i].src_off, 4u, s_u16_tabs[i], UI_SMALL_CAP) != 0)
            return -51;
    }
    if (copy_terminated_u16_tab(BASE07 + OFF07_PARENT_TAB, 0x20u, s_parent_tab, UI_SMALL_CAP) != 0)
        return -52;
    if (copy_terminated_u32_tab(BASE07 + OFF07_PB_ICON_TAB, 12u, s_pb_tabs[0], 36u) != 0 ||
        copy_terminated_u32_tab(BASE07 + OFF07_PB_TEXT_TAB, 12u, s_pb_tabs[1], 36u) != 0)
        return -53;
    if (copy_terminated_u16_tab(BASE07 + OFF07_INFO_LG_TAB, 6u, s_info_tabs[0], UI_SMALL_CAP) != 0 ||
        copy_terminated_u16_tab(BASE07 + OFF07_INFO_SM_TAB, 6u, s_info_tabs[1], UI_SMALL_CAP) != 0)
        return -54;
    if (copy_terminated_u16_tab(BASE07 + OFF07_QMENU_GRID_TAB, 8u, s_qmenu_grid_tab, UI_SMALL_CAP) != 0 ||
        copy_terminated_u16_tab(BASE07 + OFF07_QMENU_TITLE_TAB, 4u, s_qmenu_title_tab, UI_SMALL_CAP) != 0 ||
        copy_terminated_u16_tab(BASE12 + OFF12_SM_ICON_TAB, 4u, s_pb12_sm_tab, 36u) != 0 ||
        copy_terminated_u16_tab(BASE07 + OFF07_Q_TITLE64_TAB, 64u, s_q_title64_tab, UI_SMALL_CAP) != 0 ||
        copy_terminated_u16_tab(BASE07 + OFF07_Q_ICON64_TAB, 64u, s_q_icon64_tab, UI_SMALL_CAP) != 0 ||
        copy_terminated_u16_tab(BASE07 + OFF07_Q_LBL8_TAB, 8u, s_q_lbl8_tab, UI_SMALL_CAP) != 0)
        return -55;

    api->clean_dcache(s_main_tab, sizeof(s_main_tab));
    api->clean_dcache(s_short_tab, sizeof(s_short_tab));
    api->clean_dcache(s_tone_desc, sizeof(s_tone_desc));
    api->clean_dcache(s_color_tab, sizeof(s_color_tab));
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
    return 0;
}

static int apply_table_repoints(const struct s5m2_core_api *api)
{
    u8 old8[8], new8[8];
    u32 i, j;

    wr64_buf(old8, MAIN_TAB_OLD_VA);
    wr64_buf(new8, (u64)s_main_tab);
    for (i = 0u; i < 6u; i++) {
        if (api->patch_bytes(BASE05 + k_main_lits_05[i], old8, new8, 8u) != 0)
            return -101;
    }
    for (i = 0u; i < 15u; i++) {
        if (api->patch_bytes(BASE06 + k_main_lits_06[i], old8, new8, 8u) != 0)
            return -102;
    }

    wr64_buf(old8, SHORT_TAB_OLD_VA);
    wr64_buf(new8, (u64)s_short_tab);
    if (api->patch_bytes(BASE05 + OFF05_SHORT_LIT, old8, new8, 8u) != 0)
        return -103;
    for (i = 0u; i < 5u; i++) {
        if (api->patch_bytes(BASE06 + k_short_lits_06[i], old8, new8, 8u) != 0)
            return -104;
    }

    wr64_buf(old8, BASE06 + OFF06_TONE_DESC);
    wr64_buf(new8, (u64)s_tone_desc);
    for (i = 0u; i < 3u; i++) {
        if (api->patch_bytes(BASE06 + k_tone_lits[i], old8, new8, 8u) != 0)
            return -105;
    }

    wr64_buf(old8, BASE06 + OFF06_COLOR_TAB);
    wr64_buf(new8, (u64)s_color_tab);
    if (api->patch_bytes(BASE06 + OFF06_COLOR_TAB_LIT, old8, new8, 8u) != 0)
        return -106;

    wr64_buf(old8, BASE06 + OFF06_EXIF_TAB);
    wr64_buf(new8, (u64)s_exif_style_tab);
    if (api->patch_bytes(BASE06 + OFF06_EXIF_TAB_LIT, old8, new8, 8u) != 0)
        return -107;

    for (i = 0u; i < 6u; i++) {
        wr64_buf(old8, BASE07 + k_u16_tabs_07[i].src_off);
        wr64_buf(new8, (u64)s_u16_tabs[i]);
        for (j = 0u; j < k_u16_tabs_07[i].lit_count; j++) {
            if (api->patch_bytes(BASE07 + k_u16_tabs_07[i].lits[j], old8, new8, 8u) != 0)
                return -108;
        }
    }

    wr64_buf(old8, BASE07 + OFF07_PARENT_TAB);
    wr64_buf(new8, (u64)s_parent_tab);
    for (i = 0u; i < 3u; i++) {
        if (api->patch_bytes(BASE07 + k_parent_lits_07[i], old8, new8, 8u) != 0)
            return -109;
    }

    wr64_buf(old8, BASE07 + OFF07_PB_ICON_TAB);
    wr64_buf(new8, (u64)s_pb_tabs[0]);
    for (i = 0u; i < 3u; i++) {
        if (api->patch_bytes(BASE07 + k_pb_icon_lits_07[i], old8, new8, 8u) != 0)
            return -110;
    }

    {
        struct { u64 lit; u64 old_t; u64 new_t; } repoints[11] = {
            { BASE07 + OFF07_PB_TEXT_LIT,           BASE07 + OFF07_PB_TEXT_TAB,   (u64)s_pb_tabs[1] },
            { BASE07 + OFF07_INFO_LG_LIT,           BASE07 + OFF07_INFO_LG_TAB,   (u64)s_info_tabs[0] },
            { BASE07 + OFF07_INFO_SM_LIT,           BASE07 + OFF07_INFO_SM_TAB,   (u64)s_info_tabs[1] },
            { BASE12 + OFF12_QMENU_GRID_LIT_A,      BASE07 + OFF07_QMENU_GRID_TAB,  (u64)s_qmenu_grid_tab },
            { BASE12 + OFF12_QMENU_GRID_LIT_B,      BASE07 + OFF07_QMENU_GRID_TAB,  (u64)s_qmenu_grid_tab },
            { BASE12 + OFF12_QMENU_STRIP_ICON_LIT,  BASE07 + 0x00555140ULL,         (u64)s_u16_tabs[5] },
            { BASE12 + OFF12_QMENU_STRIP_TITLE_LIT, BASE07 + OFF07_QMENU_TITLE_TAB, (u64)s_qmenu_title_tab },
            { BASE07 + OFF07_PB12_SM_LIT,           BASE12 + OFF12_SM_ICON_TAB,     (u64)s_pb12_sm_tab },
            { BASE07 + OFF07_Q_TITLE64_LIT,         BASE07 + OFF07_Q_TITLE64_TAB,   (u64)s_q_title64_tab },
            { BASE07 + OFF07_Q_ICON64_LIT,          BASE07 + OFF07_Q_ICON64_TAB,    (u64)s_q_icon64_tab },
            { BASE07 + OFF07_Q_LBL8_LIT,            BASE07 + OFF07_Q_LBL8_TAB,      (u64)s_q_lbl8_tab },
        };
        for (i = 0u; i < 11u; i++) {
            wr64_buf(old8, repoints[i].old_t);
            wr64_buf(new8, repoints[i].new_t);
            if (api->patch_bytes(repoints[i].lit, old8, new8, 8u) != 0)
                return -120 - (int)i;
        }
    }
    return 0;
}

static int reapply_05_if_needed(const struct s5m2_core_api *api)
{
    u8 old8[8], new8[8];
    u32 i;
    if (rd64(BASE05 + k_main_lits_05[0]) == MAIN_TAB_OLD_VA) {
        wr64_buf(old8, MAIN_TAB_OLD_VA);
        wr64_buf(new8, (u64)s_main_tab);
        for (i = 0u; i < 6u; i++) {
            if (api->patch_bytes(BASE05 + k_main_lits_05[i], old8, new8, 8u) != 0)
                return -101;
        }
    }
    if (rd64(BASE05 + OFF05_SHORT_LIT) == SHORT_TAB_OLD_VA) {
        wr64_buf(old8, SHORT_TAB_OLD_VA);
        wr64_buf(new8, (u64)s_short_tab);
        if (api->patch_bytes(BASE05 + OFF05_SHORT_LIT, old8, new8, 8u) != 0)
            return -103;
    }
    return 0;
}

static int insert_style_row(u8 *tab, u32 cap_rows, u16 anchor_id, u16 new_id, int insert_before)
{
    u32 n = 0u, idx = 0u, k;
    int found = 0;

    while (n < cap_rows) {
        u16 k16 = (u16)((u32)tab[n * 16u] | ((u32)tab[n * 16u + 1u] << 8));
        if (k16 == new_id)
            return 0; /* resident row on rebind */
        if (k16 == 0xFFFFu)
            break;
        if (k16 == anchor_id && !found) {
            idx = insert_before ? n : (n + 1u);
            found = 1;
        }
        n++;
    }
    if (!found || n + 2u > cap_rows)
        return -1;
    for (k = n + 1u; k > idx; k--)
        copy_local(tab + k * 16u, tab + (k - 1u) * 16u, 16u);
    {
        u32 donor = insert_before ? (idx + 1u) : (idx - 1u);
        copy_local(tab + idx * 16u, tab + donor * 16u, 16u);
    }
    wr16_buf(tab + idx * 16u, new_id);
    return 0;
}

static int append_u16_tab_row(u8 *tab, u32 stride, u32 cap_rows, const u8 *new_row)
{
    u32 n = 0u;
    while (n < cap_rows) {
        u16 key = (u16)((u32)tab[n * stride] | ((u32)tab[n * stride + 1u] << 8));
        if (key == rd16((u64)new_row)) {
            copy_local(tab + n * stride, new_row, stride);
            return 0;
        }
        if (key == 0xFFFFu)
            break;
        n++;
    }
    if (n + 2u > cap_rows)
        return -1;
    copy_local(tab + (n + 1u) * stride, tab + n * stride, stride);
    copy_local(tab + n * stride, new_row, stride);
    return 0;
}

static int append_u32_tab_row(u8 *tab, u32 stride, u32 cap_rows, const u8 *new_row)
{
    u32 n = 0u;
    while (n < cap_rows) {
        u32 key = (u32)tab[n * stride] | ((u32)tab[n * stride + 1u] << 8) |
                  ((u32)tab[n * stride + 2u] << 16) | ((u32)tab[n * stride + 3u] << 24);
        if (key == rd32((u64)new_row)) {
            copy_local(tab + n * stride, new_row, stride);
            return 0;
        }
        if (key == 0xFFFFFFFFu)
            break;
        n++;
    }
    if (n + 2u > cap_rows)
        return -1;
    copy_local(tab + (n + 1u) * stride, tab + n * stride, stride);
    copy_local(tab + n * stride, new_row, stride);
    return 0;
}

static const u8 *find_u16_tab_row(const u8 *tab, u32 stride, u32 cap_rows, u16 target_id)
{
    u32 n = 0u;
    while (n < cap_rows) {
        u16 key = (u16)((u32)tab[n * stride] | ((u32)tab[n * stride + 1u] << 8));
        if (key == 0xFFFFu)
            break;
        if (key == target_id)
            return tab + n * stride;
        n++;
    }
    return 0;
}

static u32 fmt11_size(const struct s5m2_ps_icon_desc *ic)
{
    u32 coords = (24u + ic->ncmds + 7u) & ~7u;
    return ((coords + 4u * ic->ncoords + 7u) & ~7u) + 56u;
}

static int alloc_fmt11_icon(const struct s5m2_core_api *api,
                            const struct s5m2_ps_icon_desc *ic, u32 *cursor,
                            u64 *out_buf_va, u64 *out_meta_va)
{
    u32 pos = 24u, i, cmds_off, coords_off, pd_off, ld_off, layers_off, meta_off, total;
    u8 *buf;
    u64 base_va;

    if (!ic || ic->w == 0u || !ic->cmds || !ic->coords)
        return -1;
    cmds_off = pos;
    pos += ic->ncmds;
    pos = (pos + 7u) & ~7u;
    coords_off = pos;
    pos += (u32)ic->ncoords * 4u;
    pos = (pos + 7u) & ~7u;
    total = (pos + 56u + 7u) & ~7u;
    if ((*cursor) + total > ICON_POOL_CAP)
        return -2;

    buf = &s_icon_pool[(*cursor)];
    base_va = (u64)buf;
    zero_local(buf, total);

    for (i = 0u; i < ic->ncmds; i++)
        buf[cmds_off + i] = ic->cmds[i];
    for (i = 0u; i < ic->ncoords; i++)
        wr32_buf(buf + coords_off + i * 4u, ic->coords[i]);

    pd_off = pos;
    wr64_buf(buf + pd_off + 0u, (u64)ic->ncmds);
    wr64_buf(buf + pd_off + 8u, base_va + cmds_off);
    wr64_buf(buf + pd_off + 16u, base_va + coords_off);
    pos += 24u;

    ld_off = pos;
    wr64_buf(buf + ld_off + 0u, ic->color_id);
    wr64_buf(buf + ld_off + 8u, base_va + pd_off);
    pos += 16u;

    layers_off = pos;
    wr64_buf(buf + layers_off, base_va + ld_off);
    pos += 8u;

    meta_off = pos;
    wr64_buf(buf + meta_off, 0ULL);

    wr16_buf(buf + 0u, 11u);
    wr16_buf(buf + 2u, ic->w);
    wr16_buf(buf + 4u, ic->h);
    wr16_buf(buf + 6u, 0u);
    wr32_buf(buf + 8u, 1u);
    wr32_buf(buf + 12u, 0u);
    wr64_buf(buf + 16u, base_va + layers_off);

    api->clean_dcache(buf, total);
    (*cursor) += total;
    *out_buf_va = base_va;
    *out_meta_va = base_va + meta_off;
    return 0;
}

#endif /* PS_MGR_TABLES_H */
