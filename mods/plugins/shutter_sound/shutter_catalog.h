/* V3.7 DFS uses short names. FindFirst invokes the visitor inside DFS:
 * collect names only and open files after FindClose. */
#define SOUND_DIR "\\LUMIX\\SHUTTER"
#define SOUND_PATTERN SOUND_DIR "\\*.RAW"
#define SOUND_CAP 64u
struct sound_name { char text[13]; };
struct sound_list {
    struct sound_name names[SOUND_CAP];
    u32 count;
};

static struct sound_list catalog;
static u16 labels[SOUND_CAP][13];
static const u16 *options[2][SOUND_CAP + 2];
static u32 option_count, legacy_index;

static int chinese_font(void)
{
#ifdef SHUTTER_HOST
    return 0;
#else
    /* FDL current language, shared with the Core renderer (V3.7). */
    return *(const volatile u32 *)0x1211786F0ULL == 2;
#endif
}

static char upper(char c) { return c >= 'a' && c <= 'z' ? (char)(c - 32) : c; }

static int collect_raw(const char *name, const void *const *context)
{
    struct sound_list *list = (struct sound_list *)context[1];
    u32 n = 0;
    while (n < 8 && name[n] && name[n] != '.') {
        char c = name[n++];
        if ((u8)c < 0x20 || (u8)c > 0x7e || c == '/' || c == '\\' || c == ':') return 1;
    }
    if (!n || name[n] != '.' || upper(name[n+1]) != 'R' ||
        upper(name[n+2]) != 'A' || upper(name[n+3]) != 'W' || name[n+4] ||
        list->count == SOUND_CAP) return 1;
    struct sound_name *dst = &list->names[list->count++];
    for (u32 i = 0; i <= n+4; ++i) dst->text[i] = upper(name[i]);
    return 1;
}

#ifdef SHUTTER_HOST
static u64 card_mount(void);
static int scan_mount(u64 mount);
#else
static u64 card_mount(void)
{
    u32 slot = *(const volatile u32 *)(LMOD_STATE_VA + 0x128);
    u64 mount = 0;
    if (slot > 1 || (((int (*)(u32, u64 *))0x11cf342c0ULL)(slot, &mount) & 0xffff))
        return 0;
    return mount;
}

static int scan_mount(u64 mount)
{
    /* Stock MkDir caller 0x11ee5e558 and FindFirst/Close caller 0x11ee5a4f0.
     * Its visitor at 0x11ee59870 receives name and context (user pointer at +8). */
    static const struct {
        const char *path;
        u64 mode, reserved;
        int (*visit)(const char *, const void *const *);
        void *user;
    } query = {SOUND_PATTERN, 3, 0, collect_raw, &catalog};
    u64 search = 0, token = 0;
    u32 count = 0;
    int rc = ((int (*)(u64, const char *, void *))0x11cf33620ULL)(mount, SOUND_DIR, 0) & 0xffff;
    if (rc && rc != 0xa406) return rc;
    rc = ((int (*)(u64, const void *, u64 *, void *, u32 *, u32, u64 *))0x11cf33ae0ULL)
        (mount, &query, &search, 0, &count, 0, &token) & 0xffff;
    if (search) ((int (*)(u64, u64))0x11cf33e10ULL)(search, token);
    return rc == 0xa508 ? 0 : rc;
}
#endif

static const char *sound_path(u32 i, char path[32])
{
    if (i == legacy_index && i) return RAW_PATH;
    const char prefix[] = SOUND_DIR "\\";
    u32 pos = 0;
    while (prefix[pos]) { path[pos] = prefix[pos]; ++pos; }
    const char *name = catalog.names[i-1].text;
    for (u32 j = 0; (path[pos++] = name[j]) != 0; ++j) {}
    return path;
}

static int read_pcm(const char *path, u32 *frames, u32 *n)
{
    return !api->file_read(path, frames, MAX_BYTES, n) && valid_pcm((const u8 *)frames, *n);
}

static void scan_sounds(u64 mount, u32 *frames)
{
    catalog.count = 0;
    option_count = 1;
    options[0][0] = u"Stock";
    options[1][0] = u"原厂默认";
    legacy_index = 0;
    if (!mount) return;
    if (scan_mount(mount)) catalog.count = 0;
    u32 n;
    for (u32 i = 0; i < catalog.count; ++i) {
        char path[32];
        if (!read_pcm(sound_path(i+1, path), frames, &n)) continue;
        u32 j = option_count++ - 1;
        for (u32 k = 0; k < 13; ++k) {
            char c = catalog.names[i].text[k];
            catalog.names[j].text[k] = c;
            labels[j][k] = (u8)c;
        }
        options[0][j+1] = options[1][j+1] = labels[j];
    }
    if (read_pcm(RAW_PATH, frames, &n)) {
        legacy_index = option_count++;
        options[0][legacy_index] = u"Legacy SHUTTER.RAW";
        options[1][legacy_index] = u"旧版 SHUTTER.RAW";
    }
}

/* Two words encode the full case-folded 8.3 stem. The extension is always RAW. */
static void sound_key(u32 i, u32 words[2])
{
    words[0] = words[1] = 0;
    if (!i) return;
    if (i == legacy_index) { words[0] = 1; return; }
    const char *name = catalog.names[i-1].text;
    for (u32 k = 0; k < 8 && name[k] != '.'; ++k)
        words[k/4] |= (u32)(u8)name[k] << (8 * (k%4));
}
