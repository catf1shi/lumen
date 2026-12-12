/*
 * sd_log_test.c -- Minimal diagnostic /SD.DAT payload for Panasonic S5M2 V3.7
 *
 * Hooks 01_loader1 nand_read (0x08205E08):
 *   - On the first ch == 0 call (before loading 05_program), samples the four
 *     always-on GPIO registers (0x0D151018/1C/30/38), initializes SDHCI Slot 1
 *     (fallback Slot 2), mounts FAT32, writes one diagnostic line to
 *     /SDTEST.LOG in the root directory, cleanly shuts down SDHCI, and then
 *     falls straight through to stock nand_read so the camera continues its
 *     normal internal NAND boot into the viewfinder.
 *
 * Linked into 01_loader1 zero cave 0x08216000..0x0821BFFF (24 KiB).
 */
#include <stdint.h>

#define SDHCI_SLOT1_BASE      0x19820000UL
#define SDHCI_SLOT2_BASE      0x19824000UL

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
#define PRNSTS_BUF_WR_EN      (1U << 10)
#define PRNSTS_BUF_RD_EN      (1U << 11)
#define PRNSTS_CARD_INSERTED  (1U << 16)

#define INT_CMD_COMPLETE      (1U << 0)
#define INT_XFER_COMPLETE     (1U << 1)
#define INT_BUF_WR_RDY        (1U << 4)
#define INT_BUF_RD_RDY        (1U << 5)
#define INT_ERROR             (1U << 15)

#define GPIO_1018             0x0D151018UL
#define GPIO_101C             0x0D15101CUL
#define GPIO_1020             0x0D151020UL
#define GPIO_1030             0x0D151030UL
#define GPIO_1034             0x0D151034UL
#define GPIO_1038             0x0D151038UL
#define GPIO_1060             0x0D151060UL
#define GPIO_01AC             0x0D1501ACUL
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

static int       g_done;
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
static uint8_t   g_log_buf[512] __attribute__((aligned(16)));
static uint8_t   g_vfy_buf[512] __attribute__((aligned(16)));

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
static inline void put_le16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v);
    p[1] = (uint8_t)(v >> 8);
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
        delay_loops(ms * 40000U);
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

    /* Exact Mask Boot ROM 0x1529c/0x152d0 + 0x21e4/0x2070 pinmux & clock sequence */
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

static int sd_write_sector(uint32_t lba, const uint8_t *src) {
    uintptr_t base = g_sd_base;
    uint32_t arg = g_sd_ccs ? lba : (lba * 512U);
    if (sdhci_send_cmd((24U << 8) | 0x3AU, arg, 0x0000U, 1U, 0) != 0)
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
        if ((st & INT_BUF_WR_RDY) || (rd32(base + REG_PRNSTS) & PRNSTS_BUF_WR_EN)) {
            wr16(base + REG_NORINTSTS, INT_BUF_WR_RDY);
            break;
        }
    }
    if (!t) return -3;

    for (int w = 0; w < 128; w++) {
        wr32(base + REG_BDATA, get_le32(src + w * 4));
    }

    t = 2000000U;
    while (--t) {
        uint16_t st = rd16(base + REG_NORINTSTS);
        if (st & INT_ERROR) {
            wr16(base + REG_NORINTSTS, 0xFFFF);
            wr16(base + REG_ERRINTSTS, 0xFFFF);
            sdhci_swrst(base, 0x06);
            return -4;
        }
        if (st & INT_XFER_COMPLETE) {
            wr16(base + REG_NORINTSTS, INT_XFER_COMPLETE);
            break;
        }
    }
    if (!t) return -5;

    t = 1000000U;
    while ((rd32(base + REG_PRNSTS) & (PRNSTS_CMD_INHIBIT | PRNSTS_DAT_INHIBIT)) && --t) {}
    if (!t) return -6;

    /* Poll CMD13 (SEND_STATUS) until card returns to TRAN (4) & READY_FOR_DATA */
    for (int i = 0; i < 4000; i++) {
        uint32_t st = 0;
        if (sdhci_send_cmd((13U << 8) | 0x1AU, g_sd_rca, 0, 0, &st) == 0) {
            if (((st >> 9) & 0xFU) == 4U && (st & (1U << 8)))
                return 0;
        }
        delay_loops(2000);
    }
    return -7;
}

