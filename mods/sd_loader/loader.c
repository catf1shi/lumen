/* mods/sd_loader/loader.c -- RTOS .LMOD micro-loader.
 *
 * Flashed once into a 4 KiB unused zero area at 06+0x174040 and reached by a single
 * "b" instruction patched over the unlocked common exit of DFS_Mount (06+0x4FE84C,
 * VA 0x11CF3484C).  That site is shared by cold Phase-1
 * fast-mount via 06+0x41E2A0 and Phase-2 IPC mount via 06+0x41DCBC,
 * after the handle has been registered in dfs_tab and after the per-drive mutex
 * has been released.  From there the loader reads
 *   \LUMIX\LUMEN.LMD  (8.3 name: the RTOS path parser rejects 4-character
 *                       extensions such as .LMOD with 0xA402)
 * from SD slot 1 first, falling back to SD slot 2 if slot 1 is empty or holds
 * only a shooting card without LUMEN.LMD, validates the 64-byte header + CRC32,
 * loads a cold image into a validated slot and calls mod_main(&lmod_api).
 * Phase-2 pins the resident header and CRC, without writing code or BSS.
 *
 * Constraints (enforced by tools/packaging/build_lmod.py): freestanding, no libc, no .data/.bss,
 * no FP/SIMD/LSE, all mutable state lives in Tier-2 DRAM at 0x102900000..0x102917000.
 */
#include "lmod_api.h"
#include "lmod_check.h"

/* ---- RTOS addresses (verified statically and with the emulator's gdb stub) ---- */
#define FN_GETMOUNT 0x11CF342C0ULL /* int (u32 drive, u64 *handle); 0 = slot 1, 1 = slot 2 */
#define FN_OPEN     0x11CF325D0ULL /* int (u64 M, u64 *F, const char *path, u32 access,
                                      u32 disposition, void *opt) */
#define FN_READ     0x11CF32880ULL /* int (u64 F, void *dst, u32 len, u32 *got,
                                      u32 opt, void *opt2) */
#define FN_WRITE    0x11CF32A40ULL /* int (u64 F, const void *src, u32 len, u32 *written,
                                      u32 opt, void *opt2) */
#define FN_CLOSE    0x11CF32750ULL /* int (u64 F, u64 opt) */
#define FN_GETSIZE  0x11CF33E90ULL /* int (u64 F, u64 *size) */

#define GPIO_PLAYBACK_VA 0x0D15101CULL /* bit 7 active low (GPIO 103) */
#define GPIO_SHUTTER_VA  0x0D151030ULL /* bit 2 half, bit 1 full active low */

#define HOOK_VA     (LMOD_BASE06 + 0x4FE84CULL) /* unlocked common exit of DFS_Mount */
#define RESUME_VA   (LMOD_BASE06 + 0x4FE850ULL) /* 0x11CF34850: after the replayed insn */
#define ORIG_INSN   0x794233E1u                 /* ldrh w1, [sp, #0x118] */

#define STATE_VA     LMOD_STATE_VA
#define STACK_TOP_VA (LMOD_STATE_VA + 0x6000ULL) /* 0x102906000 */
#define IOBUF_VA     (LMOD_STATE_VA + 0x6000ULL)
#define API_VA       (LMOD_STATE_VA + 0x1100ULL)

/* Sole primary entry path (8.3 uppercase, valid on both FAT32 and camera exFAT).
 * The RTOS parser rejects 4-char extensions like .LMOD with 0xA402. */
static const char k_path[] = "\\LUMIX\\LUMEN.LMD";

/* status codes reported through last_rc */
#define RC_OK        0u
#define RC_NO_MEDIA  1u
#define RC_NO_MODULE 2u
#define RC_OPEN_FAIL 3u
#define RC_SIZE_BAD  4u
#define RC_HDR_BAD   5u
#define RC_CRC_BAD   6u
#define RC_RUN_FAIL  7u
#define RC_SLOT_BUSY 8u
#define RC_INTERNAL  9u
#define RC_SAFE_KEY  10u
#define RC_SAFE_MODE 11u

#define STATE_MAGIC  0x5453444Cu /* 'LDST' */

