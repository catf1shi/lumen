/* mods/sd_loader/s5m2_ui_render.h -- Pure-integer OpenVG + Native FDL Vector Renderer.
 *
 * Hooks eglSwapBuffers (0x11D537280) on the 960x960 AVIO LCD surface, preserves &
 * restores all OpenVG pipeline state, and renders either the P1.3 OSD control panel
 * or the subtle Viewfinder HUD using S5M2 V3.7's native DynaComware FDL engine
 * (full Chinese/CJK + Latin UTF-16LE vector glyphs from 26_osdover.bin).
 *
 * Freestanding AArch64 C (-mstrict-align, zero FP/SIMD/LSE, no libc).
 */
#ifndef S5M2_UI_RENDER_H
#define S5M2_UI_RENDER_H

#include "s5m2_ui_state.h"

/* Verified S5M2 V3.7 OpenVG & Native FDL function VAs (all INT/PTR ABI, zero FP regs) */
#define VA_FDL_CREATE_TEXT_PATH  0x11EE567A0ULL
#define VA_FDL_DRAW_TEXT_PATH    0x11EE56150ULL
#define VA_FDL_DRAW_TEXT_PATH_EX 0x11EE562A0ULL

#define VA_VG_SETI               0x11D5C45C0ULL
#define VA_VG_GETI               0x11D5C4BE0ULL
#define VA_VG_SETFV              0x11D5C4780ULL
#define VA_VG_GETFV              0x11D5C4D40ULL
#define VA_VG_CLEAR              0x11D5B22E0ULL
#define VA_VG_LOAD_MATRIX        0x11D5B4A10ULL
#define VA_VG_GET_MATRIX         0x11D5B4B20ULL
#define VA_VG_CLEAR_PATH         0x11D5B7AF0ULL
#define VA_VG_DESTROY_PATH       0x11D5B7C20ULL
#define VA_VG_APPEND_PATH_DATA   0x11D5B7EF0ULL
#define VA_VG_SET_COLOR          0x11D5B72A0ULL
#define VA_VG_SET_PAINT          0x11D5B70C0ULL
#define VA_VG_SET_PARAM_I        0x11D5C4EC0ULL
#define VA_VG_GET_ERROR          0x11D580EE0ULL
#define VA_VG_FLUSH              0x11D580F90ULL
#define VA_VG_FINISH             0x11D581030ULL
#define VA_GMW_VG_CREATE_PAINT   0x11EEA0850ULL
#define VA_VG_DESTROY_PAINT      0x11D5B6FC0ULL
#define VA_GMW_VG_DRAW_PATH      0x11EEA0A30ULL
#define VA_GMW_VG_DEINIT         0x11EE59B80ULL
#define VA_EGL_GET_CUR_DPY       0x11D532F80ULL
#define VA_EGL_GET_CUR_CTX       0x11D532E50ULL
#define VA_EGL_GET_CUR_SURF      0x11D532EC0ULL
#define VA_EGL_TLS_GET           0x11D52CFA0ULL
#define VA_GMW_LCD_EGL_SURFACE   0x121283658ULL
#define VA_GMW_LCD_WIN_PTR       0x1212836D0ULL
#define VA_GMW_EGL_CONTEXT       0x12129FF68ULL
#define VA_GMW_EGL_DISPLAY       0x12129FF70ULL
#define VA_FDL_CUR_LANG_ID       0x1211786F0ULL
#define VA_OSD_CUR_SCREEN_ID     0x1212D9F38ULL
#define S5M2_OSD_SCREEN_LIVEVIEW 0x1001u

static inline int ui_is_zh_font(void)
{
#if defined(__aarch64__) && !defined(__APPLE__)
    return (*(const volatile u32 *)VA_FDL_CUR_LANG_ID == 2u) ? 1 : 0;
#else
    return 0;
#endif
}

/* OpenVG 1.1 & EGL constants */
#define S5_VG_MATRIX_MODE                0x1100u
#define S5_VG_FILL_RULE                  0x1101u
#define S5_VG_BLEND_MODE                 0x1104u
#define S5_VG_STROKE_JOIN_STYLE          0x1112u
#define S5_VG_CLEAR_COLOR                0x1121u
#define S5_VG_MASKING                    0x1130u
#define S5_VG_SCISSORING                 0x1131u
#define S5_VG_COLOR_TRANSFORM            0x1170u
#define S5_VG_MATRIX_PATH_USER_TO_SURF   0x1400
#define S5_VG_MATRIX_STROKE_USER_TO_SURF 0x1401
#define S5_VG_MATRIX_FILL_PAINT_TO_USER  0x1402
#define S5_VG_MATRIX_STROKE_PAINT_TO_USER 0x1403
#define S5_VG_NON_ZERO                   0x1901
#define S5_VG_PAINT_TYPE                 0x1A00
#define S5_VG_PAINT_TYPE_COLOR           0x1B00
#define S5_VG_BLEND_SRC_OVER             0x2001
#define S5_VG_FILL_PATH                  2u
#define S5_VG_PATH_CAP_ALL               0xFFFu
#define S5_EGL_DRAW                      0x3059
#define S5_EGL_OPENVG_API                0x30A1u

/* Monochrome Outline + Warm-Orange Accent Palette (OpenVG 0xRRGGBBAA) */
#define COL_BG_OPAQUE       0x000000FFu
#define COL_BG_TRANS        0x000000B8u
#define COL_ACTIVE          0x202427FFu
#define COL_ACTIVE_TRANS    0x202427CCu
#define COL_POP             0x24282BFFu
#define COL_TEXT_PRIMARY    0xF6F6F2FFu
#define COL_TEXT_SECONDARY  0xBAC0C1FFu
#define COL_TEXT_MUTED      0x7E868AFFu
#define COL_LINE            0x3C4346FFu
#define COL_FOCUS           0xC6D0D1FFu
#define COL_ACCENT          0xFFC594FFu
#define COL_RED             0xE5384FFFu
#define COL_RED_BG          0x3D0A12F5u
#define COL_RED_TEXT        0xFF8F9FFFu
#define COL_HUD_BG          0x000000B8u

static inline u32 ui_rgba_to_vg(u32 rgba)
{
    /*
     * S5M2 V3.7 vgSetColor (0x11D5B72A0 -> 0x11D56CE44) accepts standard
     * Khronos 0xRRGGBBAA and packs (A<<24)|(B<<16)|(G<<8)|R into Vivante
     * GC355 reg 0x2808. (QEMU s5m2.c:4312 misreads 0x2808 as ARGB.)
     */
    return rgba;
}

struct s5m2_fdl_attr {
    u8 width_px;
    u8 height_px;
    u8 rsvd[4];
    signed char spacing;
    u8 rtl_or_flag;
    u8 outline_en;
    u8 pad[2];
};

typedef void *(*fn_fdl_create_text_path_t)(const struct s5m2_fdl_attr *attr,
                                           const u16 *utf16_str,
                                           u32 *out_baseline_f32,
                                           u32 *out_scale_y_f32);
typedef int (*fn_fdl_draw_text_path_t)(const struct s5m2_fdl_attr *attr,
                                       void *vg_path,
                                       u32 fill_rgba8888);
