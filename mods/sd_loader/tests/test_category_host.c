/* Link the public-ABI test plugin separately. Key packets and model lookups
 * exercise the very same registration, dispatch and removal as core_main.c. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../s5m2_ui_mgr.h"

extern int mod_main(const struct s5m2_core_api *);
static struct s5m2_ui_state ui;
static struct s5m2_core_ledger ledger;
static const struct s5m2_core_ledger *get_ledger(void) { return &ledger; }
static const struct s5m2_ui_mgr_ops ops = {.get_ledger=get_ledger};

static int reg(const struct s5m2_osd_page_desc *page)
{
    return ui_register_page(&ui,&ledger,1,page);
}
static int mount_menu(const struct s5m2_osd_mount *m, u32 n)
{
    return ui_mount(&ui,&ledger,1,m,n);
}
static struct s5m2_core_api api = {
    .magic=S5M2_CORE_API_MAGIC, .owner_slot=1, .api_ver=S5M2_CORE_API_VER,
    .osd_register_page=reg, .osd_mount=mount_menu
};

static void key(u32 press)
{
    struct s5m2_key_packet packet = {.bank0.press=press};
    assert(ui_process_key_packet(&ui,&packet,&ops));
    assert(ui.open && !packet.bank0.press && ui.notice != MSG_ERROR);
}
#define KEY(k) key(S5M2_K0_##k)

static struct ui_row row;
static void read_row(u32 id, u32 i)
{
    memset(&row,0xff,sizeof(row));
    assert(!ui_get_row(&ui,id,i,&row,&ops));
}

static void interact(void)
{
    ui_reset_navigation(&ui);
    ui.open = 1;
    for (u32 tab = 0; tab < S5M2_OSD_CATEGORY_COUNT; ++tab) {
        assert(ui.active_tab == tab && !ui.subpage);
        u32 start = tab == UI_EXTENSIONS ? 4 : 0;
        for (u32 i = 0; i < start; ++i) KEY(DOWN);
        read_row(tab,start);
        assert(row.index == 0 && row.action == ROW_PLUGIN && row.icon == S5M2_ICON_POWER);
        KEY(RIGHT);
        read_row(tab,start);
        assert(row.item.is_on);
        KEY(DOWN);
        read_row(tab,start+1);
        assert(row.index == 1 && row.segment && !row.item.current_option);
        KEY(RIGHT);
        KEY(SET);
        assert(ui.option_open && ui.option_cursor == 1);
        KEY(DOWN);
        KEY(DELETE);
        read_row(tab,start+1);
        assert(row.item.current_option == 1);
        KEY(DOWN);
        read_row(tab,start+2);
        u32 id = row.index;
        assert(id >= UI_MOUNT && row.action == ROW_GO && row.icon == S5M2_ICON_CHIP);
        assert(row.item.val_u16[0] == 'O' && row.item.name_u16 == ui_title(&ui,id));
        assert(!row.item.options && !row.page && !row.item.option_count);
        KEY(SET);
        assert(ui.subpage == id && ui.parent_row == start+2 && !ui.selected_row);
        assert(ui_row_count(&ui,id,&ops) == 8);
        KEY(UP);
        assert(ui.selected_row == 7);
        KEY(SET);
        read_row(id,7);
        assert(row.index == 9 && row.item.is_on);
        KEY(DOWN);
        KEY(DOWN);
        KEY(DOWN);
        assert(ui.selected_row == 3); /* skip info-only row 2 */
        KEY(UP);
        KEY(UP);
        KEY(SET);
        assert(ui.option_open && !ui.option_cursor);
        for (int i = 0; i < 8; ++i) KEY(DOWN);
        assert(ui.option_cursor == 7);
        KEY(SET);
        read_row(id,0);
        assert(!ui.option_open && row.index == 2 && row.item.current_option == 7);
        KEY(DELETE);
        assert(!ui.subpage && ui.selected_row == start+2);
        read_row(tab,start+2);
        assert(row.item.val_u16[0] == 'E'); /* summary followed the picker */
        KEY(RIGHT);
        KEY(DISP);
        assert(ui.dialog == DLG_SUBPAGE && !ui.accept);
        KEY(SET);
        read_row(id,7);
        assert(row.item.is_on);
        KEY(DISP); KEY(RIGHT); KEY(SET);
        assert(ui.notice == MSG_RESET);
        read_row(id,7);
        assert(!row.item.is_on);
        KEY(DELETE);
        read_row(tab,start);
        assert(row.item.is_on);
        read_row(tab,start+1);
        assert(row.item.current_option == 1);
        read_row(tab,start+2);
        assert(row.item.val_u16[0] == 'O');
        assert(!ui_confirm(&ui,DLG_RESET,&ops));
        read_row(tab,start);
        assert(!row.item.is_on);
        read_row(tab,start+1);
        assert(!row.item.current_option);
        if (tab != UI_EXTENSIONS) { KEY(DELETE); KEY(DOWN); KEY(SET); }
    }
}

