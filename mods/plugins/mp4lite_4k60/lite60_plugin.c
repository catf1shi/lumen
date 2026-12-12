/* mods/mp4lite_4k60/lite60_plugin.c -- L3 Hot-Loadable Plugin for MP4 Lite 4K 59.94p 50Mbps (S9 spec).
 *
 * Deployed on SD card at \LUMIX\MODS\LITE60.LMD (Slot 5 @ 0x102A60000) and listed in
 * \LUMIX\MODS\LIST.TXT. Applies the exact byte-equivalent runtime modifications of
 * mods/mp4lite_4k60 (05_program + 06_compress_pr + 07_postboot1 + 27_osddata) through
 * the guarded S5M2 Core API, cloning donor tables directly from live DRAM and persisting
 * state/boot counters in SD card A/B ping-pong KV (\LUMIX\UD_A.BIN & UD_B.BIN).
 *
 * Constraints (enforced by tools/build_lmod.py):
 *   - Freestanding AArch64 C, -mstrict-align, -fno-builtin, zero FP/SIMD/LSE
 *   - Fail-closed full anchor validation before writing the first byte
 */
#include "../../sd_loader/core_api.h"

#define BASE05 0x10F926000ULL
#define BASE06 0x11CA36000ULL
#define BASE07 0x11EDB6000ULL
#define BASE27 0x11FDD6000ULL

#define VA_FN_SET_REC_QUALITY 0x11CF78D60ULL

/* 05_program offsets relative to rtos.bin (slot 0 @ BASE05) */
#define OFF05_SLOTS         0x000DAAB8ULL
#define OFF05_SLOT_01F9     0x000DAAC8ULL
#define OFF05_ROW_01F8      0x0012CB10ULL
#define OFF05_ROW_01F9      0x0012CB38ULL
#define VA_05_ACTIVE_SLOTS  0x10F9FF098ULL

/* 06_compress_pr offsets relative to BASE06 */
#define OFF06_GUARD_A    0x00132378ULL
#define OFF06_DESC       0x00132400ULL
#define OFF06_FIRST      0x00132418ULL
#define OFF06_PARAM      0x00132428ULL
#define OFF06_AUX12      0x00132488ULL
#define OFF06_NAME       0x00132498ULL
#define OFF06_LARGE      0x00132500ULL
#define OFF06_NEIGHBOURS 0x00132C50ULL
#define OFF06_DESC_CASE  0x00132D80ULL
#define OFF06_NAME_CASE  0x00132D88ULL
#define OFF06_LARGE_CASE 0x00132D90ULL
#define OFF06_AUX_CASE   0x00132D9CULL
#define OFF06_NORMALIZE  0x00132E00ULL

#define OFF06_REC_END    0x001C98028ULL
#define OFF06_PTR_N1     0x00422DE8ULL
#define OFF06_PTR_N2     0x004233F8ULL
#define OFF06_SCAN_LO    0x00422D10ULL
#define OFF06_SCAN_HI    0x00424FB0ULL
#define OFF06_BYTE_LIM   0x00424B18ULL
#define OFF06_GUARD_B    0x00550028ULL
#define OFF06_KEY_CASE   0x00550100ULL
#define OFF06_KEY_THUNK  0x00550108ULL
#define OFF06_JUMP_01F9  0x01D124DEULL
#define OFF06_ALLOW_END  0x01D2122CULL

#define OFF06_DONOR_PARAM 0x012012E8ULL
#define OFF06_DONOR_LARGE 0x012B8BC4ULL
#define OFF06_RATE_50M    0x011EC7F8ULL

#define REC_MODE_4K60 0x0391u
#define RCP_4K60      0x11BDu
#define RCP_DONOR     0x1066u
#define NOP_INSN      0xD503201Fu

/* 07_postboot1 offsets relative to BASE07 (dec_all - 0x200) */
#define FN_LOAD_OSDDATA_PAGE (BASE07 + 0x00179E30ULL)
#define OFF07_MENU_TILE      0x003B4FB8ULL
#define OFF07_MENU_FPS       0x003B7188ULL
#define OFF07_MENU_DESC      0x003B7C60ULL
#define OFF07_RID_4599_GID   0x003F7978ULL
#define OFF07_GBASE5         0x00507AF0ULL
#define GID_2831             0x2831u
#define GID_4K60_NEW         0x2CEDu
#define OFF07_GBASE5_NEW     (OFF07_GBASE5 + (u64)GID_4K60_NEW * 16ULL)
#define VA_DUMMY_GLYPH_PTR   0x12009B400ULL
#define VA_DUMMY_GLYPH_META  0x12009B410ULL
#define OFF07_STAT_GLYPH     0x0054F5C4ULL
#define OFF07_STAT_FPS       0x0035C92DULL
#define OFF07_PB_FMT         0x00548744ULL
#define OFF07_PB_A           0x00543A30ULL
#define OFF07_PB_B           0x00545050ULL
#define OFF07_PB_COMPACT     0x005472B8ULL

/* 27_osddata offsets relative to BASE27 (dec_all - 0x200) */
#define OFF27_CMD_DST        0x0085EB80ULL
#define OFF27_XY_DST         0x0085ECD0ULL
#define OFF27_NEW_GLYPH_HDR  0x0085FBC0ULL
#define OFF27_DESC_2831      0x0085FE70ULL