typedef void (*fn_vg_seti_t)(u32 type, int val);
typedef int (*fn_vg_geti_t)(u32 type);
typedef void (*fn_vg_setfv_t)(u32 type, int count, const u32 *vals);
typedef void (*fn_vg_getfv_t)(u32 type, int count, u32 *out_vals);
typedef void (*fn_vg_clear_t)(int x, int y, int w, int h);
typedef void (*fn_vg_load_matrix_t)(const u32 *m);
typedef void (*fn_vg_get_matrix_t)(u32 *out_m);
typedef void (*fn_vg_clear_path_t)(void *path, u32 caps);
typedef void (*fn_vg_destroy_path_t)(void *path);
typedef void (*fn_vg_append_path_data_t)(void *path, int num_segs, const u8 *segs, const void *coords);
typedef void (*fn_vg_set_color_t)(void *paint, u32 rgba);
typedef void (*fn_vg_set_paint_t)(void *paint, u32 modes);
typedef void (*fn_vg_set_param_i_t)(void *obj, int param, int val);
typedef void *(*fn_gmw_vg_create_paint_t)(void);
typedef void (*fn_vg_destroy_paint_t)(void *paint);
typedef void (*fn_gmw_vg_draw_path_t)(void *path, u32 modes);
typedef u32 (*fn_vg_get_error_t)(void);
typedef void (*fn_vg_flush_t)(void);
typedef void *(*fn_egl_get_ptr_t)(void);
typedef void *(*fn_egl_get_surf_t)(int readdraw);
typedef u32 (*fn_egl_swap_buffers_t)(void *dpy, void *surf);

/* ---- Pure-Integer IEEE-754 Single-Precision Helpers (Zero FP/SIMD) ---- */

static inline u32 s5m2_f32_neg(u32 bits)
{
    return ((bits & 0x7FFFFFFFu) == 0u) ? 0u : (bits ^ 0x80000000u);
}

static inline u32 s5m2_f32_from_i32(int v)
{
    u32 sign, av, msb, exp, mant;
    if (v == 0)
        return 0u;
    sign = (v < 0) ? 0x80000000u : 0u;
    av = (v < 0) ? (0u - (u32)v) : (u32)v;
    msb = 31u;
    while (msb > 0u && ((av >> msb) & 1u) == 0u)
        msb--;
    exp = 127u + msb;
    if (msb <= 23u) {
        mant = (av << (23u - msb)) & 0x7FFFFFu;
    } else {
        u32 sh = msb - 23u;
        u32 rem = av & ((1u << sh) - 1u);
        u32 half = 1u << (sh - 1u);
        mant = (av >> sh) & 0x7FFFFFu;
        if (rem > half || (rem == half && (mant & 1u) != 0u)) {
            mant++;
            if (mant >= 0x800000u) {
                mant = 0u;
                exp++;
            }
        }
    }
    return sign | (exp << 23) | mant;
}

static inline u32 s5m2_f32_mul(u32 a, u32 b)
{
    u32 sa = a & 0x80000000u, sb = b & 0x80000000u;
    u32 ea = (a >> 23) & 0xFFu, eb = (b >> 23) & 0xFFu;
    u64 ma, mb, prod;
    int exp;
    u32 sign = sa ^ sb;
    if (ea == 0u || eb == 0u)
        return 0u;
    if (ea == 0xFFu || eb == 0xFFu)
        return sign | 0x7F800000u;
    ma = (u64)((a & 0x7FFFFFu) | 0x800000u);
    mb = (u64)((b & 0x7FFFFFu) | 0x800000u);
    prod = ma * mb; /* 46..47 bits: bit 46 or 47 is leading 1 */
    exp = (int)ea + (int)eb - 127;
    if ((prod & (1ULL << 47)) != 0ULL) {
        u32 round_bit = (u32)((prod >> 23) & 1ULL);
        u32 sticky = ((prod & ((1ULL << 23) - 1ULL)) != 0ULL) ? 1u : 0u;
        u32 mant = (u32)((prod >> 24) & 0xFFFFFFULL);
        exp++;
        if (round_bit && (sticky || (mant & 1u))) {
            mant++;
            if (mant >= 0x1000000u) {
                mant >>= 1;
                exp++;
            }
        }
        if (exp <= 0)
            return 0u;
        if (exp >= 255)
            return sign | 0x7F800000u;
        return sign | ((u32)exp << 23) | (mant & 0x7FFFFFu);
    } else {
        u32 round_bit = (u32)((prod >> 22) & 1ULL);
        u32 sticky = ((prod & ((1ULL << 22) - 1ULL)) != 0ULL) ? 1u : 0u;
        u32 mant = (u32)((prod >> 23) & 0xFFFFFFULL);
        if (round_bit && (sticky || (mant & 1u))) {
            mant++;
            if (mant >= 0x1000000u) {
                mant >>= 1;
                exp++;
            }
        }
        if (exp <= 0)
            return 0u;
        if (exp >= 255)
            return sign | 0x7F800000u;
        return sign | ((u32)exp << 23) | (mant & 0x7FFFFFu);
    }
}

static inline u32 s5m2_f32_add(u32 a, u32 b)
{
    u32 sa = a >> 31, sb = b >> 31;
    u32 ea = (a >> 23) & 0xFFu, eb = (b >> 23) & 0xFFu;
    u32 ma, mb;
    int exp;
    u32 sign;
    if (ea == 0u)
        return ((b & 0x7FFFFFFFu) == 0u) ? 0u : b;
    if (eb == 0u)
        return ((a & 0x7FFFFFFFu) == 0u) ? 0u : a;
    if ((a & 0x7FFFFFFFu) < (b & 0x7FFFFFFFu)) {
        u32 t = a; a = b; b = t;
        sa = a >> 31; sb = b >> 31;
        ea = (a >> 23) & 0xFFu; eb = (b >> 23) & 0xFFu;
    }
    if (ea == 0xFFu)
        return a;
    ma = ((a & 0x7FFFFFu) | 0x800000u) << 3; /* 3 guard bits (G, R, S) */
    mb = ((b & 0x7FFFFFu) | 0x800000u) << 3;
    {
        u32 diff = ea - eb;
        if (diff >= 27u) {
            mb = (mb != 0u) ? 1u : 0u;
        } else if (diff > 0u) {
            u32 lost = mb & ((1u << diff) - 1u);
            mb = (mb >> diff) | (lost ? 1u : 0u);
        }
    }
    exp = (int)ea;
    sign = sa << 31;
    if (sa == sb) {
        u32 sum = ma + mb;
        if (sum & (1u << 27)) {
            u32 sticky = sum & 1u;
            sum = (sum >> 1) | sticky;
            exp++;
        }
        {
            u32 grs = sum & 7u;
            u32 mant = sum >> 3;
            if (grs > 4u || (grs == 4u && (mant & 1u))) {
                mant++;
                if (mant >= 0x1000000u) {
                    mant >>= 1;
                    exp++;
                }
            }
            if (exp >= 255)
                return sign | 0x7F800000u;
            return sign | ((u32)exp << 23) | (mant & 0x7FFFFFu);
        }
    } else {
        u32 sum = ma - mb;
        u32 grs, mant;
        if (sum == 0u)
            return 0u;
        while ((sum & (1u << 26)) == 0u && exp > 0) {
            sum <<= 1;
            exp--;
        }
        if (exp <= 0)
            return 0u;
        grs = sum & 7u;
        mant = sum >> 3;
        if (grs > 4u || (grs == 4u && (mant & 1u))) {
            mant++;
            if (mant >= 0x1000000u) {
                mant >>= 1;
                exp++;
            }
        }
        if (exp >= 255)
            return sign | 0x7F800000u;
        return sign | ((u32)exp << 23) | (mant & 0x7FFFFFu);
    }
}

