/* Lumen keypad, dial and joystick handling. Preserve physical switches
 * including the power switch, and forward only S1 when closing to LiveView. */
#ifndef S5M2_UI_MGR_H
#define S5M2_UI_MGR_H

#include "s5m2_ui_render.h"
#include "s5m2_ui_fn.h"
#include "s5m2_ui_mymenu.h"

#define VA_PROCESS_KEY_EVENT    0x11CFDBA00ULL
#define VA_GMW_RENDER_AND_SWAP  0x11EE5B680ULL
#define VA_EGL_SWAP_BUFFERS     0x11D537280ULL
#define VA_GMW_DISP_DIRTY_0     0x121283530ULL
#define VA_GMW_FORCE_REDRAW     0x1212835C4ULL
#define VA_GMW_PLANE0_DIRTY     0x1212835D0ULL

static inline void ui_scrub_key_packet(struct s5m2_key_packet *pkt)
{
    u32 i;
    if (!pkt)
        return;
    pkt->bank0.state = 0u; pkt->bank0.press = 0u; pkt->bank0.repeat = 0u; pkt->bank0.release = 0u;
    pkt->bank1.state = 0u; pkt->bank1.press = 0u; pkt->bank1.repeat = 0u; pkt->bank1.release = 0u;
    pkt->bank2.state = 0u; pkt->bank2.press = 0u; pkt->bank2.repeat = 0u; pkt->bank2.release = 0u;
    pkt->bank3.state = 0u; pkt->bank3.press = 0u; pkt->bank3.repeat = 0u; pkt->bank3.release = 0u;
    pkt->ctrl_dial_delta = 0;
    pkt->dial_reserved = 0;
    pkt->front_dial_delta = 0;
    pkt->rear_dial_delta = 0;
    for (i = 0u; i < 4u; i++)
        pkt->grip_dial_deltas[i] = 0u;
    /* Preserve pkt->switches[0..15] (+0x30..+0x3F) so Power Switch & Mode Dial keep working! */
}

static inline int ui_check_close_fn_pressed(const struct s5m2_key_packet *pkt,
                                            const struct s5m2_ui_mgr_ops *ops)
{
    static const struct { u32 mask; u8 slot; } k_b0_fn[10] = {
        { 1u << 19, 0u },          /* Fn1 */
        { 1u << 20, 1u },          /* Fn2 */
        { 1u << 21, 0x16u },       /* Fn3 */
        { 1u << 18, 0x13u },       /* AF-ON */
        { 1u << 24, 0x10u },       /* WB */
        { 1u << 23, 0x11u },       /* ISO */
        { 1u << 25, 0x12u },       /* +/- */
        { 1u << 14, 0x19u },       /* LVF */
        { 1u << 11, 0x17u },       /* REC */
        { S5M2_K0_Q_MENU, 0x14u }, /* Q */
    };
    u32 i;
    if (!pkt || !ops || !ops->is_slot_osd)
        return 0;
    for (i = 0u; i < 10u; i++) {
        if ((pkt->bank0.press & k_b0_fn[i].mask) != 0u &&
            ops->is_slot_osd(k_b0_fn[i].slot))
            return 1;
    }
    return 0;
}

static inline void ui_move(struct s5m2_ui_state *ui, const struct s5m2_ui_mgr_ops *ops,
                           int delta, int include_current)
{
    u32 id = ui_screen_id(ui), n = ui_row_count(ui,id,ops);
    u32 total = n + (ui_header_action(ui,id,ops) == DLG_RESTART);
    u32 row = ui->selected_row < total ? ui->selected_row : 0;
    for (u32 step = 0; step < total; ++step) {
        if (step || !include_current)
            row = (row + (delta < 0 ? total-1 : 1)) % total;
        struct ui_row r;
        if (row == n || (!ui_get_row(ui,id,row,&r,ops) && !r.disabled && r.action != ROW_READ)) {
            ui->selected_row = row;
            if (!ui->subpage) ui->tab_sel[ui->active_tab] = (u8)row;
            return;
        }
    }
    ui->selected_row = 0;
}

static inline void ui_back(struct s5m2_ui_state *ui)
{
    if (ui->subpage) {
        ui->selected_row = ui->parent_row;
        ui->subpage = 0;
        ui->scroll_top = 0;
    } else if (ui->focus_pane == S5M2_UI_FOCUS_LIST) {
        ui->focus_pane = S5M2_UI_FOCUS_NAV;
    } else ui->open = 0;
}

