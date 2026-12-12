/* mods/photo_style_mgr/ps_mgr_caves.h -- AArch64 encoders and table-driven mid-function cave stubs.
 *
 * Included by ps_mgr_plugin.c. Every cave allocated via api->cave_alloc() MUST be written
 * directly + flushed via api->flush_icache(), then hooked cleanly from target_va via
 * api->patch_u32() so Core rolls back the branch atomically on unload/power-off.
 */
#ifndef PS_MGR_CAVES_H
#define PS_MGR_CAVES_H

#include "ps_mgr_api.h"

#define BASE05 0x10F926000ULL
#define BASE06 0x11CA36000ULL
#define BASE07 0x11EDB6000ULL
#define BASE12 0x120F96000ULL

#define OFF06_R2Y_JBASE      0x008125F4ULL
#define OFF06_R2Y_VLOG_MERGE 0x00813D54ULL
#define OFF06_R2Y_B_DISP     0x008104E4ULL
#define ORIG_R2Y_B_DISP      0x39473A60u /* ldrb w0, [x19, #0x1ce] */
#define OFF06_R2Y_B_LOGP     0x0080DF00ULL
#define ORIG_R2Y_B_LOGP      0x39473A60u
#define OFF06_R2Y_B_LOOP     0x0080FA5CULL

#define OFF06_PEDESTAL_HOOK  0x0080E6F8ULL
#define ORIG_PEDESTAL_HOOK   0x39402660u /* ldrb w0, [x19, #9] */
#define OFF06_PEDESTAL_WRITE 0x0080F498ULL
#define OFF06_R2Y_BLK_HOOK   0x0080E430ULL
#define ORIG_R2Y_BLK_HOOK    0x39473A60u /* ldrb w0, [x19, #0x1ce] */
#define OFF06_R2Y_BLK_MERGE  0x0080E488ULL

#define OFF06_ISP_BLD1       0x00984708ULL
#define ORIG_ISP_BLD1        0x51002822u /* sub w2, w1, #0xa */
#define OFF06_ISP_BLD2       0x00984E70ULL
#define ORIG_ISP_BLD2        0x51002800u /* sub w0, w0, #0xa */

#define OFF06_EXP_SHIFT      0x002F7210ULL
#define ORIG_EXP_SHIFT       0x51002822u /* sub w2, w1, #0xa */
#define OFF06_DR1_SITE       0x007E739Cu
#define ORIG_DR1_SITE        0x510AAEB5u /* sub w21, w21, #0x2ab */
#define OFF06_DR2_SITE       0x007F678Cu
#define ORIG_DR2_SITE        0x39402400u /* ldrb w0, [x0, #9] */
#define OFF06_DR2_SKIP       0x007F75C8ULL
#define OFF06_DR3_SITE       0x00803EACu
#define OFF06_DR4_SITE       0x00803EB8u
#define ORIG_DR34_SITE       0x510AAF39u /* sub w25, w25, #0x2ab */

#define OFF06_SHOW_FN_LDRB   0x0056BFB0ULL
#define ORIG_SHOW_FN_LDRB    0x397C0421u /* ldrb w1, [x1, #0xf01] */
#define OFF06_SHOW_EFF_LDRB  0x0056C09CULL
#define OFF06_SHOW_CHK_LDRB  0x0056C698ULL
#define ORIG_SHOW_W0_LDRB    0x397C0400u /* ldrb w0, [x0, #0xf01] */

#define OFF06_TONE_BHI       0x004B0260ULL
#define ORIG_TONE_BHI        0x540012C8u /* b.hi 0x4B04B8 */
#define OFF06_TONE_BHI_CONT  0x004B0264ULL
#define OFF06_TONE_BHI_FAIL  0x004B04B8ULL
#define OFF06_TONE_SWITCH    0x004B1018ULL
#define ORIG_TONE_SWITCH     0x71008C1Fu /* cmp w0, #0x23 */
#define OFF06_TONE_RESUME_CL 0x004B148CULL
#define OFF06_TONE_RESUME_VL 0x004B0FA0ULL

#define OFF06_EXIF_TAB_CNT   0x00572D6Cu
#define ORIG_EXIF_TAB_CNT    0x7100683Fu /* cmp w1, #0x1a */

struct ps_tone_case_rec {
    u16 mode;
    u16 color_idx;
    u16 base_desc;
    u16 rsvd;
};

struct ps_pathb_tables {
    u64 cubes[28];
    u32 cache_ids[28];
    u8 log_params[28];
};

#define OFF06_SYNC_FAMILY 0x984060u
#define ORIG_SYNC_FAMILY  0x12001C21u
#define OFF06_CINE_B2B    0x7FC0A4u
#define ORIG_CINE_B2B     0x394022A0u

/* PQ.+0xb is the raw S5 style. Each scratch is overwritten by the displaced load. */
static const struct {
    u32 off, original;
    u8 ctx, scratch, operand;
} k_log_interp[] = {
    { 0x7E13D0u, 0x39402721u, 25, 1, 2  },
    { 0x7E4D44u, 0xB94A7701u, 24, 1, 2  },
    { 0x7EBEB4u, 0x394026C0u, 22, 0, 20 },
    { 0x7FB540u, 0x394026A1u, 21, 1, 22 },
};

struct ps_pedestal_rec {
    u16 enable;
    u16 w0;
    u16 w1;
    u16 w2;
};

