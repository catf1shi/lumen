/* mods/sd_loader/fail_mod.c -- negative-test .LMOD module.
 *
 * Uses the host API's guarded write helper once (expects to succeed), then returns -1
 * so the loader has to roll the write back.  Observed in QEMU:
 *   sentinel[0] = 'LMOD', sentinel[1] = 0xDEADBEEF, sentinel[3] = 'FAIL'
 *   sentinel[4] = 0 (patch_u32 succeeded), sentinel[5] = 0x12345678 before rollback
 *   sentinel[7] = -1 (eep RAM copy guard rejected write)
 *   scratch+0x100 is back to 0 afterwards, state last_rc == 7, rollback_used == 0,
 *   and (state.flags & 0xff) == 1
 */
#include "../lmod_api.h"

int mod_main(const struct lmod_api *api)
{
    volatile u32 *s = (volatile u32 *)LMOD_SENTINEL_VA;
    volatile u32 *tgt = (volatile u32 *)(api->scratch_va + 0x100u);
    int rc;

    s[0] = 0x4C4D4F44u;   /* 'LMOD' */
    s[1] = 0xDEADBEEFu;
    s[2] = api->api_ver;
    s[3] = 0x4641494Cu;   /* 'FAIL' */

    *tgt = 0u;
    rc = api->patch_u32(api->scratch_va + 0x100u, 0u, 0x12345678u);
    s[4] = (u32)rc;
    s[5] = *tgt;
    s[6] = (api->rollback_all != 0) ? 1u : 0u;
    s[7] = (u32)api->patch_u32(0x10F810000ULL, 0u, 0x12345678u);
    return -1;
}