struct lmod_rb {
    u64 va;
    u32 len;
    u32 rsvd;
    u8 orig[8];
};

struct lmod_state {
    u32 magic, ver, done, busy, calls, attempts, last_rc, flags;
    u32 loaded_count, rollback_used, mod_tag, load_size;
    char log[240];      /* +0x030 */
    u32 consecutive_fail; /* +0x120 BootGuard warm-boot/remount crash counter */
    u32 last_mount_rc;    /* +0x124 raw w0 & 0xffff from DFS_Mount */
    u32 active_drive;     /* +0x128 SD slot that loaded LUMEN.LMD (0=Slot 1, 1=Slot 2) */
    u32 probe_rc;         /* +0x12C most recent media probe or execution result */
    struct lmod_rb rb[LMOD_RB_MAX]; /* +0x130, 24 B each */
    u8 resident_hdr[LMOD_HDR_SIZE];
    u8 pad1[0x1000 - 0x130 - LMOD_RB_MAX * 24 - LMOD_HDR_SIZE];
    u32 sentinel[16];   /* +0x1000 */
    u8 pad2[0x1100 - 0x1040];
    u8 api_bytes[0x60]; /* +0x1100: struct lmod_api lives here, filled at runtime */
};

_Static_assert(__builtin_offsetof(struct lmod_state, busy) == 0x0c, "entry lock offset");
_Static_assert(__builtin_offsetof(struct lmod_state, sentinel) == 0x1000, "sentinel offset");

/* The image is linked at a fixed VA, so absolute addressing is the whole "relocation". */
#define ST ((struct lmod_state *)STATE_VA)

typedef int (*fn_gm)(u32, u64 *);
typedef int (*fn_open)(u64, u64 *, const char *, u32, u32, void *);
typedef int (*fn_read)(u64, void *, u32, u32 *, u32, void *);
typedef int (*fn_write)(u64, const void *, u32, u32 *, u32, void *);
typedef int (*fn_close)(u64, u64);
typedef int (*fn_size)(u64, u64 *);

/* ------------------------------------------------------------------ entry trampoline */
__asm__(
    ".section .text.entry,\"ax\",%progbits\n"
    ".globl lmod_entry\n"
    ".type lmod_entry,%function\n"
    ".p2align 2\n"
    "lmod_entry:\n"
    "    sub  sp, sp, #0xb0\n"
    "    stp  x0, x1, [sp, #0x00]\n"
    "    stp  x2, x3, [sp, #0x10]\n"
    "    stp  x4, x5, [sp, #0x20]\n"
    "    stp  x6, x7, [sp, #0x30]\n"
    "    stp  x8, x9, [sp, #0x40]\n"
    "    stp  x10, x11, [sp, #0x50]\n"
    "    stp  x12, x13, [sp, #0x60]\n"
    "    stp  x14, x15, [sp, #0x70]\n"
    "    stp  x16, x17, [sp, #0x80]\n"
    "    stp  x29, x30, [sp, #0x90]\n"
    "    str  x18, [sp, #0xa0]\n"
    "    mov  x9, sp\n"
    "    ldrh w0, [x9, #0x1c8]\n"                /* orig [sp, #0x118] = mount_rc */
    "    ldr  w1, [x9, #0xfc]\n"                 /* orig [sp, #0x4c]  = drive */
    "    cmp  w1, #1\n"                           /* allow SD slot 1 (0) and slot 2 (1) */
    "    b.hi .Llmod_skip\n"                      /* ignore non-SD drives before touching stack */
    /* Claim busy on the caller's stack. Only the exact tag means locked:
     * cold Tier-2 RAM need not be zero. Retry a lost exclusive reservation,
     * never wait for an owner (DFS can re-enter on the owning task). */
    "    movz x10, #0x0c\n"
    "    movk x10, #0x0290, lsl #16\n"
    "    movk x10, #1, lsl #32\n"
    "    movz w12, #0x444c\n"
    "    movk w12, #0x5453, lsl #16\n"
    "1:  ldaxr w11, [x10]\n"
    "    cmp  w11, w12\n"
    "    b.ne 2f\n"
    "    clrex\n"
    "    b    .Llmod_skip\n"
    "2:  stxr w11, w12, [x10]\n"
    "    cbnz w11, 1b\n"
    "    movz x11, #((0x102900000 + 0x6000) & 0xffff)\n"
    "    movk x11, #(((0x102900000 + 0x6000) >> 16) & 0xffff), lsl #16\n"
    "    movk x11, #(((0x102900000 + 0x6000) >> 32) & 0xffff), lsl #32\n"
    "    mov  sp, x11\n"
    "    stp  x9, x10, [sp, #-0x10]!\n"
    "    bl   lmod_try_load\n"
    "    ldp  x9, x10, [sp], #0x10\n"
    "    mov  sp, x9\n"
    "    stlr wzr, [x10]\n"
    ".Llmod_skip:\n"
    "    ldp  x0, x1, [sp, #0x00]\n"
    "    ldp  x2, x3, [sp, #0x10]\n"
    "    ldp  x4, x5, [sp, #0x20]\n"
    "    ldp  x6, x7, [sp, #0x30]\n"
    "    ldp  x8, x9, [sp, #0x40]\n"
    "    ldp  x10, x11, [sp, #0x50]\n"
    "    ldp  x12, x13, [sp, #0x60]\n"
    "    ldp  x14, x15, [sp, #0x70]\n"
    "    ldp  x16, x17, [sp, #0x80]\n"
    "    ldp  x29, x30, [sp, #0x90]\n"
    "    ldr  x18, [sp, #0xa0]\n"
    "    add  sp, sp, #0xb0\n"
    /* replay the displaced instruction: ldrh w1, [sp, #0x118] */
    "    ldrh w1, [sp, #0x118]\n"
    /* and continue at 0x11CF34850 = BASE06 + 0x4FE850 */
    "    movz x16, #((0x11CA36000 + 0x4FE850) & 0xffff)\n"
    "    movk x16, #(((0x11CA36000 + 0x4FE850) >> 16) & 0xffff), lsl #16\n"
    "    movk x16, #(((0x11CA36000 + 0x4FE850) >> 32) & 0xffff), lsl #32\n"
    "    br   x16\n"
    ".size lmod_entry, . - lmod_entry\n"
    ".text\n");

