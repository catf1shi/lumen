/* mods/sd_loader/s5m2_ui_mymenu.h -- Native S5M2 V3.7 "My Menu (User Icon) -> Add" injection & dense rollback.
 *
 * Injects S5M2_MYMENU_ID_S5M2DK_OSD (0x039B, RID 0x0DAD "Lumen") at index 0 of
 * "My Menu -> My Menu Setting -> Add" (0x70BC, using the 1 free slot in the 250-slot buffer
 * without polluting any regular Main Menu category), intercepts My Menu item dispatch
 * (0x11CC8FE80), and protects the dense 0xFFFF-terminated 23-slot My Menu array under SD A/B KV
 * + zero-I/O compact removal on PRE_FLUSH + boot-time re-insertion.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_UI_MYMENU_H
#define S5M2_UI_MYMENU_H

#include "s5m2_ui_fn.h"

/* Verified S5M2 V3.7 My Menu & Main Menu UI Metadata VAs */
#define VA_MYMENU_CAT_ARRAY   0x11DB7D460ULL /* 5 x 16B { cat_id, pad, menu_tab_va } */
#define VA_MYMENU_CAT_END     0x11DB7D4B0ULL
#define VA_MAIN_MENU_UI_TAB   0x11F150120ULL /* 474 x 64B + 0xFFFF at 0x11F1577A0 */

#define VA_MYMENU_EEP_BASE    0x10F82052CULL /* 23 x u16, dense 0xFFFF-terminated */
#define VA_MYMENU_LIVE_BASE   0x116092F40ULL /* 23 x u16, dense 0xFFFF-terminated */
#define VA_MYMENU_CUR_SEL_ID  0x1160917BAULL /* u16 currently selected item ID in My Menu */

#define VA_MYMENU_EXEC_ITEM   0x11CC8FE80ULL /* void exec_my_menu_item(void) */
#define VA_MYMENU_ADD_FN      0x11CD091E0ULL /* void my_menu_add_item(u16 id) */
#define VA_MYMENU_SORT_FN     0x11CD092B0ULL /* void my_menu_sort(u16 a, u16 b) */
#define VA_MYMENU_DEL_FN      0x11CD09460ULL /* void my_menu_delete_item(u16 id) */
#define VA_MYMENU_DEL_ALL_BL  0x11CC2BB94ULL /* BL 0x11CD09590 (only caller) */

#define VA_MYMENU_LOOP_END1   0x11CB56F8CULL /* 0x910140E8: add x8, x7, #0x50 -> #0x60 */
#define VA_MYMENU_LOOP_END2   0x11CB570C0ULL /* 0x91016024: add x4, x1, #0x58 -> #0x68 */

struct s5m2_mm_patch_ops {
    int  (*patch_u64)(u64 va, u64 expect_orig, u64 new_val);
    int  (*patch_u32)(u64 va, u32 expect_orig, u32 new_val);
    int  (*hook_inline)(u64 target_va, void *handler, u32 *out_handle, void **out_next);
    int  (*hook_bl)(u64 bl_site_va, void *handler, u32 *out_handle, void **out_next);
    void (*clean_dcache)(const void *va, u32 len);
};

/* ---- Dense 0xFFFF-terminated 23-slot My Menu array helpers (Host-testable) ---- */

static inline int ui_mymenu_find_in_arr(const volatile u16 *arr, u16 id)
{
    u32 i;
    if (!arr)
        return -1;
    for (i = 0u; i < S5M2_MYMENU_SLOT_CNT; i++) {
        u16 v = arr[i];
        if (v == 0xFFFFu)
            break;
        if (v == id)
            return (int)i;
    }
    return -1;
}

static inline u32 ui_mymenu_count_arr(const volatile u16 *arr)
{
    u32 i;
    if (!arr)
        return 0u;
    for (i = 0u; i < S5M2_MYMENU_SLOT_CNT; i++) {
        if (arr[i] == 0xFFFFu)
            return i;
    }
    return S5M2_MYMENU_SLOT_CNT;
}

static inline u32 ui_mymenu_compact_remove(volatile u16 *arr, u16 id)
{
    u32 i, w = 0u, removed = 0u, orig_cnt;
    u16 buf[S5M2_MYMENU_SLOT_CNT];
    if (!arr)
        return 0u;
    orig_cnt = ui_mymenu_count_arr(arr);
    for (i = 0u; i < orig_cnt; i++) {
        u16 v = arr[i];
        if (v == id) {
            removed++;
        } else {
            buf[w++] = v;
        }
    }
    if (removed == 0u)
        return 0u;
    for (i = 0u; i < w; i++)
        arr[i] = buf[i];
    for (; i < S5M2_MYMENU_SLOT_CNT; i++)
        arr[i] = 0xFFFFu;
    return removed;
}

