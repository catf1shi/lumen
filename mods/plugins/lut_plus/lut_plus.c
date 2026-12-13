/* LUTPLUS, S5M2 V3.7. The original tables in menu_save and eep_ow are
 * never destinations. Only the UI mirror and native, owned PQ objects change. */
#include "../../sd_loader/core_api.h"
#define NS "lutplus"
#define MAX_BANKS 8
#define SLOTS 39
#define OFF 41
#define RGB_MAX (33u*33*33*6)
#define STOCK_BYTES (SLOTS*0x308u)
#ifdef LUTPLUS_HOST
static u8 GS[0x20000], OW[0x20000];
static u32 READY=1;
#else
#define GS ((volatile u8 *)0x11608cbe0ULL)
#define OW ((const volatile u8 *)0x10f810000ULL)
#define READY (*(volatile u8 *)0x115d71d01ULL)
#endif
#define TITLES (GS+0x114bc+2*0x308)
#define LENGTH(a) (sizeof(a)/sizeof((a)[0]))

struct row { u32 n, bytes, crc; u16 name[32]; };
struct catalog { u32 magic, count, bytes, crc; struct row rows[MAX_BANKS*40]; };
struct selection { u8 rt_on, rt, on[2], id[2], density[2]; };
_Static_assert(sizeof(struct row)==76 && sizeof(struct selection)==8,"LUT1 layout");
static const struct s5m2_core_api *api;
static struct catalog index_data;
static const struct row *banks[MAX_BANKS+1];
static const u16 *labels[MAX_BANKS+1];
static u32 offsets[MAX_BANKS+1][SLOTS], sizes[MAX_BANKS+1];
static u32 count, capacity, active, generation, enabled, stopped, installed, error;
static u64 mounted;
static u8 *pool, *pixels, *saved_names;
static struct selection current[2], stock;
static volatile u32 diag[8]={0x53554c50,0x3154554c};
static u32 baseline, readers, changing, busy;
static u32 read32(const volatile u32 *p) { u32 v=*p; __atomic_thread_fence(__ATOMIC_ACQUIRE); return v; }
static void publish(u32 *p,u32 v) { __atomic_thread_fence(__ATOMIC_RELEASE); *(volatile u32*)p=v; }
#ifdef LUTPLUS_HOST
static void reader(int delta) { readers+=delta; }
#else
static void reader(int delta)
{
    u32 t=((u32(*)(u32))0x11ca376f4ULL)(5);
    publish(&readers,readers+delta);
    ((void(*)(u32,u32))0x11ca36c0cULL)(5,t);
}
#endif
static void copy(volatile u8 *dst,const volatile u8 *src,u32 n)
{
    for (u32 i=0;i<n;i++) dst[i]=src[i];
}
static u32 crc(const volatile u8 *s,u32 n)
{
    u32 c=~0u;
    while(n--) {
        c^=*s++;
        for(u32 k=0;k<8;k++) c=(c>>1)^(0xedb88320u & (0u-(c&1u)));
    }
    return ~c;
}
#ifdef LUTPLUS_HOST
static u64 mock_mount=1;
static u64 mount(void) { return mock_mount; }
#else
static u64 mount(void)
{
    u32 slot=*(volatile u32 *)(LMOD_STATE_VA+0x128);
    u64 m=0;
    if(slot>1 || (((int(*)(u32,u64 *))0x11cf342c0ULL)(slot,&m)&0xffff)) return 0;
    return m;
}
#endif
#include "raw_catalog.h"
static int catalog(void)
{
    u32 got=0, pos=0, first=0, second=0;
    struct catalog *c=&index_data;
    if(api->file_read("\\LUMIX\\LUTS\\INDEX.BIN",c,sizeof(*c),&got)) return 0;
    if(got<16 || c->magic!=0x3154554c || c->bytes!=got-16 || !c->count ||
       c->count>MAX_BANKS || c->bytes%76 || crc((u8*)c->rows,c->bytes)!=c->crc) return -1;
    for(u32 i=1;i<=c->count;i++) {
        if(pos>=c->bytes/76) return -1;
        struct row *h=c->rows+pos++;
        if(!h->n || h->n>SLOTS || pos+h->n>c->bytes/76 || !h->name[0] || h->name[31]) return -1;
        banks[i]=h;
        labels[i]=h->name;
        u32 size=0;
        for(u32 j=0;j<h->n;j++) {
            const struct row *r=&c->rows[pos++];
            u32 n=r->n;
            if((n!=9 && n!=17 && n!=33) || r->bytes!=6*n*n*n || !r->name[0] || r->name[31]) return -1;
            offsets[i][j]=size;
            size+=r->bytes;
        }
        sizes[i]=size;
        if(size>first) { second=first; first=size; }
        else if(size>second) second=size;
    }
    if(pos!=c->bytes/76) return -1;
    capacity=first+second;
    pool=api->heap_alloc(capacity+STOCK_BYTES,0);
    if(!pool && second) {
        capacity=first;
        pool=api->heap_alloc(capacity+STOCK_BYTES,0);
    }
    if(!pool) return -1;
    saved_names=pool+capacity;
    count=c->count;
    return 0;
}
/* Stage into unused space. Never invalidate an active bank for a short read. */
static u8 *stage(u32 bank)
{
    if(!bank || bank>count || sizes[bank]+sizes[active]>capacity) return 0;
    u8 *dst=pixels==pool ? pool+capacity-sizes[bank] : pool;
    if(raw) return stage_raw(bank,dst);
    static const char pattern[]="\\LUMIX\\LUTS\\B00S00.LUT";
    char path[sizeof(pattern)];
    copy((u8*)path,(const u8*)pattern,sizeof(pattern));
    path[14]+=(char)bank;
    for(u32 j=0;j<banks[bank]->n;j++) {
        const struct row *r=banks[bank]+1+j;
        u8 *p=dst+offsets[bank][j];
        u32 got=0;
        path[16]='0'+(j+1)/10;
        path[17]='0'+(j+1)%10;
        if(api->file_read(path,p,r->bytes,&got) || got!=r->bytes || crc(p,got)!=r->crc) return 0;
    }
    return dst;
}
#ifdef LUTPLUS_HOST
static u32 mock_video;
static u32 video(void) { return mock_video; }
#else
static u32 video(void)
{
    return ((u32(*)(void))0x11d008240ULL)() && GS[0x5d11]==1;
}
#endif
static u32 original(void)
{
    /* Include stock metadata, both mode selections, saved layers and densities. */
    return crc(OW+0x7c00,82)^crc(OW+0x100d9,4)^crc(OW+0x100f1,0x163);
}
static void live(struct selection *s,int put)
{
    static const u16 loc[]={0x1c50,0x1c51,0x1bc6,0x1bc7,0x1bc8,0x1bc9,0x1c8a,0x1c8b};
    for(u32 k=0;k<8;k++) {
        if(put) GS[loc[k]]=((u8*)s)[k];
        else ((u8*)s)[k]=GS[loc[k]];
    }
}
static int valid(u32 b,u32 id)
{
    return id==OFF || id<=banks[b]->n+1;
}
static int remember(u32 b,int save)
{
    char key[]="b0_0";
    key[1]+=(char)bank_number(b);
    for(u32 k=0;k<5;k++) {
        key[3]='0'+k;
        u32 word=banks[b]->bytes; /* content identifier, includes titles and order */
        if(save) {
            if(k) copy((u8*)&word,(u8*)current+4*(k-1),4);
            if(api->kv_set_u32_ns(NS,key,word)) return -1;
        } else {
            if(api->kv_get_u32_ns(NS,key,&word)) return -1;
            if(!k && word!=banks[b]->bytes) return -1;
            if(k) copy((u8*)current+4*(k-1),(u8*)&word,4);
        }
    }
    for(u32 i=0;i<2;i++) {
        struct selection *s=current+i;
        if(!valid(b,s->rt) || !valid(b,s->id[0]) || !valid(b,s->id[1]) ||
           s->density[0]>100 || s->density[1]>100) return -1;
    }
    return 0;
}
static int persist(void)
{
    if(read32(&stopped) || !mounted || mount()!=mounted) return -1;
    if((active && remember(active,1)) || api->kv_set_u32_ns(NS,"baseline",baseline) ||
       api->kv_set_u32_ns(NS,"bank",bank_number(active)) || api->guarded_setting_sync(NS)<0 ||
       api->kv_flush()) return -1;
    return 0;
}
static void fill(u32 bank)
{
    if(!bank) { copy(TITLES,saved_names,STOCK_BYTES); return; }
    for(u32 j=0;j<SLOTS;j++) {
        volatile u8 *r=TITLES+j*0x308;
        for(u32 i=0;i<0x308;i++) r[i]=0;
        r[0]=j+2;
        if(j<banks[bank]->n) {
            r[4]=j+2;
            r[6]=base_style(bank,j);
            copy(r+8,(const u8*)banks[bank][j+1].name,64);
        } else { r[4]=r[5]=0xff; r[6]=0x2e; }
    }
}
#ifdef LUTPLUS_HOST
static void refresh(void) {}
#else
static void refresh(void)
{
    /* Invalidate the upstream comparison before the ordinary PQ notification. */
    *(volatile u8*)0x115d9055cULL=0xff;
    ((void(*)(u32))0x11cfa6b30ULL)(0);
}
#endif
static void revert(void)
{
    if(active) {
        fill(0);
        live(&stock,1);
        publish(&active,0);
        pixels=0;
        generation++;
    }
    enabled=0;
}
static int change(u32 b,int boot)
{
    if(b>count || stopped || busy || (b && (!READY || !mounted || mounted!=mount()))) return -1;
    if(b==active) return 0;
    busy=1;
    /* Two 39x33^3 banks exceed the Core slab. In single-buffer mode
     * restore stock before reusing the old buffer, including on failure. */
    if(b && active && sizes[b]+sizes[active]>capacity) {
        if(persist()) { busy=0; return -1; }
        publish(&changing,1);
        if(read32(&readers) || stopped) { publish(&changing,0); busy=0; return -1; }
        revert();
        publish(&changing,0);
        refresh();
    }
    u8 *dst=b ? stage(b) : 0;
    if(boot && b && dst) {
        u32 fingerprint;
        char key[]="b0_0";
        key[1]+=bank_number(b);
        if(api->kv_get_u32_ns(NS,key,&fingerprint) || fingerprint!=banks[b]->bytes) dst=0;
    }
    if((b && (!dst || mounted!=mount())) || stopped || (b && active && persist())) { busy=0; return -1; }
    publish(&changing,1);
    if(read32(&readers) || stopped) { publish(&changing,0); busy=0; return -1; }
    if(!b) revert();
    else {
        if(!active) {
            baseline=original();
            copy(saved_names,TITLES,STOCK_BYTES);
            live(&stock,0);
        }
        if(remember(b,0)) {
            static const u8 defaults[]={1,2,1,0,2,OFF,100,100};
            for(u32 k=0;k<2;k++) copy((u8*)&current[k],defaults,8);
        }
        pixels=dst;
        generation++;
        enabled=1;
        fill(b);
        live(&current[video()],1);
        publish(&active,b);
    }
    publish(&changing,0);
    int rc=boot ? 0 : persist();
    if(rc && b) revert();
    if(!stopped) refresh();
    busy=0;
    return rc;
}