void lmod_entry(void);

/* ------------------------------------------------------------------ tiny runtime */
static void mem_zero(void *dst, u32 n)
{
    u8 *d = (u8 *)dst;
    u32 i;
    for (i = 0; i < n; i++)
        d[i] = 0;
}

static void log_str(const char *msg)
{
    struct lmod_state *st = ST;
    u32 n = 0, room, i;
    while (n < 240u && st->log[n] != 0)
        n++;
    room = 240u - n;
    if (room < 3u)
        return;
    room -= 2u;
    for (i = 0; i < room && msg[i] != 0; i++)
        st->log[n + i] = msg[i];
    st->log[n + i] = 0;
}

static void flush_icache(const void *va, u32 len)
{
    u64 p = ((u64)va) & ~63ULL;
    u64 end = (((u64)va) + (u64)len + 63ULL) & ~63ULL;
    while (p < end) {
        __asm__ volatile("dc civac, %0" ::"r"(p) : "memory");
        p += 64ULL;
    }
    __asm__ volatile("dsb sy\n ic ialluis\n dsb ish\n isb" ::: "memory");
}

static void dmb_ish(void)
{
    __asm__ volatile("dmb ish" ::: "memory");
}

/* ------------------------------------------------------------------ host API v1 */
static int guarded_target(u64 va, u32 len)
{
    if (len == 0u || len > 8u || (va & 3u) != 0u)
        return 0;
    /* Restrict writes to cached 4 GiB DRAM [0x1_0000_0000, 0x2_0000_0000):
     * blocks low MMIO (< 0x1_0000_0000) and the 0x4_0000_0000+ uncached alias. */
    if (va < 0x100000000ULL || va > 0x200000000ULL - (u64)len)
        return 0;
    /* Reject any byte overlap with the persistent settings RAM copy. */
    if (va < 0x10F916400ULL && va + (u64)len > 0x10F810000ULL)
        return 0;
    return 1;
}

