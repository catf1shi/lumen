/* Exact S5M2 V3.7 instruction words. Verify all sites before installing any. */
#define SITES(X) \
    X(fn_open, 0x11cbd6d94ULL, 0x940f335bu, hook_bl) \
    X(fn_set, 0x11cbd5ca0ULL, 0x940f3740u, hook_bl) \
    X(fn_list, 0x11cbd5974ULL, 0x940f380bu, hook_bl) \
    X(key_task, 0x11cfdba00ULL, 0xa9b253f3u, hook_inline) \
    X(import_file, 0x11d227e60ULL, 0xa9b453f3u, hook_inline) \
    X(reload_names, 0x11d079130ULL, 0xf81f0ffeu, hook_inline) \
    X(restore_names, 0x11d079170ULL, 0xd2921210u, hook_inline) \
    X(write_data, 0x11d228550ULL, 0xa9be53f3u, hook_inline) \
    X(restore_example, 0x11d228640ULL, 0xa9be53f3u, hook_inline) \
    X(rename_lut, 0x11cfa3b60ULL, 0xf81f0ffeu, hook_inline) \
    X(clear_lut, 0x11cfa3c40ULL, 0xa9be53f3u, hook_inline) \
    X(reorder, 0x11cfa3df0ULL, 0xd10e03ffu, hook_inline) \
    X(map_lut, 0x11cfa3bc0ULL, 0x92403c00u, hook_inline) \
    X(style_lut, 0x11cfa3c00ULL, 0x12001c21u, hook_inline) \
    X(save0, 0x11cfabf88ULL, 0x97ff863eu, hook_bl) \
    X(save1, 0x11d024218ULL, 0x97fda59au, hook_bl) \
    X(save2, 0x11d0259e4ULL, 0x97fd9fa7u, hook_bl) \
    X(save3, 0x11d026628ULL, 0x97fd9c96u, hook_bl) \
    X(names0, 0x11ccc6994ULL, 0x940b1c77u, hook_bl) \
    X(names1, 0x11ccc6a78ULL, 0x940b1c3eu, hook_bl) \
    X(names2, 0x11cd04d6cULL, 0x940a2381u, hook_bl) \
    X(names3, 0x11d075ee0ULL, 0x97fc5f24u, hook_bl) \
    X(names4, 0x11d0792b0ULL, 0x97fc5230u, hook_bl) \
    X(load, 0x11d224560ULL, 0x94000d3cu, hook_bl) \
    X(key, 0x11d2244d4ULL, 0x94000d4fu, hook_bl) \
    X(set_rt, 0x11cfa1770ULL, 0xa9be53f3u, hook_inline) \
    X(set_on, 0x11cfa1640ULL, 0xa9be53f3u, hook_inline) \
    X(get_rt, 0x11cfa1700ULL, 0xf81f0ffeu, hook_inline) \
    X(get_on, 0x11cfa15d0ULL, 0xf81f0ffeu, hook_inline) \
    X(set_id, 0x11cfa3100ULL, 0x12001c00u, hook_inline) \
    X(set_pair, 0x11cfa2e90ULL, 0x12001c00u, hook_inline) \
    X(set_density, 0x11cfa7850ULL, 0x12001c00u, hook_inline) \
    X(get_id, 0x11cfa3330ULL, 0x12001c00u, hook_inline) \
    X(get_pair, 0x11cfa2d70ULL, 0x12001c00u, hook_inline) \
    X(get_density, 0x11cfa7760ULL, 0x12001c00u, hook_inline) \

static int install_sites(void)
{
#define FP(name,va,word,kind) {va,word,0xffffffffu},
    static const struct s5m2_insn_fp fps[]={
        SITES(FP)
        {0x11cbd5d40ULL,0x150d605fu,0xffffffffu},
        {0x11cbd5b60ULL,0x150d605fu,0xffffffffu},
        {0x11d2a9bc0ULL,0xf81f0ffeu,0xffffffffu},
        {0x11d2a91c0ULL,0xf81f0ffeu,0xffffffffu},
        {0x11e8a1320ULL,176u,0xffffffffu},
        {0x11e8a1330ULL,180u,0xffffffffu},
        {0x11d225d90ULL,0xa9bd53f3u,0xffffffffu},
        {0x11d225dc8ULL,0x72a00060u,0xffffffffu},
        {0x11cfa6b30ULL,0xa9bc53f3u,0xffffffffu},
        {0x11d008240ULL,0x90000000u,0xffffffffu},
        {0x11cf342c0ULL,0xd10843ffu,0xffffffffu},
        {0x11cbd5290ULL,0x7100a67fu,0xffffffffu},
        {0x11cbd52c8ULL,0x1609e0a4u,0xffffffffu},
        {0x11cfa6e38ULL,0x15d9055cu,0xffffffffu},
        {0x11cfa6e30ULL,0x1608cbe0u,0xffffffffu},
        {0x11cf8db20ULL,0x15d71d01u,0xffffffffu},
        {0x11cf8d8e0ULL,0x160b08b0u,0xffffffffu},
        {0x11cf8d8e8ULL,0x15d71d02u,0xffffffffu},
        {0x11cf8da80ULL,0x15d71d02u,0xffffffffu},
        {0x11cf8db40ULL,0x15d71d02u,0xffffffffu},
        {0x11cf8da28ULL,0x12197800u,0xffffffffu},
    };
#undef FP
    int rc=api->verify_fingerprints(S5M2_COMP_06_COMPRESS_PR,fps,LENGTH(fps));
    u32 handle;
#define INSTALL(name,va,word,kind) if(!rc) rc=api->kind(va,(void*)name,&handle,&next_##name);
    SITES(INSTALL)
#undef INSTALL
    return rc;
}
#undef SITES
