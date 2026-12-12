/* mods/sd_loader/lmod_api.h -- shared ABI between the LMOD loader and .LMOD test modules.
 *
 * Everything here is position-independent-of-the-host: the loader and every module are
 * linked at fixed VAs inside the 06_compress_pr image, so absolute addresses are used
 * instead of a symbol table.
 */
#ifndef LMOD_API_H
#define LMOD_API_H

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

/* ---- Runtime DRAM placement ---------------------------------------------------
 * Tier-2 continuous RWX DRAM [0x1_0290_0000, 0x1_0291_7000) (PA 0x4_0290_0000..,
 * 92 KiB after rfs2 end 0x4_028C_F000 and well before L2 Core 0x4_02A0_0000):
 * keeps 06+0x21A7550..0x21BE550 (which holds live compiler-merged "C"/"D" strings)
 * 100% untouched stock. */
#define LMOD_BASE06        0x11CA36000ULL
#define LMOD_STATE_VA      0x102900000ULL                          /* state block (92 KiB total) */
#define LMOD_SENTINEL_VA   (LMOD_STATE_VA + 0x1000ULL)
#define LMOD_SCRATCH_VA    (LMOD_STATE_VA + 0x0A000ULL)
#define LMOD_SCRATCH_SIZE  (52u * 1024u)

/* ---- .LMOD file format (64 B header, little endian) --------------------------- */
#define LMOD_MAGIC       0x444F4D4Cu   /* "LMOD" */
#define LMOD_ABI_VER     1u
#define LMOD_TARGET_FW   0x0374u
#define LMOD_MIN_API     1u
#define LMOD_HDR_SIZE    64u
#define LMOD_MAX_FILE    262208u
#define LMOD_SLOT_COUNT  5
#define LMOD_RB_MAX      32

#define LMOD_FLAG_AUTO_RUN       (1u << 0)
#define LMOD_FLAG_KEEP_RESIDENT  (1u << 1)
#define LMOD_FLAG_ONESHOT        (1u << 3)

/* ---- GPIO key snapshot bits returned by api->get_gpio_keys() --------------- */
#define LMOD_KEY_PLAYBACK        (1u << 0) /* 0x0D15101C bit 7 active low */
#define LMOD_KEY_HALF_SHUTTER    (1u << 1) /* 0x0D151030 bit 2 active low */
#define LMOD_KEY_FULL_SHUTTER    (1u << 2) /* 0x0D151030 bit 1 active low */

/* ---- host API (v1) ------------------------------------------------------------ */
struct lmod_api {
    u32 api_ver;        /* 1 */
    u32 fw_ver;         /* 0x0374 */
    u64 scratch_va;     /* writable scratch for the module */
    u32 scratch_size;
    u32 reserved0;

    /* guarded writes: refuse low/MMIO and the persistent-settings RAM copy */
    int  (*patch_u32)(u64 va, u32 expect_orig, u32 new_val);
    int  (*patch_bytes)(u64 va, const void *expect, const void *newb, u32 len);
    int  (*rollback_all)(void);
    void (*flush_icache)(const void *va, u32 len);

    /* file helpers over the RTOS native filesystem */
    int  (*file_read)(const char *path, void *dst, u32 max_len, u32 *out_len);
    int  (*file_write)(const char *path, const void *src, u32 len);

    /* observation */
    void (*log_line)(const char *msg);
    u32  (*get_gpio_keys)(void);
};

typedef int (*lmod_entry_fn)(const struct lmod_api *api);

#endif /* LMOD_API_H */
