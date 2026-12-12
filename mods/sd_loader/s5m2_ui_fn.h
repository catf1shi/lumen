/* mods/sd_loader/s5m2_ui_fn.h -- Native S5M2 V3.7 "Fn Button Set" injection & Guarded-Setting.
 *
 * Injects FN_ID_S5M2DK_OSD (0x0130) natively into S5M2's "Fn Button Set (Setting in REC mode)"
 * picker list (Page 1, Item #2) via table relocation, hooks str_char/str_ptr (0x11EF30060 /
 * 0x11EF30130), REC Fn setter (0x11CBDF760), and central Fn press dispatcher (0x11CFCFCB0),
 * and protects all 26 assignable REC Fn slots with Core ABI v6 Guarded-Setting.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_UI_FN_H
#define S5M2_UI_FN_H

#include "s5m2_ui_state.h"

/* Verified S5M2 V3.7 Fn Button Set stock table anchors */
#define VA_FN_REC_MENU_TAB      0x10F9FBCD8ULL /* 121 x 16B + 0xFFFF terminator */
#define VA_FN_UI_TAB            0x11F1448F0ULL /* 317 x 64B + 0xFFFF terminator */
#define VA_FN_OV_TAB            0x11F178060ULL /* 315 x 32B + 0xFFFF terminator */

#define VA_FN_UI_LEAF_SENTINEL  0x11F112548ULL
#define VA_FN_UI_STR_META       0x11F126CB0ULL
#define FN_UI_EMPTY_DESC_RID    0x23A6u

#define VA_FN_EEP_REC_BASE      0x10F81FB32ULL /* slot * 2 (u16) */
#define VA_FN_LIVE_REC_BASE     0x116092546ULL /* slot * 2 (u16) */
#define VA_FN_FACTORY_REC_TAB   0x11E759510ULL /* slot * 2 (u16) */

#define VA_FN_SETTER_REC        0x11CBDF760ULL
#define VA_FN_EXEC_PRESS        0x11CFCFCB0ULL
#define VA_UI_STR_CHAR_FN       0x11EF30060ULL
#define VA_UI_STR_PTR_FN        0x11EF30130ULL

#define VA_FN_OSD_REQ_REDRAW    0x11D029CA0ULL

/* Native OSD owner-task mailbox & GMW display state (V3.7 06/07 verified) */
#define VA_OSD_MBX_PTR          0x11E7D1990ULL /* *(u32 *) = OSD task mbx_id */
#define VA_OSD_MBX_RECV_BL      0x11EF3BC80ULL /* BL 0x11CB65700 inside OSD loop */
#define VA_OSD_MBX_RECV_ORIG    0x11CB65700ULL
#define VA_RTOS_MBX_SEND        0x11CB65510ULL /* (mbx, dst, src, flg, msg_id, payload, a6, to) */
#define VA_OSD_IS_OWNER_TASK    0x11EF2F5E0ULL /* int32_t (*)(void) */
#define VA_GMW_CUR_ROUTE        0x121283544ULL /* u32 current route */
#define VA_GMW_LCD_DISP_OUT     0x1212836C8ULL /* u16 LCD DISP output_id (0 or 3) */
#define S5M2_OSD_MSG_STOCK_DRAW 0x000EE00Au
#define S5M2_OSD_MSG_WAKE       0x000EE0FFu
#define S5M2_OSD_MSG_TAG_MAGIC  0x53444B38ULL /* "SDK8" */

/* Native DISP layer voter (V3.7 06_compress_pr_raw.bin): hides GR0-A/B only, keeps Video + GR1 live */
#define VA_DISP_LAYER_VOTE_FN       0x11CE2F6C0ULL
#define VA_DISP_LAYER_VOTE_GET_FN   0x11CE2F710ULL /* int32_t (*)(u32 out, u32 slot, u8 *out_val) */
#define VA_DISP_LAYER_VOTE_SIG0     0xA9BD53F3u
#define VA_DISP_LAYER_VOTE_SIG3     0x12001C55u
#define VA_DISP_LAYER_VOTE_CB_LIT   0x11CE2F680ULL
#define VA_DISP_LAYER_VOTE_ASYNC_CB 0x11CE2BE40ULL
#define VA_DISP_LAYER_VOTES_VA      0x115CF2870ULL
#define VA_DISP_EFF_MASK_BASE       0x115CF28D8ULL
#define S5M2_DISP_VOTE_SLOT         19u
#define S5M2_DISP_VOTE_ALLOW_ALL    0xFFu
#define S5M2_DISP_VOTE_GR0_MASK     0xFCu /* Clear bits 0..1 (GR0-A/B) only; preserve Video + GR1 */