/* All hooks below use the AAPCS64 integer register subset. Each next pointer
 * belongs to exactly one call site. Never return a pointer into the SD cache:
 * the stock object destructor needs the handle created by pq_nand_3dlut. */
typedef u64 (*native_fn)(u64,u64,u64,u64,u64);
#define ARGS u64 a,u64 b,u64 c,u64 d,u64 e
#define NEXT(name) ((native_fn)next_##name)(a,b,c,d,e)
#define HOOK(name) static void *next_##name; static u64 name(ARGS)
/* The V3.7 key task can sample card detect without a DFS request.
 * GPIO indices 0x78 / 0x7c map to active-low pins 176 / 180. */
static u32 card_slot;
static void check_card(void)
{
    if(!read32(&active) || stopped || busy) return;
#ifdef LUTPLUS_HOST
    if(mock_mount==mounted) return;
#else
    u64 detect=card_slot ? 0x11d2a91c0ULL : 0x11d2a9bc0ULL;
    /* One means present. DFS may retain its handle well after removal. */
    if(((u32(*)(void))detect)()) return;
#endif
    mounted=0;
    error=1;
    revert();
    refresh();
}
HOOK(key_task)
{
    if(!a && b) check_card();
    return NEXT(key_task);
}
#define BLOCK(name,rc) HOOK(name) { if(read32(&active)||read32(&changing)) return rc; return NEXT(name); }
BLOCK(import_file,1)
BLOCK(reload_names,0)
BLOCK(restore_names,0)
BLOCK(write_data,1)
BLOCK(restore_example,1)
BLOCK(rename_lut,0)
BLOCK(clear_lut,0)
BLOCK(reorder,0)
BLOCK(map_lut,0)
BLOCK(style_lut,0)
/* 0x11cf8d880 queues a menu_save write. Its callers poll 0x11cf8db30
 * before PRE_FLUSH. A virtual save is synchronous and has no payload.
 * Never complete a queued OEM transfer (bit 6, 0x11cf8da10). */