static uint32_t fat32_next_cluster(uint32_t fat_lba, uint32_t clus) {
    uint32_t sec = fat_lba + (clus >> 7);
    if (sd_read_sector(sec, g_fat_buf) != 0)
        return 0x0FFFFFFFU;
    return get_le32(g_fat_buf + ((clus & 127U) * 4U)) & 0x0FFFFFFFU;
}

static uint32_t format_log_line(uint8_t *buf, uint32_t slot,
                                uint32_t g18, uint32_t g1c, uint32_t g30, uint32_t g38) {
    static const char hex[] = "0123456789ABCDEF";
    memset(buf, 0, 512);
    uint32_t pos = 0;
    const char *hdr = "SD.DAT LOGTEST OK | SLOT=";
    while (*hdr) buf[pos++] = (uint8_t)*hdr++;
    buf[pos++] = (uint8_t)('0' + (slot & 3U));

    const char *tags[4] = { " G18=", " G1C=", " G30=", " G38=" };
    uint32_t vals[4]    = { g18, g1c, g30, g38 };
    for (int i = 0; i < 4; i++) {
        const char *t = tags[i];
        while (*t) buf[pos++] = (uint8_t)*t++;
        uint32_t v = vals[i];
        for (int s = 28; s >= 0; s -= 4) {
            buf[pos++] = (uint8_t)hex[(v >> s) & 0xFU];
        }
    }
    buf[pos++] = '\r';
    buf[pos++] = '\n';
    return pos;
}

static void update_fsinfo(uint32_t lba, uint32_t next_free) {
    if (sd_read_sector(lba, g_fat_buf) != 0)
        return;
    if (get_le32(g_fat_buf + 0) != 0x41615252U ||
        get_le32(g_fat_buf + 484) != 0x61417272U ||
        g_fat_buf[510] != 0x55 || g_fat_buf[511] != 0xAA)
        return;
    uint32_t free_cnt = get_le32(g_fat_buf + 488);
    if (free_cnt != 0xFFFFFFFFU && free_cnt > 0U)
        put_le32(g_fat_buf + 488, free_cnt - 1U);
    put_le32(g_fat_buf + 492, next_free);
    (void)sd_write_sector(lba, g_fat_buf);
}