static inline int ui_dispatch(struct s5m2_ui_state *ui, struct ui_row *r,
                              const struct s5m2_ui_mgr_ops *ops, u32 action)
{
    switch (r->action) {
    case ROW_THEME: {
        u32 want = action - S5M2_OSD_ACT_SELECT;
        if (want > 1 || want == ui->dark) return 0;
        if (!ops || !ops->kv_set_u32_ns || !ops->kv_flush ||
            ops->kv_set_u32_ns("s5m2dk","theme",want)) return -1;
        if (ops->kv_flush()) {
            /* A later unrelated save must not commit this failed change. */
            (void)ops->kv_set_u32_ns("s5m2dk","theme",ui->dark);
            return -1;
        }
        ui->dark = want;
        return 0;
    }
    case ROW_MODULE:
        return ops && ops->toggle_mod ? ops->toggle_mod(r->index) : -1;
    case ROW_PLUGIN:
        return r->page->on_action(r->index,action);
    case ROW_GO:
        ui->parent_row = ui->selected_row;
        ui->subpage = r->index;
        ui->selected_row = ui->scroll_top = 0;
        ui_move(ui,ops,1,1);
        return 0;
    case ROW_RESET:
        ui->dialog = DLG_RESET;
        ui->accept = 0;
        return 0;
    default: return 0;
    }
}

static inline int ui_confirm(struct s5m2_ui_state *ui, u32 kind,
                             const struct s5m2_ui_mgr_ops *ops)
{
    if (kind == DLG_RESTART) {
        /* LIST.TXT was saved on each edit. Only the physical power switch
         * has a verified PRE_FLUSH -> POWER_OFF path on this body. */
        if (ui_header_action(ui,ui_screen_id(ui),ops) != DLG_RESTART) return -1;
        ui->open = 0;
        return 0;
    }
    int rc = 0;
    if (kind == DLG_RESET) {
        for (u32 i = 0; i < S5M2_OSD_MAX_PAGES; ++i) {
            struct s5m2_ui_page_slot *p = &ui->pages[i];
            if (p->active && p->desc.on_action && p->desc.on_action(0,S5M2_OSD_ACT_RESET))
                rc = -1;
        }
    } else if (kind == DLG_CATEGORY || kind == DLG_SUBPAGE) {
        struct s5m2_osd_page_desc *page = 0;
        u32 id = ui_screen_id(ui);
        const struct s5m2_osd_mount *m = ui_reset_scope(ui,id,ops,&page);
        if (!m || !page || !page->on_action || kind != ui_header_action(ui,id,ops)) return -1;
        rc = page->on_action(m->first,S5M2_OSD_ACT_RESET_PAGE);
    } else return -1;
    if (!rc) ui->notice = MSG_RESET;
    return rc;
}

static inline void ui_diag_test(struct s5m2_ui_state *ui)
{
    if (ui->diag_active) {
        ui->diag_active = 0;
        ui->diag_rc = 0;
        return;
    }
    ui_u16_copy(ui->diag_title,S5M2_UI_DIAG_TITLE_CAP,
                ui_is_zh_font() ? u"诊断横幅自检" : u"Diagnostic self-test");
    ui->diag_va = 0;
    ui->diag_expect = ui->diag_actual = 0;
    ui->diag_rc = -1;
    ui->diag_active = 1;
}

