/*
 * sd_hook.c -- Standalone AArch64 /SD.DAT payload for Panasonic S5M2 V3.7
 *
 * Hooks 01_loader1 nand_read (0x08205E08):
 *   - ch != 0 (DDR training cache): passes through to stock nand_read
 *   - ch == 0 (OS load: 05_program + 06_compress_pr):
 *       initializes SDHCI Slot 1 (fallback Slot 2), mounts FAT32,
 *       locates any S5M2 UPD firmware (.BIN / .UPD >= 64 MiB) in root dir,
 *       reads ciphertext sectors directly into dst and decrypts in-place
 *       with 5-round AES-128-CBC (random-access IV from previous 16 B).
 *
 * Linked into 01_loader1 zero cave 0x08216000..0x0821BFFF (24 KiB).
 * Build key is injected by build_sddat.py into g_aes_rk (never hardcoded in source).
 */
#include <stdint.h>

/* Stock 01_loader1 nand_read continuation after replaced 1st instruction */
#define STOCK_NAND_READ_CONT  0x08205E0CUL

/* SDHCI v3.0 controller base addresses on S5M2 */
#define SDHCI_SLOT1_BASE      0x19820000UL
#define SDHCI_SLOT2_BASE      0x19824000UL

/* SDHCI register offsets */
#define REG_BLKSIZE           0x04
#define REG_BLKCNT            0x06
#define REG_ARG               0x08
#define REG_XFERMODE          0x0C
#define REG_CMD               0x0E
#define REG_RSP0              0x10
#define REG_BDATA             0x20
#define REG_PRNSTS            0x24
#define REG_HOSTCON           0x28
#define REG_PWRCON            0x29
#define REG_CLKCON            0x2C
#define REG_TIMEOUTCON        0x2E
#define REG_SWRST             0x2F
#define REG_NORINTSTS         0x30
#define REG_ERRINTSTS         0x32
#define REG_NORINTSTSEN       0x34
#define REG_ERRINTSTSEN       0x36
#define REG_NORINTSIGEN       0x38
#define REG_ERRINTSIGEN       0x3A
#define REG_HOSTCON2_32       0x3C
#define REG_VEND_124          0x124
#define REG_VEND_1E0          0x1E0
#define REG_VEND_1E4          0x1E4
#define REG_VEND_200          0x200

#define PRNSTS_CMD_INHIBIT    (1U << 0)
#define PRNSTS_DAT_INHIBIT    (1U << 1)
#define PRNSTS_BUF_RD_EN      (1U << 11)
#define PRNSTS_CARD_INSERTED  (1U << 16)

#define INT_CMD_COMPLETE      (1U << 0)
#define INT_XFER_COMPLETE     (1U << 1)
#define INT_BUF_RD_RDY        (1U << 5)
#define INT_ERROR             (1U << 15)

#define GPIO_01AC             0x0D1501ACUL
#define GPIO_1020             0x0D151020UL
#define GPIO_1030             0x0D151030UL
#define GPIO_1034             0x0D151034UL
#define GPIO_1060             0x0D151060UL
#define GPIO_1120             0x0D151120UL
#define GPIO_1130             0x0D151130UL
#define GPIO_1134             0x0D151134UL
#define GPIO_1160             0x0D151160UL
#define GPIO_1220             0x0D151220UL
#define GPIO_1230             0x0D151230UL
#define GPIO_1234             0x0D151234UL
#define GPIO_1260             0x0D151260UL
#define GPIO_1330             0x0D151330UL
#define GPIO_1430             0x0D151430UL
#define CLK_2000              0x0D152000UL
#define CLK_20A0              0x0D1520A0UL
#define CLK_20C0              0x0D1520C0UL

#define PROG_SECTORS          0x16600U   /* 0x2CC0000 / 512 */
#define MAX_EXTENTS           512

struct extent {
    uint32_t file_sec;
    uint32_t disk_lba;
    uint32_t nsec;
};

struct upd_part {
    uint32_t off;       /* UPD directory off (payload starts at off + 0x200) */
    uint32_t size;
    uint32_t flags;
    uint8_t  iv[16];
};

/* ---------- Injected AES-5 key & tables (resolved by build_sddat.py) ---------- */

/*
 * 6 x 4 big-endian 32-bit round keys for Equivalent Inverse Cipher (5-round AES-128):
 *   rk[0] = raw round 0 key
 *   rk[1..4] = InvMixColumns(round 1..4 keys)
 *   rk[5] = raw round 5 key
 * Declared extern so the compiler never constant-folds table loads;
 * placed in .rodata by build_sddat.py from --key (never hardcoded in source).
 */
extern const uint32_t g_aes_rk[6][4];
extern const uint32_t g_td0[256];
extern const uint8_t  g_inv_sbox[256];

/* ---------- Static BSS state (~7 KiB total) ---------- */

static int             g_state;          /* 0=uninit, 1=ready, -1=failed */
static int             g_hw_saved;
static uint32_t        g_save_2000;
static uint32_t        g_save_20a0;
static uint32_t        g_save_01ac;
static uint32_t        g_save_1020;
static uint32_t        g_save_1030;
static uint32_t        g_save_1034;
static uint32_t        g_save_1060;
static uint32_t        g_save_1130;
static uint32_t        g_save_1330;
static uint32_t        g_save_1430;
static uintptr_t       g_sd_base;
static uint32_t        g_sd_ccs;         /* 1=SDHC/SDXC block addr, 0=SDSC byte addr */
static uint32_t        g_sd_rca;
static struct extent   g_extents[MAX_EXTENTS];
static uint32_t        g_num_extents;
static uint32_t        g_file_sectors;
static struct upd_part g_part_prog;
static struct upd_part g_part_comp;
static uint8_t         g_sec_buf[512] __attribute__((aligned(16)));
static uint8_t         g_fat_buf[512] __attribute__((aligned(16)));
static uint8_t         g_prog_tbl[512] __attribute__((aligned(16)));
static uint32_t        g_prog_tbl_valid;
static uint32_t        g_linux_preloaded;
static uint32_t        g_fat_cached_lba;

/* ---------- Low-level MMIO & helpers ---------- */