static inline u32 s5m2_f32_sub(u32 a, u32 b)
{
    return s5m2_f32_add(a, s5m2_f32_neg(b));
}

/* ---- UTF-16LE Formatting Utilities (Zero libc) ---- */

static inline u32 ui_u16_len(const u16 *s)
{
    u32 n = 0u;
    if (!s)
        return 0u;
    while (s[n] != 0u && n < 256u)
        n++;
    return n;
}

static inline void ui_u16_copy(u16 *dst, u32 cap, const u16 *src)
{
    u32 i = 0u;
    if (!dst || cap == 0u)
        return;
    if (src) {
        while (src[i] != 0u && i + 1u < cap) {
            dst[i] = src[i];
            i++;
        }
    }
    dst[i] = 0u;
}

static inline void ui_u16_append(u16 *dst, u32 *pos, u32 cap, const u16 *src)
{
    u32 i = 0u;
    if (!dst || !pos || !src)
        return;
    while (src[i] != 0u && *pos + 1u < cap) {
        dst[*pos] = src[i];
        (*pos)++;
        i++;
    }
    dst[*pos] = 0u;
}

static inline void ui_u16_append_ascii(u16 *dst, u32 *pos, u32 cap, const char *src)
{
    u32 i = 0u;
    if (!dst || !pos || !src)
        return;
    while (src[i] != '\0' && *pos + 1u < cap) {
        dst[*pos] = (u16)(u8)src[i];
        (*pos)++;
        i++;
    }
    dst[*pos] = 0u;
}

static inline void ui_u16_append_u32(u16 *dst, u32 *pos, u32 cap, u32 v)
{
    u16 tmp[12];
    u32 n = 0u;
    if (!dst || !pos)
        return;
    if (v == 0u) {
        if (*pos + 1u < cap)
            dst[(*pos)++] = (u16)'0';
        dst[*pos] = 0u;
        return;
    }
    while (v > 0u && n < 12u) {
        tmp[n++] = (u16)('0' + (v % 10u));
        v /= 10u;
    }
    while (n > 0u && *pos + 1u < cap)
        dst[(*pos)++] = tmp[--n];
    dst[*pos] = 0u;
}

static inline void ui_u16_append_hex(u16 *dst, u32 *pos, u32 cap, u64 v, u32 min_digits)
{
    static const char k_hex[] = "0123456789ABCDEF";
    char tmp[16];
    u32 n = 0u;
    ui_u16_append_ascii(dst, pos, cap, "0x");
    while (v > 0ULL && n < 16u) {
        tmp[n++] = k_hex[v & 0xFULL];
        v >>= 4;
    }
    while (n < min_digits && n < 16u)
        tmp[n++] = '0';
    while (n > 0u && *pos + 1u < cap)
        dst[(*pos)++] = (u16)(u8)tmp[--n];
    dst[*pos] = 0u;
}

/* ---- OpenVG Rect + Native FDL Text Primitives ---- */

static inline int ui_vg_begin_frame(struct s5m2_ui_state *ui)
{
    ui->rect_path = ((fn_fdl_create_text_path_t)VA_FDL_CREATE_TEXT_PATH)(0, u" ", 0, 0);
    if (ui->rect_path)
        ((fn_vg_clear_path_t)VA_VG_CLEAR_PATH)(ui->rect_path, S5_VG_PATH_CAP_ALL);
    ui->fill_paint = ((fn_gmw_vg_create_paint_t)VA_GMW_VG_CREATE_PAINT)();
    if (ui->fill_paint)
        ((fn_vg_set_param_i_t)VA_VG_SET_PARAM_I)(ui->fill_paint,
                                                 S5_VG_PAINT_TYPE, S5_VG_PAINT_TYPE_COLOR);
    ui->vg_ready = (ui->rect_path != 0 && ui->fill_paint != 0) ? 1u : 0u;
    return (int)ui->vg_ready;
}

static inline void ui_vg_end_frame(struct s5m2_ui_state *ui)
{
    if (ui->rect_path) {
        ((fn_vg_destroy_path_t)VA_VG_DESTROY_PATH)(ui->rect_path);
        ui->rect_path = 0;
    }
    if (ui->fill_paint) {
        ((fn_vg_destroy_paint_t)VA_VG_DESTROY_PAINT)(ui->fill_paint);
        ui->fill_paint = 0;
    }
}

static inline void ui_vg_append_rect_verts(u8 *segs, u32 *coords,
                                           int *n_segs, int *n_floats,
                                           int x, int y, int w, int h)
{
    int s, f;
    u32 fx0, fy0, fx1, fy1;
    if (w <= 0 || h <= 0)
        return;
    s = *n_segs;
    f = *n_floats;
    segs[s + 0] = 0x02u;
    segs[s + 1] = 0x04u;
    segs[s + 2] = 0x04u;
    segs[s + 3] = 0x04u;
    segs[s + 4] = 0x00u;
    *n_segs = s + 5;

    fx0 = s5m2_f32_from_i32(x);
    fy0 = s5m2_f32_from_i32(y);
    fx1 = s5m2_f32_from_i32(x + w);
    fy1 = s5m2_f32_from_i32(y + h);
    coords[f + 0] = fx0; coords[f + 1] = fy0;
    coords[f + 2] = fx1; coords[f + 3] = fy0;
    coords[f + 4] = fx1; coords[f + 5] = fy1;
    coords[f + 6] = fx0; coords[f + 7] = fy1;
    *n_floats = f + 8;
}

static inline void ui_vg_draw_batched(struct s5m2_ui_state *ui,
                                      const u8 *segs, int n_segs,
                                      const u32 *coords, u32 rgba8888)
{
    u32 mat[9];
    if (n_segs <= 0 || !ui->rect_path || !ui->fill_paint)
        return;

    /* Column-major 3x3: Y-flip with LCD top y=0 at VG Y=960 */
    mat[0] = 0x3F800000u; mat[1] = 0u;          mat[2] = 0u;
    mat[3] = 0u;          mat[4] = 0xBF800000u; mat[5] = 0u;
    mat[6] = 0u;          mat[7] = 0x44700000u; mat[8] = 0x3F800000u; /* 960.0f */

    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_PATH_USER_TO_SURF);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(mat);
    ((fn_vg_clear_path_t)VA_VG_CLEAR_PATH)(ui->rect_path, S5_VG_PATH_CAP_ALL);
    ((fn_vg_append_path_data_t)VA_VG_APPEND_PATH_DATA)(ui->rect_path, n_segs, segs, coords);
    ((fn_vg_set_color_t)VA_VG_SET_COLOR)(ui->fill_paint, ui_rgba_to_vg(rgba8888));
    ((fn_vg_set_paint_t)VA_VG_SET_PAINT)(ui->fill_paint, S5_VG_FILL_PATH);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_BLEND_MODE, S5_VG_BLEND_SRC_OVER);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_FILL_RULE, S5_VG_NON_ZERO);
    ((fn_gmw_vg_draw_path_t)VA_GMW_VG_DRAW_PATH)(ui->rect_path, S5_VG_FILL_PATH);
}