#ifdef LUTPLUS_HOST
static u8 pending, complete;
#else
#define pending (*(volatile u8 *)0x1160b08c4ULL)
#define complete (*(volatile u8 *)0x115d71d02ULL)
#endif
#define SAVE(name) HOOK(name) { \
    if(!read32(&active) && !read32(&changing)) return NEXT(name); \
    if(!(pending & 0x40)) complete=1; \
    return 0; }
SAVE(save0)
SAVE(save1)
SAVE(save2)
SAVE(save3)
BLOCK(names0,0)
BLOCK(names1,0)
BLOCK(names2,0)
BLOCK(names3,0)
BLOCK(names4,0)

static u32 version(u32 slot)
{
    u32 original_key=OW[0x7c01+(slot-1)*2];
    return (original_key+1+generation%254)&255;
}
HOOK(key)
{
    if(read32(&active) && a>=1 && a<=SLOTS) return version(a);
    return NEXT(key);
}
HOOK(load)
{
    if(a || b<1 || b>SLOTS || !read32(&active)) return NEXT(load);
    reader(1);
    u32 k=read32(&active);
    u8 *obj=0;
    if(!read32(&changing) && k && b<=banks[k]->n) {
        const struct row *r=banks[k]+b;
        obj=((u8 *(*)(u32,u32,u32,u32))0x11d225d90ULL)(b,r->n,version(b),base_style(k,b-1));
        if(obj) {
            copy(obj+0x14,pixels+offsets[k][b-1],r->bytes);
            api->clean_dcache(obj,0x14+r->bytes);
            diag[3]=k;
            diag[4]=b;
            diag[5]=r->n;
            diag[6]=r->crc;
            diag[2]++;
        }
    }
    reader(-1);
    return (u64)obj;
}