static inline int ui_mymenu_insert_at(volatile u16 *arr, u16 id, u32 idx)
{
    u32 cnt, pos, i;
    if (!arr)
        return 0;
    if (ui_mymenu_find_in_arr(arr, id) >= 0)
        return 0;
    cnt = ui_mymenu_count_arr(arr);
    if (cnt >= S5M2_MYMENU_SLOT_CNT)
        return 0;
    pos = (idx < cnt) ? idx : cnt;
    i = cnt;
    while (i > pos) {
        arr[i] = arr[i - 1u];
        i--;
    }
    arr[pos] = id;
    if (cnt + 1u < S5M2_MYMENU_SLOT_CNT)
        arr[cnt + 1u] = 0xFFFFu;
    return 1;
}

static inline void ui_mm_wr32(u8 *p, u32 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
    p[2] = (u8)((v >> 16) & 0xFFu);
    p[3] = (u8)((v >> 24) & 0xFFu);
}

static inline u32 ui_mm_rd32(const volatile u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static inline int ui_mymenu_inject_tables(struct s5m2_ui_state *ui,
                                          const struct s5m2_mm_patch_ops *ops,
                                          void *exec_fn, void *add_fn,
                                          void *sort_fn, void *del_fn,
                                          void *del_all_fn)
{
    static const u64 k_start_lits[4] = {
        0x11CB56C10ULL, 0x11CB56F18ULL, 0x11CB57020ULL, 0x11CB57110ULL,
    };
    static const u64 k_end_lits[2] = {
        0x11CB56C20ULL, 0x11CB56F40ULL,
    };
    static const u64 k_main_ui_ptrs[16] = {
        0x11EF65D70ULL, 0x11EF65D90ULL, 0x11EF686A0ULL, 0x11EF686C0ULL,
        0x11EFA40F0ULL, 0x11EFA4110ULL, 0x11F01ACA0ULL, 0x11F01ACD0ULL,
        0x11F027300ULL, 0x11F027320ULL, 0x11F035940ULL, 0x11F03E3C0ULL,
        0x11F03E400ULL, 0x11F03E560ULL, 0x11F03E580ULL, 0x11F03E5C0ULL,
    };
    u32 i;
    const volatile u8 *cat_src = (const volatile u8 *)VA_MYMENU_CAT_ARRAY;
    const volatile u8 *mui_src = (const volatile u8 *)VA_MAIN_MENU_UI_TAB;

    if (!ui || !ops || ui->mymenu_injected)
        return -1;

    /* 1. Fingerprint checks on stock cat array, loop bounds, and Main UI terminator */
    if (ui_mm_rd32(cat_src) != 0u)
        return -2;
    if (*(const volatile u32 *)VA_MYMENU_LOOP_END1 != 0x910140E8u)
        return -3;
    if (*(const volatile u32 *)VA_MYMENU_LOOP_END2 != 0x91016024u)
        return -4;
    if (ui_fn_rd16((const u8 *)(VA_MAIN_MENU_UI_TAB + 474u * 64u)) != 0xFFFFu)
        return -5;

    /* 2. Build custom 1-item menu table (cat_id=2 Setup: always enabled across shooting modes) */
    ui_fn_zero_bytes(ui->mm_custom_tab, sizeof(ui->mm_custom_tab));
    ui_fn_wr16(ui->mm_custom_tab + 0x00u, S5M2_MYMENU_ID_S5M2DK_OSD);
    ui_fn_wr16(ui->mm_custom_tab + 0x02u, 0x0104u);
    ui_fn_wr16(ui->mm_custom_tab + 0x10u, 0xFFFFu);

    /* 3. Build 6-entry My Menu category descriptor array (entry 0 = Lumen, entries 1..5 = stock) */
    ui_fn_zero_bytes(ui->mm_cat_arr, sizeof(ui->mm_cat_arr));
    ui_mm_wr32(ui->mm_cat_arr + 0x00u, 2u);
    ui_fn_wr64(ui->mm_cat_arr + 0x08u, (u64)ui->mm_custom_tab);
    ui_fn_copy_bytes(ui->mm_cat_arr + 16u, cat_src, 5u * 16u);

    /* 4. Relocate Main Menu UI Metadata Table (insert 0x039B at index 474, move terminator to 475) */
    ui_fn_copy_bytes(ui->main_ui_tab, mui_src, 474u * 64u);
    {
        u8 *e = ui->main_ui_tab + 474u * 64u;
        ui_fn_zero_bytes(e, 64u);
        ui_fn_wr16(e + 0x00u, S5M2_MYMENU_ID_S5M2DK_OSD);
        ui_fn_wr64(e + 0x08u, VA_FN_UI_LEAF_SENTINEL);
        ui_fn_wr16(e + 0x10u, 0xFFFFu);
        ui_fn_wr16(e + 0x12u, 0x0002u);
        ui_fn_wr64(e + 0x18u, VA_FN_UI_STR_META);
        ui_fn_wr16(e + 0x20u, S5M2_FN_RID_S5M2DK_OSD);
        ui_fn_wr16(e + 0x22u, 0x0004u);
        ui_fn_wr64(e + 0x28u, VA_FN_UI_STR_META);
        ui_fn_wr16(e + 0x30u, FN_UI_EMPTY_DESC_RID);
        ui_fn_wr16(e + 0x32u, 0x0004u);
        ui_fn_wr64(e + 0x38u, VA_FN_UI_STR_META);
    }
    ui_fn_copy_bytes(ui->main_ui_tab + 475u * 64u, mui_src + 474u * 64u, 64u);

    if (ops->clean_dcache) {
        ops->clean_dcache(ui->mm_custom_tab, (u32)sizeof(ui->mm_custom_tab));
        ops->clean_dcache(ui->mm_cat_arr, (u32)sizeof(ui->mm_cat_arr));
        ops->clean_dcache(ui->main_ui_tab, (u32)sizeof(ui->main_ui_tab));
    }

    /* 5. Repoint 06_compress_pr_raw My Menu category array literals & loop end immediates */
    for (i = 0u; i < 4u; i++) {
        if (ops->patch_u64(k_start_lits[i], VA_MYMENU_CAT_ARRAY, (u64)ui->mm_cat_arr) != 0)
            return -10 - (int)i;
    }
    for (i = 0u; i < 2u; i++) {
        if (ops->patch_u64(k_end_lits[i], VA_MYMENU_CAT_END,
                           (u64)ui->mm_cat_arr + (u64)(S5M2_MYMENU_CAT_CNT * 16u)) != 0)
            return -20 - (int)i;
    }
    if (ops->patch_u32(VA_MYMENU_LOOP_END1, 0x910140E8u, 0x910180E8u) != 0)
        return -30;
    if (ops->patch_u32(VA_MYMENU_LOOP_END2, 0x91016024u, 0x9101A024u) != 0)
        return -31;

    /* 6. Repoint all 16 VA_MAIN_MENU_UI_TAB pointer literals in 07_postboot1_r */
    for (i = 0u; i < 16u; i++) {
        if (ops->patch_u64(k_main_ui_ptrs[i], VA_MAIN_MENU_UI_TAB, (u64)ui->main_ui_tab) != 0)
            return -40 - (int)i;
    }

    /* 7. Install My Menu click dispatch + 4 mutator KV-sync hooks */
    if (ops->hook_inline(VA_MYMENU_EXEC_ITEM, exec_fn,
                         &ui->mm_hk_handles[0], (void **)&ui->orig_mymenu_exec) != 0)
        return -60;
    if (ops->hook_inline(VA_MYMENU_ADD_FN, add_fn,
                         &ui->mm_hk_handles[1], (void **)&ui->orig_mymenu_add) != 0)
        return -61;
    if (ops->hook_inline(VA_MYMENU_SORT_FN, sort_fn,
                         &ui->mm_hk_handles[2], (void **)&ui->orig_mymenu_sort) != 0)
        return -62;
    if (ops->hook_inline(VA_MYMENU_DEL_FN, del_fn,
                         &ui->mm_hk_handles[3], (void **)&ui->orig_mymenu_del) != 0)
        return -63;
    if (ops->hook_bl(VA_MYMENU_DEL_ALL_BL, del_all_fn,
                     &ui->mm_hk_handles[4], (void **)&ui->orig_mymenu_del_all) != 0)
        return -64;

    ui->mymenu_injected = 1u;
    return 0;
}

#endif /* S5M2_UI_MYMENU_H */