static inline void ui_vg_fill_rect(struct s5m2_ui_state *ui,
                                   int x, int y, int w, int h, u32 rgba8888)
{
    u8 segs[5];
    u32 coords[8];
    int ns = 0, nf = 0;
    ui_vg_append_rect_verts(segs, coords, &ns, &nf, x, y, w, h);
    ui_vg_draw_batched(ui, segs, ns, coords, rgba8888);
}

static inline u64 ui_hash_u16(const u16 *s, u32 *out_len)
{
    u64 h = 14695981039346656037ULL;
    u32 n = 0u;
    if (s) {
        while (s[n] != 0u && n < 256u) {
            h ^= (u64)s[n];
            h *= 1099511628211ULL;
            n++;
        }
    }
    if (out_len)
        *out_len = n;
    return h ^ ((u64)n << 48);
}

static inline void ui_vg_draw_text(struct s5m2_ui_state *ui,
                                   int x, int y, u8 size_px,
                                   const u16 *str, u32 rgba8888, u8 outline)
{
    struct s5m2_fdl_attr attr;
    u32 slen = 0u, i;
    u64 h64;
    int hit = -1, free_idx = -1, lru_idx = 0;
    u32 min_tick = 0xFFFFFFFFu;
    struct s5m2_vg_text_cache *c;
    u32 mat[9];
    u32 y_f32, sy_base, ty_f32;

    if (!str || str[0] == 0u)
        return;

    attr.width_px = size_px;
    attr.height_px = size_px;
    for (i = 0u; i < 4u; i++)
        attr.rsvd[i] = 0u;
    attr.spacing = 0;
    attr.rtl_or_flag = 0u;
    attr.outline_en = outline;
    attr.pad[0] = 0u;
    attr.pad[1] = 0u;

    h64 = ui_hash_u16(str, &slen);
    if (slen == 0u)
        return;

    ui->lru_clock++;
    for (i = 0u; i < S5M2_UI_TEXT_CACHE_CAP; i++) {
        c = &ui->text_cache[i];
        if (c->used) {
            if (c->hash64 == h64 && c->str_len == (u16)slen &&
                c->w_px == size_px && c->h_px == size_px && c->outline == outline) {
                hit = (int)i;
                break;
            }
            if (c->lru_tick < min_tick) {
                min_tick = c->lru_tick;
                lru_idx = (int)i;
            }
        } else if (free_idx < 0) {
            free_idx = (int)i;
        }
    }

    if (hit >= 0) {
        c = &ui->text_cache[hit];
        c->lru_tick = ui->lru_clock;
    } else {
        u32 base_bits = 0u, sy_bits = 0x3F800000u;
        void *path = ((fn_fdl_create_text_path_t)VA_FDL_CREATE_TEXT_PATH)(
            &attr, str, &base_bits, &sy_bits);
        if (!path) {
            ui->last_vg_text_rc = 0xFFFF0001u;
            return;
        }
        if (free_idx >= 0) {
            c = &ui->text_cache[free_idx];
        } else {
            c = &ui->text_cache[lru_idx];
            if (c->path)
                ((fn_vg_destroy_path_t)VA_VG_DESTROY_PATH)(c->path);
        }
        c->hash64 = h64;
        c->path = path;
        c->baseline_bits = base_bits;
        c->scale_y_bits = sy_bits;
        c->lru_tick = ui->lru_clock;
        c->w_px = size_px;
        c->h_px = size_px;
        c->str_len = (u16)slen;
        c->outline = outline;
        c->used = 1u;
    }

    y_f32 = s5m2_f32_from_i32(y);
    sy_base = s5m2_f32_mul(c->scale_y_bits, c->baseline_bits);
    ty_f32 = s5m2_f32_sub(s5m2_f32_sub(0x44700000u, y_f32), sy_base);

    mat[0] = 0x3F800000u;
    mat[1] = 0u;
    mat[2] = 0u;
    mat[3] = 0u;
    mat[4] = s5m2_f32_neg(c->scale_y_bits);
    mat[5] = 0u;
    mat[6] = s5m2_f32_from_i32(x);
    mat[7] = ty_f32;
    mat[8] = 0x3F800000u;

    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_PATH_USER_TO_SURF);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(mat);
    {
        int rc = ((fn_fdl_draw_text_path_t)VA_FDL_DRAW_TEXT_PATH)(&attr, c->path, ui_rgba_to_vg(rgba8888));
        if (rc < 0)
            ui->last_vg_text_rc = (u32)rc;
    }
}

/* ---- Outline Geometry, Rounded Primitives, Icons & Monochrome Renderer ---- */

/* V3.7 native FDL advances. At the 26 px value size, measure the shift of
 * the final bar in "XXX|" against "|" for each printable ASCII character.
 * Three advances per sample give 78 units/em. CJK ideographs are full width. */
enum { UI_FDL_EM = 78 };

static inline int ui_glyph_units(u16 ch)
{
    static const u8 ascii[] = {
        24, 14, 24, 46, 41, 56, 53, 13, 25, 25, 33, 38, 16, 26, 16, 35, /* 20..2F */
        39, 39, 39, 39, 39, 39, 39, 39, 39, 39, 15, 16, 34, 38, 34, 34, /* 30..3F */
        59, 55, 41, 47, 50, 40, 39, 48, 47, 26, 35, 45, 38, 62, 47, 53, /* 40..4F */
        40, 54, 43, 41, 47, 49, 49, 67, 48, 47, 44, 28, 35, 28, 32, 39, /* 50..5F */
        19, 39, 43, 37, 43, 41, 28, 43, 41, 24, 28, 37, 23, 66, 41, 44, /* 60..6F */
        43, 43, 29, 33, 29, 41, 41, 63, 44, 42, 35, 26, 14, 26, 53      /* 70..7E */
    };
    return (ch >= 0x20u && ch <= 0x7Eu) ? ascii[ch - 0x20u] : UI_FDL_EM;
}

/* Fit within a cell, returning its text origin so the neighbouring label can
 * use the remaining width. Use ASCII dots even with the English-only font. */
static inline int ui_draw_cell_text(struct s5m2_ui_state *ui, int left, int right,
                                    int cy, u8 size, const u16 *str, u32 color,
                                    int align_right)
{
    u16 shortened[96];
    int units = 0, width, x, room = right - left;
    u32 n = 0u;
    if (!str || !*str || room <= 0)
        return right;
    /* Once even the minimum size would overflow, only the prefix matters. */
    while (units * 20 <= room * UI_FDL_EM && str[n])
        units += ui_glyph_units(str[n++]);
    if (units * size > room * UI_FDL_EM) {
        int fit = room * UI_FDL_EM / units;
        if (fit >= 20) {
            size = (u8)fit;
        } else {
            int limit = room * UI_FDL_EM / 20;
            size = 20u;
            units = 3 * ui_glyph_units('.');
            n = 0u;
            while (n < 92u && str[n] && units + ui_glyph_units(str[n]) <= limit) {
                units += ui_glyph_units(str[n]);
                shortened[n] = str[n];
                n++;
            }
            shortened[n++] = '.';
            shortened[n++] = '.';
            shortened[n++] = '.';
            shortened[n] = 0u;
            str = shortened;
        }
    }
    width = (units * size + UI_FDL_EM - 1) / UI_FDL_EM;
    x = align_right ? right - width : left;
    ui_vg_draw_text(ui, x, cy - size / 2, size, str, color, 0u);
    return x;
}

