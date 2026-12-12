/* Lumen menu model shared by the input task and OpenVG. The renderer is
 * read-only. Never resolve a plugin by its translated title or LIST order. */
#ifndef S5M2_UI_MENU_H
#define S5M2_UI_MENU_H

struct s5m2_ui_mgr_ops {
    int  (*kv_set_u32_ns)(const char *ns, const char *key, u32 val);
    int  (*kv_flush)(void);
    int  (*gset_sync)(const char *ns);
    int  (*is_slot_osd)(u8 slot);
    int  (*find_mymenu_slot)(void);
    void (*request_redraw)(void);
    const struct s5m2_core_ledger *(*get_ledger)(void);
    int  (*toggle_mod)(u32 rec_idx);
};

static inline u32 ui_mod_stem_len(const char *raw)
{
    u32 n = 0u;
    if (!raw)
        return 0u;
    while (n < 16u && raw[n] != '\0')
        n++;
    if (n > 4u && raw[n - 4u] == '.' &&
        (raw[n - 3u] == 'l' || raw[n - 3u] == 'L') &&
        (raw[n - 2u] == 'm' || raw[n - 2u] == 'M') &&
        (raw[n - 1u] == 'd' || raw[n - 1u] == 'D')) {
        return n - 4u;
    }
    if (n > 5u && raw[n - 5u] == '.' &&
        (raw[n - 4u] == 'l' || raw[n - 4u] == 'L') &&
        (raw[n - 3u] == 'm' || raw[n - 3u] == 'M') &&
        (raw[n - 2u] == 'o' || raw[n - 2u] == 'O') &&
        (raw[n - 1u] == 'd' || raw[n - 1u] == 'D')) {
        return n - 5u;
    }
    return n;
}

static inline __attribute__((noinline)) int ui_mod_stem_eq(const char *raw, const char *stem_lower)
{
    u32 i = 0u, slen = ui_mod_stem_len(raw);
    if (!stem_lower || slen == 0u)
        return 0;
    while (i < slen && stem_lower[i] != '\0') {
        char c = raw[i];
        if (c >= 'A' && c <= 'Z')
            c = (char)(c + 32);
        if (c != stem_lower[i])
            return 0;
        i++;
    }
    return (i == slen && stem_lower[i] == '\0') ? 1 : 0;
}

static inline __attribute__((noinline)) int ui_is_protected_mod_name(const char *raw_name)
{
    return (ui_mod_stem_eq(raw_name, "lumen") ||
            ui_mod_stem_eq(raw_name, "s5m2dk") ||
            ui_mod_stem_eq(raw_name, "ps_mgr"))
               ? 1
               : 0;
}

static inline const struct s5m2_core_ledger *ui_get_ledger_ro(const struct s5m2_ui_mgr_ops *ops)
{
    if (ops && ops->get_ledger)
        return ops->get_ledger();
#if defined(S5M2_UI_HOST_TEST) || !defined(__aarch64__) || defined(__APPLE__)
    return 0;
#else
    return (const struct s5m2_core_ledger *)S5M2_LEDGER_VA;
#endif
}

static inline u32 ui_mods_listed_count(const struct s5m2_core_ledger *lg)
{
    u32 cnt;
    if (!lg || lg->magic != S5M2_LEDGER_MAGIC)
        return 0u;
    cnt = lg->listed_count;
    if (cnt > S5M2_CORE_MAX_PLUGINS)
        cnt = S5M2_CORE_MAX_PLUGINS;
    return cnt;
}

#include "s5m2_ui_mount.h"

static inline __attribute__((noinline)) const u16 *ui_mod_display_name(const char *raw_name, int zh,
                                             u16 *scratch, u32 cap)
{
    u32 i, slen;
    if (ui_mod_stem_eq(raw_name, "ps_mgr"))
        return zh ? u"照片格调服务" : u"Photo Style Mgr";
    u32 rank = ui_mod_rank(raw_name);
    if (rank < UI_COUNT(ui_module_labels)) return ui_module_labels[rank].name;
    slen = ui_mod_stem_len(raw_name);
    if (!scratch || cap == 0u)
        return u"Mod";
    for (i = 0u; i < slen && i + 1u < cap; i++)
        scratch[i] = (u16)(u8)raw_name[i];
    scratch[i] = 0u;
    return (i > 0u) ? scratch : u"Mod";
}