static u32 edges, resets;
static u32 other_count(void) { return 300; }
static int other_item(u32 i, struct s5m2_osd_item_view *v)
{
    assert(!v->options && !v->option_count && !v->current_option && !v->is_on);
    v->name_u16 = u"Other";
    v->val_kind = S5M2_OSD_VAL_TOGGLE;
    v->is_on = i == 6 || i == 9;
    return 0;
}
static int other_action(u32 i, u32 act)
{
    if (act == S5M2_OSD_ACT_MODE_CHANGED) { assert(i == 5); edges++; }
    if (act == S5M2_OSD_ACT_RESET) resets++;
    return 0;
}
static const struct s5m2_osd_page_desc other = {
    .tab_title=u"Extra controls", .get_count=other_count,
    .get_item=other_item, .on_action=other_action
};

static void replacement_and_unload(void)
{
    /* Same title, category and sort order. The callback must still belong
     * to the right owner. Neither action nor meter depends on the title. */
    struct s5m2_osd_mount second = {
        .category=UI_QUALITY, .order=20, .kind=S5M2_OSD_SUBPAGE, .title={u"Test details"},
        .first=5, .count=5, .flags=S5M2_OSD_MODE_EDGE, .summary=S5M2_OSD_SUMMARY_METER
    };
    assert(!ui_register_page(&ui,&ledger,0,&other));
    assert(!ui_mount(&ui,&ledger,0,&second,1));
    second.first = 42; /* descriptors copied from the caller */
    read_row(UI_QUALITY,2);
    assert(row.meter == 18 && row.meter_count == 5 && row.item.val_u16[0] == '2');
    read_row(UI_QUALITY,3);
    assert(!row.meter_count && row.item.val_u16[0] == 'O');
    assert(!ui_mode_changed(&ui) && edges == 1);
    assert(!ui_confirm(&ui,DLG_RESET,&ops) && resets == 1);
    assert(!ui_get_row(&ui,UI_MODULES,1,&row,&ops));
    assert(row.icon == S5M2_ICON_GRID && row.index == 1);
    assert(!memcmp(row.item.name_u16,u"CATTEST",sizeof(u"CATTEST")));

    ui_reset_navigation(&ui);
    KEY(DOWN); KEY(DOWN); KEY(DOWN); KEY(SET); KEY(SET);
    assert(ui.option_open);
    u32 removed = ui.subpage;
    ui_unregister_owner(&ui,&ledger,1);
    assert(!ui.option_open && !ui.subpage && !ui.dialog && !ui.parent_row);
    assert(!ui.pages[0].active && !ui.pages[0].desc.on_action);
    assert(!ui.mounts[0].count && !ui.mounts[0].items[0].reset);
    assert(!ui_row_count(&ui,removed,&ops));
    assert(ui_row_count(&ui,UI_EXTENSIONS,&ops) == 4);
    read_row(UI_QUALITY,0);
    assert(row.meter == 18 && row.meter_count == 5);
    assert(!ui_mode_changed(&ui) && edges == 2);
    assert(!mod_main(&api));
    ui_reset_navigation(&ui);
    KEY(DOWN); KEY(DOWN); KEY(DOWN); KEY(SET); KEY(DISP); KEY(RIGHT);
    assert(ui.accept && ui.dialog);
    ui_unregister_owner(&ui,&ledger,1);
    assert(!ui.dialog && !ui.accept && !ui.subpage);
    ui_unregister_owner(&ui,&ledger,0);
    assert(!ui_mode_changed(&ui) && edges == 2);
}