typedef void (*fn_load_osd_page)(u64 page_idx);

/* Static .bss scratch staging (avoids stack bloat and keeps plugin payload tiny) */
static u8 s_large_buf[0x74C];
static u8 s_tile_cmds[0x11E];
static u8 s_tile_coords[0xEE0];
static u8 s_param_buf[96];
static u8 s_row_buf[60];
static u8 s_nbr_buf[296];
static u8 s_old_cmds[0x11E];
static u8 s_old_xy[0xEE0];

static u8 rd8(u64 va) { return *(const volatile u8 *)va; }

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

static void wr16_buf(u8 *p, u16 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
}

static void wr32_buf(u8 *p, u32 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
    p[2] = (u8)((v >> 16) & 0xFFu);
    p[3] = (u8)((v >> 24) & 0xFFu);
}

static void wr64_buf(u8 *p, u64 v)
{
    wr32_buf(p, (u32)(v & 0xFFFFFFFFu));
    wr32_buf(p + 4, (u32)(v >> 32));
}

static void copy_from_dram(u8 *dst, u64 src_va, u32 len)
{
    const volatile u8 *s = (const volatile u8 *)src_va;
    volatile u8 *d = (volatile u8 *)dst;
    u32 i;
    for (i = 0u; i < len; i++)
        d[i] = s[i];
}

static int eq_bytes(u64 va, const u8 *exp, u32 len)
{
    u32 i;
    for (i = 0u; i < len; i++) {
        if (rd8(va + i) != exp[i])
            return 0;
    }
    return 1;
}

static int is_all_zero(u64 va, u32 len)
{
    u32 i;
    for (i = 0u; i < len; i++) {
        if (rd8(va + i) != 0u)
            return 0;
    }
    return 1;
}

static u32 enc_branch(u64 pc, u64 target, int is_bl)
{
    i64 dist = (i64)(target - pc);
    u32 imm26 = (u32)((dist >> 2) & 0x03FFFFFF);
    return (is_bl ? 0x94000000u : 0x14000000u) | imm26;
}

static u32 enc_adr(u32 reg, u64 pc, u64 target)
{
    i64 dist = (i64)(target - pc);
    u32 immlo = (u32)(dist & 3);
    u32 immhi = (u32)((dist >> 2) & 0x7FFFF);
    return 0x10000000u | (immlo << 29) | (immhi << 5) | (reg & 31u);
}

static u32 enc_movz(u32 reg, u32 imm16)
{
    return 0x52800000u | ((imm16 & 0xFFFFu) << 5) | (reg & 31u);
}

static u32 enc_movz_x(u32 reg, u32 imm16)
{
    return 0xD2800000u | ((imm16 & 0xFFFFu) << 5) | (reg & 31u);
}

struct sel_desc {
    u32 table;
    u32 origin;
    u32 override_target;
    u16 width;
    u16 first;
};

static const struct sel_desc k_selectors[12] = {
    { 0x1148528u, 0x139A38u, OFF06_LARGE_CASE, 2u, 0x1001u },
    { 0x1148E30u, 0x13F4C0u, 0x13F560u,        2u, 0x1001u },
    { 0x1149734u, 0x13FC70u, 0x13FCD4u,        1u, 0x1001u },
    { 0x114A280u, 0x14028Cu, 0u,               1u, 0x1001u },
    { 0x114A4C0u, 0x1404F0u, 0u,               1u, 0x1001u },
    { 0x114A944u, 0x140670u, 0u,               2u, 0x1001u },
    { 0x114B8D4u, 0x141134u, 0u,               2u, 0x1001u },
    { 0x11C05F8u, 0u,        0u,               4u, 0x1001u },
    { 0x114C624u, 0x142038u, OFF06_DESC_CASE,  2u, 0x1001u },
    { 0x114D1C4u, 0x147AECu, OFF06_AUX_CASE,   2u, 0x1001u },
    { 0x114D644u, 0x14A8D0u, 0u,               2u, 0x1001u },
    { 0x114DAC4u, 0x14AF74u, OFF06_NAME_CASE,  2u, 0x0001u },
};

static const u32 k_classifiers[5] = {
    0x139720u, 0x13F0A0u, 0x13F320u, 0x13FE40u, 0x141E60u,
};
static const u32 k_cls_orig[5] = {
    0xAA0103E2u, 0xA9BF7BF3u, 0x713FFC1Fu, 0xA9BF7BF3u, 0xAA0103E2u,
};

struct tile_seg {
    u32 ops_lo, ops_hi, xy_lo, xy_hi;
};

static const struct tile_seg k_tile_segs[4] = {
    { 0xE54680u, 0xE546C0u, 0xE547A0u, 0xE54C00u },
    { 0x85FEDFu, 0x85FF08u, 0x86026Cu, 0x86043Cu },
    { 0x85FFE6u, 0x860007u, 0x860F78u, 0x8611A8u },
    { 0xE54708u, 0xE5479Cu, 0xE55040u, 0xE556C0u },
};

static const u32 k_old30[10] = { 0x1F8u, 11u, 11u, 3u, 1u, 50u, 1u, 1u, 0u, 1u };
static const u32 k_old25[10] = { 0x1F9u, 11u, 11u, 2u, 1u, 50u, 1u, 1u, 0u, 1u };

