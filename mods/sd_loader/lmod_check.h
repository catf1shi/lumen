#ifndef LMOD_CHECK_H
#define LMOD_CHECK_H

typedef unsigned char      u8;
typedef unsigned short     u16;
typedef unsigned int       u32;
typedef unsigned long long u64;

#define LMOD_MAGIC      0x444F4D4Cu /* "LMOD" */
#define LMOD_ABI_VER    1u
#define LMOD_TARGET_FW  0x0374u
#define LMOD_MIN_API    1u
#define LMOD_HDR_SIZE   64u

/* Nonnegative results from slot checks identify the matching slot. */
#define LMOD_E_MAGIC    (-1)
#define LMOD_E_ABI      (-2)
#define LMOD_E_FW       (-3)
#define LMOD_E_API      (-4)
#define LMOD_E_RESERVED (-5)
#define LMOD_E_SIZE     (-6)
#define LMOD_E_ENTRY    (-7)
#define LMOD_E_ALIGN    (-8)
#define LMOD_E_CRC      (-9)
#define LMOD_E_SHORT    (-10)
#define LMOD_E_FLAGS    (-11)

#define LMOD_VALID_FLAGS 0x3u

struct lmod_hdr_view {
    u64 load_va;
    u32 entry_off, code_size, bss_size, crc32, target_fw, min_api_ver, flags;
    u8 name[16];
};

static u16 lmod_read_le16(const u8 *p)
{
    return (u16)((u32)p[0] | ((u32)p[1] << 8));
}

static u32 lmod_read_le32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static u64 lmod_read_le64(const u8 *p)
{
    return (u64)lmod_read_le32(p) | ((u64)lmod_read_le32(p + 4) << 32);
}

static u32 lmod_crc32_update(u32 crc, const u8 *p, u32 n)
{
    u32 i, bit;

    for (i = 0; i < n; ++i) {
        crc ^= p[i];
        for (bit = 0; bit < 8; ++bit) {
            if (crc & 1u)
                crc = (crc >> 1) ^ 0xEDB88320u;
            else
                crc >>= 1;
        }
    }
    return crc;
}

static u32 lmod_crc32(const u8 *p, u32 n)
{
    return ~lmod_crc32_update(~0u, p, n);
}

/* Decode the fixed header. The output is written only on success. */
static int lmod_parse_hdr(const u8 *buf, u32 len, struct lmod_hdr_view *out)
{
    u32 target_fw, min_api_ver, i;
    u16 flags;

    if (len < LMOD_HDR_SIZE)
        return LMOD_E_SHORT;
    if (lmod_read_le32(buf) != LMOD_MAGIC)
        return LMOD_E_MAGIC;
    if (lmod_read_le16(buf + 0x04) != LMOD_ABI_VER)
        return LMOD_E_ABI;
    flags = lmod_read_le16(buf + 0x06);
    if ((flags & ~LMOD_VALID_FLAGS) != 0u)
        return LMOD_E_FLAGS;
    target_fw = lmod_read_le32(buf + 0x08);
    if (target_fw != LMOD_TARGET_FW)
        return LMOD_E_FW;
    min_api_ver = lmod_read_le32(buf + 0x0C);
    if (min_api_ver != LMOD_MIN_API)
        return LMOD_E_API;
    if (lmod_read_le64(buf + 0x38) != 0)
        return LMOD_E_RESERVED;

    out->flags = flags;
    out->target_fw = target_fw;
    out->min_api_ver = min_api_ver;
    out->load_va = lmod_read_le64(buf + 0x10);
    out->entry_off = lmod_read_le32(buf + 0x18);
    out->code_size = lmod_read_le32(buf + 0x1C);
    out->bss_size = lmod_read_le32(buf + 0x20);
    out->crc32 = lmod_read_le32(buf + 0x24);
    for (i = 0; i < sizeof out->name; ++i)
        out->name[i] = buf[0x28 + i];
    return 0;
}

static int lmod_check_slot(const struct lmod_hdr_view *h,
                           const u64 *slot_va, const u32 *slot_cap, u32 nslots)
{
    u32 slot;

    for (slot = 0; slot < nslots; ++slot) {
        if (h->load_va == slot_va[slot])
            break;
    }
    if (slot == nslots)
        return LMOD_E_ALIGN;
    if (h->code_size == 0 || (h->code_size & 3u) != 0 ||
        (u64)h->code_size + h->bss_size > slot_cap[slot])
        return LMOD_E_SIZE;
    if (h->entry_off >= h->code_size || (h->entry_off & 3u) != 0)
        return LMOD_E_ENTRY;
    return (int)slot;
}

