/* DFS record layout and bounded query from dual_format/native.h and tree.h.
 * Only enumerate at module initialization. Core mediates all later reads. */
#include "cube.h"
#define RAW_LIMIT (2u*1024*1024)
#define BATCH 96
#define RECORD_SIZE 0x438
#define STEM_MAX 108
struct raw_file { char name[STEM_MAX+1]; u8 style; };
struct raw_bank { struct raw_file file[SLOTS]; u32 number; };
static struct raw_bank *raw;
static u8 *scratch;

static u32 bank_number(u32 b) { return raw && b ? raw[b-1].number : b; }
static u8 base_style(u32 b,u32 j) { return raw ? raw[b-1].file[j].style : 0; }
static char folded(char c) { return c>='a' && c<='z' ? c-32 : c; }
static int compare_name(const char *a,const char *b)
{
    while(*a && folded(*a)==folded(*b)) { ++a; ++b; }
    return (u8)folded(*a)-(u8)folded(*b);
}
static unsigned extension(const char *s)
{
    unsigned n=0,dot=0;
    while(n<=STEM_MAX && s[n]) {
        if((u8)s[n]<32 || s[n]=='/' || s[n]=='\\' || s[n]==':') return 0;
        if(s[n]=='.') dot=n;
        n++;
    }
    if(n>STEM_MAX || !dot || s[0]=='.') return 0;
    return !compare_name(s+dot,".CUBE") || !compare_name(s+dot,".CUB") ? dot : 0;
}
static void insert_name(struct raw_bank *b,u32 *n,const char *s)
{
    if(!extension(s)) return;
    u32 i=0;
    while(i<*n && compare_name(b->file[i].name,s)<0) ++i;
    if(i==SLOTS || (i<*n && !compare_name(b->file[i].name,s))) return;
    if(*n<SLOTS) ++*n;
    for(u32 j=*n-1;j>i;j--) copy((u8*)&b->file[j],(const u8*)&b->file[j-1],sizeof(b->file[j]));
    char *d=b->file[i].name;
    while((*d++=*s++)) {}
}
static int scan_records(const char *pattern,u32 *n)
{
#ifdef LUTPLUS_HOST
    (void)pattern;
    *n=0;
    return 0;
#else
    struct { const char *path; u64 mode,reserved,visitor,user; }
        query={pattern,(BATCH<<16)|3,0,0,0};
    u64 handle=0,token=0;
    *n=0;
    int rc=((int(*)(u64,const void*,u64*,void*,u32*,u32,u64*))0x11cf33ae0ULL)
        (mounted,&query,&handle,scratch,n,0,&token)&0xffff;
    if(handle && (((int(*)(u64,u64))0x11cf33e10ULL)(handle,token)&0xffff)) return -1;
    return *n>=BATCH || (rc && !(rc==0xa508 && !*n)) ? -1 : 0;
#endif
}
#define LIST_PATH "\\LUMIX\\LUTS\\LIST0\\"
static int discover(void)
{
    static const struct s5m2_insn_fp dfs[]={
        {0x11cf33ae0ULL,0xd10a43ffu,0xffffffffu},
        {0x11cf33e10ULL,0xd10843ffu,0xffffffffu},
        {0x11cf342c0ULL,0xd10843ffu,0xffffffffu}
    };
    if(api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR,dfs,LENGTH(dfs))) return -1;
    mounted=mount();
    if(!mounted) return -1;
    scratch=api->heap_alloc(RAW_LIMIT,0);
    if(!scratch) return -1;
    u32 n,mask=0;
    if(scan_records("\\LUMIX\\LUTS\\*.*",&n)) return -1;
    for(u32 j=0;j<n;j++) {
        const char *s=(const char *)scratch+j*RECORD_SIZE;
        if(!(s[0x410]&16)) continue;
        for(u32 k=1;k<=MAX_BANKS;k++) {
            char dir[]="LIST0";
            dir[4]+=k;
            if(!compare_name(s,dir)) mask|=1u<<k;
        }
    }
    if(!mask) return 0;
    raw=api->heap_alloc(sizeof(*raw)*MAX_BANKS,0);
    if(!raw) return -1;
    u32 first=0,second=0,total=0;
    for(u32 k=1;k<=MAX_BANKS;k++) {
        if(!(mask&(1u<<k))) continue;
        char pattern[]=LIST_PATH "*.*";
        pattern[sizeof(LIST_PATH)-3]+=k;
        if(scan_records(pattern,&n)) return -1;
        struct raw_bank *b=raw+total;
        b->number=k;
        struct row *h=index_data.rows+40*total;
        h->n=0;
        for(u32 j=0;j<n;j++) {
            const char *s=(const char *)scratch+j*RECORD_SIZE;
            if(!(s[0x410]&0x16)) insert_name(b,&h->n,s);
        }
        if(!h->n) continue;
        banks[++total]=h;
        u32 size=sizes[total]=h->n*RGB_MAX;
        if(size>first) { second=first; first=size; }
        else if(size>second) second=size;
    }
    if(!total) return 0;
    capacity=first+second;
    pool=api->heap_alloc(capacity+STOCK_BYTES,0);
    if(!pool && second) {
        capacity=first;
        pool=api->heap_alloc(capacity+STOCK_BYTES,0);
    }
    if(!pool) return -1;
    saved_names=pool+capacity;
    count=total;
    return 0;
}
static u8 *stage_raw(u32 b,u8 *dst)
{
    struct row *h=index_data.rows+(b-1)*40;
    char path[sizeof(LIST_PATH)+STEM_MAX];
    copy((u8*)path,(const u8*)LIST_PATH,sizeof(LIST_PATH));
    path[sizeof(LIST_PATH)-3]+=bank_number(b);
    u32 used=0;
    for(u32 j=0;j<h->n;j++) {
        struct raw_file *file=&raw[b-1].file[j];
        struct row *r=h+j+1;
        const u8 *name=(const u8*)file->name;
        for(unsigned t=0;(path[sizeof(LIST_PATH)-1+t]=name[t]);t++) {}
        struct span stem={name,name+extension(file->name)};
        if(title_utf8(r->name,stem)) r->name[0]=0;
        u32 got=0;
        if(read32(&stopped) || api->file_read(path,scratch,RAW_LIMIT,&got) ||
           !got || got>RAW_LIMIT || parse_cube(scratch,got,r,dst+used,sizes[b]-used,&file->style))
            return 0;
        offsets[b][j]=used;
        used+=r->bytes;
    }
    h->bytes=crc((const u8*)(h+1),sizeof(*h)*h->n);
    for(u32 j=0;j<h->n;j++) h->bytes=h->bytes*33+base_style(b,j);
    return dst;
}