static inline uint32_t rd32(uintptr_t addr) {
    return *(volatile uint32_t *)addr;
}
static inline uint16_t rd16(uintptr_t addr) {
    return *(volatile uint16_t *)addr;
}
static inline uint8_t rd8(uintptr_t addr) {
    return *(volatile uint8_t *)addr;
}
static inline void wr32(uintptr_t addr, uint32_t v) {
    *(volatile uint32_t *)addr = v;
}
static inline void wr16(uintptr_t addr, uint16_t v) {
    *(volatile uint16_t *)addr = v;
}
static inline void wr8(uintptr_t addr, uint8_t v) {
    *(volatile uint8_t *)addr = v;
}

static inline uint32_t get_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline uint16_t get_le16(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}
static inline uint64_t get_le64(const uint8_t *p) {
    return (uint64_t)get_le32(p) | ((uint64_t)get_le32(p + 4) << 32);
}
static inline void put_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v);
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}
static inline uint32_t get_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}
static inline void put_be32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}
static inline uint32_t ror32(uint32_t v, unsigned n) {
    return (v >> n) | (v << (32U - n));
}

static void delay_loops(uint32_t n) {
    for (volatile uint32_t i = 0; i < n; i++) {
        __asm__ volatile("" ::: "memory");
    }
}

#ifndef HOST_TEST
static void delay_ms_hw(uint32_t ms) {
    uint64_t f = 0, t0 = 0, t1 = 0;
    __asm__ volatile("isb\nmrs %0, cntfrq_el0\nmrs %1, cntpct_el0" : "=r"(f), "=r"(t0));
    delay_loops(512U);
    __asm__ volatile("isb\nmrs %0, cntpct_el0" : "=r"(t1));
    if (f != 0U && t1 > t0) {
        uint64_t ticks = (f / 1000U) * (uint64_t)ms;
        if (ticks == 0U) ticks = 1U;
        uint32_t guard = 50000000U;
        while (guard--) {
            uint64_t now = 0;
            __asm__ volatile("isb\nmrs %0, cntpct_el0" : "=r"(now));
            if ((now - t0) >= ticks) return;
        }
    } else {
        delay_loops(ms * 40000U);
    }
}

static void sdhci_swrst(uintptr_t base, uint8_t mask) {
    wr8(base + REG_SWRST, mask);
    uint32_t rt = 200000U;
    while ((rd8(base + REG_SWRST) & mask) && --rt) {}
}

static void clean_dcache_range(const void *addr, uint32_t len) {
    uintptr_t p = (uintptr_t)addr & ~63UL;
    uintptr_t end = (uintptr_t)addr + (uintptr_t)len;
    while (p < end) {
        __asm__ volatile("dc cvac, %0" :: "r"(p) : "memory");
        p += 64;
    }
    __asm__ volatile("dsb sy\nisb" ::: "memory");
}
#endif

/* ---------- 5-round AES-128-CBC decryption (Equivalent Inverse Cipher) ---------- */

#ifdef HOST_TEST
void aes5_cbc_decrypt_inplace(uint8_t *buf, uint32_t nblocks, const uint8_t iv_in[16])
#else
static void aes5_cbc_decrypt_inplace(uint8_t *buf, uint32_t nblocks, const uint8_t iv_in[16])
#endif
{
    uint32_t iv0 = get_be32(iv_in + 0);
    uint32_t iv1 = get_be32(iv_in + 4);
    uint32_t iv2 = get_be32(iv_in + 8);
    uint32_t iv3 = get_be32(iv_in + 12);

    const uint32_t *td0 = g_td0;
    const uint8_t *isb = g_inv_sbox;

    for (uint32_t b = 0; b < nblocks; b++) {
        uint8_t *blk = buf + b * 16U;
        uint32_t c0 = get_be32(blk + 0);
        uint32_t c1 = get_be32(blk + 4);
        uint32_t c2 = get_be32(blk + 8);
        uint32_t c3 = get_be32(blk + 12);

        uint32_t s0 = c0 ^ g_aes_rk[5][0];
        uint32_t s1 = c1 ^ g_aes_rk[5][1];
        uint32_t s2 = c2 ^ g_aes_rk[5][2];
        uint32_t s3 = c3 ^ g_aes_rk[5][3];

        /* 4 full inverse rounds: r = 4, 3, 2, 1 */
        for (int r = 4; r >= 1; r--) {
            uint32_t t0 = td0[(s0 >> 24) & 0xFF]
                        ^ ror32(td0[(s3 >> 16) & 0xFF], 8)
                        ^ ror32(td0[(s2 >>  8) & 0xFF], 16)
                        ^ ror32(td0[(s1      ) & 0xFF], 24)
                        ^ g_aes_rk[r][0];
            uint32_t t1 = td0[(s1 >> 24) & 0xFF]
                        ^ ror32(td0[(s0 >> 16) & 0xFF], 8)
                        ^ ror32(td0[(s3 >>  8) & 0xFF], 16)
                        ^ ror32(td0[(s2      ) & 0xFF], 24)
                        ^ g_aes_rk[r][1];
            uint32_t t2 = td0[(s2 >> 24) & 0xFF]
                        ^ ror32(td0[(s1 >> 16) & 0xFF], 8)
                        ^ ror32(td0[(s0 >>  8) & 0xFF], 16)
                        ^ ror32(td0[(s3      ) & 0xFF], 24)
                        ^ g_aes_rk[r][2];
            uint32_t t3 = td0[(s3 >> 24) & 0xFF]
                        ^ ror32(td0[(s2 >> 16) & 0xFF], 8)
                        ^ ror32(td0[(s1 >>  8) & 0xFF], 16)
                        ^ ror32(td0[(s0      ) & 0xFF], 24)
                        ^ g_aes_rk[r][3];
            s0 = t0; s1 = t1; s2 = t2; s3 = t3;
        }

        /* Final round: InvShiftRows + InvSubBytes + AddRoundKey(rk[0]) + CBC XOR */
        uint32_t p0 = (((uint32_t)isb[(s0 >> 24) & 0xFF] << 24) |
                       ((uint32_t)isb[(s3 >> 16) & 0xFF] << 16) |
                       ((uint32_t)isb[(s2 >>  8) & 0xFF] <<  8) |
                       ((uint32_t)isb[(s1      ) & 0xFF]      )) ^ g_aes_rk[0][0] ^ iv0;
        uint32_t p1 = (((uint32_t)isb[(s1 >> 24) & 0xFF] << 24) |
                       ((uint32_t)isb[(s0 >> 16) & 0xFF] << 16) |
                       ((uint32_t)isb[(s3 >>  8) & 0xFF] <<  8) |
                       ((uint32_t)isb[(s2      ) & 0xFF]      )) ^ g_aes_rk[0][1] ^ iv1;
        uint32_t p2 = (((uint32_t)isb[(s2 >> 24) & 0xFF] << 24) |
                       ((uint32_t)isb[(s1 >> 16) & 0xFF] << 16) |
                       ((uint32_t)isb[(s0 >>  8) & 0xFF] <<  8) |
                       ((uint32_t)isb[(s3      ) & 0xFF]      )) ^ g_aes_rk[0][2] ^ iv2;
        uint32_t p3 = (((uint32_t)isb[(s3 >> 24) & 0xFF] << 24) |
                       ((uint32_t)isb[(s2 >> 16) & 0xFF] << 16) |
                       ((uint32_t)isb[(s1 >>  8) & 0xFF] <<  8) |
                       ((uint32_t)isb[(s0      ) & 0xFF]      )) ^ g_aes_rk[0][3] ^ iv3;

        put_be32(blk + 0,  p0);
        put_be32(blk + 4,  p1);
        put_be32(blk + 8,  p2);
        put_be32(blk + 12, p3);

        iv0 = c0; iv1 = c1; iv2 = c2; iv3 = c3;
    }
}

