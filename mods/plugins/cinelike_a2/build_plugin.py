#!/usr/bin/env python3
"""Build CINEA2.LMD (Slot 9 @ 0x102AE0000) from S5M2 V3.7 + S1M2E decrypted assets.

Extracts the S1M2E Cinelike A2 17^3 R2Y 3D LUT, 4-level tone curves, 29-language
localized titles, and synthesizes native S5M2 OpenVG fmt=11 CNEA2 vector icon
data into a temporary C header `cinea2_assets.h`, then compiles and packages
`mods/plugins/cinelike_a2/cinea2_plugin.c` via `tools/packaging/build_lmod.py`.
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from mods.photo_style_mgr import openvg_glyph as a2
from tools.packaging.build_lmod import TARGET_FW, build as lmod_build, info as lmod_info

DEFAULT_SLOT = 9
BASE_S1_06 = a2.BASE_S1_06
OSD_VA_BASE = a2.OSD_VA_BASE
S1_CUBE_OFF = 0x210AEA0
S1_CUBE_SIZE = 0xE64C
S1_COLOR_OFF = 0x1E9330C
S1_COLOR_SIZE = 0x424
S1_COLOR_SHA256 = "103f83fe6c57c840ff9423c52700093a93a43fef69c9de26264f70f009cb7857"
S1_DESC_BASE = 0x1E85488
S1_TONE_INDICES = (0x67, 0x68, 0x69, 0x6A)
TONE_CURVE_SIZE = 0xD0


def _format_u8_array(name: str, data: bytes, cols: int = 16) -> str:
    lines = [f"static const u8 {name}[{len(data)}] = {{"]
    for i in range(0, len(data), cols):
        chunk = ", ".join(f"0x{b:02x}u" for b in data[i : i + cols])
        lines.append(f"    {chunk},")
    lines.append("};")
    return "\n".join(lines)


def _format_u16_array(name: str, vals: list[int], cols: int = 12) -> str:
    lines = [f"static const u16 {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = ", ".join(f"0x{v:04x}u" for v in vals[i : i + cols])
        lines.append(f"    {chunk},")
    lines.append("};")
    return "\n".join(lines)


def _format_u32_array(name: str, vals: list[int], cols: int = 8) -> str:
    lines = [f"static const u32 {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = ", ".join(f"0x{v:08x}u" for v in vals[i : i + cols])
        lines.append(f"    {chunk},")
    lines.append("};")
    return "\n".join(lines)


def _extract_icon_parts(pb1: bytes, data27: bytes, d2_gid: int, land_gid: int,
                        d_subs: set[int], a_subs: list[int],
                        tx0: float, tx1: float, ty0: float, ty1: float) -> tuple[int, int, int, bytes, list[int]]:
    w, h, col, d2_c, d2_v = a2.decode_fmt11(pb1, data27, d2_gid)
    _, _, _, la_c, la_v = a2.decode_fmt11(pb1, data27, land_gid)
    d2_s = a2.split_subpaths(d2_c, d2_v)
    la_s = a2.split_subpaths(la_c, la_v)
    ax0, ay0, ax1, ay1 = la_s[a_subs[0]][2]
    sx = (tx1 - tx0) / (ax1 - ax0)
    sy = (ty1 - ty0) / (ay1 - ay0)
    tx = tx0 - ax0 * sx
    ty = ty0 - ay0 * sy
    new_c: list[int] = []
    new_v: list[float] = []
    for i, (sc, sv, _) in enumerate(d2_s):
        if i in d_subs:
            continue
        new_c.extend(sc)
        new_v.extend(sv)
    for ai in a_subs:
        sc, sv, _ = la_s[ai]
        tc, tv = a2.transform_subpath(sc, sv, sx, tx, sy, ty)
        new_c.extend(tc)
        new_v.extend(tv)
    coord_u32 = [struct.unpack("<I", struct.pack("<f", f))[0] for f in new_v]
    return w, h, col, bytes(new_c), coord_u32


def _extract_29_titles(osd1: bytes) -> tuple[list[int], list[int], list[int]]:
    stride1 = 0x26308
    pool: list[int] = []
    lang_off: list[int] = []
    lang_len: list[int] = []
    seen: dict[str, tuple[int, int]] = {}

    for lang in range(29):
        text = ""
        base1 = 0x36F3C0 + lang * stride1
        if base1 + 8 * 0x1261 <= len(osd1):
            p = struct.unpack_from("<Q", osd1, base1 + 8 * 0x1260)[0]
            if OSD_VA_BASE <= p < OSD_VA_BASE + len(osd1):
                fo = p - OSD_VA_BASE
                end = fo
                while end + 2 <= len(osd1) and osd1[end : end + 2] != b"\0\0" and end - fo < 80:
                    end += 2
                text = osd1[fo:end].decode("utf-16-le", errors="replace")
        if not text:
            text = "Cinelike A2"
        if text not in seen:
            units = list(struct.unpack(f"<{len(text)}H", text.encode("utf-16-le")))
            off = len(pool)
            pool.extend(units)
            pool.append(0)
            seen[text] = (off, len(units))
        off, slen = seen[text]
        lang_off.append(off)
        lang_len.append(slen)
    return pool, lang_off, lang_len


def generate_assets_header(dec_v37: Path, dec_s1m2e: Path) -> str:
    s1_raw = (dec_s1m2e / "06_compress_pr_raw.bin").read_bytes()
    osd1 = (dec_s1m2e / "25_osdover.bin").read_bytes()
    pb1_stock = (dec_v37 / "07_postboot1_r.bin").read_bytes()
    data27_stock = (dec_v37 / "27_osddata.bin").read_bytes()

    cube = s1_raw[S1_CUBE_OFF : S1_CUBE_OFF + S1_CUBE_SIZE]
    if len(cube) != S1_CUBE_SIZE or not hashlib.sha256(cube).hexdigest().startswith("bfc347ad8343"):
        raise ValueError("S1M2E A2 3D LUT SHA-256 mismatch")

    color = s1_raw[S1_COLOR_OFF : S1_COLOR_OFF + S1_COLOR_SIZE]
    if hashlib.sha256(color).hexdigest() != S1_COLOR_SHA256:
        raise ValueError("S1M2E A2 color record SHA-256 mismatch")

    s1_curve_offs = sorted({
        p - BASE_S1_06
        for idx in S1_TONE_INDICES
        for p in struct.unpack_from("<8Q", s1_raw, S1_DESC_BASE + idx * 0x48 + 8)
        if p != 0
    })
    if len(s1_curve_offs) != 8:
        raise ValueError(f"Expected 8 unique S1M2E tone curves, got {len(s1_curve_offs)}")
    curves_blob = b"".join(s1_raw[co : co + TONE_CURVE_SIZE] for co in s1_curve_offs)
    curve_idx_of = {co: i for i, co in enumerate(s1_curve_offs)}
    tone_map_rows = []
    for idx in S1_TONE_INDICES:
        ptrs = struct.unpack_from("<8Q", s1_raw, S1_DESC_BASE + idx * 0x48 + 8)
        row = [curve_idx_of[p - BASE_S1_06] if p != 0 else -1 for p in ptrs]
        tone_map_rows.append(row)

    pool, lang_off, lang_len = _extract_29_titles(osd1)

    sw, sh, scol, scmds, scoords = _extract_icon_parts(
        pb1_stock, data27_stock, 0x1C34, 0x0B8F, {5, 6}, [8, 9], 22.80, 27.75, 7.59, 13.69
    )
    lw, lh, lcol, lcmds, lcoords = _extract_icon_parts(
        pb1_stock, data27_stock, 0x1C30, 0x0B85, {8, 9}, [8, 9], 34.45, 42.25, 11.30, 22.66
    )
    qw, qh, qcol, qcmds, qcoords = _extract_icon_parts(
        pb1_stock, data27_stock, 0x1C2C, 0x1549, {5, 6}, [1, 2], 20.75, 25.05, 9.00, 15.10
    )

    parts = [
        "/* Auto-generated by mods/plugins/cinelike_a2/build_plugin.py -- DO NOT COMMIT. */",
        "#ifndef CINEA2_ASSETS_H",
        "#define CINEA2_ASSETS_H",
        "",
        f"#define A2_CUBE_SIZE {len(cube)}u",
        _format_u8_array("k_a2_cube", cube),
        _format_u8_array("k_a2_color_rec", color),
        "",
        f"#define A2_TONE_CURVE_COUNT {len(s1_curve_offs)}u",
        f"#define A2_TONE_CURVE_SIZE  {TONE_CURVE_SIZE}u",
        _format_u8_array("k_a2_tone_curves", curves_blob),
        "static const signed char k_a2_tone_map[4][8] = {",
    ]
    for row in tone_map_rows:
        parts.append("    { " + ", ".join(str(x) for x in row) + " },")
    parts.extend([
        "};",
        "",
        f"#define A2_TITLES_POOL_LEN {len(pool)}u",
        _format_u16_array("k_a2_titles_pool", pool),
        _format_u16_array("k_a2_lang_off", lang_off),
        _format_u16_array("k_a2_lang_len", lang_len),
        "",
        f"#define A2_SM_W {sw}u",
        f"#define A2_SM_H {sh}u",
        f"#define A2_SM_COLOR {scol}u",
        f"#define A2_SM_NCMDS {len(scmds)}u",
        f"#define A2_SM_NCOORDS {len(scoords)}u",
        _format_u8_array("k_icon_sm_cmds", scmds),
        _format_u32_array("k_icon_sm_coords", scoords),
        "",
        f"#define A2_LG_W {lw}u",
        f"#define A2_LG_H {lh}u",
        f"#define A2_LG_COLOR {lcol}u",
        f"#define A2_LG_NCMDS {len(lcmds)}u",
        f"#define A2_LG_NCOORDS {len(lcoords)}u",
        _format_u8_array("k_icon_lg_cmds", lcmds),
        _format_u32_array("k_icon_lg_coords", lcoords),
        "",
        f"#define A2_QM_W {qw}u",
        f"#define A2_QM_H {qh}u",
        f"#define A2_QM_COLOR {qcol}u",
        f"#define A2_QM_NCMDS {len(qcmds)}u",
        f"#define A2_QM_NCOORDS {len(qcoords)}u",
        _format_u8_array("k_icon_qm_cmds", qcmds),
        _format_u32_array("k_icon_qm_coords", qcoords),
        "",
        "#endif /* CINEA2_ASSETS_H */",
        "",
    ])
    return "\n".join(parts)


def generate_synthetic_header() -> str:
    """Minimal synthetic asset header for host compile/link unit tests when firmware assets are absent."""
    cube = bytes(S1_CUBE_SIZE)
    color = bytes(S1_COLOR_SIZE)
    curves = bytes(8 * TONE_CURVE_SIZE)
    title = [ord(c) for c in "Cinelike A2"] + [0]
    lang_off = [0] * 29
    lang_len = [11] * 29
    cmds = bytes([0x02, 0x04, 0x00])
    coords = [0x00000000, 0x00000000, 0x41200000, 0x41200000]
    parts = [
        "/* Synthetic test header for host build verification. */",
        "#ifndef CINEA2_ASSETS_H",
        "#define CINEA2_ASSETS_H",
        f"#define A2_CUBE_SIZE {len(cube)}u",
        _format_u8_array("k_a2_cube", cube),
        _format_u8_array("k_a2_color_rec", color),
        f"#define A2_TONE_CURVE_COUNT 8u",
        f"#define A2_TONE_CURVE_SIZE {TONE_CURVE_SIZE}u",
        _format_u8_array("k_a2_tone_curves", curves),
        "static const signed char k_a2_tone_map[4][8] = {",
        "    { 7, 6, -1, -1, -1, -1, -1, -1 },",
        "    { 1, 0, -1, -1, -1, -1, 7, 6 },",
        "    { 3, 2, -1, -1, -1, -1, 7, 6 },",
        "    { 5, 4, -1, -1, -1, -1, 7, 6 },",
        "};",
        f"#define A2_TITLES_POOL_LEN {len(title)}u",
        _format_u16_array("k_a2_titles_pool", title),
        _format_u16_array("k_a2_lang_off", lang_off),
        _format_u16_array("k_a2_lang_len", lang_len),
        "#define A2_SM_W 37u",
        "#define A2_SM_H 15u",
        "#define A2_SM_COLOR 7u",
        f"#define A2_SM_NCMDS {len(cmds)}u",
        f"#define A2_SM_NCOORDS {len(coords)}u",
        _format_u8_array("k_icon_sm_cmds", cmds),
        _format_u32_array("k_icon_sm_coords", coords),
        "#define A2_LG_W 52u",
        "#define A2_LG_H 24u",
        "#define A2_LG_COLOR 7u",
        f"#define A2_LG_NCMDS {len(cmds)}u",
        f"#define A2_LG_NCOORDS {len(coords)}u",
        _format_u8_array("k_icon_lg_cmds", cmds),
        _format_u32_array("k_icon_lg_coords", coords),
        "#define A2_QM_W 33u",
        "#define A2_QM_H 18u",
        "#define A2_QM_COLOR 7u",
        f"#define A2_QM_NCMDS {len(cmds)}u",
        f"#define A2_QM_NCOORDS {len(coords)}u",
        _format_u8_array("k_icon_qm_cmds", cmds),
        _format_u32_array("k_icon_qm_coords", coords),
        "#endif /* CINEA2_ASSETS_H */",
        "",
    ]
    return "\n".join(parts)


def build_cinea2_lmd(
    out: Path,
    dec_v37: Path | None = None,
    dec_s1m2e: Path | None = None,
    slot: int | None = None,
    synthetic: bool = False,
    reloc: bool | None = None,
) -> Path:
    src = Path(__file__).with_name("cinea2_plugin.c")
    out.parent.mkdir(parents=True, exist_ok=True)
    if reloc is None:
        reloc = slot is None
    if synthetic:
        hdr_text = generate_synthetic_header()
    else:
        if dec_v37 is None or dec_s1m2e is None:
            raise ValueError("dec_v37 and dec_s1m2e are required unless synthetic=True")
        hdr_text = generate_assets_header(dec_v37, dec_s1m2e)

    with tempfile.TemporaryDirectory(prefix="cinea2-lmd-") as td:
        td_p = Path(td)
        (td_p / "cinea2_assets.h").write_text(hdr_text, encoding="ascii")
        lmod_build(src, "CINEA2", None if reloc else slot, out, TARGET_FW, None,
                   include_dirs=(td_p,), reloc=reloc)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dec-v37", type=Path, default=REPO / "work/dec_v37_full")
    ap.add_argument("--dec-s1m2e", type=Path, default=REPO / "work/dec_s1m2e_full")
    ap.add_argument("--slot", type=int, default=None, help="build fixed-slot LMOD v1 instead of LMOD v2")
    ap.add_argument("--reloc", action="store_true", help="build relocatable LMOD v2 package (default)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--synthetic-test-assets", action="store_true")
    args = ap.parse_args(argv)

    reloc = True if args.reloc else (args.slot is None)
    build_cinea2_lmd(
        args.out,
        dec_v37=args.dec_v37,
        dec_s1m2e=args.dec_s1m2e,
        slot=args.slot,
        synthetic=args.synthetic_test_assets,
        reloc=reloc,
    )
    print(lmod_info(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
