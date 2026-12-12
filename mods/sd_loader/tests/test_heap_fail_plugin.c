/* mods/sd_loader/test_heap_fail_plugin.c -- P3.1 negative rollback L3 plugin.
 *
 * Deployed to Slot 7 (0x102A80000) for failure auto-reclamation verification.
 * Allocates 2 MiB from the managed SMU heap and intentionally returns -77 so
 * Core must reclaim the allocation and release the empty 16 MiB slab back to SMU.
 */
#include "../core_api.h"

int mod_main(const struct s5m2_core_api *api)
{
    volatile u32 *p;
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 3u || !api->heap_alloc)
        return -1;

    p = (volatile u32 *)api->heap_alloc(2ULL * 1024ULL * 1024ULL, S5M2_HEAP_ZERO);
    if (!p)
        return -2;
    p[0] = 0xDEADBEEFu;
    if (api->clean_dcache)
        api->clean_dcache((const void *)p, 64u);
    if (api->log_line)
        api->log_line("heapfl aborting");
    return -77;
}