#ifndef HOST_TEST

/* ---------- SDHCI v3.0 PIO Driver ---------- */

static int sdhci_send_cmd(uint16_t cmd_reg, uint32_t arg, uint16_t xfer, uint16_t blkcnt, uint32_t *rsp0) {
    uintptr_t base = g_sd_base;
    uint32_t mask = PRNSTS_CMD_INHIBIT | ((cmd_reg & 0x20U) ? PRNSTS_DAT_INHIBIT : 0U);
    uint32_t t = 500000U;
    while ((rd32(base + REG_PRNSTS) & mask) && --t) {}
    if (!t) return -1;

    /* Clear pending status */
    wr16(base + REG_NORINTSTS, 0xFFFF);
    wr16(base + REG_ERRINTSTS, 0xFFFF);

    if (cmd_reg & 0x20U) {
        wr16(base + REG_BLKSIZE, 0x7200U); /* 512 B block, 512 KB boundary */
        wr16(base + REG_BLKCNT, blkcnt);
    }
    wr32(base + REG_ARG, arg);
    wr16(base + REG_XFERMODE, xfer);
    wr16(base + REG_CMD, cmd_reg);

    t = 1000000U;
    while (--t) {
        uint16_t st = rd16(base + REG_NORINTSTS);
        if (st & INT_ERROR) {
            wr16(base + REG_NORINTSTS, 0xFFFF);
            wr16(base + REG_ERRINTSTS, 0xFFFF);
            /* Reset CMD + DAT lines on error */
            sdhci_swrst(base, 0x06);
            return -2;
        }
        if (st & INT_CMD_COMPLETE) {
            wr16(base + REG_NORINTSTS, INT_CMD_COMPLETE);
            if (rsp0) *rsp0 = rd32(base + REG_RSP0);
            return 0;
        }
    }
    return -3;
}

static void sdhci_hw_enable(uint32_t slot_idx) {
    if (!g_hw_saved) {
        g_save_2000 = rd32(CLK_2000);
        g_save_20a0 = rd32(CLK_20A0);
        g_save_01ac = rd32(GPIO_01AC);
        g_save_1020 = rd32(GPIO_1020);
        g_save_1030 = rd32(GPIO_1030);
        g_save_1034 = rd32(GPIO_1034);
        g_save_1060 = rd32(GPIO_1060);
        g_save_1130 = rd32(GPIO_1130);
        g_save_1330 = rd32(GPIO_1330);
        g_save_1430 = rd32(GPIO_1430);
        g_hw_saved = 1;
    }

    wr32(CLK_20C0, 0x00002000U);

    /* Enable S5M2 SD card 3.3V VDD1 (active-low) & VOL load switches, then wait 50 ms */
    if (slot_idx == 0U) {
        wr32(GPIO_1260, 0x21000000U);
        wr32(GPIO_1160, 0x21002100U);
        wr32(GPIO_1060, 0x21000000U);
        wr32(GPIO_1230, 0x00800000U);
        wr32(GPIO_1130, 0x00800080U);
        wr32(GPIO_1030, 0x00800000U);
        wr32(GPIO_1234, 0x00040000U);
        wr32(GPIO_1134, 0x00040004U);
        wr32(GPIO_1034, 0x00040000U);
        __asm__ volatile("dsb sy" ::: "memory");
        delay_ms_hw(50U);
    } else {
        wr32(GPIO_1260, 0x00300000U);
        wr32(GPIO_1160, 0x00300030U);
        wr32(GPIO_1060, 0x00300000U);
        wr32(GPIO_1220, 0x01000000U);
        wr32(GPIO_1120, 0x01000100U);
        wr32(GPIO_1020, 0x01000000U);
        wr32(GPIO_1230, 0x00200000U);
        wr32(GPIO_1130, 0x00200020U);
        wr32(GPIO_1030, 0x00200000U);
        __asm__ volatile("dsb sy" ::: "memory");
        delay_ms_hw(50U);
    }

    if (slot_idx == 0U) {
        wr32(CLK_20A0, 0x000000FFU);
        wr32(GPIO_01AC, rd32(GPIO_01AC) & 0xFFF0FFFFU);
        wr32(GPIO_1430, 0x00010001U);
        wr32(GPIO_1330, 0x00010001U);
        wr32(GPIO_1130, 0x00010000U);
        wr32(CLK_20A0, 0x0000003CU);
        wr32(CLK_2000, 0x00000080U);
        wr32(CLK_20A0, 0x00000028U);
    } else {
        wr32(CLK_20A0, 0x0000FF00U);
        wr32(GPIO_01AC, rd32(GPIO_01AC) & 0xFF0FFFFFU);
        wr32(GPIO_1430, 0x00100010U);
        wr32(GPIO_1330, 0x00100010U);
        wr32(GPIO_1130, 0x00100000U);
        wr32(CLK_20A0, 0x00003C00U);
        wr32(CLK_2000, 0x00008000U);
        wr32(CLK_20A0, 0x00002800U);
    }
    __asm__ volatile("dsb sy" ::: "memory");
    delay_loops(20000);
}

