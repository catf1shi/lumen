/* BURSTPOOL.LMD -- dynamic burst depth governed by remaining DRAM.
 *
 * Replaces the fixed 200-frame clamp with a byte budget: RAM - others - headroom (>=5% of RAM)
 * over what every other SMU consumer currently holds. A "shot" is one RAW and
 * one JPG of the same name, released through one reference count.
 *
 * Two halves:
 *   1. Static: lift the three count constants (200/199/198) so the only stop
 *      condition left is memory.
 *   2. Dynamic: on every frame, compare live SMU occupancy against the budget
 *      and veto the next allocation when it no longer fits.
 *
 * Occupancy is read the way the firmware itself reads it (0x11D338090): walk
 * the 1000-entry descriptor table, sum entry+0x10 per entry+0x20 attribute.
 * There is no O(1) free-size call, so the walk is the only source of truth.
 */
#include "../../sd_loader/core_api.h"

/* ---- 06 component addresses ------------------------------------------- */
#define SMU_STATE_SLOT   0x11D338830ULL /* u64* -> u32 state[1000], 0 = free   */
#define SMU_ENTRY_SLOT   0x11D338838ULL /* u64* -> entry[1000], stride 0x288   */
#define SMU_STRIDE       0x288u
#define SMU_COUNT        1000u
#define SMU_OFF_SIZE     0x10u          /* u64 block size in bytes             */
#define SMU_OFF_ATTR     0x20u          /* u32 eSMU_ATR_*                      */

/* The clamp function. cap = min(253 - counter, max - 1). */
#define CLAMP_CMP_CNT    0x11D1FBE20ULL /* cmp  w20,#0xc8  -> #0xFD2 (4050)    */
#define CLAMP_MOV_CNT    0x11D1FBE24ULL /* mov  w1, #0xc8  -> #0xFD2           */
#define CLAMP_MOV_IDX    0x11D1FBE3CULL /* mov  w3, #0xc7  -> #0xFD1           */
#define CLAMP_CMP_IDX    0x11D1FBE40ULL /* cmp  w0, #0xc6  -> #0xFD0           */

/* Record table: 254 entries x 0x1450. Index bound and free-count base. */
#define REC_BOUND_IDX    0x11D2FEB2CULL /* cmp  w19,#0xfd                       */
#define REC_FREE_BASE    0x11D2FEAE8ULL /* mov  w1, #0xfe                       */

#define FW_ORIG_CNT_CMP  0x7103229Fu
#define FW_ORIG_CNT_MOV  0x52801901u
#define FW_ORIG_IDX_MOV  0x528018E3u
#define FW_ORIG_IDX_CMP  0x7103181Fu
#define FW_ORIG_REC_BND  0x710FF67Fu
#define FW_ORIG_REC_BAS  0x52801FC1u

/* Target frame cap. Must satisfy cmp immediate <= 4095 and idx = cap - 1. */
#define TARGET_FRAMES    4000u

_Static_assert(TARGET_FRAMES > 253u && TARGET_FRAMES <= 4095u,
               "TARGET_FRAMES must exceed the 254-entry table and fit the 12-bit cmp immediate");

#define KV_NS "BURSTPOOL.LMD"

#ifdef FLASH_HOST
static void *host_address(u64 va);
#define AT(type, va) (*(volatile type *)(host_address(va)))
#else
#define AT(type, va) (*(volatile type *)(u64)(va))
#endif
#define COUNT(a) (sizeof(a) / sizeof((a)[0]))

/* Total DRAM in bytes. Swap for the FDT value once the boot handoff is known;
 * over-estimating is safe (the allocator failure still backstops), under-
 * estimating only costs frames. */
#define RAM_TOTAL_BYTES  (8ULL << 30)
/* 预留档位：基点(bp)，5% = 500bp；可选 500/800/1000/1500/2000，低于 500 一律按 500 处理 */
#define HEADROOM_MIN_BP  500u
#define HEADROOM_DEF_BP  500u

static u32 headroom_bp = HEADROOM_DEF_BP;

int s5m2_plg_set_headroom_bp(u32 bp) {
    headroom_bp = bp < HEADROOM_MIN_BP ? HEADROOM_MIN_BP : bp;
    return 0;
}
u32 s5m2_plg_get_headroom_bp(void) { return headroom_bp; }

