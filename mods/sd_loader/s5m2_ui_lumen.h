/* Lumen 960 x 640. All metrics are LCD pixels, colors are OpenVG RRGGBBAA.
 * FDL draws the same language-specific UTF-16 runs as the native menus. */
#ifndef S5M2_UI_LUMEN_H
#define S5M2_UI_LUMEN_H

struct ui_palette {
    u32 panel, rail, track, off, line, ink, muted, dim, symbol, active,
        raised, focus, thumb, scrim, shadow, edge;
};
/* Match web/styles.css. A thin edge marks the selection even when keyboard
 * focus moves away. Shadows and the modal shade also have equal channels. */
#define GRAY(v) S5M2_OSD_GRAY(v, 0xff)
static const struct ui_palette ui_palettes[2] = {
    {
        .panel = GRAY(0xff), .rail = GRAY(0xf7), .track = GRAY(0xef), .off = GRAY(0x82),
        .line = GRAY(0xe5), .ink = GRAY(0x12), .muted = GRAY(0x5c), .dim = GRAY(0x68),
        .symbol = GRAY(0x70), .active = GRAY(0x12), .raised = GRAY(0xff), .focus = GRAY(0xef),
        .thumb = GRAY(0xff), .edge = GRAY(0x82),
        .scrim = S5M2_OSD_GRAY(0x14, 0x30), .shadow = S5M2_OSD_GRAY(0, 0x10)
    }, {
        .panel = GRAY(0x23), .rail = GRAY(0x1c), .track = GRAY(0x16), .off = GRAY(0x80),
        .line = GRAY(0x3a), .ink = GRAY(0xf3), .muted = GRAY(0xbc), .dim = GRAY(0xa2),
        .symbol = GRAY(0xaa), .active = GRAY(0xed), .raised = GRAY(0x3e), .focus = GRAY(0x33),
        .thumb = GRAY(0xec), .edge = GRAY(0x92),
        .scrim = S5M2_OSD_GRAY(0x06, 0x91), .shadow = S5M2_OSD_GRAY(0, 0x38)
    }
};
#undef GRAY

static inline void ui_face(struct s5m2_ui_state *ui, const struct ui_palette *c,
                           int x, int y, int w, int h, int rad)
{
    ui_vg_fill_rrect(ui,x-1,y+3,w+2,h+1,rad+1,c->shadow);
    ui_vg_fill_rrect(ui,x,y+1,w,h+1,rad,c->shadow);
    ui_vg_fill_rrect(ui,x,y,w,h,rad,c->raised);
    ui_vg_stroke_rrect(ui,x,y,w,h,rad,1,c->edge);
}

static void ui_rail(struct s5m2_ui_state *ui, const struct ui_palette *c)
{
    static const u16 *const tabs[][2] = {
        {u"Image",u"画质"},{u"Shoot",u"拍摄"},{u"Display",u"显示"},{u"Extend",u"扩展"}
    };
    int zh = ui_is_zh_font();
    ui_vg_fill_rect(ui,0,64,215,576,c->rail);
    ui_vg_fill_rect(ui,215,64,1,576,c->line);
    for (u32 i = 0; i < 4; ++i) {
        int cy = 136+144*(int)i, on = i == ui->active_tab;
        if (on) {
            ui_face(ui,c,16,cy-49,184,98,19);
            if (ui->focus_pane == S5M2_UI_FOCUS_NAV)
                ui_vg_stroke_rrect(ui,16,cy-49,184,98,19,2,c->active);
        }
        ui_icon(ui,S5M2_ICON_IRIS+i,zh ? 67 : 53,cy,42,on ? c->active : c->muted,c->rail);
        ui_draw_cell_text(ui,zh ? 106 : 84,193,cy,zh ? 31 : 28,tabs[i][zh],
                          on ? c->ink : c->muted,0);
    }
}

