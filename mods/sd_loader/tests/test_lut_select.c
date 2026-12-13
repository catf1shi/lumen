/* QEMU input fixture only. The virtual MICON has no AF mode switch.
 * Map a horizontal key on a LUT row to the OEM LUT Select event.
 * Never link this into LUTPLUS or add it to the production list. */
#include "../core_api.h"
typedef u64 (*event_fn)(u64,u64,u64,u64);
static void *next_event;
static u64 event(u64 msg, u64 code, u64 arg, u64 extra)
{
    if ((u32)msg==0x0f000002u && ((u32)code==3 || (u32)code==4)) {
        u16 row=*(volatile u16 *)0x1160917bcULL;
        if (row==0x14 || row==0x15 || row==0x12) code=0x54;
    }
    return ((event_fn)next_event)(msg,code,arg,extra);
}
int mod_main(const struct s5m2_core_api *core)
{
    static const struct s5m2_insn_fp fp[]={{0x11cbd7b20ULL,0xa9bd53f3u,0xffffffffu}};
    static u32 handle;
    if (handle) return 0;
    if (!core || core->fw_ver!=LMOD_TARGET_FW || !core->hook_inline ||
        !core->verify_fingerprints || core->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR,fp,1)) return -1;
    return core->hook_inline(fp[0].va,(void*)event,&handle,&next_event);
}