static void sdhci_hw_restore(void) {
    if (!g_hw_saved)
        return;
    /* Explicitly drive Slot 1 & Slot 2 VDD1 OFF before restoring saved GPIO states */
    wr32(GPIO_1034, 0x00040004U);
    wr32(GPIO_1030, 0x00200020U);
    __asm__ volatile("dsb sy" ::: "memory");

    wr32(GPIO_1034, (g_save_1034 & 0x0004U) | 0x00040000U);
    wr32(GPIO_1030, (g_save_1030 & 0x00A0U) | 0x00A00000U);
    wr32(GPIO_1060, (g_save_1060 & 0x2130U) | 0x21300000U);
    wr32(GPIO_1020, (g_save_1020 & 0x0100U) | 0x01000000U);
    wr32(GPIO_1430, (g_save_1430 & 0x0011U) | 0x00110000U);
    wr32(GPIO_1330, (g_save_1330 & 0x0011U) | 0x00110000U);
    wr32(GPIO_1130, (g_save_1130 & 0x0011U) | 0x00110000U);
    wr32(GPIO_01AC, g_save_01ac);
    /* Strictly mask CLK_2000 / CLK_20A0 to lower 16 bits (SD1/SD2 only) */
    wr32(CLK_2000, (g_save_2000 & 0x0000FFFFU) | 0x00008080U);
    wr32(CLK_20A0, (g_save_20a0 & 0x0000FFFFU) | 0x0000AAAAU);
    __asm__ volatile("dsb sy" ::: "memory");
    g_hw_saved = 0;
}

static void sdhci_shutdown(uintptr_t base) {
    if (g_sd_rca != 0U) {
        (void)sdhci_send_cmd((0U << 8) | 0x00U, 0, 0, 0, 0);
        delay_loops(5000);
    }
    wr16(base + REG_NORINTSIGEN, 0x0000);
    wr16(base + REG_ERRINTSIGEN, 0x0000);
    wr16(base + REG_CLKCON, 0x0000);
    wr8(base + REG_PWRCON, 0x00);
    wr8(base + REG_SWRST, 0x01);
    uint32_t t = 200000U;
    while ((rd8(base + REG_SWRST) & 0x01) && --t) {}
    wr32(base + REG_VEND_200, 0U);
    g_sd_rca = 0;
    sdhci_hw_restore();
}

static void nand_phy_restore(void) {
    wr32(0x0D1520CCUL, 0x02000000U);
    __asm__ volatile("dsb sy" ::: "memory");
    wr32(0x1BA00304UL, rd32(0x1BA00304UL) | 0x3U);
    wr32(0x1BA00300UL, rd32(0x1BA00300UL) | 0x7U);
    __asm__ volatile("dsb sy" ::: "memory");
}

static int sdhci_init_slot(uintptr_t base, uint32_t slot_idx) {
    g_sd_base = base;
    g_sd_rca = 0;

    sdhci_hw_enable(slot_idx);

    /* Socionext SDHCI wrapper / PHY init (Boot ROM 0x20a8..0x2154, RTOS 0x11E0B18B4):
     * Must release REG_VEND_200=1 BEFORE touching standard SDHCI regs. */
    wr32(base + REG_VEND_200, 1U);
    delay_ms_hw(1U);
    wr32(base + REG_VEND_1E0, 0x00010000U);
    wr32(base + REG_VEND_1E4, 0x000F0101U);
    wr32(base + REG_VEND_1E0, 0x00000000U);

    /* Power on (3.3V) + slow identification clock (div 256, <= 400 kHz) */
    wr8(base + REG_HOSTCON, 0x00);
    wr16(base + REG_CLKCON, 0x8001);
    uint32_t t = 200000U;
    while (!(rd16(base + REG_CLKCON) & 0x0002) && --t) {}
    if (!t) return -2;

    wr32(base + REG_VEND_124, rd32(base + REG_VEND_124) | 0x00000200U);
    wr32(base + REG_HOSTCON2_32, (rd32(base + REG_HOSTCON2_32) & 0xFFF8FFFFU) | 0x00100000U);

    wr8(base + REG_PWRCON, 0x0F);
    wr16(base + REG_CLKCON, 0x8007);

    wr8(base + REG_TIMEOUTCON, 0x0E);
    wr16(base + REG_NORINTSTSEN, 0xFFFF);
    wr16(base + REG_ERRINTSTSEN, 0xFFFF);
    wr16(base + REG_NORINTSIGEN, 0x0000);
    wr16(base + REG_ERRINTSIGEN, 0x0000);
    delay_ms_hw(10U);

    int inserted = 0;
    for (int cd = 0; cd < 40; cd++) {
        if (rd32(base + REG_PRNSTS) & PRNSTS_CARD_INSERTED) {
            inserted = 1;
            break;
        }
        delay_ms_hw(5U);
    }
    if (!inserted)
        return -3;

    /* CMD0: GO_IDLE_STATE */
    if (sdhci_send_cmd((0U << 8) | 0x00U, 0, 0, 0, 0) != 0)
        return -4;
    delay_ms_hw(2U);

    /* CMD8: SEND_IF_COND (R7, CRC+IDX check) */
    uint32_t rsp = 0;
    (void)sdhci_send_cmd((8U << 8) | 0x1AU, 0x000001AAU, 0, 0, &rsp);

    /* ACMD41 loop until card ready (OCR bit 31, up to 1s per SD spec) */
    uint32_t ocr = 0;
    for (int i = 0; i < 500; i++) {
        if (sdhci_send_cmd((55U << 8) | 0x1AU, 0, 0, 0, 0) != 0)
            return -5;
        if (sdhci_send_cmd((41U << 8) | 0x02U, 0x40FF8000U, 0, 0, &ocr) != 0)
            return -6;
        if (ocr & 0x80000000U)
            break;
        delay_ms_hw(2U);
    }
    if (!(ocr & 0x80000000U))
        return -7;
    g_sd_ccs = (ocr >> 30) & 1U;

    /* CMD2: ALL_SEND_CID (R2) */
    if (sdhci_send_cmd((2U << 8) | 0x09U, 0, 0, 0, 0) != 0)
        return -8;

    /* CMD3: SEND_RELATIVE_ADDR (R6) */
    uint32_t rca = 0;
    if (sdhci_send_cmd((3U << 8) | 0x1AU, 0, 0, 0, &rca) != 0)
        return -9;
    rca &= 0xFFFF0000U;
    g_sd_rca = rca;

    /* CMD7: SELECT_CARD (R1b) */
    if (sdhci_send_cmd((7U << 8) | 0x1BU, rca, 0, 0, 0) != 0)
        return -10;
    /* Wait CMD/DAT inhibit clear after R1b, then raise clock to transfer speed (div 16) */
    t = 500000U;
    while ((rd32(base + REG_PRNSTS) & (PRNSTS_CMD_INHIBIT | PRNSTS_DAT_INHIBIT)) && --t) {}
    wr16(base + REG_CLKCON, 0x0801);
    t = 200000U;
    while (!(rd16(base + REG_CLKCON) & 0x0002) && --t) {}
    wr16(base + REG_CLKCON, 0x0807);

    /* CMD16: SET_BLOCKLEN = 512 */
    (void)sdhci_send_cmd((16U << 8) | 0x1AU, 512U, 0, 0, 0);
    return 0;
}