enum ui_screen {
    UI_QUALITY = S5M2_OSD_QUALITY, UI_SHOOT = S5M2_OSD_SHOOT,
    UI_DISPLAY = S5M2_OSD_DISPLAY, UI_EXTENSIONS = S5M2_OSD_EXTENSIONS,
    UI_MODULES, UI_GUARD, UI_STATUS, UI_PLUGIN,
    UI_MOUNT = UI_PLUGIN + S5M2_OSD_MAX_PAGES
};
enum ui_dialog { DLG_NONE, DLG_CATEGORY, DLG_SUBPAGE, DLG_RESET, DLG_RESTART };
enum ui_notice { MSG_NONE, MSG_RESET, MSG_ERROR };
enum ui_action { ROW_READ, ROW_PLUGIN, ROW_GO, ROW_MODULE, ROW_THEME, ROW_RESET };

struct ui_row {
    struct s5m2_osd_item_view item;
    const u16 *note;
    struct s5m2_osd_page_desc *page;
    u32 index, action, icon, segment, disabled, meter, meter_count;
    u16 text[32];
};

/* Freestanding builds cannot lower this large aggregate to libc memset. */
static inline void ui_clear_row(struct ui_row *r)
{
    volatile u8 *dst = (volatile u8 *)r;
    for (u32 i = 0; i < sizeof(*r); ++i) dst[i] = 0;
}

/* Mounted subpages use the sorted index. Legacy pages have their own
 * disjoint range, so an inline group can never be opened as a page. */
static inline const struct s5m2_osd_mount *ui_subpage(const struct s5m2_ui_state *ui, u32 id)
{
    if (id < UI_MOUNT || id-UI_MOUNT >= ui->tree_count) return 0;
    struct s5m2_ui_ref ref = ui->tree[id-UI_MOUNT];
    const struct s5m2_osd_mount *m = ui_spec(ui,ref);
    return ref.slot != UI_OFFLINE && m && m->kind == S5M2_OSD_SUBPAGE ? m : 0;
}

static inline u32 ui_screen_id(const struct s5m2_ui_state *ui)
{
    return ui->subpage ? ui->subpage : ui->active_tab;
}

static inline const u16 *ui_title(struct s5m2_ui_state *ui, u32 id)
{
    static const u16 *const titles[][2] = {
        {u"Image quality",u"画质"}, {u"Shooting",u"拍摄增强"},
        {u"Display aids",u"显示辅助"}, {u"Extensions",u"扩展管理"},
        {u"SD plugins",u"SD 插件管理"}, {u"Guarded settings",u"受保护设置"},
        {u"Runtime & diagnostics",u"运行状态与诊断"}
    };
    if (id < S5M2_OSD_CATEGORY_COUNT) {
        for (u32 i = 0; i < ui->tree_count; ++i) {
            struct s5m2_ui_ref ref = ui->tree[i];
            const struct s5m2_osd_mount *m = ui_spec(ui,ref);
            if (!m || m->category != id || !(m->flags & S5M2_OSD_HEADING)) continue;
            const u16 *heading = ref.slot == UI_OFFLINE ? ui_local(m->title)
                                                       : ui->pages[ref.slot].desc.tab_title;
            if (heading) return heading;
        }
    }
    if (id < UI_PLUGIN) return ui_local(titles[id]);
    if (id < UI_MOUNT && ui_generic_page(ui,id-UI_PLUGIN)) {
        const u16 *title = ui->pages[id-UI_PLUGIN].desc.tab_title;
        return title ? title : u"Plugin";
    }
    const struct s5m2_osd_mount *m = ui_subpage(ui,id);
    return m ? ui_local(m->title) : u"Lumen";
}

static inline int ui_manageable(const struct s5m2_core_plugin_record *r)
{
    return !(r->reserved[0] & S5M2_PLG_REC_CORE) && !ui_is_protected_mod_name(r->name);
}

static inline int ui_desired(const struct s5m2_core_plugin_record *r)
{
    return !(r->reserved[0] & S5M2_PLG_REC_DESIRED_OFF);
}

