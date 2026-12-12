/* Host exercise of the same entry, get-data handler and diagnostic handoff as the LMD. */
#define SHUTTER_HOST
#include "shutter_sound.c"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

static u8 file[MAX_BYTES + 4];
static u32 length, installs, frees, rollbacks, written, diag_calls;
static int read_error, fail_verify, fail_alloc, fail_hook;
static void *alloc_fn(u64 n, u32 flags) {
    assert(n == MAX_BYTES * 3 && flags == S5M2_HEAP_ZERO);
    return fail_alloc ? NULL : calloc(1, n);
}
static int free_fn(void *p) { free(p); ++frees; return 0; }
static u32 creates, scans, reads, flushes, syncs, mount_id = 7;
static int populated, reversed, has_legacy, flush_error, has_key[2];
static u32 saved[2];
static u64 card_mount(void) { return mount_id; }
static int scan_mount(u64 mount) {
    assert(mount && mount == mount_id);
    if (!creates) ++creates;
    ++scans;
    const void *ctx[] = {NULL, &catalog};
    if (populated) {
        const char *entries[] = {"../X.RAW", "B.wav", "Bad.raw", "odd.raw", "big.raw",
            reversed ? "beta.RAW" : "Alpha.raw", reversed ? "alpha.raw" : "Beta.raw"};
        for (u32 i = 0; i < sizeof(entries)/sizeof(entries[0]); ++i)
            assert(collect_raw(entries[i], ctx) == 1);
    }
    return 0;
}
static int read_fn(const char *p, void *dst, u32 max, u32 *got) {
    ++reads;
    if (read_error) return -5;
    if (!strcmp(p, SOUND_DIR "\\BAD.RAW")) { memcpy(dst, "RIFF", 4); *got=4; return 0; }
    if (!strcmp(p, SOUND_DIR "\\ODD.RAW")) { *got=3; return 0; }
    if (!strcmp(p, SOUND_DIR "\\BIG.RAW")) return -4;
    if (!strcmp(p, RAW_PATH)) {
        if (!has_legacy) return -3;
    } else if (strcmp(p, SOUND_DIR "\\ALPHA.RAW") && strcmp(p, SOUND_DIR "\\BETA.RAW"))
        return -3;
    if (length > max || !length) return -4;
    memcpy(dst, file, length); *got = length;
    if (!strcmp(p, SOUND_DIR "\\BETA.RAW")) ((u8 *)dst)[0] = 77;
    return 0;
}
static int reg_page(const struct s5m2_osd_page_desc *p) {
    assert(p == &page && p->get_count() == 1); return 0;
}
static int reg_guard(const struct s5m2_guarded_setting *g) {
    assert(g->live_va == (u64)&enabled && !g->eep_va && g->fallback_val == 0 &&
           g->custom_val == 1 && g->flags == S5M2_GS_FLAG_LIVE_ONLY); return 0;
}
static int key_index(const char *ns, const char *key) {
    assert(!strcmp(ns, "shutter"));
    if (!strcmp(keys[0], key)) return 0;
    assert(!strcmp(keys[1], key)); return 1;
}
static int get_key(const char *ns, const char *key, u32 *out) {
    int k = key_index(ns, key); if (!has_key[k]) return -2;
    *out = saved[k]; return 0;
}
static int set_key(const char *ns, const char *key, u32 value) {
    int k = key_index(ns, key); has_key[k] = 1; saved[k] = value; return 0;
}
static int flush(void) { ++flushes; return flush_error; }
static int sync_guard(const char *ns) { assert(!strcmp(ns,"shutter")); ++syncs; return 0; }
static void clean(const void *p, u32 n) { assert(p == audio && n <= sizeof(audio)); }
static int verify(u32 component, const struct s5m2_insn_fp *fp, u32 n) {
    assert(component == S5M2_COMP_06_COMPRESS_PR && fp == fingerprints && n > 10);
    return fail_verify;
}
static int patch(u64 address, const void *pcm, u32 len) {
    assert(address == (u64)audio && len <= sizeof(audio));
    for (u32 i = 0; i < len; ++i) if (audio[i]) return -2;
    memcpy(audio, pcm, len); written = len; return 0;
}
static int undo(u32 id) {
    assert(id == 4); memset(audio, 0, written); written = 0; ++rollbacks; return 1;
}
static int reg_deinit(s5m2_deinit_fn f) { assert(f == deinit); return 0; }
static u64 orig_addr;
static u32 orig_size;
static u64 stock(u32 id, u32 freq, u64 *a, u32 *s) {
    (void)id; (void)freq; *a = orig_addr; *s = orig_size; return 123;
}
static int diagnostic(int argc, void *argv) {
    assert(argc == 2 && !argv); ++diag_calls; return 17;
}
static int hook(u64 addr, void *fn, u32 *handle, void **next) {
    assert(addr == LOAD_DIAG || addr == GET_DATA_BL);
    if (addr == LOAD_DIAG) { assert(fn == (void *)load_diagnostic); *next = (void *)diagnostic; }
    else { assert(fn == (void *)get_data); *next = (void *)stock; }
    *handle = ++installs; return installs == (u32)fail_hook ? -3 : 0;
}
static struct s5m2_core_api mock = {
    .magic=S5M2_CORE_API_MAGIC, .api_ver=9, .fw_ver=LMOD_TARGET_FW, .owner_slot=4,
    .heap_alloc=alloc_fn, .heap_free=free_fn, .file_read=read_fn, .register_deinit=reg_deinit,
    .verify_fingerprints=verify, .hook_inline=hook, .hook_bl=hook,
    .osd_register_page=reg_page, .register_guarded_setting=reg_guard, .guarded_setting_sync=sync_guard,
    .kv_get_u32_ns=get_key, .kv_set_u32_ns=set_key, .kv_flush=flush, .clean_dcache=clean,
    .patch_zero_fill=patch, .rollback_owner=undo
};
static void lookup(u32 id, u32 freq, int custom) {
    u64 a; u32 s;
    assert(get_data(id, freq, &a, &s) == 123);
    assert(a == (custom ? (u64)audio + (freq == 3 ? padded : 0) : orig_addr));
    assert(s == (custom ? padded * (freq-1) : orig_size));
}
int main(void) {
    fail_verify = 1; assert(mod_main(&mock) < 0 && !frees); fail_verify = 0;
    fail_alloc = 1; assert(mod_main(&mock) < 0 && !frees); fail_alloc = 0;
    fail_hook = 2; assert(mod_main(&mock) == -3 && !written && !installed);
    installs = 0; fail_hook = 0;
    assert(!mod_main(&mock) && creates == 1 && scans == 1 && option_count == 1 && !enabled);
    length = 4; file[0] = file[2] = 9;
    assert(valid_pcm(file, 4));
    memcpy(file + 4, "ftyp", 4); assert(!valid_pcm(file, 8));
    memset(file+4, 0, 4);
    has_legacy = populated = 1;
    assert(!mod_main(&mock) && option_count == 4 && selected == legacy_index && enabled);
    assert(installs == 2 && written == MAX_BYTES * 3);
    assert(!select_sound(0, S5M2_OSD_ACT_SELECT+2) && audio[0] == 77 && syncs == 1);
    reversed = 1; assert(!mod_main(&mock) && selected == 1 && audio[0] == 77);
    struct s5m2_osd_item_view v = {0};
    assert(!get_item(0,&v) && v.options[v.current_option][0] == 'B');
    assert(!select_sound(0, S5M2_OSD_ACT_SELECT) && !selected && !enabled);
    assert(!mod_main(&mock) && !enabled); /* Stock survives a valid legacy file. */
    assert(!select_sound(0, S5M2_OSD_ACT_SELECT+2));
    assert(!memcmp(audio, file, 4) && !memcmp(audio+2048, file, 4));
    assert(!memcmp(audio+2052, file, 4));
    for (u32 i = 4; i < 2048; ++i) assert(!audio[i]);
    for (u32 id = 0; id < 28; ++id) {
        rows[id][5] = 38400;
        for (u32 k = 1; k <= 4; ++k) {
            rows[id][k] = 0x123400 + 128*k;
            orig_addr = rows[id][k]; orig_size = k < 3 ? 38400 : 76800;
            lookup(id, k < 3 ? 2 : 3, id >= 14 && id <= 22);
        }
    }
    /* After a DMA address has been returned, the menu may stage another clip,
     * but only the next matching playback request may replace its samples. */
    assert(!select_sound(0,S5M2_OSD_ACT_SELECT+1) && audio[0] == 9 && pending);
    orig_addr = rows[20][1]; orig_size = 38400; lookup(20,2,1);
    assert(audio[0] == 77 && !pending);
    orig_addr = 1; lookup(20, 2, 0);
    orig_addr = rows[20][1]; orig_size = 3; lookup(20, 2, 0);
    orig_size = 38400; lookup(20, 1, 0); diag_flag = 1; lookup(20, 2, 0); diag_flag = 0;
    mount_id = 0; lookup(20,2,0); assert(!enabled);
    u32 before = flushes;
    assert(select_sound(0,S5M2_OSD_ACT_SELECT+1) && flushes == before);
    mount_id = 7;
    length = MAX_BYTES + 4; assert(select_sound(0,S5M2_OSD_ACT_SELECT+2) && !enabled);
    length = MAX_BYTES; assert(!select_sound(0,S5M2_OSD_ACT_SELECT+2)); lookup(20,2,1);
    read_error = 1; assert(select_sound(0,S5M2_OSD_ACT_SELECT+1) && !enabled); read_error = 0;
    diag_size = 1; assert(select_sound(0,S5M2_OSD_ACT_SELECT+1) && !enabled); diag_size = 0;
    flush_error = 1; assert(select_sound(0,S5M2_OSD_ACT_SELECT+1) && !enabled); flush_error = 0;
    assert(!select_sound(0,S5M2_OSD_ACT_SELECT+1));
    u32 prev_reads = reads, prev_flushes = flushes;
    deinit(S5M2_DEINIT_PRE_FLUSH); lookup(20, 2, 0);
    assert(select_sound(0,S5M2_OSD_ACT_SELECT+2) && reads == prev_reads && flushes == prev_flushes);
    assert(load_diagnostic(2, NULL) == 17 && !written && rollbacks == 1);
    assert(load_diagnostic(2, NULL) == 17 && diag_calls == 2 && rollbacks == 1);
    assert(!mod_main(&mock) && !enabled);
    state = COPYING; assert(load_diagnostic(2, NULL) == -8 && diag_calls == 2);
    free_fn(frames);
    return 0;
}