static const u8 k_pb_fmt_old[4]  = { 0x22, 0x77, 0x09, 0x00 };
static const u8 k_pb_fmt_new[4]  = { 0x22, 0x91, 0x0C, 0x00 };
static const u8 k_pb_a_old[12]   = { 0x27, 0x04, 0x0E, 0x3C, 0x17, 0x3C, 0xBB, 0x32, 0xCE, 0x32, 0x1C, 0x3C };
static const u8 k_pb_a_new[12]   = { 0x91, 0x03, 0x97, 0x45, 0x17, 0x3C, 0xC4, 0x32, 0xCE, 0x32, 0x1C, 0x3C };
static const u8 k_pb_b_old[12]   = { 0x27, 0x04, 0x77, 0x37, 0xC9, 0x3B, 0x7D, 0x37, 0xD0, 0x3B, 0xFF, 0xFF };
static const u8 k_pb_b_new[12]   = { 0x91, 0x03, 0x92, 0x45, 0xC9, 0x3B, 0x7D, 0x37, 0xD0, 0x3B, 0xFF, 0xFF };
static const u8 k_pb_cmp_old[12] = { 0x10, 0x6F, 0x09, 0x00, 0x3C, 0x25, 0x3C, 0x25, 0xFF, 0xFF, 0x00, 0x00 };
static const u8 k_pb_cmp_new[12] = { 0x22, 0x91, 0x0C, 0x00, 0x35, 0x25, 0x35, 0x25, 0xFF, 0xFF, 0x00, 0x00 };

static const char k_rcp_name[48] = "RCP_MODE_3840x2160_HEVC_420_IBBP_50M_59p_2SLICE";

static int op_arity(u8 op)
{
    switch (op) {
    case 0u: return 0;
    case 2u: case 4u: case 5u: return 2;
    case 6u: case 7u: case 8u: case 9u: return 1;
    case 12u: case 13u: return 6;
    default: return -1;
    }
}

static int check_disp_pair(u64 off07, u16 old30, u16 old25)
{
    u64 va = BASE07 + off07;
    return rd16(va) == 0x01F8u && rd16(va + 2ULL) == old30 &&
           rd16(va + 4ULL) == old30 && rd16(va + 6ULL) == 0u &&
           rd16(va + 8ULL) == 0x01F9u && rd16(va + 10ULL) == old25 &&
           rd16(va + 12ULL) == old25 && rd16(va + 14ULL) == 0u;
}

static int is_05_active(void)
{
    return rd16(BASE05 + OFF05_SLOT_01F9) == 0x01F9u &&
           rd32(BASE05 + OFF05_ROW_01F9 + 8ULL) == 5u &&
           rd32(BASE05 + OFF05_ROW_01F9 + 12ULL) == 7u;
}

static int is_06_07_27_active(void)
{
    return rd32(BASE06 + OFF06_KEY_THUNK) == NOP_INSN &&
           rd16(BASE07 + OFF07_STAT_GLYPH) == 0x3C17u &&
           rd16(BASE07 + OFF07_RID_4599_GID) == GID_4K60_NEW &&
           rd64(BASE27 + OFF27_DESC_2831) == 0x11EULL;
}

static void preload_osddata_pages(void)
{
    static const u64 k_pages[6] = { 0x85Eu, 0x85Fu, 0x860u, 0x861u, 0xE54u, 0xE55u };
    fn_load_osd_page load_page = (fn_load_osd_page)FN_LOAD_OSDDATA_PAGE;
    u32 i;
    for (i = 0u; i < 6u; i++)
        load_page(k_pages[i]);
}

static int verify_05_anchors(void)
{
    u32 i;
    if (rd16(BASE05 + OFF05_SLOTS) != 0x01F8u || rd16(BASE05 + OFF05_SLOTS + 2ULL) != 0x0101u ||
        rd16(BASE05 + OFF05_SLOTS + 16ULL) != 0x81F8u || rd16(BASE05 + OFF05_SLOTS + 18ULL) != 0x0101u ||
        rd16(BASE05 + OFF05_SLOTS + 32ULL) != 0xFFFFu || rd16(BASE05 + OFF05_SLOTS + 34ULL) != 0u)
        return -10;
    for (i = 0u; i < 10u; i++) {
        if (rd32(BASE05 + OFF05_ROW_01F8 + i * 4ULL) != k_old30[i] ||
            rd32(BASE05 + OFF05_ROW_01F9 + i * 4ULL) != k_old25[i])
            return -11;
    }
    return 0;
}

