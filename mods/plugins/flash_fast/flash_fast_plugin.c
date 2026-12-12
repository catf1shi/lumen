/* DC-S5M2 V3.7 flash timing. The inline P4 selector keeps the stock
 * instruction pair intact and selects the floor for the current descriptor. */
#include "../../sd_loader/core_api.h"

enum {
    CLASSIFY,
    MAIL1,
    MAIL2,
    MAIL3,
    STEP1,
    STEP3,
    REL_FAST,
    REL_SLOW,
    STATE8,
    LV_INPUT,
    QUEUE_EDGE,
    QUEUE_REFRESH,
    QUEUE_WORKER,
    RESET_SAMPLE,
    FRAME_FIELDS,
    FRAME_KEY,
    HIGH_INHIBIT,
    HIGH_VETO,
    HIGH_RATE,
    RAW_KEY,
    RESET_MODE,
    P4,
    SITE_COUNT
};
#define FP(addr, word) {addr##ULL, word##u, 0xffffffffu}
static const struct s5m2_insn_fp sites[] = {
    FP(0x11D344C34, 0x97ffe3a3),
    FP(0x11D33E8EC, 0x9400466d),
    FP(0x11D3B9308, 0x97fe5bf2),
    FP(0x11D3B9374, 0x97fe5bd7),
    FP(0x11D1FCE44, 0x97eff2db),
    FP(0x11D1FCE6C, 0x97eff2d1),
    FP(0x11D2613F4, 0x97ffffab),
    FP(0x11D261410, 0x97ffff94),
    FP(0x11D261710, 0x97ee6124),
    FP(0x11D255C5C, 0x94000719),
    FP(0x11D255DB4, 0x9400061f),
    FP(0x11D26D8BC, 0x97ffa775),
    FP(0x11D35A88C, 0x97fbf381),
    FP(0x11CF10008, 0x940d1e0a),
    FP(0x11D26C25C, 0x97ffca59),
    FP(0x11D26C260, 0x97ffad74),
    FP(0x11D255DC8, 0x940029fa),
    FP(0x11D255CB8, 0x97f30de2),
    FP(0x11D255CD8, 0x97efa532),
    FP(0x11D2578C0, 0xa9bf7bf3),
    FP(0x11D257500, 0xa9bf7bf3),
    FP(0x11D2D4BD4, 0x1a808273),
    /* Remaining fingerprints validate the surrounding firmware, without hooks. */
    FP(0x11D2D4BC4, 0x7100001f),
    FP(0x11D2D4BC8, 0x52884ce0),
    FP(0x11D2D4BCC, 0x7a401262),
    FP(0x11D2D4BD0, 0x52884d00),
    FP(0x11D34F6D0, 0xf81f0ffe),
    FP(0x11D34E750, 0xa9bb53f3),
    FP(0x11CD26A90, 0xa9bd53f3),
    FP(0x11D363050, 0xa9be53f3),
    /* Descriptor and ready-state accessors */
    FP(0x11D344C30, 0x9101e3e0),
    FP(0x11D33DAE8, 0x39415801),
    FP(0x11D33DB68, 0xf9403400),
    FP(0x11D33DB6C, 0x39404400),
    FP(0x11D33DB70, 0xf27d001f),
    FP(0x11D33DB78, 0x1a801021),
    FP(0x11D33C820, 0xf9003660),
    FP(0x11D33C82C, 0x3901c261),
    FP(0x11D33C834, 0x3901c660),
    FP(0x11D33C8A8, 0x15ca5bc0),
    FP(0x11D33C8B0, 0x172b4030),
    FP(0x11D33C8B8, 0x172b65e0),
    /* Mailbox stores and side effects */
    FP(0x11D3502A0, 0x90000000),
    FP(0x11D3502A4, 0xf9416000),
    FP(0x11D3502A8, 0x91400400),
    FP(0x11D3502AC, 0x52800021),
    FP(0x11D3502B0, 0x39041001),
    FP(0x11D3502B4, 0x391f8c01),
    FP(0x11D3502B8, 0xd65f03c0),
    FP(0x11D3502C0, 0x172b9820),
    FP(0x11D3502D4, 0x90000000),
    FP(0x11D3502D8, 0xf9418801),
    FP(0x11D3502DC, 0x39400020),
    FP(0x11D3502E0, 0x321e0000),
    FP(0x11D3502E4, 0x39000020),
    FP(0x11D3502E8, 0x97fffcfa),
    FP(0x11D3502EC, 0x90000000),
    FP(0x11D3502F0, 0xf9418c00),
    FP(0x11D3502F4, 0x91400400),
    FP(0x11D3502F8, 0x52800021),
    FP(0x11D3502FC, 0x39041001),
    FP(0x11D350300, 0x391f8c01),
    FP(0x11D350310, 0x172b4390),
    FP(0x11D350318, 0x172b9820),
    /* Timing guards and stock light rearm sequence */
    FP(0x11CDF99B8, 0x3948ac00),
    FP(0x11CDF99C4, 0x1415a79b),
    FP(0x11CDF99C8, 0x15ca5bc0),
    FP(0x11CDF9BB0, 0x15cabde2),
    FP(0x11CDF9BA8, 0x39400000),
    FP(0x11CDF9E28, 0xb9402885),
    FP(0x11CDF9E48, 0x3948ac81),
    FP(0x11CDF9E4C, 0xb9000054),
    FP(0x11CDF9E50, 0xb900249f),
    FP(0x11CDF9E54, 0x34fffe01),
    FP(0x11CDF9E58, 0x3948a081),
    FP(0x11CDF9E5C, 0x35fffdc1),
    FP(0x11CDF9E60, 0x3908a085),
    FP(0x11CDF9E64, 0x97fcc7d7),
    FP(0x11CDF9E68, 0x9415523a),
    FP(0x11CDF9E6C, 0x2a1403e1),
    FP(0x11CDF9E70, 0xaa1303e0),
    FP(0x11CDF9E74, 0x97fcb307),
    FP(0x11CDF9E80, 0x1415a474),
    FP(0x11CDF9EA8, 0x15cabde4),
    FP(0x11CDF9EB0, 0x15ca5bc0),
    FP(0x11CD26AA4, 0x7100083f),
    FP(0x11CD26AAC, 0xb0000000),
    FP(0x11D261720, 0x54000301),
    FP(0x11D261724, 0x39400022),
    FP(0x11D261728, 0x34000322),
    FP(0x11D261790, 0x97fffec4),
    FP(0x11D261868, 0x0fa5df18),
    FP(0x11D261870, 0x0fa5deb0),
    /* high(): W19 exception, W20 descriptor, W21 sampled input. */
    FP(0x11D255C60, 0x2a0003f5),
    FP(0x11D255CC4, 0x12000273),
    FP(0x11D255CCC, 0x34fffe13),
    FP(0x11D255CD0, 0x34fffdf4),
    FP(0x11D255CDC, 0x7100281f),
    FP(0x11D255CE0, 0x54fffd61),
    FP(0x11D2576F8, 0x16e5a4a0),
    FP(0x11D2576E0, 0xb9400821),
    FP(0x11CE3DD58, 0x0fa48988),
    FP(0x11CE3E9F8, 0x15cf5e58),
    FP(0x11CE3F214, 0xb9403be0),
    FP(0x11CE3F220, 0x528000c0),
    FP(0x11CF10080, 0xb9002260),
    /* Display routing and queue */
    FP(0x11D26060C, 0x39408000),
    FP(0x11D2606A8, 0x0fa5df18),
    FP(0x11CF19450, 0x15d299cc),
    FP(0x11D255D70, 0x172b65e0),
    FP(0x11D26A2D0, 0xa9bd53f3),
    FP(0x11D257830, 0xf81f0ffe),
    FP(0x11D257504, 0x7100581f),
    FP(0x11CA3698C, 0xd0f97830),
    FP(0x11CA36990, 0x9128c210),
    FP(0x11CA36994, 0xd61f0200),
    FP(0x11CA365DC, 0xd0f97830),
    FP(0x11CA365E0, 0x912a8210),
    FP(0x11CA365E4, 0xd61f0200),
    FP(0x11D257540, 0x97df7d13),
    FP(0x11D257544, 0x2a0003f3),
    FP(0x11D257550, 0x97f2e2a8),
    FP(0x11D257558, 0x97df7c21),
    FP(0x11D2575D0, 0x16e5a458),
    FP(0x11CF0FFF4, 0xaa0003f3),
    FP(0x11D26C24C, 0x97df29d0),
    FP(0x11D26C254, 0x97ffad77),
    FP(0x11D1FD164, 0xb9400ad4),
    FP(0x11D1FD4E0, 0x0fa5a670),
    FP(0x11D257918, 0x172b9820),
    FP(0x11D2578CC, 0x39440e61),
    FP(0x11D2578D4, 0x7100083f),
    FP(0x11D2578E4, 0x39498e61),
    FP(0x11D2578E8, 0x52800220),
    FP(0x11D255C20, 0xa9be53f3),
    FP(0x11D255C70, 0x79509401),
    FP(0x11D255D08, 0x710046bf),
    FP(0x11D255D80, 0x16e51023),
    FP(0x11D255D88, 0x16e51024),
    FP(0x11D257688, 0x0fa5d7e0),
    FP(0x11D26A308, 0x79509400),
    FP(0x11D26A36C, 0x710006bf),
};
#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define LOAD(x)                                                                                    \
    ({                                                                                             \
        __typeof__(x) v_ = __atomic_load_n(&(x), __ATOMIC_RELAXED);                                \
        __atomic_thread_fence(__ATOMIC_ACQUIRE);                                                   \
        v_;                                                                                        \
    })
