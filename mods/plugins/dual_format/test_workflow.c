/* Exercise the production state machine and transfer code against two
 * independent in-memory cards, including asynchronous mount notifications. */
#include "../../sd_loader/core_api.h"
#include "../../sd_loader/sd_session.h"
#include <assert.h>
#include <string.h>

enum fault { NONE, LOCKED, NO_CARD, WRONG_SLOT, NOT_LIVE, EXISTING, FULL, BAD_NAME,
             SHORT_WRITE, CLOSE_ERROR, BAD_BACKUP, BAD_RESTORE, SWAP, REJECT,
             WRONG_RESULT, NO_RESULT, NO_MOUNT, STALE, EXTRA_MOUNT, SECOND_FAIL };
static enum fault fault;
static int locked, calls, handles;
static int find(u64, const char *, u32 *);
static int make_dir(u64, const char *);
static int open_file(u64, const char *, int, u64 *);
static int size_ok(u64, u64);
static int file_io(u64, u8 *, u32, int);
static int close_file(u64);
#include "tree.h"

static int ready(u32 d) { return d < 2; }
static int live_view(void) { return fault != NOT_LIVE; }
static int from_first(void) { return fault != WRONG_SLOT; }
static u64 get_mount(u32 d) { return d && fault == NO_CARD ? 0 : d+1; }
static void request_format(u32);
#include "workflow.h"

struct file {
    char path[MAX_PATH];
    u8 data[CHUNK+3];
    u32 dir, size, pos;
};
static struct file cards[2][12];
static struct file *lookup(u64 m, const char *path, int create)
{
    for (int i = 0; i < 12; ++i) {
        struct file *f = &cards[m-1][i];
        if (same(f->path,path)) return create ? NULL : f;
        if (!f->path[0] && create) {
            strcpy(f->path,path);
            return f;
        }
    }
    return NULL;
}
static int make_dir(u64 m, const char *path)
{
    struct file *f = lookup(m,path,1);
    if (!f) return -1;
    f->dir = 1;
    return 0;
}
static int find(u64 m, const char *pattern, u32 *n)
{
    if (same(pattern,ROOT_DIR)) {
        *n = lookup(m,pattern,0) != NULL;
        return 0;
    }
    size_t len = strlen(pattern)-3;
    for (int i = 0; i < 12; ++i) {
        struct file *f = &cards[m-1][i];
        if (strncmp(pattern,f->path,len) || strchr(f->path+len,'\\')) continue;
        u8 *r = records[(*n)++];
        memset(r,0,0x438);
        strcpy((char *)r, f->path+len);
        r[0x410] = f->dir ? 16 : 32;
        memcpy(r+0x408,&f->size,4);
    }
    if (fault == FULL) *n = BATCH;
    return 0;
}
static int open_file(u64 m, const char *path, int write, u64 *h)
{
    char parent[MAX_PATH];
    strcpy(parent,path);
    *strrchr(parent,'\\') = 0;
    assert(lookup(m,parent,0));
    struct file *f = lookup(m,path,write);
    if (!f) return -1;
    f->pos = 0;
    *h = (u64)f;
    ++handles;
    return 0;
}
static int size_ok(u64 h, u64 size) { return ((struct file *)h)->size == size; }
static int file_io(u64 h, u8 *buf, u32 n, int write)
{
    struct file *f = (struct file *)h;
    assert(n && n <= CHUNK && f->pos+n <= sizeof f->data);
    if (write) {
        if (fault == SHORT_WRITE) return -1;
        memcpy(f->data+f->pos,buf,n);
        f->size += n;
        if ((!calls && fault == BAD_BACKUP) || (calls && fault == BAD_RESTORE))
            f->data[f->pos] ^= 1;
    } else memcpy(buf,f->data+f->pos,n);
    f->pos += n;
    return 0;
}
static int close_file(u64 h) { assert(h); --handles; return fault == CLOSE_ERROR; }
static int begin(void) { assert(!locked); return fault == LOCKED || !(locked = 1); }
static int valid(void) { return locked; }
static void redraw(void) {}
static int end(void) { assert(locked); locked = 0; return 0; }
static const struct sd_session mock = {begin,valid,redraw,end};

static void request_format(u32 d)
{
    assert(locked && !handles && d == (u32)calls && job.verified == d+1);
    assert(lookup(1,ROOT_DIR "\\LUMEN.LMD",0) && lookup(2,ROOT_DIR "\\LUMEN.LMD",0));
    ++calls;
    if (fault == NO_RESULT) return;
    if (fault == REJECT || (fault == SECOND_FAIL && d)) { completed(d,1); return; }
    completed(d^(fault == WRONG_RESULT),0);
    if (fault == NO_MOUNT) return;
    if (fault != STALE) memset(cards[d],0,sizeof cards[d]);
    job.fast[d] += 1+(fault == EXTRA_MOUNT);
    ++job.ipc[d];
    job.ipc_rc[d] = 0xa007;
}

static void run(enum fault which, int expected)
{
    fault = which;
    calls = 0;
    memset(cards,0,sizeof(cards));
    memset(&job,0,sizeof(job));
    session = &mock;
    make_dir(1,ROOT_DIR);
    make_dir(1,ROOT_DIR "\\MODS");
    make_dir(1,ROOT_DIR "\\EMPTY");
    if (fault == EXISTING) make_dir(2,ROOT_DIR);
    if (fault == BAD_NAME) make_dir(1,ROOT_DIR "\\..");
    lookup(1,ROOT_DIR "\\LUMEN.LMD",1)->size = 1;
    lookup(1,ROOT_DIR "\\MODS\\LIST.TXT",1)->size = 2;
    lookup(1,ROOT_DIR "\\BLANK",1);
    struct file *f = lookup(1,ROOT_DIR "\\MODS\\TEST.LMD",1);
    f->size = sizeof f->data;
    f->data[CHUNK+2] = 123;
    start();
    for (int i = 0; i < 7000 && running(); ++i) {
        if (fault == SWAP && job.phase == CHECK_RESTORE) ++job.fast[1];
        step();
    }
    assert(job.phase == (which == NONE ? DONE : FAILED));
    assert(calls == expected && !handles && !locked);
    if (expected == 1 || fault == SECOND_FAIL) assert(lookup(2,ROOT_DIR "\\LUMEN.LMD",0));
    if (!expected) assert(lookup(1,ROOT_DIR "\\LUMEN.LMD",0));
    if (which == NONE) {
        assert(!lookup(2,ROOT_DIR,0) && lookup(1,ROOT_DIR "\\EMPTY",0));
        assert(lookup(1,ROOT_DIR "\\MODS\\TEST.LMD",0)->data[CHUNK+2] == 123);
        assert(!lookup(1,ROOT_DIR "\\BLANK",0)->size);
    }
}

int main(void)
{
    assert(~crc_step(~0u,(const u8 *)"123456789",9) == 0xcbf43926u);
    run(NONE,2);
    for (int i = LOCKED; i <= BAD_BACKUP; ++i) run(i,0);
    for (int i = BAD_RESTORE; i < SECOND_FAIL; ++i) run(i,1);
    run(SECOND_FAIL,2);
    return 0;
}