static void ui_header(struct s5m2_ui_state *ui, const struct ui_palette *c, const u16 *title,
                       u32 act, int selected)
{
    int zh = ui_is_zh_font(), x = 249;
    ui_icon(ui,S5M2_ICON_BRAND,47,32,36,c->ink,c->panel);
    ui_draw_cell_text(ui,75,211,32,36,u"Lumen",c->ink,0);
    ui_vg_fill_rect(ui,0,63,960,1,c->line);
    if (ui->subpage || ui->option_open) {
        ui_icon(ui,S5M2_ICON_BACK,259,32,30,c->ink,c->panel);
        x = 300;
    }
    if (ui->notice == MSG_ERROR) title = zh ? u"操作失败，请检查 SD 卡" : u"Action failed. Check SD card";
    if (ui->notice == MSG_RESET) title = zh ? u"已重置" : u"Settings reset";
    if (ui->option_open) act = 0;
    int test = !ui->option_open && ui->subpage == UI_STATUS;
    int restart = act == DLG_RESTART;
    int start = restart ? 670 : 727;
    if (ui->notice == MSG_ERROR) ui_vg_fill_rrect(ui,x-12,16,4,32,2,c->active);
    ui_draw_cell_text(ui,x,act || test ? start-12 : 929,32,31,title,c->ink,0);
    if (act || test) {
        u32 color = restart ? c->panel : c->muted;
        if (restart) {
            ui_vg_fill_rrect(ui,start,8,940-start,48,12,c->active);
            if (selected) ui_vg_stroke_rrect(ui,start-4,4,948-start,56,16,2,c->active);
        }
        ui_draw_cell_text(ui,start+11,start+78,32,21,u"DISP.",color,0);
        ui_icon(ui,restart ? S5M2_ICON_POWER : test ? S5M2_ICON_PULSE : S5M2_ICON_RESET,start+94,32,28,color,c->panel);
        ui_draw_cell_text(ui,start+117,932,32,27,
                          restart ? (zh ? u"重启应用" : u"Restart")
                          : test ? (zh ? u"自检" : u"Test") : (zh ? u"重置" : u"Reset"),color,0);
    }
}

static void ui_segments(struct s5m2_ui_state *ui, const struct ui_palette *c,
                        const struct s5m2_osd_item_view *v, int cy, int wide, int focus)
{
    int x = wide ? 249 : 610, w = 927-x, h = wide || ui->active_tab == UI_DISPLAY ? 84 : 75;
    if (!v->options || !v->option_count || v->option_count > 3) return;
    ui_vg_fill_rrect(ui,x,cy-h/2,w,h,16,c->track);
    ui_vg_stroke_rrect(ui,x,cy-h/2,w,h,16,1,c->shadow);
    for (u32 i = 0; i < v->option_count; ++i) {
        int l = x+5+(w-10)*(int)i/(int)v->option_count;
        int r = x+5+(w-10)*(int)(i+1)/(int)v->option_count;
        int sel = i == v->current_option;
        if (sel) {
            ui_face(ui,c,l,cy-h/2+5,r-l,h-10,11);
            if (focus) ui_vg_stroke_rrect(ui,l,cy-h/2+5,r-l,h-10,11,2,c->active);
        }
        ui_draw_cell_text(ui,l+5,r-5,cy,wide ? 31 : 28,v->options[i],sel ? c->ink : c->muted,2);
    }
}

static void ui_toggle(struct s5m2_ui_state *ui, const struct ui_palette *c, int cy, int on,
                      int disabled)
{
    int x = on ? 888 : 852;
    ui_vg_fill_rrect(ui,847,cy-22,80,44,22,on ? c->active : disabled ? c->line : c->off);
    ui_vg_fill_rrect(ui,x,cy-15,34,34,17,c->shadow);
    ui_vg_fill_rrect(ui,x,cy-17,34,34,17,on ? c->panel : c->thumb);
}