static inline void ui_vg_append_rrect_contour(u8 *segs, u32 *coords,
                                              int *n_segs, int *n_floats,
                                              int x, int y, int w, int h,
                                              int r, int ccw)
{
    int px[16], py[16];
    int a, b, s, f, k;
    if (w <= 0 || h <= 0)
        return;
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    if (r <= 0) {
        if (!ccw) {
            ui_vg_append_rect_verts(segs, coords, n_segs, n_floats, x, y, w, h);
        } else {
            s = *n_segs; f = *n_floats;
            segs[s + 0] = 0x02u; segs[s + 1] = 0x04u; segs[s + 2] = 0x04u;
            segs[s + 3] = 0x04u; segs[s + 4] = 0x00u;
            *n_segs = s + 5;
            coords[f + 0] = s5m2_f32_from_i32(x);     coords[f + 1] = s5m2_f32_from_i32(y + h);
            coords[f + 2] = s5m2_f32_from_i32(x + w); coords[f + 3] = coords[f + 1];
            coords[f + 4] = coords[f + 2];            coords[f + 5] = s5m2_f32_from_i32(y);
            coords[f + 6] = coords[f + 0];            coords[f + 7] = coords[f + 5];
            *n_floats = f + 8;
        }
        return;
    }

    a = (r * 13 + 50) / 100;
    b = r / 2;

    /* 16-vertex CW contour around rounded perimeter */
    px[0]  = x;         py[0]  = y + r;
    px[1]  = x + a;     py[1]  = y + b;
    px[2]  = x + b;     py[2]  = y + a;
    px[3]  = x + r;     py[3]  = y;

    px[4]  = x + w - r; py[4]  = y;
    px[5]  = x + w - b; py[5]  = y + a;
    px[6]  = x + w - a; py[6]  = y + b;
    px[7]  = x + w;     py[7]  = y + r;

    px[8]  = x + w;     py[8]  = y + h - r;
    px[9]  = x + w - a; py[9]  = y + h - b;
    px[10] = x + w - b; py[10] = y + h - a;
    px[11] = x + w - r; py[11] = y + h;

    px[12] = x + r;     py[12] = y + h;
    px[13] = x + b;     py[13] = y + h - a;
    px[14] = x + a;     py[14] = y + h - b;
    px[15] = x;         py[15] = y + h - r;

    s = *n_segs;
    f = *n_floats;
    segs[s] = 0x02u;
    for (k = 1; k < 16; k++)
        segs[s + k] = 0x04u;
    segs[s + 16] = 0x00u;
    *n_segs = s + 17;

    for (k = 0; k < 16; k++) {
        int idx = ccw ? (15 - k) : k;
        coords[f + k * 2 + 0] = s5m2_f32_from_i32(px[idx]);
        coords[f + k * 2 + 1] = s5m2_f32_from_i32(py[idx]);
    }
    *n_floats = f + 32;
}

static inline void ui_vg_fill_rrect(struct s5m2_ui_state *ui,
                                    int x, int y, int w, int h, int r, u32 rgba8888)
{
    u8 segs[20];
    u32 coords[32];
    int ns = 0, nf = 0;
    if (w <= 0 || h <= 0)
        return;
    ui_vg_append_rrect_contour(segs, coords, &ns, &nf, x, y, w, h, r, 0);
    ui_vg_draw_batched(ui, segs, ns, coords, rgba8888);
}

static inline void ui_vg_stroke_rrect(struct s5m2_ui_state *ui,
                                      int x, int y, int w, int h, int r, int t, u32 rgba8888)
{
    u8 segs[40];
    u32 coords[72];
    int ns = 0, nf = 0;
    int ir;
    if (w <= 0 || h <= 0 || t <= 0)
        return;
    ui_vg_append_rrect_contour(segs, coords, &ns, &nf, x, y, w, h, r, 0);
    if (w > 2 * t && h > 2 * t) {
        ir = (r > t) ? (r - t) : 0;
        ui_vg_append_rrect_contour(segs, coords, &ns, &nf, x + t, y + t, w - 2 * t, h - 2 * t, ir, 1);
    }
    ui_vg_draw_batched(ui, segs, ns, coords, rgba8888);
}

static inline void ui_vg_stroke_rect(struct s5m2_ui_state *ui,
                                     int x, int y, int w, int h, int t, u32 rgba8888)
{
    u8 segs[20];
    u32 coords[32];
    int ns = 0, nf = 0;
    if (w <= 0 || h <= 0 || t <= 0)
        return;
    ui_vg_append_rect_verts(segs, coords, &ns, &nf, x, y, w, t);
    ui_vg_append_rect_verts(segs, coords, &ns, &nf, x, y + h - t, w, t);
    if (h > 2 * t) {
        ui_vg_append_rect_verts(segs, coords, &ns, &nf, x, y + t, t, h - 2 * t);
        ui_vg_append_rect_verts(segs, coords, &ns, &nf, x + w - t, y + t, t, h - 2 * t);
    }
    ui_vg_draw_batched(ui, segs, ns, coords, rgba8888);
}

static inline void ui_vg_draw_chevron_right(struct s5m2_ui_state *ui, int x, int y, u32 rgba)
{
    static const u8 segs[7] = { 0x02u, 0x04u, 0x04u, 0x04u, 0x04u, 0x04u, 0x00u };
    u32 coords[12];
    coords[0]  = s5m2_f32_from_i32(x);     coords[1]  = s5m2_f32_from_i32(y);
    coords[2]  = s5m2_f32_from_i32(x + 2); coords[3]  = coords[1];
    coords[4]  = s5m2_f32_from_i32(x + 7); coords[5]  = s5m2_f32_from_i32(y + 6);
    coords[6]  = coords[2];                coords[7]  = s5m2_f32_from_i32(y + 12);
    coords[8]  = coords[0];                coords[9]  = coords[7];
    coords[10] = s5m2_f32_from_i32(x + 5); coords[11] = coords[5];
    ui_vg_draw_batched(ui, segs, 7, coords, rgba);
}

static inline void ui_vg_draw_chevron_down(struct s5m2_ui_state *ui, int x, int y, u32 rgba)
{
    static const u8 segs[7] = { 0x02u, 0x04u, 0x04u, 0x04u, 0x04u, 0x04u, 0x00u };
    u32 coords[12];
    coords[0]  = s5m2_f32_from_i32(x);      coords[1]  = s5m2_f32_from_i32(y);
    coords[2]  = s5m2_f32_from_i32(x + 6);  coords[3]  = s5m2_f32_from_i32(y + 5);
    coords[4]  = s5m2_f32_from_i32(x + 12); coords[5]  = coords[1];
    coords[6]  = coords[4];                 coords[7]  = s5m2_f32_from_i32(y + 2);
    coords[8]  = coords[2];                 coords[9]  = s5m2_f32_from_i32(y + 7);
    coords[10] = coords[0];                 coords[11] = coords[7];
    ui_vg_draw_batched(ui, segs, 7, coords, rgba);
}