struct ps_cinelike_dr_site {
    u32 off;
    u8 reg;
    u8 rsvd[3];
};

static const struct ps_cinelike_dr_site k_ps_cinelike_dr_sites[8] = {
    { 0x7E13B8u, 0u, {0} }, { 0x7E48D0u, 0u, {0} },
    { 0x7E4D2Cu, 0u, {0} }, { 0x7E8C0Cu, 0u, {0} },
    { 0x7F75CCu, 0u, {0} }, { 0x7FB528u, 0u, {0} },
    { 0x802F54u, 0u, {0} }, { 0x805478u, 1u, {0} },
};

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

static u32 enc_b(u64 src_va, u64 dst_va)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x14000000u | ((u32)delta & 0x03FFFFFFu);
}

static u32 enc_b_cond(u64 src_va, u64 dst_va, u32 cond)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x54000000u | (((u32)delta & 0x7FFFFu) << 5) | (cond & 0xFu);
}

static u32 enc_cbz_w(u32 rt, u64 src_va, u64 dst_va)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x34000000u | (((u32)delta & 0x7FFFFu) << 5) | (rt & 31u);
}

static u32 enc_cbnz_w(u32 rt, u64 src_va, u64 dst_va)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x35000000u | (((u32)delta & 0x7FFFFu) << 5) | (rt & 31u);
}

static u32 enc_tbz(u32 rt, u32 bit, u64 src_va, u64 dst_va)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x36000000u | ((bit & 31u) << 19) | (((u32)delta & 0x3FFFu) << 5) | (rt & 31u);
}

static u32 enc_tbnz(u32 rt, u32 bit, u64 src_va, u64 dst_va)
{
    i64 delta = ((i64)dst_va - (i64)src_va) / 4;
    return 0x37000000u | ((bit & 31u) << 19) | (((u32)delta & 0x3FFFu) << 5) | (rt & 31u);
}

static u32 enc_adrp(u64 pc_va, u64 target_va, u32 rd)
{
    i64 page_delta = ((i64)(target_va & ~0xFFFULL) - (i64)(pc_va & ~0xFFFULL)) / 4096;
    u32 immlo = (u32)page_delta & 3u;
    u32 immhi = ((u32)page_delta >> 2) & 0x7FFFFu;
    return 0x90000000u | (immlo << 29) | (immhi << 5) | (rd & 31u);
}

