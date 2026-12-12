/* QEMU only. Build this fixture as SHTQUERY and SHTCHECK and list them
 * on either side of SHUTTER. The first registers a passthrough hook; the
 * second queries its downstream chain without initiating playback. */
#include "../core_api.h"

typedef u64 (*lookup_fn)(u32, u32, u64 *, u32 *);
static void *next_lookup;
static u32 handle;

static u64 passthrough(u32 id, u32 rate, u64 *address, u32 *size)
{
    return ((lookup_fn)next_lookup)(id, rate, address, size);
}

static int check_descriptors(int stock_only)
{
    /* The host supplies 4096 dual-mono frames, already a whole number of pages. */
    const volatile u64 (*table)[8] = (const volatile u64 (*)[8])0x10fa3de80ULL;
    for (u32 id = 0; id < 28; ++id) {
        for (u32 rate = 2; rate <= 3; ++rate) {
            u64 address = 0;
            u32 size = 0;
            passthrough(id, rate, &address, &size);
            if (!stock_only && id >= 14 && id <= 22) {
                if (address != 0x115cb8700ULL + (rate-2)*16384 ||
                    size != (rate-1)*16384) return -2;
            } else {
                u32 column = rate == 2 ? 1 : 3;
                if (!address || (address != table[id][column] && address != table[id][column+1]) ||
                    size != (u32)table[id][5]*(rate-1)) return -3;
            }
        }
    }

    return 0;
}

int mod_main(const struct s5m2_core_api *api)
{
    static const struct s5m2_insn_fp site = {0x11ce1ac20ULL, 0x940002b8, 0xffffffff};
    if (!api || api->api_ver < 8 || api->fw_ver != LMOD_TARGET_FW ||
        api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, &site, 1)) return -1;
    if (handle) return 0; /* first fixture on a repeat scan */
    int (*check)(int) = api->service_get("shutter.qa");
    if (check) {
        /* A separate marker specifies the expected outcome independently of the PCM. */
        u32 marker = 0, got = 0;
        int stock_only = !api->file_read("\\LUMIX\\STOCK.QA", &marker, 4, &got)
                         && got == 4 && marker == 0x4b4f5453; /* STOK */
        int rc = check(stock_only);
        if (!rc) api->log_line(stock_only ? "shutter stock 56/56" : "shutter query 56/56");
        return rc;
    }
    int rc = api->hook_bl(site.va, (void *)passthrough, &handle, &next_lookup);
    return rc ? rc : api->service_register("shutter.qa", (void *)check_descriptors);
}