#define STORE(x, v)                                                                                \
    do {                                                                                           \
        __atomic_thread_fence(__ATOMIC_RELEASE);                                                   \
        __atomic_store_n(&(x), (v), __ATOMIC_RELAXED);                                             \
    } while (0)
#ifdef FLASH_HOST
static void *host_address(u64 va);
static void *host_function(u64 va);
#define AT(type, va) (*(volatile type *)host_address(va))
#define FUNCTION(type, va) ((type)host_function(va))
#else
#define AT(type, va) (*(volatile type *)(u64)(va))
#define FUNCTION(type, va) ((type)(u64)(va))
#endif

#define CAT 0x115CA5DE2ULL
#define SUB (CAT + 1)
#define B17 0x1172B4041ULL
#define DEC 0x115CA5DEBULL
#define REQUEST 0x115CA5BE4ULL
#define STAGE 0x115CABDE4ULL
#define SYNC_DONE 0x1172B4028ULL
#define MAILBOX 0x1172BA924ULL
#define NOTIFY 0x1172BB003ULL
#define PLAY 0x116E51024ULL
#define B98 0x116E51023ULL
#define EXIT_FLAG 0x10FA5DEB0ULL
#define INNER_PHASE 0x10FA5A678ULL
#define DISPLAY_ROUTE 0x1172B9923ULL
#define Q17 0x10FA5D824ULL
#define LV_HIGH 0x11u

/* Keep the existing SD config bit assignments. */
#define FLOOR_14 1u
#define FAST (1u << 2)
#define SYNC_BURST (1u << 3)
#define SAFE (FLOOR_14 | FAST | SYNC_BURST)
#define HUD_ON (1u << 6)
#define BOOST_SHIFT 7
#define BOOST_MASK (3u << BOOST_SHIFT)
enum { BOOST_OFF, BOOST_LCD, BOOST_BOTH };
#define KV_NS "FLSHFST.LMD"
typedef void (*void_fn)(void);
typedef u32 (*read_fn)(void);
static const struct s5m2_core_api *api;
static void *next[SITE_COUNT];
static u32 handles[SITE_COUNT], installed, active, config;
#define CPUS 4u
static u32 generation[CPUS];
static u64 classified, handshake, continuation; /* generation + packed descriptor */
static int zh(void) { return AT(u32, 0x1211786F0ULL) == 2u; }
static int shooting(void) {
    u32 mode = AT(u32, PLAY);
    return mode != 2 && mode != 3;
}
static u32 boost_mode(u32 cfg) { return (cfg & BOOST_MASK) >> BOOST_SHIFT; }

