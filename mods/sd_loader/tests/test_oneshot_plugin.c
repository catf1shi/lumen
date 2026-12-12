/* mods/sd_loader/test_oneshot_plugin.c -- P1.2 LMOD_FLAG_ONESHOT verification plugin.
 *
 * Built with --reloc --oneshot. Writes a 4-byte sentinel marker into an unused
 * 06_compress_pr erratum zero cave (06+0x19AC60 = VA 0x11CBD0C60, outside Core's
 * 32-cave table) using api->patch_zero_fill, registers NO deinit/hooks, and returns 0.
 * Core immediately zeroes and frees its Tier-2 code arena allocation while retaining
 * the rb[] entry so warm power-off cleanly reverts VA 0x11CBD0C60 back to 0.
 */
#include "../core_api.h"

#define ONESHOT_MARKER_VA   0x11CBD0C60ULL /* 06+0x19AC60 (unused erratum cave [5]) */
#define ONESHOT_MARKER_VAL  0x4F4E4553u    /* "SENO" */

int mod_main(const struct s5m2_core_api *api)
{
    static const struct s5m2_insn_fp k_fps[1] = {
        { 0x0019AC60ULL, 0x00000000u, 0xFFFFFFFFu },
    };
    u8 val[4];

    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 5u)
        return -1;
    if (!api->verify_fingerprints || !api->patch_zero_fill)
        return -2;
    if (api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR, k_fps, 1u) != 0)
        return -3;

    val[0] = (u8)(ONESHOT_MARKER_VAL & 0xFFu);
    val[1] = (u8)((ONESHOT_MARKER_VAL >> 8) & 0xFFu);
    val[2] = (u8)((ONESHOT_MARKER_VAL >> 16) & 0xFFu);
    val[3] = (u8)((ONESHOT_MARKER_VAL >> 24) & 0xFFu);
    if (api->patch_zero_fill(ONESHOT_MARKER_VA, val, 4u) != 0)
        return -4;

    if (api->log_line)
        api->log_line("onesh ok");
    return 0;
}