static u32 enc_add_imm(u32 rd, u32 rn, u32 imm12, int is64)
{
    u32 base = is64 ? 0x91000000u : 0x11000000u;
    return base | ((imm12 & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_add_x_imm12_lsl12(u32 rd, u32 rn, u32 imm12)
{
    return 0x91400000u | ((imm12 & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_sub_imm(u32 rd, u32 rn, u32 imm12, int is64)
{
    u32 base = is64 ? 0xD1000000u : 0x51000000u;
    return base | ((imm12 & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_cmp_imm(u32 rn, u32 imm12)
{
    return 0x7100001Fu | ((imm12 & 0xFFFu) << 10) | ((rn & 31u) << 5);
}

static u32 enc_movz_w(u32 rd, u32 imm16)
{
    return 0x52800000u | ((imm16 & 0xFFFFu) << 5) | (rd & 31u);
}

static u32 enc_ldr_x_lit_va(u32 rt, u64 insn_va, u64 lit_va)
{
    i64 delta = ((i64)lit_va - (i64)insn_va) / 4;
    return 0x58000000u | (((u32)delta & 0x7FFFFu) << 5) | (rt & 31u);
}

static u32 enc_ldr_x_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0xF9400000u | (((byte_off / 8u) & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_ldr_w_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0xB9400000u | (((byte_off / 4u) & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_ldrh_w_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0x79400000u | (((byte_off / 2u) & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_ldrb_w_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0x39400000u | ((byte_off & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_str_x_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0xF9000000u | (((byte_off / 8u) & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_str_w_off(u32 rt, u32 rn, u32 byte_off)
{
    return 0xB9000000u | (((byte_off / 4u) & 0xFFFu) << 10) | ((rn & 31u) << 5) | (rt & 31u);
}

static u32 enc_and_w_ff(u32 rd, u32 rn)
{
    return 0x12001C00u | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_cmp_w_reg(u32 rn, u32 rm)
{
    return 0x6B00001Fu | ((rm & 31u) << 16) | ((rn & 31u) << 5);
}

static u32 enc_add_w_reg(u32 rd, u32 rn, u32 rm)
{
    return 0x0B000000u | ((rm & 31u) << 16) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_sub_w_reg(u32 rd, u32 rn, u32 rm)
{
    return 0x4B000000u | ((rm & 31u) << 16) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_add_x_lsl3(u32 rd, u32 rn, u32 rm)
{
    return 0x8B000000u | ((rm & 31u) << 16) | (3u << 10) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_add_x_lsl1(u32 rd, u32 rn, u32 rm)
{
    return 0x8B000000u | ((rm & 31u) << 16) | (1u << 10) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_lsr_x_reg(u32 rd, u32 rn, u32 rm)
{
    return 0x9AC02400u | ((rm & 31u) << 16) | ((rn & 31u) << 5) | (rd & 31u);
}

static u32 enc_ldr_x_idx_lsl3(u32 rt, u32 rn, u32 rm)
{
    return 0xF8607800u | ((rm & 31u) << 16) | ((rn & 31u) << 5) | (rt & 31u);
}

static int install_cave_stub(const struct s5m2_core_api *api,
                             u64 site_va, u32 expect_orig,
                             const u8 *stub_code, u32 stub_len, u64 stub_va)
{
    u32 i;
    volatile u8 *dst = (volatile u8 *)stub_va;
    for (i = 0u; i < stub_len; i++)
        dst[i] = stub_code[i];
    api->flush_icache((const void *)stub_va, stub_len);
    return api->patch_u32(site_va, expect_orig, enc_b(site_va, stub_va));
}

static int install_ps_mid_caves(const struct s5m2_core_api *api,
                                const u32 *tone_max_ptr,
                                const struct ps_tone_case_rec *tone_cases_ptr,
                                const u32 *exif_cnt_ptr,
                                const struct ps_pathb_tables *pathb,
                                const u64 *sync_mask,
                                const struct ps_pedestal_rec *pedestal_tab_ptr,
                                const u64 *show_mask_ptr,
                                const u64 *vlog_mask_ptr,
                                const u16 *exp_shift_tab_ptr,
                                const u64 *cinelike_mask_ptr,
                                const u16 *r2y_blk_tab_ptr)
{
    u8 code[160];
    u64 stub;
    u32 i;

    /* 1. Tone upper limit hook @ 06+0x4B0260 (reads *tone_max_ptr) */
    stub = api->cave_alloc(48u, BASE06 + OFF06_TONE_BHI);
    if (stub == 0ULL)
        return -501;
    wr32_buf(code + 0x00u, enc_b_cond(stub + 0x00ULL, stub + 0x18ULL, 9u)); /* b.ls cont */
    wr32_buf(code + 0x04u, enc_ldr_x_lit_va(16u, stub + 0x04ULL, stub + 0x20ULL));
    wr32_buf(code + 0x08u, enc_ldr_w_off(16u, 16u, 0u));
    wr32_buf(code + 0x0Cu, enc_cmp_w_reg(0u, 16u));
    wr32_buf(code + 0x10u, enc_b_cond(stub + 0x10ULL, stub + 0x18ULL, 9u));
    wr32_buf(code + 0x14u, enc_b(stub + 0x14ULL, BASE06 + OFF06_TONE_BHI_FAIL));
    wr32_buf(code + 0x18u, enc_b(stub + 0x18ULL, BASE06 + OFF06_TONE_BHI_CONT));
    wr32_buf(code + 0x1Cu, 0xD503201Fu);
    wr64_buf(code + 0x20u, (u64)tone_max_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_TONE_BHI, ORIG_TONE_BHI, code, 0x28u, stub) != 0)
        return -502;

    /* 2. Dynamic tone switch hook @ 06+0x4B1018 (handles 0x24..0x2B via tone_cases_ptr) */
    stub = api->cave_alloc(128u, BASE06 + OFF06_TONE_SWITCH);
    if (stub == 0ULL)
        return -503;
    wr32_buf(code + 0x00u, enc_sub_imm(16u, 0u, 0x24u, 0));
    wr32_buf(code + 0x04u, enc_cmp_imm(16u, 7u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x28ULL, 8u)); /* b.hi stock */
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x70ULL));
    wr32_buf(code + 0x10u, enc_add_x_lsl3(17u, 17u, 16u));
    wr32_buf(code + 0x14u, enc_ldrh_w_off(16u, 17u, 0u));
    wr32_buf(code + 0x18u, enc_cmp_imm(16u, S5M2_PS_TONE_4LEVEL_CINELIKE));
    wr32_buf(code + 0x1Cu, enc_b_cond(stub + 0x1CULL, stub + 0x30ULL, 0u));
    wr32_buf(code + 0x20u, enc_cmp_imm(16u, S5M2_PS_TONE_SINGLE_LOG));
    wr32_buf(code + 0x24u, enc_b_cond(stub + 0x24ULL, stub + 0x54ULL, 0u));
    /* stock (0x28): */
    wr32_buf(code + 0x28u, ORIG_TONE_SWITCH);
    wr32_buf(code + 0x2Cu, enc_b(stub + 0x2CULL, BASE06 + OFF06_TONE_SWITCH + 4ULL));
    /* mode 1 (0x30): 4-level Cinelike */
    wr32_buf(code + 0x30u, 0xF90033FFu); /* str xzr, [sp, #0x60] */
    wr32_buf(code + 0x34u, enc_ldrh_w_off(0u, 17u, 2u)); /* color_idx */
    wr32_buf(code + 0x38u, 0xB9400E61u); /* ldr w1, [x19, #0x0c] */
    wr32_buf(code + 0x3Cu, enc_str_w_off(0u, 31u, 0x80u));
    wr32_buf(code + 0x40u, enc_cmp_imm(1u, 3u));
    wr32_buf(code + 0x44u, 0x1A9F9021u); /* csel w1, w1, wzr, ls (cond=9) */
    wr32_buf(code + 0x48u, enc_ldrh_w_off(16u, 17u, 4u)); /* base_desc */
    wr32_buf(code + 0x4Cu, enc_add_w_reg(0u, 1u, 16u));
    wr32_buf(code + 0x50u, enc_b(stub + 0x50ULL, BASE06 + OFF06_TONE_RESUME_CL));
    /* mode 2 (0x54): single-curve Log */
    wr32_buf(code + 0x54u, 0xF90033FFu); /* str xzr, [sp, #0x60] */
    wr32_buf(code + 0x58u, enc_ldrh_w_off(0u, 17u, 2u)); /* color_idx */
    wr32_buf(code + 0x5Cu, 0x910103F7u); /* add x23, sp, #0x40 */
    wr32_buf(code + 0x60u, enc_str_w_off(0u, 31u, 0x80u));
    wr32_buf(code + 0x64u, enc_ldrh_w_off(0u, 17u, 4u)); /* base_desc */
    wr32_buf(code + 0x68u, enc_str_w_off(0u, 31u, 0x40u));
    wr32_buf(code + 0x6Cu, enc_b(stub + 0x6CULL, BASE06 + OFF06_TONE_RESUME_VL));
    wr64_buf(code + 0x70u, (u64)tone_cases_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_TONE_SWITCH, ORIG_TONE_SWITCH, code, 0x78u, stub) != 0)
        return -504;

    /* 3. Dynamic EXIF table loop limit @ 06+0x572D6C */
    stub = api->cave_alloc(32u, BASE06 + OFF06_EXIF_TAB_CNT);
    if (stub == 0ULL)
        return -505;
    wr32_buf(code + 0x00u, enc_ldr_x_lit_va(16u, stub + 0x00ULL, stub + 0x10ULL));
    wr32_buf(code + 0x04u, enc_ldr_w_off(16u, 16u, 0u));
    wr32_buf(code + 0x08u, enc_cmp_w_reg(1u, 16u));
    wr32_buf(code + 0x0Cu, enc_b(stub + 0x0CULL, BASE06 + OFF06_EXIF_TAB_CNT + 4ULL));
    wr64_buf(code + 0x10u, (u64)exif_cnt_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_EXIF_TAB_CNT, ORIG_EXIF_TAB_CNT, code, 0x18u, stub) != 0)
        return -506;

    /* 4. R2Y Path B dispatch @ 06+0x8104E4 (reads r2y_b_lut_ptr[w0]) */
    stub = api->cave_alloc(96u, BASE06 + OFF06_R2Y_B_DISP);
    if (stub == 0ULL)
        return -507;
    wr32_buf(code + 0x00u, ORIG_R2Y_B_DISP);
    wr32_buf(code + 0x04u, enc_cmp_imm(0u, 27u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x1CULL, 8u)); /* b.hi stock */
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x58ULL));
    wr32_buf(code + 0x10u, enc_ldr_x_idx_lsl3(16u, 17u, 0u));
    wr32_buf(code + 0x14u, 0xB5000070u); /* cbnz x16, +0x0c (stub+0x20) */
    wr32_buf(code + 0x18u, 0xD503201Fu);
    /* stock (0x1C): */
    wr32_buf(code + 0x1Cu, enc_b(stub + 0x1CULL, BASE06 + OFF06_R2Y_B_DISP + 4ULL));
    /* hit (0x20): x16 = cube_va */
    wr32_buf(code + 0x20u, enc_str_x_off(16u, 20u, 0x68u));
    wr32_buf(code + 0x24u, enc_add_x_imm12_lsl12(1u, 16u, 4u));
    wr32_buf(code + 0x28u, enc_add_imm(1u, 1u, 0xCC4u, 1));
    wr32_buf(code + 0x2Cu, enc_str_x_off(1u, 20u, 0x70u));
    wr32_buf(code + 0x30u, enc_add_x_imm12_lsl12(1u, 1u, 4u));
    wr32_buf(code + 0x34u, enc_add_imm(1u, 1u, 0xCC4u, 1));
    wr32_buf(code + 0x38u, enc_str_x_off(1u, 20u, 0x78u));
    wr32_buf(code + 0x3Cu, enc_ldr_x_lit_va(17u, stub + 0x3CULL, stub + 0x50ULL));
    wr32_buf(code + 0x40u, 0xB8607A20u /* ldr w0,[x17,x0,lsl #2] */);
    wr32_buf(code + 0x44u, enc_str_w_off(0u, 25u, 0x30u));
    wr32_buf(code + 0x48u, enc_b(stub + 0x48ULL, BASE06 + OFF06_R2Y_B_LOGP));
    wr32_buf(code + 0x4Cu, 0xD503201Fu);
    wr64_buf(code + 0x50u, (u64)pathb->cache_ids);
    wr64_buf(code + 0x58u, (u64)pathb->cubes);
    if (install_cave_stub(api, BASE06 + OFF06_R2Y_B_DISP, ORIG_R2Y_B_DISP, code, 0x60u, stub) != 0)
        return -508;

    /* 5. R2Y Path B Log params @ 06+0x80DF00 */
    stub = api->cave_alloc(48u, BASE06 + OFF06_R2Y_B_LOGP);
    if (stub == 0ULL)
        return -509;
    wr32_buf(code + 0x00u, ORIG_R2Y_B_LOGP);
    wr32_buf(code + 0x04u, enc_cmp_imm(0u, 27u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x18ULL, 8u));
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x28ULL));
    wr32_buf(code + 0x10u, 0x38606A30u /* ldrb w16,[x17,x0] */);
    wr32_buf(code + 0x14u, 0xB5000050u); /* cbnz x16, +0x08 (stub+0x1C) */
    wr32_buf(code + 0x18u, enc_b(stub + 0x18ULL, BASE06 + OFF06_R2Y_B_LOGP + 4ULL));
    wr32_buf(code + 0x1Cu, 0xF943EEA0u); /* ldr x0, [x21, #0x7d8] */
    wr32_buf(code + 0x20u, 0x91405800u); /* add x0, x0, #0x16, lsl #12 */
    wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + OFF06_R2Y_B_LOOP));
    wr64_buf(code + 0x28u, (u64)pathb->log_params);
    if (install_cave_stub(api, BASE06 + OFF06_R2Y_B_LOGP, ORIG_R2Y_B_LOGP, code, 0x30u, stub) != 0)
        return -510;

    /* 6. Output pedestal hook @ 06+0x80E6F8 */
    stub = api->cave_alloc(64u, BASE06 + OFF06_PEDESTAL_HOOK);
    if (stub == 0ULL)
        return -511;
    wr32_buf(code + 0x00u, enc_ldrb_w_off(0u, 19u, 8u));
    wr32_buf(code + 0x04u, enc_cmp_imm(0u, 63u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x38ULL));
    wr32_buf(code + 0x10u, enc_add_x_lsl3(17u, 17u, 0u));
    wr32_buf(code + 0x14u, enc_ldrh_w_off(16u, 17u, 0u));
    wr32_buf(code + 0x18u, enc_cbnz_w(16u, stub + 0x18ULL, stub + 0x28ULL));
    wr32_buf(code + 0x1Cu, 0xD503201Fu);
    /* stock (0x20): */
    wr32_buf(code + 0x20u, ORIG_PEDESTAL_HOOK);
    wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + OFF06_PEDESTAL_HOOK + 4ULL));
    /* hit (0x28): */
    wr32_buf(code + 0x28u, enc_ldrh_w_off(0u, 17u, 2u));
    wr32_buf(code + 0x2Cu, enc_ldrh_w_off(1u, 17u, 4u));
    wr32_buf(code + 0x30u, enc_ldrh_w_off(2u, 17u, 6u));
    wr32_buf(code + 0x34u, enc_b(stub + 0x34ULL, BASE06 + OFF06_PEDESTAL_WRITE));
    wr64_buf(code + 0x38u, (u64)pedestal_tab_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_PEDESTAL_HOOK, ORIG_PEDESTAL_HOOK, code, 0x40u, stub) != 0)
        return -512;

    /* 7. Show-bit bypass hooks @ 06+0x56BFB0, 0x56C09C, 0x56C698 (reads *show_mask_ptr) */
    {
        static const struct { u64 off; u32 orig; u8 id_reg; u8 dst_reg; } k_show[3] = {
            { OFF06_SHOW_FN_LDRB,  ORIG_SHOW_FN_LDRB,  0u, 1u },
            { OFF06_SHOW_EFF_LDRB, ORIG_SHOW_W0_LDRB, 19u, 0u },
            { OFF06_SHOW_CHK_LDRB, ORIG_SHOW_W0_LDRB, 19u, 0u },
        };
        for (i = 0u; i < 3u; i++) {
            stub = api->cave_alloc(64u, BASE06 + k_show[i].off);
            if (stub == 0ULL)
                return -513;
            wr32_buf(code + 0x00u, enc_and_w_ff(16u, k_show[i].id_reg));
            wr32_buf(code + 0x04u, enc_cmp_imm(16u, 63u));
            wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
            wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x38ULL));
            wr32_buf(code + 0x10u, enc_ldr_x_off(17u, 17u, 0u));
            wr32_buf(code + 0x14u, enc_lsr_x_reg(17u, 17u, 16u));
            wr32_buf(code + 0x18u, enc_tbnz(17u, 0u, stub + 0x18ULL, stub + 0x28ULL));
            wr32_buf(code + 0x1Cu, 0xD503201Fu);
            wr32_buf(code + 0x20u, k_show[i].orig);
            wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + k_show[i].off + 4ULL));
            wr32_buf(code + 0x28u, enc_movz_w(k_show[i].dst_reg, 1u));
            wr32_buf(code + 0x2Cu, enc_b(stub + 0x2CULL, BASE06 + k_show[i].off + 4ULL));
            wr32_buf(code + 0x30u, 0xD503201Fu);
            wr32_buf(code + 0x34u, 0xD503201Fu);
            wr64_buf(code + 0x38u, (u64)show_mask_ptr);
            if (install_cave_stub(api, BASE06 + k_show[i].off, k_show[i].orig, code, 0x40u, stub) != 0)
                return -514;
        }
    }

    /* 8. Two ISP is_vlog builders @ 06+0x984708 & 0x984E70 (reads *vlog_mask_ptr) */
    {
        static const struct { u64 off; u32 orig; u64 skip_off; u8 reg; } k_bld[2] = {
            { OFF06_ISP_BLD1, ORIG_ISP_BLD1, 0x00984718ULL, 1u },
            { OFF06_ISP_BLD2, ORIG_ISP_BLD2, 0x00984E80ULL, 0u },
        };
        for (i = 0u; i < 2u; i++) {
            stub = api->cave_alloc(64u, BASE06 + k_bld[i].off);
            if (stub == 0ULL)
                return -515;
            wr32_buf(code + 0x00u, enc_and_w_ff(16u, k_bld[i].reg));
            wr32_buf(code + 0x04u, enc_cmp_imm(16u, 63u));
            wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
            wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x38ULL));
            wr32_buf(code + 0x10u, enc_ldr_x_off(17u, 17u, 0u));
            wr32_buf(code + 0x14u, enc_lsr_x_reg(17u, 17u, 16u));
            wr32_buf(code + 0x18u, enc_tbnz(17u, 0u, stub + 0x18ULL, stub + 0x28ULL));
            wr32_buf(code + 0x1Cu, 0xD503201Fu);
            wr32_buf(code + 0x20u, k_bld[i].orig);
            wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + k_bld[i].off + 4ULL));
            wr32_buf(code + 0x28u, enc_movz_w(0u, 1u));
            wr32_buf(code + 0x2Cu, i == 0u ? enc_movz_w(2u, 0u) : 0xD503201Fu);
            wr32_buf(code + 0x30u, enc_b(stub + 0x30ULL, BASE06 + k_bld[i].skip_off));
            wr32_buf(code + 0x34u, 0xD503201Fu);
            wr64_buf(code + 0x38u, (u64)vlog_mask_ptr);
            if (install_cave_stub(api, BASE06 + k_bld[i].off, k_bld[i].orig, code, 0x40u, stub) != 0)
                return -516;
        }
    }

    /* 9. Exposure shift @ 06+0x2F7210 (reads exp_shift_tab_ptr[w1 & 0xFF]) */
    stub = api->cave_alloc(64u, BASE06 + OFF06_EXP_SHIFT);
    if (stub == 0ULL)
        return -517;
    wr32_buf(code + 0x00u, enc_and_w_ff(16u, 1u));
    wr32_buf(code + 0x04u, enc_cmp_imm(16u, 63u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x30ULL));
    wr32_buf(code + 0x10u, enc_add_x_lsl1(17u, 17u, 16u));
    wr32_buf(code + 0x14u, enc_ldrh_w_off(16u, 17u, 0u));
    wr32_buf(code + 0x18u, enc_cbz_w(16u, stub + 0x18ULL, stub + 0x20ULL));
    wr32_buf(code + 0x1Cu, enc_b(stub + 0x1CULL, stub + 0x28ULL));
    wr32_buf(code + 0x20u, ORIG_EXP_SHIFT);
    wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + OFF06_EXP_SHIFT + 4ULL));
    wr32_buf(code + 0x28u, 0x2A1003E0u); /* mov w0, w16 */
    wr32_buf(code + 0x2Cu, 0xD65F03C0u); /* ret */
    wr64_buf(code + 0x30u, (u64)exp_shift_tab_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_EXP_SHIFT, ORIG_EXP_SHIFT, code, 0x38u, stub) != 0)
        return -518;

    /* 10. Four ISP DR shift sites (DR1/DR3/DR4 uniform, DR2 separate) */
    {
        static const struct { u64 off; u32 orig; u8 dst_reg; } k_dr134[3] = {
            { OFF06_DR1_SITE, ORIG_DR1_SITE,  21u },
            { OFF06_DR3_SITE, ORIG_DR34_SITE, 25u },
            { OFF06_DR4_SITE, ORIG_DR34_SITE, 25u },
        };
        for (i = 0u; i < 3u; i++) {
            stub = api->cave_alloc(64u, BASE06 + k_dr134[i].off);
            if (stub == 0ULL)
                return -519;
            wr32_buf(code + 0x00u, enc_ldrb_w_off(16u, 26u, 8u));
            wr32_buf(code + 0x04u, enc_cmp_imm(16u, 63u));
            wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
            wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x30ULL));
            wr32_buf(code + 0x10u, enc_add_x_lsl1(17u, 17u, 16u));
            wr32_buf(code + 0x14u, enc_ldrh_w_off(16u, 17u, 0u));
            wr32_buf(code + 0x18u, enc_cbz_w(16u, stub + 0x18ULL, stub + 0x20ULL));
            wr32_buf(code + 0x1Cu, enc_b(stub + 0x1CULL, stub + 0x28ULL));
            wr32_buf(code + 0x20u, k_dr134[i].orig);
            wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, BASE06 + k_dr134[i].off + 4ULL));
            wr32_buf(code + 0x28u, enc_sub_w_reg(k_dr134[i].dst_reg, k_dr134[i].dst_reg, 16u));
            wr32_buf(code + 0x2Cu, enc_b(stub + 0x2CULL, BASE06 + k_dr134[i].off + 4ULL));
            wr64_buf(code + 0x30u, (u64)exp_shift_tab_ptr);
            if (install_cave_stub(api, BASE06 + k_dr134[i].off, k_dr134[i].orig, code, 0x38u, stub) != 0)
                return -520;
        }
    }
    /* DR2 @ 06+0x7F678C */
    stub = api->cave_alloc(64u, BASE06 + OFF06_DR2_SITE);
    if (stub == 0ULL)
        return -521;
    wr32_buf(code + 0x00u, enc_ldrb_w_off(16u, 0u, 8u));
    wr32_buf(code + 0x04u, ORIG_DR2_SITE); /* ldrb w0, [x0, #9] */
    wr32_buf(code + 0x08u, enc_cbnz_w(0u, stub + 0x08ULL, stub + 0x10ULL));
    wr32_buf(code + 0x0Cu, enc_b(stub + 0x0CULL, BASE06 + OFF06_DR2_SKIP));
    wr32_buf(code + 0x10u, enc_cmp_imm(16u, 63u));
    wr32_buf(code + 0x14u, enc_b_cond(stub + 0x14ULL, stub + 0x28ULL, 8u));
    wr32_buf(code + 0x18u, enc_ldr_x_lit_va(17u, stub + 0x18ULL, stub + 0x38ULL));
    wr32_buf(code + 0x1Cu, enc_add_x_lsl1(17u, 17u, 16u));
    wr32_buf(code + 0x20u, enc_ldrh_w_off(16u, 17u, 0u));
    wr32_buf(code + 0x24u, enc_cbnz_w(16u, stub + 0x24ULL, stub + 0x2CULL));
    wr32_buf(code + 0x28u, enc_b(stub + 0x28ULL, BASE06 + OFF06_DR2_SITE + 8ULL));
    wr32_buf(code + 0x2Cu, enc_sub_w_reg(22u, 22u, 16u));
    wr32_buf(code + 0x30u, enc_b(stub + 0x30ULL, BASE06 + OFF06_DR2_SITE + 12ULL));
    wr32_buf(code + 0x34u, 0xD503201Fu);
    wr64_buf(code + 0x38u, (u64)exp_shift_tab_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_DR2_SITE, ORIG_DR2_SITE, code, 0x40u, stub) != 0)
        return -522;

    /* 11. 8x Cinelike -0x100 DR headroom checks (reads *cinelike_mask_ptr) */
    for (i = 0u; i < 8u; i++) {
        u64 site = BASE06 + k_ps_cinelike_dr_sites[i].off;
        u32 reg = k_ps_cinelike_dr_sites[i].reg;
        u32 orig_insn = enc_sub_imm(reg, reg, 0x0Fu, 0);
        stub = api->cave_alloc(64u, site);
        if (stub == 0ULL)
            return -523;
        wr32_buf(code + 0x00u, enc_and_w_ff(16u, reg));
        wr32_buf(code + 0x04u, enc_cmp_imm(16u, 63u));
        wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x20ULL, 8u));
        wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x30ULL));
        wr32_buf(code + 0x10u, enc_ldr_x_off(17u, 17u, 0u));
        wr32_buf(code + 0x14u, enc_lsr_x_reg(17u, 17u, 16u));
        wr32_buf(code + 0x18u, enc_tbz(17u, 0u, stub + 0x18ULL, stub + 0x20ULL));
        wr32_buf(code + 0x1Cu, enc_movz_w(reg, 0x0Fu));
        wr32_buf(code + 0x20u, orig_insn);
        wr32_buf(code + 0x24u, enc_b(stub + 0x24ULL, site + 4ULL));
        wr32_buf(code + 0x28u, 0xD503201Fu);
        wr32_buf(code + 0x2Cu, 0xD503201Fu);
        wr64_buf(code + 0x30u, (u64)cinelike_mask_ptr);
        if (install_cave_stub(api, site, orig_insn, code, 0x38u, stub) != 0)
            return -524;
    }

    /* 12. R2Y Full-Range mode=2 & 10-bit black level offset @ 06+0x80E430 (reads r2y_blk_tab_ptr[w0]) */
    stub = api->cave_alloc(112u, BASE06 + OFF06_R2Y_BLK_HOOK);
    if (stub == 0ULL)
        return -525;
    wr32_buf(code + 0x00u, ORIG_R2Y_BLK_HOOK); /* ldrb w0, [x19, #0x1ce] */
    wr32_buf(code + 0x04u, enc_cmp_imm(0u, 27u));
    wr32_buf(code + 0x08u, enc_b_cond(stub + 0x08ULL, stub + 0x1CULL, 8u)); /* b.hi stock */
    wr32_buf(code + 0x0Cu, enc_ldr_x_lit_va(17u, stub + 0x0CULL, stub + 0x68ULL));
    wr32_buf(code + 0x10u, enc_add_x_lsl1(17u, 17u, 0u)); /* add x17, x17, x0, lsl #1 */
    wr32_buf(code + 0x14u, enc_ldrh_w_off(16u, 17u, 0u));
    wr32_buf(code + 0x18u, enc_cbnz_w(16u, stub + 0x18ULL, stub + 0x20ULL));
    /* stock (0x1C): */
    wr32_buf(code + 0x1Cu, enc_b(stub + 0x1CULL, BASE06 + OFF06_R2Y_BLK_HOOK + 4ULL));
    /* hit (0x20): w16 = 10-bit black level offset (e.g. 0x5F = 95) */
    wr32_buf(code + 0x20u, 0xD282801Eu); /* mov x30, #0x1400 */
    wr32_buf(code + 0x24u, 0x8B1E0337u); /* add x23, x25, x30 */
    wr32_buf(code + 0x28u, 0x52800040u); /* mov w0, #2 */
    wr32_buf(code + 0x2Cu, 0x52807FE1u); /* mov w1, #0x3ff */
    wr32_buf(code + 0x30u, 0xD2827C1Cu); /* mov x28, #0x13e0 */
    wr32_buf(code + 0x34u, 0x8B1C0338u); /* add x24, x25, x28 */
    wr32_buf(code + 0x38u, 0xB913E320u); /* str w0, [x25, #0x13e0] (Full Range mode=2) */
    wr32_buf(code + 0x3Cu, 0xB914CF3Fu); /* str wzr, [x25, #0x14cc] */
    wr32_buf(code + 0x40u, 0x7901BAE1u); /* strh w1, [x23, #0xdc] */
    wr32_buf(code + 0x44u, 0x790292E1u); /* strh w1, [x23, #0x148] */
    wr32_buf(code + 0x48u, 0x790226E1u); /* strh w1, [x23, #0x112] */
    wr32_buf(code + 0x4Cu, 0x12800FE1u); /* mov w1, #-0x80 */
    wr32_buf(code + 0x50u, 0x390442E1u); /* strb w1, [x23, #0x110] */
    wr32_buf(code + 0x54u, 0x3905F2E1u); /* strb w1, [x23, #0x17c] */
    wr32_buf(code + 0x58u, 0x39051AE1u); /* strb w1, [x23, #0x146] */
    wr32_buf(code + 0x5Cu, 0xB913E730u); /* str w16, [x25, #0x13e4] (10-bit black level) */
    wr32_buf(code + 0x60u, enc_b(stub + 0x60ULL, BASE06 + OFF06_R2Y_BLK_MERGE));
    wr32_buf(code + 0x64u, 0xD503201Fu); /* nop */
    wr64_buf(code + 0x68u, (u64)r2y_blk_tab_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_R2Y_BLK_HOOK, ORIG_R2Y_BLK_HOOK, code, 0x70u, stub) != 0)
        return -526;
    /* Family membership only. Firmware retains both conditional return paths.
     * x4 is live in the caller. Use only the original function's w1, x2, w3. */
    stub = api->cave_alloc(40u, BASE06 + OFF06_SYNC_FAMILY);
    if (!stub)
        return -527;
    wr32_buf(code, ORIG_SYNC_FAMILY);
    wr32_buf(code + 4, enc_ldrb_w_off(3, 0, 0xBF));
    wr32_buf(code + 8, enc_cmp_imm(3, 0x22));
    wr32_buf(code + 12, enc_b_cond(stub + 12, stub + 28, 8));
    wr32_buf(code + 16, enc_ldr_x_lit_va(2, stub + 16, stub + 32));
    wr32_buf(code + 20, enc_ldr_x_off(2, 2, 0));
    wr32_buf(code + 24, enc_b(stub + 24, BASE06 + 0x98407C));
    wr32_buf(code + 28, enc_b(stub + 28, BASE06 + 0x9840A4));
    wr64_buf(code + 32, (u64)sync_mask);
    if (install_cave_stub(api, BASE06 + OFF06_SYNC_FAMILY, ORIG_SYNC_FAMILY, code, 40, stub))
        return -528;

    /* x5 is redefined by the stock ADRP before the first tuning load. */
    stub = api->cave_alloc(48u, BASE06 + OFF06_CINE_B2B);
    if (!stub)
        return -529;
    wr32_buf(code, ORIG_CINE_B2B);
    wr32_buf(code + 4, enc_cmp_imm(0, 63));
    wr32_buf(code + 8, enc_b_cond(stub + 8, stub + 32, 8));
    wr32_buf(code + 12, enc_ldr_x_lit_va(5, stub + 12, stub + 40));
    wr32_buf(code + 16, enc_ldr_x_off(5, 5, 0));
    wr32_buf(code + 20, enc_lsr_x_reg(5, 5, 0));
    /* Both paths replay the stock subtraction at +4. */
    wr32_buf(code + 24, enc_tbz(5, 0, stub + 24, stub + 32));
    wr32_buf(code + 28, enc_movz_w(0, 15));
    wr32_buf(code + 32, enc_b(stub + 32, BASE06 + OFF06_CINE_B2B + 4));
    wr32_buf(code + 36, 0xD503201Fu);
    wr64_buf(code + 40, (u64)cinelike_mask_ptr);
    if (install_cave_stub(api, BASE06 + OFF06_CINE_B2B, ORIG_CINE_B2B, code, 48, stub))
        return -530;

    /* Use only the displaced load's destination as scratch. EOR/CBNZ,
     * ADD and SXTH preserve NZCV. The signed input wraps exactly as on S1. */
    for (i = 0; i < sizeof(k_log_interp) / sizeof(k_log_interp[0]); i++) {
        u32 r = k_log_interp[i].scratch, v = k_log_interp[i].operand;
        u64 site = BASE06 + k_log_interp[i].off;
        stub = api->cave_alloc(48, site);
        if (!stub)
            return -531;
        wr32_buf(code, enc_ldrb_w_off(r, k_log_interp[i].ctx, 11));
        wr32_buf(code + 4, 0x52001000u | (r << 5) | r); /* eor wr,wr,#0x1f */
        wr32_buf(code + 8, enc_cbnz_w(r, stub + 8, stub + 32));
        wr32_buf(code + 12, enc_ldr_x_lit_va(r, stub + 12, stub + 40));
        wr32_buf(code + 16, enc_ldr_w_off(r, r, 0));
        wr32_buf(code + 20, enc_tbz(r, 31, stub + 20, stub + 32));
        wr32_buf(code + 24, enc_add_imm(v, v, 0x80, 0));
        wr32_buf(code + 28, 0x13003C00u | (v << 5) | v); /* sxth */
        wr32_buf(code + 32, k_log_interp[i].original);
        wr32_buf(code + 36, enc_b(stub + 36, site + 4));
        wr64_buf(code + 40, (u64)vlog_mask_ptr);
        if (install_cave_stub(api, site, k_log_interp[i].original, code, 48, stub))
            return -532;
    }
    return 0;
}

#endif /* PS_MGR_CAVES_H */
