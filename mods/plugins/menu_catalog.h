/* Optional presentation data for the bundled SD set. A disabled, missing or
 * failed plugin cannot register callbacks. These rows are read-only and never
 * bind a provider, reserve an order number or describe a live page. Additional
 * plugins need no catalog entry. */
#ifndef S5M2_MENU_CATALOG_H
#define S5M2_MENU_CATALOG_H

static const struct {
    const char *stem;
    const u16 *name;
    u8 icon;
} ui_module_labels[] = {
    {"cinea2", u"CineLike A2", S5M2_ICON_COLOR},
    {"logc3", u"ARRI LogC3", S5M2_ICON_COLOR},
    {"lite60", u"MP4 Lite 4K60", S5M2_ICON_VIDEO},
    {"ispclean", u"ISP Clean", S5M2_ICON_IRIS},
    {"flshfst", u"Flash Fast", S5M2_ICON_FLASH},
    {"shutter", u"Shutter Sound", S5M2_ICON_SOUND}
};

static const struct s5m2_osd_mount ui_offline[] = {
    {.requires_plugin="ispclean", .category=S5M2_OSD_QUALITY, .order=100,
     .flags=S5M2_OSD_HEADING, .icon=S5M2_ICON_POWER, .title={u"ISP Clean"}},
    {.requires_plugin="flshfst", .category=S5M2_OSD_SHOOT, .order=100,
     .icon=S5M2_ICON_FLASH, .title={u"Flash Fast",u"闪光提速"}},
    {.requires_plugin="shutter", .category=S5M2_OSD_SHOOT, .order=200,
     .icon=S5M2_ICON_SOUND, .title={u"Shutter sound",u"自定义快门声"}},
    {.requires_plugin="ispclean", .category=S5M2_OSD_SHOOT, .order=300,
     .icon=S5M2_ICON_TIMER, .title={u"Remove 6K time limit",u"解除 6K 录制时限"}},
    {.requires_plugin="flshfst", .category=S5M2_OSD_DISPLAY, .order=100,
     .icon=S5M2_ICON_BURST, .title={u"Burst HUD",u"连拍帧率显示"},
     .disabled_kind=S5M2_OSD_VAL_TOGGLE}
};

#endif