/* No virtual ID passes through to the stock eep setters. One profile per
 * bank and photo/video context. The two layers retain independent values. */
static void commit(u32 field)
{
    if(stopped || busy || !active) return;
    u32 v=video();
    struct selection temp;
    live(&temp,0);
    u32 start=field==0 ? 0 : field==1 ? 2 : 6;
    u32 len=field==1 ? 4 : 2;
    for(u32 i=0;i<2;i++)
        if(i==v || GS[0x5d11]!=1)
            copy((u8*)&current[i]+start,(u8*)&temp+start,len);
    diag[7]++;
    if(persist()) {
        error=2;
        if(mounted!=mount()) revert();
    }
}
/* Fn confirmation when V3.7 returns to Standard before SET. The OEM
 * style-gated setters ignore this path. Do not force a style, change
 * eligibility or persist intermediate highlights from the preview path. */
#ifdef LUTPLUS_HOST
static u8 picker_source;
#else
#define picker_source (*(volatile u8 *)0x1150d605fULL)
#endif
static int fn_confirm(u8 style)
{
    u32 k=read32(&active);
    u8 source=picker_source;
    if(!k || style!=0 || (source!=1 && source!=2) || stopped || busy) return 0;
    u16 id=GS[0x4bda] | ((u16)GS[0x4bdb]<<8);
    if(!valid(k,id)) return 0;
    GS[0x1c51]=id;
    GS[0x1c50]=id!=OFF;
    commit(0);
    refresh();
    return 1;
}
HOOK(fn_set) { if(fn_confirm((u8)a)) return 1; return NEXT(fn_set); }
HOOK(fn_list) { if(fn_confirm((u8)a)) return 1; return NEXT(fn_list); }
HOOK(fn_open)
{
    /* The style switch preceding 6d94 can reload the OW fallback.
     * Reapply the selected pair without recording a new user action. */
    u8 source=picker_source;
    if(read32(&active) && !(u8)a && (source==1 || source==2) && !busy && !stopped) {
        struct selection *s=current+video();
        GS[0x1c50]=s->rt_on;
        GS[0x1c51]=s->rt;
        return 0;
    }
    return NEXT(fn_open);
}
HOOK(set_rt)
{
    if(!read32(&active)) return NEXT(set_rt);
    if(valid(active,(u8)a)) { GS[0x1c51]=(u8)a; commit(0); }
    return 0;
}
HOOK(set_on)
{
    if(!read32(&active)) return NEXT(set_on);
    GS[0x1c50]=(u8)a;
    commit(0);
    return 0;
}
HOOK(set_id)
{
    if(!read32(&active)) return NEXT(set_id);
    if((u8)d<2 && valid(active,(u8)b)) {
        GS[0x1bc8+(u8)d]=(u8)b;
        commit(1);
    }
    return 0;
}
HOOK(set_pair)
{
    if(!read32(&active)) return NEXT(set_pair);
    GS[0x1bc6]=b;
    GS[0x1bc7]=d;
    commit(1);
    return 0;
}
HOOK(set_density)
{
    if(!read32(&active)) return NEXT(set_density);
    GS[0x1c8a]=b;
    GS[0x1c8b]=d;
    commit(2);
    return 0;
}
HOOK(get_rt) { if(read32(&active)) return current[video()].rt; return NEXT(get_rt); }
HOOK(get_on) { if(read32(&active)) return current[video()].rt_on; return NEXT(get_on); }
#define GET_LAYER(name,f) HOOK(name) { \
    if(read32(&active) && (u8)a>=0x24 && (u8)a<=0x2d && (u8)b<2) return current[video()].f[(u8)b]; \
    return NEXT(name); }