#ifdef FLASH_HOST
static u32 host_cpu;
static u64 enter_local(void) { return 0; }
static u32 cpu(void) { return host_cpu; }
static void leave_local(u64 saved) { (void)saved; }
#else
static u64 enter_local(void) {
    u64 saved;
    __asm__ volatile("mrs %0,daif\n msr daifset,#3" : "=r"(saved)::"memory");
    return saved;
}
static u32 cpu(void) {
    u64 n;
    __asm__ volatile("mrs %0,mpidr_el1" : "=r"(n));
    return n & 3;
}
static void leave_local(u64 saved) { __asm__ volatile("msr daif,%0" ::"r"(saved) : "memory"); }
#endif

/* One aligned publication for all readers. Each CPU owns a disjoint set
 * of generation tags, so simultaneous changes cannot reuse each other's
 * handshake. Repeated identical classifications preserve the burst. */
static void observe(u32 desc) {
    u64 saved = enter_local();
    if ((u32)LOAD(classified) != desc) {
        u32 core = cpu();
        u32 tag = ++generation[core] * CPUS + core;
        STORE(classified, ((u64)tag << 32) | desc);
    }
    leave_local(saved);
}
static u64 current_identity(void) {
    u64 id = LOAD(classified);
    return (u32)id ? id : 0;
}
static u32 classify(const u8 *s) {
    u32 h = ((u32(*)(const u8 *))next[CLASSIFY])(s);
    u8 cat = s[0x70], sub = s[0x71], b = 0;
    int valid = s[0x56] && !s[0x72];
    if (valid && cat != 0x7f && (sub == 3 || sub == 5)) {
        const u8 *ptr = *(const u8 *const *)(s + 0x68);
        if (ptr)
            b = ptr[17];
        else
            valid = 0;
    }
    u32 desc = cat | ((u32)sub << 8) | ((u32)b << 16) | (h << 24);
    observe(valid ? desc : 0);
    return h;
}
static int eligible(u64 id) {
    u8 cat = (u8)id, sub = (u8)(id >> 8), b = (u8)(id >> 16), h = (u8)(id >> 24);
    if (!id || !shooting() || AT(u8, CAT) != cat || AT(u8, SUB) != sub)
        return 0;
    if (cat == 0x7f)
        return h == 0x0a;
    return cat == 1 && h == 0x0c && (sub == 3 || sub == 5) && !(b & 8) && AT(u8, B17) == b;
}
static void mailbox(u32 site) {
    u32 cfg = LOAD(config);
    if (!(cfg & (FAST | SYNC_BURST))) {
        u64 id = boost_mode(cfg) ? current_identity() : 0;
        ((void_fn)next[site])();
        if (boost_mode(cfg))
            STORE(handshake, id == current_identity() && eligible(id) ? id : 0);
        return;
    }
    u64 id = current_identity();
    u32 old = AT(u8, MAILBOX), sd = AT(u32, SYNC_DONE);
    int ready = eligible(id);
    int synced = (u8)id == 0x7fu || sd == 2u;
    /* A fresh first-shot handshake is mandatory. Running the stock prefix
     * on a reused handshake would clear SYNC_DONE for the next shot. */
    int skip = (cfg & SYNC_BURST) && old == 2 && ready && synced &&
               LOAD(handshake) == id && LOAD(continuation) == id &&
               (api->get_gpio_keys() & LMOD_KEY_FULL_SHUTTER);
    if (!skip) {
        if (site != MAIL1) {
            AT(u8, 0x1172B4390ULL) |= 4;
            FUNCTION(void_fn, 0x11D34F6D0ULL)();
        }
        AT(u8, MAILBOX) = 1;
        STORE(handshake, ready ? id : 0);
    }
    AT(u8, NOTIFY) = 1;
}
static void mail1(void) { mailbox(MAIL1); }
static void mail2(void) { mailbox(MAIL2); }
static void mail3(void) { mailbox(MAIL3); }
/* A single-pin descriptor can also appear on the emulator with an empty
 * shoe. Require a request for this generation and a subsequent ready state. */
static int handshake_ready(u64 id) {
    return id && LOAD(handshake) == id && AT(u8, MAILBOX) == 2;
}
static u32 step(u32 site) {
    u32 stock = ((read_fn)next[site])();
    u32 cfg = LOAD(config);
    if (!(cfg & (FAST | SYNC_BURST)))
        return stock;
    u64 id = current_identity();
    int held = (api->get_gpio_keys() & LMOD_KEY_FULL_SHUTTER) != 0;
    int ok = eligible(id) && held && (stock & 255);
    int cont = ok && LOAD(continuation) == id;
    int fast = (cfg & FAST) && cont && AT(u8, DEC) && !AT(u32, REQUEST) &&
               !AT(u32, STAGE) && handshake_ready(id);
    STORE(continuation, ok ? id : 0);
    if (!fast)
        return stock;
    /* Idle handshake only. The active stock handshake uses a separate
     * context-taking setup at 0x11CDF9E64 and remains on its original path.
     * exp_sync's mode-2 arm overwrites x0 before its first use. */
    FUNCTION(void_fn, 0x11D34E750ULL)();
    FUNCTION(void (*)(void *, u32), 0x11CD26A90ULL)(0, 2);
    FUNCTION(void_fn, 0x11D363050ULL)();
    return 0;
}
static u32 step1(void) { return step(STEP1); }
static u32 step3(void) { return step(STEP3); }
static void release(u32 site) {
    STORE(continuation, 0);
    ((void_fn)next[site])();
}
static void rel_fast(void) { release(REL_FAST); }
static void rel_slow(void) { release(REL_SLOW); }
static u32 state8(void) {
    u32 result = ((read_fn)next[STATE8])();
    u64 id = current_identity();
    int clear = (LOAD(config) & FAST) && !(result & 255) && eligible(id) &&
                handshake_ready(id) && AT(u32, 0x10FA5DF18ULL) == 8 && AT(u8, EXIT_FLAG) != 0;
    if (clear)
        AT(u8, EXIT_FLAG) = 0;
    return result;
}

