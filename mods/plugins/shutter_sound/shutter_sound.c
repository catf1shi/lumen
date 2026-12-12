/* S5M2 V3.7 electronic shutter PCM. Playback DMA always uses firmware storage. */
#include "../../sd_loader/core_api.h"

#define RAW_PATH "\\LUMIX\\SHUTTER.RAW"
#define MAX_BYTES 65536u
#define PAGE_PAIR 2048u
#define GET_DATA_BL 0x11ce1ac20ULL
#define LOAD_DIAG   0x11ce1b860ULL
#define FP(a,v) {a, v, 0xffffffffu}

static const struct s5m2_insn_fp fingerprints[] = {
    FP(0x11ca376f4, 0xb0f97830), FP(0x11ca36c0c, 0xd0f97830),
    FP(GET_DATA_BL, 0x940002b8), FP(LOAD_DIAG, 0xa9ba53f3),
    FP(0x11ce1b7c0, 0xf94006a2), FP(0x11ce1b7c8, 0xb9402805),
    FP(0x11ce1b838, 0x15cb86dc), FP(0x11ce1b83c, 1),
    FP(0x11ce1b840, 0x15cb8700), FP(0x11ce1b844, 1),
    FP(0x11ce1b848, 0x15ce9440), FP(0x11ce1b84c, 1),
    FP(0x11ce1b850, 0x0fa3de80), FP(0x11ce1b854, 1),
    FP(0x11ce1baa8, 0x15cb8700), FP(0x11ce1baac, 1),
    FP(0x11ce1ac34, 0x1ad52681), FP(0x11d26f4fc, 0x52800280),
    FP(0x11d26f494, 0x528001c0), FP(0x11d26f56c, 0x52800220)
};
#ifdef SHUTTER_HOST
static u8 audio[200000];
static u32 diag_flag, diag_size;
static u64 rows[28][8];
#else
#define audio ((u8 *)0x115cb8700ULL)
#define diag_flag (*(volatile u32 *)0x115cb86dcULL)
#define diag_size (*(volatile u32 *)0x115ce9440ULL)
#define rows ((const volatile u64 (*)[8])0x10fa3de80ULL)
#endif
_Static_assert(MAX_BYTES * 3 <= 0x115ce9440ULL - 0x115cb8700ULL, "native PCM space");

static const struct s5m2_core_api *api;
static u32 owner, padded, enabled, installed, selected, shutting_down;
static u32 *frames;
static u64 mounted;
enum buffer_state { AVAILABLE, COPYING, OWNED, RELEASED };
static u32 state, issued, pending;
typedef u64 (*get_fn)(u32, u32, u64 *, u32 *);
typedef int (*diag_fn)(int, void *);
static void *next_get, *next_diag;