struct ui_modules { u32 count, running, pending, failed; u8 order[S5M2_CORE_MAX_PLUGINS]; };

static inline void ui_modules_get(const struct s5m2_core_ledger *lg, struct ui_modules *m)
{
    m->count = m->running = m->pending = m->failed = 0;
    for (u32 i = 0; i < ui_mods_listed_count(lg); ++i) {
        const struct s5m2_core_plugin_record *rec = &lg->records[i];
        if (!ui_manageable(rec)) continue;
        u32 rank = ui_mod_rank(rec->name), j = m->count++;
        while (j && ui_mod_rank(lg->records[m->order[j-1]].name) > rank) {
            m->order[j] = m->order[j-1];
            --j;
        }
        m->order[j] = (u8)i;
        m->running += rec->status == S5M2_PLG_OK;
        m->failed += rec->status != S5M2_PLG_OK && rec->status != S5M2_PLG_DISABLED;
        /* A failed init is not a pending enable. */
        m->pending += ui_desired(rec) != (rec->status != S5M2_PLG_DISABLED);
    }
}

/* The four Core actions stay first in Extensions. Theme and the shortcut
 * to plugin management follow the mounted rows in the other categories. */
static inline u32 ui_span(const struct s5m2_osd_mount *m)
{
    return m->kind == S5M2_OSD_INLINE && m->count ? m->count : 1;
}

static inline u32 ui_row_count(struct s5m2_ui_state *ui, u32 id,
                               const struct s5m2_ui_mgr_ops *ops)
{
    if (id < S5M2_OSD_CATEGORY_COUNT) {
        u32 n = 0, missing = 0;
        for (u32 j = 0; j < ui->tree_count; ++j) {
            const struct s5m2_osd_mount *m = ui_spec(ui,ui->tree[j]);
            if (!m || m->category != id) continue;
            n += ui_span(m);
            if (ui->tree[j].slot == UI_OFFLINE || !ui_available(m,ui_get_ledger_ro(ops))) missing = 1;
        }
        if (id != UI_EXTENSIONS) return n + (id == UI_DISPLAY) + (missing || !n);
        for (u32 i = 0; i < S5M2_OSD_MAX_PAGES; ++i) n += ui_generic_page(ui,i);
        return n + 4;
    }
    switch (id) {
    case UI_GUARD: return 4;
    case UI_STATUS: return 5;
    case UI_MODULES: {
        struct ui_modules m;
        ui_modules_get(ui_get_ledger_ro(ops), &m);
        return m.count ? m.count : 1;
    }
    default:
        if (id >= UI_PLUGIN && id < UI_MOUNT && ui_generic_page(ui,id-UI_PLUGIN))
            return ui->pages[id-UI_PLUGIN].desc.get_count();
        const struct s5m2_osd_mount *m = ui_subpage(ui,id);
        return m && ui_available(m,ui_get_ledger_ro(ops)) ? m->count : 0;
    }
}

static inline const u16 *ui_ratio(struct ui_row *r, u32 n, u32 total)
{
    u32 pos = 0;
    ui_u16_append_u32(r->text,&pos,32,n);
    ui_u16_append_ascii(r->text,&pos,32," / ");
    ui_u16_append_u32(r->text,&pos,32,total);
    return r->text;
}

static inline void ui_link(struct ui_row *r, struct s5m2_ui_state *ui, u32 id, u32 icon)
{
    r->action = ROW_GO;
    r->index = id;
    r->icon = icon;
    r->item.name_u16 = ui_title(ui,id);
}

static inline int ui_fetch(struct ui_row *r, struct s5m2_osd_page_desc *page, u32 idx)
{
    if (!page || idx >= page->get_count() || page->get_item(idx,&r->item)) return -1;
    r->page = page;
    r->index = idx;
    if (r->item.val_kind != S5M2_OSD_VAL_INFO && page->on_action)
        r->action = ROW_PLUGIN;
    return 0;
}