static int verify_all_anchors(void)
{
    u32 i, limit_cnt = 0u;
    u32 cmd_pos = 0u, xy_pos = 0u;
    int rc;
    u64 p;

    /* 1. 05_program */
    rc = verify_05_anchors();
    if (rc != 0)
        return rc;

    /* 2. 06_compress_pr */
    if (rd32(BASE06 + OFF06_GUARD_A) != 0x14000400u ||
        rd32(BASE06 + OFF06_GUARD_B) != 0x14000400u)
        return -20;
    if (!is_all_zero(BASE06 + OFF06_DESC, (OFF06_NORMALIZE + 24u * 5u) - OFF06_DESC) ||
        !is_all_zero(BASE06 + OFF06_KEY_CASE, 20u))
        return -21;
    if (rd64(BASE06 + OFF06_PTR_N1) != BASE06 + OFF06_REC_END ||
        rd64(BASE06 + OFF06_PTR_N2) != BASE06 + OFF06_REC_END + 40ULL)
        return -22;
    for (p = BASE06 + OFF06_SCAN_LO; p < BASE06 + OFF06_SCAN_HI; p += 4ULL) {
        if ((rd32(p) & 0x7FFFFC1Fu) == (0x7100001Fu | (650u << 10)))
            limit_cnt++;
    }
    if (limit_cnt != 52u || rd32(BASE06 + OFF06_BYTE_LIM) != 0xD2930B02u)
        return -23;
    for (i = 0u; i < 5u; i++) {
        if (rd32(BASE06 + k_classifiers[i]) != k_cls_orig[i])
            return -24;
    }
    if (rd16(BASE06 + OFF06_JUMP_01F9) != 0x00E4u ||
        rd32(BASE06 + OFF06_ALLOW_END) != 0x0000FFFFu)
        return -25;

    /* 3. 07_postboot1 */
    if (!check_disp_pair(OFF07_MENU_TILE, 0x459Au, 0x4599u) ||
        !check_disp_pair(OFF07_MENU_FPS,  0x1771u, 0x1772u) ||
        !check_disp_pair(OFF07_MENU_DESC, 0x237Fu, 0x2380u))
        return -30;
    if (rd16(BASE07 + OFF07_STAT_GLYPH) != 0x4598u ||
        rd8(BASE07 + OFF07_STAT_FPS) != 0x1Cu ||
        !eq_bytes(BASE07 + OFF07_PB_FMT, k_pb_fmt_old, 4u) ||
        !eq_bytes(BASE07 + OFF07_PB_A, k_pb_a_old, 12u) ||
        !eq_bytes(BASE07 + OFF07_PB_B, k_pb_b_old, 12u) ||
        !eq_bytes(BASE07 + OFF07_PB_COMPACT, k_pb_cmp_old, 12u))
        return -31;
    if (rd16(BASE07 + OFF07_RID_4599_GID) != GID_2831)
        return -32;
    if (rd64(BASE07 + OFF07_GBASE5_NEW) != VA_DUMMY_GLYPH_PTR ||
        rd64(BASE07 + OFF07_GBASE5_NEW + 8ULL) != VA_DUMMY_GLYPH_META)
        return -33;

    /* 4. 27_osddata */
    if (rd64(BASE27 + OFF27_DESC_2831) != 0x14AULL ||
        rd64(BASE27 + OFF27_DESC_2831 + 8ULL) != 0x120634B80ULL ||
        rd64(BASE27 + OFF27_DESC_2831 + 16ULL) != 0x120634CD0ULL)
        return -40;
    for (i = 0u; i < 4u; i++) {
        u32 olen = k_tile_segs[i].ops_hi - k_tile_segs[i].ops_lo;
        u32 xlen = k_tile_segs[i].xy_hi - k_tile_segs[i].xy_lo;
        u32 j, consumed = 0u;
        if (cmd_pos + olen > sizeof(s_tile_cmds) || xy_pos + xlen > sizeof(s_tile_coords))
            return -41;
        copy_from_dram(&s_tile_cmds[cmd_pos], BASE27 + k_tile_segs[i].ops_lo, olen);
        copy_from_dram(&s_tile_coords[xy_pos], BASE27 + k_tile_segs[i].xy_lo, xlen);
        if (s_tile_cmds[cmd_pos] != 2u || s_tile_cmds[cmd_pos + olen - 1u] != 0u)
            return -42;
        for (j = 0u; j < olen; j++) {
            int ar = op_arity(s_tile_cmds[cmd_pos + j]);
            if (ar < 0)
                return -43;
            consumed += (u32)ar;
        }
        if (consumed * 4u != xlen)
            return -44;
        cmd_pos += olen;
        xy_pos += xlen;
    }
    if (cmd_pos != 0x11Eu || xy_pos != 0xEE0u)
        return -45;
    return 0;
}

static int sync_05_active_slots(const struct s5m2_core_api *api)
{
    if (rd16(VA_05_ACTIVE_SLOTS) == 0x01F8u &&
        rd16(VA_05_ACTIVE_SLOTS + 16ULL) == 0x81F8u &&
        rd16(VA_05_ACTIVE_SLOTS + 32ULL) == 0xFFFFu &&
        rd8(VA_05_ACTIVE_SLOTS + 19ULL) == 0x01u) {
        u8 act_old[4], act_new[4];
        copy_from_dram(act_old, VA_05_ACTIVE_SLOTS + 16ULL, 4u);
        act_new[0] = 0xF9u;
        act_new[1] = 0x01u;
        act_new[2] = 0x04u;
        act_new[3] = 0x01u;
        if (api->patch_bytes(VA_05_ACTIVE_SLOTS + 16ULL, act_old, act_new, 4u) != 0)
            return -104;
    }
    return 0;
}

static int apply_05(const struct s5m2_core_api *api)
{
    if (api->patch_u16(BASE05 + OFF05_SLOT_01F9, 0x81F8u, 0x01F9u) != 0)
        return -101;
    if (api->patch_u32(BASE05 + OFF05_ROW_01F9 + 8ULL, 11u, 5u) != 0)
        return -102;
    if (api->patch_u32(BASE05 + OFF05_ROW_01F9 + 12ULL, 2u, 7u) != 0)
        return -103;
    return sync_05_active_slots(api);
}

