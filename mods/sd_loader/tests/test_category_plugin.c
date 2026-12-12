/* CATTEST.LMD. No private UI headers, firmware addresses, KV or hooks.
 * One owner shares two inline controls and an eight-row page across all tabs. */
#include "../core_api.h"

static u32 bits, mode, level;
static const u16 *const modes[] = {u"Low",u"Mid",u"High"};
static const u16 *const levels[] = {u"One",u"Two",u"Three",u"Four",u"Five",u"Six",u"Seven",u"Eight"};
static const u16 *const labels[] = {
    u"Test switch",u"Test mode",u"Level",u"First",u"Read only",
    u"Second",u"Third",u"Fourth",u"Fifth",u"Last"
};

static u32 count(void) { return sizeof(labels)/sizeof(labels[0]); }

static int item(u32 i, struct s5m2_osd_item_view *v)
{
    if (i >= count() || !v) return -1;
    v->name_u16 = labels[i];
    if (i == 1 || i == 2) {
        v->val_kind = S5M2_OSD_VAL_PRESET;
        v->options = i == 1 ? modes : levels;
        v->option_count = i == 1 ? 3 : 8;
        v->current_option = i == 1 ? mode : level;
        v->val_u16 = v->options[v->current_option];
    } else if (i != 4) {
        v->val_kind = S5M2_OSD_VAL_TOGGLE;
        v->is_on = (bits >> i) & 1;
    }
    return 0;
}

static int action(u32 i, u32 kind)
{
    if (kind == S5M2_OSD_ACT_RESET) {
        bits = mode = level = 0;
    } else if (kind == S5M2_OSD_ACT_RESET_PAGE && i == 2) {
        bits &= 1;
        level = 0;
    } else if (kind >= S5M2_OSD_ACT_SELECT) {
        u32 n = kind - S5M2_OSD_ACT_SELECT;
        if (i == 1 && n < 3) mode = n;
        else if (i == 2 && n < 8) level = n;
        else return -1;
    } else if (kind == S5M2_OSD_ACT_TOGGLE && i < count() && i != 1 && i != 2 && i != 4) {
        bits ^= 1u << i;
    } else return -1;
    return 0;
}

static const struct s5m2_osd_page_desc page = {
    .tab_title=u"Extra controls", .get_count=count, .get_item=item, .on_action=action
};
static const struct s5m2_osd_row_style styles[] = {
    {S5M2_ICON_POWER, S5M2_OSD_AUTO}, {S5M2_ICON_ADJUST, S5M2_OSD_SEGMENTS}
};
static const struct s5m2_osd_reset reset = {
    .prompt={u"Reset test page?",u"重置测试页？"},
    .detail={u"Keep the inline controls",u"保留行内设置"}
};

/* Reverse declaration order deliberately. The Core sorts the groups. */
#define TEST_GROUP(cat) \
    {.category=cat, .order=20, .kind=S5M2_OSD_SUBPAGE, .first=2, .count=8, \
     .title={u"Test details",u"测试详情"}, .icon=S5M2_ICON_CHIP, \
     .summary=S5M2_OSD_SUMMARY_VALUE, .reset=&reset}, \
    {.category=cat, .order=10, .kind=S5M2_OSD_INLINE, .first=0, .count=2, \
     .styles=styles, .style_count=2}

static const struct s5m2_osd_mount menu[] = {
    TEST_GROUP(S5M2_OSD_EXTENSIONS), TEST_GROUP(S5M2_OSD_DISPLAY),
    TEST_GROUP(S5M2_OSD_SHOOT), TEST_GROUP(S5M2_OSD_QUALITY)
};

int mod_main(const struct s5m2_core_api *api)
{
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 8 ||
        !api->osd_register_page || api->osd_register_page(&page)) return -1;
    if (api->api_ver < 11 || !api->osd_mount) return 0;
    return api->osd_mount(menu,sizeof(menu)/sizeof(menu[0]));
}
