/* mods/sd_loader/core_api.h -- S5M2 V3.7 L2 Core Runtime & L3 Plugin ABI.
 *
 * Memory layout in Tier-2 continuous RWX DRAM (VA 0x1_02A0_0000..0x1_02BE_0000,
 * mapped to PA 0x4_02A0_0000..0x4_02BE_0000 between rfs2 and Linux RAM):
 *   0x102A00000 .. 0x102A3FFFF  (256 KiB)  L2 Core (LUMEN.LMD, Slot 4)
 *   0x102A40000 .. 0x102A43FFF  ( 16 KiB)  Core Ledger (S5M2_LEDGER_VA)
 *   0x102A44000 .. 0x102A4FFFF  ( 48 KiB)  Write-once immutable persist area
 *   0x102A50000 .. 0x102A54FFF  ( 20 KiB)  Managed Heap Metadata ('S5HP')
 *   0x102A55000 .. 0x102A5FFFF  ( 44 KiB)  Resident Core Runtime ('S5CR': Arena + RB + Deinit)
 *   0x102A60000 .. 0x102A9FFFF  (256 KiB)  L3 Code Arena Seg 0 (also legacy Slot 5..8)
 *   0x102AA0000 .. 0x102ADFFFF  (256 KiB)  Core I/O & KV wire staging buffer
 *   0x102AE0000 .. 0x102BDFFFF  (  1 MiB)  L3 Code Arena Seg 1 (also legacy Slot 9..12)
 *   0x102BE0000 .. 0x102BEFFFF  ( 64 KiB)  Hook Engine & Cave Allocator ('S5HK')
 *   0x102BF0000 .. 0x102BFFFFF  ( 64 KiB)  Tier-2 AArch64 Hook Trampoline Pool
 *   0x102C00000 .. 0x102C1FFFF  (128 KiB)  Resident OSD / UI State & Tables ('S5UI')
 */
#ifndef S5M2_CORE_API_H
#define S5M2_CORE_API_H

#include "lmod_api.h"

#define S5M2_CORE_VA       0x102A00000ULL
#define S5M2_CORE_CAP      262144u

#define S5M2_LEDGER_VA     0x102A40000ULL
#define S5M2_LEDGER_MAGIC  0x474C4B44u /* "DKLG" */

#define S5M2_PERSIST_VA    0x102A44000ULL
#define S5M2_PERSIST_SIZE  49152u

#define S5M2_HEAP_META_VA   0x102A50000ULL
#define S5M2_HEAP_META_SIZE 20480u
#define S5M2_HEAP_ZERO      1u

#define S5M2_CORE_RT_VA     0x102A55000ULL
#define S5M2_CORE_RT_SIZE   0xB000u /* 44 KiB */

#define S5M2_CORE_IO_VA    0x102AA0000ULL
#define S5M2_CORE_IO_SIZE  262144u

#define S5M2_PSLOT_BASE    0x102A60000ULL
#define S5M2_PSLOT_SIZE    65536u
#define S5M2_PSLOT_COUNT   4u

#define S5M2_LSLOT_BASE    0x102AE0000ULL
#define S5M2_LSLOT_SIZE    262144u
#define S5M2_LSLOT_COUNT   4u

#define S5M2_HOOK_STATE_VA   0x102BE0000ULL
#define S5M2_HOOK_STATE_SIZE 65536u
#define S5M2_HOOK_TRAMP_VA   0x102BF0000ULL
#define S5M2_HOOK_TRAMP_SIZE 65536u

#define S5M2_UI_STATE_VA     0x102C00000ULL
#define S5M2_UI_STATE_SIZE   131072u
#define S5M2_UI_MAGIC        0x49553553u /* "S5UI" */
#define S5M2_OWNER_CORE      0xFEu

#define S5M2_CORE_API_MAGIC 0x43415049u /* "CAPI" */
#define S5M2_CORE_API_VER   11u
#define S5M2_CORE_MAX_PLUGINS 16u
#define S5M2_CORE_MAX_GSETS   64u
#define S5M2_CORE_MAX_SERVICES 16u

