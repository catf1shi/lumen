/* mods/sd_loader/s5m2_ui_state.h -- Shared persistent state for P1.3 OSD, Native Fn & HUD.
 *
 * Lives at S5M2_UI_STATE_VA (0x102C00000, 128 KiB) in Tier-2 continuous RWX DRAM so all
 * UI state, OpenVG path cache, hook handles, and relocated Fn/MyMenu tables survive
 * Phase-2 DFS_Mount re-entries across the same boot.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_UI_STATE_H
#define S5M2_UI_STATE_H

#include "core_api.h"

#define S5M2_UI_STATE_VER        2u
#define S5M2_UI_TEXT_CACHE_CAP   32u
#define S5M2_UI_DIAG_TITLE_CAP   48u

#define S5M2_UI_FOCUS_NAV        0u
#define S5M2_UI_FOCUS_LIST       1u

#define S5M2_UI_COMBO_DISP_Q     0u
#define S5M2_UI_COMBO_DISP_HOLD  1u

#define S5M2_FN_ID_S5M2DK_OSD      0x0130u
#define S5M2_FN_RID_S5M2DK_OSD     0x0DADu
#define S5M2_FN_GID_S5M2DK_OSD     0x414Au

#define S5M2_MYMENU_ID_S5M2DK_OSD  0x039Bu
#define S5M2_MYMENU_SLOT_CNT       23u
#define S5M2_MYMENU_CAT_CNT        6u
#define S5M2_MAIN_UI_TAB_CAP       476u

#define S5M2_FN_REC_MAX_ROWS       124u
#define S5M2_FN_UI_MAX_ROWS      320u
#define S5M2_FN_OV_MAX_ROWS      320u

#define S5M2_FN_ASSIGN_SLOT_CNT  26u

/* 0x58-byte KeyPacket layout verified from 06:0x11D18F290 & 06:0x11CFDBA00 */
struct s5m2_key_bank {
    u32 state;
    u32 press;
    u32 repeat;
    u32 release;
};

struct s5m2_key_packet {
    struct s5m2_key_bank bank0;
    struct s5m2_key_bank bank1;
    struct s5m2_key_bank bank2;
    u8 switches[0x10];
    signed char ctrl_dial_delta;
    signed char dial_reserved;
    signed char front_dial_delta;
    signed char rear_dial_delta;
    u8 grip_dial_deltas[4];
    struct s5m2_key_bank bank3;
};

/* Bank0 bits */
#define S5M2_K0_LEFT         (1u << 0)
#define S5M2_K0_RIGHT        (1u << 1)
#define S5M2_K0_UP           (1u << 2)
#define S5M2_K0_DOWN         (1u << 3)
#define S5M2_K0_SET          (1u << 4)
#define S5M2_K0_PLAY         (1u << 5)
#define S5M2_K0_DISP         (1u << 6)
#define S5M2_K0_DELETE       (1u << 7)
#define S5M2_K0_SHUTTER_HALF (1u << 8)
#define S5M2_K0_SHUTTER_FULL (1u << 9)
#define S5M2_K0_Q_MENU       (1u << 13)
#define S5M2_K0_CTRL_DIAL_L  (1u << 26)
#define S5M2_K0_CTRL_DIAL_R  (1u << 27)

/* Bank1 bits */
#define S5M2_K1_FRONT_DIAL_L (1u << 0)
#define S5M2_K1_FRONT_DIAL_R (1u << 1)
#define S5M2_K1_REAR_DIAL_L  (1u << 2)
#define S5M2_K1_REAR_DIAL_R  (1u << 3)
#define S5M2_K1_RETURN       (1u << 14)

/* Bank2 bits (8-way joystick) */
#define S5M2_K2_JOY_LEFT     (1u << 0)
#define S5M2_K2_JOY_RIGHT    (1u << 1)
#define S5M2_K2_JOY_UP       (1u << 2)
#define S5M2_K2_JOY_DOWN     (1u << 3)
#define S5M2_K2_JOY_CENTER   (1u << 4)