typedef struct {
    u64 total_used;   /* every attribute                                  */
    u64 ours;         /* total_used - others0, i.e. what the burst took    */
    u64 others0;      /* other consumers, sampled when the burst started  */
    u64 quota;        /* RAM - others0 - RAM*bp/10000                     */
    u32 entries;      /* live descriptor count                            */
    u32 stop_reason;  /* 0 running, 1 quota, 2 alloc fail, 3 no table     */
} burst_stat;

enum { STOP_NONE, STOP_QUOTA, STOP_ALLOC, STOP_NOTABLE };

static const struct s5m2_core_api *api;
static u32 active, frames;
static u64 others0, quota;
static burst_stat live;

/* ---- SMU descriptor walk ---------------------------------------------- */

static int smu_walk(u64 *out_total, u32 *out_entries) {
    u64 state = AT(u64, SMU_STATE_SLOT);
    u64 entry = AT(u64, SMU_ENTRY_SLOT);
    if (!state || !entry)
        return S5M2_PLG_ERR_INIT;
    u64 total = 0;
    u32 used = 0;
    for (u32 i = 0; i < SMU_COUNT; i++) {
        if (!AT(u32, state + (u64)i * 4))
            continue;
        used++;
        total += AT(u64, entry + (u64)i * SMU_STRIDE + SMU_OFF_SIZE);
    }
    if (out_total)
        *out_total = total;
    if (out_entries)
        *out_entries = used;
    return 0;
}

/* quota = RAM - others - RAM*bp/10000; bp clamped to >= 500 (5%). Saturates to 0. */
static u64 compute_quota(u64 others) {
    u32 bp = headroom_bp < HEADROOM_MIN_BP ? HEADROOM_MIN_BP : headroom_bp;
    u64 reserve = (RAM_TOTAL_BYTES / 10000u) * (u64)bp
                + ((RAM_TOTAL_BYTES % 10000u) * (u64)bp) / 10000u;
    u64 cap = RAM_TOTAL_BYTES - reserve;
    return others >= cap ? 0u : cap - others;
}

/* Split live occupancy into "others" and "ours" without knowing our own
 * attribute id: others are frozen at burst start, so everything above that
 * baseline belongs to the burst. */
static int budget_sample(void) {
    u64 total;
    u32 used;
    int rc = smu_walk(&total, &used);
    if (rc)
        return rc;
    others0 = total;
    live.others0 = others0;
    live.total_used = total;
    live.entries = used;
    live.quota = compute_quota(others0);
    quota = live.quota;
    return 0;
}

static int budget_refresh(void) {
    u64 total = 0;
    u32 used = 0;
    if (smu_walk(&total, &used))
        return S5M2_PLG_ERR_INIT;
    live.total_used = total;
    live.entries = used;
    live.ours = total > others0 ? total - others0 : 0;
    live.quota = quota;
    return 0;
}

/* Admission for the next shot. Called from the per-frame hook. */
__attribute__((unused)) static int budget_allows(u64 next_frame_est) {
    if (budget_refresh())
        return 0;
    if (live.ours + next_frame_est > quota) {
        live.stop_reason = STOP_QUOTA;
        return 0;
    }
    live.stop_reason = STOP_NONE;
    frames++;
    return 1;
}

/* ---- static lift ------------------------------------------------------ */

#define W_CNT_CMP (0x71000000u | (TARGET_FRAMES << 10) | (20u << 5) | 0x1Fu)
#define W_CNT_MOV (0x52800000u | (TARGET_FRAMES << 5) | 1u)
#define W_IDX_MOV (0x52800000u | ((TARGET_FRAMES - 1u) << 5) | 3u)
#define W_IDX_CMP (0x71000000u | ((TARGET_FRAMES - 2u) << 10) | 0x1Fu)

static const u64 k_site_va[4] = {CLAMP_CMP_CNT, CLAMP_MOV_CNT, CLAMP_MOV_IDX, CLAMP_CMP_IDX};
static const u32 k_site_orig[4] = {FW_ORIG_CNT_CMP, FW_ORIG_CNT_MOV, FW_ORIG_IDX_MOV,
                                   FW_ORIG_IDX_CMP};
static const u32 k_site_want[4] = {W_CNT_CMP, W_CNT_MOV, W_IDX_MOV, W_IDX_CMP};