static int apply_06(const struct s5m2_core_api *api)
{
    u8 desc_buf[24], first_buf[16], aux_buf[12], case_buf[12], cls_buf[24], key_buf[20];
    u64 p;
    u32 i;

    /* Neighbour tables relocated to zero cave + pointer fixups */
    copy_from_dram(s_nbr_buf, BASE06 + OFF06_REC_END, 296u);
    if (api->patch_zero_fill(BASE06 + OFF06_NEIGHBOURS, s_nbr_buf, 296u) != 0)
        return -201;
    {
        u8 exp_ptr[8], new_ptr[8];
        wr64_buf(exp_ptr, BASE06 + OFF06_REC_END);
        wr64_buf(new_ptr, BASE06 + OFF06_NEIGHBOURS);
        if (api->patch_bytes(BASE06 + OFF06_PTR_N1, exp_ptr, new_ptr, 8u) != 0)
            return -202;
        wr64_buf(exp_ptr, BASE06 + OFF06_REC_END + 40ULL);
        wr64_buf(new_ptr, BASE06 + OFF06_NEIGHBOURS + 40ULL);
        if (api->patch_bytes(BASE06 + OFF06_PTR_N2, exp_ptr, new_ptr, 8u) != 0)
            return -203;
    }

    /* New RecMode 0x391 row @ REC_END (cloned from 0x1C940A4, 60 bytes) */
    copy_from_dram(s_row_buf, BASE06 + 0x1C940A4ULL, 60u);
    wr32_buf(s_row_buf + 0x00u, REC_MODE_4K60);
    wr32_buf(s_row_buf + 0x18u, 50000000u);
    wr32_buf(s_row_buf + 0x1Cu, 0u);
    wr32_buf(s_row_buf + 0x2Cu, RCP_4K60);
    wr32_buf(s_row_buf + 0x34u, 0x0044504Du); /* "MPD\0" */
    if (api->patch_bytes(BASE06 + OFF06_REC_END, s_nbr_buf, s_row_buf, 60u) != 0)
        return -204;

    /* Bump 52 cmp #650 limits to #651 and byte-scan limit 39000 -> 39060 */
    for (p = BASE06 + OFF06_SCAN_LO; p < BASE06 + OFF06_SCAN_HI; p += 4ULL) {
        u32 insn = rd32(p);
        if ((insn & 0x7FFFFC1Fu) == (0x7100001Fu | (650u << 10))) {
            if (api->patch_u32(p, insn, insn + 0x400u) != 0)
                return -205;
        }
    }
    if (api->patch_u32(BASE06 + OFF06_BYTE_LIM, 0xD2930B02u,
                       0xD2800002u | (((651u * 0x3Cu) & 0xFFFFu) << 5)) != 0)
        return -206;

    /* Private RCP 0x11BD data objects in zero cave */
    wr64_buf(desc_buf + 0x00u, BASE06 + OFF06_FIRST);
    wr64_buf(desc_buf + 0x08u, BASE06 + OFF06_RATE_50M);
    wr64_buf(desc_buf + 0x10u, BASE06 + OFF06_PARAM);
    if (api->patch_zero_fill(BASE06 + OFF06_DESC, desc_buf, 24u) != 0)
        return -207;

    wr32_buf(first_buf + 0x00u, 0x1400000u);
    wr32_buf(first_buf + 0x04u, 0x0010000u);
    wr32_buf(first_buf + 0x08u, 0x0E00000u);
    wr32_buf(first_buf + 0x0Cu, 0x1600000u);
    if (api->patch_zero_fill(BASE06 + OFF06_FIRST, first_buf, 16u) != 0)
        return -208;

    copy_from_dram(s_param_buf, BASE06 + OFF06_DONOR_PARAM, 96u);
    wr32_buf(s_param_buf + 0x2Cu, 48000000u);
    wr32_buf(s_param_buf + 0x30u, 50000u);
    if (api->patch_zero_fill(BASE06 + OFF06_PARAM, s_param_buf, 96u) != 0)
        return -209;

    if (api->patch_zero_fill(BASE06 + OFF06_NAME, k_rcp_name, 48u) != 0)
        return -210;

    wr32_buf(aux_buf + 0x00u, 0x1000000u);
    wr32_buf(aux_buf + 0x04u, 0x0C00000u);
    wr32_buf(aux_buf + 0x08u, 0x1600000u);
    if (api->patch_zero_fill(BASE06 + OFF06_AUX12, aux_buf, 12u) != 0)
        return -211;

    copy_from_dram(s_large_buf, BASE06 + OFF06_DONOR_LARGE, 0x74Cu);
    wr32_buf(s_large_buf + 0x084u, (u32)(-6));
    wr32_buf(s_large_buf + 0x4CCu, 21000000u);
    wr32_buf(s_large_buf + 0x4D0u, 20000000u);
    if (api->patch_zero_fill(BASE06 + OFF06_LARGE, s_large_buf, 0x74Cu) != 0)
        return -212;

    /* 4 RCP getter case stubs */
    wr32_buf(case_buf + 0x00u, enc_adr(1u, OFF06_DESC_CASE, OFF06_DESC));
    wr32_buf(case_buf + 0x04u, enc_branch(OFF06_DESC_CASE + 4ULL, 0x141F80ULL, 0));
    if (api->patch_zero_fill(BASE06 + OFF06_DESC_CASE, case_buf, 8u) != 0)
        return -213;

    wr32_buf(case_buf + 0x00u, enc_adr(0u, OFF06_NAME_CASE, OFF06_NAME));
    wr32_buf(case_buf + 0x04u, 0xD65F03C0u); /* ret */
    if (api->patch_zero_fill(BASE06 + OFF06_NAME_CASE, case_buf, 8u) != 0)
        return -214;

    wr32_buf(case_buf + 0x00u, enc_movz_x(2u, 0x74Cu));
    wr32_buf(case_buf + 0x04u, enc_adr(1u, OFF06_LARGE_CASE + 4ULL, OFF06_LARGE));
    wr32_buf(case_buf + 0x08u, enc_branch(OFF06_LARGE_CASE + 8ULL, 0x13D790ULL, 0));
    if (api->patch_zero_fill(BASE06 + OFF06_LARGE_CASE, case_buf, 12u) != 0)
        return -215;

    wr32_buf(case_buf + 0x00u, enc_movz_x(2u, 12u));
    wr32_buf(case_buf + 0x04u, enc_adr(1u, OFF06_AUX_CASE + 4ULL, OFF06_AUX12));
    wr32_buf(case_buf + 0x08u, enc_branch(OFF06_AUX_CASE + 8ULL, 0x149054ULL, 0));
    if (api->patch_zero_fill(BASE06 + OFF06_AUX_CASE, case_buf, 12u) != 0)
        return -216;

    /* 12 RCP selector table slots */
    for (i = 0u; i < 12u; i++) {
        u64 src_va = BASE06 + k_selectors[i].table +
                     (u64)(RCP_DONOR - k_selectors[i].first) * k_selectors[i].width;
        u64 dst_va = BASE06 + k_selectors[i].table +
                     (u64)(RCP_4K60 - k_selectors[i].first) * k_selectors[i].width;
        u8 src_b[4], old_b[4], new_b[4];
        copy_from_dram(src_b, src_va, k_selectors[i].width);
        if (k_selectors[i].override_target != 0u) {
            i64 delta = (i64)k_selectors[i].override_target - (i64)k_selectors[i].origin;
            u32 sval = (u32)(delta >> 2);
            if (k_selectors[i].width == 1u)
                new_b[0] = (u8)(sval & 0xFFu);
            else
                wr16_buf(new_b, (u16)(sval & 0xFFFFu));
        } else {
            u32 k;
            for (k = 0u; k < k_selectors[i].width; k++)
                new_b[k] = src_b[k];
        }
        copy_from_dram(old_b, dst_va, k_selectors[i].width);
        if (api->patch_bytes(dst_va, old_b, new_b, k_selectors[i].width) != 0)
            return -217;
    }

    /* 5 classifier stubs normalizing 0x11BD -> 0x1066 */
    for (i = 0u; i < 5u; i++) {
        u32 stub_off = (u32)OFF06_NORMALIZE + 24u * i;
        u32 func_off = k_classifiers[i];
        wr32_buf(cls_buf + 0x00u, enc_movz(16u, RCP_4K60));
        wr32_buf(cls_buf + 0x04u, 0x6B10001Fu); /* cmp w0, w16 */
        wr32_buf(cls_buf + 0x08u, 0x54000041u); /* b.ne +8 */
        wr32_buf(cls_buf + 0x0Cu, enc_movz(0u, RCP_DONOR));
        wr32_buf(cls_buf + 0x10u, k_cls_orig[i]);
        wr32_buf(cls_buf + 0x14u, enc_branch(stub_off + 20ULL, func_off + 4ULL, 0));
        if (api->patch_zero_fill(BASE06 + stub_off, cls_buf, 24u) != 0)
            return -218;
        if (api->patch_u32(BASE06 + func_off, k_cls_orig[i], enc_branch(func_off, stub_off, 0)) != 0)
            return -219;
    }

    /* KEY_CASE @ 0x550100 (with THUNK 0x550108 = NOP) + jump table + 59.94Hz member list */
    wr32_buf(key_buf + 0x00u, 0x37780000u | ((((u32)((0x548168 - (i64)OFF06_KEY_CASE) >> 2)) & 0x3FFFu) << 5));
    wr32_buf(key_buf + 0x04u, enc_branch(OFF06_KEY_CASE + 4ULL, 0x7B6CB0ULL, 1));
    wr32_buf(key_buf + 0x08u, NOP_INSN);
    wr32_buf(key_buf + 0x0Cu, enc_movz(1u, REC_MODE_4K60));
    wr32_buf(key_buf + 0x10u, enc_branch(OFF06_KEY_CASE + 16ULL, 0x547DDCULL, 0));
    if (api->patch_zero_fill(BASE06 + OFF06_KEY_CASE, key_buf, 20u) != 0)
        return -220;

    if (api->patch_u16(BASE06 + OFF06_JUMP_01F9, 0x00E4u,
                       (u16)(((OFF06_KEY_CASE - 0x547DD8ULL) >> 2) & 0xFFFFu)) != 0)
        return -221;
    if (api->patch_u32(BASE06 + OFF06_ALLOW_END, 0x0000FFFFu, 0xFFFF01F9u) != 0)
        return -222;
    return 0;
}

