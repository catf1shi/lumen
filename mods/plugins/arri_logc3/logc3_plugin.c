/* mods/arri_logc3/logc3_plugin.c -- Declarative L3 Plugin for ARRI LogC3.
 *
 * Deployed on SD card at \LUMIX\MODS\LOGC3.LMD (LMOD v2 relocatable by default)
 * and listed after PS_MGR.LMD in \LUMIX\MODS\LIST.TXT. Delegates all firmware hooks,
 * shared UI/ISP table updates, OpenVG glyph registration, and ABI v6 Guarded-Setting
 * persistence to PS_MGR.LMD via Core ABI v7 service_get("ps_mgr").
 *
 * Constraints (enforced by tools/build_lmod.py):
 *   - Freestanding AArch64 C, -mstrict-align, -fno-builtin, zero FP/SIMD/LSE
 */
#include "../../sd_loader/core_api.h"
#include "../../photo_style_mgr/ps_mgr_api.h"
#include "logc3_assets.h"

static const struct s5m2_ps_desc k_logc3_desc = {
    .struct_size = (u32)sizeof(struct s5m2_ps_desc),
    .style_id = 0x001Fu,
    .exif_code = 0x0017u,
    .elig_proxy_id = 0x000Fu,
    .anchor_style_id = 0x000Au,
    .parent_template_id = 0x000Au,
    .tone_map_idx = 0x001Eu,
    .flags = S5M2_PS_FLAG_DEDICATED_OWNER | S5M2_PS_FLAG_PATHB_LUT | S5M2_PS_FLAG_LOG_PARAMS |
             S5M2_PS_FLAG_VLOG_FAMILY | S5M2_PS_FLAG_BYPASS_SHOW_BIT |
             S5M2_PS_FLAG_R2Y_PATH_VLOG,

    .rid_title = 0x081Bu,
    .rid_small = 0x35ABu,
    .rid_large = 0x35AAu,
    .rid_qmenu = 0u,

    .gid_small = 0x1328u,
    .gid_small_fr = 0u,
    .gid_large = 0x1327u,
    .gid_large_fr = 0u,
    .gid_qmenu = 0u,
    .exp_shift_ev = 0x022Bu,
    .pedestal = { 1u, 0x0331u, 0x00DCu, 0x0040u },
    .r2y_blk_offset = 0x005Fu,
    .r2y_blk_pad0 = 0u,
    .r2y_pathb_cache_id = 0x10014u,

    .r2y_lut_size = LOGC3_CUBE_SIZE,
    .r2y_lut_17 = k_logc3_cube,
    .color_rec_424 = k_logc3_color_rec,
    .log_name = "logc3 restored 0x1f",

    .title = {
        .pool = k_logc3_title,
        .lang_off = 0,
        .lang_len = 0,
        .universal_len = LOGC3_TITLE_LEN,
        .pad0 = 0u,
        .pad1 = 0u,
    },
    .tone = {
        .mode = S5M2_PS_TONE_SINGLE_LOG,
        .curve_size = LOGC3_TONE_CURVE_SIZE,
        .curve_count = 1u,
        .curves_blob = k_logc3_tone_curve,
        .tone_map_4x8 = 0,
    },
    .icon_small = {
        .w = LOGC3_SM_W, .h = LOGC3_SM_H,
        .ncmds = LOGC3_SM_NCMDS, .ncoords = LOGC3_SM_NCOORDS,
        .color_id = LOGC3_SM_COLOR,
        .cmds = k_icon_sm_cmds, .coords = k_icon_sm_coords,
    },
    .icon_large = {
        .w = LOGC3_LG_W, .h = LOGC3_LG_H,
        .ncmds = LOGC3_LG_NCMDS, .ncoords = LOGC3_LG_NCOORDS,
        .color_id = LOGC3_LG_COLOR,
        .cmds = k_icon_lg_cmds, .coords = k_icon_lg_coords,
    },
    .icon_qmenu = {
        .w = 0u, .h = 0u, .ncmds = 0u, .ncoords = 0u,
        .color_id = 0ULL, .cmds = 0, .coords = 0,
    },
};

static const struct s5m2_core_api *core;
static u32 owner;

static void on_deinit(u32 reason)
{
    if (reason == S5M2_DEINIT_UNLOAD) {
        const struct s5m2_ps_mgr_api *mgr = core->service_get(S5M2_PS_MGR_SERVICE_NAME);
        if (mgr && mgr->magic == S5M2_PS_MGR_MAGIC && mgr->api_ver >= S5M2_PS_MGR_API_VER)
            mgr->detach_style(&k_logc3_desc, owner);
    }
}

int mod_main(const struct s5m2_core_api *api)
{
    const struct s5m2_ps_mgr_api *mgr;
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 7u || !api->service_get)
        return -1;
    mgr = (const struct s5m2_ps_mgr_api *)api->service_get(S5M2_PS_MGR_SERVICE_NAME);
    if (!mgr || mgr->magic != S5M2_PS_MGR_MAGIC || mgr->api_ver < S5M2_PS_MGR_API_VER || !mgr->register_style)
        return -2;
    core = api;
    owner = api->owner_slot;
    if (!api->register_deinit || api->register_deinit(on_deinit) != 0)
        return -3;
    return mgr->register_style(&k_logc3_desc);
}