#define DISPLAY_POLICY 0x10F88884AULL
#define HIGH_BLOCK 0x115D299CCULL
#define OUTER_STATE 0x10FA5DF18ULL
#define INHIBIT12 (OUTER_STATE + 0x20)
#define HIGH_EXCEPTION_CTL (0x1172B65E0ULL + 0xcd3)

static u32 raw_key(void) {
    u32 key = ((read_fn)next[RAW_KEY])();
    u32 g = api->get_gpio_keys();
    if (LOAD(continuation) && (!(g & LMOD_KEY_FULL_SHUTTER) || !shooting()))
        STORE(continuation, 0);
    return key;
}
/* The firmware still owns policy, capability and the final raw comparison. */
static u32 boost_key(u32 key, u32 keys) {
    u32 mode = boost_mode(LOAD(config));
    if (!mode || !LOAD(active) || !(keys & (LMOD_KEY_HALF_SHUTTER | LMOD_KEY_FULL_SHUTTER)) ||
        (keys & LMOD_KEY_PLAYBACK) || AT(u8, B98))
        return key;
    /* S1 must qualify in standby, before the shooting veto can close.
     * Match the physical selector at 0x11D2578D4, including route zero. */
    u8 route = AT(u8, DISPLAY_ROUTE);
    if ((route != 2 && key == 0) || (mode == BOOST_BOTH && route == 2 && key == 1)) {
        u64 id = current_identity();
        if (eligible(id) && ((u8)id != 0x7f || handshake_ready(id)))
            return LV_HIGH;
    }
    return key;
}
static u32 lv_input(void) {
    u32 key = ((read_fn)next[LV_INPUT])();
    if (!boost_mode(LOAD(config)))
        return key;
    return boost_key(key, api->get_gpio_keys());
}

#define RESET_OUTPUT 0x116E5A458ULL
#define CURRENT_DESC 0x116E5A4A0ULL
#define AVIO_FORMAT 0x10FA48988ULL
#define AVIO_ALTERNATE 0x115CF5E58ULL
static u32 current_key(void) {
    const volatile u32 *desc = (const volatile u32 *)AT(u64, CURRENT_DESC);
    return desc ? desc[2] : 255;
}
/* Only a stable, internal LCD format. Never change AVIO state, a transition
 * snapshot, an external output or a competing descriptor (including 18). */
static int lcd_request(u32 key, u32 keys) {
    return (key == 0 || key == 1 || key == LV_HIGH) &&
           AT(u8, DISPLAY_ROUTE) == 1 && (AT(u16, DISPLAY_POLICY) >> 12) == 2 &&
           !AT(u32, AVIO_ALTERNATE) && !AT(u32, AVIO_FORMAT) &&
           !AT(u32, AVIO_FORMAT + 12) && !AT(u32, AVIO_FORMAT + 24) &&
           AT(u32, OUTER_STATE) != 4 && boost_key(0, keys) == LV_HIGH;
}
static int lcd_burst(u32 key, u32 keys) {
    /* Only the phase pairs in the verified LCD burst. No global veto writes. */
    u32 phase = AT(u32, INNER_PHASE), outer = AT(u32, OUTER_STATE);
    return ((phase == 0x1001 && (outer == 3 || outer == 8)) ||
            (phase == 0x2003 && outer == 9) || (phase == 0x2004 && outer == 3)) &&
           AT(u8, HIGH_BLOCK) == 1 && AT(u8, HIGH_EXCEPTION_CTL) &&
           AT(u8, INHIBIT12) == 1 && lcd_request(key, keys);
}
/* At CB8 the callee takes no arguments. Capture the caller's live registers
 * before a C prologue. The stock caller still combines and tests W19/W20. */
__attribute__((used, noinline)) static u32 sample_veto(u32 exception, u32 allowed, u32 input) {
    u32 veto = ((read_fn)next[HIGH_VETO])();
    if (input != LV_HIGH || !boost_mode(LOAD(config)))
        return veto;
    u32 keys = api->get_gpio_keys(), key = current_key();
    int blocked = (veto & 255) == 1 && !(exception & 1);
    int lift = blocked && allowed && lcd_burst(key, keys);
    return lift ? 0 : veto;
}
#ifdef __aarch64__
__attribute__((naked)) static u32 high_veto(void) {
    __asm__ volatile("mov w0, w19\nmov w1, w20\nmov w2, w21\n"
#ifdef __APPLE__
                     "b _sample_veto"
#else
                     "b sample_veto"
#endif
    );
}
#else
#define high_veto sample_veto
#endif
/* Scope the 60 -> 120 class substitution to this BL in high(). The other
 * AVIO callers, including the timing calculation at 0x11D2533AC, see stock. */