GET_LAYER(get_id,id)
GET_LAYER(get_pair,on)
GET_LAYER(get_density,density)

#include "sites.h"

static void deinit(u32 reason)
{
    (void)reason;
    publish(&stopped,1);
    revert();
}
static void list_labels(int zh)
{
    static u16 names[MAX_BANKS][10];
    labels[0]=zh ? u"原厂" : u"Stock";
    for(u32 i=1;i<=count;i++) {
        const u16 *text=zh ? u"扩展列表 " : u"List ";
        u16 *s=names[i-1];
        labels[i]=s;
        while(*text) *s++=*text++;
        *s++='0'+bank_number(i);
        *s=0;
    }
}
/* v11 copies mount.count at registration. Keep the slot indices stable
 * across bank changes and use the same RAM mirror as the OEM picker. */
#define FIRST_SLOT_ROW 3u
#define PAGE_ROWS (FIRST_SLOT_ROW+SLOTS)
static u32 rows(void) { return PAGE_ROWS; }
static const u16 *slot_title(u32 j,int zh)
{
    static u16 titles[SLOTS][32];
    const u16 *empty=zh ? u"空槽" : u"Empty";
    if(j>=SLOTS || !READY || read32(&changing) || read32(&stopped)) return empty;
    const volatile u8 *r=TITLES+j*0x308;
    if(r[4]==0xff && r[5]==0xff) return empty;
    u16 *dst=titles[j];
    /* Never expose an unbounded firmware string to FDL. Keep complete
     * surrogate pairs when truncating to the plugin title limit. */
    u32 n=0;
    while(n<31) {
        u16 c=r[8+2*n] | ((u16)r[9+2*n]<<8);
        if(c<32 || c==0xffff || (c>=0xdc00 && c<=0xdfff)) break;
        if(c>=0xd800 && c<=0xdbff) {
            if(n+2>31) break;
            u16 low=r[10+2*n] | ((u16)r[11+2*n]<<8);
            if(low<0xdc00 || low>0xdfff) break;
            dst[n++]=c;
            c=low;
        }
        dst[n++]=c;
    }
    dst[n]=0;
    return n ? dst : empty;
}
static int item(u32 i,struct s5m2_osd_item_view *v)
{
#ifdef LUTPLUS_HOST
    int zh=0;
#else
    int zh=*(volatile u32*)0x1211786f0ULL==2;
#endif
    if(!v || i>=rows()) return -1;
    if(!i) {
        list_labels(zh);
        v->name_u16=zh ? u"LUT 列表" : u"LUT bank";
        v->val_u16=labels[active];
        if(count) {
            v->val_kind=S5M2_OSD_VAL_PRESET;
            v->options=labels;
            v->option_count=count+1;
            v->current_option=active;
        }
    } else if(i==1) {
        v->name_u16=zh ? u"状态" : u"Status";
        v->val_u16=error==2 ? (zh ? u"保存失败" : u"Save failed") :
          error ? (zh ? u"请检查存储卡" : u"Check card") :
          !count ? (zh ? u"无列表" : u"No lists") :
          active ? (zh ? u"只读" : u"Read only") : (zh ? u"原厂" : u"Stock");
    } else if(i==2) {
        v->name_u16=zh ? u"恢复原厂列表" : u"Use stock library";
        v->val_kind=S5M2_OSD_VAL_ACTION;
    } else {
        static u16 labels_set[SLOTS][7];
        u32 j=i-FIRST_SLOT_ROW, number=j+1;
        u16 *s=labels_set[j];
        v->name_u16=s;
        *s++='S'; *s++='e'; *s++='t'; *s++=' ';
        if(number>=10) *s++='0'+number/10;
        *s++='0'+number%10;
        *s=0;
        v->val_u16=slot_title(j,zh);
        /* ui_move skips INFO. ACTION permits scrolling past row six. */
        v->val_kind=S5M2_OSD_VAL_ACTION;
    }
    return 0;
}
static int action(u32 i,u32 op)
{
    int rc;
    if(op==S5M2_OSD_ACT_MODE_CHANGED) {
        if(active && mounted!=mount()) { revert(); error=1; }
        else if(active) { fill(active); live(&current[video()],1); refresh(); }
        return 0;
    }
    if(i>=FIRST_SLOT_ROW) return i<PAGE_ROWS ? 0 : -1;
    if(op==S5M2_OSD_ACT_RESET || op==S5M2_OSD_ACT_RESET_PAGE || (i==2 && op==S5M2_OSD_ACT_TOGGLE))
        rc=change(0,0);
    else if(i==0 && op>=S5M2_OSD_ACT_SELECT) rc=change(op-S5M2_OSD_ACT_SELECT,0);
    else return -1;
    error=rc!=0;
    return rc;
}
static const struct s5m2_osd_page_desc page={
    .tab_title=u"LUT Plus",.get_count=rows,.get_item=item,.on_action=action
};
static const struct s5m2_osd_mount menu={
    .category=S5M2_OSD_SHOOT,.kind=S5M2_OSD_SUBPAGE,.order=200,
    .title={u"LUT Plus",u"LUT 扩展"},.icon=S5M2_ICON_COLOR,.count=PAGE_ROWS,
    .flags=S5M2_OSD_MODE_EDGE,.summary=S5M2_OSD_SUMMARY_VALUE
};
int mod_main(const struct s5m2_core_api *core)
{
    if(!core || core->magic!=S5M2_CORE_API_MAGIC || core->api_ver<11 ||
       core->fw_ver!=LMOD_TARGET_FW || !core->osd_mount || !core->verify_fingerprints ||
       !core->register_deinit || !core->register_guarded_setting || !core->guarded_setting_sync ||
       !core->hook_inline || !core->hook_bl || !core->file_read || !core->heap_alloc || !core->heap_free ||
       !core->osd_register_page || !core->kv_get_u32_ns || !core->kv_set_u32_ns ||
       !core->clean_dcache || !core->kv_flush) return -1;
    if(installed || stopped) return 0;
    api=core;
    labels[0]=*(volatile u32*)0x1211786f0ULL==2 ? u"原厂" : u"Stock";
    card_slot=*(volatile u32 *)(LMOD_STATE_VA+0x128);
    int scan=discover();
    if(!count) {
        if(scratch) api->heap_free(scratch);
        if(raw) api->heap_free(raw);
        scratch=0;
        raw=0;
        if(scan || catalog()) error=1;
    }
    list_labels(*(volatile u32*)0x1211786f0ULL==2);
    /* Core calls the comparison address eep_va. Our authoritative flag
     * lives in this module's RAM, never in eep_ow. LIVE_ONLY would skip
     * edge sync. Core clears this flag before deinit restores the view. */
    static const struct s5m2_guarded_setting guard={
        .kv_key="gs_virtual",.eep_va=(u64)&enabled,.custom_val=1,
        .width=4,.flags=S5M2_GS_FLAG_RESTORE_ON_BOOT
    };
    int rc=api->register_deinit(deinit);
    if(!rc) rc=api->register_guarded_setting(&guard);
    if(rc==S5M2_GS_RESTORED) rc=0;
    if(!rc && count) rc=install_sites();
    if(!rc) rc=api->osd_register_page(&page);
    if(!rc) rc=api->osd_mount(&menu,1);
    if(rc) return rc;
    installed=1;
    u32 last=0, prior=0;
    if(enabled && count && !api->kv_get_u32_ns(NS,"bank",&last) && last &&
       !api->kv_get_u32_ns(NS,"baseline",&prior) && original()==prior) {
        u32 i=1;
        while(i<=count && bank_number(i)!=last) ++i;
        if(i>count || change(i,1)) error=1;
    }
    if(enabled && !active) {
        enabled=0;
        if(count && (api->kv_set_u32_ns(NS,"bank",0) ||
                     api->guarded_setting_sync(NS)<0 || api->kv_flush())) error=2;
    }
    return 0;
}
