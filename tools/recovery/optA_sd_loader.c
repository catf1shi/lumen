/*
 * optA_sd_loader.c -- Self-contained Stage-2 /SD.DAT loader for S5M2 V3.7 loader1-optA v7
 *
 * Linked to run inside SRAM at 0x08400000 (with SP = 0x0840F000).
 * Copied and entered by the 0x08216000 assembly trampoline only when Playback + LVF
 * is held on Core 0.
 *
 * Architectural guarantees:
 *   - ZERO calls or memory reads into Mask Boot ROM (0x00000000..0x0001FFFF).
 *   - ZERO writes to NAND PHY / NAND clocks (0x1BA0xxxx, 0x0D1520A4, 0x0D15071C,
 *     0x0D1520CC, 0x0D1520D4, or upper 16 bits of 0x0D152000 / 0x0D1520A0).
 *   - ZERO touches to USB / SPI / GIC / System Counter (0x0D140000).
 *   - ZERO changes to SCTLR_EL3 / CPUECTLR_EL1 / VBAR_EL3 (keeps M=C=I=0).
 *   - Loads /SD.DAT (<= 129,024 B) directly into 0x08200000..0x0821F7FF,
 *     cleanly shuts down SDHCI & card power, flushes icache, and jumps to 0x08200000.
 *   - On missing card / missing /SD.DAT / any error, shuts down SDHCI & restores
 *     SD GPIO/clocks and falls back unconditionally to 0x08200004 (stock boot).
 */
#include <stdint.h>

#define SDHCI_SLOT1_BASE      0x19820000UL
#define SDHCI_SLOT2_BASE      0x19824000UL

#define LOADER1_LOAD_ADDR     0x08200000UL
#define LOADER1_MAX_SIZE      0x0001F800U   /* 129,024 B */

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

static int       g_hw_saved;
static uint32_t  g_save_2000;
static uint32_t  g_save_20a0;
static uint32_t  g_save_01ac;
static uint32_t  g_save_1020;
static uint32_t  g_save_1030;
static uint32_t  g_save_1034;
static uint32_t  g_save_1060;
static uint32_t  g_save_1130;
static uint32_t  g_save_1330;
static uint32_t  g_save_1430;
static uintptr_t g_sd_base;
static uint32_t  g_sd_ccs;
static uint32_t  g_sd_rca;
static uint8_t   g_sec_buf[512] __attribute__((aligned(16)));
static uint8_t   g_fat_buf[512] __attribute__((aligned(16)));

void *memset(void *dst, int c, unsigned long n) {
    uint8_t *p = (uint8_t *)dst;
    for (unsigned long i = 0; i < n; i++) p[i] = (uint8_t)c;
    return dst;
}

void *memcpy(void *dst, const void *src, unsigned long n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (unsigned long i = 0; i < n; i++) d[i] = s[i];
    return dst;
}

static inline uint32_t rd32(uintptr_t addr) { return *(volatile uint32_t *)addr; }
static inline uint16_t rd16(uintptr_t addr) { return *(volatile uint16_t *)addr; }
static inline uint8_t  rd8(uintptr_t addr)  { return *(volatile uint8_t *)addr; }
static inline void wr32(uintptr_t addr, uint32_t v) { *(volatile uint32_t *)addr = v; }
static inline void wr16(uintptr_t addr, uint16_t v) { *(volatile uint16_t *)addr = v; }
static inline void wr8(uintptr_t addr, uint8_t v)   { *(volatile uint8_t *)addr = v; }

static inline uint16_t get_le16(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}
static inline uint32_t get_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline void put_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v);
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static void delay_loops(uint32_t n) {
    for (volatile uint32_t i = 0; i < n; i++) {
        __asm__ volatile("" ::: "memory");
    }
}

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
        delay_loops(ms * 60000U);
    }
}

static void sdhci_swrst(uintptr_t base, uint8_t mask) {
    wr8(base + REG_SWRST, mask);
    uint32_t rt = 200000U;
    while ((rd8(base + REG_SWRST) & mask) && --rt) {}
}

static int str_eq(const uint8_t *a, const char *b, int n) {
    for (int i = 0; i < n; i++) {
        if (a[i] != (uint8_t)b[i]) return 0;
    }
    return 1;
}

