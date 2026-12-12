/* One registered v8 page per owner, any number of category contributions
 * within the fixed RTOS budget. Only registration/unload mutates the index.
 * No allocation, card access or large stack copies. */
#ifndef S5M2_UI_MOUNT_H
#define S5M2_UI_MOUNT_H

#include "../plugins/menu_catalog.h"

#define UI_COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define UI_OFFLINE S5M2_OSD_MAX_PAGES
_Static_assert(UI_COUNT(ui_offline) <= S5M2_UI_OFFLINE_CAP, "offline catalog overflow");

static inline const u16 *ui_local(const u16 *const text[2])
{
    return ui_is_zh_font() && text[1] ? text[1] : text[0];
}

static inline u32 ui_mod_rank(const char *name)
{
    for (u32 i = 0; i < UI_COUNT(ui_module_labels); ++i)
        if (ui_mod_stem_eq(name,ui_module_labels[i].stem)) return i;
    return UI_COUNT(ui_module_labels);
}

static inline const struct s5m2_core_plugin_record *
ui_find_module(const struct s5m2_core_ledger *lg, const char *stem)
{
    for (u32 i = 0; i < ui_mods_listed_count(lg); ++i)
        if (ui_mod_stem_eq(lg->records[i].name,stem)) return &lg->records[i];
    return 0;
}

static inline int ui_available(const struct s5m2_osd_mount *m, const struct s5m2_core_ledger *lg)
{
    if (!m->requires_plugin) return 1;
    const struct s5m2_core_plugin_record *rec = ui_find_module(lg,m->requires_plugin);
    return rec && rec->status == S5M2_PLG_OK;
}

static inline const struct s5m2_osd_mount *ui_spec(const struct s5m2_ui_state *ui,
                                                  struct s5m2_ui_ref ref)
{
    if (ref.slot == UI_OFFLINE)
        return ref.index < UI_COUNT(ui_offline) ? &ui_offline[ref.index] : 0;
    if (ref.slot >= S5M2_OSD_MAX_PAGES || !ui->pages[ref.slot].active ||
        ref.index >= ui->mounts[ref.slot].count) return 0;
    return &ui->mounts[ref.slot].items[ref.index];
}

static inline int ui_generic_page(const struct s5m2_ui_state *ui, u32 slot)
{
    return slot < S5M2_OSD_MAX_PAGES && ui->pages[slot].active && !ui->mounts[slot].count;
}

static inline u32 ui_sort_key(const struct s5m2_ui_state *ui, struct s5m2_ui_ref ref)
{
    const struct s5m2_osd_mount *m = ui_spec(ui,ref);
    u32 owner = ref.slot == UI_OFFLINE ? 0 : ui->pages[ref.slot].owner_slot + 1;
    return ((u32)m->category << 24) | ((u32)m->order << 8) | owner;
}

static inline void ui_insert_ref(struct s5m2_ui_state *ui, u32 slot, u32 index)
{
    struct s5m2_ui_ref ref = {(u8)slot,(u8)index};
    u32 key = ui_sort_key(ui,ref), j = ui->tree_count;
    while (j && ui_sort_key(ui,ui->tree[j-1]) > key) {
        ui->tree[j] = ui->tree[j-1];
        --j;
    }
    ui->tree[j] = ref;
    ui->tree_count++;
}

/* The catalog only supplies inactive labels. A mounted provider replaces
 * all its offline labels even if it has moved to different categories. */
static inline void ui_reindex(struct s5m2_ui_state *ui, const struct s5m2_core_ledger *lg)
{
    ui->tree_count = 0;
    for (u32 i = 0; i < UI_COUNT(ui_offline); ++i) {
        u32 p;
        for (p = 0; p < S5M2_OSD_MAX_PAGES; ++p) {
            u32 owner = ui->pages[p].owner_slot;
            if (ui->pages[p].active && ui->mounts[p].count && owner < ui_mods_listed_count(lg) &&
                ui_mod_stem_eq(lg->records[owner].name,ui_offline[i].requires_plugin)) break;
        }
        if (p == S5M2_OSD_MAX_PAGES) ui_insert_ref(ui,UI_OFFLINE,i);
    }
    for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p)
        if (ui->pages[p].active)
            for (u32 j = 0; j < ui->mounts[p].count; ++j) ui_insert_ref(ui,p,j);
    /* Subpage ids index the sorted tree. Invalidate any pending confirmation
     * or picker before another owner can inherit the same display position. */
    ui->subpage = ui->parent_row = ui->scroll_top = ui->selected_row = 0;
    ui->option_open = ui->option_cursor = ui->dialog = ui->accept = ui->notice = 0;
    for (u32 i = 0; i < S5M2_OSD_CATEGORY_COUNT; ++i) ui->tab_sel[i] = 0;
    ui->dirty = 1;
}