static int rb_record(u64 va, u32 len)
{
    struct lmod_state *st = ST;
    struct lmod_rb *e;
    u32 i;
    if (st->rollback_used >= LMOD_RB_MAX)
        return -3;
    e = (struct lmod_rb *)&st->rb[st->rollback_used];
    e->va = va;
    e->len = len;
    e->rsvd = 0;
    for (i = 0; i < 8u; i++)
        e->orig[i] = 0;
    for (i = 0; i < len; i++)
        e->orig[i] = ((const u8 *)va)[i];
    st->rollback_used++;
    return 0;
}

static int api_patch_bytes(u64 va, const void *expect, const void *newb, u32 len)
{
    const u8 *e = (const u8 *)expect;
    const u8 *n = (const u8 *)newb;
    u32 i;
    if (!guarded_target(va, len) || expect == 0 || newb == 0)
        return -1;
    for (i = 0; i < len; i++)
        if (((const u8 *)va)[i] != e[i])
            return -2;
    if (rb_record(va, len) != 0)
        return -3;
    for (i = 0; i < len; i++)
        ((u8 *)va)[i] = n[i];
    flush_icache((const void *)va, len);
    return 0;
}

static int api_patch_u32(u64 va, u32 expect_orig, u32 new_val)
{
    return api_patch_bytes(va, &expect_orig, &new_val, 4u);
}

static int api_rollback_all(void)
{
    struct lmod_state *st = ST;
    u32 n = st->rollback_used, i, done = 0;
    while (n > 0) {
        struct lmod_rb *e = (struct lmod_rb *)&st->rb[n - 1u];
        for (i = 0; i < e->len && i < 8u; i++)
            ((u8 *)e->va)[i] = e->orig[i];
        flush_icache((const void *)e->va, e->len ? e->len : 4u);
        st->rollback_used = n - 1u;
        done++;
        n--;
    }
    return (int)done;
}

static void api_flush_icache(const void *va, u32 len)
{
    flush_icache(va, len);
}

static void api_log_line(const char *msg)
{
    if (msg != 0)
        log_str(msg);
}

static u32 api_get_gpio_keys(void)
{
    u32 keys = 0u;
    u32 g1c = *(const volatile u32 *)GPIO_PLAYBACK_VA;
    u32 g30 = *(const volatile u32 *)GPIO_SHUTTER_VA;
    if (g1c != 0u && (g1c & 0x80u) == 0u)
        keys |= LMOD_KEY_PLAYBACK;
    if (g30 != 0u && (g30 & 0x04u) == 0u)
        keys |= LMOD_KEY_HALF_SHUTTER;
    if (g30 != 0u && (g30 & 0x02u) == 0u)
        keys |= LMOD_KEY_FULL_SHUTTER;
    return keys;
}

static int api_file_read(const char *path, void *dst, u32 max_len, u32 *out_len)
{
    u64 m = 0, f = 0, sz = 0;
    u32 got = 0, drv;
    int rc;
    if (path == 0 || dst == 0 || out_len == 0 || max_len == 0)
        return -1;
    *out_len = 0;
    drv = (ST->active_drive <= 1u) ? ST->active_drive : 0u;
    rc = ((fn_gm)FN_GETMOUNT)(drv, &m) & 0xffff;
    if (rc != 0 || m == 0)
        return -2;
    rc = ((fn_open)FN_OPEN)(m, &f, path, 0u, 2u, (void *)0) & 0xffff;
    if (rc != 0 || f == 0)
        return -3;
    rc = ((fn_size)FN_GETSIZE)(f, &sz) & 0xffff;
    if (rc != 0 || sz == 0 || sz > (u64)max_len) {
        ((fn_close)FN_CLOSE)(f, 0u);
        return -4;
    }
    rc = ((fn_read)FN_READ)(f, dst, (u32)sz, &got, 0u, (void *)0) & 0xffff;
    ((fn_close)FN_CLOSE)(f, 0u);
    if (rc != 0 || got != (u32)sz)
        return -5;
    *out_len = got;
    return 0;
}