static int apply_07_and_27(const struct s5m2_core_api *api)
{
    u8 old_disp[4], new_disp[4], cnt_old[8], cnt_new[8];
    u8 old_glyph[72], new_glyph[72];
    u8 old_gbase[16], new_gbase[16];

    /* 07 menu framerate + description */
    wr16_buf(old_disp, 0x1772u);
    wr16_buf(old_disp + 2, 0x1772u);
    wr16_buf(new_disp, 0x176Fu);
    wr16_buf(new_disp + 2, 0x176Fu);
    if (api->patch_bytes(BASE07 + OFF07_MENU_FPS + 10ULL, old_disp, new_disp, 4u) != 0)
        return -301;

    wr16_buf(old_disp, 0x2380u);
    wr16_buf(old_disp + 2, 0x2380u);
    wr16_buf(new_disp, 0x1BA1u);
    wr16_buf(new_disp + 2, 0x1BA1u);
    if (api->patch_bytes(BASE07 + OFF07_MENU_DESC + 10ULL, old_disp, new_disp, 4u) != 0)
        return -302;

    /* 07 viewfinder statusline (docs/122) + playback DISP (docs/123) */
    if (api->patch_u16(BASE07 + OFF07_STAT_GLYPH, 0x4598u, 0x3C17u) != 0)
        return -303;
    if (api->patch_u8(BASE07 + OFF07_STAT_FPS, 0x1Cu, 0x17u) != 0)
        return -304;
    if (api->patch_bytes(BASE07 + OFF07_PB_FMT, k_pb_fmt_old, k_pb_fmt_new, 4u) != 0)
        return -305;
    if (api->patch_bytes(BASE07 + OFF07_PB_A, k_pb_a_old, k_pb_a_new, 12u) != 0)
        return -306;
    if (api->patch_bytes(BASE07 + OFF07_PB_B, k_pb_b_old, k_pb_b_new, 12u) != 0)
        return -307;
    if (api->patch_bytes(BASE07 + OFF07_PB_COMPACT, k_pb_cmp_old, k_pb_cmp_new, 12u) != 0)
        return -308;

    /* 27 tile 2831 OpenVG commands & coords */
    copy_from_dram(s_old_cmds, BASE27 + OFF27_CMD_DST, 0x11Eu);
    copy_from_dram(s_old_xy, BASE27 + OFF27_XY_DST, 0xEE0u);
    if (api->patch_bytes(BASE27 + OFF27_CMD_DST, s_old_cmds, s_tile_cmds, 0x11Eu) != 0)
        return -401;
    if (api->patch_bytes(BASE27 + OFF27_XY_DST, s_old_xy, s_tile_coords, 0xEE0u) != 0)
        return -402;
    wr64_buf(cnt_old, 0x14AULL);
    wr64_buf(cnt_new, 0x11EULL);
    if (api->patch_bytes(BASE27 + OFF27_DESC_2831, cnt_old, cnt_new, 8u) != 0)
        return -403;

    /* Fresh 72-byte glyph object in 27+0x85FBC0 slack + GBASE5[0x2CED] + RID 0x4599 -> 0x2CED */
    copy_from_dram(old_glyph, BASE27 + OFF27_NEW_GLYPH_HDR, 72u);
    /* +0x00 (24 B): <HHHHIIQ = (11, 42, 24, 0, 1, 0, BASE27 + 0x85FC00) */
    wr16_buf(new_glyph + 0x00u, 11u);
    wr16_buf(new_glyph + 0x02u, 42u);
    wr16_buf(new_glyph + 0x04u, 24u);
    wr16_buf(new_glyph + 0x06u, 0u);
    wr32_buf(new_glyph + 0x08u, 1u);
    wr32_buf(new_glyph + 0x0Cu, 0u);
    wr64_buf(new_glyph + 0x10u, BASE27 + OFF27_NEW_GLYPH_HDR + 0x40ULL);
    /* +0x18 (24 B): <QQQ = (0x11E, cmd_dst, xy_dst) */
    wr64_buf(new_glyph + 0x18u, 0x11EULL);
    wr64_buf(new_glyph + 0x20u, BASE27 + OFF27_CMD_DST);
    wr64_buf(new_glyph + 0x28u, BASE27 + OFF27_XY_DST);
    /* +0x30 (16 B): <QQ = (7, BASE27 + 0x85FBD8) */
    wr64_buf(new_glyph + 0x30u, 7ULL);
    wr64_buf(new_glyph + 0x38u, BASE27 + OFF27_NEW_GLYPH_HDR + 0x18ULL);
    /* +0x40 (8 B): <Q = (BASE27 + 0x85FBF0) */
    wr64_buf(new_glyph + 0x40u, BASE27 + OFF27_NEW_GLYPH_HDR + 0x30ULL);
    if (api->patch_bytes(BASE27 + OFF27_NEW_GLYPH_HDR, old_glyph, new_glyph, 72u) != 0)
        return -404;

    wr64_buf(old_gbase + 0u, VA_DUMMY_GLYPH_PTR);
    wr64_buf(old_gbase + 8u, VA_DUMMY_GLYPH_META);
    wr64_buf(new_gbase + 0u, BASE27 + OFF27_NEW_GLYPH_HDR);
    wr64_buf(new_gbase + 8u, BASE27 + OFF27_NEW_GLYPH_HDR + 72ULL);
    if (api->patch_bytes(BASE07 + OFF07_GBASE5_NEW, old_gbase, new_gbase, 16u) != 0)
        return -309;
    if (api->patch_u16(BASE07 + OFF07_RID_4599_GID, GID_2831, GID_4K60_NEW) != 0)
        return -310;
    return 0;
}