static inline int ui_child(struct s5m2_ui_state *ui, struct ui_row *r, u32 slot,
                           const struct s5m2_osd_mount *m, u32 offset)
{
    if (slot >= S5M2_OSD_MAX_PAGES || !ui->pages[slot].active || offset >= m->count ||
        ui_fetch(r,&ui->pages[slot].desc,m->first+offset)) return -1;
    if (m->kind == S5M2_OSD_INLINE) {
        r->icon = m->icon;
        r->segment = m->layout;
        if (m->title[0]) r->item.name_u16 = ui_local(m->title);
        r->note = ui_local(m->note);
    }
    if (m->styles) {
        r->icon = m->styles[offset].icon;
        r->segment = m->styles[offset].layout;
    }
    /* Large/dynamic candidate sets always retain the ordinary list. */
    if (r->item.val_kind != S5M2_OSD_VAL_PRESET || !r->item.options ||
        !r->item.option_count || r->item.option_count > 3) r->segment = 0;
    return 0;
}

static inline void ui_unavailable(struct ui_row *r, const struct s5m2_osd_mount *m,
                                  const struct s5m2_core_ledger *lg)
{
    int zh = ui_is_zh_font();
    r->icon = m->icon;
    r->disabled = !(m->flags & S5M2_OSD_HEADING);
    r->item.name_u16 = ui_local(m->title);
    if (!r->item.name_u16) r->item.name_u16 = u"Plugin";
    if (m->disabled_kind != S5M2_OSD_VAL_TOGGLE) {
        r->item.val_u16 = zh ? u"未启用" : u"Disabled";
        return;
    }
    const struct s5m2_core_plugin_record *rec = ui_find_module(lg,m->requires_plugin);
    int pending = rec && rec->status == S5M2_PLG_DISABLED && ui_desired(rec);
    u32 pos = 0;
    u16 name[17];
    r->item.val_kind = S5M2_OSD_VAL_TOGGLE;
    ui_u16_append(r->text,&pos,32,pending ? (zh ? u"重启后启用 " : u"Restart to enable ")
                                            : (zh ? u"需启用 " : u"Requires "));
    ui_u16_append(r->text,&pos,32,ui_mod_display_name(m->requires_plugin,zh,name,17));
    r->note = r->text;
}

static inline int ui_contribution(struct s5m2_ui_state *ui, struct ui_row *r,
                                  const struct s5m2_core_ledger *lg, u32 j, u32 offset)
{
    struct s5m2_ui_ref ref = ui->tree[j];
    const struct s5m2_osd_mount *m = ui_spec(ui,ref);
    if (!m) return -1;
    if (ref.slot == UI_OFFLINE || !ui_available(m,lg)) {
        ui_unavailable(r,m,lg);
        return 0;
    }
    if (m->kind == S5M2_OSD_INLINE) return ui_child(ui,r,ref.slot,m,offset);
    ui_link(r,ui,UI_MOUNT+j,m->icon);
    r->note = ui_local(m->note);
    if (m->summary == S5M2_OSD_SUMMARY_NONE) return 0;
    u32 active = 0;
    for (u32 k = 0; k < m->count; ++k) {
        struct ui_row child;
        ui_clear_row(&child);
        if (ui_child(ui,&child,ref.slot,m,k)) return -1;
        if (m->summary == S5M2_OSD_SUMMARY_VALUE) {
            r->item.val_u16 = child.item.val_u16;
            return 0;
        }
        if (child.item.is_on) {
            if (k < 5) r->meter |= 1u << k;
            ++active;
        }
    }
    if (m->count <= 5) r->meter_count = m->count;
    r->item.val_u16 = ui_ratio(r,active,m->count);
    return 0;
}

static inline int ui_storage_ok(const struct s5m2_ui_state *ui, const struct s5m2_core_ledger *lg)
{
    return !ui->kv_error && lg && lg->magic == S5M2_LEDGER_MAGIC && lg->kv_active_slot;
}