struct s5m2_vg_text_cache {
    u64 hash64;
    void *path;
    u32 baseline_bits;
    u32 scale_y_bits;
    u32 lru_tick;
    u16 w_px;
    u16 h_px;
    u16 str_len;
    u8 outline;
    u8 used;
};

struct s5m2_ui_page_slot {
    u32 owner_slot;
    u32 active;
    struct s5m2_osd_page_desc desc;
};

struct s5m2_ui_hud_slot {
    u32 owner_slot;
    u32 active;
    struct s5m2_osd_hud_desc desc;
};

#define S5M2_UI_TRACE_CAP 64u

enum s5m2_ui_trace_ev {
    S5M2_UI_EV_FN_TOGGLE       = 1u,
    S5M2_UI_EV_MYMENU_OPEN     = 2u,
    S5M2_UI_EV_API_SET_OPEN    = 3u,
    S5M2_UI_EV_KEY_CONSUMED    = 4u,
    S5M2_UI_EV_WAKE_SENT       = 5u,
    S5M2_UI_EV_WAKE_ERR        = 6u,
    S5M2_UI_EV_MBX_MSG_RECV    = 7u,
    S5M2_UI_EV_OWNER_SERVICE   = 8u,
    S5M2_UI_EV_GMW_SWAP_ENTER  = 9u,
    S5M2_UI_EV_EGL_SWAP_RENDER = 10u,
    S5M2_UI_EV_EGL_SWAP_REPAIR = 11u,
    S5M2_UI_EV_GMW_SWAP_EXIT   = 12u,
    S5M2_UI_EV_VOTE_SET        = 13u,
    S5M2_UI_EV_VOTE_RESTORE    = 14u,
    S5M2_UI_EV_GMW_DEINIT      = 15u
};

struct s5m2_ui_trace_entry {
    u32 seq;
    u16 ev;
    u8 flags;
    u8 disp_out;
    u32 desired_gen;
    u32 rendered_gen;
    u64 arg0;
};

/* The sorted index contains only small references. Provider data lives in
 * the owner slot. The offline catalog has no callable plugin pointers. */
#define S5M2_UI_OFFLINE_CAP 16u
#define S5M2_UI_TREE_CAP (S5M2_OSD_MAX_PAGES * S5M2_OSD_MAX_MOUNTS + S5M2_UI_OFFLINE_CAP)
struct s5m2_ui_mount_set {
    u32 count;
    struct s5m2_osd_mount items[S5M2_OSD_MAX_MOUNTS];
};
struct s5m2_ui_ref {
    u8 slot, index;
};

struct s5m2_ui_state {
    u32 magic;
    u32 ver;
    u32 hooks_installed;
    u32 fn_injected;

    /* Interactive OSD state */
    volatile u32 open;
    u32 translucent;
    u32 hud_enabled;
    u32 fallback_combo;
    u32 focus_pane;
    u32 active_tab;
    u32 selected_row;
    u32 scroll_top;
    u32 disp_hold_ticks;

    /* Telemetry */
    u32 frames_drawn;
    u32 keys_intercepted;
    u32 fn_triggers;
    u32 page_count;
    u32 hud_count;
    u32 last_vg_err;

    /* High-contrast diagnostic banner */
    u32 diag_active;
    int diag_rc;
    u64 diag_va;
    u32 diag_expect;
    u32 diag_actual;
    u16 diag_title[S5M2_UI_DIAG_TITLE_CAP];

    /* Registered plugin pages & HUDs */
    struct s5m2_ui_page_slot pages[S5M2_OSD_MAX_PAGES];
    struct s5m2_ui_hud_slot huds[S5M2_OSD_MAX_HUDS];

    /* OpenVG handle cache (owned exclusively by EGL render thread) */
    void *vg_ctx;
    void *rect_path;
    void *fill_paint;
    u32 vg_ready;
    u32 lru_clock;
    struct s5m2_vg_text_cache text_cache[S5M2_UI_TEXT_CACHE_CAP];