#define S5M2_OSD_MAX_PAGES    8u
#define S5M2_OSD_MAX_HUDS     8u
#define S5M2_OSD_ACT_TOGGLE   1u
#define S5M2_OSD_ACT_QUICK    2u
#define S5M2_OSD_ACT_RESET    3u
#define S5M2_OSD_ACT_RESET_PAGE 4u /* keep independently placed settings */
#define S5M2_OSD_ACT_MODE_CHANGED 5u /* opt-in mode edge, outside rendering */

/* ABI v11. The four categories are fixed. Display order is local to the
 * category, ascending, with ties allowed (owner, then declaration order).
 * No page, row index, title or order value is reserved for any provider. */
enum s5m2_osd_category {
    S5M2_OSD_QUALITY, S5M2_OSD_SHOOT, S5M2_OSD_DISPLAY, S5M2_OSD_EXTENSIONS,
    S5M2_OSD_CATEGORY_COUNT
};
enum s5m2_osd_icon {
    S5M2_ICON_NONE, S5M2_ICON_IRIS, S5M2_ICON_CAMERA, S5M2_ICON_DISPLAY, S5M2_ICON_GRID,
    S5M2_ICON_ADJUST, S5M2_ICON_BASIC, S5M2_ICON_CHIP, S5M2_ICON_SHIELD, S5M2_ICON_FLASH,
    S5M2_ICON_SOUND, S5M2_ICON_TIMER, S5M2_ICON_SPEED, S5M2_ICON_LINK, S5M2_ICON_BURST,
    S5M2_ICON_THEME, S5M2_ICON_CARD, S5M2_ICON_PULSE, S5M2_ICON_RESET, S5M2_ICON_POWER,
    S5M2_ICON_LOCK, S5M2_ICON_COLOR, S5M2_ICON_VIDEO, S5M2_ICON_BACK, S5M2_ICON_RIGHT,
    S5M2_ICON_DOWN, S5M2_ICON_CHECK, S5M2_ICON_BRAND, S5M2_ICON_COUNT
};
enum s5m2_osd_mount_kind { S5M2_OSD_INLINE, S5M2_OSD_SUBPAGE };
enum s5m2_osd_summary {
    S5M2_OSD_SUMMARY_NONE, S5M2_OSD_SUMMARY_VALUE, /* first row's live value */
    S5M2_OSD_SUMMARY_METER                       /* count active children */
};
enum s5m2_osd_layout { S5M2_OSD_AUTO, S5M2_OSD_SEGMENTS, S5M2_OSD_WIDE };
#define S5M2_OSD_MODE_EDGE  1u /* call on_action(first, MODE_CHANGED) once per owner */
#define S5M2_OSD_HEADING    2u /* use the provider's tab_title as category heading */
#define S5M2_OSD_MAX_MOUNTS 12u /* per registered page */
#define S5M2_OSD_MAX_ROWS   255u /* per category or mounted subpage */

struct s5m2_osd_row_style {
    u8 icon, layout;
};
struct s5m2_osd_reset {
    const u16 *prompt[2], *detail[2]; /* English, Chinese (optional) */
};
struct s5m2_osd_mount {
    u8 category, kind;
    u16 order, first, count;  /* contiguous range in the owner's registered page */
    u8 icon, layout;          /* entry icon / default inline style */
    u8 summary, flags;
    u8 disabled_kind;         /* INFO or TOGGLE when a dependency is absent */
    u16 style_count;          /* zero, or count styles indexed relative to first */
    const struct s5m2_osd_row_style *styles;
    const u16 *title[2];      /* subpage title or optional single-row override */
    const u16 *note[2];       /* optional second line on the category row */
    const struct s5m2_osd_reset *reset; /* DISP on subpage, or category for inline */
    const char *requires_plugin; /* optional lowercase file stem, checked in ledger */
};

/* on_action(row, SELECT + index) commits one candidate. */
#define S5M2_OSD_ACT_SELECT   0x100u
#define S5M2_OSD_VAL_INFO     0u
#define S5M2_OSD_VAL_TOGGLE   1u
#define S5M2_OSD_VAL_PRESET   2u
#define S5M2_OSD_VAL_ACTION   3u
/* Legacy badge IDs are metadata. Lumen draws all states in neutral gray. */
#define S5M2_OSD_BADGE_CYAN   0u
#define S5M2_OSD_BADGE_GREEN  1u
#define S5M2_OSD_BADGE_AMBER  2u
#define S5M2_OSD_BADGE_RED    3u