static void record_kv_state(const struct s5m2_core_api *api)
{
    u32 boots = 0u;
    if (api->kv_get_u32("boot_cnt", &boots) != 0)
        boots = 0u;
    (void)api->kv_set_u32("boot_cnt", boots + 1u);
    (void)api->kv_set_u32("enabled", 1u);
    (void)api->kv_set_u32("qid", 0x01F9u);
    (void)api->kv_set_u32("recmode", REC_MODE_4K60);
    (void)api->kv_set_u32("rcp", RCP_4K60);
    (void)api->kv_flush();
}

static void clean_dcache_line(u64 va)
{
    u64 line = va & ~63ULL;
    __asm__ volatile("dc civac, %0\n dsb sy" ::"r"(line) : "memory");
}

typedef u64 (*fn_set_rq_t)(u64 a0, u64 a1, u64 a2, u64 a3);
static const struct s5m2_core_api *s_api = 0;
static fn_set_rq_t s_orig_set_rec_quality = 0;
static u32 s_hook_handle = 0u;

static u64 hk_set_rec_quality(u64 a0, u64 a1, u64 a2, u64 a3)
{
    u64 rc = 0ULL;
    if (s_orig_set_rec_quality)
        rc = s_orig_set_rec_quality(a0, a1, a2, a3);
    if (s_api && s_api->api_ver >= 6u && s_api->guarded_setting_sync)
        (void)s_api->guarded_setting_sync("lite60");
    return rc;
}

