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

static inline __attribute__((noinline)) const u16 *ui_mod_display_name(const char *raw_name, int zh,
                                             u16 *scratch, u32 cap)
{
    u32 i, slen;
    if (ui_mod_stem_eq(raw_name, "ps_mgr"))
        return zh ? u"照片格调服务" : u"Photo Style Mgr";
    if (ui_mod_stem_eq(raw_name, "lite60"))
        return u"MP4 Lite 4K60";
    if (ui_mod_stem_eq(raw_name, "cinea2"))
        return u"CineLike A2";
    if (ui_mod_stem_eq(raw_name, "logc3"))
        return u"ARRI LogC3";
    if (ui_mod_stem_eq(raw_name, "ispclean"))
        return u"ISP Clean";
    if (ui_mod_stem_eq(raw_name, "flshfst"))
        return u"Flash Fast";
    if (ui_mod_stem_eq(raw_name, "shutter"))
        return u"Shutter Sound";
    slen = ui_mod_stem_len(raw_name);
    if (!scratch || cap == 0u)
        return u"Mod";
    for (i = 0u; i < slen && i + 1u < cap; i++)
        scratch[i] = (u16)(u8)raw_name[i];
    scratch[i] = 0u;
    return (i > 0u) ? scratch : u"Mod";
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

enum ui_screen {
    UI_QUALITY, UI_SHOOT, UI_DISPLAY, UI_EXTENSIONS, UI_BASIC, UI_ADVANCED,
    UI_FLASH, UI_MODULES, UI_GUARD, UI_STATUS, UI_PLUGIN
};
enum ui_icon {
    IC_NONE, IC_IRIS, IC_CAMERA, IC_DISPLAY, IC_GRID, IC_ADJUST, IC_BASIC,
    IC_CHIP, IC_SHIELD, IC_FLASH, IC_SOUND, IC_TIMER, IC_SPEED, IC_LINK,
    IC_BURST, IC_THEME, IC_CARD, IC_PULSE, IC_RESET, IC_POWER, IC_LOCK,
    IC_COLOR, IC_VIDEO, IC_BACK, IC_RIGHT, IC_DOWN, IC_CHECK, IC_BRAND
};
enum ui_dialog { DLG_NONE, DLG_QUALITY, DLG_FLASH, DLG_RESET, DLG_RESTART };
enum ui_notice { MSG_NONE, MSG_RESET, MSG_ERROR };
enum ui_action { ROW_READ, ROW_PLUGIN, ROW_GO, ROW_MODULE, ROW_THEME, ROW_RESET };

struct ui_row {
    struct s5m2_osd_item_view item;
    const u16 *note;
    struct s5m2_osd_page_desc *page;
    u32 index, action, icon, segment, disabled, meter;
    u16 text[32];
};

/* Freestanding builds cannot lower this large aggregate to libc memset. */
static inline void ui_clear_row(struct ui_row *r)
{
    volatile u8 *dst = (volatile u8 *)r;
    for (u32 i = 0; i < sizeof(*r); ++i) dst[i] = 0;
}

static inline void ui_remove_routes(struct s5m2_ui_state *ui, u32 slot)
{
    for (u32 i = 0; i < S5M2_OSD_TARGET_COUNT; ++i)
        if (ui->routes[i].page_plus_one == slot + 1)
            ui->routes[i].page_plus_one = 0;
}

/* Validate the whole registration before replacing any prior bindings. */
static inline int ui_place_rows(struct s5m2_ui_state *ui, u32 owner,
                                const struct s5m2_osd_placement *items, u32 count)
{
    static const u8 lengths[] = {1, 5, 5, 1, 5, 1, 1, 1};
    u32 slot, seen = 0;
    if (!ui || !items || !count || count > S5M2_OSD_TARGET_COUNT) return -1;
    for (slot = 0; slot < S5M2_OSD_MAX_PAGES; ++slot)
        if (ui->pages[slot].active && ui->pages[slot].owner_slot == owner) break;
    if (slot == S5M2_OSD_MAX_PAGES) return -1;
    u32 rows = ui->pages[slot].desc.get_count();
    for (u32 i = 0; i < count; ++i) {
        u32 t = items[i].target;
        if (t >= S5M2_OSD_TARGET_COUNT || (seen & (1u << t)) ||
            items[i].count != lengths[t] || items[i].first + items[i].count > rows)
            return -2;
        if (ui->routes[t].page_plus_one && ui->routes[t].page_plus_one != slot + 1)
            return -3;
        seen |= 1u << t;
    }
    ui_remove_routes(ui, slot);
    for (u32 i = 0; i < count; ++i) {
        u32 t = items[i].target;
        ui->routes[t].first = items[i].first;
        ui->routes[t].count = items[i].count;
        ui->routes[t].page_plus_one = (u8)(slot + 1);
    }
    return 0;
}

static inline struct s5m2_osd_page_desc *ui_binding(struct s5m2_ui_state *ui, u32 target)
{
    u32 p = ui->routes[target].page_plus_one;
    return p && p <= S5M2_OSD_MAX_PAGES && ui->pages[p-1].active
        ? &ui->pages[p-1].desc : 0;
}

/* v8/v9 pages and third-party controls remain accessible under Extensions. */
static inline int ui_generic_page(struct s5m2_ui_state *ui, u32 slot)
{
    if (!ui->pages[slot].active) return 0;
    for (u32 t = 0; t < S5M2_OSD_TARGET_COUNT; ++t)
        if (ui->routes[t].page_plus_one == slot+1) return 0;
    return 1;
}

static inline u32 ui_screen_id(const struct s5m2_ui_state *ui)
{
    return ui->subpage ? ui->subpage : ui->active_tab;
}

static inline const u16 *ui_title(struct s5m2_ui_state *ui, u32 id)
{
    static const u16 *const titles[][2] = {
        {u"ISP Clean",u"ISP Clean"}, {u"Shooting",u"拍摄增强"},
        {u"Display aids",u"显示辅助"}, {u"Extensions",u"扩展管理"},
        {u"Basic processing",u"基础处理"}, {u"Advanced processing",u"进阶处理"},
        {u"Flash Fast",u"闪光提速"}, {u"SD plugins",u"SD 插件管理"},
        {u"Guarded settings",u"受保护设置"}, {u"Runtime & diagnostics",u"运行状态与诊断"}
    };
    if (id < UI_PLUGIN) return titles[id][ui_is_zh_font()];
    if (id < UI_PLUGIN + S5M2_OSD_MAX_PAGES && ui->pages[id-UI_PLUGIN].active)
        return ui->pages[id-UI_PLUGIN].desc.tab_title;
    return u"Lumen";
}

static inline int ui_manageable(const struct s5m2_core_plugin_record *r)
{
    return !(r->reserved[0] & S5M2_PLG_REC_CORE) && !ui_is_protected_mod_name(r->name);
}

static inline int ui_desired(const struct s5m2_core_plugin_record *r)
{
    return !(r->reserved[0] & S5M2_PLG_REC_DESIRED_OFF);
}

struct ui_modules { u32 count, running, pending, flash_pending, failed; u8 order[S5M2_CORE_MAX_PLUGINS]; };

static inline u32 ui_mod_rank(const char *name)
{
    static const char *const names[] = {"cinea2","logc3","lite60","ispclean","flshfst","shutter"};
    for (u32 i = 0; i < 6; ++i)
        if (ui_mod_stem_eq(name, names[i])) return i;
    return 6;
}

static inline void ui_modules_get(const struct s5m2_core_ledger *lg, struct ui_modules *m)
{
    m->count = m->running = m->pending = m->flash_pending = m->failed = 0;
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
        if (rank == 4) m->flash_pending = ui_desired(rec) && rec->status == S5M2_PLG_DISABLED;
    }
}

