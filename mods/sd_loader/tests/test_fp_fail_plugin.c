/* mods/sd_loader/test_fp_fail_plugin.c -- P1.2 fail-closed fingerprint rejection plugin.
 *
 * Verifies 1 valid instruction and 1 intentionally mismatched instruction before
 * attempting any write. Must return non-zero with 0 patches and 0 hooks applied.
 */
#include "../core_api.h"

int mod_main(const struct s5m2_core_api *api)
{
    static const struct s5m2_insn_fp k_bad_fps[2] = {
        { 0x007DC970ULL, 0xA9BA53F3u, 0xFFFFFFFFu }, /* matches gpio_read_pin */
        { 0x00733230ULL, 0xDEADBEEFu, 0xFFFFFFFFu }, /* intentional mismatch */
    };

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 5u || !api->verify_fingerprints)
        return -1;

    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, k_bad_fps, 2u) != 0)
        return -78;

    return 0;
}