static int sd_read_chunk(uint32_t lba, uint32_t count, uint8_t *dst) {
    uintptr_t base = g_sd_base;
    uint32_t arg = g_sd_ccs ? lba : (lba * 512U);
    uint16_t cmd, xfer;
    if (count == 1U) {
        cmd = (17U << 8) | 0x3AU;   /* CMD17, data present, R1 */
        xfer = 0x0010U;             /* read */
    } else {
        cmd = (18U << 8) | 0x3AU;   /* CMD18, data present, R1 */
        xfer = 0x0036U;             /* multi-block | read | auto-CMD12 | blkcnt-en */
    }

    if (sdhci_send_cmd(cmd, arg, xfer, (uint16_t)count, 0) != 0)
        return -1;

    for (uint32_t s = 0; s < count; s++) {
        uint32_t t = 2000000U;
        while (--t) {
            uint16_t st = rd16(base + REG_NORINTSTS);
            if (st & INT_ERROR) {
                wr16(base + REG_NORINTSTS, 0xFFFF);
                wr16(base + REG_ERRINTSTS, 0xFFFF);
                sdhci_swrst(base, 0x06);
                return -2;
            }
            if ((st & INT_BUF_RD_RDY) || (rd32(base + REG_PRNSTS) & PRNSTS_BUF_RD_EN)) {
                wr16(base + REG_NORINTSTS, INT_BUF_RD_RDY);
                break;
            }
        }
        if (!t) return -3;

        /* Read 512 bytes (128 x 32-bit words) from BDATA */
        uint8_t *p = dst + s * 512U;
        for (int w = 0; w < 128; w++) {
            uint32_t v = rd32(base + REG_BDATA);
            p[0] = (uint8_t)(v);
            p[1] = (uint8_t)(v >> 8);
            p[2] = (uint8_t)(v >> 16);
            p[3] = (uint8_t)(v >> 24);
            p += 4;
        }
    }

    /* Wait transfer complete */
    uint32_t t = 1000000U;
    while (!(rd16(base + REG_NORINTSTS) & INT_XFER_COMPLETE) && --t) {}
    wr16(base + REG_NORINTSTS, INT_XFER_COMPLETE);
    return 0;
}

static int sd_read_sectors(uint32_t lba, uint32_t count, uint8_t *dst) {
    while (count > 0) {
        uint32_t n = (count > 64U) ? 64U : count;
        if (sd_read_chunk(lba, n, dst) != 0)
            return -1;
        lba += n;
        dst += n * 512U;
        count -= n;
    }
    return 0;
}

/* ---------- FAT32 & UPD Parser ---------- */

static uint32_t fat32_next_cluster(uint32_t fat_lba, uint32_t clus) {
    uint32_t sec = fat_lba + (clus >> 7);
    if (sec != g_fat_cached_lba) {
        if (sd_read_sectors(sec, 1, g_fat_buf) != 0)
            return 0x0FFFFFFFU;
        g_fat_cached_lba = sec;
    }
    return get_le32(g_fat_buf + ((clus & 127U) * 4U)) & 0x0FFFFFFFU;
}

static int file_read_sectors(uint32_t file_sec, uint32_t count, uint8_t *dst) {
    while (count > 0) {
        /* Binary/linear search extent covering file_sec */
        uint32_t found = g_num_extents;
        for (uint32_t i = 0; i < g_num_extents; i++) {
            uint32_t st = g_extents[i].file_sec;
            uint32_t en = st + g_extents[i].nsec;
            if (file_sec >= st && file_sec < en) {
                found = i;
                break;
            }
        }
        if (found == g_num_extents)
            return -1;
        uint32_t off_in_ext = file_sec - g_extents[found].file_sec;
        uint32_t avail = g_extents[found].nsec - off_in_ext;
        uint32_t take = (count < avail) ? count : avail;
        if (sd_read_sectors(g_extents[found].disk_lba + off_in_ext, take, dst) != 0)
            return -2;
        file_sec += take;
        dst += take * 512U;
        count -= take;
    }
    return 0;
}

static int str_eq(const uint8_t *a, const char *b, int n) {
    for (int i = 0; i < n; i++) {
        if (a[i] != (uint8_t)b[i]) return 0;
    }
    return 1;
}