/* Keep the v8 descriptor layout intact. Re-registration replaces the page,
 * including old styles and reset callbacks that may no longer be valid. */
static inline void ui_wipe(void *ptr, u32 len)
{
    volatile u8 *p = ptr;
    while (len--) *p++ = 0;
}

static inline int ui_register_page(struct s5m2_ui_state *ui, const struct s5m2_core_ledger *lg,
                                   u32 owner, const struct s5m2_osd_page_desc *desc)
{
    u32 slot = S5M2_OSD_MAX_PAGES;
    if (!ui || ui->magic != S5M2_UI_MAGIC || owner >= S5M2_CORE_MAX_PLUGINS ||
        !desc || !desc->get_count || !desc->get_item) return -1;
    for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p) {
        if (ui->pages[p].active && ui->pages[p].owner_slot == owner) {
            slot = p;
            break;
        }
        if (!ui->pages[p].active && slot == S5M2_OSD_MAX_PAGES) slot = p;
    }
    if (slot == S5M2_OSD_MAX_PAGES) return -3;
    struct s5m2_ui_page_slot *page = &ui->pages[slot];
    page->active = 0;
    ui_wipe(&ui->mounts[slot],sizeof(ui->mounts[slot]));
    page->owner_slot = owner;
    volatile u8 *dst = (volatile u8 *)&page->desc;
    for (u32 i = 0; i < sizeof(page->desc); ++i) dst[i] = ((const u8 *)desc)[i];
    __atomic_thread_fence(__ATOMIC_RELEASE);
    page->active = 1;
    ui_reindex(ui,lg);
    return 0;
}

static inline void ui_unregister_owner(struct s5m2_ui_state *ui, const struct s5m2_core_ledger *lg,
                                       u32 owner)
{
    if (!ui || ui->magic != S5M2_UI_MAGIC) return;
    for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p) {
        if (!ui->pages[p].active || ui->pages[p].owner_slot != owner) continue;
        ui->pages[p].active = 0;
        __atomic_thread_fence(__ATOMIC_RELEASE);
        ui_wipe(&ui->mounts[p],sizeof(ui->mounts[p]));
        ui_wipe(&ui->pages[p],sizeof(ui->pages[p]));
        ui_reindex(ui,lg);
    }
    for (u32 h = 0; h < S5M2_OSD_MAX_HUDS; ++h) {
        if (!ui->huds[h].active || ui->huds[h].owner_slot != owner) continue;
        ui->huds[h].active = 0;
        __atomic_thread_fence(__ATOMIC_RELEASE);
        ui_wipe(&ui->huds[h],sizeof(ui->huds[h]));
    }
}

static inline int ui_validate_mount(const struct s5m2_osd_mount *m, u32 rows, int actionable)
{
    if (m->category >= S5M2_OSD_CATEGORY_COUNT || m->kind > S5M2_OSD_SUBPAGE ||
        !m->count || m->count > S5M2_OSD_MAX_ROWS || m->first + (u32)m->count > rows ||
        m->icon >= S5M2_ICON_COUNT || m->layout > S5M2_OSD_WIDE ||
        m->summary > S5M2_OSD_SUMMARY_METER || m->disabled_kind > S5M2_OSD_VAL_TOGGLE ||
        (m->flags & ~(S5M2_OSD_MODE_EDGE | S5M2_OSD_HEADING)) ||
        ((m->reset || (m->flags & S5M2_OSD_MODE_EDGE)) && !actionable) ||
        (m->reset && !m->reset->prompt[0]) ||
        (m->requires_plugin && !*m->requires_plugin)) return -2;
    if (m->kind == S5M2_OSD_SUBPAGE) {
        if (!m->title[0] || !*m->title[0] || m->layout) return -2;
    } else if (m->summary || (m->count > 1 && m->title[0])) return -2;
    if (m->styles ? m->style_count != m->count : m->style_count != 0) return -2;
    for (u32 i = 0; i < m->style_count; ++i)
        if (m->styles[i].icon >= S5M2_ICON_COUNT || m->styles[i].layout > S5M2_OSD_WIDE)
            return -2;
    return 0;
}