static inline int ui_process_key_packet(struct s5m2_ui_state *ui,
                                        struct s5m2_key_packet *pkt,
                                        const struct s5m2_ui_mgr_ops *ops)
{
    if (!ui || ui->magic != S5M2_UI_MAGIC || !pkt || !ui->open) return 0;
    u32 press = pkt->bank0.press;
    u32 b0 = press | pkt->bank0.repeat;
    u32 b1 = pkt->bank1.press | pkt->bank1.repeat;
    u32 b2 = pkt->bank2.press | pkt->bank2.repeat;
    int back = (press & S5M2_K0_DELETE) || (pkt->bank1.press & S5M2_K1_RETURN);
    int set = (press & S5M2_K0_SET) || (pkt->bank2.press & S5M2_K2_JOY_CENTER);
    int up = (b0 & (S5M2_K0_UP | S5M2_K0_CTRL_DIAL_L)) ||
             (b1 & (S5M2_K1_FRONT_DIAL_L | S5M2_K1_REAR_DIAL_L)) || (b2 & S5M2_K2_JOY_UP);
    int down = (b0 & (S5M2_K0_DOWN | S5M2_K0_CTRL_DIAL_R)) ||
               (b1 & (S5M2_K1_FRONT_DIAL_R | S5M2_K1_REAR_DIAL_R)) || (b2 & S5M2_K2_JOY_DOWN);
    int left = (b0 & S5M2_K0_LEFT) || (b2 & S5M2_K2_JOY_LEFT);
    int right = (b0 & S5M2_K0_RIGHT) || (b2 & S5M2_K2_JOY_RIGHT);
    int quick = press & S5M2_K0_Q_MENU;
    int disp = press & S5M2_K0_DISP;
    int close = ui_check_close_fn_pressed(pkt,ops);
    ui_scrub_key_packet(pkt);
    ui->keys_intercepted++;
    if (close || (press & (S5M2_K0_SHUTTER_HALF | S5M2_K0_SHUTTER_FULL))) {
        pkt->bank0.press = pkt->bank0.state = press & S5M2_K0_SHUTTER_HALF;
        ui->open = ui->option_open = ui->dialog = ui->accept = 0;
        ui->dirty = 1;
        return 1;
    }
    if (!back && !set && !up && !down && !left && !right && !quick && !disp) return 1;
    ui->dirty = 1;
    ui->notice = MSG_NONE;
    if (ui->dialog) {
        if (back || set) {
            u32 kind = ui->dialog, accept = ui->accept;
            ui->dialog = ui->accept = 0;
            if (!back && accept && ui_confirm(ui,kind,ops)) ui->notice = MSG_ERROR;
        } else if (left || right) ui->accept = right && !left;
        return 1;
    }
    u32 id = ui_screen_id(ui);
    struct ui_row r;
    if (ui->option_open) {
        if (back || ui_get_row(ui,id,ui->selected_row,&r,ops) || r.disabled || !r.item.options ||
            ui->option_cursor >= r.item.option_count) ui->option_open = 0;
        else if (set) {
            if (ui_dispatch(ui,&r,ops,S5M2_OSD_ACT_SELECT+ui->option_cursor)) ui->notice = MSG_ERROR;
            ui->option_open = 0;
        } else if ((up || left) && ui->option_cursor) --ui->option_cursor;
        else if ((down || right) && ui->option_cursor+1 < r.item.option_count) ++ui->option_cursor;
        return 1;
    }
    if (back) ui_back(ui);
    else if (ui->focus_pane == S5M2_UI_FOCUS_NAV) {
        if (up || down) {
            ui->tab_sel[ui->active_tab] = (u8)ui->selected_row;
            ui->active_tab = (ui->active_tab + (up ? 3 : 1)) % 4;
            ui->selected_row = ui->tab_sel[ui->active_tab];
            ui->scroll_top = 0;
        } else if (right || set) ui->focus_pane = S5M2_UI_FOCUS_LIST;
        ui_move(ui,ops,1,1);
    } else if (up || down) ui_move(ui,ops,up ? -1 : 1,0);
    else if (disp && id == UI_STATUS) ui_diag_test(ui);
    else if (disp || (set && ui->selected_row == ui_row_count(ui,id,ops))) {
        ui->dialog = ui_header_action(ui,id,ops);
        ui->accept = 0;
    } else if (!ui_get_row(ui,id,ui->selected_row,&r,ops)) {
        struct s5m2_osd_item_view *v = &r.item;
        int rc = 0;
        if (quick && !r.disabled && r.action == ROW_PLUGIN && r.page && r.page->on_action)
            rc = r.page->on_action(r.index,S5M2_OSD_ACT_QUICK);
        else if (r.disabled || r.action == ROW_READ) {
            if (left) ui_back(ui);
        } else if (r.segment && (left || right) && v->options && v->option_count) {
            u32 pos = v->current_option;
            if (left && !pos) ui_back(ui);
            else {
                u32 next = left ? pos-1 : pos >= v->option_count ? 0 : pos+1;
                if (next < v->option_count) rc = ui_dispatch(ui,&r,ops,S5M2_OSD_ACT_SELECT+next);
            }
        } else if (v->val_kind == S5M2_OSD_VAL_TOGGLE && (left || right)) {
            if (!!v->is_on != right) rc = ui_dispatch(ui,&r,ops,S5M2_OSD_ACT_TOGGLE);
        } else if (left) ui_back(ui);
        else if (set || right) {
            if (v->val_kind == S5M2_OSD_VAL_PRESET && v->option_count && v->options) {
                ui->option_cursor = v->current_option < v->option_count ? v->current_option : 0;
                ui->option_open = 1;
            } else rc = ui_dispatch(ui,&r,ops,S5M2_OSD_ACT_TOGGLE);
        }
        if (rc) ui->notice = MSG_ERROR;
    }
    return 1;
}

#endif
