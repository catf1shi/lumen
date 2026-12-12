/* DUALFMT.LMD - S5M2 V3.7. No persistent option and no automatic retry. */
#include "../../sd_loader/core_api.h"
#include "../../sd_loader/sd_session.h"
#include "native.h"
#include "workflow.h"

static void *next_scan, *next_result, *next_fast, *next_ipc;
static u32 installed;
static volatile u32 stopping;

static void scan(u32 mode)
{
    ((void (*)(u32))next_scan)(mode);
    if (!stopping && running()) step();
}

static u64 result(void *message)
{
    const u32 *r = ((const u32 *const *)message)[2];
    if (r && (u64)r == 0x115d7d2c8ULL) completed(r[7],r[0]);
    return ((u64 (*)(void *))next_result)(message);
}

typedef int (*mount_fn)(u64 *,u32,u32,u32);
static int fast(u64 *m, u32 d, u32 b, u32 c)
{
    int rc = ((mount_fn)next_fast)(m,d,b,c);
    if (d < 2) { job.fast_rc[d] = rc & 0xffff; ++job.fast[d]; }
    return rc;
}
static int ipc(u64 *m, u32 d, u32 b, u32 c)
{
    int rc = ((mount_fn)next_ipc)(m,d,b,c);
    if (d < 2) { job.ipc_rc[d] = rc & 0xffff; ++job.ipc[d]; }
    return rc;
}

static void deinit(u32 reason)
{
    (void)reason;
    stopping = 1; /* no I/O during PRE_FLUSH */
}

static const u16 *const states[][2] = {
    {u"Ready",u"就绪"}, {u"Scanning",u"检查目录"}, {u"Copy to 2",u"备份到卡 2"},
    {u"Verify 2",u"校验卡 2"}, {u"Format 1",u"格式化卡 1"}, {u"Copy to 1",u"恢复到卡 1"},
    {u"Verify 1",u"校验卡 1"}, {u"Format 2",u"格式化卡 2"}, {u"Complete",u"已完成"},
    {u"Stopped",u"已停止"}
};
static const u16 *const errors[][2] = {
    {u"",u""}, {u"SD busy",u"存储忙"}, {u"Check cards",u"检查双卡"},
    {u"Check LUMIX",u"检查目录"}, {u"Copy failed",u"复制失败"},
    {u"Mismatch",u"校验失败"}, {u"Format error",u"格式化失败"},
    {u"Timeout",u"等待超时"}, {u"Check KV",u"检查设置"}
};
static const u16 *const choices[][2] = {
    {u"Cancel",u"Erase both cards"}, {u"取消",u"确认清空两张卡"}
};

static u32 count(void) { return 4; }
static int item(u32 i, struct s5m2_osd_item_view *v)
{
    int zh = *(volatile u32 *)0x1211786f0ULL == 2;
    if (!v || i >= count()) return -1;
    if (i == 0) {
        v->name_u16 = zh ? u"双卡格式化" : u"Format both cards";
        if (job.phase == IDLE || (job.phase == FAILED && !job.submitted)) {
            v->val_kind = S5M2_OSD_VAL_PRESET;
            v->options = choices[zh];
            v->current_option = 0;
            v->option_count = 2;
        }
        v->val_u16 = job.phase == FAILED ? errors[job.error][zh] : states[job.phase][zh];
    } else if (i == 1) {
        v->name_u16 = zh ? u"两张卡的照片和视频都将删除" : u"Erases photos and videos on both cards";
    } else if (i == 2) {
        v->name_u16 = zh ? u"仅保留卡 1 的 LUMIX 目录" : u"Only LUMIX on card 1 is kept";
    } else if (job.phase == FAILED && job.submitted == 1) {
        v->name_u16 = zh ? u"保留卡 2 备份，勿格式化" : u"Keep the backup on card 2";
    } else {
        v->name_u16 = zh ? u"请勿关机、拔卡或切换模式" : u"Do not turn off, remove cards or change mode";
    }
    return 0;
}

static int action(u32 i, u32 kind)
{
    if (kind == S5M2_OSD_ACT_RESET || kind == S5M2_OSD_ACT_SELECT) return 0;
    if (i || stopping || job.submitted || kind != S5M2_OSD_ACT_SELECT+1) return -1;
    return start();
}

static const struct s5m2_osd_page_desc page = {
    .tab_title=u"Dual format", .get_count=count, .get_item=item, .on_action=action
};
static const struct s5m2_osd_mount menu = {
    .category=S5M2_OSD_EXTENSIONS, .kind=S5M2_OSD_SUBPAGE, .order=100,
    .title={u"Dual card format",u"双卡安全格式化"}, .icon=S5M2_ICON_CARD,
    .count=4, .summary=S5M2_OSD_SUMMARY_VALUE
};

int mod_main(const struct s5m2_core_api *api)
{
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 11 ||
        api->fw_ver != LMOD_TARGET_FW || !api->service_get || !api->osd_register_page ||
        !api->osd_mount || !api->hook_bl || !api->verify_fingerprints || !api->register_deinit)
        return -1;
    session = api->service_get(SD_SESSION_SERVICE);
    if (!session) return -2;
    if (installed) return 0;
    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR,fps,sizeof(fps)/sizeof(fps[0]))) return -3;
    u32 handle;
    int rc = api->register_deinit(deinit);
    if (!rc) rc = api->osd_register_page(&page);
    if (!rc) rc = api->osd_mount(&menu,1);
    if (!rc) rc = api->hook_bl(RESULT_BL,result,&handle,&next_result);
    if (!rc) rc = api->hook_bl(FAST_BL,fast,&handle,&next_fast);
    if (!rc) rc = api->hook_bl(IPC_BL,ipc,&handle,&next_ipc);
    if (!rc) rc = api->hook_bl(SCAN_BL,scan,&handle,&next_scan);
    if (!rc) installed = 1;
    return rc;
}