typedef u32 (*fn_disp_layer_vote_t)(u32 disp, u32 slot, u32 vote, void *cb);
typedef int (*fn_disp_layer_vote_get_t)(u32 disp, u32 slot, u8 *out_vote);
typedef int (*fn_rtos_mbx_send_t)(u32 mbx_id, u32 dst, u32 src, u32 flags,
                                  u32 msg_id, u64 payload, u32 a6, int timeout);
typedef int (*fn_osd_is_owner_t)(void);

struct s5m2_fn_patch_ops {
    int  (*patch_u64)(u64 va, u64 expect_orig, u64 new_val);
    int  (*hook_inline)(u64 target_va, void *handler, u32 *out_handle, void **out_next);
    int  (*register_gset)(const struct s5m2_guarded_setting *desc);
    int  (*gset_sync)(const char *ns);
};

typedef u32 (*fn_ui_str_char_t)(u32 rid, u32 idx);
typedef const u16 *(*fn_ui_str_ptr_t)(u32 rid);
typedef u32 (*fn_fn_exec_press_t)(u32 fn_func_id, u32 slot_id);
typedef u64 (*fn_fn_setter_rec_t)(u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5);

static inline struct s5m2_ui_state *ui_state_ptr(void)
{
    return (struct s5m2_ui_state *)S5M2_UI_STATE_VA;
}

static inline __attribute__((noinline)) void ui_trace_push(struct s5m2_ui_state *ui, u16 ev,
                                 u8 flags, u8 disp_out, u64 arg0)
{
    u32 idx;
    struct s5m2_ui_trace_entry *e;
    if (!ui || ui->magic != S5M2_UI_MAGIC)
        return;
    ui->trace_seq++;
    idx = (u32)(ui->trace_head & (S5M2_UI_TRACE_CAP - 1u));
    e = &ui->trace[idx];
    e->seq = ui->trace_seq;
    e->ev = ev;
    e->flags = flags;
    e->disp_out = disp_out;
    e->desired_gen = ui->desired_gen;
    e->rendered_gen = ui->rendered_gen;
    e->arg0 = arg0;
    ui->trace_head = (u8)((idx + 1u) & (S5M2_UI_TRACE_CAP - 1u));
}

static inline __attribute__((noinline)) u32 ui_get_lcd_output_id(void)
{
#if defined(S5M2_UI_HOST_TEST) || !defined(__aarch64__) || defined(__APPLE__)
    return 0u;
#else
    u16 out = *(const volatile u16 *)VA_GMW_LCD_DISP_OUT;
    if (out <= 3u)
        return (u32)out;
    {
        u32 route = *(const volatile u32 *)VA_GMW_CUR_ROUTE;
        return (route == 1u || route == 13u || route == 14u) ? 0u : 3u;
    }
#endif
}