static u32 acquire(const u32 *word)
{
    u32 value = __atomic_load_n(word, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    return value;
}

static void publish(u32 *word, u32 value)
{
    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(word, value, __ATOMIC_RELAXED);
}

/* Use the same RTOS lock as PlaySound. Hold it only for a state transition,
 * never while reading the card, clearing samples, or calling another hook. */
static u32 lock_audio(void)
{
#ifdef SHUTTER_HOST
    return 0;
#else
    return ((u32 (*)(u32))0x11ca376f4ULL)(5);
#endif
}
static void unlock_audio(u32 token)
{
#ifdef SHUTTER_HOST
    (void)token;
#else
    ((void (*)(u32, u32))0x11ca36c0cULL)(5, token);
#endif
}

static u32 begin_transfer(void)
{
    u32 token = lock_audio();
    u32 old = acquire(&state);
    if (old == AVAILABLE || old == OWNED) publish(&state, COPYING);
    unlock_audio(token);
    return old;
}
static int tag(const u8 *p, const char *s, u32 n)
{
    for (u32 i = 0; i < n; ++i)
        if (p[i] != (u8)s[i]) return 0;
    return 1;
}

static int valid_pcm(const u8 *p, u32 n)
{
    if (n < 4 || n > MAX_BYTES || n % 4) return 0;
    if (tag(p,"RIFF",4) || tag(p,"RIFX",4) || tag(p,"RF64",4) ||
        tag(p,"BW64",4) || tag(p,"FORM",4) || tag(p,"fLaC",4) ||
        tag(p,"OggS",4) || tag(p,"caff",4) || tag(p,".snd",4) ||
        tag(p,"ID3",3) || (n >= 8 && tag(p+4,"ftyp",4))) return 0;
    return 1;
}

#include "shutter_catalog.h"

static void copy_samples(u32 length)
{
    for (u32 j = 0; j < length*3/4; ++j) ((u32 *)audio)[j] = frames[j];
    api->clean_dcache(audio, length*3);
}

static u64 get_data(u32 id, u32 freq, u64 *addr, u32 *size)
{
    u64 rc = ((get_fn)next_get)(id, freq, addr, size);
    if (id < 14 || id > 22 || (freq != 2 && freq != 3) ||
        !acquire(&enabled) ||
        acquire(&state) != OWNED || diag_flag) return rc;
    if (card_mount() != mounted) {
        publish(&enabled, 0);
        return rc;
    }
    u32 first = freq == 2 ? 1 : 3;
    if (!*addr || (*addr != rows[id][first] && *addr != rows[id][first+1]) ||
        *size != (u32)rows[id][5] * (freq-1)) return rc;
    u32 token = lock_audio();
    if (!enabled || state != OWNED || shutting_down) {
        unlock_audio(token);
        return rc;
    }
    u32 length = padded;
    issued = 1;
    u32 refresh = pending;
    if (refresh) {
        publish(&state, COPYING);
        pending = 0;
    }
    unlock_audio(token);
    /* PlaySound's serial audio task has requested the next source. Keep any
     * previously submitted DMA buffer intact until this handoff. */
    if (refresh) {
        copy_samples(length);
        publish(&state, OWNED);
    }
    *addr = (u64)audio + (freq == 3 ? length : 0);
    *size = length * (freq-1);
    return rc;
}

/* The native diagnostic command can claim its buffer back for the rest of this
 * load. Undo only our data patch before handing control to its original reader. */
static int load_diagnostic(int argc, void *argv)
{
    u32 old = begin_transfer();
    if (old == RELEASED) return ((diag_fn)next_diag)(argc, argv);
    if (old == COPYING) return -8;
    if (old == OWNED) api->rollback_owner(owner);
    publish(&state, RELEASED);
    return ((diag_fn)next_diag)(argc, argv);
}

static void deinit(u32 reason)
{
    (void)reason;
    publish(&shutting_down, 1);
    publish(&enabled, 0);
    selected = 0;
    /* Core owns the heap allocation, hooks and native-buffer rollback. */
}

static int load_sound(u32 i)
{
    if (!i) {
        publish(&enabled, 0);
        selected = 0;
        return 0;
    }
    if (acquire(&state) != OWNED || begin_transfer() != OWNED) {
        publish(&enabled, 0);
        selected = 0;
        return -1;
    }
    publish(&enabled, 0);
    selected = 0;
    char path[32];
    u32 n, length;
    if (acquire(&shutting_down) || !mounted || card_mount() != mounted ||
        !read_pcm(sound_path(i, path), frames, &n) || diag_flag || diag_size) {
        publish(&state, OWNED);
        return -1;
    }
    length = (n + PAGE_PAIR-1) & ~(PAGE_PAIR-1);
    for (u32 j = n/4; j < length/4; ++j) frames[j] = 0;
    u32 *high = frames + length/4;
    for (u32 j = 0; j < length/4; ++j) high[2*j] = high[2*j+1] = frames[j];
    /* Only initialization reserves firmware memory. Menu callbacks never
     * allocate a patch under the Core's ambient (last initialized) owner. */
    pending = issued;
    if (!pending) copy_samples(length);
    publish(&padded, length);
    if (!acquire(&shutting_down)) {
        selected = i;
        publish(&enabled, 1);
    }
    publish(&state, OWNED);
    if (!selected) return -1;
    return 0;
}

static u32 row_count(void) { return 1; }
static int get_item(u32 row, struct s5m2_osd_item_view *v)
{
    if (row || !v) return -1;
    int zh = !!chinese_font();
    v->name_u16 = zh ? u"快门声" : u"Shutter sound";
    v->val_kind = S5M2_OSD_VAL_PRESET;
    v->current_option = acquire(&enabled) && acquire(&state) == OWNED ? selected : 0;
    v->options = options[zh];
    v->val_u16 = v->options[v->current_option];
    v->option_count = option_count;
    return 0;
}

static const char *const keys[] = {"name_lo", "name_hi"};

static int select_sound(u32 row, u32 action)
{
    if (row || acquire(&shutting_down)) return -1;
    if (action != S5M2_OSD_ACT_RESET && action < S5M2_OSD_ACT_SELECT) return 0;
    u32 i = action == S5M2_OSD_ACT_RESET ? 0 : action - S5M2_OSD_ACT_SELECT;
    if (i >= option_count) return -1;
    if (!mounted || card_mount() != mounted) {
        load_sound(0);
        return -1;
    }
    u32 previous[2] = {0, 0}, next[2];
    for (u32 k = 0; k < 2; ++k) api->kv_get_u32_ns("shutter", keys[k], &previous[k]);
    int rc = load_sound(i);
    if (acquire(&shutting_down) || !mounted || card_mount() != mounted) {
        load_sound(0);
        return -1;
    }
    sound_key(selected, next);
    for (u32 k = 0; k < 2; ++k) {
        if (api->kv_set_u32_ns("shutter", keys[k], next[k])) goto failed;
    }
    if (api->kv_flush()) goto failed;
    api->guarded_setting_sync("shutter");
    return rc;
failed:
    for (u32 k = 0; k < 2; ++k) api->kv_set_u32_ns("shutter", keys[k], previous[k]);
    load_sound(0);
    return -1;
}

static struct s5m2_osd_page_desc page = {
    .tab_title = u"Shutter", .tab_sub = u"Electronic shutter",
    .get_count = row_count, .get_item = get_item, .on_action = select_sound
};

static const struct s5m2_osd_mount sound_menu = {
    .category=S5M2_OSD_SHOOT, .order=200, .first=0, .count=1,
    .icon=S5M2_ICON_SOUND, .title={u"Shutter sound",u"自定义快门声"}
};

int mod_main(const struct s5m2_core_api *core)
{
    if (!core || core->magic != S5M2_CORE_API_MAGIC || core->api_ver < 9 ||
        core->fw_ver != LMOD_TARGET_FW || !core->verify_fingerprints ||
        !core->file_read || !core->heap_alloc || !core->clean_dcache ||
        !core->osd_register_page || !core->register_guarded_setting ||
        !core->guarded_setting_sync || !core->kv_get_u32_ns || !core->kv_set_u32_ns ||
        !core->kv_flush || !core->hook_bl || !core->hook_inline ||
        !core->register_deinit || !core->patch_zero_fill || !core->rollback_owner) return -1;
    api = core;
    owner = core->owner_slot;
    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, fingerprints,
                                 sizeof(fingerprints)/sizeof(fingerprints[0]))) return -2;
    if (acquire(&shutting_down)) return 0;
    if (!frames) frames = api->heap_alloc(MAX_BYTES * 3, S5M2_HEAP_ZERO);
    if (!frames) return -3;
    if (!installed) {
        static const struct s5m2_guarded_setting guard = {
            .kv_key = "playing", .live_va = (u64)&enabled, .custom_val = 1,
            .width = 4, .flags = S5M2_GS_FLAG_LIVE_ONLY
        };
        u32 handle;
        page.tab_title = chinese_font() ? u"快门声" : u"Shutter";
        page.tab_sub = chinese_font() ? u"电子快门" : u"Electronic shutter";
        int rc = api->register_deinit(deinit);
        if (!rc) rc = api->register_guarded_setting(&guard);
        if (!rc) rc = api->osd_register_page(&page);
        if (!rc && api->api_ver >= 11 && api->osd_mount)
            rc = api->osd_mount(&sound_menu,1);
        if (!rc) rc = api->hook_inline(LOAD_DIAG, (void *)load_diagnostic, &handle, &next_diag);
        if (!rc) rc = api->hook_bl(GET_DATA_BL, (void *)get_data, &handle, &next_get);
        if (rc) return rc;
        installed = 1;
        if (!diag_flag && !diag_size && begin_transfer() == AVAILABLE) {
            rc = api->patch_zero_fill((u64)audio, frames, MAX_BYTES * 3);
            publish(&state, rc ? RELEASED : OWNED);
        } else {
            publish(&state, RELEASED);
        }
    }
    publish(&enabled, 0);
    mounted = card_mount();
    u32 previous = begin_transfer();
    if (previous == COPYING) return 0;
    scan_sounds(mounted, frames);
    publish(&state, previous);
    u32 saved[2], i = 0;
    int lo = api->kv_get_u32_ns("shutter", keys[0], &saved[0]);
    int hi = api->kv_get_u32_ns("shutter", keys[1], &saved[1]);
    if (!lo && !hi) {
        for (u32 j = 1; j < option_count; ++j) {
            u32 id[2];
            sound_key(j, id);
            if (id[0] == saved[0] && id[1] == saved[1]) { i = j; break; }
        }
    } else if (lo == -2 && hi == -2) {
        i = legacy_index;
    }
    (void)load_sound(i);
    return 0;
}