static void ui_draw_row(struct s5m2_ui_state *ui, const struct ui_palette *c, struct ui_row *r,
                        int top, int h, int focus, int wide)
{
    const struct s5m2_osd_item_view *v = &r->item;
    int cy = top+h/2, x = r->icon ? 301 : 249, right = 927;
    if (focus && !r->disabled && r->action != ROW_READ) {
        if (!r->segment) ui_vg_fill_rrect(ui,233,top+6,710,h-12,16,c->focus);
        ui_vg_fill_rrect(ui,233,cy-h*22/100,4,h*44/100,2,c->active);
    }
    int label_y = wide ? top+43 : r->note ? cy-20 : cy;
    if (r->icon) ui_icon(ui,r->icon,267,label_y,36,
                         r->disabled ? c->dim : wide ? c->ink : c->symbol,c->panel);
    if (r->segment) {
        ui_segments(ui,c,v,wide ? top+121 : cy,wide,focus);
        if (!wide) right = 594;
        else if (v->current_option >= v->option_count)
            ui_draw_cell_text(ui,600,927,label_y,28,v->val_u16,c->muted,1);
    } else {
        const u16 *value = v->val_u16;
        if (v->val_kind == S5M2_OSD_VAL_TOGGLE) {
            ui_toggle(ui,c,cy,v->is_on,r->disabled);
            if (r->action != ROW_MODULE) value = 0;
            right = 829;
        } else if (r->action == ROW_GO || (v->val_kind == S5M2_OSD_VAL_PRESET && !r->disabled)) {
            ui_icon(ui,r->action == ROW_GO ? S5M2_ICON_RIGHT : S5M2_ICON_DOWN,915,cy,26,c->symbol,c->panel);
            right = 889;
        }
        if (value && *value)
            right = ui_draw_cell_text(ui,527,right,cy,r->action == ROW_MODULE ? 27 : 31,value,
                r->action == ROW_MODULE && v->is_warn ? c->ink : c->muted,1)-18;
        if (r->meter_count) {
            right -= 4 + 16*(int)r->meter_count;
            for (u32 k = 0; k < r->meter_count; ++k)
                ui_vg_fill_rrect(ui,right+16*(int)k,cy-10,11,21,3,r->meter & (1u<<k) ? c->active : c->off);
        }
    }
    ui_draw_cell_text(ui,x,right,label_y,31,v->name_u16,r->disabled ? c->dim : c->ink,0);
    if (r->note) ui_draw_cell_text(ui,x,right,cy+22,27,r->note,c->muted,0);
}

static void ui_draw_dialog(struct s5m2_ui_state *ui, const struct ui_palette *c,
                           const struct s5m2_ui_mgr_ops *ops)
{
    int zh = ui_is_zh_font(), ok = ui->accept, restart = ui->dialog == DLG_RESTART;
    if (!ui->dialog || ui->dialog > DLG_RESTART) return;
    const u16 *prompt, *detail;
    if (restart) {
        prompt = zh ? u"重启后应用插件更改？" : u"Apply on restart?";
        detail = zh ? u"确认后请关闭电源，再重新开机" : u"After confirming, turn the camera off and on";
    } else if (ui->dialog == DLG_RESET) {
        prompt = zh ? u"重置全部增强设置？" : u"Reset all enhancements?";
        detail = zh ? u"保留菜单主题和插件启停选择" : u"Keep theme and plugin choices";
    } else {
        const struct s5m2_osd_mount *m = ui_reset_scope(ui,ui_screen_id(ui),ops,0);
        if (!m) return;
        prompt = ui_local(m->reset->prompt);
        detail = ui_local(m->reset->detail);
    }
    ui_vg_fill_rect(ui,0,0,960,640,c->scrim);
    ui_vg_fill_rrect(ui,140,181,680,300,31,c->shadow);
    ui_vg_fill_rrect(ui,144,174,672,292,29,c->panel);
    ui_vg_stroke_rrect(ui,144,174,672,292,29,1,c->line);
    ui_draw_cell_text(ui,164,796,238,36,prompt,c->ink,2);
    if (detail) ui_draw_cell_text(ui,166,794,296,28,detail,c->muted,2);
    ui_vg_fill_rrect(ui,488,359,304,82,17,c->active);
    ui_vg_stroke_rrect(ui,ok ? 484 : 164,355,312,90,21,3,c->active);
    ui_draw_cell_text(ui,168,472,400,31,zh ? u"取消" : u"Cancel",c->ink,2);
    ui_draw_cell_text(ui,488,792,400,31,restart ? (zh ? u"确认" : u"Confirm")
                      : (zh ? u"重置" : u"Reset"),c->panel,2);
}

