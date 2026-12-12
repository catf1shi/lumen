/* Include after the DFS adapter. One directory or one bounded file chunk per
 * step. No DFS operation inside a Find visitor, no recursion on the RTOS stack. */
#define ROOT_DIR "\\LUMIX"
#define MAX_PATH 128
#define MAX_ITEMS 256
#define CHUNK 32768
#define BATCH 96

struct entry {
    char path[MAX_PATH];
    u32 parent, dir, crc, seen;
    u64 size;
};
struct transfer {
    struct entry items[MAX_ITEMS];
    u32 count, index, core, list, crc;
    u64 in, out, offset;
    u8 first[CHUNK], second[CHUNK];
};
static struct transfer tree;
static u8 records[BATCH][0x438] __attribute__((aligned(16)));

static int same(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

/* Reject aliases, traversal, separators, wildcard characters, non-ASCII
 * and noncanonical names. Never silently skip a record. */
static int child(char *dst, const char *parent, const char *name)
{
    u32 n = 0, stem = 0, ext = 0, dot = 0;
    while (parent[n]) { dst[n] = parent[n]; ++n; }
    if (n + 2 >= MAX_PATH) return -1;
    dst[n++] = '\\';
    for (u32 j = 0; name[j]; ++j) {
        char c = name[j];
        if (j >= 12 || n >= MAX_PATH-1) return -1;
        if (c == '.') {
            if (dot || !stem) return -1;
            dot = 1;
        } else {
            const char *allowed = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-!#$%&'()@^`{}";
            while (*allowed && *allowed != c) ++allowed;
            if (!*allowed || (dot ? ++ext > 3 : ++stem > 8)) return -1;
        }
        dst[n++] = c;
    }
    dst[n] = 0;
    return !stem || (dot && !ext) ? -1 : 0;
}

static void reset_tree(void)
{
    tree.count = 1;
    tree.index = tree.core = tree.list = 0;
    tree.in = tree.out = 0;
    tree.items[0].dir = 1;
    for (u32 i = 0; i < sizeof(ROOT_DIR); ++i) tree.items[0].path[i] = ROOT_DIR[i];
}

static int directory(u64 mount, u32 parent, int build)
{
    const char *base = tree.items[parent].path;
    char pattern[MAX_PATH+5], path[MAX_PATH];
    u32 n = 0, count = 0;
    while (base[n]) { pattern[n] = base[n]; ++n; }
    for (u32 i = 0; i < 5; ++i) pattern[n+i] = "\\*.*"[i];
    if (find(mount, pattern, &count) || count >= BATCH) return -1;
    for (u32 i = 1; i < tree.count; ++i)
        if (tree.items[i].parent == parent) tree.items[i].seen = 0;
    for (u32 j = 0; j < count; ++j) {
        const u8 *r = records[j];
        u32 attr = r[0x410];
        u64 size = 0;
        for (u32 k = 0; k < 8; ++k) size |= (u64)r[0x408+k] << (8*k);
        if ((attr & ~0x30u) || child(path, base, (const char *)r)) return -1;
        u32 dir = !!(attr & 16);
        u32 i = 1;
        while (i < tree.count && !same(path, tree.items[i].path)) ++i;
        if (build) {
            if (i != tree.count || i >= MAX_ITEMS) return -1;
            struct entry *e = &tree.items[tree.count++];
            e->dir = dir;
            e->parent = parent;
            e->size = size;
            for (u32 k = 0; (e->path[k] = path[k]) != 0; ++k) {}
            if (!dir && size && same(path, ROOT_DIR "\\LUMEN.LMD")) tree.core = i;
            if (!dir && size && same(path, ROOT_DIR "\\MODS\\LIST.TXT")) tree.list = i;
        } else {
            if (i == tree.count) return -1;
            struct entry *e = &tree.items[i];
            if (e->seen || e->dir != dir || (!dir && e->size != size)) return -1;
            e->seen = 1;
        }
    }
    if (!build)
        for (u32 i = 1; i < tree.count; ++i)
            if (tree.items[i].parent == parent && !tree.items[i].seen) return -1;
    return 0;
}

static int close_pair(void)
{
    int bad = 0;
    if (tree.out && close_file(tree.out)) bad = 1;
    if (tree.in && close_file(tree.in)) bad = 1;
    tree.in = tree.out = 0;
    return bad;
}

static u32 crc_step(u32 crc, const u8 *p, u32 n)
{
    while (n--) {
        crc ^= *p++;
        for (u32 i = 0; i < 8; ++i) crc = (crc >> 1) ^ (0xedb88320u & (0u-(crc & 1)));
    }
    return crc;
}

/* Source -> destination. Verification reopens both, compares every byte
 * and checks against the CRC captured before the first format. Core last
 * so a partial tree cannot auto-load on the next cold boot. */
static int transfer(u64 src, u64 dst, int verify, int restore)
{
    u32 i = tree.index;
    if (i >= tree.core && i < tree.count-1) ++i;
    else if (i == tree.count-1) i = tree.core;
    struct entry *e = &tree.items[i];
    if (e->dir) {
        if (verify) {
            if (directory(src,i,0) || directory(dst,i,0)) return -1;
        } else if (make_dir(dst,e->path)) return -1;
    } else {
        if (!tree.in) {
            tree.offset = 0;
            tree.crc = ~0u;
            if (open_file(src,e->path,0,&tree.in) || !size_ok(tree.in,e->size) ||
                open_file(dst,e->path,!verify,&tree.out) ||
                (verify && !size_ok(tree.out,e->size))) return -1;
        }
        u64 left = e->size-tree.offset;
        u32 n = left > CHUNK ? CHUNK : (u32)left;
        if (n) {
            if (file_io(tree.in,tree.first,n,0)) return -1;
            tree.crc = crc_step(tree.crc,tree.first,n);
            if (verify) {
                if (file_io(tree.out,tree.second,n,0)) return -1;
                for (u32 k = 0; k < n; ++k)
                    if (tree.first[k] != tree.second[k]) return -1;
            } else if (file_io(tree.out,tree.first,n,1)) return -1;
            tree.offset += n;
            if (tree.offset < e->size) return 0;
        }
        if (close_pair()) return -1;
        if (!restore && !verify) e->crc = ~tree.crc;
        else if (e->crc != ~tree.crc) return -1;
    }
    return ++tree.index == tree.count;
}