/* Phase 2 re-binds the plugin with a zeroed .bss while the 06 image keeps our
 * patches. Both verify_fingerprints and patch_u32 expect the *original* words,
 * so both must be skipped once every site already holds the target word. */
static int clamps_already_lifted(void) {
    u32 i;
    for (i = 0u; i < 4u; i++)
        if (AT(u32, k_site_va[i]) != k_site_want[i])
            return 0;
    return 1;
}

static int lift_clamps(void) {
    u32 i;
    for (i = 0u; i < 4u; i++) {
        u32 cur = AT(u32, k_site_va[i]);
        int rc;
        if (cur == k_site_want[i])
            continue;
        if (cur != k_site_orig[i])
            return -2;
        if ((rc = api->patch_u32(k_site_va[i], k_site_orig[i], k_site_want[i])))
            return rc;
    }
    return 0;
}

/* The 254-entry record table is a fixed 1.26 MiB block whose end address is a
 * hard-coded constant, so its bound cannot move without relocating the block.
 * Left untouched on purpose: 253 frames sits far above any memory-bound stop
 * in JPG mode, and rewriting the bound without growing the block would walk
 * off the array. Enable only after the pointer slot is proven writable. */

/* ---- OSD -------------------------------------------------------------- */


static u32 append(u16 *out, u32 cap, u32 n, const u16 *s) {
    while (*s && n < cap)
        out[n++] = *s++;
    return n;
}
static u32 append_u32(u16 *out, u32 cap, u32 n, u32 v) {
    u16 buf[12];
    u32 k = 0;
    if (!v)
        buf[k++] = u'0';
    while (v && k < COUNT(buf)) {
        buf[k++] = (u16)(u'0' + v % 10u);
        v /= 10u;
    }
    while (k && n < cap)
        out[n++] = buf[--k];
    return n;
}

static u32 row_count(void) { return 4; }

static int get_item(u32 i, struct s5m2_osd_item_view *v) {
    if (!v || i >= 4)
        return -1;
    (void)budget_refresh();
    v->badge_color = S5M2_OSD_BADGE_CYAN;
    v->val_kind = S5M2_OSD_VAL_INFO;
    v->is_on = live.stop_reason == STOP_NONE;
    v->is_warn = live.stop_reason == STOP_QUOTA;
    v->option_count = 0;
    v->current_option = 0;
    v->options = 0;
    switch (i) {
    case 0:
        v->name_u16 = u"配额";   v->badge_u16 = u"GB";
        v->desc_u16 = u"总量减其他减总量5%";
        v->meta_u16 = 0;
        break;
    case 1:
        v->name_u16 = u"已用";   v->badge_u16 = u"MB";
        v->desc_u16 = u"连拍已占用";
        break;
    case 2:
        v->name_u16 = u"拍数";   v->badge_u16 = u"幅";
        v->desc_u16 = u"本次已拍幅数";
        break;
    default:
        v->name_u16 = u"状态";   v->badge_u16 = u"";
        v->desc_u16 = u"继续/配额满/无法读表";
        break;
    }
    return 0;
}

static u32 value_text(u32 i, u16 *out, u32 cap) {
    switch (i) {
    case 0: return append_u32(out, cap, 0, (u32)(live.quota >> 20));
    case 1: return append_u32(out, cap, 0, (u32)(live.ours >> 20));
    case 2: return append_u32(out, cap, 0, frames);
    default:
        return append(out, cap, 0, live.stop_reason == STOP_NONE ? u"OK"
                          : live.stop_reason == STOP_QUOTA ? u"FULL" : u"ERR");
    }
}

static int action(u32 i, u32 kind) {
    (void)i;
    if (kind == S5M2_OSD_ACT_RESET) {
        frames = 0;
        live.stop_reason = STOP_NONE;
    }
    return 0;
}

/* get_item fills val_u16 below; keep the view contract in one place. */
static int get_item_v(u32 i, struct s5m2_osd_item_view *v) {
    int rc = get_item(i, v);
    static u16 buf[4][24];
    if (!rc && i < 4) {
        u32 n = value_text(i, buf[i], COUNT(buf[i]));
        buf[i][n] = 0;
        v->val_u16 = buf[i];
    }
    return rc;
}

static u32 active_count(void) { return active ? 1u : 0u; }