static inline __attribute__((noinline)) void ui_set_layer_vote(struct s5m2_ui_state *ui, u32 hide)
{
    u32 want = hide ? 1u : 0u;
    if (!ui || ui->magic != S5M2_UI_MAGIC)
        return;
#if defined(S5M2_UI_HOST_TEST) || !defined(__aarch64__) || defined(__APPLE__)
    if (want) {
        u32 out = ui_get_lcd_output_id();
        ui->vote_active_out = (u8)out;
        if (!ui->vote_saved_valid) {
            ui->vote_saved_val = S5M2_DISP_VOTE_ALLOW_ALL;
            ui->vote_saved_valid = 1u;
        }
        ui->layer_hidden = 1u;
        ui->layer_vote_ok = 1u;
        ui_trace_push(ui, S5M2_UI_EV_VOTE_SET, 1u, (u8)out,
                      (u64)(ui->vote_saved_val & S5M2_DISP_VOTE_GR0_MASK));
    } else {
        u8 prev_out = (ui->vote_active_out < 4u) ? ui->vote_active_out : 0u;
        u8 rval = ui->vote_saved_valid ? ui->vote_saved_val : S5M2_DISP_VOTE_ALLOW_ALL;
        ui->layer_hidden = 0u;
        ui->vote_active_out = 0xFFu;
        ui->vote_saved_valid = 0u;
        ui_trace_push(ui, S5M2_UI_EV_VOTE_RESTORE, 0u, prev_out, (u64)rval);
    }
    return;
#else
    if (*(const volatile u32 *)VA_DISP_LAYER_VOTE_FN != VA_DISP_LAYER_VOTE_SIG0 ||
        *(const volatile u32 *)(VA_DISP_LAYER_VOTE_FN + 12ULL) != VA_DISP_LAYER_VOTE_SIG3 ||
        *(const volatile u64 *)VA_DISP_LAYER_VOTE_CB_LIT != VA_DISP_LAYER_VOTE_ASYNC_CB)
        return;

    if (want) {
        u32 out = ui_get_lcd_output_id();
        u8 saved = S5M2_DISP_VOTE_ALLOW_ALL;
        u32 vote;
        if (ui->layer_hidden != 0u && ui->vote_active_out == (u8)out) {
            ui->last_eff_mask = *(const volatile u8 *)(VA_DISP_EFF_MASK_BASE + out);
            return;
        }
        /* Output changed while hidden: restore old output first so no vote leaks across EVF/HDMI. */
        if (ui->layer_hidden != 0u && ui->vote_active_out < 4u) {
            u8 old_out = ui->vote_active_out;
            u8 old_val = ui->vote_saved_valid ? ui->vote_saved_val : S5M2_DISP_VOTE_ALLOW_ALL;
            (void)((fn_disp_layer_vote_t)VA_DISP_LAYER_VOTE_FN)(
                (u32)old_out, S5M2_DISP_VOTE_SLOT, (u32)old_val, (void *)VA_DISP_LAYER_VOTE_ASYNC_CB);
            ui->vote_saved_valid = 0u;
            ui_trace_push(ui, S5M2_UI_EV_VOTE_RESTORE, 1u, old_out, (u64)old_val);
        }
        if (((fn_disp_layer_vote_get_t)VA_DISP_LAYER_VOTE_GET_FN)(out, S5M2_DISP_VOTE_SLOT, &saved) == 0) {
            ui->vote_saved_val = saved;
            ui->vote_saved_valid = 1u;
        } else {
            saved = S5M2_DISP_VOTE_ALLOW_ALL;
            ui->vote_saved_val = saved;
            ui->vote_saved_valid = 0u;
        }
        vote = (u32)(saved & S5M2_DISP_VOTE_GR0_MASK);
        (void)((fn_disp_layer_vote_t)VA_DISP_LAYER_VOTE_FN)(
            out, S5M2_DISP_VOTE_SLOT, vote, (void *)VA_DISP_LAYER_VOTE_ASYNC_CB);
        ui->vote_active_out = (u8)out;
        ui->layer_hidden = 1u;
        ui->layer_vote_ok = 1u;
        ui->last_eff_mask = *(const volatile u8 *)(VA_DISP_EFF_MASK_BASE + out);
        ui_trace_push(ui, S5M2_UI_EV_VOTE_SET, saved, (u8)out,
                      ((u64)vote << 8) | (u64)ui->last_eff_mask);
    } else {
        if (ui->layer_hidden == 0u && ui->vote_active_out >= 4u)
            return;
        {
            u32 out = (ui->vote_active_out < 4u) ? (u32)ui->vote_active_out : ui_get_lcd_output_id();
            u8 rval = ui->vote_saved_valid ? ui->vote_saved_val : S5M2_DISP_VOTE_ALLOW_ALL;
            (void)((fn_disp_layer_vote_t)VA_DISP_LAYER_VOTE_FN)(
                out, S5M2_DISP_VOTE_SLOT, (u32)rval, (void *)VA_DISP_LAYER_VOTE_ASYNC_CB);
            ui->layer_hidden = 0u;
            ui->vote_active_out = 0xFFu;
            ui->vote_saved_valid = 0u;
            ui->layer_vote_ok = 1u;
            ui->last_eff_mask = *(const volatile u8 *)(VA_DISP_EFF_MASK_BASE + out);
            ui_trace_push(ui, S5M2_UI_EV_VOTE_RESTORE, 0u, (u8)out,
                          ((u64)rval << 8) | (u64)ui->last_eff_mask);
        }
    }
#endif
}