static int api_file_write(const char *path, const void *src, u32 len)
{
    u64 m = 0, f = 0;
    u32 written = 0, drv;
    int rc;
    if (path == 0 || (len != 0u && src == 0))
        return -1;
    drv = (ST->active_drive <= 1u) ? ST->active_drive : 0u;
    rc = ((fn_gm)FN_GETMOUNT)(drv, &m) & 0xffff;
    if (rc != 0 || m == 0)
        return -2;
    rc = ((fn_open)FN_OPEN)(m, &f, path, 1u, 1u, (void *)0) & 0xffff;
    if (rc != 0 || f == 0)
        return -3;
    if (len != 0u)
        rc = ((fn_write)FN_WRITE)(f, src, len, &written, 0u, (void *)0) & 0xffff;
    ((fn_close)FN_CLOSE)(f, 0u);
    if (rc != 0 || written != len)
        return -4;
    return 0;
}

static void api_init(void)
{
    struct lmod_api *a = (struct lmod_api *)API_VA;
    a->api_ver = 1u;
    a->fw_ver = LMOD_TARGET_FW;
    a->scratch_va = LMOD_SCRATCH_VA;
    a->scratch_size = LMOD_SCRATCH_SIZE;
    a->reserved0 = 0u;
    a->patch_u32 = api_patch_u32;
    a->patch_bytes = api_patch_bytes;
    a->rollback_all = api_rollback_all;
    a->flush_icache = api_flush_icache;
    a->file_read = api_file_read;
    a->file_write = api_file_write;
    a->log_line = api_log_line;
    a->get_gpio_keys = api_get_gpio_keys;
}

/* ------------------------------------------------------------------ loader core */
static const u64 k_slot_va[LMOD_SLOT_COUNT] = {
    LMOD_BASE06 + 0x1690B0ULL,
    LMOD_BASE06 + 0x1801A0ULL,
    LMOD_BASE06 + 0x1A7170ULL,
    LMOD_BASE06 + 0x1E40C0ULL,
    0x102A00000ULL,
};
static const u32 k_slot_cap[LMOD_SLOT_COUNT] = {3920u, 3680u, 3728u, 3904u, 262144u};

static int read_exact(u64 fh, void *dst, u32 len)
{
    u32 got = 0;
    return (((fn_read)FN_READ)(fh, dst, len, &got, 0u, (void *)0) & 0xffff) == 0 &&
           got == len;
}