/* Always zero the view, including the ABI v9 tail, before calling a provider. */
static int ui_get_row(struct s5m2_ui_state *ui, u32 id, u32 i, struct ui_row *r,
                      const struct s5m2_ui_mgr_ops *ops)
{
    const struct s5m2_core_ledger *lg = ui_get_ledger_ro(ops);
    ui_clear_row(r);
    struct s5m2_osd_item_view *v = &r->item;
    struct ui_modules m;
    int zh = ui_is_zh_font();
    if (i >= ui_row_count(ui,id,ops)) return -1;
    if (id >= UI_MOUNT) {
        const struct s5m2_osd_mount *mount = ui_subpage(ui,id);
        if (!mount) return -1;
        return ui_child(ui,r,ui->tree[id-UI_MOUNT].slot,mount,i);
    }
    if (id < S5M2_OSD_CATEGORY_COUNT && (id != UI_EXTENSIONS || i >= 4)) {
        if (id == UI_EXTENSIONS) i -= 4;
        for (u32 j = 0; j < ui->tree_count; ++j) {
            const struct s5m2_osd_mount *mount = ui_spec(ui,ui->tree[j]);
            if (!mount || mount->category != id) continue;
            if (i < ui_span(mount)) return ui_contribution(ui,r,lg,j,i);
            i -= ui_span(mount);
        }
        if (id == UI_EXTENSIONS) {
            for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p)
                if (ui_generic_page(ui,p) && i-- == 0) {
                    ui_link(r,ui,UI_PLUGIN+p,S5M2_ICON_GRID);
                    return 0;
                }
            return -1;
        }
    }
    if (id == UI_DISPLAY && !i) {
        static const u16 *const opts[][2] = {{u"Light",u"Dark"},{u"亮色",u"深色"}};
        r->icon = S5M2_ICON_THEME;
        r->action = ROW_THEME;
        r->segment = 1;
        v->name_u16 = zh ? u"菜单主题" : u"Menu theme";
        v->val_kind = S5M2_OSD_VAL_PRESET;
        v->options = opts[zh];
        v->option_count = 2;
        v->current_option = ui->dark;
        return 0;
    }
    ui_modules_get(lg,&m);
    if (id <= UI_DISPLAY || (id == UI_EXTENSIONS && !i)) {
        ui_link(r,ui,UI_MODULES,S5M2_ICON_CARD);
        v->val_u16 = m.pending ? (zh ? u"待重启" : u"Restart pending") : ui_ratio(r,m.running,m.count);
        return 0;
    }
    if (id == UI_EXTENSIONS) {
        if (i == 1) {
            ui_link(r,ui,UI_GUARD,S5M2_ICON_SHIELD);
            v->val_u16 = ui_storage_ok(ui,lg) ? (zh ? u"自动同步" : u"Auto sync")
                                             : (zh ? u"仅本次" : u"Session only");
        } else if (i == 2) ui_link(r,ui,UI_STATUS,S5M2_ICON_PULSE);
        else if (i == 3) {
            r->action = ROW_RESET;
            r->icon = S5M2_ICON_RESET;
            v->name_u16 = zh ? u"重置增强设置" : u"Reset enhancements";
        }
        return 0;
    }
    if (id == UI_MODULES) {
        if (!m.count) {
            v->name_u16 = zh ? u"没有可管理的插件" : u"No configurable plugins";
            return 0;
        }
        r->action = ROW_MODULE;
        r->index = m.order[i];
        const struct s5m2_core_plugin_record *rec = &lg->records[r->index];
        u32 rank = ui_mod_rank(rec->name);
        r->icon = rank < UI_COUNT(ui_module_labels) ? ui_module_labels[rank].icon : S5M2_ICON_GRID;
        v->name_u16 = ui_mod_display_name(rec->name,zh,r->text,32);
        v->val_kind = S5M2_OSD_VAL_TOGGLE;
        v->is_on = ui_desired(rec);
        if (rec->status != S5M2_PLG_DISABLED && rec->status != S5M2_PLG_OK && v->is_on) {
            v->val_u16 = zh ? u"加载失败" : u"Load failed";
            v->is_warn = 1;
        } else if (v->is_on != (rec->status != S5M2_PLG_DISABLED))
            v->val_u16 = v->is_on ? (zh ? u"重启启用" : u"Enable on restart")
                                  : (zh ? u"重启关闭" : u"Disable on restart");
        return 0;
    }
    if (id == UI_GUARD) {
        static const u8 icons[] = {S5M2_ICON_SHIELD,S5M2_ICON_CARD,S5M2_ICON_POWER,S5M2_ICON_LOCK};
        static const u16 *const labels[][2] = {
            {u"Sync",u"设置同步"},{u"With card",u"带卡开机"},
            {u"Before power off",u"关机前"},{u"Cardless changes",u"无卡改选"}
        };
        static const u16 *const values[][2] = {
            {u"Auto sync",u"自动同步"},{u"Restore selections",u"恢复选择"},
            {u"Restore stock values",u"回退原厂值"},{u"Keep new selection",u"保留新选择"}
        };
        r->icon = icons[i];
        v->name_u16 = labels[i][zh];
        v->val_u16 = !i && !ui_storage_ok(ui,lg) ? (zh ? u"仅本次" : u"Session only") : values[i][zh];
        return 0;
    }
    if (id == UI_STATUS) {
        static const u8 icons[] = {S5M2_ICON_DISPLAY, S5M2_ICON_CHIP, S5M2_ICON_GRID, S5M2_ICON_POWER, S5M2_ICON_CARD};
        static const u16 *const labels[][2] = {
            {u"Runtime",u"运行环境"},{u"Core interface",u"核心接口"},
            {u"Running plugins",u"运行中的插件"},{u"Plugin changes",u"插件变更"},
            {u"Settings storage",u"设置存储"}
        };
        r->icon = icons[i];
        v->name_u16 = labels[i][zh];
        switch (i) {
        case 0: v->val_u16 = u"S5M2 / RTOS"; break;
        case 1: {
            u32 pos = 0;
            ui_u16_append_ascii(r->text,&pos,32,"ABI v");
            ui_u16_append_u32(r->text,&pos,32,S5M2_CORE_API_VER);
            v->val_u16 = r->text;
            break;
        }
        case 2: v->val_u16 = ui_ratio(r,m.running,m.count); break;
        case 3: v->val_u16 = m.pending ? (zh ? u"待重启" : u"Restart pending")
                : m.failed ? (zh ? u"加载失败" : u"Load failed") : (zh ? u"已应用" : u"Applied"); break;
        case 4: v->val_u16 = !ui_storage_ok(ui,lg) ? (zh ? u"仅本次" : u"Session only")
                : lg->kv_active_slot == 1 ? u"SD KV / A" : u"SD KV / B"; break;
        }
        return 0;
    }
    return ui_fetch(r,&ui->pages[id-UI_PLUGIN].desc,i);
}