static int mount_fat32_and_find_upd(void) {
    /* Read LBA 0 (MBR or VBR) */
    if (sd_read_sectors(0, 1, g_sec_buf) != 0)
        return -1;
    if (g_sec_buf[510] != 0x55 || g_sec_buf[511] != 0xAA)
        return -2;

    uint32_t part_lba = 0;
    /* Check if LBA 0 is VBR ("FAT32" @ +82) vs MBR partition 1 */
    if (!str_eq(g_sec_buf + 82, "FAT32", 5)) {
        part_lba = get_le32(g_sec_buf + 454);
        if (part_lba == 0) return -3;
        if (sd_read_sectors(part_lba, 1, g_sec_buf) != 0)
            return -4;
    }

    uint16_t bps = get_le16(g_sec_buf + 11);
    uint8_t  spc = g_sec_buf[13];
    uint16_t res = get_le16(g_sec_buf + 14);
    uint8_t  nfats = g_sec_buf[16];
    uint32_t fatsz = get_le32(g_sec_buf + 36);
    uint32_t root_clus = get_le32(g_sec_buf + 44);
    if (bps != 512 || spc == 0 || fatsz == 0 || root_clus < 2)
        return -5;

    uint32_t fat_lba = part_lba + res;
    uint32_t data_lba = fat_lba + (uint32_t)nfats * fatsz;
    g_fat_cached_lba = 0xFFFFFFFFU;

    /* Scan root directory for any .BIN or .UPD firmware >= 64 MiB with "UPD\0" + "MC8223" */
    uint32_t target_clus = 0;
    uint32_t target_size = 0;
    uint32_t clus = root_clus;
    for (int c_iter = 0; c_iter < 64 && clus >= 2 && clus < 0x0FFFFFF8U; c_iter++) {
        uint32_t cl_lba = data_lba + (clus - 2U) * (uint32_t)spc;
        for (uint32_t s = 0; s < (uint32_t)spc; s++) {
            if (sd_read_sectors(cl_lba + s, 1, g_sec_buf) != 0)
                return -6;
            for (int e = 0; e < 16; e++) {
                const uint8_t *ent = g_sec_buf + e * 32;
                if (ent[0] == 0x00) goto scan_done;
                if (ent[0] == 0xE5) continue;
                uint8_t attr = ent[11];
                if ((attr & 0x0F) == 0x0F || (attr & 0x18)) continue; /* LFN / vol / dir */
                int is_bin = str_eq(ent + 8, "BIN", 3);
                int is_upd = str_eq(ent + 8, "UPD", 3);
                if (!is_bin && !is_upd) continue;
                uint32_t fsz = get_le32(ent + 28);
                if (fsz < 0x4000000U) continue; /* must be >= 64 MiB full firmware */
                uint32_t fc = ((uint32_t)get_le16(ent + 20) << 16) | (uint32_t)get_le16(ent + 26);
                if (fc < 2) continue;

                /* Verify UPD header ("UPD\0" @ +0 and "MC8223" @ +12) in first sector */
                uint32_t cand_lba = data_lba + (fc - 2U) * (uint32_t)spc;
                uint8_t hdr_sec[512];
                if (sd_read_sectors(cand_lba, 1, hdr_sec) == 0 &&
                    str_eq(hdr_sec, "UPD\0", 4) &&
                    str_eq(hdr_sec + 12, "MC8223", 6)) {
                    target_clus = fc;
                    target_size = fsz;
                    goto scan_done;
                }
            }
        }
        clus = fat32_next_cluster(fat_lba, clus);
    }

scan_done:
    if (target_clus < 2)
        return -7;

    /* Build coalesced extent table for the firmware file */
    g_num_extents = 0;
    uint32_t fsec = 0;
    uint32_t need_secs = (target_size + 511U) >> 9;
    clus = target_clus;
    while (clus >= 2 && clus < 0x0FFFFFF8U && fsec < need_secs) {
        uint32_t lba = data_lba + (clus - 2U) * (uint32_t)spc;
        if (g_num_extents > 0 &&
            g_extents[g_num_extents - 1].disk_lba + g_extents[g_num_extents - 1].nsec == lba) {
            g_extents[g_num_extents - 1].nsec += (uint32_t)spc;
        } else {
            if (g_num_extents >= MAX_EXTENTS)
                return -8;
            g_extents[g_num_extents].file_sec = fsec;
            g_extents[g_num_extents].disk_lba = lba;
            g_extents[g_num_extents].nsec = (uint32_t)spc;
            g_num_extents++;
        }
        fsec += (uint32_t)spc;
        clus = fat32_next_cluster(fat_lba, clus);
    }
    g_file_sectors = fsec;

    /* Read first 16 sectors (8 KiB) of UPD file to parse 58-entry partition table */
    /* Reuse stack buffer (8 KiB fits easily on loader1's stack; wait: use 1-sector streaming to keep stack tiny!) */
    /* Read sector 1 (0x200..0x3FF) for count @ 0x2E8 and entries starting @ 0x2EC */
    if (file_read_sectors(1, 1, g_sec_buf) != 0)
        return -9;
    uint32_t count = get_le32(g_sec_buf + 0xE8);
    if (count < 8 || count > 200)
        return -10;

    g_part_prog.size = 0;
    g_part_comp.size = 0;

    /* Stream UPD entries (92 bytes each starting at file byte offset 0x2EC) */
    uint32_t cur_sec = 0xFFFFFFFFU;
    uint8_t cur_buf[512];
    for (uint32_t i = 0; i < count; i++) {
        uint32_t boff = 0x2ECU + i * 92U;
        uint8_t rec[92];
        for (uint32_t k = 0; k < 92U; k++) {
            uint32_t s = (boff + k) >> 9;
            if (s != cur_sec) {
                if (file_read_sectors(s, 1, cur_buf) != 0)
                    return -11;
                cur_sec = s;
            }
            rec[k] = cur_buf[(boff + k) & 511U];
        }
        struct upd_part *dst_p = 0;
        if (str_eq(rec, "program\0", 8) && get_le32(rec + 16) > 0)
            dst_p = &g_part_prog;
        else if (str_eq(rec, "compress_pr\0", 12) && get_le32(rec + 16) > 0)
            dst_p = &g_part_comp;
        if (dst_p) {
            dst_p->off   = get_le32(rec + 12);
            dst_p->size  = get_le32(rec + 16);
            dst_p->flags = get_le32(rec + 24);
            for (int j = 0; j < 16; j++)
                dst_p->iv[j] = rec[60 + j];
        }
    }
    if (g_part_prog.size == 0 || g_part_comp.size == 0)
        return -12;
    return 0;
}

static int ensure_initialized(void) {
    if (g_state == 1) return 0;
    if (g_state == -1) return -1;

    /* Try Slot 1 first, fallback to Slot 2 */
    int rc = sdhci_init_slot(SDHCI_SLOT1_BASE, 0U);
    if (rc == 0) rc = mount_fat32_and_find_upd();
    if (rc != 0) {
        sdhci_shutdown(SDHCI_SLOT1_BASE);
        rc = sdhci_init_slot(SDHCI_SLOT2_BASE, 1U);
        if (rc == 0) rc = mount_fat32_and_find_upd();
        if (rc != 0)
            sdhci_shutdown(SDHCI_SLOT2_BASE);
    }
    g_state = (rc == 0) ? 1 : -1;
    return rc;
}