__attribute__((noinline)) void lmod_try_load(u32 mount_rc, u32 drive)
{
    struct lmod_state *st = ST;
    u64 fh = 0, size = 0;
    u32 d, last_drive, live, result = RC_NO_MEDIA, crc = ~0u;
    int rc;
    struct lmod_hdr_view hdr;
    u8 *io = (u8 *)IOBUF_VA, *cold_dst = 0;
    const char *msg = 0;

    if (st->magic != STATE_MAGIC) {
        /* Never clear busy, even momentarily, during first initialization. */
        st->ver = 3u;
        st->done = 0u;
        const u32 start = __builtin_offsetof(struct lmod_state, calls);
        mem_zero((u8 *)st + start, __builtin_offsetof(struct lmod_state, rb) - start);
        mem_zero(st->sentinel, sizeof(st->sentinel));
        st->magic = STATE_MAGIC;
    }
    st->calls++;
    live = st->done;
    if (live && (st->last_rc != RC_OK || drive != st->active_drive))
        return;

    st->last_mount_rc = mount_rc;
    last_drive = live ? drive : 1u;
    for (d = live ? drive : 0u; d <= last_drive; d++) {
        u64 m = 0;
        if ((((fn_gm)FN_GETMOUNT)(d, &m) & 0xffff) != 0 || !m)
            continue;
        if (result == RC_NO_MEDIA) {
            st->attempts++;
            if (api_get_gpio_keys() & LMOD_KEY_PLAYBACK) {
                result = RC_SAFE_KEY;
                st->flags |= (1u << 16);
                msg = "safe key";
                goto done_out;
            }
            if (st->consecutive_fail >= 2u) {
                result = RC_SAFE_MODE;
                st->flags |= (1u << 17);
                msg = "safe mode";
                goto done_out;
            }
            result = RC_NO_MODULE;
        }
        fh = 0;
        rc = ((fn_open)FN_OPEN)(m, &fh, k_path, 0u, 2u, (void *)0) & 0xffff;
        if (!rc && fh)
            break;
    }
    if (d > last_drive) {
        if (!live && result == RC_NO_MODULE && st->last_rc != RC_NO_MODULE)
            log_str("no module");
        goto retry;
    }

    result = RC_SIZE_BAD;
    msg = "bad size";
    rc = ((fn_size)FN_GETSIZE)(fh, &size) & 0xffff;
    if (rc || size < LMOD_HDR_SIZE || size > LMOD_MAX_FILE ||
        !read_exact(fh, io, LMOD_HDR_SIZE))
        goto rejected;
    result = RC_HDR_BAD;
    msg = "bad hdr";
    if (lmod_parse_hdr(io, LMOD_HDR_SIZE, &hdr) ||
        lmod_check_slot(&hdr, k_slot_va, k_slot_cap, LMOD_SLOT_COUNT) < 0 ||
        hdr.code_size != size - LMOD_HDR_SIZE)
        goto rejected;

    /* The resident .data can change (e.g. Core owner_slot). Pin the full
     * original header, including entry, sizes and CRC, then CRC the card
     * stream in private I/O space. Never reload or clear a live image. */
    if (live) {
        for (u32 i = 0; i < LMOD_HDR_SIZE; i++)
            if (io[i] != st->resident_hdr[i]) {
                result = RC_SLOT_BUSY;
                goto rejected;
            }
    } else if (!(hdr.flags & LMOD_FLAG_AUTO_RUN)) {
        result = RC_OK;
        msg = "no autorun";
        goto rejected;
    }

    if (!live)
        cold_dst = (u8 *)hdr.load_va;
    u32 pos = 0;
    while (pos < hdr.code_size) {
        u32 n = hdr.code_size - pos;
        u8 *dst = live ? io : cold_dst + pos;
        if (live && n > LMOD_SCRATCH_VA - IOBUF_VA)
            n = LMOD_SCRATCH_VA - IOBUF_VA;
        if (!read_exact(fh, dst, n)) {
            result = RC_SIZE_BAD;
            msg = "read fail";
            goto rejected;
        }
        crc = lmod_crc32_update(crc, dst, n);
        pos += n;
    }
    if (~crc != hdr.crc32) {
        result = RC_CRC_BAD;
        msg = "crc err";
        goto rejected;
    }
    ((fn_close)FN_CLOSE)(fh, 0u);
    if (!live) {
        for (u32 i = 0; i < LMOD_HDR_SIZE; i++)
            st->resident_hdr[i] = io[i];
        st->active_drive = d;
        st->flags = (st->flags & 0xffu) | (d << 12);
        api_init();
        mem_zero((u8 *)hdr.load_va + hdr.code_size, hdr.bss_size);
        flush_icache((const void *)hdr.load_va, hdr.code_size);
    }

    st->mod_tag = ((u32)hdr.name[0]) | ((u32)hdr.name[1] << 8) |
                  ((u32)hdr.name[2] << 16) | ((u32)hdr.name[3] << 24);
    st->load_size = hdr.code_size;
    st->loaded_count = st->loaded_count + 1u;
    st->consecutive_fail = st->consecutive_fail + 1u;
    dmb_ish();

    rc = ((lmod_entry_fn)((u8 *)hdr.load_va + hdr.entry_off))((const struct lmod_api *)API_VA);
    if (rc != 0) {
        int rolled = api_rollback_all();
        result = RC_RUN_FAIL;
        st->flags = (st->flags & ~0xffu) | ((u32)rolled & 0xffu);
        msg = "mod fail";
    } else {
        st->consecutive_fail = 0u;
        result = RC_OK;
        msg = "ok";
    }

    goto done_out;

rejected:
    ((fn_close)FN_CLOSE)(fh, 0u);
    if (live)
        goto retry;
    if (result == RC_OK) {
        log_str(msg);
        goto retry;
    }
    if (cold_dst)
        mem_zero(cold_dst, hdr.code_size);
done_out:
    st->done = 1u;
    log_str(msg);
    st->last_rc = result;
    goto out;
retry:
    /* A media failure cannot revoke the last successful instance. */
    if (!live)
        st->last_rc = result;
out:
    st->probe_rc = result;
    flush_icache(st, 0x1040u);
}