static u32 high_rate(u32 output) {
    u32 rate = ((u32 (*)(u32))next[HIGH_RATE])(output);
    if (!boost_mode(LOAD(config)))
        return rate;
    u32 keys = api->get_gpio_keys();
    int lift = !output && rate == 6 && lcd_request(current_key(), keys);
    return lift ? 10 : rate;
}
/* Forced-high policy and native EVF high can both request 17 without Line 2. */
static u32 validate_high(void) {
    u32 policy = AT(u16, DISPLAY_POLICY) >> 12;
    if (policy == 1)
        return LV_HIGH;
    u32 raw = FUNCTION(read_fn, 0x11D2578C0ULL)();
    return raw == LV_HIGH || policy != 2 ? raw : boost_key(raw, api->get_gpio_keys());
}
typedef u32 (*queue_fn)(u32, u32);
/* Only a true high() reaches this BL. A nonzero result skips the setter. */
static u32 high_inhibit(u32 k) {
    u32 result = ((u32 (*)(u32))next[HIGH_INHIBIT])(k);
    /* Inhibit only skips the periodic edge. Leave a pending request
     * alone. The stock worker owns 1 -> 2, even during a burst. */
    if (k == 12 && result == 1 && boost_mode(LOAD(config))) {
        if (!AT(u32, Q17) && lcd_burst(current_key(), api->get_gpio_keys()))
            return 0;
        /* A release inside the inhibit call must not strand a stale LCD
         * request. Let the normal late validator issue the disabling edge. */
        if (AT(u32, Q17) && AT(u8, DISPLAY_ROUTE) == 1 && validate_high() != LV_HIGH)
            return 0;
    }
    return result;
}
static u32 write_request(u32 site, u32 key, u32 enable) {
    if (key == LV_HIGH && enable && validate_high() != LV_HIGH)
        enable = 0;
    return ((queue_fn)next[site])(key, enable);
}
static u32 queue_edge(u32 k, u32 en) { return write_request(QUEUE_EDGE, k, en); }
static u32 queue_refresh(u32 k, u32 en) { return write_request(QUEUE_REFRESH, k, en); }
static u32 queue_worker(u32 k, u32 en) { return write_request(QUEUE_WORKER, k, en); }

/* Zero means no pin; otherwise key + 1. A reset saves/restores its own
 * core's prior pin. Resolve the potentially blocking sentinel predicates
 * before masking IRQs. On the explicit-key path the only extra masked work
 * around the stock IRQ section is lookup, pointer/flag stores and a RET. */
static u32 reset_pin[CPUS], frame_pin[CPUS];
typedef u32 (*reset_fn)(u32);
static u32 reset_mode(u32 key) {
    int enabled = boost_mode(LOAD(config)) && LOAD(active) &&
                  (AT(u16, DISPLAY_POLICY) >> 12) == 2;
    if (key == 0x16 && enabled)
        key = FUNCTION(read_fn, 0x11D257830ULL)();
    if (key == LV_HIGH && validate_high() != LV_HIGH) {
        /* Refresh skips its setter when Q[17] is already pending. A
         * revocation after c2() must also retire that old request. */
        if (AT(u32, Q17))
            ((queue_fn)next[QUEUE_EDGE])(LV_HIGH, 0);
        /* The stock low latch/policy can disagree with the physical route. */
        key = FUNCTION(read_fn, 0x11D26A2D0ULL)() & 0xffu;
        enabled = 1;
    }
    if (!enabled || (key > 1 && key != LV_HIGH))
        return ((reset_fn)next[RESET_MODE])(key);
    u32 token = FUNCTION(read_fn, 0x11CA3698CULL)();
    u32 core = cpu(), previous = reset_pin[core];
    reset_pin[core] = key + 1;
    u32 result = ((reset_fn)next[RESET_MODE])(key);
    reset_pin[core] = previous;
    FUNCTION(void (*)(u32), 0x11CA365DCULL)(token);
    return result;
}
/* X0 still holds the builder destination when it calls the no-arg selector. */
static u32 reset_sample(void *destination) {
    if (destination == (void *)&AT(u8, RESET_OUTPUT)) {
        u32 pin = reset_pin[cpu()];
        if (pin)
            return pin - 1;
    }
    return ((read_fn)next[RESET_SAMPLE])();
}
/* Both BLs run consecutively under the stock local IRQ lock. Publish after
 * the first field helper returns. No intervening call before frame_key. */
static void frame_fields(u32 key, void *out) {
    u32 mode = boost_mode(LOAD(config));
    ((void (*)(u32, void *))next[FRAME_FIELDS])(key, out);
    frame_pin[cpu()] = mode && (key <= 1 || key == LV_HIGH) ? key + 1 : 0;
}
static u32 frame_key(void) {
    u32 core = cpu(), pin = frame_pin[core];
    frame_pin[core] = 0;
    return pin ? pin - 1 : ((read_fn)next[FRAME_KEY])();
}

/* Round 5: the existing P4 site runs once per mechanical shot. Only P4
 * samples the 24 MHz counter. Publish both intervals together for OpenVG. */
#ifdef FLASH_HOST
static u64 counter(void);
#else
static u64 counter(void) {
    u64 ticks;
    __asm__ volatile("isb\n mrs %0, cntvct_el0" : "=r"(ticks)::"memory");
    return ticks;
}
#endif
static u64 burst_start, last_shot, hud_intervals;
static u32 intervals;
static void reset_speed(void) {
    STORE(last_shot, 0);
    STORE(burst_start, 0);
    STORE(intervals, 0);
    STORE(hud_intervals, 0);
}
static void track_shot_speed(void) {
    u64 saved = enter_local();
    u64 now = counter(), prev = LOAD(last_shot);
    if (!prev || now <= prev || now - prev > 1200000ULL * 24) {
        STORE(burst_start, now);
        STORE(intervals, 0);
        STORE(hud_intervals, 0);
    } else {
        u32 count = LOAD(intervals) + 1;
        u32 last_us = (now - prev) / 24;
        u32 avg_us = (now - LOAD(burst_start)) / 24 / count;
        if (last_us < 1000)
            last_us = 1000;
        if (avg_us < 1000)
            avg_us = 1000;
        STORE(intervals, count);
        STORE(hud_intervals, ((u64)avg_us << 32) | last_us);
    }
    STORE(last_shot, now);
    leave_local(saved);
}

/* Replay the verified CSEL with its original NZCV. Only its false operand
 * changes. Both MOVs stay stock. A single configuration load selects the
 * threshold for this invocation even if the OSD changes it concurrently. */