static int fat32_write_log(uint32_t slot, uint32_t g18, uint32_t g1c, uint32_t g30, uint32_t g38) {
    if (sd_read_sector(0, g_sec_buf) != 0)
        return -1;
    if (g_sec_buf[510] != 0x55 || g_sec_buf[511] != 0xAA)
        return -2;

    uint32_t part_lba = 0;
    if (!str_eq(g_sec_buf + 82, "FAT32", 5)) {
        part_lba = get_le32(g_sec_buf + 454);
        if (part_lba == 0) return -3;
        if (sd_read_sector(part_lba, g_sec_buf) != 0)
            return -4;
        if (g_sec_buf[510] != 0x55 || g_sec_buf[511] != 0xAA)
            return -5;
    }

    uint16_t bps        = get_le16(g_sec_buf + 11);
    uint8_t  spc        = g_sec_buf[13];
    uint16_t res        = get_le16(g_sec_buf + 14);
    uint8_t  nfats      = g_sec_buf[16];
    uint16_t tot_sec16  = get_le16(g_sec_buf + 19);
    uint32_t tot_sec32  = get_le32(g_sec_buf + 32);
    uint32_t fatsz      = get_le32(g_sec_buf + 36);
    uint32_t root_clus  = get_le32(g_sec_buf + 44);
    uint16_t fsinfo_rel = get_le16(g_sec_buf + 48);
    uint16_t bkboot_rel = get_le16(g_sec_buf + 50);
    uint32_t tot_sec    = tot_sec16 ? (uint32_t)tot_sec16 : tot_sec32;

    if (bps != 512U || spc == 0U || res == 0U || nfats == 0U ||
        fatsz == 0U || root_clus < 2U || tot_sec == 0U)
        return -6;

    uint32_t fat1_lba = part_lba + (uint32_t)res;
    uint32_t data_lba = fat1_lba + (uint32_t)nfats * fatsz;
    if (tot_sec <= (data_lba - part_lba))
        return -7;
    uint32_t max_clus = 2U + (tot_sec - (data_lba - part_lba)) / (uint32_t)spc;

    uint32_t found_dir_lba = 0;
    uint32_t found_dir_idx = 0;
    uint32_t found_clus = 0;
    int have_found = 0;

    uint32_t free_dir_lba = 0;
    uint32_t free_dir_idx = 0;
    int have_free = 0;

    uint32_t clus = root_clus;
    for (int c_iter = 0; c_iter < 64 && clus >= 2U && clus < 0x0FFFFFF8U; c_iter++) {
        uint32_t cl_lba = data_lba + (clus - 2U) * (uint32_t)spc;
        for (uint32_t s = 0; s < (uint32_t)spc; s++) {
            uint32_t cur_lba = cl_lba + s;
            if (sd_read_sector(cur_lba, g_sec_buf) != 0)
                return -8;
            for (uint32_t e = 0; e < 16U; e++) {
                const uint8_t *ent = g_sec_buf + e * 32U;
                if (ent[0] == 0x00) {
                    if (!have_free) {
                        free_dir_lba = cur_lba;
                        free_dir_idx = e;
                        have_free = 1;
                    }
                    goto scan_done;
                }
                if (ent[0] == 0xE5) {
                    if (!have_free) {
                        free_dir_lba = cur_lba;
                        free_dir_idx = e;
                        have_free = 1;
                    }
                    continue;
                }
                uint8_t attr = ent[11];
                if ((attr & 0x0F) == 0x0F || (attr & 0x18))
                    continue;
                if (str_eq(ent, "SDTEST  LOG", 11)) {
                    found_dir_lba = cur_lba;
                    found_dir_idx = e;
                    found_clus = ((uint32_t)get_le16(ent + 20) << 16) |
                                 (uint32_t)get_le16(ent + 26);
                    have_found = 1;
                    goto scan_done;
                }
            }
        }
        clus = fat32_next_cluster(fat1_lba, clus);
    }

scan_done:;
    uint32_t log_len = format_log_line(g_log_buf, slot, g18, g1c, g30, g38);

    if (have_found && found_clus >= 2U && found_clus < max_clus) {
        uint32_t data_sec = data_lba + (found_clus - 2U) * (uint32_t)spc;
        if (sd_write_sector(data_sec, g_log_buf) != 0)
            return -9;
        if (sd_read_sector(found_dir_lba, g_sec_buf) != 0)
            return -10;
        uint8_t *ent = g_sec_buf + found_dir_idx * 32U;
        put_le32(ent + 28, log_len);
        if (sd_write_sector(found_dir_lba, g_sec_buf) != 0)
            return -11;
        if (sd_read_sector(data_sec, g_vfy_buf) != 0)
            return -12;
        for (uint32_t i = 0; i < log_len; i++) {
            if (g_vfy_buf[i] != g_log_buf[i]) return -13;
        }
        return 0;
    }

    if (!have_free)
        return -14;

    /* Allocate 1 free cluster in FAT1 (and mirror to FAT2..FATn) */
    uint32_t alloc_clus = 0;
    for (uint32_t fat_sec = 0; fat_sec < fatsz; fat_sec++) {
        if (sd_read_sector(fat1_lba + fat_sec, g_fat_buf) != 0)
            return -15;
        for (uint32_t j = 0; j < 128U; j++) {
            uint32_t c = fat_sec * 128U + j;
            if (c < 3U) continue;
            if (c >= max_clus) goto fat_full;
            uint32_t v = get_le32(g_fat_buf + j * 4U);
            if ((v & 0x0FFFFFFFU) == 0U) {
                alloc_clus = c;
                put_le32(g_fat_buf + j * 4U, (v & 0xF0000000U) | 0x0FFFFFFFU);
                for (uint32_t f = 0; f < (uint32_t)nfats; f++) {
                    if (sd_write_sector(fat1_lba + f * fatsz + fat_sec, g_fat_buf) != 0)
                        return -16;
                }
                goto fat_done;
            }
        }
    }

fat_full:
    return -17;

fat_done:;
    uint32_t data_sec = data_lba + (alloc_clus - 2U) * (uint32_t)spc;
    if (sd_write_sector(data_sec, g_log_buf) != 0)
        return -18;

    if (sd_read_sector(free_dir_lba, g_sec_buf) != 0)
        return -19;
    uint8_t *ent = g_sec_buf + free_dir_idx * 32U;
    memset(ent, 0, 32);
    memcpy(ent, "SDTEST  LOG", 11);
    ent[11] = 0x20; /* ATTR_ARCHIVE */
    put_le16(ent + 16, 0x5D89U); /* 2026-12-09 */
    put_le16(ent + 18, 0x5D89U);
    put_le16(ent + 20, (uint16_t)(alloc_clus >> 16));
    put_le16(ent + 24, 0x5D89U);
    put_le16(ent + 26, (uint16_t)(alloc_clus & 0xFFFFU));
    put_le32(ent + 28, log_len);
    if (sd_write_sector(free_dir_lba, g_sec_buf) != 0)
        return -20;

    if (fsinfo_rel > 0U && fsinfo_rel < res) {
        update_fsinfo(part_lba + (uint32_t)fsinfo_rel, alloc_clus + 1U);
        if (bkboot_rel > 0U && (uint32_t)bkboot_rel + (uint32_t)fsinfo_rel < (uint32_t)res)
            update_fsinfo(part_lba + (uint32_t)bkboot_rel + (uint32_t)fsinfo_rel, alloc_clus + 1U);
    }

    if (sd_read_sector(data_sec, g_vfy_buf) != 0)
        return -21;
    for (uint32_t i = 0; i < log_len; i++) {
        if (g_vfy_buf[i] != g_log_buf[i]) return -22;
    }
    return 0;
}