static int sdhci_send_cmd(uint16_t cmd_reg, uint32_t arg, uint16_t xfer,
                          uint16_t blkcnt, uint32_t *rsp0) {
    uintptr_t base = g_sd_base;
    uint32_t mask = PRNSTS_CMD_INHIBIT | ((cmd_reg & 0x20U) ? PRNSTS_DAT_INHIBIT : 0U);
    uint32_t t = 500000U;
    while ((rd32(base + REG_PRNSTS) & mask) && --t) {}
    if (!t) return -1;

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

    /* Power on S5M2 SD slot 3.3V VDD1 (active-low) & VOL switches, then settle 50 ms */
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

    /* Configure ONLY SD1/SD2 pinmux & clocks; never touch NAND/SPI/USB bits */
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
    delay_loops(20000U);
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

static int sdhci_init_slot(uintptr_t base, uint32_t slot_idx) {
    g_sd_base = base;
    g_sd_rca = 0;

    sdhci_hw_enable(slot_idx);

    /* Release Socionext SDHCI wrapper reset before touching standard regs */
    wr32(base + REG_VEND_200, 1U);
    delay_ms_hw(1U);
    wr32(base + REG_VEND_1E0, 0x00010000U);
    wr32(base + REG_VEND_1E4, 0x000F0101U);
    wr32(base + REG_VEND_1E0, 0x00000000U);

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

    if (sdhci_send_cmd((0U << 8) | 0x00U, 0, 0, 0, 0) != 0)
        return -4;
    delay_ms_hw(2U);

    uint32_t rsp = 0;
    (void)sdhci_send_cmd((8U << 8) | 0x1AU, 0x000001AAU, 0, 0, &rsp);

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

    if (sdhci_send_cmd((2U << 8) | 0x09U, 0, 0, 0, 0) != 0)
        return -8;

    uint32_t rca = 0;
    if (sdhci_send_cmd((3U << 8) | 0x1AU, 0, 0, 0, &rca) != 0)
        return -9;
    rca &= 0xFFFF0000U;
    g_sd_rca = rca;

    if (sdhci_send_cmd((7U << 8) | 0x1BU, rca, 0, 0, 0) != 0)
        return -10;
    t = 500000U;
    while ((rd32(base + REG_PRNSTS) & (PRNSTS_CMD_INHIBIT | PRNSTS_DAT_INHIBIT)) && --t) {}
    wr16(base + REG_CLKCON, 0x0801);
    t = 200000U;
    while (!(rd16(base + REG_CLKCON) & 0x0002) && --t) {}
    wr16(base + REG_CLKCON, 0x0807);

    (void)sdhci_send_cmd((16U << 8) | 0x1AU, 512U, 0, 0, 0);
    return 0;
}

static void sdhci_shutdown(uintptr_t base) {
    if (g_sd_rca != 0U) {
        (void)sdhci_send_cmd((0U << 8) | 0x00U, 0, 0, 0, 0);
        delay_loops(5000U);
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

static int sd_read_sector(uint32_t lba, uint8_t *dst) {
    uintptr_t base = g_sd_base;
    uint32_t arg = g_sd_ccs ? lba : (lba * 512U);
    if (sdhci_send_cmd((17U << 8) | 0x3AU, arg, 0x0010U, 1U, 0) != 0)
        return -1;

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

    for (int w = 0; w < 128; w++) {
        uint32_t v = rd32(base + REG_BDATA);
        put_le32(dst + w * 4, v);
    }

    t = 1000000U;
    while (!(rd16(base + REG_NORINTSTS) & INT_XFER_COMPLETE) && --t) {}
    wr16(base + REG_NORINTSTS, INT_XFER_COMPLETE);
    return t ? 0 : -4;
}

static uint32_t fat32_next_cluster(uint32_t fat_lba, uint32_t clus) {
    uint32_t sec = fat_lba + (clus >> 7);
    if (sd_read_sector(sec, g_fat_buf) != 0)
        return 0x0FFFFFFFU;
    return get_le32(g_fat_buf + ((clus & 127U) * 4U)) & 0x0FFFFFFFU;
}

static int is_fat_part_type(uint8_t ptype) {
    return ptype == 0x0BU || ptype == 0x0CU || ptype == 0x0EU ||
           ptype == 0x06U || ptype == 0x04U || ptype == 0x01U;
}

static int validate_fat32_vbr(const uint8_t *vbr,
                              uint8_t *out_spc, uint16_t *out_res, uint8_t *out_nfats,
                              uint32_t *out_fatsz, uint32_t *out_root, uint32_t *out_tot) {
    if (vbr[510] != 0x55U || vbr[511] != 0xAAU)
        return -1;
    uint16_t bps       = get_le16(vbr + 11);
    uint8_t  spc       = vbr[13];
    uint16_t res       = get_le16(vbr + 14);
    uint8_t  nfats     = vbr[16];
    uint16_t root_cnt  = get_le16(vbr + 17);
    uint16_t tot16     = get_le16(vbr + 19);
    uint16_t fatsz16   = get_le16(vbr + 22);
    uint32_t tot32     = get_le32(vbr + 32);
    uint32_t fatsz32   = get_le32(vbr + 36);
    uint32_t root_clus = get_le32(vbr + 44);
    uint32_t tot_sec   = tot16 ? (uint32_t)tot16 : tot32;

    if (bps != 512U || spc == 0U || (spc & (spc - 1U)) != 0U)
        return -2;
    if (res == 0U || nfats == 0U || root_cnt != 0U || fatsz16 != 0U || fatsz32 == 0U)
        return -3;
    if (root_clus < 2U || tot_sec == 0U)
        return -4;

    *out_spc = spc;
    *out_res = res;
    *out_nfats = nfats;
    *out_fatsz = fatsz32;
    *out_root = root_clus;
    *out_tot = tot_sec;
    return 0;
}

static int fat32_load_sddat(void) {
    if (sd_read_sector(0U, g_sec_buf) != 0)
        return -1;
    if (g_sec_buf[510] != 0x55U || g_sec_buf[511] != 0xAAU)
        return -2;

    uint32_t part_lba = 0;
    uint8_t spc = 0, nfats = 0;
    uint16_t res = 0;
    uint32_t fatsz = 0, root_clus = 0, tot_sec = 0;
    int found_vbr = 0;

    /* Check MBR partition entries 0..3 first (most SDHC/SDXC cards) */
    uint8_t mbr_copy[64];
    memcpy(mbr_copy, g_sec_buf + 446, 64);
    for (int p = 0; p < 4; p++) {
        const uint8_t *pe = mbr_copy + p * 16;
        uint8_t ptype = pe[4];
        uint32_t lba_start = get_le32(pe + 8);
        if (is_fat_part_type(ptype) && lba_start != 0U) {
            if (sd_read_sector(lba_start, g_sec_buf) == 0 &&
                validate_fat32_vbr(g_sec_buf, &spc, &res, &nfats, &fatsz, &root_clus, &tot_sec) == 0) {
                part_lba = lba_start;
                found_vbr = 1;
                break;
            }
        }
    }

    /* Fallback: superfloppy VBR at LBA 0 */
    if (!found_vbr) {
        if (sd_read_sector(0U, g_sec_buf) != 0)
            return -3;
        if (!str_eq(g_sec_buf + 82, "FAT32", 5) ||
            validate_fat32_vbr(g_sec_buf, &spc, &res, &nfats, &fatsz, &root_clus, &tot_sec) != 0) {
            return -4;
        }
        part_lba = 0U;
    }

    uint32_t fat1_lba = part_lba + (uint32_t)res;
    uint32_t data_lba = fat1_lba + (uint32_t)nfats * fatsz;
    if (tot_sec <= (data_lba - part_lba))
        return -5;
    uint32_t max_clus = 2U + (tot_sec - (data_lba - part_lba)) / (uint32_t)spc;
    if (root_clus >= max_clus)
        return -6;

    uint32_t file_clus = 0;
    uint32_t file_size = 0;
    int found_file = 0;

    uint32_t clus = root_clus;
    for (int c_iter = 0; c_iter < 64 && clus >= 2U && clus < 0x0FFFFFF8U; c_iter++) {
        if (clus >= max_clus) break;
        uint32_t cl_lba = data_lba + (clus - 2U) * (uint32_t)spc;
        for (uint32_t s = 0; s < (uint32_t)spc; s++) {
            if (sd_read_sector(cl_lba + s, g_sec_buf) != 0)
                return -7;
            for (uint32_t e = 0; e < 16U; e++) {
                const uint8_t *ent = g_sec_buf + e * 32U;
                if (ent[0] == 0x00U)
                    goto dir_done;
                if (ent[0] == 0xE5U)
                    continue;
                uint8_t attr = ent[11];
                if ((attr & 0x0FU) == 0x0FU || (attr & 0x18U))
                    continue;
                if (str_eq(ent, "SD      DAT", 11)) {
                    file_clus = ((uint32_t)get_le16(ent + 20) << 16) |
                                (uint32_t)get_le16(ent + 26);
                    file_size = get_le32(ent + 28);
                    found_file = 1;
                    goto dir_done;
                }
            }
        }
        clus = fat32_next_cluster(fat1_lba, clus);
    }

dir_done:
    if (!found_file || file_size == 0U || file_size > LOADER1_MAX_SIZE ||
        file_clus < 2U || file_clus >= max_clus)
        return -8;

    uint8_t *dst = (uint8_t *)LOADER1_LOAD_ADDR;
    uint32_t rem = file_size;
    clus = file_clus;
    while (rem > 0U && clus >= 2U && clus < 0x0FFFFFF8U) {
        if (clus >= max_clus)
            return -9;
        uint32_t cl_lba = data_lba + (clus - 2U) * (uint32_t)spc;
        for (uint32_t s = 0; s < (uint32_t)spc && rem > 0U; s++) {
            if (rem >= 512U) {
                if (sd_read_sector(cl_lba + s, dst) != 0)
                    return -10;
                dst += 512U;
                rem -= 512U;
            } else {
                if (sd_read_sector(cl_lba + s, g_sec_buf) != 0)
                    return -11;
                memcpy(dst, g_sec_buf, rem);
                dst += rem;
                rem = 0U;
            }
        }
        if (rem > 0U)
            clus = fat32_next_cluster(fat1_lba, clus);
    }
    if (rem != 0U)
        return -12;

    if (file_size < LOADER1_MAX_SIZE) {
        memset((uint8_t *)(LOADER1_LOAD_ADDR + file_size), 0, LOADER1_MAX_SIZE - file_size);
    }

    uint32_t first_insn = rd32(LOADER1_LOAD_ADDR);
    if (first_insn == 0x00000000U || first_insn == 0xFFFFFFFFU)
        return -13;

    return 0;
}

int optA_load_sddat(void) {
    const uintptr_t bases[2] = { SDHCI_SLOT1_BASE, SDHCI_SLOT2_BASE };
    for (uint32_t i = 0; i < 2U; i++) {
        uintptr_t base = bases[i];
        int rc = sdhci_init_slot(base, i);
        if (rc == 0) {
            rc = fat32_load_sddat();
            sdhci_shutdown(base);
            if (rc == 0)
                return 1;
        } else {
            sdhci_shutdown(base);
        }
    }
    return 0;
}

__attribute__((section(".text.entry"), naked, used))
void _optA_stage2_entry(void) {
    __asm__ volatile(
        "bl optA_load_sddat\n"
        "dsb sy\n"
        "ic iallu\n"
        "dsb sy\n"
        "isb\n"
        "mov x16, #0x0000\n"
        "movk x16, #0x0820, lsl #16\n"
        "cbnz w0, 1f\n"
        "add x16, x16, #4\n"
        "1:\n"
        "mov x0, xzr\n"
        "mov x1, xzr\n"
        "mov x2, xzr\n"
        "mov x3, xzr\n"
        "mov x4, xzr\n"
        "mov x5, xzr\n"
        "mov x6, xzr\n"
        "mov x7, xzr\n"
        "mov x8, xzr\n"
        "mov x9, xzr\n"
        "mov x10, xzr\n"
        "mov x11, xzr\n"
        "mov x12, xzr\n"
        "mov x13, xzr\n"
        "mov x14, xzr\n"
        "mov x15, xzr\n"
        "mov x17, xzr\n"
        "mov x18, xzr\n"
        "mov x19, xzr\n"
        "mov x20, xzr\n"
        "mov x21, xzr\n"
        "mov x22, xzr\n"
        "mov x23, xzr\n"
        "mov x24, xzr\n"
        "mov x25, xzr\n"
        "mov x26, xzr\n"
        "mov x27, xzr\n"
        "mov x28, xzr\n"
        "mov x29, xzr\n"
        "mov x30, xzr\n"
        "br x16\n"
    );
}