/* Validate the whole batch before replacing any references. Keep space for
 * built-ins, legacy pages and labels that can reappear on later unload. */
static int ui_mount(struct s5m2_ui_state *ui, const struct s5m2_core_ledger *lg,
                    u32 owner, const struct s5m2_osd_mount *items, u32 count)
{
    u32 slot, modes = 0, resets = 0;
    u32 totals[S5M2_OSD_CATEGORY_COUNT] = {1,1,2,4+S5M2_OSD_MAX_PAGES};
    if (!ui || ui->magic != S5M2_UI_MAGIC || owner >= S5M2_CORE_MAX_PLUGINS ||
        count > S5M2_OSD_MAX_MOUNTS || (!!count != !!items)) return -1;
    for (slot = 0; slot < S5M2_OSD_MAX_PAGES; ++slot)
        if (ui->pages[slot].active && ui->pages[slot].owner_slot == owner) break;
    if (slot == S5M2_OSD_MAX_PAGES) return -1;
    const struct s5m2_osd_page_desc *page = &ui->pages[slot].desc;
    u32 rows = page->get_count();
    for (u32 i = 0; i < UI_COUNT(ui_offline); ++i) ++totals[ui_offline[i].category];
    for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p) {
        if (!ui->pages[p].active) continue;
        u32 n = p == slot ? count : ui->mounts[p].count;
        const struct s5m2_osd_mount *batch = p == slot ? items : ui->mounts[p].items;
        for (u32 i = 0; i < n; ++i) {
            const struct s5m2_osd_mount *m = &batch[i];
            if (p == slot) {
                if (ui_validate_mount(m,rows,!!page->on_action)) return -2;
                if ((m->flags & S5M2_OSD_MODE_EDGE) && modes++) return -3;
                for (u32 j = 0; j < i; ++j) {
                    const struct s5m2_osd_mount *prev = &batch[j];
                    if (prev->category == m->category && m->first < prev->first + prev->count &&
                        prev->first < m->first + m->count) return -3;
                }
            }
            totals[m->category] += m->kind == S5M2_OSD_INLINE ? m->count : 1;
            if (totals[m->category] > S5M2_OSD_MAX_ROWS) return -3;
            if (m->kind == S5M2_OSD_INLINE && m->reset) {
                if (resets & (1u << m->category)) return -3;
                resets |= 1u << m->category;
            }
        }
    }
    struct s5m2_ui_mount_set *set = &ui->mounts[slot];
    volatile u8 *dst = (volatile u8 *)set->items;
    const u8 *src = (const u8 *)items;
    u32 bytes = count * sizeof(*items);
    set->count = 0;
    for (u32 i = 0; i < sizeof(set->items); ++i) dst[i] = i < bytes ? src[i] : 0;
    __atomic_thread_fence(__ATOMIC_RELEASE);
    set->count = count;
    ui_reindex(ui,lg);
    return 0;
}

static inline int ui_mode_changed(struct s5m2_ui_state *ui)
{
    int rc = 0;
    for (u32 p = 0; p < S5M2_OSD_MAX_PAGES; ++p) {
        struct s5m2_ui_page_slot *page = &ui->pages[p];
        if (!page->active || !page->desc.on_action) continue;
        for (u32 j = 0; j < ui->mounts[p].count; ++j) {
            const struct s5m2_osd_mount *m = &ui->mounts[p].items[j];
            if ((m->flags & S5M2_OSD_MODE_EDGE) &&
                page->desc.on_action(m->first,S5M2_OSD_ACT_MODE_CHANGED)) rc = -1;
        }
    }
    return rc;
}

#endif