/* OpenVG RRGGBBAA. Keep alpha separate for the LiveView opt-in marker. */
#define S5M2_OSD_GRAY(level, alpha) ((level) * 0x01010100u | (alpha))
#define S5M2_HUD_DOT(alpha) S5M2_OSD_GRAY(0xed, alpha)
#define S5M2_HUD_TEXT       S5M2_OSD_GRAY(0xf6, 0xff)
#define S5M2_HUD_MUTED      S5M2_OSD_GRAY(0xc0, 0xff)

#define S5M2_GS_FLAG_RESTORE_ON_BOOT (1u << 0)
#define S5M2_GS_FLAG_LIVE_ONLY       (1u << 1)
#define S5M2_GS_RESTORED             1
#define S5M2_GS_OK                   0

#define S5M2_PLG_REC_ONESHOT_DONE (1u << 0)
#define S5M2_PLG_REC_CORE         (1u << 1)
#define S5M2_PLG_REC_DESIRED_OFF  (1u << 2)

#define S5M2_HOOK_OK            0
#define S5M2_HOOK_ERR_ARG      (-1)
#define S5M2_HOOK_ERR_GUARDED  (-2)
#define S5M2_HOOK_ERR_FULL     (-3)
#define S5M2_HOOK_ERR_KIND     (-4)
#define S5M2_HOOK_ERR_UNSAFE   (-5)
#define S5M2_HOOK_ERR_DUP      (-6)
#define S5M2_HOOK_ERR_RANGE    (-7)
#define S5M2_HOOK_ERR_NOT_FOUND (-8)
#define S5M2_HOOK_ERR_STATE    (-9)

#define S5M2_COMP_ANY            0u
#define S5M2_COMP_05_PROGRAM     1u
#define S5M2_COMP_06_COMPRESS_PR 2u
#define S5M2_COMP_07_POSTBOOT1   3u
#define S5M2_COMP_27_OSDDATA     4u

#define S5M2_DEINIT_UNLOAD    0u
#define S5M2_DEINIT_POWER_OFF 1u
#define S5M2_DEINIT_PRE_FLUSH 2u

#define S5M2_PLG_OK        0u
#define S5M2_PLG_ERR_OPEN  1u
#define S5M2_PLG_ERR_SIZE  2u
#define S5M2_PLG_ERR_HDR   3u
#define S5M2_PLG_ERR_CRC   4u
#define S5M2_PLG_ERR_SLOT  5u
#define S5M2_PLG_ERR_INIT  6u
#define S5M2_PLG_DISABLED  7u

struct s5m2_core_plugin_record {
    char name[16];
    u64 load_va;
    u32 code_size;
    u32 crc32;
    int init_rc;
    u8 status;
    u8 reserved[3];
    u32 patches_applied;
};

struct s5m2_heap_stats {
    u64 slab_va;
    u64 slab_pa;
    u64 slab_size;
    u64 used_bytes;
    u64 peak_bytes;
    u64 largest_free;
    u64 smu_id;
    u32 active_blocks;
    u32 free_blocks;
    u32 reused_count;
    u32 reserved;
};

struct s5m2_insn_fp {
    u64 va;
    u32 expected_insn;
    u32 mask;
};

struct s5m2_hook_stats {
    u32 active_sites;
    u32 active_nodes;
    u32 cave_regions;
    u32 cave_chunks_used;
    u32 cave_bytes_used;
    u32 hook_installs;
    u32 hook_removes;
    u32 rejected_unsafe;
    u32 rejected_guarded;
    u32 reserved;
};

struct s5m2_guarded_setting {
    const char *kv_key;     /* unique key inside plugin namespace (max 15 chars, "gs_*") */
    u64 eep_va;             /* persisted eep_ow VA (0 if LIVE_ONLY) */
    u64 live_va;            /* live g_settings VA (0 if none) */
    u16 width;              /* 1, 2, or 4 bytes */
    u16 preserve_mask;      /* bits preserved on write & masked out on compare */
    u32 custom_val;         /* plugin custom enum/ID */
    u32 fallback_val;       /* stock safe fallback value */
    u32 flags;              /* S5M2_GS_FLAG_* */
};