static inline const struct s5m2_osd_mount *
ui_reset_scope(struct s5m2_ui_state *ui, u32 id, const struct s5m2_ui_mgr_ops *ops,
               struct s5m2_osd_page_desc **page)
{
    for (u32 j = 0; j < ui->tree_count; ++j) {
        struct s5m2_ui_ref ref = ui->tree[j];
        const struct s5m2_osd_mount *m = ui_spec(ui,ref);
        if (ref.slot == UI_OFFLINE || !m || !m->reset ||
            id != (m->kind == S5M2_OSD_INLINE ? m->category : UI_MOUNT+j) ||
            !ui_available(m,ui_get_ledger_ro(ops))) continue;
        if (page) *page = &ui->pages[ref.slot].desc;
        return m;
    }
    return 0;
}

static inline u32 ui_header_action(struct s5m2_ui_state *ui, u32 id,
                                   const struct s5m2_ui_mgr_ops *ops)
{
    if (ui_reset_scope(ui,id,ops,0))
        return id < S5M2_OSD_CATEGORY_COUNT ? DLG_CATEGORY : DLG_SUBPAGE;
    if (id == UI_MODULES) {
        struct ui_modules m;
        ui_modules_get(ui_get_ledger_ro(ops), &m);
        if (m.pending) return DLG_RESTART;
    }
    return DLG_NONE;
}

static inline void ui_reset_navigation(struct s5m2_ui_state *ui)
{
    ui->option_open = ui->option_cursor = ui->dialog = ui->accept = 0;
    ui->subpage = ui->parent_row = ui->notice = ui->scroll_top = 0;
    ui->active_tab = UI_QUALITY;
    ui->focus_pane = S5M2_UI_FOCUS_LIST;
    ui->selected_row = 0;
    u32 n = ui_row_count(ui,UI_QUALITY,0);
    for (u32 i = 0; i < n; ++i) {
        struct ui_row r;
        if (!ui_get_row(ui,UI_QUALITY,i,&r,0) && !r.disabled && r.action != ROW_READ) {
            ui->selected_row = i;
            break;
        }
    }
}

#endif