/*
 * Read & decrypt a sector range from g_part_prog or g_part_comp into dst.
 */
static int read_decrypt_part_range(const struct upd_part *part, uint32_t part_sec,
                                   uint32_t count, uint8_t *dst) {
    uint32_t part_secs_total = (part->size + 511U) >> 9;
    if (part_sec >= part_secs_total || count > part_secs_total - part_sec)
        return -3;

    /* Payload starts at UPD directory off + 0x200 (1 sector) */
    uint32_t payload_start_sec = (part->off + 0x200U) >> 9;
    uint32_t file_sec = payload_start_sec + part_sec;

    /* Prepare CBC IV for random-access sector read */
    uint8_t iv[16];
    if (part->flags == 3U) {
        if (part_sec == 0) {
            for (int j = 0; j < 16; j++) iv[j] = part->iv[j];
        } else {
            /* Previous ciphertext 16-byte block is the last 16 bytes of file_sec - 1 */
            if (file_read_sectors(file_sec - 1U, 1, g_sec_buf) != 0)
                return -4;
            for (int j = 0; j < 16; j++) iv[j] = g_sec_buf[496 + j];
        }
    }

    /* Read ciphertext (or plaintext if flags==2) directly into dst */
    if (file_read_sectors(file_sec, count, dst) != 0)
        return -5;

    /* Decrypt in-place with 5-round AES-128-CBC */
    if (part->flags == 3U) {
        aes5_cbc_decrypt_inplace(dst, count * 32U, iv);
    }

    /* Clean D-cache to PoC so secondary cores & non-cached readers see decrypted bytes */
    clean_dcache_range(dst, count * 512U);
    return 0;
}

/*
 * Inject tiny 25-instruction post-LZ4 hook into freshly decrypted rtos.bin (0x40F926000).
 * Runs at 0x10F9580D4 right after LZ4_decompress_safe writes 06_compress_pr to 0x11CA36000
 * and right BEFORE rtos.bin's full D-cache clean (0x10F9370A4) + I-cache inv (0x10F937334):
 *   - Patches V3.7 06_compress_pr's 5 NAND Linux/rfs loaders (0x11D1F2580..0x11D1F2740)
 *     to return 0 immediately (since /SD.DAT preloaded clean copies from SD .BIN);
 *   - Patches 0x11D1F27B0 to launch CPU0 directly at (0x400180000, 0x401290000) without
 *     reading internal NAND sector 0 storage table;
 *   - Leaves RTOS NFC driver 100% connected to internal NAND so Firmware Update repairs NAND.
 */
static void patch_rtos_post_lz4(uint8_t *rtos_dst, uint32_t rtos_bytes) {
    const uint32_t HOOK_OFF = 0x320D4U;   /* VA 0x10F9580D4: bl 0x10F9370A4 (0x97FF7BF4) */
    const uint32_t CAVE_OFF = 0x11480U;   /* VA 0x10F937480 inside 2880 B zero cave */
    if (rtos_bytes < HOOK_OFF + 4U)
        return;
    if (get_le32(rtos_dst + HOOK_OFF) != 0x97FF7BF4U)
        return;
    for (uint32_t i = 0; i < 128U; i += 4U) {
        if (get_le32(rtos_dst + CAVE_OFF + i) != 0U)
            return;
    }

    /*
     * 28 instructions + 5 literal words = 33 words (132 B) at VA 0x10F937480:
     *   +0x00..+0x08: x0 = 0x11D1F2580
     *   +0x0c..+0x1c: anchor check *(u32*)x0 == 0xD12043FF (sub sp, sp, #0x810), else b done (+0x68)
     *   +0x20..+0x2c: x3 = (0xD65F03C0ULL << 32) | 0x52800000ULL  ("mov w0,#0; ret")
     *   +0x30..+0x40: patch 5 NAND loaders (+0x00, +0x70, +0xe0, +0x150, +0x1c0)
     *   +0x44..+0x50: x0 += 0x230 (0x11D1F27B0), anchor check == 0xD12043FF, else b done (+0x68)
     *   +0x54..+0x64: copy 5 insns from 16-byte aligned lit_7b0 (+0x70) into 0x11D1F27B0
     *   +0x68:        b 0x10F9370A4 (D-cache clean all; returns to 0x10F9580D8 -> I-cache inv all)
     *   +0x6c:        nop (align lit_7b0 to 16 B)
     *   +0x70..+0x80: lit_7b0 = { mov x0,#0x180000; movk x0,#4,lsl#32; mov x1,#0x1290000;
     *                             movk x1,#4,lsl#32; b 0x11D3C9480 }
     */
    static const uint32_t stub[33] = {
        0xD284B000U, /* +0x00: movz x0, #0x2580 */
        0xF2A3A3E0U, /* +0x04: movk x0, #0x1d1f, lsl #16 */
        0xF2C00020U, /* +0x08: movk x0, #0x1, lsl #32 */
        0xB9400001U, /* +0x0c: ldr  w1, [x0] */
        0x52887FE2U, /* +0x10: movz w2, #0x43ff */
        0x72BA2402U, /* +0x14: movk w2, #0xd120, lsl #16 */
        0x6B02003FU, /* +0x18: cmp  w1, w2 */
        0x54000261U, /* +0x1c: b.ne +0x4c -> +0x68 (done) */
        0xD2800003U, /* +0x20: movz x3, #0x0000 */
        0xF2AA5003U, /* +0x24: movk x3, #0x5280, lsl #16 */
        0xF2C07803U, /* +0x28: movk x3, #0x03c0, lsl #32 */
        0xF2FACBE3U, /* +0x2c: movk x3, #0xd65f, lsl #48 */
        0xF9000003U, /* +0x30: str  x3, [x0, #0x00] */
        0xF9003803U, /* +0x34: str  x3, [x0, #0x70] */
        0xF9007003U, /* +0x38: str  x3, [x0, #0xe0] */
        0xF900A803U, /* +0x3c: str  x3, [x0, #0x150] */
        0xF900E003U, /* +0x40: str  x3, [x0, #0x1c0] */
        0x9108C000U, /* +0x44: add  x0, x0, #0x230  (0x11D1F27B0) */
        0xB9400001U, /* +0x48: ldr  w1, [x0] */
        0x6B02003FU, /* +0x4c: cmp  w1, w2 */
        0x540000C1U, /* +0x50: b.ne +0x18 -> +0x68 (done) */
        0x100000E4U, /* +0x54: adr  x4, +0x1c -> +0x70 (lit_7b0) */
        0xA9401885U, /* +0x58: ldp  x5, x6, [x4] */
        0xB9401087U, /* +0x5c: ldr  w7, [x4, #0x10] */
        0xA9001805U, /* +0x60: stp  x5, x6, [x0] */
        0xB9001007U, /* +0x64: str  w7, [x0, #0x10] */
        0x17FFFEEFU, /* +0x68: b    0x10F9370A4 (done) */
        0xD503201FU, /* +0x6c: nop  (align lit_7b0 to 16 B) */
        0xD2A00300U, /* +0x70: mov  x0, #0x180000 */
        0xF2C00080U, /* +0x74: movk x0, #0x4, lsl #32 */
        0xD2A02521U, /* +0x78: mov  x1, #0x1290000 */
        0xF2C00081U, /* +0x7c: movk x1, #0x4, lsl #32 */
        0x14075B30U, /* +0x80: b    0x11D3C9480 */
    };

    for (uint32_t i = 0; i < 33U; i++) {
        put_le32(rtos_dst + CAVE_OFF + i * 4U, stub[i]);
    }
    /* Patch 0x10F9580D4: bl 0x10F9370A4 -> bl 0x10F937480 */
    put_le32(rtos_dst + HOOK_OFF, 0x97FF7CEBU);
    clean_dcache_range(rtos_dst + CAVE_OFF, sizeof(stub));
    clean_dcache_range(rtos_dst + HOOK_OFF, 64U);
}

