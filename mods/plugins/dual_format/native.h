/* S5M2 V3.7, 06_compress_pr. See README for callers and QEMU traces. */
#define FP(pc, op) {pc,op,0xffffffffu}
#define SCAN_BL   0x11d169b18ULL
#define RESULT_BL 0x11d09a044ULL
#define FAST_BL   0x11ce542a0ULL
#define IPC_BL    0x11ce53cbcULL
#define FORMAT    0x11cf83db0ULL
#define MOUNT     0x11cf342c0ULL
#define FIND      0x11cf33ae0ULL
#define RELEASE   0x11cf33e10ULL
#define MKDIR     0x11cf33620ULL
#define OPEN      0x11cf325d0ULL
#define SIZE      0x11cf33e90ULL
#define READ      0x11cf32880ULL
#define WRITE     0x11cf32a40ULL
#define CLOSE     0x11cf32750ULL

static const struct s5m2_insn_fp fps[] = {
    FP(SCAN_BL,0x940095de), FP(RESULT_BL,0x97fc0ee3),
    FP(FAST_BL,0x94038100), FP(IPC_BL,0x94038279),
    FP(FORMAT,0x7100043f), FP(0x11cf9db40,0x12001c00),
    FP(0x11d095c14,0x97f6ca33), FP(0x11cf9dba8,0x15d7ca20),
    FP(0x11cf9dbb0,0x160b08b0), FP(0x11cf9dbc0,0x15d7d2c8),
    FP(MOUNT,0xd10843ff), FP(FIND,0xd10a43ff), FP(RELEASE,0xd10843ff),
    FP(MKDIR,0xd108c3ff), FP(OPEN,0xd10943ff), FP(SIZE,0xd108c3ff),
    FP(READ,0xd10983ff), FP(WRITE,0xd10983ff), FP(CLOSE,0xd108c3ff)
};

static u64 get_mount(u32 slot)
{
    u64 m = 0;
    return (((int (*)(u32,u64 *))MOUNT)(slot,&m) & 0xffff) ? 0 : m;
}

static int make_dir(u64 m, const char *path)
{
    /* Includes A406 (already exists). Never merge with a second LUMIX. */
    return ((int (*)(u64,const char *,void *))MKDIR)(m,path,0) & 0xffff;
}

static int open_file(u64 m, const char *path, int write, u64 *file)
{
    u64 handle = 0;
    int rc = ((int (*)(u64,u64 *,const char *,u32,u32,void *))OPEN)
             (m,&handle,path,write,write ? 1 : 2,0) & 0xffff;
    if (rc || !handle) return -1;
    *file = handle;
    return 0;
}

static int size_ok(u64 file, u64 expected)
{
    u64 size = 0;
    return !(((int (*)(u64,u64 *))SIZE)(file,&size) & 0xffff) && size == expected;
}

static int file_io(u64 file, u8 *p, u32 size, int write)
{
    u32 actual = 0;
    int rc = ((int (*)(u64,void *,u32,u32 *,u32,void *))(write ? WRITE : READ))
             (file,p,size,&actual,0,0) & 0xffff;
    return rc || actual != size;
}

static int close_file(u64 file)
{
    return ((int (*)(u64,u64))CLOSE)(file,0) & 0xffff;
}

static int find(u64 m, const char *pattern, u32 *count);
#include "tree.h"

static int find(u64 m, const char *pattern, u32 *count)
{
    /* 0x11d163628 passes 0x10003 for one 0x438-byte result. */
    struct { const char *path; u64 mode, reserved, visitor, user; }
        query = {pattern, (BATCH<<16)|3, 0, 0, 0};
    u64 search = 0, token = 0;
    *count = 0;
    int rc = ((int (*)(u64,const void *,u64 *,void *,u32 *,u32,u64 *))FIND)
             (m,&query,&search,records,count,0,&token) & 0xffff;
    if (search && (((int (*)(u64,u64))RELEASE)(search,token) & 0xffff)) return -1;
    return rc && !(rc == 0xa508 && !*count);
}

static int ready(u32 slot)
{
    return ((volatile u8 *)0x115d7ca20ULL)[slot] &&
           !(*(volatile u8 *)0x1160b08b6ULL & 0xf0);
}

static int from_first(void)
{
    return *(volatile u32 *)(LMOD_STATE_VA+0x128) == 0;
}

/* Same live-view screen as s5m2_ui_render.h and Camera.osd(). */
static int live_view(void)
{
    return *(volatile u32 *)0x1212d9f38ULL == 4097;
}

static void request_format(u32 slot)
{
    ((void (*)(u32,u32,void *))FORMAT)(0,slot,0);
}