    /* P1.2 Hook handles & next pointers */
    u32 hk_handles[8];
    u64 orig_egl_swap;
    u64 orig_gmw_swap;
    u64 orig_process_key;
    u64 orig_fn_exec_press;
    u64 orig_fn_setter_rec;
    u64 orig_str_char;
    u64 orig_str_ptr;
    u64 orig_gmw_vg_deinit;

    /* Per-category cursor memory (up to 8 tabs) */
    u8 tab_sel[8];
    u8 tab_scroll[8];

    /* Relocated Fn Button Set tables */
    u8 fn_rec_menu[S5M2_FN_REC_MAX_ROWS * 16u] __attribute__((aligned(8)));
    u8 fn_ui_tab[S5M2_FN_UI_MAX_ROWS * 64u] __attribute__((aligned(8)));
    u8 fn_ov_tab[S5M2_FN_OV_MAX_ROWS * 32u] __attribute__((aligned(8)));

    /* Native My Menu (User Icon) injection & Guarded-Setting rollback handles */
    u32 mymenu_injected;
    u32 mm_hk_handles[5];
    u64 orig_mymenu_exec;
    u64 orig_mymenu_add;
    u64 orig_mymenu_sort;
    u64 orig_mymenu_del;
    u64 orig_mymenu_del_all;
    u8 mm_cat_arr[S5M2_MYMENU_CAT_CNT * 16u] __attribute__((aligned(8)));
    u8 mm_custom_tab[2u * 16u] __attribute__((aligned(8)));
    u8 main_ui_tab[S5M2_MAIN_UI_TAB_CAP * 64u] __attribute__((aligned(8)));

    /* Native DISP layer-vote & dirty-redraw state */
    u8 layer_hidden;
    u8 dirty;
    u8 layer_vote_ok;
    u8 _pad_lv;

    /* Zero-flicker generation, owner-task wake, buffer repair & hardware telemetry (strictly appended) */
    volatile u32 desired_gen;
    volatile u32 rendered_gen;
    volatile u32 submitted_gen;
    volatile u32 presented_gen;

    u32 hk_mbx_recv;
    u32 last_vg_text_rc;
    u64 orig_mbx_recv;

    void *last_lcd_surf;
    void *last_win0;
    u64 last_front_buf;
    u64 last_back_buf;
    u64 repair_pending_buf;

    u32 last_egl_rc;
    u32 last_gmw_rc;
    u32 wake_attempts;
    u32 wake_failures;
    u32 mbx_wakes_handled;
    u32 repair_frames;
    u32 deinit_count;
    u32 owner_reentry_guard;

    volatile u8 wake_pending;
    volatile u8 close_pending;
    u8 close_to_lv;
    u8 close_clean_cnt;
    u8 close_req_sent;
    u8 vote_active_out;
    u8 vote_saved_val;
    u8 vote_saved_valid;
    u8 last_eff_mask;
    u8 trace_head;
    u8 _pad_tr[2];
    u32 trace_seq;
    struct s5m2_ui_trace_entry trace[S5M2_UI_TRACE_CAP];
    u32 option_open, option_cursor;

    /* Lumen v10. Preserve the offsets of the v8/v9 telemetry above. */
    u32 subpage, parent_row, dialog, accept, dark, notice;
    u32 kv_error, last_mode, mode_valid;
    /* v11 replaces the private v10 routes. No telemetry above moved. */
    struct s5m2_ui_mount_set mounts[S5M2_OSD_MAX_PAGES];
    struct s5m2_ui_ref tree[S5M2_UI_TREE_CAP];
    u32 tree_count;
};

_Static_assert(sizeof(struct s5m2_ui_state) <= S5M2_UI_STATE_SIZE, "S5UI overflow");
_Static_assert(S5M2_OSD_MAX_ROWS <= 255u, "tab_sel stores byte offsets");

#endif /* S5M2_UI_STATE_H */