/*
 * Preload U-Boot / Linux / DTB / rfs1 / rfs2 (entries [2..6] of 05_program storage table)
 * straight from the SD .BIN into DRAM so even total internal 05_program destruction
 * (including U-Boot / rfs1 / rfs2 / slot7 / storage table bricks) boots straight to Camera UI.
 */
static int preload_linux_from_sd(void) {
    if (!g_prog_tbl_valid || g_linux_preloaded)
        return 0;
    for (uint32_t idx = 2U; idx <= 6U; idx++) {
        const uint8_t *e = g_prog_tbl + idx * 32U;
        uint64_t addr = get_le64(e + 0);
        uint32_t sec  = get_le32(e + 16);
        uint32_t cnt  = get_le32(e + 20);
        if (addr < 0x400000000ULL || addr >= 0x40F000000ULL || cnt == 0U)
            continue;
        if (read_decrypt_part_range(&g_part_prog, sec, cnt, (uint8_t *)(uintptr_t)addr) != 0)
            return -1;
    }
    g_linux_preloaded = 1U;
    return 0;
}

/* ---------- Hooked nand_read(ch == 0) handler ---------- */

int sd_nand_read(uint32_t sector, uint32_t count, uint8_t *dst) {
    if (count == 0 || dst == 0) {
        nand_phy_restore();
        return -1;
    }
    if (ensure_initialized() != 0) {
        nand_phy_restore();
        return -2;
    }

    const struct upd_part *part;
    uint32_t part_sec;
    if (sector < PROG_SECTORS) {
        part = &g_part_prog;
        part_sec = sector;
    } else {
        part = &g_part_comp;
        part_sec = sector - PROG_SECTORS;
    }

    int rc = read_decrypt_part_range(part, part_sec, count, dst);
    if (rc != 0) {
        nand_phy_restore();
        return rc;
    }

    /* Call 1 (sector 0): capture 512 B storage table from clean SD 05_program */
    if (sector == 0U && count >= 1U) {
        for (uint32_t i = 0; i < 512U; i++)
            g_prog_tbl[i] = dst[i];
        uint64_t ub_addr  = get_le64(g_prog_tbl + 2U * 32U);
        uint64_t dtb_addr = get_le64(g_prog_tbl + 4U * 32U);
        if (ub_addr == 0x400180000ULL && dtb_addr == 0x401290000ULL)
            g_prog_tbl_valid = 1U;
    }
    /* Call 2 (sector 1): rtos.bin loaded -> install post-LZ4 hook to skip broken NAND Linux/rfs reads */
    else if (sector == 1U && g_prog_tbl_valid && (uintptr_t)dst == 0x40F926000UL) {
        patch_rtos_post_lz4(dst, count * 512U);
    }
    /* Call 4 (sector 0x16604): 06_compress_pr loaded -> preload clean U-Boot/Linux/DTB/rfs1/rfs2 from SD */
    else if (sector == (PROG_SECTORS + 4U) && g_prog_tbl_valid && !g_linux_preloaded) {
        if (preload_linux_from_sd() != 0) {
            sdhci_shutdown(g_sd_base);
            return -6;
        }
        sdhci_shutdown(g_sd_base);
    }
    return 0;
}

/*
 * Entry trampoline placed at exact start of 0x08216000 (.text.entry).
 * Matches stock 01_loader1 nand_read ABI:
 *   int nand_read(uint32_t sector, uint32_t count, void *dst, uint32_t ch)
 */
__attribute__((section(".text.entry"), naked, used))
void _sd_hook_entry(void) {
    __asm__ volatile(
        "cbnz w3, 1f\n"
        /* Save args in case sd_nand_read fails and we fall back to stock NAND */
        "stp x0, x1, [sp, #-0x30]!\n"
        "stp x2, x3, [sp, #0x10]\n"
        "str x30, [sp, #0x20]\n"
        "bl sd_nand_read\n"
        "cbnz w0, 2f\n"
        /* Success: return 0 */
        "ldr x30, [sp, #0x20]\n"
        "add sp, sp, #0x30\n"
        "ret\n"
        /* Fallback to internal NAND if SD recovery failed */
        "2:\n"
        "ldr x30, [sp, #0x20]\n"
        "ldp x2, x3, [sp, #0x10]\n"
        "ldp x0, x1, [sp], #0x30\n"
        "1:\n"
        "stp x19, x20, [sp, #-0x40]!\n"
        "mov x16, #0x5E0C\n"
        "movk x16, #0x0820, lsl #16\n"
        "br x16\n"
    );
}
#endif