static inline u32 ui_row_count(struct s5m2_ui_state *ui, u32 id,
                               const struct s5m2_ui_mgr_ops *ops)
{
    switch (id) {
    case UI_QUALITY: return ui_binding(ui, S5M2_OSD_PRESET) ? 4 : 2;
    case UI_SHOOT: return (ui_binding(ui,S5M2_OSD_SOUND) && ui_binding(ui,S5M2_OSD_FLASH)
                           && ui_binding(ui,S5M2_OSD_LIMIT)) ? 3 : 4;
    case UI_DISPLAY: return ui_binding(ui,S5M2_OSD_BURST) ? 2 : 3;
    case UI_EXTENSIONS: {
        u32 n = 4;
        for (u32 i = 0; i < S5M2_OSD_MAX_PAGES; ++i) n += ui_generic_page(ui,i);
        return n;
    }
    case UI_BASIC: case UI_ADVANCED: case UI_FLASH: return 5;
    case UI_GUARD: return 4;
    case UI_STATUS: return 5;
    case UI_MODULES: {
        struct ui_modules m;
        ui_modules_get(ui_get_ledger_ro(ops), &m);
        return m.count ? m.count : 1;
    }
    default:
        if (id >= UI_PLUGIN && id < UI_PLUGIN+S5M2_OSD_MAX_PAGES && ui_generic_page(ui,id-UI_PLUGIN))
            return ui->pages[id-UI_PLUGIN].desc.get_count();
        return 0;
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

static inline int ui_source(struct s5m2_ui_state *ui, struct ui_row *r, u32 t, u32 offset)
{
    if (offset >= ui->routes[t].count) return -1;
    return ui_fetch(r, ui_binding(ui,t), ui->routes[t].first + offset);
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
    if (id == UI_QUALITY && ui_binding(ui,S5M2_OSD_PRESET)) {
        if (!i || i == 3) {
            if (ui_source(ui,r,i ? S5M2_OSD_KEEP : S5M2_OSD_PRESET,0)) return -1;
            r->icon = i ? IC_SHIELD : IC_ADJUST;
            r->segment = !i;
            return 0;
        }
        u32 t = i == 1 ? S5M2_OSD_BASIC : S5M2_OSD_ADVANCED;
        ui_link(r,ui,i == 1 ? UI_BASIC : UI_ADVANCED,i == 1 ? IC_BASIC : IC_CHIP);
        u32 count = 0;
        for (u32 k = 0; k < 5; ++k) {
            struct ui_row child;
            ui_clear_row(&child);
            if (ui_source(ui,&child,t,k)) return -1;
            if (child.item.is_on) { r->meter |= 1u << k; ++count; }
        }
        v->val_u16 = ui_ratio(r,count,5);
        return 0;
    }
    if (id == UI_BASIC || id == UI_ADVANCED)
        return ui_source(ui,r,id == UI_BASIC ? S5M2_OSD_BASIC : S5M2_OSD_ADVANCED,i);
    if (id == UI_FLASH) {
        static const u8 icons[] = {IC_FLASH, IC_TIMER, IC_SPEED, IC_LINK, IC_DISPLAY};
        r->icon = icons[i];
        r->segment = i == 1 || i == 3;
        return ui_source(ui,r,S5M2_OSD_FLASH,i);
    }
    if (id == UI_QUALITY && !i) {
        r->icon = IC_POWER;
        v->name_u16 = u"ISP Clean";
        v->val_u16 = zh ? u"未启用" : u"Disabled";
        return 0;
    }
    if (id == UI_SHOOT && i < 3) {
        static const u8 targets[] = {S5M2_OSD_FLASH, S5M2_OSD_SOUND, S5M2_OSD_LIMIT};
        static const u8 icons[] = {IC_FLASH,IC_SOUND,IC_TIMER};
        static const u16 *const labels[][2] = {
            {u"Flash Fast",u"闪光提速"}, {u"Shutter sound",u"自定义快门声"},
            {u"Remove 6K time limit",u"解除 6K 录制时限"}
        };
        r->icon = icons[i];
        if (ui_source(ui,r,targets[i],0)) {
            r->disabled = 1;
            v->val_u16 = zh ? u"未启用" : u"Disabled";
        } else if (!i) {
            ui_link(r,ui,UI_FLASH,IC_FLASH);
            v->val_kind = S5M2_OSD_VAL_INFO;
        } else if (i == 2) r->note = u"5.9K / 6K  25p, 30p";
        v->name_u16 = labels[i][zh];
        return 0;
    }
    if (id == UI_DISPLAY && i == 1) {
        static const u16 *const opts[][2] = {{u"Light",u"Dark"},{u"亮色",u"深色"}};
        r->icon = IC_THEME;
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
    if (id == UI_DISPLAY && !i) {
        r->icon = IC_BURST;
        if (ui_source(ui,r,S5M2_OSD_BURST,0)) {
            v->val_kind = S5M2_OSD_VAL_TOGGLE;
            r->disabled = 1;
            r->note = m.flash_pending
                ? (zh ? u"重启后启用 Flash Fast" : u"Restart to enable Flash Fast")
                : (zh ? u"需启用 Flash Fast" : u"Requires Flash Fast");
        } else r->note = zh ? u"平均帧率与最近两张的间隔" : u"Average fps and last shot interval";
        v->name_u16 = zh ? u"连拍帧率显示" : u"Burst HUD";
        return 0;
    }
    if (id <= UI_DISPLAY || (id == UI_EXTENSIONS && !i)) {
        ui_link(r,ui,UI_MODULES,IC_CARD);
        v->val_u16 = m.pending ? (zh ? u"待重启" : u"Restart pending") : ui_ratio(r,m.running,m.count);
        return 0;
    }
    if (id == UI_EXTENSIONS) {
        if (i == 1) {
            ui_link(r,ui,UI_GUARD,IC_SHIELD);
            v->val_u16 = ui_storage_ok(ui,lg) ? (zh ? u"自动同步" : u"Auto sync")
                                             : (zh ? u"仅本次" : u"Session only");
        } else if (i == 2) ui_link(r,ui,UI_STATUS,IC_PULSE);
        else if (i == 3) {
            r->action = ROW_RESET;
            r->icon = IC_RESET;
            v->name_u16 = zh ? u"重置增强设置" : u"Reset enhancements";
        } else {
            i -= 4;
            for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p)
                if (ui_generic_page(ui,p) && i-- == 0) {
                    ui_link(r,ui,UI_PLUGIN+p,IC_GRID);
                    return 0;
                }
            return -1;
        }
        return 0;
    }
    if (id == UI_MODULES) {
        static const u8 icons[] = {IC_COLOR,IC_COLOR,IC_VIDEO,IC_IRIS,IC_FLASH,IC_SOUND,IC_GRID};
        if (!m.count) {
            v->name_u16 = zh ? u"没有可管理的插件" : u"No configurable plugins";
            return 0;
        }
        r->action = ROW_MODULE;
        r->index = m.order[i];
        const struct s5m2_core_plugin_record *rec = &lg->records[r->index];
        r->icon = icons[ui_mod_rank(rec->name)];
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
        static const u8 icons[] = {IC_SHIELD,IC_CARD,IC_POWER,IC_LOCK};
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
        static const u8 icons[] = {IC_DISPLAY, IC_CHIP, IC_GRID, IC_POWER, IC_CARD};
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

static inline u32 ui_header_action(struct s5m2_ui_state *ui, u32 id,
                                   const struct s5m2_ui_mgr_ops *ops)
{
    if (id == UI_QUALITY && ui_binding(ui,S5M2_OSD_PRESET)) return DLG_QUALITY;
    if (id == UI_FLASH) return DLG_FLASH;
    if (id == UI_MODULES) {
        struct ui_modules m;
        ui_modules_get(ui_get_ledger_ro(ops), &m);
        if (m.pending) return DLG_RESTART;
    }
    return DLG_NONE;
}

#endif