static inline void ui_vg_draw_tab_icon(struct s5m2_ui_state *ui, u32 kind,
                                       int x, int y, u32 color)
{
    if (kind == 2u) {
        ui_vg_fill_rect(ui, x + 9, y + 6, 13, 2, color);
        ui_vg_fill_rect(ui, x + 2, y + 16, 13, 2, color);
        ui_vg_stroke_rrect(ui, x + 2, y + 3, 8, 8, 4, 2, color);
        ui_vg_stroke_rrect(ui, x + 14, y + 13, 8, 8, 4, 2, color);
    } else if (kind == 1u) {
        /* 2x2 rounded outline grid for built-in Mods manager tab */
        ui_vg_stroke_rrect(ui, x + 2,  y + 2,  9, 9, 2, 2, color);
        ui_vg_stroke_rrect(ui, x + 13, y + 2,  9, 9, 2, 2, color);
        ui_vg_stroke_rrect(ui, x + 2,  y + 13, 9, 9, 2, 2, color);
        ui_vg_stroke_rrect(ui, x + 13, y + 13, 9, 9, 2, 2, color);
    } else {
        /* The six blade edges meet around an open hexagon inside the rim. */
        static const u8 blades[6][8] = {
            {  9,  7, 22,  7, 22,  9, 10,  9 },
            { 15,  7, 21, 17, 20, 19, 14,  9 },
            { 16, 12, 18, 12, 12, 23, 10, 22 },
            { 14, 15, 15, 17,  2, 17,  2, 15 },
            { 10, 15,  9, 17,  3,  7,  4,  5 },
            {  6, 12, 12,  1, 14,  2,  8, 12 }
        };
        u8 segs[30];
        u32 coords[48];
        int i, j;
        ui_vg_stroke_rrect(ui, x, y, 24, 24, 12, 2, color);
        for (i = 0; i < 6; i++) {
            for (j = 0; j < 4; j++) {
                segs[5 * i + j] = j ? 0x04u : 0x02u;
                coords[8 * i + 2 * j] = s5m2_f32_from_i32(x + blades[i][2 * j]);
                coords[8 * i + 2 * j + 1] = s5m2_f32_from_i32(y + blades[i][2 * j + 1]);
            }
            segs[5 * i + 4] = 0x00u;
        }
        ui_vg_draw_batched(ui, segs, 30, coords, color);
    }
}

static inline void ui_draw_toggle_pill(struct s5m2_ui_state *ui, int right, int cy,
                                       int on, u32 color)
{
    ui_vg_stroke_rrect(ui, right - 48, cy - 13, 48, 26, 13, 2, color);
    ui_vg_fill_rrect(ui, on ? right - 20 : right - 42, cy - 7, 14, 14, 7, color);
}

static inline int ui_value_is_active(const u16 *s)
{
    /* ISP Clean spells the preset's off state 关闭 and the toggle's off state 关. */
    return s && *s &&
           !(s[0] == 'O' && s[1] == 'F' && s[2] == 'F' && !s[3]) &&
           !(s[0] == u'关' && (!s[1] || (s[1] == u'闭' && !s[2])));
}

/* Callback signature to query built-in tabs provided by s5m2_ui_mgr.h */
typedef u32 (*ui_tab_count_fn)(struct s5m2_ui_state *ui, u32 tab);
typedef int (*ui_tab_item_fn)(struct s5m2_ui_state *ui, u32 tab, u32 idx,
                              struct s5m2_osd_item_view *out,
                              u16 *scratch, u32 scratch_cap);
typedef void (*ui_tab_info_fn)(struct s5m2_ui_state *ui, u32 tab,
                               const u16 **out_title, const u16 **out_sub,
                               u32 *out_badge_cnt);

#define S5M2_UI_BUILTIN_TABS 2u