static inline __attribute__((noinline)) int ui_wake_osd_task(struct s5m2_ui_state *ui)
{
    if (!ui || ui->magic != S5M2_UI_MAGIC)
        return -1;
#if defined(S5M2_UI_HOST_TEST) || !defined(__aarch64__) || defined(__APPLE__)
    ui->wake_attempts++;
    ui->wake_pending = 1u;
    ui_trace_push(ui, S5M2_UI_EV_WAKE_SENT, (u8)ui->open, 0u, 0u);
    return 0;
#else
    if (ui->wake_pending != 0u)
        return 0;
    ui->wake_attempts++;
    {
        u32 mbx = *(const volatile u32 *)VA_OSD_MBX_PTR;
        int rc;
        if (mbx == 0u) {
            ui->wake_failures++;
            ui_trace_push(ui, S5M2_UI_EV_WAKE_ERR, (u8)ui->open, 0u, 0xFFFFu);
            return -1;
        }
        ui->wake_pending = 1u;
        __asm__ volatile("dmb ishst" ::: "memory");
        rc = ((fn_rtos_mbx_send_t)VA_RTOS_MBX_SEND)(
            mbx, 0u, 0x3005u, 0u, S5M2_OSD_MSG_WAKE, S5M2_OSD_MSG_TAG_MAGIC, 0u, 0);
        if (rc != 0) {
            ui->wake_pending = 0u;
            ui->wake_failures++;
            ui_trace_push(ui, S5M2_UI_EV_WAKE_ERR, (u8)ui->open, 0u, (u64)(u32)rc);
            return rc;
        }
        ui_trace_push(ui, S5M2_UI_EV_WAKE_SENT, (u8)ui->open, 0u, (u64)mbx);
        return 0;
    }
#endif
}

static inline void ui_request_stock_close_repaint(struct s5m2_ui_state *ui)
{
#if defined(S5M2_UI_HOST_TEST) || !defined(__aarch64__) || defined(__APPLE__)
    (void)ui;
#else
    u32 mbx = *(const volatile u32 *)VA_OSD_MBX_PTR;
    ((void (*)(void))VA_FN_OSD_REQ_REDRAW)();
    if (mbx != 0u) {
        (void)((fn_rtos_mbx_send_t)VA_RTOS_MBX_SEND)(
            mbx, 0u, 0x3005u, 0u, S5M2_OSD_MSG_STOCK_DRAW, 0ULL, 0u, 0);
    }
    if (ui && ui->magic == S5M2_UI_MAGIC)
        ui->close_req_sent++;
#endif
}

static inline void ui_request_redraw(void)
{
    struct s5m2_ui_state *ui = ui_state_ptr();
    if (!ui || ui->magic != S5M2_UI_MAGIC)
        return;
    ui->desired_gen++;
    ui->dirty = 1u;
    (void)ui_wake_osd_task(ui);
}

static inline void ui_fn_wr16(u8 *p, u16 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
}

static inline u16 ui_fn_rd16(const u8 *p)
{
    return (u16)p[0] | ((u16)p[1] << 8);
}

static inline void ui_fn_wr64(u8 *p, u64 v)
{
    u32 i;
    for (i = 0u; i < 8u; i++)
        p[i] = (u8)((v >> (i * 8u)) & 0xFFu);
}