struct s5m2_core_ledger {
    u32 magic;           /* S5M2_LEDGER_MAGIC */
    u32 core_ver;        /* 1 */
    u32 list_found;      /* 1 if LIST.TXT opened */
    u32 listed_count;    /* valid plugin filenames parsed */
    u32 loaded_count;    /* plugins whose mod_main returned 0 */
    u32 failed_count;    /* listed plugins that failed */
    u32 kv_active_slot;  /* 0=none, 1=A, 2=B */
    u32 kv_generation;   /* active KV generation */
    u32 kv_flush_count;  /* successful KV flushes */
    u32 kv_pruned_mods;  /* disabled namespaces scrubbed at boot */
    u32 rollback_used;   /* active patch rollback entries */
    u32 backup_used;     /* bytes used in patch backup pool */
    char log[256];
    struct s5m2_core_plugin_record records[S5M2_CORE_MAX_PLUGINS];
    u64 heap_slab_va;
    u64 heap_slab_pa;
    u64 heap_slab_size;
    u64 heap_used_bytes;
    u32 heap_active_blocks;
    u32 heap_reused_count;
    /* ABI v4: Warm power-off self-cleanup & LMOD v2 code arena observability */
    u32 pwroff_hook_installed;
    u32 pwroff_calls;
    u32 pwroff_last_mode;
    u32 pwroff_deinit_ran;
    u32 pwroff_rolled_patches;
    u32 pwroff_heap_freed;
    u32 arena_used_bytes;
    u32 arena_active_blocks;
    /* ABI v5: Chained hook engine, cave allocator, and One-Shot telemetry */
    u32 hook_active_sites;
    u32 hook_active_nodes;
    u32 cave_chunks_used;
    u32 cave_bytes_used;
    u32 oneshot_reclaimed;
    u32 pwroff_hooks_removed;
    /* ABI v6: Guarded-Setting auto-memory & EEPROM safety telemetry */
    u32 gset_count;
    u32 gset_restored;
    u32 gset_synced;
    u32 gset_reverted;
    /* ABI v8: Built-in OSD menu, native Fn injection & Viewfinder HUD telemetry */
    u32 ui_hooks_installed;
    u32 ui_fn_injected;
    u32 ui_pages_count;
    u32 ui_open;
    u32 ui_frames_drawn;
    u32 ui_keys_intercepted;
    u32 ui_fn_triggers;
    u32 ui_diag_active;
};

struct s5m2_osd_item_view {
    const u16 *name_u16;
    const u16 *badge_u16;
    const u16 *val_u16;
    const u16 *desc_u16;
    const u16 *meta_u16;
    u8 badge_color;
    u8 val_kind;
    u8 is_on;
    u8 is_warn;
    /* ABI v9. Core zeroes the view before get_item, including for v8 plugins. */
    u32 option_count;
    u32 current_option; /* option_count when the row shows a custom combination */
    const u16 *const *options; /* immutable for the duration of each callback/frame */
};

struct s5m2_osd_page_desc {
    const u16 *tab_title;
    const u16 *tab_sub;
    u32 (*get_count)(void);
    int (*get_item)(u32 idx, struct s5m2_osd_item_view *out);
    int (*on_action)(u32 idx, u32 action_kind);
    u32 (*get_active_count)(void);
    void (*get_status_pill)(u16 *out_u16, u32 max_chars, u32 *out_rgba);
};

struct s5m2_osd_hud_desc {
    int (*format_hud)(u16 *out_u16, u32 max_chars, u32 *out_dot_rgba, u32 *out_text_rgba);
};

typedef void (*s5m2_deinit_fn)(u32 reason);

struct s5m2_osd_placement; /* opaque, retired v10 ABI */

struct s5m2_core_api {
    u32 magic;          /* S5M2_CORE_API_MAGIC */
    u32 api_ver;        /* S5M2_CORE_API_VER */
    u32 fw_ver;         /* LMOD_TARGET_FW (0x0374) */
    u32 owner_slot;
    u64 persist_va;
    u32 persist_size;
    u32 reserved0;