static void invalid_and_legacy(void)
{
    struct s5m2_osd_mount m[2] = {
        {.category=UI_DISPLAY,.count=1},
        {.category=UI_SHOOT,.count=1,.first=1}
    };
    assert(mount_menu(m,1) == -1);
    assert(!reg(&other));
    assert(!mount_menu(m,2));
    struct s5m2_ui_state saved = ui;
#define REJECT(field, value) do { \
    struct s5m2_osd_mount bad[] = {m[0],m[1]}; bad[1].field = value; \
    assert(mount_menu(bad,2) < 0 && !memcmp(&ui,&saved,sizeof(ui))); \
} while (0)
    REJECT(category,4);
    REJECT(kind,2);
    REJECT(count,0);
    REJECT(first,65535);
    REJECT(count,255); /* would overflow the category cursor */
    REJECT(count,256);
    REJECT(icon,S5M2_ICON_COUNT);
    REJECT(kind,S5M2_OSD_SUBPAGE); /* no title */
    REJECT(summary,S5M2_OSD_SUMMARY_METER);
    REJECT(layout,99);
    REJECT(flags,128);
    REJECT(style_count,1);
#undef REJECT
    assert(mount_menu(0,2) < 0 && mount_menu(m,0) < 0);
    assert(mount_menu(m,S5M2_OSD_MAX_MOUNTS+1) < 0);
    assert(ui_mount(&ui,&ledger,3,m,2) < 0);
    m[1]=m[0];
    assert(mount_menu(m,2) < 0 && !memcmp(&ui,&saved,sizeof(ui)));
    m[0].requires_plugin="other";
    m[0].disabled_kind=S5M2_OSD_VAL_TOGGLE;
    m[0].title[0]=u"Needs another plugin";
    ledger.records[0].status=S5M2_PLG_DISABLED;
    ledger.records[0].reserved[0]=S5M2_PLG_REC_DESIRED_OFF;
    assert(!mount_menu(m,1));
    read_row(UI_DISPLAY,0);
    assert(row.disabled && !row.page && row.note[2]=='q');
    ledger.records[0].reserved[0]=0;
    read_row(UI_DISPLAY,0);
    assert(row.disabled && row.note[2]=='s');
    ledger.records[0].status=S5M2_PLG_OK;
    read_row(UI_DISPLAY,0);
    assert(!row.disabled && row.action == ROW_PLUGIN);
    assert(!mount_menu(0,0) && ui_generic_page(&ui,0));
    read_row(UI_EXTENSIONS,4);
    assert(row.index == UI_PLUGIN);
    read_row(UI_PLUGIN,0);
    assert(!row.item.options);
    for (u32 version = 8; version <= 10; ++version) {
        api.api_ver = version;
        assert(!mod_main(&api) && ui_generic_page(&ui,0));
        read_row(UI_EXTENSIONS,4);
        assert(row.index == UI_PLUGIN);
    }
    api.api_ver = S5M2_CORE_API_VER;
    assert(!mod_main(&api) && !ui_generic_page(&ui,0));
    assert(!reg(&other) && ui_generic_page(&ui,0));
    for (u32 p = 2; p <= S5M2_OSD_MAX_PAGES; ++p)
        assert(!ui_register_page(&ui,&ledger,p,&other));
    assert(ui_register_page(&ui,&ledger,9,&other) == -3);
}

int main(void)
{
    ledger.magic = S5M2_LEDGER_MAGIC;
    ledger.listed_count = 2;
    strcpy(ledger.records[0].name,"OTHER.LMD");
    strcpy(ledger.records[1].name,"CATTEST.LMD");
    ui.magic = S5M2_UI_MAGIC;
    assert(!mod_main(&api));
    interact();
    replacement_and_unload();
    invalid_and_legacy();
    printf("Category API OK, UI=%zu mount=%zu\n",sizeof(ui),sizeof(struct s5m2_osd_mount));
    return 0;
}