static inline void ui_render_full_osd(struct s5m2_ui_state *ui,
                                      ui_tab_count_fn fn_cnt,
                                      ui_tab_item_fn fn_item,
                                      ui_tab_info_fn fn_info)
{
    enum { max_vis = 6, list_y = 80, pitch = 87, row_x = 290, row_w = 646,
           label_x = 304, control_right = 922 };
    u32 total_tabs = ui->page_count + S5M2_UI_BUILTIN_TABS;
    u32 row_cnt, vis_cnt, last_start, t, r;
    int nav_pitch = 592 / (int)total_tabs;
    int nav_focus = ui->focus_pane == S5M2_UI_FOCUS_NAV;
    u16 scratch[128];

    if (ui->active_tab >= total_tabs)
        ui->active_tab = 0u;
    row_cnt = fn_cnt(ui, ui->active_tab);

    /* The existing viewport clear supplies the black background for both panes. */
    ui_vg_fill_rect(ui, 266, 24, 1, 592, COL_LINE);
    if (nav_pitch > 84)
        nav_pitch = 84;
    for (t = 0u; t < total_tabs; t++) {
        const u16 *sec_title, *sub;
        u32 badge_count;
        int top = 24 + (int)t * nav_pitch;
        int height = nav_pitch - 6;
        int cy = top + height / 2;
        int active = t == ui->active_tab;
        fn_info(ui, t, &sec_title, &sub, &badge_count);
        if (active) {
            ui_vg_fill_rrect(ui, 20, top, 232, height, 5, COL_ACTIVE);
            ui_vg_stroke_rrect(ui, 20, top, 232, height, 5,
                               nav_focus ? 2 : 1, nav_focus ? COL_ACCENT : COL_FOCUS);
            ui_draw_cell_text(ui, label_x, control_right, 45, 32u, sec_title, COL_TEXT_PRIMARY, 0);
        }
        u32 icon_kind = (t < ui->page_count) ? 0u : ((t == ui->page_count) ? 1u : 2u);
        ui_vg_draw_tab_icon(ui, icon_kind, 35, cy - 12,
                            active ? COL_ACCENT : COL_TEXT_PRIMARY);
        ui_draw_cell_text(ui, 72, 218, cy, 28u, sec_title, COL_TEXT_PRIMARY, 0);
        ui_vg_draw_chevron_right(ui, 230, cy - 6, active ? COL_ACCENT : COL_TEXT_SECONDARY);
    }

    vis_cnt = row_cnt < max_vis ? row_cnt : max_vis;
    last_start = row_cnt - vis_cnt;
    if (ui->selected_row >= row_cnt)
        ui->selected_row = row_cnt ? row_cnt - 1u : 0u;
    if (ui->scroll_top > last_start)
        ui->scroll_top = last_start;
    if (ui->selected_row < ui->scroll_top)
        ui->scroll_top = ui->selected_row;
    if (ui->selected_row - ui->scroll_top >= max_vis)
        ui->scroll_top = ui->selected_row - max_vis + 1u;

    for (r = 0u; r < vis_cnt; r++) {
        struct s5m2_osd_item_view item = {0};
        u32 idx = ui->scroll_top + r;
        int top = list_y + (int)r * pitch;
        int cy = top + pitch / 2;
        int right = control_right;
        u32 color = COL_TEXT_SECONDARY;
        if (fn_item(ui, ui->active_tab, idx, &item, scratch, 128u) != 0)
            continue;
        if (idx == ui->selected_row) {
            ui_vg_fill_rrect(ui, row_x, top, row_w, pitch, 5, COL_ACTIVE);
            if (!nav_focus)
                ui_vg_stroke_rrect(ui, row_x, top, row_w, pitch, 5, 1, COL_FOCUS);
        } else if (r + 1u < vis_cnt && idx + 1u != ui->selected_row) {
            ui_vg_fill_rect(ui, row_x, top + pitch - 1, row_w, 1, COL_LINE);
        }

        if (item.val_kind == S5M2_OSD_VAL_TOGGLE) {
            color = item.is_on ? COL_ACCENT : COL_TEXT_SECONDARY;
            ui_draw_toggle_pill(ui, right, cy, item.is_on, color);
            right -= 60;
        } else if (item.val_kind == S5M2_OSD_VAL_PRESET || item.val_kind == S5M2_OSD_VAL_ACTION) {
            if (ui_value_is_active(item.val_u16))
                color = COL_ACCENT;
            if (item.val_kind == S5M2_OSD_VAL_ACTION)
                ui_vg_draw_chevron_right(ui, right - 9, cy - 6, color);
            else
                ui_vg_draw_chevron_down(ui, right - 12, cy - 3, color);
            right -= 26;
        } else if (ui->active_tab >= ui->page_count && item.badge_color == S5M2_OSD_BADGE_GREEN) {
            color = COL_ACCENT;
        }
        /* The value gets up to 370 px (Core Runtime); shorter values give the
         * width back to the name. Keep a gutter before every value/control. */
        int value_x = ui_draw_cell_text(ui, 552, right, cy, 26u, item.val_u16, color, 1);
        ui_draw_cell_text(ui, label_x, value_x - 24, cy, 29u, item.name_u16, COL_TEXT_PRIMARY, 0);
    }

    if (last_start) {
        int track_h = max_vis * pitch;
        int thumb_h = (int)((u32)track_h * max_vis / row_cnt);
        if (thumb_h < 12)
            thumb_h = 12;
        int offset = (int)((u64)ui->scroll_top * (u32)(track_h - thumb_h) / last_start);
        ui_vg_fill_rect(ui, 948, list_y, 2, track_h, COL_LINE);
        ui_vg_fill_rect(ui, 948, list_y + offset, 2, thumb_h, COL_FOCUS);
    }

    if (ui->option_open) {
        struct s5m2_osd_item_view item = {0};
        u32 cursor = ui->option_cursor;
        if (!fn_item(ui, ui->active_tab, ui->selected_row, &item, scratch, 128) &&
            item.options && cursor < item.option_count) {
            u32 visible = item.option_count < 6 ? item.option_count : 6;
            u32 first = cursor < visible ? 0 : cursor - visible + 1;
            int height = 96 + (int)visible * 58;
            int top = list_y + (int)(ui->selected_row - ui->scroll_top) * pitch;
            if (top + height > 612) top = 612 - height;
            ui_vg_fill_rrect(ui, 435, top, 495, height, 6, COL_BG_OPAQUE);
            ui_vg_stroke_rrect(ui, 435, top, 495, height, 6, 2, COL_FOCUS);
            ui_draw_cell_text(ui, 459, 908, top + 26, 26, item.name_u16, COL_TEXT_PRIMARY, 0);
            for (u32 j = 0; j < visible; ++j) {
                u32 i = first + j;
                int y = top + 52 + (int)j * 58;
                if (i == cursor)
                    ui_vg_stroke_rrect(ui, 445, y, 475, 56, 5, 2, COL_ACCENT);
                if (i == item.current_option)
                    ui_vg_fill_rect(ui, 455, y + 23, 8, 8, COL_ACCENT);
                ui_draw_cell_text(ui, 476, 904, y + 28, 28, item.options[i], COL_TEXT_PRIMARY, 0);
            }
            ui_draw_cell_text(ui, 456, 908, top + height - 21, 20,
                ui_is_zh_font() ? u"SET 确认    返回 取消" : u"SET  Select     Back  Cancel",
                COL_TEXT_SECONDARY, 0);
        }
    }
    if (ui->diag_active != 0u) {
        u16 dbuf[96];
        u32 dp = 0u;
        ui_vg_fill_rrect(ui, 20, 564, 916, 64, 5, COL_RED_BG);
        ui_vg_fill_rect(ui, 20, 564, 916, 2, COL_RED);
        ui_vg_draw_text(ui, 34, 572, 21u, u"PATCH REJECTED", COL_RED_TEXT, 0u);
        ui_draw_cell_text(ui, 239, control_right, 583, 21u,
                          ui->diag_title[0] ? ui->diag_title :
                          (ui_is_zh_font() ? u"校验失败" : u"VERIFY FAILED"), COL_TEXT_PRIMARY, 0);

        dbuf[0] = 0u;
        ui_u16_append_ascii(dbuf, &dp, 96u, "VA=");
        ui_u16_append_hex(dbuf, &dp, 96u, ui->diag_va, 9u);
        ui_u16_append_ascii(dbuf, &dp, 96u, "  EXP=");
        ui_u16_append_hex(dbuf, &dp, 96u, (u64)ui->diag_expect, 8u);
        ui_u16_append_ascii(dbuf, &dp, 96u, "  ACT=");
        ui_u16_append_hex(dbuf, &dp, 96u, (u64)ui->diag_actual, 8u);
        ui_vg_draw_text(ui, 34, 600, 19u, dbuf, COL_TEXT_PRIMARY, 0u);
    }
}

static inline u32 ui_count_qualifying_huds(struct s5m2_ui_state *ui)
{
    u16 buf[64];
    u32 i, cnt = 0u;
    if (!ui || ui->hud_count == 0u)
        return 0u;
    for (i = 0u; i < S5M2_OSD_MAX_HUDS; i++) {
        u32 dot_col = COL_ACCENT, txt_col = COL_TEXT_PRIMARY;
        int len;
        if (!ui->huds[i].active || !ui->huds[i].desc.format_hud)
            continue;
        buf[0] = 0u;
        len = ui->huds[i].desc.format_hud(buf, 64u, &dot_col, &txt_col);
        if (len <= 0 || buf[0] == 0u)
            continue;
        if (ui->hud_enabled == 0u && (dot_col & 0xFFu) != 0xFEu)
            continue;
        cnt++;
    }
    return cnt;
}

static inline void ui_render_hud_pills(struct s5m2_ui_state *ui)
{
    u16 buf[64];
    u32 i, drawn = 0u;
    for (i = 0u; i < S5M2_OSD_MAX_HUDS; i++) {
        u32 dot_col = COL_ACCENT, txt_col = COL_TEXT_PRIMARY;
        int len, x, y, w, h;
        if (!ui->huds[i].active || !ui->huds[i].desc.format_hud)
            continue;
        buf[0] = 0u;
        len = ui->huds[i].desc.format_hud(buf, 64u, &dot_col, &txt_col);
        if (len <= 0 || buf[0] == 0u)
            continue;
        /* Alpha 0xFE marks opt-in LiveView HUD even when global hud_enabled is 0. */
        if (ui->hud_enabled == 0u && (dot_col & 0xFFu) != 0xFEu)
            continue;
        x = 300;
        y = 74 + (int)drawn * 46;
        w = 360;
        h = 40;
        ui_vg_fill_rrect(ui, x, y, w, h, 10, COL_HUD_BG);
        ui_vg_stroke_rrect(ui, x, y, w, h, 10, 1, COL_LINE);
        ui_vg_fill_rrect(ui, x + 16, y + 15, 10, 10, 5, dot_col | 0xFFu);
        (void)ui_draw_cell_text(ui, x + 36, x + w - 16, y + 20, 22u, buf, txt_col, 0);
        drawn++;
    }
}

