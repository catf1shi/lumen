/* Run the production bank state machine against in-memory card and RAM fixtures. */
#define LUTPLUS_HOST
#include "lut_plus.c"
#include <assert.h>
#include <string.h>

static char keys[64][16];
static u32 values[64], used, flushes, corrupt;
static int get(const char *ns, const char *key, u32 *out)
{
    assert(!strcmp(ns, NS));
    for (u32 i=0; i<used; i++)
        if (!strcmp(key, keys[i])) { *out=values[i]; return 0; }
    return -1;
}
static int put(const char *ns, const char *key, u32 value)
{
    assert(!strcmp(ns, NS));
    u32 i=0;
    while (i<used && strcmp(key, keys[i])) ++i;
    if (i==used) { assert(i<64 && strlen(key)<16); strcpy(keys[used++], key); }
    values[i]=value;
    return 0;
}
static int sync_flag(const char *ns) { return put(ns, "gs_virtual", enabled); }
static int flush(void) { flushes++; return 0; }
static int read_file(const char *path, void *data, u32 size, u32 *got)
{
    assert(path[14]=='1' || path[14]=='2');
    assert(path[17]>='1' && path[17]<='3');
    memset(data, corrupt, size);
    *got=size;
    return 0;
}
int main(void)
{
    static const struct s5m2_core_api fake={
        .kv_get_u32_ns=get, .kv_set_u32_ns=put, .guarded_setting_sync=sync_flag,
        .kv_flush=flush, .file_read=read_file
    };
    static u8 buffer[6*4374+STOCK_BYTES];
    api=&fake;
    pool=buffer;
    capacity=6*4374;
    saved_names=pool+capacity;
    count=2;
    mounted=1;
    GS[0x5d11]=1;
    TITLES[8]='Z';
    struct s5m2_osd_item_view view={0};
    assert(rows()==42 && menu.count==rows() && item(42,&view)<0);
    assert(!item(3,&view) && view.val_u16[0]=='Z' && view.name_u16[4]=='1');
    u8 *last=TITLES+38*0x308;
    last[4]=last[5]=0xff;
    last[8]='X';
    assert(!item(41,&view) && view.val_u16[0]=='E');
    assert(view.name_u16[4]=='3' && view.name_u16[5]=='9' && !view.name_u16[6]);
    last[4]=40;
    last[5]=0;
    for(unsigned j=0;j<32;++j) last[8+2*j]='W';
    assert(!item(41,&view) && view.val_u16[30]=='W' && !view.val_u16[31]);
    last[69]=0xd8;
    assert(!item(41,&view) && !view.val_u16[30]);
    READY=0;
    assert(!item(3,&view) && view.val_u16[0]=='E');
    READY=1;
    for (u32 i=1; i<=2; i++) {
        struct row *r=index_data.rows+4*(i-1);
        banks[i]=r;
        r->n=3;
        r->bytes=i;
        sizes[i]=3*4374;
        for (u32 j=0; j<3; j++) {
            offsets[i][j]=j*4374;
            r[j+1]=(struct row){9,4374,crc(pool,4374),{'A'+i}};
        }
    }
    assert(change(1,0)==0 && TITLES[8]=='B');
    assert(!item(3,&view) && view.val_u16[0]=='B' && !view.val_u16[1]);
    assert(!item(6,&view) && view.val_u16[0]=='E');
    unsigned initial=flushes;
    assert(!action(3,S5M2_OSD_ACT_TOGGLE) && !action(41,S5M2_OSD_ACT_QUICK));
    assert(initial==flushes && active==1);
    set_rt(3,0,0,0,0);
    set_id(0x24,4,0,0,0);
    set_id(0x24,3,0,1,0);
    set_pair(0x24,1,0,1,0);
    set_density(0x24,70,0,40,0);
    mock_video=1;
    action(0,S5M2_OSD_ACT_MODE_CHANGED);
    assert(GS[0x1c51]==2);
    set_rt(4,0,0,0,0);
    corrupt=1;
    assert(change(2,0)<0 && active==1 && TITLES[8]=='B');
    corrupt=0;
    assert(!change(2,0) && GS[0x1c51]==2 && TITLES[8]=='C');
    assert(!item(3,&view) && view.val_u16[0]=='C');
    set_rt(3,0,0,0,0);
    assert(!change(1,0) && GS[0x1c51]==4);
    mock_video=0;
    action(0,S5M2_OSD_ACT_MODE_CHANGED);
    assert(GS[0x1c51]==3 && GS[0x1bc8]==4 && GS[0x1bc9]==3);
    assert(GS[0x1c8a]==70 && GS[0x1c8b]==40 && GS[0x1bc7]==1);
    assert(write_data(0,0,0,0,0)==1 && !reorder(0,0,0,0,0));
    pending=0x40;
    save1(0,0,0,0,0);
    assert(!complete);
    pending=0;
    save1(0,0,0,0,0);
    assert(complete==1);
    mock_mount=0;
    action(0,S5M2_OSD_ACT_MODE_CHANGED);
    assert(!active && TITLES[8]=='Z' && !GS[0x1c51]);
    mock_mount=1;
    assert(!change(1,0));
    picker_source=1;
    GS[0x4bda]=4;
    assert(fn_confirm(0) && current[0].rt==4);
    GS[0x1c51]=2;
    fn_open(0,4,0,0,0);
    assert(GS[0x1c51]==4);
    picker_source=6;
    assert(!fn_confirm(0));
    picker_source=2;
    GS[0x4bda]=OFF;
    assert(fn_confirm(0) && !current[0].rt_on);
    assert(!change(2,0) && current[0].rt==2 && current[1].rt==3);
    assert(!change(1,0) && current[0].rt==OFF);
    u32 prior=flushes;
    mock_mount=0;
    check_card();
    assert(!item(3,&view) && view.val_u16[0]=='Z');
    assert(!active && !mounted && !enabled && TITLES[8]=='Z' && prior==flushes);
    mounted=mock_mount=1;
    assert(!change(1,0));
    u32 before=flushes;
    deinit(S5M2_DEINIT_PRE_FLUSH);
    assert(!active && !enabled && TITLES[8]=='Z' && flushes==before);
    for (u32 i=0; i<sizeof(OW); ++i) assert(!OW[i]);
}