static __attribute__((used, noinline)) u32 p4_operand(u32 natural, u32 clamped) {
    u32 cfg = LOAD(config);
    if (cfg & HUD_ON)
        track_shot_speed();
    if (!(cfg & FLOOR_14) || !clamped || !eligible(current_identity()))
        return 17000;
    return natural > 14000 ? natural : 14000;
}
static void *p4_replay __attribute__((used));
#ifndef FLASH_HOST
__attribute__((naked)) static void p4_selector(void) {
    __asm__ volatile("stp x29,x30,[sp,#-32]!\n mrs x16,nzcv\n str x16,[sp,#16]\n"
                     "mov w0,w19\n cset w1,ls\n bl p4_operand\n"
                     "ldr x16,[sp,#16]\n msr nzcv,x16\n ldp x29,x30,[sp],#32\n"
                     "adrp x16,p4_replay\n ldr x16,[x16,:lo12:p4_replay]\n br x16");
}
#else
static void p4_selector(void) {}
#endif

struct label {
    const u16 *en, *cn;
};
struct row {
    struct label name, badge, description, meta;
};
#define LABEL(en, cn) {u##en, u##cn}
enum { PRESET, CURTAIN, FASTLANE, SYNC, BOOST, BURST_HUD };
static const struct row rows[] = {
    {LABEL("Flash Fast", "闪光灯提速"), LABEL("MODE", "预设"),
     LABEL("SAFE selects 14 ms, FastLane and burst sync.", "SAFE 启用 14 ms、连拍快通道和同步复用。"),
     LABEL("Display boost and Burst HUD are independent.", "取景升频和连拍帧率显示单独设置。")},
    {LABEL("Curtain Floor", "帘幕下限"), LABEL("P4", "帘幕"),
     LABEL("Minimum curtain time for a manual flash.", "已识别手动闪光灯的最短帘幕时间。"),
     LABEL("Applies to single and burst shots.", "适用于单拍与连拍。")},
    {LABEL("FastLane", "连拍快通道"), LABEL("BURST", "连拍"),
     LABEL("Speed up follow-up shots when ready.", "闪光灯就绪时加速连拍续张。"),
     LABEL("Keep the first handshake.", "首张保留原厂握手。")},
    {LABEL("S1-A Sync", "S1-A 同步复用"), LABEL("SYNC", "同步"),
     LABEL("Reuse a ready manual flash handshake.", "复用已就绪的手动闪光灯握手。"),
     LABEL("Burst only, while fully pressed.", "仅在持续全按快门连拍时生效。")},
    {LABEL("Display Refresh Boost", "取景升频"), LABEL("LV", "取景"),
     LABEL("Request 120 Hz on half or full press with manual flash.", "匹配手动闪光灯且半按或全按时请求 120 Hz。"),
     LABEL("Release to restore stock timing.", "松开快门恢复原厂时序。")},
    {LABEL("Burst HUD", "连拍帧率显示"), LABEL("FPS", "帧率"),
     LABEL("Show average burst fps and the last shot interval.", "在取景画面显示平均连拍帧率和最近两张的间隔。"),
     LABEL("Updates from the second mechanical shot.", "机械快门连拍第 2 张起更新。")},
};
static const u16 *tr(struct label t) { return zh() ? t.cn : t.en; }
static const u16 *preset(u32 cfg) {
    cfg &= SAFE;
    if (!cfg)
        return u"STOCK";
    if (cfg == SAFE)
        return u"SAFE";
    return zh() ? u"自定义" : u"CUSTOM";
}
static u32 row_count(void) { return COUNT(rows); }
static u32 active_count(void) {
    u32 c = LOAD(config);
    return !!(c & FLOOR_14) + !!(c & FAST) + !!(c & SYNC_BURST) + !!boost_mode(c) + !!(c & HUD_ON);
}
static u32 append(u16 *out, u32 cap, u32 n, const u16 *s) {
    if (!cap)
        return 0;
    while (*s && n + 1 < cap)
        out[n++] = *s++;
    out[n] = 0;
    return n;
}
static u32 append_number(u16 *out, u32 cap, u32 n, u32 value) {
    u16 digits[11] = {0};
    u32 i = COUNT(digits) - 1;
    do {
        digits[--i] = '0' + value % 10;
        value /= 10;
    } while (value);
    return append(out, cap, n, digits + i);
}
static int hud(u16 *out, u32 cap, u32 *dot, u32 *color) {
    if (!(LOAD(config) & HUD_ON) || !out || !cap)
        return 0;
    if (dot)
        *dot = S5M2_HUD_DOT(0xfe); /* Core opt-in LiveView HUD marker (alpha FE). */
    if (color)
        *color = S5M2_HUD_TEXT;
    u64 sample = LOAD(hud_intervals);
    u32 avg = sample >> 32, last = (u32)sample;
    if (!avg || !last)
        return (int)append(out, cap, 0, zh() ? u"连拍 --.- 张/秒" : u"BURST --.- fps");
    u32 x10 = (10000000u + avg / 2) / avg;
    u32 n = append_number(out, cap, 0, x10 / 10);
    n = append(out, cap, n, u".");
    n = append_number(out, cap, n, x10 % 10);
    n = append(out, cap, n, zh() ? u" 张/秒 | " : u" fps | ");
    n = append_number(out, cap, n, (last + 500) / 1000);
    return (int)append(out, cap, n, u"ms");
}
static const struct s5m2_osd_hud_desc overlay = {hud};
static u32 pill_text(u16 *out, u32 cap) {
    u32 cfg = LOAD(config);
    u32 n = append(out, cap, 0, u"FLSH ");
    n = append(out, cap, n, preset(cfg));
    if (boost_mode(cfg))
        n = append(out, cap, n, boost_mode(cfg) == BOOST_LCD ? u" | LCD" : u" | LCD+EVF");
    return n;
}
static void pill(u16 *out, u32 cap, u32 *color) {
    if (color)
        *color = S5M2_HUD_TEXT;
    (void)pill_text(out, cap);
}