static inline void ui_fn_copy_bytes(u8 *dst, const volatile u8 *src, u32 n)
{
    u32 i;
    for (i = 0u; i < n; i++)
        dst[i] = src[i];
}

static inline void ui_fn_zero_bytes(u8 *dst, u32 n)
{
    u32 i;
    for (i = 0u; i < n; i++)
        dst[i] = 0u;
}

static const u16 k_s5m2dk_osd_u16[] = u"Lumen";

static u32 hk_ui_fn_str_char(u32 rid, u32 idx)
{
    struct s5m2_ui_state *ui = ui_state_ptr();
    if ((rid & 0xFFFFu) == S5M2_FN_RID_S5M2DK_OSD) {
        u32 pos = idx & 0xFFu;
        u32 max_chars = (u32)(sizeof(k_s5m2dk_osd_u16) / sizeof(k_s5m2dk_osd_u16[0])) - 1u;
        return (pos < max_chars) ? (u32)k_s5m2dk_osd_u16[pos] : 0u;
    }
    return (ui && ui->orig_str_char)
               ? ((fn_ui_str_char_t)ui->orig_str_char)(rid, idx)
               : 0u;
}

static const u16 *hk_ui_fn_str_ptr(u32 rid)
{
    struct s5m2_ui_state *ui = ui_state_ptr();
    if ((rid & 0xFFFFu) == S5M2_FN_RID_S5M2DK_OSD)
        return k_s5m2dk_osd_u16;
    return (ui && ui->orig_str_ptr)
               ? ((fn_ui_str_ptr_t)ui->orig_str_ptr)(rid)
               : 0;
}

static u32 hk_ui_fn_exec_press(u32 fn_func_id, u32 slot_id)
{
    struct s5m2_ui_state *ui = ui_state_ptr();
    if (ui && ui->magic == S5M2_UI_MAGIC &&
        (fn_func_id & 0xFFFFu) == S5M2_FN_ID_S5M2DK_OSD) {
        if (ui->open == 0u) {
            ui->open = 1u;
            ui_reset_navigation(ui);
            ui->close_pending = 0u;
            ui->close_to_lv = 0u;
            ui->close_clean_cnt = 0u;
            ui->close_req_sent = 0u;
            ui->focus_pane = S5M2_UI_FOCUS_LIST;
        } else {
            ui->open = 0u;
            ui->close_pending = 1u;
            ui->close_to_lv = 0u;
            ui->close_clean_cnt = 0u;
            ui->close_req_sent = 0u;
        }
        ui->fn_triggers++;
        ui->desired_gen++;
        ui->dirty = 1u;
        ui_trace_push(ui, S5M2_UI_EV_FN_TOGGLE, (u8)ui->open, 0u, (u64)slot_id);
        (void)ui_wake_osd_task(ui);
        return 1u;
    }
    return (ui && ui->orig_fn_exec_press)
               ? ((fn_fn_exec_press_t)ui->orig_fn_exec_press)(fn_func_id, slot_id)
               : 0u;
}