static void lite60_setup_guarded_setting(const struct s5m2_core_api *api)
{
    struct s5m2_guarded_setting gs;
    if (!api || api->api_ver < 6u)
        return;
    if (api->register_guarded_setting) {
        gs.kv_key = "gs_qid";
        gs.eep_va = 0x10F820268ULL;
        gs.live_va = 0x116092C7CULL;
        gs.width = 2u;
        gs.preserve_mask = 0x8000u;
        gs.custom_val = 0x01F9u;
        gs.fallback_val = 0x01F8u;
        gs.flags = S5M2_GS_FLAG_RESTORE_ON_BOOT;
        if (api->register_guarded_setting(&gs) == S5M2_GS_RESTORED && api->log_line)
            api->log_line("lite60 restored 4k60");
    }
    if (s_hook_handle == 0u && api->hook_inline) {
        (void)api->hook_inline(VA_FN_SET_REC_QUALITY, (void *)hk_set_rec_quality,
                               &s_hook_handle, (void **)&s_orig_set_rec_quality);
    }
}

static void lite60_on_deinit(u32 reason)
{
    static const u64 k_qid_addrs[2] = {
        0x10F820268ULL, /* eep_ow + 0x10268 (persisted MP4 Lite QID) */
        0x116092C7CULL, /* g_settings + 0x609C (live MP4 Lite QID) */
    };
    u32 i;

    if (reason != S5M2_DEINIT_PRE_FLUSH && reason != S5M2_DEINIT_POWER_OFF)
        return;

    for (i = 0u; i < 2u; i++) {
        volatile u16 *p = (volatile u16 *)k_qid_addrs[i];
        u16 v = *p;
        if ((v & 0x7FFFu) == 0x01F9u) {
            *p = (u16)((v & 0x8000u) | 0x01F8u);
            clean_dcache_line(k_qid_addrs[i]);
        }
    }
}

int mod_main(const struct s5m2_core_api *api)
{
    int rc, act05, act_rest;
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 2u)
        return -1;
    s_api = api;
    if (api->api_ver >= 4u && api->register_deinit)
        (void)api->register_deinit(lite60_on_deinit);

    act05 = is_05_active();
    act_rest = is_06_07_27_active();

    if (act05 && act_rest) {
        rc = sync_05_active_slots(api);
        if (rc != 0)
            return rc;
        lite60_setup_guarded_setting(api);
        if (api->log_line)
            api->log_line("lite60 already active");
        return 0;
    }

    if (!act05 && act_rest) {
        rc = verify_05_anchors();
        if (rc != 0)
            return rc;
        rc = apply_05(api);
        if (rc != 0)
            return rc;
        lite60_setup_guarded_setting(api);
        if (api->log_line)
            api->log_line("lite60 re-applied 05");
        record_kv_state(api);
        return 0;
    }

    if (act05 && !act_rest)
        return -9;

    preload_osddata_pages();
    rc = verify_all_anchors();
    if (rc != 0)
        return rc;

    rc = apply_05(api);
    if (rc != 0)
        return rc;
    rc = apply_06(api);
    if (rc != 0)
        return rc;
    rc = apply_07_and_27(api);
    if (rc != 0)
        return rc;

    lite60_setup_guarded_setting(api);
    if (api->log_line)
        api->log_line("lite60 applied ok");
    record_kv_state(api);
    return 0;
}
