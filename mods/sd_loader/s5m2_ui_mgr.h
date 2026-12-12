/* mods/sd_loader/s5m2_ui_mgr.h -- P1.3 OSD Manager, Key Anti-Passthrough & Built-in Tabs.
 *
 * Hooks ProcessKeyEvent (0x11CFDBA00) for thread-safe anti-passthrough key interception
 * (while preserving physical switches +0x30..+0x3F such as Power Switch & Mode Dial),
 * hooks gmw_render_and_swap (0x11EE5B680) to guarantee Display-0 swap when OSD/HUD is
 * active, and provides the built-in "Fn & HUD", "Plugins", and "System" tabs.
 *
 * Pure state-machine logic (ui_process_key_packet / ui_tab_*) is decoupled via ops so
 * Host unit tests compile and verify the exact same C code.
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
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

static inline u32 ui_mod_stem_len(const char *raw)
{
    u32 n = 0u;
    if (!raw)
        return 0u;
    while (raw[n] != '\0' && n < 16u)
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

static inline void ui_builtin_tab_info(struct s5m2_ui_state *ui, u32 tab,
                                       const u16 **out_title, const u16 **out_sub,
                                       u32 *out_badge_cnt)
{
    u32 btab;
    int zh = ui_is_zh_font();
    if (tab < ui->page_count && ui->pages[tab].active) {
        *out_title = ui->pages[tab].desc.tab_title ? ui->pages[tab].desc.tab_title : u"Plugin";
        *out_sub = ui->pages[tab].desc.tab_sub
                       ? ui->pages[tab].desc.tab_sub
                       : (zh ? u"L3 插件页面" : u"L3 Plugin Page");
        *out_badge_cnt = ui->pages[tab].desc.get_active_count
                             ? ui->pages[tab].desc.get_active_count()
                             : 0u;
        return;
    }
    btab = tab - ui->page_count;
    *out_badge_cnt = 0u;
    if (btab == 0u) {
        *out_title = u"Mods";
        *out_sub = zh ? u"插件启用管理" : u"Plugin Manager";
        return;
    }
    *out_title = zh ? u"系统" : u"System";
    *out_sub = zh ? u"重置与诊断" : u"Reset & Diag";
}

static inline u32 ui_tab_get_count(struct s5m2_ui_state *ui, u32 tab)
{
    u32 btab;
    if (tab < ui->page_count && ui->pages[tab].active && ui->pages[tab].desc.get_count)
        return ui->pages[tab].desc.get_count();
    btab = tab - ui->page_count;
    if (btab == 0u)
        return 1u + ui_mods_listed_count(ui_get_ledger_ro(0));
    if (btab == 1u)
        return 3u;
    return 0u;
}

static inline u32 ui_tab_get_count_ops(struct s5m2_ui_state *ui, u32 tab,
                                       const struct s5m2_ui_mgr_ops *ops)
{
    u32 btab;
    if (tab < ui->page_count && ui->pages[tab].active && ui->pages[tab].desc.get_count)
        return ui->pages[tab].desc.get_count();
    btab = tab - ui->page_count;
    if (btab == 0u)
        return 1u + ui_mods_listed_count(ui_get_ledger_ro(ops));
    if (btab == 1u)
        return 3u;
    return 0u;
}

static inline int ui_tab_get_item(struct s5m2_ui_state *ui, u32 tab, u32 idx,
                                  struct s5m2_osd_item_view *out,
                                  u16 *scratch, u32 scratch_cap,
                                  const struct s5m2_ui_mgr_ops *ops)
{
    u32 btab;
    int zh;
    if (tab < ui->page_count && ui->pages[tab].active && ui->pages[tab].desc.get_item)
        return ui->pages[tab].desc.get_item(idx, out);

    btab = tab - ui->page_count;
    zh = ui_is_zh_font();
    scratch[0] = 0u;

    if (btab == 0u) {
        const struct s5m2_core_ledger *lg = ui_get_ledger_ro(ops);
        u32 listed = ui_mods_listed_count(lg);
        if (idx == 0u) {
            out->name_u16 = zh ? u"Lumen 核心框架" : u"Lumen Core";
            out->badge_u16 = u"CORE";
            out->badge_color = S5M2_OSD_BADGE_GREEN;
            out->val_u16 = zh ? u"核心基础" : u"CORE";
            out->val_kind = S5M2_OSD_VAL_INFO;
            out->is_on = 1u;
            out->is_warn = 0u;
            return 0;
        }
        if (idx - 1u >= listed)
            return -1;
        {
            const struct s5m2_core_plugin_record *rec = &lg->records[idx - 1u];
            u8 flags = rec->reserved[0];
            int is_core = ((flags & S5M2_PLG_REC_CORE) != 0u) ||
                          ui_is_protected_mod_name(rec->name);
            out->name_u16 = ui_mod_display_name(rec->name, zh, scratch, scratch_cap);
            if (is_core) {
                out->badge_u16 = u"CORE";
                out->badge_color = S5M2_OSD_BADGE_GREEN;
                out->val_u16 = zh ? u"核心基础" : u"CORE";
                out->val_kind = S5M2_OSD_VAL_INFO;
                out->is_on = 1u;
                out->is_warn = 0u;
                return 0;
            }
            {
                u8 desired_on = ((flags & S5M2_PLG_REC_DESIRED_OFF) == 0u) ? 1u : 0u;
                u8 loaded = (rec->status == S5M2_PLG_OK) ? 1u : 0u;
                out->val_kind = S5M2_OSD_VAL_TOGGLE;
                out->badge_u16 = u"MOD";
                out->is_on = desired_on;
                if (desired_on && loaded) {
                    out->badge_color = S5M2_OSD_BADGE_GREEN;
                    out->val_u16 = zh ? u"开" : u"ON";
                    out->is_warn = 0u;
                } else if (!desired_on && !loaded) {
                    out->badge_color = S5M2_OSD_BADGE_CYAN;
                    out->val_u16 = zh ? u"关" : u"OFF";
                    out->is_warn = 0u;
                } else if (!desired_on && loaded) {
                    out->badge_color = S5M2_OSD_BADGE_AMBER;
                    out->val_u16 = zh ? u"重启关闭" : u"OFF (Reboot)";
                    out->is_warn = 1u;
                } else if (desired_on && rec->status == S5M2_PLG_DISABLED) {
                    out->badge_color = S5M2_OSD_BADGE_AMBER;
                    out->val_u16 = zh ? u"重启启用" : u"ON (Reboot)";
                    out->is_warn = 1u;
                } else {
                    out->badge_color = S5M2_OSD_BADGE_RED;
                    out->val_u16 = zh ? u"加载失败" : u"LOAD ERR";
                    out->is_on = 0u;
                    out->is_warn = 1u;
                }
            }
            return 0;
        }
    }

    if (btab != 1u)
        return -1;

    if (idx == 0u) {
        out->name_u16 = zh ? u"一键重置全部设定" : u"Reset All Settings";
        out->badge_u16 = u"RESET";
        out->badge_color = S5M2_OSD_BADGE_AMBER;
        out->val_u16 = zh ? u"重置" : u"RESET";
        out->val_kind = S5M2_OSD_VAL_ACTION;
        out->desc_u16 = zh
                            ? u"立即回滚各插件运行期补丁并刷新 I-Cache，无需重启即可对比原厂。"
                            : u"Revert all runtime patches & flush I-Cache without reboot.";
        out->meta_u16 = u"REVERT TO STOCK";
        return 0;
    }
    if (idx == 1u) {
        out->name_u16 = zh ? u"测试红字告警横幅" : u"Diag Banner Self-Test";
        out->badge_u16 = u"DIAG";
        out->badge_color = ui->diag_active ? S5M2_OSD_BADGE_RED : S5M2_OSD_BADGE_AMBER;
        out->val_u16 = ui->diag_active ? (zh ? u"清除" : u"CLEAR")
                                       : (zh ? u"触发" : u"TEST");
        out->val_kind = S5M2_OSD_VAL_ACTION;
        out->desc_u16 = zh
                            ? u"模拟原厂指令校验失败红字告警（纯展示不写内存），再按一次清除。"
                            : u"Simulate non-silent verify error banner (read-only UI test).";
        out->meta_u16 = u"NON-SILENT FAILURE GUARD";
        return 0;
    }
    {
        const struct s5m2_core_ledger *lg = ui_get_ledger_ro(ops);
        u32 pos = 0u;
        u32 loaded_cnt = (lg && lg->magic == S5M2_LEDGER_MAGIC) ? lg->loaded_count : 0u;
        u32 listed_cnt = (lg && lg->magic == S5M2_LEDGER_MAGIC) ? lg->listed_count : 0u;
        ui_u16_append_ascii(scratch, &pos, scratch_cap, "ABI v9 | ");
        ui_u16_append_u32(scratch, &pos, scratch_cap, loaded_cnt);
        ui_u16_append_ascii(scratch, &pos, scratch_cap, "/");
        ui_u16_append_u32(scratch, &pos, scratch_cap, listed_cnt);
        ui_u16_append_ascii(scratch, &pos, scratch_cap, " Mod | ");
        ui_u16_append_u32(scratch, &pos, scratch_cap, (lg && lg->magic == S5M2_LEDGER_MAGIC) ? (lg->arena_used_bytes / 1024u) : 0u);
        ui_u16_append_ascii(scratch, &pos, scratch_cap, "KB");
        out->name_u16 = zh ? u"Lumen 运行状态" : u"Lumen Runtime";
        out->badge_u16 = u"CORE";
        out->badge_color = S5M2_OSD_BADGE_GREEN;
        out->val_u16 = scratch;
        out->val_kind = S5M2_OSD_VAL_INFO;
        out->desc_u16 = zh
                            ? u"纯 SD 卡 L2/L3 架构（零 L1 NAND 改动），拔卡或断电自动回原厂。"
                            : u"SD-resident L2/L3 runtime (zero L1 NAND edits); cardless reverts stock.";
        out->meta_u16 = u"ZERO L1 NAND TOUCH";
        return 0;
    }
}

static inline int ui_tab_activate(struct s5m2_ui_state *ui, u32 tab, u32 idx,
                                  const struct s5m2_ui_mgr_ops *ops)
{
    u32 btab;
    if (tab < ui->page_count && ui->pages[tab].active && ui->pages[tab].desc.on_action)
        return ui->pages[tab].desc.on_action(idx, S5M2_OSD_ACT_TOGGLE);

    btab = tab - ui->page_count;
    if (btab == 0u) {
        const struct s5m2_core_ledger *lg = ui_get_ledger_ro(ops);
        u32 listed = ui_mods_listed_count(lg);
        if (idx == 0u || idx - 1u >= listed)
            return 0;
        {
            const struct s5m2_core_plugin_record *rec = &lg->records[idx - 1u];
            if ((rec->reserved[0] & S5M2_PLG_REC_CORE) != 0u ||
                ui_is_protected_mod_name(rec->name))
                return 0;
        }
        if (ops && ops->toggle_mod)
            return ops->toggle_mod(idx - 1u);
        return 0;
    }
    if (btab == 1u) {
        if (idx == 0u) {
            u32 p;
            for (p = 0u; p < ui->page_count; p++) {
                if (ui->pages[p].active && ui->pages[p].desc.on_action)
                    (void)ui->pages[p].desc.on_action(0u, S5M2_OSD_ACT_RESET);
            }
            return 0;
        }
        if (idx == 1u) {
            if (ui->diag_active != 0u) {
                ui->diag_active = 0u;
                ui->diag_rc = 0;
            } else {
                ui_u16_copy(ui->diag_title, S5M2_UI_DIAG_TITLE_CAP,
                            ui_is_zh_font() ? u"ISP_CLEAN 自检模拟告警（安全无写入）"
                                            : u"ISP_CLEAN Self-Test Sim Alert (Read-Only)");
                ui->diag_va = 0x11DA61254ULL;
                ui->diag_expect = 0x39400022u;
                ui->diag_actual = 0x52800002u;
                ui->diag_rc = -5;
                ui->diag_active = 1u;
            }
            return 0;
        }
        return 0;
    }
    return 0;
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

static inline int ui_process_key_packet(struct s5m2_ui_state *ui,
                                        struct s5m2_key_packet *pkt,
                                        const struct s5m2_ui_mgr_ops *ops)
{
    u32 b0p, b1p, b2p;
    u32 total_tabs, row_cnt;
    if (!ui || ui->magic != S5M2_UI_MAGIC || !pkt)
        return 0;

    if (ui->open == 0u)
        return 0;

    /* OSD is OPEN: intercept ALL button/dial keys and scrub packet before orig() */
    total_tabs = ui->page_count + S5M2_UI_BUILTIN_TABS;
    if (ui->active_tab >= total_tabs)
        ui->active_tab = 0u;
    row_cnt = ui_tab_get_count_ops(ui, ui->active_tab, ops);
    if (row_cnt == 0u)
        row_cnt = 1u;

    b0p = pkt->bank0.press | pkt->bank0.repeat;
    b1p = pkt->bank1.press | pkt->bank1.repeat;
    b2p = pkt->bank2.press | pkt->bank2.repeat;

    /* Shutter half/full press exits OSD immediately and passes ONLY S1 half-press through
     * so Panasonic's own menu/playback screens also return straight to LiveView. */
    if ((pkt->bank0.press & (S5M2_K0_SHUTTER_HALF | S5M2_K0_SHUTTER_FULL)) != 0u) {
        u32 pass_s1 = pkt->bank0.press & S5M2_K0_SHUTTER_HALF;
        ui->open = 0u;
        ui->option_open = 0;
        ui->dirty = 1u;
        ui->keys_intercepted++;
        ui_scrub_key_packet(pkt);
        pkt->bank0.press = pass_s1;
        pkt->bank0.state = pass_s1;
        return 1;
    }

    int back = (pkt->bank0.press & S5M2_K0_DELETE) || (pkt->bank1.press & S5M2_K1_RETURN);
    int confirm = (pkt->bank0.press & S5M2_K0_SET) || (pkt->bank2.press & S5M2_K2_JOY_CENTER);
    int up = (b0p & (S5M2_K0_UP | S5M2_K0_CTRL_DIAL_L)) ||
             (b1p & (S5M2_K1_FRONT_DIAL_L | S5M2_K1_REAR_DIAL_L)) || (b2p & S5M2_K2_JOY_UP);
    int down = (b0p & (S5M2_K0_DOWN | S5M2_K0_CTRL_DIAL_R)) ||
               (b1p & (S5M2_K1_FRONT_DIAL_R | S5M2_K1_REAR_DIAL_R)) || (b2p & S5M2_K2_JOY_DOWN);
    if (ui_check_close_fn_pressed(pkt, ops) || (back && !ui->option_open)) {
        ui->open = 0u;
        ui->option_open = 0u;
        ui->dirty = 1u;
    } else if (ui->option_open && !back && !confirm && !up && !down) {
        goto consumed;
    } else if (ui->option_open || (confirm && ui->focus_pane == S5M2_UI_FOCUS_LIST)) {
        struct s5m2_osd_item_view item = {0};
        u16 scratch[128];
        int rc = ui_tab_get_item(ui, ui->active_tab, ui->selected_row, &item, scratch, 128, ops);
        if (ui->option_open) {
            if (back || rc || !item.options || ui->option_cursor >= item.option_count) {
                ui->option_open = 0;
            } else if (confirm) {
                if (ui->pages[ui->active_tab].desc.on_action)
                    ui->pages[ui->active_tab].desc.on_action(ui->selected_row,
                        S5M2_OSD_ACT_SELECT + ui->option_cursor);
                ui->option_open = 0;
            } else if (up && ui->option_cursor > 0) {
                --ui->option_cursor;
            } else if (down && ui->option_cursor + 1 < item.option_count) {
                ++ui->option_cursor;
            } else {
                goto consumed;
            }
        } else if (!rc && item.val_kind == S5M2_OSD_VAL_PRESET && item.option_count && item.options) {
            ui->option_cursor = item.current_option < item.option_count ? item.current_option : 0;
            ui->option_open = 1;
        } else {
            (void)ui_tab_activate(ui, ui->active_tab, ui->selected_row, ops);
        }
        ui->dirty = 1u;
    } else if ((pkt->bank0.press & S5M2_K0_Q_MENU) != 0u) {
        if (ui->active_tab < ui->page_count &&
            ui->pages[ui->active_tab].active &&
            ui->pages[ui->active_tab].desc.on_action) {
            (void)ui->pages[ui->active_tab].desc.on_action(ui->selected_row, S5M2_OSD_ACT_QUICK);
        }
        ui->dirty = 1u;
    } else if ((b0p & S5M2_K0_LEFT) != 0u || (b2p & S5M2_K2_JOY_LEFT) != 0u) {
        ui->focus_pane = S5M2_UI_FOCUS_NAV;
        ui->dirty = 1u;
    } else if ((b0p & S5M2_K0_RIGHT) != 0u || (b2p & S5M2_K2_JOY_RIGHT) != 0u) {
        ui->focus_pane = S5M2_UI_FOCUS_LIST;
        ui->dirty = 1u;
    } else if (up) {
        if (ui->focus_pane == S5M2_UI_FOCUS_NAV) {
            u32 old_tab = ui->active_tab;
            u32 new_tab = (old_tab == 0u) ? (total_tabs - 1u) : (old_tab - 1u);
            u32 ncnt;
            if (old_tab < 8u) {
                ui->tab_sel[old_tab] = (u8)ui->selected_row;
                ui->tab_scroll[old_tab] = (u8)ui->scroll_top;
            }
            ui->active_tab = new_tab;
            ncnt = ui_tab_get_count_ops(ui, new_tab, ops);
            if (ncnt == 0u) ncnt = 1u;
            ui->selected_row = (new_tab < 8u && ui->tab_sel[new_tab] < ncnt) ? ui->tab_sel[new_tab] : 0u;
            ui->scroll_top = (new_tab < 8u && ui->tab_scroll[new_tab] < ncnt) ? ui->tab_scroll[new_tab] : 0u;
        } else {
            ui->selected_row = (ui->selected_row == 0u) ? (row_cnt - 1u) : (ui->selected_row - 1u);
        }
        ui->dirty = 1u;
    } else if (down) {
        if (ui->focus_pane == S5M2_UI_FOCUS_NAV) {
            u32 old_tab = ui->active_tab;
            u32 new_tab = (old_tab + 1u) % total_tabs;
            u32 ncnt;
            if (old_tab < 8u) {
                ui->tab_sel[old_tab] = (u8)ui->selected_row;
                ui->tab_scroll[old_tab] = (u8)ui->scroll_top;
            }
            ui->active_tab = new_tab;
            ncnt = ui_tab_get_count_ops(ui, new_tab, ops);
            if (ncnt == 0u) ncnt = 1u;
            ui->selected_row = (new_tab < 8u && ui->tab_sel[new_tab] < ncnt) ? ui->tab_sel[new_tab] : 0u;
            ui->scroll_top = (new_tab < 8u && ui->tab_scroll[new_tab] < ncnt) ? ui->tab_scroll[new_tab] : 0u;
        } else {
            ui->selected_row = (ui->selected_row + 1u) % row_cnt;
        }
        ui->dirty = 1u;
    } else if (confirm) {
        ui->focus_pane = S5M2_UI_FOCUS_LIST;
        ui->dirty = 1u;
    }
consumed:
    ui->keys_intercepted++;
    ui_scrub_key_packet(pkt);
    return 1;
}

#endif /* S5M2_UI_MGR_H */