struct flash_choices {
    u32 mask, count;
    u32 values[3];
    const u16 *en[3], *cn[3];
};
static const struct flash_choices choices[] = {
    [PRESET] = {SAFE, 2, {0, SAFE}, {u"STOCK", u"SAFE"}, {u"原厂", u"SAFE"}},
    [CURTAIN] = {FLOOR_14, 2, {0, FLOOR_14}, {u"17 ms", u"14 ms"}, {u"17 ms", u"14 ms"}},
    [FASTLANE] = {FAST, 2, {0, FAST}, {u"OFF", u"ON"}, {u"关", u"开"}},
    [SYNC] = {SYNC_BURST, 2, {0, SYNC_BURST}, {u"OFF", u"Burst"}, {u"关", u"连拍"}},
    [BOOST] = {BOOST_MASK, 3, {0, BOOST_LCD << BOOST_SHIFT, BOOST_BOTH << BOOST_SHIFT},
               {u"OFF", u"LCD -> 120", u"LCD+EVF -> 120"}, {u"关", u"屏升120", u"屏+EVF升120"}},
    [BURST_HUD] = {HUD_ON, 2, {0, HUD_ON}, {u"OFF", u"ON"}, {u"关", u"开"}},
};
_Static_assert(COUNT(rows) == COUNT(choices), "Each menu row needs choices");

static u32 selection(const struct flash_choices *ch, u32 cfg) {
    for (u32 i = 0; i < ch->count; ++i)
        if (ch->values[i] == (cfg & ch->mask))
            return i;
    return ch->count; /* Custom timing combination. */
}
static int get_item(u32 i, struct s5m2_osd_item_view *v) {
    if (!v || i >= COUNT(rows))
        return -1;
    const struct row *r = &rows[i];
    u32 c = LOAD(config);
    v->name_u16 = tr(r->name);
    v->badge_u16 = tr(r->badge);
    v->desc_u16 = tr(r->description);
    v->meta_u16 = tr(r->meta);
    v->badge_color = S5M2_OSD_BADGE_CYAN;
    const struct flash_choices *ch = &choices[i];
    const u16 *const *labels = zh() ? ch->cn : ch->en;
    if (api->api_ver >= 10) {
        static const u16 *const refresh[][3] = {
            {u"Off", u"LCD 120 Hz", u"LCD + EVF 120 Hz"},
            {u"关闭", u"LCD 120 Hz", u"LCD + EVF 120 Hz"}
        };
        if (i == PRESET) v->name_u16 = zh() ? u"提速预设" : u"Speed preset";
        if (i == SYNC) v->name_u16 = zh() ? u"同步复用" : u"Sync reuse";
        if (i == BOOST) labels = refresh[!!zh()];
    }
    u32 n = selection(ch, c);
    int toggle = i == FASTLANE || i == BURST_HUD;
    v->val_kind = toggle ? S5M2_OSD_VAL_TOGGLE : S5M2_OSD_VAL_PRESET;
    v->val_u16 = n < ch->count ? labels[n] : preset(c);
    v->is_on = n != 0;
    v->is_warn = 0;
    if (api->api_ver >= 9 && !toggle) {
        v->options = labels;
        v->current_option = n;
        v->option_count = ch->count;
    }
    return 0;
}
static int action(u32 i, u32 kind) {
    if (!LOAD(active) || i >= COUNT(rows))
        return -1;
    u32 old = LOAD(config), c;
    if (kind == S5M2_OSD_ACT_RESET_PAGE) {
        c = old & HUD_ON;
    } else if (kind == S5M2_OSD_ACT_RESET) {
        c = 0;
    } else {
        if (kind == S5M2_OSD_ACT_QUICK)
            i = PRESET;
        const struct flash_choices *ch = &choices[i];
        u32 n;
        if (kind >= S5M2_OSD_ACT_SELECT) {
            n = kind - S5M2_OSD_ACT_SELECT;
            if (n >= ch->count)
                return -1;
        } else if (kind == S5M2_OSD_ACT_TOGGLE || kind == S5M2_OSD_ACT_QUICK) {
            n = selection(ch, old) + 1;
            if (n >= ch->count)
                n = 0;
        } else {
            return -1;
        }
        c = (old & ~ch->mask) | ch->values[n];
    }
    if (old == c)
        return 0;
    /* The Core does not rebind s_current_name in an OSD callback. */
    int rc = api->kv_set_u32_ns(KV_NS, "config", c);
    if (!rc)
        rc = api->kv_flush();
    if (rc) {
        (void)api->kv_set_u32_ns(KV_NS, "config", old);
        api->osd_report_error(tr(rows[i].name), 0, c, old, rc);
        return rc;
    }
    if ((old ^ c) & (SAFE | BOOST_MASK)) {
        STORE(continuation, 0);
        STORE(handshake, 0);
    }
    if ((old ^ c) & HUD_ON)
        reset_speed();
    STORE(config, c);
    return 0;
}
static struct s5m2_osd_page_desc page = {0, 0, row_count, get_item, action, active_count, pill};
static void clear_ram(void *ptr, u32 length) {
    volatile u8 *p = ptr;
    while (length--)
        *p++ = 0;
}
static void on_deinit(u32 reason) {
    (void)reason;
    STORE(active, 0);
    STORE(config, 0);
    while (installed)
        api->hook_remove(handles[--installed]);
    reset_speed();
    STORE(classified, 0);
    clear_ram(generation, sizeof(generation));
    STORE(handshake, 0);
    STORE(continuation, 0);
    clear_ram(reset_pin, sizeof(reset_pin));
    clear_ram(frame_pin, sizeof(frame_pin));
    clear_ram(next, sizeof(next));
    clear_ram(handles, sizeof(handles));
    p4_replay = 0;
    page.tab_title = page.tab_sub = 0;
    api = 0;
}
static void *const handlers[SITE_COUNT] = {
    [CLASSIFY] = classify, [MAIL1] = mail1, [MAIL2] = mail2, [MAIL3] = mail3,
    [STEP1] = step1, [STEP3] = step3, [REL_FAST] = rel_fast, [REL_SLOW] = rel_slow,
    [STATE8] = state8,
    [LV_INPUT] = lv_input, [QUEUE_EDGE] = queue_edge, [QUEUE_REFRESH] = queue_refresh,
    [QUEUE_WORKER] = queue_worker, [RESET_SAMPLE] = reset_sample, [FRAME_FIELDS] = frame_fields,
    [HIGH_VETO] = high_veto, [HIGH_RATE] = high_rate,
    [HIGH_INHIBIT] = high_inhibit, [FRAME_KEY] = frame_key, [RAW_KEY] = raw_key, [RESET_MODE] = reset_mode, [P4] = p4_selector,
};
static const struct s5m2_osd_row_style speed_styles[] = {
    [PRESET]   = {S5M2_ICON_FLASH, S5M2_OSD_AUTO},
    [CURTAIN]  = {S5M2_ICON_TIMER, S5M2_OSD_SEGMENTS},
    [FASTLANE] = {S5M2_ICON_SPEED, S5M2_OSD_AUTO},
    [SYNC]     = {S5M2_ICON_LINK, S5M2_OSD_SEGMENTS},
    [BOOST]    = {S5M2_ICON_DISPLAY, S5M2_OSD_AUTO}
};
static const struct s5m2_osd_reset speed_reset = {
    .prompt = {u"Reset Flash Fast?",u"重置闪光提速？"},
    .detail = {u"Also turn off refresh boost",u"取景升频也将关闭"}
};
static const struct s5m2_osd_mount flash_menu[] = {
    {.category=S5M2_OSD_SHOOT, .order=100, .kind=S5M2_OSD_SUBPAGE,
     .first=PRESET, .count=BOOST-PRESET+1, .icon=S5M2_ICON_FLASH,
     .title={u"Flash Fast",u"闪光提速"}, .summary=S5M2_OSD_SUMMARY_VALUE,
     .styles=speed_styles, .style_count=COUNT(speed_styles), .reset=&speed_reset},
    {.category=S5M2_OSD_DISPLAY, .order=100, .first=BURST_HUD, .count=1,
     .icon=S5M2_ICON_BURST, .note={u"Average fps and last shot interval",u"平均帧率与最近两张的间隔"}}
};