static inline u32 ui_render_on_swap(struct s5m2_ui_state *ui, void *dpy, void *surf,
                                    ui_tab_count_fn fn_cnt,
                                    ui_tab_item_fn fn_item,
                                    ui_tab_info_fn fn_info)
{
    void *lcd_surf, *gmw_ctx, *gmw_dpy, *win0, *tls;
    int old_scissor, old_mask, old_ctrans, old_mmode, old_blend, old_fill, old_sjoin;
    u32 old_clear[4];
    u32 old_mats[4][9];
    u32 sw, sh, target_gen, egl_rc;
    u32 hud_cnt = 0u;

    if (!ui || ui->magic != S5M2_UI_MAGIC || !ui->hooks_installed)
        goto call_orig;

    if (!surf)
        goto call_orig;

    /* Strict canonical LCD target identity check (rejects second 1280x960 GLES/VG window at 0x11F05405C). */
    lcd_surf = *(void *const volatile *)VA_GMW_LCD_EGL_SURFACE;
    gmw_ctx = *(void *const volatile *)VA_GMW_EGL_CONTEXT;
    gmw_dpy = *(void *const volatile *)VA_GMW_EGL_DISPLAY;
    if (!lcd_surf || surf != lcd_surf || !gmw_ctx || !gmw_dpy || dpy != gmw_dpy)
        goto call_orig;

    if (((fn_egl_get_ptr_t)VA_EGL_GET_CUR_DPY)() != dpy ||
        ((fn_egl_get_ptr_t)VA_EGL_GET_CUR_CTX)() != gmw_ctx ||
        ((fn_egl_get_surf_t)VA_EGL_GET_CUR_SURF)(S5_EGL_DRAW) != surf)
        goto call_orig;

    tls = ((fn_egl_get_ptr_t)VA_EGL_TLS_GET)();
    if (!tls || *(const volatile u32 *)((const u8 *)tls + 0x14u) != S5_EGL_OPENVG_API)
        goto call_orig;

    sw = *(const volatile u32 *)((const u8 *)surf + 0x1BCu);
    sh = *(const volatile u32 *)((const u8 *)surf + 0x1C0u);
    if (sw < 960u || sh != 960u)
        goto call_orig;

    ui->last_lcd_surf = surf;
    win0 = *(void *const volatile *)VA_GMW_LCD_WIN_PTR;
    ui->last_win0 = win0;
    if (win0) {
        ui->last_front_buf = *(const volatile u64 *)((const u8 *)win0 + 0x18u);
        ui->last_back_buf = *(const volatile u64 *)((const u8 *)win0 + 0x20u);
    }

    if (ui->open == 0u) {
        if (ui->close_pending == 0u && ui->hud_count != 0u &&
            *(const volatile u32 *)VA_OSD_CUR_SCREEN_ID == S5M2_OSD_SCREEN_LIVEVIEW) {
            hud_cnt = ui_count_qualifying_huds(ui);
        }
        if (hud_cnt == 0u) {
            egl_rc = ui->orig_egl_swap ? ((fn_egl_swap_buffers_t)ui->orig_egl_swap)(dpy, surf) : 1u;
            ui->last_egl_rc = egl_rc;
            if (egl_rc != 0u && ui->close_pending != 0u) {
                ui->close_clean_cnt++;
                ui->repair_frames++;
            }
            return egl_rc;
        }
    }

    target_gen = ui->desired_gen;

    old_scissor = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_SCISSORING);
    old_mask = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_MASKING);
    old_ctrans = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_COLOR_TRANSFORM);
    old_mmode = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_MATRIX_MODE);
    old_blend = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_BLEND_MODE);
    old_fill = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_FILL_RULE);
    old_sjoin = ((fn_vg_geti_t)VA_VG_GETI)(S5_VG_STROKE_JOIN_STYLE);
    ((fn_vg_getfv_t)VA_VG_GETFV)(S5_VG_CLEAR_COLOR, 4, old_clear);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_PATH_USER_TO_SURF);
    ((fn_vg_get_matrix_t)VA_VG_GET_MATRIX)(old_mats[0]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_STROKE_USER_TO_SURF);
    ((fn_vg_get_matrix_t)VA_VG_GET_MATRIX)(old_mats[1]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_FILL_PAINT_TO_USER);
    ((fn_vg_get_matrix_t)VA_VG_GET_MATRIX)(old_mats[2]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_STROKE_PAINT_TO_USER);
    ((fn_vg_get_matrix_t)VA_VG_GET_MATRIX)(old_mats[3]);

    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_SCISSORING, 0);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MASKING, 0);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_COLOR_TRANSFORM, 0);
    (void)((fn_vg_get_error_t)VA_VG_GET_ERROR)();
    ui->last_vg_text_rc = 0u;

    if (ui->open != 0u) {
        static const u32 k_clear_black[4] = { 0u, 0u, 0u, 0x3F800000u };
        ((fn_vg_setfv_t)VA_VG_SETFV)(S5_VG_CLEAR_COLOR, 4, k_clear_black);
        ((fn_vg_clear_t)VA_VG_CLEAR)(0, 320, 960, 640);
    }

    if (!ui_vg_begin_frame(ui)) {
        ui_vg_end_frame(ui);
        ui->last_vg_err = ((fn_vg_get_error_t)VA_VG_GET_ERROR)();
        goto restore_vg;
    }

    if (ui->open != 0u)
        ui_render_full_osd(ui, fn_cnt, fn_item, fn_info);
    else
        ui_render_hud_pills(ui);
    /* Synchronously stall GC355 before eglSwapBuffers so DISP GR1 never scans out an unfinished/black buffer. */
    ((fn_vg_flush_t)VA_VG_FINISH)();
    ui_vg_end_frame(ui);
    ui->last_vg_err = ((fn_vg_get_error_t)VA_VG_GET_ERROR)();
    ui->frames_drawn++;

restore_vg:
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_STROKE_PAINT_TO_USER);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(old_mats[3]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_FILL_PAINT_TO_USER);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(old_mats[2]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_STROKE_USER_TO_SURF);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(old_mats[1]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, S5_VG_MATRIX_PATH_USER_TO_SURF);
    ((fn_vg_load_matrix_t)VA_VG_LOAD_MATRIX)(old_mats[0]);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MATRIX_MODE, old_mmode);
    ((fn_vg_setfv_t)VA_VG_SETFV)(S5_VG_CLEAR_COLOR, 4, old_clear);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_STROKE_JOIN_STYLE, old_sjoin);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_BLEND_MODE, old_blend);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_FILL_RULE, old_fill);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_COLOR_TRANSFORM, old_ctrans);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_MASKING, old_mask);
    ((fn_vg_seti_t)VA_VG_SETI)(S5_VG_SCISSORING, old_scissor);

    egl_rc = ui->orig_egl_swap ? ((fn_egl_swap_buffers_t)ui->orig_egl_swap)(dpy, surf) : 1u;
    ui->last_egl_rc = egl_rc;
    if (ui->open != 0u && egl_rc != 0u && ui->vg_ready != 0u && ui->last_vg_text_rc == 0u && ui->last_vg_err == 0u) {
        ui->rendered_gen = target_gen;
        ui->dirty = 0u;
    }
    return egl_rc;

call_orig:
    return ui && ui->orig_egl_swap
               ? ((fn_egl_swap_buffers_t)ui->orig_egl_swap)(dpy, surf)
               : 1u;
}

#endif /* S5M2_UI_RENDER_H */