    /* Guarded memory patching with redline firewall & per-plugin rollback */
    int  (*patch_bytes)(u64 va, const void *expect, const void *newb, u32 len);
    int  (*patch_zero_fill)(u64 va, const void *newb, u32 len);
    int  (*patch_u32)(u64 va, u32 expect_orig, u32 new_val);
    int  (*patch_u16)(u64 va, u16 expect_orig, u16 new_val);
    int  (*patch_u8)(u64 va, u8 expect_orig, u8 new_val);
    int  (*rollback_owner)(u32 owner_slot);

    /* AArch64 multi-core cache maintenance */
    void (*flush_icache)(const void *va, u32 len);
    void (*clean_dcache)(const void *va, u32 len);

    /* RTOS DFS file helpers */
    int  (*file_read)(const char *path, void *dst, u32 max_len, u32 *out_len);
    int  (*file_write)(const char *path, const void *src, u32 len);

    /* Diagnostics & GPIO */
    void (*log_line)(const char *msg);
    u32  (*get_gpio_keys)(void);

    /* SD card A/B ping-pong KV (namespaced to current plugin) */
    int  (*kv_get_u32)(const char *key, u32 *out_val);
    int  (*kv_set_u32)(const char *key, u32 val);
    int  (*kv_flush)(void);

    /* ABI v3: Managed wholesale DRAM heap backed by RTOS SMU */
    void *(*heap_alloc)(u64 size, u32 flags);
    int   (*heap_free)(void *ptr);
    u32   (*heap_free_owner)(u32 owner_slot);
    int   (*heap_get_stats)(struct s5m2_heap_stats *out);

    /* ABI v4: Power-off / hot-unload deinit callback */
    int   (*register_deinit)(s5m2_deinit_fn fn);

    /* ABI v5: AArch64 chained dynamic hooks, 06 cave allocator & pre-flight verifier */
    int   (*hook_inline)(u64 target_va, void *handler, u32 *out_handle, void **out_next);
    int   (*hook_bl)(u64 bl_site_va, void *handler, u32 *out_handle, void **out_next);
    int   (*hook_remove)(u32 handle);
    u32   (*hook_remove_owner)(u32 owner_slot);
    int   (*hook_get_stats)(struct s5m2_hook_stats *out);
    u64   (*cave_alloc)(u32 size, u64 near_va);
    int   (*cave_free)(u64 cave_va);
    int   (*get_component_range)(u32 comp_id, u64 *out_base, u32 *out_size);
    int   (*verify_fingerprints)(u32 comp_id, const struct s5m2_insn_fp *fps, u32 count);

    /* ABI v6: Guarded-Setting Standard (runtime KV sync + pre-flush revert + boot auto-restore) */
    int   (*kv_get_u32_ns)(const char *ns, const char *key, u32 *out_val);
    int   (*kv_set_u32_ns)(const char *ns, const char *key, u32 val);
    int   (*register_guarded_setting)(const struct s5m2_guarded_setting *desc);
    int   (*guarded_setting_sync)(const char *ns);

    /* ABI v7: Inter-plugin service registry */
    int   (*service_register)(const char *name, void *ptr);
    void *(*service_get)(const char *name);

    /* ABI v8: Stage-2 Core built-in OSD menu, Viewfinder HUD & diagnostics */
    int   (*osd_register_page)(const struct s5m2_osd_page_desc *desc);
    int   (*osd_register_hud)(const struct s5m2_osd_hud_desc *desc);
    void  (*osd_report_error)(const u16 *title_u16, u64 va, u32 expect_val, u32 actual_val, int rc);
    void  (*osd_clear_error)(void);
    int   (*osd_is_open)(void);
    void  (*osd_set_open)(int open);

    /* Reserved v10 offset. Old binaries retain their registered page. */
    int   (*osd_place_rows)(const struct s5m2_osd_placement *items, u32 count);

    /* ABI v11. After osd_register_page in mod_main. Replace all mounts of
     * this owner together. Descriptors are copied, referenced data must stay
     * immutable and resident until unload. (NULL, 0) restores Extensions. */
    int   (*osd_mount)(const struct s5m2_osd_mount *items, u32 count);
};

typedef int (*s5m2_plugin_entry_fn)(const struct s5m2_core_api *api);

#endif /* S5M2_CORE_API_H */