static void ui_render_full_osd(struct s5m2_ui_state *ui, const struct s5m2_ui_mgr_ops *ops)
{
    const struct ui_palette *c = &ui_palettes[!!ui->dark];
    u32 id = ui_screen_id(ui), n = ui_row_count(ui,id,ops);
    u32 cursor = ui->selected_row;
    int picking = ui->option_open;
    struct ui_row choices;
    const u16 *title = ui_title(ui,id);
    ui_rail(ui,c);
    if (picking && !ui_get_row(ui,id,cursor,&choices,ops) && choices.item.options) {
        n = choices.item.option_count;
        cursor = ui->option_cursor;
        title = choices.item.name_u16;
    } else picking = 0;
    ui_header(ui,c,title,ui_header_action(ui,id,ops),cursor == n);
    u32 start = cursor < 6 ? 0 : cursor-5;
    if (n <= 6) start = 0;
    else if (start > n-6) start = n-6;
    u32 visible = n < 6 ? n : 6;
    int rows = visible < 3 ? 3 : (int)visible;
    int wide = 0;
    int top = 64;
    for (u32 k = 0; k < visible; ++k) {
        u32 i = start+k;
        struct ui_row row;
        int have_row = !picking && !ui_get_row(ui,id,i,&row,ops);
        /* A leading wide track has a 187 px row. Extra rows share the
         * remaining space. On long lists use compact tracks throughout. */
        if (have_row && !i && n <= 5) wide = row.segment == S5M2_OSD_WIDE;
        int end = wide ? 251 + 389*(int)k/(rows-1) : 64 + 576*((int)k+1)/rows;
        int h = end-top, cy = top+h/2;
        int focus = ui->focus_pane == S5M2_UI_FOCUS_LIST && cursor == i;
        if (picking) {
            if (focus) {
                ui_vg_fill_rrect(ui,233,top+6,710,h-12,16,c->focus);
                ui_vg_fill_rrect(ui,233,cy-h*22/100,4,h*44/100,2,c->active);
            }
            int current = i == choices.item.current_option;
            ui_draw_cell_text(ui,249,865,cy,31,choices.item.options[i],current ? c->ink : c->muted,0);
            if (current) ui_icon(ui,S5M2_ICON_CHECK,907,cy,34,c->active,c->panel);
        } else if (have_row) ui_draw_row(ui,c,&row,top,h,focus,wide && !i);
        if (k+1 < visible) ui_vg_fill_rect(ui,249,end-1,678,1,c->line);
        top = end;
    }
    if (n > 6) {
        int h = 552*6/(int)n;
        ui_vg_fill_rrect(ui,949,76,5,552,2,c->line);
        ui_vg_fill_rrect(ui,949,76+(552-h)*(int)start/(int)(n-6),5,h,2,c->symbol);
    }
    if (ui->diag_active) {
        u16 buf[96];
        u32 pos = 0;
        ui_vg_fill_rrect(ui,20,560,920,68,12,c->ink);
        ui_draw_cell_text(ui,36,920,580,23,ui->diag_title,c->panel,0);
        ui_u16_append_ascii(buf,&pos,96,"VA=");
        ui_u16_append_hex(buf,&pos,96,ui->diag_va,9);
        ui_u16_append_ascii(buf,&pos,96,"  EXP=");
        ui_u16_append_hex(buf,&pos,96,ui->diag_expect,8);
        ui_u16_append_ascii(buf,&pos,96,"  ACT=");
        ui_u16_append_hex(buf,&pos,96,ui->diag_actual,8);
        ui_draw_cell_text(ui,36,920,609,20,buf,c->panel,0);
    }
    ui_draw_dialog(ui,c,ops);
}
#endif
