/* mods/photo_style_mgr/ps_mgr_api.h -- S5M2 Photo Style Manager (PS_MGR.LMD) L3 Service ABI.
 *
 * PS_MGR.LMD is the single firmware-patching owner for the S5M2 V3.7 Photo Style
 * subsystem (05/06/07/12 tables, P1.2 function hooks, dynamic code-cave dispatch,
 * OpenVG fmt=11 glyph registry, and Core ABI v6 Guarded-Setting persistence).
 *
 * Consumer style plugins (CINEA2.LMD, LOGC3.LMD, ...) become pure declarative descriptors
 * passed to ps_mgr->register_style(&desc) discovered via api->service_get("ps_mgr").
 *
 * Constraints: 8-byte aligned pointer fields so LMOD v2 R_AARCH64_ABS64 relocs stay valid.
 */
#ifndef S5M2_PS_MGR_API_H
#define S5M2_PS_MGR_API_H

#include "../sd_loader/core_api.h"

#define S5M2_PS_MGR_SERVICE_NAME "ps_mgr"
#define S5M2_PS_MGR_MAGIC        0x474D5350u /* "PSMG" */
#define S5M2_PS_MGR_API_VER      2u
#define S5M2_PS_MAX_STYLES       8u

#define S5M2_PS_FLAG_CINELIKE_DR     (1u << 0)
#define S5M2_PS_FLAG_EXCLUDE_HLG     (1u << 1)
#define S5M2_PS_FLAG_VLOG_FAMILY     (1u << 2)
#define S5M2_PS_FLAG_BYPASS_SHOW_BIT (1u << 3)
#define S5M2_PS_FLAG_R2Y_PATH_V2     (1u << 4)
#define S5M2_PS_FLAG_R2Y_PATH_VLOG   (1u << 5)
#define S5M2_PS_FLAG_INSERT_BEFORE   (1u << 6)

#define S5M2_PS_FLAG_PATHB_LUT       (1u << 7)
#define S5M2_PS_FLAG_LOG_PARAMS      (1u << 8)

/* The child dedicates its Core rollback ledger to this one descriptor. */
#define S5M2_PS_FLAG_DEDICATED_OWNER (1u << 9)

#define S5M2_PS_TONE_NONE            0u
#define S5M2_PS_TONE_4LEVEL_CINELIKE 1u
#define S5M2_PS_TONE_SINGLE_LOG      2u

struct s5m2_ps_icon_desc {
    u16 w;
    u16 h;
    u16 ncmds;
    u16 ncoords;
    u64 color_id;
    const u8 *cmds;
    const u32 *coords;
};

struct s5m2_ps_title_desc {
    const u16 *pool;
    const u16 *lang_off;   /* optional 29-entry table; NULL for universal title */
    const u16 *lang_len;   /* optional 29-entry table; NULL uses universal_len */
    u16 universal_len;
    u16 pad0;
    u32 pad1;
};

struct s5m2_ps_tone_desc {
    u32 mode;              /* S5M2_PS_TONE_* */
    u16 curve_size;        /* 0xD0 */
    u16 curve_count;
    const u8 *curves_blob;
    const signed char *tone_map_4x8; /* 4x8 indices for 4LEVEL, else NULL */
};

struct s5m2_ps_pedestal_desc {
    u16 enable;
    u16 w0;
    u16 w1;
    u16 w2;
};

struct s5m2_ps_desc {
    u32 struct_size;
    u16 style_id;
    u16 exif_code;
    u16 elig_proxy_id;
    u16 anchor_style_id;
    u16 parent_template_id;
    u16 tone_map_idx;      /* 0 -> defaults to style_id - 1 */
    u32 flags;

    u16 rid_title;
    u16 rid_small;
    u16 rid_large;
    u16 rid_qmenu;         /* 0 -> reuse rid_small */

    u16 gid_small;
    u16 gid_small_fr;      /* 0 -> none */
    u16 gid_large;
    u16 gid_large_fr;      /* 0 -> none */
    u16 gid_qmenu;         /* 0 -> none */
    u16 exp_shift_ev;      /* 0 -> none */
    struct s5m2_ps_pedestal_desc pedestal;
    u16 r2y_blk_offset;    /* 0 -> stock; non-zero -> Full Range mode=2 + 10-bit black level (e.g. 0x5F = 95) */
    u16 r2y_blk_pad0;
    u32 r2y_pathb_cache_id; /* stable asset identity, independent of color table slot */

    u64 r2y_lut_size;
    const u8 *r2y_lut_17;
    const u8 *color_rec_424; /* optional 0x424 color table record */
    const char *log_name;

    struct s5m2_ps_title_desc title;
    struct s5m2_ps_tone_desc tone;
    struct s5m2_ps_icon_desc icon_small;
    struct s5m2_ps_icon_desc icon_large;
    struct s5m2_ps_icon_desc icon_qmenu; /* w==0 -> reuse icon_small */
};

struct s5m2_ps_mgr_api {
    u32 magic;
    u32 api_ver;
    int (*register_style)(const struct s5m2_ps_desc *desc);
    void (*detach_style)(const struct s5m2_ps_desc *desc, u32 owner);
};

#endif /* S5M2_PS_MGR_API_H */
