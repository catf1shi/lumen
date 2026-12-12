/* mods/cinelike_a2/cinea2_plugin.c -- Declarative L3 Plugin for CineLike A2.
 *
 * Deployed on SD card at \LUMIX\MODS\CINEA2.LMD (LMOD v2 relocatable by default)
 * and listed after PS_MGR.LMD in \LUMIX\MODS\LIST.TXT. Delegates all firmware hooks,
 * shared UI/ISP table updates, OpenVG glyph registration, and ABI v6 Guarded-Setting
 * persistence to PS_MGR.LMD via Core ABI v7 service_get("ps_mgr").
 *
 * Constraints (enforced by tools/build_lmod.py):
 *   - Freestanding AArch64 C, -mstrict-align, -fno-builtin, zero FP/SIMD/LSE
 */
#include "../../sd_loader/core_api.h"
#include "../../photo_style_mgr/ps_mgr_api.h"
#include "cinea2_assets.h"

static const struct s5m2_ps_desc k_cinea2_desc = {
    .struct_size = (u32)sizeof(struct s5m2_ps_desc),
    .style_id = 0x001Du,
    .exif_code = 0x0018u,
    .elig_proxy_id = 0x000Fu,
    .anchor_style_id = 0x000Fu,
    .parent_template_id = 0x000Fu,
    .tone_map_idx = 0x001Cu,
    .flags = S5M2_PS_FLAG_DEDICATED_OWNER | S5M2_PS_FLAG_PATHB_LUT | S5M2_PS_FLAG_CINELIKE_DR | S5M2_PS_FLAG_EXCLUDE_HLG |
             S5M2_PS_FLAG_R2Y_PATH_V2 | S5M2_PS_FLAG_INSERT_BEFORE,

    .rid_title = 0x0DACu,
    .rid_small = 0x14B8u,
    .rid_large = 0x14B5u,
    .rid_qmenu = 0x153Du,

    .gid_small = 0x1139u,
    .gid_small_fr = 0x11CBu,
    .gid_large = 0x10F9u,
    .gid_large_fr = 0x11C5u,
    .gid_qmenu = 0x1555u,
    .exp_shift_ev = 0x0100u,
    .pedestal = { 0u, 0u, 0u, 0u },
    .r2y_blk_offset = 0x0010u,
    .r2y_blk_pad0 = 0u,
    .r2y_pathb_cache_id = 0x10013u,

    .r2y_lut_size = A2_CUBE_SIZE,
    .r2y_lut_17 = k_a2_cube,
    .color_rec_424 = k_a2_color_rec,
    .log_name = "cinea2 restored 0x1d",

    .title = {
        .pool = k_a2_titles_pool,
        .lang_off = k_a2_lang_off,
        .lang_len = k_a2_lang_len,
        .universal_len = 0u,
        .pad0 = 0u,
        .pad1 = 0u,
    },
    .tone = {
        .mode = S5M2_PS_TONE_4LEVEL_CINELIKE,
        .curve_size = A2_TONE_CURVE_SIZE,
        .curve_count = A2_TONE_CURVE_COUNT,
        .curves_blob = k_a2_tone_curves,
        .tone_map_4x8 = &k_a2_tone_map[0][0],
    },
    .icon_small = {
        .w = A2_SM_W, .h = A2_SM_H,
        .ncmds = A2_SM_NCMDS, .ncoords = A2_SM_NCOORDS,
        .color_id = A2_SM_COLOR,
        .cmds = k_icon_sm_cmds, .coords = k_icon_sm_coords,
    },
    .icon_large = {
        .w = A2_LG_W, .h = A2_LG_H,
        .ncmds = A2_LG_NCMDS, .ncoords = A2_LG_NCOORDS,
        .color_id = A2_LG_COLOR,
        .cmds = k_icon_lg_cmds, .coords = k_icon_lg_coords,
    },
    .icon_qmenu = {
        .w = A2_QM_W, .h = A2_QM_H,
        .ncmds = A2_QM_NCMDS, .ncoords = A2_QM_NCOORDS,
        .color_id = A2_QM_COLOR,
        .cmds = k_icon_qm_cmds, .coords = k_icon_qm_coords,
    },
};

static const struct s5m2_core_api *core;
static u32 owner;

static void on_deinit(u32 reason)
{
    if (reason == S5M2_DEINIT_UNLOAD) {
        const struct s5m2_ps_mgr_api *mgr = core->service_get(S5M2_PS_MGR_SERVICE_NAME);
        if (mgr && mgr->magic == S5M2_PS_MGR_MAGIC && mgr->api_ver >= S5M2_PS_MGR_API_VER)
            mgr->detach_style(&k_cinea2_desc, owner);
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
    return mgr->register_style(&k_cinea2_desc);
}