void sd_log_once(void) {
    if (g_done) return;
    g_done = 1;

    uint32_t g18 = rd32(GPIO_1018);
    uint32_t g1c = rd32(GPIO_101C);
    uint32_t g30 = rd32(GPIO_1030);
    uint32_t g38 = rd32(GPIO_1038);

    const uintptr_t bases[2] = { SDHCI_SLOT1_BASE, SDHCI_SLOT2_BASE };
    for (uint32_t i = 0; i < 2U; i++) {
        uintptr_t base = bases[i];
        int rc = sdhci_init_slot(base, i);
        if (rc == 0) {
            rc = fat32_write_log(i + 1U, g18, g1c, g30, g38);
            sdhci_shutdown(base);
            if (rc == 0) break;
        } else {
            sdhci_shutdown(base);
        }
    }
    /* Boot ROM 0xE320 -> 0x14B64(0xFF) zeros 0x1BA00300 before jumping into /SD.DAT;
     * stock 01_loader1 never re-enables NAND PHY, so restore it before internal NAND reads. */
    nand_phy_restore();
}

/*
 * Entry trampoline placed at exact start of 0x08216000 (.text.entry).
 * Matches stock 01_loader1 nand_read ABI:
 *   int nand_read(uint32_t sector, uint32_t count, void *dst, uint32_t ch)
 */
__attribute__((section(".text.entry"), naked, used))
void _sd_log_entry(void) {
    __asm__ volatile(
        "cbnz w3, 1f\n"
        "stp x0, x1, [sp, #-0x30]!\n"
        "stp x2, x3, [sp, #0x10]\n"
        "str x30, [sp, #0x20]\n"
        "bl sd_log_once\n"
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