/* Verify the entire file before publishing the parsed header. */
static inline int lmod_verify(const u8 *file, u32 len, const u64 *slot_va, const u32 *slot_cap,
                              u32 nslots, struct lmod_hdr_view *out)
{
    struct lmod_hdr_view h;
    u32 i;
    int result = lmod_parse_hdr(file, len, &h);

    if (result < 0)
        return result;
    result = lmod_check_slot(&h, slot_va, slot_cap, nslots);
    if (result < 0)
        return result;
    if (h.code_size != len - LMOD_HDR_SIZE)
        return LMOD_E_SIZE;
    if (lmod_crc32(file + LMOD_HDR_SIZE, h.code_size) != h.crc32)
        return LMOD_E_CRC;

    /* A whole-struct assignment can generate a libc call. */
    out->load_va = h.load_va;
    out->entry_off = h.entry_off;
    out->code_size = h.code_size;
    out->bss_size = h.bss_size;
    out->crc32 = h.crc32;
    out->target_fw = h.target_fw;
    out->min_api_ver = h.min_api_ver;
    out->flags = h.flags;
    for (i = 0; i < sizeof out->name; ++i)
        out->name[i] = h.name[i];
    return result;
}

/* ---- LMOD v2 (zero-base relocatable + backward-compatible parser) ---- */
#define LMOD_ABI_VER_V2     2u
#define LMOD_FLAG_RELOC     (1u << 2)
#define LMOD_FLAG_ONESHOT   (1u << 3)
#define LMOD_VALID_FLAGS_V2 0xFu
#define LMOD_V2_MAX_CODE    (2u * 1024u * 1024u)
#define LMOD_V2_MAX_RELOCS  65536u

struct lmod_hdr_any {
    u64 load_va;
    u32 entry_off, code_size, bss_size, crc32, target_fw, min_api_ver, flags;
    u32 abi_ver, reloc_count;
    u8 name[16];
};

static inline int lmod_parse_hdr_any(const u8 *buf, u32 len, struct lmod_hdr_any *out)
{
    u16 abi, flags;
    u32 target_fw, min_api_ver, i;
    u64 rsvd;

    if (!buf || !out)
        return LMOD_E_SHORT;
    if (len < LMOD_HDR_SIZE)
        return LMOD_E_SHORT;
    if (lmod_read_le32(buf) != LMOD_MAGIC)
        return LMOD_E_MAGIC;

    abi = lmod_read_le16(buf + 0x04);
    if (abi == LMOD_ABI_VER) {
        struct lmod_hdr_view v1;
        int rc = lmod_parse_hdr(buf, len, &v1);
        if (rc < 0)
            return rc;
        out->load_va = v1.load_va;
        out->entry_off = v1.entry_off;
        out->code_size = v1.code_size;
        out->bss_size = v1.bss_size;
        out->crc32 = v1.crc32;
        out->target_fw = v1.target_fw;
        out->min_api_ver = v1.min_api_ver;
        out->flags = v1.flags;
        out->abi_ver = LMOD_ABI_VER;
        out->reloc_count = 0u;
        for (i = 0u; i < sizeof out->name; ++i)
            out->name[i] = v1.name[i];
        return 0;
    }
    if (abi != LMOD_ABI_VER_V2)
        return LMOD_E_ABI;

    flags = lmod_read_le16(buf + 0x06);
    if ((flags & ~LMOD_VALID_FLAGS_V2) != 0u || (flags & LMOD_FLAG_RELOC) == 0u)
        return LMOD_E_FLAGS;
    target_fw = lmod_read_le32(buf + 0x08);
    if (target_fw != LMOD_TARGET_FW)
        return LMOD_E_FW;
    min_api_ver = lmod_read_le32(buf + 0x0C);
    if (min_api_ver != LMOD_MIN_API)
        return LMOD_E_API;
    if (lmod_read_le64(buf + 0x10) != 0ULL)
        return LMOD_E_ALIGN;
    rsvd = lmod_read_le64(buf + 0x38);
    if ((rsvd >> 32) != 0ULL)
        return LMOD_E_RESERVED;

    out->reloc_count = (u32)(rsvd & 0xFFFFFFFFULL);
    out->code_size = lmod_read_le32(buf + 0x1C);
    out->bss_size = lmod_read_le32(buf + 0x20);
    out->entry_off = lmod_read_le32(buf + 0x18);
    out->crc32 = lmod_read_le32(buf + 0x24);

    if (out->code_size == 0u || (out->code_size & 3u) != 0u ||
        out->code_size > LMOD_V2_MAX_CODE || out->reloc_count > LMOD_V2_MAX_RELOCS ||
        out->bss_size > LMOD_V2_MAX_CODE)
        return LMOD_E_SIZE;
    if (out->entry_off >= out->code_size || (out->entry_off & 3u) != 0u)
        return LMOD_E_ENTRY;

    out->load_va = 0ULL;
    out->flags = flags;
    out->target_fw = target_fw;
    out->min_api_ver = min_api_ver;
    out->abi_ver = LMOD_ABI_VER_V2;
    for (i = 0u; i < sizeof out->name; ++i)
        out->name[i] = buf[0x28 + i];
    return 0;
}

#endif