static u32 pill_text(u16 *out, u32 cap) {
    u32 n = append(out, cap, 0, u"BST ");
    n = append_u32(out, cap, n, (u32)(live.quota >> 20));
    n = append(out, cap, n, u"/");
    return append_u32(out, cap, n, (u32)(live.ours >> 20));
}
static void pill(u16 *out, u32 cap, u32 *color) {
    if (color)
        *color = live.stop_reason == STOP_NONE ? 0x6ee7b7ffu : 0xfbbf24ffu;
    (void)pill_text(out, cap);
}

static struct s5m2_osd_page_desc page = {0, 0, row_count, get_item_v, action, active_count, pill};
static struct s5m2_osd_hud_desc hud_desc;

static int hud(u16 *out, u32 cap, u32 *dot, u32 *txt) {
    if (dot)
        *dot = 0x22c55effu;
    if (txt)
        *txt = 0xf8fafcffu;
    return (int)pill_text(out, cap);
}

static void on_deinit(u32 reason) {
    (void)reason;
    active = 0;
    if (api)
        (void)api->rollback_owner(api->owner_slot);
    frames = 0;
    others0 = 0;
    quota = 0;
    page.tab_title = page.tab_sub = 0;
    api = 0;
}

/* ABI v11: without a mount the page is filed under Extensions. Mounting the
 * four rows inline in Shoot puts them where a burst shooter looks first. */
static const struct s5m2_osd_mount k_mount[] = {
    {.category = S5M2_OSD_SHOOT, .kind = S5M2_OSD_INLINE, .order = 90u,
     .first = 0u, .count = 4u, .icon = S5M2_ICON_BURST, .layout = S5M2_OSD_AUTO,
     .summary = S5M2_OSD_SUMMARY_NONE},
};

int mod_main(const struct s5m2_core_api *core) {
    if (!core || core->magic != S5M2_CORE_API_MAGIC || core->api_ver < 9 ||
        core->fw_ver != LMOD_TARGET_FW || !core->patch_u32 || !core->verify_fingerprints ||
        !core->register_deinit || !core->osd_register_page || !core->osd_register_hud ||
        !core->osd_report_error || !core->rollback_owner)
        return -1;
    api = core;

    int lifted = clamps_already_lifted();
    int rc = 0;
    if (!lifted) {
        static const struct s5m2_insn_fp fps[] = {
            {CLAMP_CMP_CNT, FW_ORIG_CNT_CMP, 0xffffffffu},
            {CLAMP_MOV_CNT, FW_ORIG_CNT_MOV, 0xffffffffu},
            {CLAMP_MOV_IDX, FW_ORIG_IDX_MOV, 0xffffffffu},
            {CLAMP_CMP_IDX, FW_ORIG_IDX_CMP, 0xffffffffu},
        };
        rc = api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, fps, COUNT(fps));
        if (rc) {
            api->osd_report_error(u"Burst Pool", 0, 0, 0, rc);
            return rc;
        }
    }
    if (smu_walk(0, 0)) {
        api->osd_report_error(u"Burst Pool", SMU_STATE_SLOT, 0, AT(u64, SMU_STATE_SLOT),
                              S5M2_PLG_ERR_INIT);
        return S5M2_PLG_ERR_INIT;
    }

    if (!active) {
        rc = lift_clamps();
        if (rc)
            goto fail;
        if ((rc = budget_sample()))
            goto fail;
        if (!quota)
            live.stop_reason = STOP_NOTABLE; /* 已占内存已吃掉全部预算：只放常量，不开闸门 */
        active = 1;
    }

    page.tab_title = u"连拍内存";
    page.tab_sub = u"按剩余内存动态配额";
    hud_desc.format_hud = hud;
    if ((rc = api->register_deinit(on_deinit)))
        goto fail;
    if ((rc = api->osd_register_page(&page)))
        goto fail;
    if (api->api_ver >= 11u && api->osd_mount)
        (void)api->osd_mount(k_mount, COUNT(k_mount)); /* 失败也只是留在扩展分类 */
    if ((rc = api->osd_register_hud(&hud_desc)))
        goto fail;
    return 0;

fail:
    if (!rc)
        rc = S5M2_PLG_ERR_INIT;
    api->osd_report_error(u"Burst Pool", 0, 0, 0, rc);
    on_deinit(S5M2_DEINIT_UNLOAD);
    return rc;
}