static inline int ui_fn_inject_tables(struct s5m2_ui_state *ui,
                                      const struct s5m2_fn_patch_ops *ops,
                                      void *setter_handler)
{
    static const u64 k_rec_ptrs[30] = {
        0x10FA069F0ULL, 0x10FA06A00ULL, 0x10FA06A10ULL, 0x10FA06A20ULL,
        0x10FA06A30ULL, 0x10FA06A40ULL, 0x10FA06A50ULL, 0x10FA06A60ULL,
        0x10FA06A80ULL, 0x10FA06A90ULL, 0x10FA06AA0ULL, 0x10FA06AB0ULL,
        0x10FA06AC0ULL, 0x10FA06AD0ULL, 0x10FA06AE0ULL, 0x10FA06AF0ULL,
        0x10FA06B10ULL, 0x10FA06B20ULL, 0x10FA06B30ULL, 0x10FA06B40ULL,
        0x10FA06B50ULL, 0x10FA06B60ULL, 0x10FA06B70ULL, 0x10FA06B80ULL,
        0x10FA0E640ULL, 0x10FA0E650ULL,
        0x11CB44F18ULL, 0x11CB50880ULL, 0x11CBDFA20ULL, 0x11CBDFF98ULL,
    };
    static const u64 k_ui_ptrs[3] = {
        0x11F035AF0ULL, 0x11F035B10ULL, 0x11F035B30ULL,
    };
    static const u64 k_ov_ptrs[6] = {
        0x11EF22AB8ULL, 0x11EF22F18ULL, 0x11EF44BB0ULL,
        0x11F033D18ULL, 0x11F131DE0ULL, 0x11F1551E8ULL,
    };
    static const u8 k_assign_slots[S5M2_FN_ASSIGN_SLOT_CNT] = {
        0u, 1u, 2u, 3u, 4u, 5u, 6u, 7u, 8u, 9u, 10u, 11u, 12u,
        13u, 14u, 15u, 16u, 17u, 18u, 19u, 20u, 22u, 23u, 25u, 30u, 32u,
    };
    static const char k_hex[] = "0123456789abcdef";

    u32 i;
    u8 *rec_dst = ui->fn_rec_menu;
    u8 *ui_dst = ui->fn_ui_tab;
    u8 *ov_dst = ui->fn_ov_tab;
    const volatile u8 *rec_src = (const volatile u8 *)VA_FN_REC_MENU_TAB;
    const volatile u8 *ui_src = (const volatile u8 *)VA_FN_UI_TAB;
    const volatile u8 *ov_src = (const volatile u8 *)VA_FN_OV_TAB;

    /* 1. Verify stock terminators before touching any pointer */
    if (ui_fn_rd16((const u8 *)(VA_FN_REC_MENU_TAB + 121u * 16u)) != 0xFFFFu)
        return -1;
    if (ui_fn_rd16((const u8 *)(VA_FN_UI_TAB + 317u * 64u)) != 0xFFFFu)
        return -2;
    if (ui_fn_rd16((const u8 *)(VA_FN_OV_TAB + 315u * 32u)) != 0xFFFFu)
        return -3;

    /* 2. Build relocated REC picker list with FN_ID_S5M2DK_OSD at index 1 (Page 1 Item #2) */
    ui_fn_copy_bytes(rec_dst, rec_src, 16u);
    ui_fn_zero_bytes(rec_dst + 16u, 16u);
    ui_fn_wr16(rec_dst + 16u, S5M2_FN_ID_S5M2DK_OSD);
    ui_fn_wr16(rec_dst + 18u, 0x0004u); /* visible & selectable */
    ui_fn_copy_bytes(rec_dst + 32u, rec_src + 16u, 121u * 16u);

    /* 3. Build relocated UI metadata table (append entry at index 317, shift terminator to 318) */
    ui_fn_copy_bytes(ui_dst, ui_src, 317u * 64u);
    {
        u8 *e = ui_dst + 317u * 64u;
        ui_fn_zero_bytes(e, 64u);
        ui_fn_wr16(e + 0x00u, S5M2_FN_ID_S5M2DK_OSD);
        ui_fn_wr64(e + 0x08u, VA_FN_UI_LEAF_SENTINEL);
        ui_fn_wr16(e + 0x10u, S5M2_FN_GID_S5M2DK_OSD);
        ui_fn_wr16(e + 0x12u, 0x0002u);
        ui_fn_wr64(e + 0x18u, VA_FN_UI_STR_META);
        ui_fn_wr16(e + 0x20u, S5M2_FN_RID_S5M2DK_OSD);
        ui_fn_wr16(e + 0x22u, 0x0004u);
        ui_fn_wr64(e + 0x28u, VA_FN_UI_STR_META);
        ui_fn_wr16(e + 0x30u, FN_UI_EMPTY_DESC_RID);
        ui_fn_wr16(e + 0x32u, 0x0004u);
        ui_fn_wr64(e + 0x38u, VA_FN_UI_STR_META);
    }
    ui_fn_copy_bytes(ui_dst + 318u * 64u, ui_src + 317u * 64u, 64u);

    /* 4. Build relocated overview icon table (append entry at index 315, shift terminator to 316) */
    ui_fn_copy_bytes(ov_dst, ov_src, 315u * 32u);
    {
        u8 *e = ov_dst + 315u * 32u;
        ui_fn_zero_bytes(e, 32u);
        ui_fn_wr16(e + 0x00u, S5M2_FN_ID_S5M2DK_OSD);
        ui_fn_wr16(e + 0x02u, S5M2_FN_GID_S5M2DK_OSD);
        ui_fn_wr16(e + 0x04u, 0x0002u);
        ui_fn_wr64(e + 0x08u, VA_FN_UI_STR_META);
        ui_fn_wr16(e + 0x12u, FN_UI_EMPTY_DESC_RID);
        ui_fn_wr16(e + 0x14u, 0x0004u);
        ui_fn_wr64(e + 0x18u, VA_FN_UI_STR_META);
    }
    ui_fn_copy_bytes(ov_dst + 316u * 32u, ov_src + 315u * 32u, 32u);

    /* 5. Repoint all 39 firmware pointer literals through guarded rb[] patches */
    for (i = 0u; i < 30u; i++) {
        if (ops->patch_u64(k_rec_ptrs[i], VA_FN_REC_MENU_TAB, (u64)rec_dst) != 0)
            return -10 - (int)i;
    }
    for (i = 0u; i < 3u; i++) {
        if (ops->patch_u64(k_ui_ptrs[i], VA_FN_UI_TAB, (u64)ui_dst) != 0)
            return -50 - (int)i;
    }
    for (i = 0u; i < 6u; i++) {
        if (ops->patch_u64(k_ov_ptrs[i], VA_FN_OV_TAB, (u64)ov_dst) != 0)
            return -60 - (int)i;
    }

    /* 6. Install 4 P1.2 chained hooks for string resolution, setter sync, and Fn press */
    if (ops->hook_inline(VA_UI_STR_CHAR_FN, (void *)hk_ui_fn_str_char,
                         &ui->hk_handles[3], (void **)&ui->orig_str_char) != 0)
        return -70;
    if (ops->hook_inline(VA_UI_STR_PTR_FN, (void *)hk_ui_fn_str_ptr,
                         &ui->hk_handles[4], (void **)&ui->orig_str_ptr) != 0)
        return -71;
    if (ops->hook_inline(VA_FN_SETTER_REC, setter_handler,
                         &ui->hk_handles[5], (void **)&ui->orig_fn_setter_rec) != 0)
        return -72;
    if (ops->hook_inline(VA_FN_EXEC_PRESS, (void *)hk_ui_fn_exec_press,
                         &ui->hk_handles[6], (void **)&ui->orig_fn_exec_press) != 0)
        return -73;

    /* 7. Protect all 26 assignable REC Fn slots under Core ABI v6 Guarded-Setting */
    for (i = 0u; i < S5M2_FN_ASSIGN_SLOT_CNT; i++) {
        u8 slot = k_assign_slots[i];
        char key[16];
        struct s5m2_guarded_setting gs;
        key[0] = 'g'; key[1] = 's'; key[2] = '_'; key[3] = 'f'; key[4] = 'n';
        key[5] = k_hex[(slot >> 4) & 0xFu];
        key[6] = k_hex[slot & 0xFu];
        key[7] = '\0';
        gs.kv_key = key;
        gs.eep_va = VA_FN_EEP_REC_BASE + (u64)slot * 2ULL;
        gs.live_va = VA_FN_LIVE_REC_BASE + (u64)slot * 2ULL;
        gs.width = 2u;
        gs.preserve_mask = 0u;
        gs.custom_val = S5M2_FN_ID_S5M2DK_OSD;
        gs.fallback_val = *(const volatile u16 *)(VA_FN_FACTORY_REC_TAB + (u64)slot * 2ULL);
        gs.flags = S5M2_GS_FLAG_RESTORE_ON_BOOT;
        if (ops->register_gset(&gs) < 0)
            return -80 - (int)i;
    }

    ui->fn_injected = 1u;
    return 0;
}

#endif /* S5M2_UI_FN_H */