int mod_main(const struct s5m2_core_api *core) {
    if (!core || core->magic != S5M2_CORE_API_MAGIC || core->api_ver < 8 ||
        core->fw_ver != LMOD_TARGET_FW ||
        !core->verify_fingerprints || !core->hook_bl || !core->hook_inline || !core->hook_remove ||
        !core->register_deinit || !core->osd_register_page || !core->osd_register_hud ||
        !core->osd_report_error || !core->kv_get_u32 || !core->kv_set_u32_ns || !core->kv_flush ||
        !core->get_gpio_keys)
        return -1;
    api = core;
    int rc = api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, sites, COUNT(sites));
    if (rc) {
        if (rc <= -100 && rc > -(int)(100 + COUNT(sites))) {
            u32 i = (u32)(-100 - rc);
            api->osd_report_error(u"Flash Fast", sites[i].va, sites[i].expected_insn,
                                  AT(u32, sites[i].va), rc);
        } else {
            api->osd_report_error(u"Flash Fast", 0, 0, 0, rc);
        }
        if (LOAD(active))
            on_deinit(S5M2_DEINIT_UNLOAD);
        return rc;
    }
    page.tab_title = zh() ? u"闪光灯提速" : u"Flash Fast";
    page.tab_sub = zh() ? u"单拍与连拍时序" : u"Single and burst timing";
    /* A resident re-entry re-registers its page and deinit. Never attach a
     * second node to an already-owned site. */
    if (!LOAD(active)) {
        for (u32 i = 0; i < SITE_COUNT; i++) {
            if (AT(u32, sites[i].va) != sites[i].expected_insn) {
                rc = S5M2_HOOK_ERR_UNSAFE;
                api->osd_report_error(page.tab_title, sites[i].va, sites[i].expected_insn,
                                      AT(u32, sites[i].va), rc);
                goto fail;
            }
        }
        for (u32 i = 0; i < SITE_COUNT; i++) {
            void **out = i == P4 ? &p4_replay : &next[i];
            int bl = (sites[i].expected_insn >> 26) == 0x25; /* BL imm26 */
            rc = (bl ? api->hook_bl : api->hook_inline)(sites[i].va, handlers[i],
                                                        &handles[i], out);
            if (rc) {
                api->osd_report_error(page.tab_title, sites[i].va, sites[i].expected_insn,
                                      AT(u32, sites[i].va), rc);
                goto fail;
            }
            installed++;
        }
    }
    rc = api->register_deinit(on_deinit);
    if (!rc)
        rc = api->osd_register_page(&page);
    if (!rc && api->api_ver >= 11 && api->osd_mount)
        rc = api->osd_mount(flash_menu, COUNT(flash_menu));
    if (!rc)
        rc = api->osd_register_hud(&overlay);
    if (rc)
        goto fail;
    if (!LOAD(active)) {
        u32 c = 0;
        /* Preserve valid choices from older cards, ignoring unused bits.
         * Retired timing values fall back to the stock setting for that row. */
        if (api->kv_get_u32("config", &c) || (c & ~0xfffu) || boost_mode(c) > BOOST_BOTH ||
            (c & 3u) == 3u || ((c >> 3) & 3u) == 3u)
            c = 0;
        STORE(config, c & (SAFE | BOOST_MASK | HUD_ON));
        STORE(active, 1);
    }
    return 0;
fail:
    on_deinit(0);
    return rc;
}
