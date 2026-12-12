/* mods/sd_loader/hello_mod_v2.c -- same as hello_mod.c, different HELLO_TAG.
 *
 * Writes a small record into the loader's sentinel area, logs one line through the
 * host API, exercises the scratch buffer and returns 0.  Rebuild with a different
 * HELLO_TAG (see hello_mod_v2.c) to prove the payload really comes from the SD card.
 */
#include "../lmod_api.h"

#define HELLO_TAG 0x5E5F6061u

int mod_main(const struct lmod_api *api)
{
    volatile u32 *s = (volatile u32 *)LMOD_SENTINEL_VA;
    u32 i;

    s[0] = 0x4C4D4F44u;   /* 'LMOD' */
    s[1] = HELLO_TAG;
    s[2] = api->api_ver;
    s[3] = 0x48454C50u;   /* 'HELP' */
    s[4] = (api->file_write != 0)
               ? (u32)api->file_write("\\LUMIX\\LOADER.LOG", "HELLO2.LMOD OK\n", 15u)
               : 0xFFFFFFFFu;
    s[5] = (api->get_gpio_keys != 0) ? api->get_gpio_keys() : 0u;
    s[6] = 0u;
    s[7] = 0u;

    if (api->log_line != 0)
        api->log_line("HELLO.LMOD running");

    if (api->scratch_va != 0 && api->scratch_size >= 64u) {
        volatile u8 *p = (volatile u8 *)api->scratch_va;
        for (i = 0; i < 64u; i++)
            p[i] = (u8)i;
    }
    return 0;
}
