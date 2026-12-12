#!/usr/bin/env python3
"""Build LOGC3.LMD (Slot 10 @ 0x102B20000) from S5M2 V3.7 + S1M2E decrypted assets.

Extracts the S1M2E ARRI LogC3 17^3 R2Y 3D LUT, 49-point LogC3 tone/OETF curve,
0x424-byte per-style CCM/chroma/hue/saturation record, and synthesizes native
S5M2 OpenVG fmt=11 `LogC3` small (37x15) & large (52x24) vector icons into a
temporary C header `logc3_assets.h`, then compiles and packages
`mods/plugins/arri_logc3/logc3_plugin.c` via `tools/packaging/build_lmod.py`.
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

DEFAULT_SLOT = 10
S1_CUBE_OFF = 0x2161480
S1_CUBE_SIZE = 0xE64C
S1_CURVE_OFF = 0x1E8BBC0
S1_CURVE_SIZE = 0xD0
S1_COLOR_REC_OFF = 0x1E926A0
S1_COLOR_REC_SIZE = 0x424

GID_VLOG_LG = 0x1A20
GID_VLOG_SM = 0x1A21
GID_CNED2_LG = 0x1C30
GID_CNED2_SM = 0x1C34
GID_MY3_SM = 0x1815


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


def _place_subpaths(
    subs: list[tuple[list[int], list[float], tuple[float, float, float, float]]],
    indices: list[int],
    tx0: float,
    tx1: float,
    ty0: float,
    ty1: float,
    out_cmds: list[int],
    out_vals: list[float],
) -> None:
    xs0 = [subs[i][2][0] for i in indices]
    ys0 = [subs[i][2][1] for i in indices]
    xs1 = [subs[i][2][2] for i in indices]
    ys1 = [subs[i][2][3] for i in indices]
    ax0, ay0, ax1, ay1 = min(xs0), min(ys0), max(xs1), max(ys1)
    sx = (tx1 - tx0) / (ax1 - ax0)
    sy = (ty1 - ty0) / (ay1 - ay0)
    tx = tx0 - ax0 * sx
    ty = ty0 - ay0 * sy
    for i in indices:
        sc, sv, _ = subs[i]
        tc, tv = a2.transform_subpath(sc, sv, sx, tx, sy, ty)
        out_cmds.extend(tc)
        out_vals.extend(tv)


def _build_logc3_icon(
    pb1: bytes,
    data27: bytes,
    vlog_gid: int,
    cned2_gid: int,
    c_sub_idx: int,
    my3_gid: int,
    ray_indices: list[int],
    log_indices: list[int],
    log_dx: float,
    c_box: tuple[float, float, float, float],
    d3_box: tuple[float, float, float, float],
) -> tuple[int, int, int, bytes, list[int]]:
    w, h, col, v_c, v_v = a2.decode_fmt11(pb1, data27, vlog_gid)
    _, _, _, c_c, c_v = a2.decode_fmt11(pb1, data27, cned2_gid)
    _, _, _, m_c, m_v = a2.decode_fmt11(pb1, data27, my3_gid)

    v_subs = a2.split_subpaths(v_c, v_v)
    c_subs = a2.split_subpaths(c_c, c_v)
    m_subs = a2.split_subpaths(m_c, m_v)

    new_c: list[int] = []
    new_v: list[float] = []

    for ri in ray_indices:
        sc, sv, _ = v_subs[ri]
        new_c.extend(sc)
        new_v.extend(sv)

    for li in log_indices:
        sc, sv, _ = v_subs[li]
        tc, tv = a2.transform_subpath(sc, sv, 1.0, log_dx, 1.0, 0.0)
        new_c.extend(tc)
        new_v.extend(tv)

    _place_subpaths(c_subs, [c_sub_idx], *c_box, new_c, new_v)
    _place_subpaths(m_subs, [0], *d3_box, new_c, new_v)

    coord_u32 = [struct.unpack("<I", struct.pack("<f", f))[0] for f in new_v]
    return w, h, col, bytes(new_c), coord_u32


def generate_assets_header(dec_v37: Path, dec_s1m2e: Path) -> str:
    s1_raw = (dec_s1m2e / "06_compress_pr_raw.bin").read_bytes()
    pb1_stock = (dec_v37 / "07_postboot1_r.bin").read_bytes()
    data27_stock = (dec_v37 / "27_osddata.bin").read_bytes()

    cube = s1_raw[S1_CUBE_OFF : S1_CUBE_OFF + S1_CUBE_SIZE]
    if len(cube) != S1_CUBE_SIZE or not hashlib.sha256(cube).hexdigest().startswith("3d8d19f52733"):
        raise ValueError("S1M2E ARRI LogC3 3D LUT SHA-256 mismatch")

    curve = s1_raw[S1_CURVE_OFF : S1_CURVE_OFF + S1_CURVE_SIZE]
    hdr = struct.unpack_from("<6H", curve, 0)
    y_last = struct.unpack_from("<H", curve, 0x6E + 48 * 2)[0]
    if len(curve) != S1_CURVE_SIZE or hdr != (3633, 10, 0, 0, 64853, 0) or y_last != 782:
        raise ValueError(f"S1M2E ARRI LogC3 tone curve mismatch: hdr={hdr} y_last={y_last}")

    color_rec = s1_raw[S1_COLOR_REC_OFF : S1_COLOR_REC_OFF + S1_COLOR_REC_SIZE]
    if len(color_rec) != S1_COLOR_REC_SIZE or not hashlib.sha256(color_rec).hexdigest().startswith("874372e1"):
        raise ValueError("S1M2E ARRI LogC3 0x424 color record SHA-256 mismatch")

    title_units = [ord(c) for c in "ARRI LogC3"] + [0]

    # Small 37x15: rays [0,1,2,3,9]; L,o,g [5,6,8,7,10] shifted left by -7.10 -> x=8.43..19.18;
    # C (from CNED2 sm sub 7) -> x=20.20..24.00, y=7.59..12.91;
    # 3 (from MY3 sm sub 0)   -> x=25.10..31.50, y=1.80..12.91.
    sw, sh, scol, scmds, scoords = _build_logc3_icon(
        pb1_stock, data27_stock,
        GID_VLOG_SM, GID_CNED2_SM, 7, GID_MY3_SM,
        ray_indices=[0, 1, 2, 3, 9],
        log_indices=[5, 6, 8, 7, 10],
        log_dx=-7.10,
        c_box=(20.20, 24.00, 7.59, 12.91),
        d3_box=(25.10, 31.50, 1.80, 12.91),
    )

    # Large 52x24: rays [0,1,2,3,10]; L,o,g [5,6,8,7,9] shifted left by -12.00 -> x=12.34..30.75;
    # C (from CNED2 lg sub 5) -> x=32.10..37.70, y=11.25..20.22;
    # 3 (from MY3 sm sub 0)   -> x=39.20..48.20, y=2.20..20.22.
    lw, lh, lcol, lcmds, lcoords = _build_logc3_icon(
        pb1_stock, data27_stock,
        GID_VLOG_LG, GID_CNED2_LG, 5, GID_MY3_SM,
        ray_indices=[0, 1, 2, 3, 10],
        log_indices=[5, 6, 8, 7, 9],
        log_dx=-12.00,
        c_box=(32.10, 37.70, 11.25, 20.22),
        d3_box=(39.20, 48.20, 2.20, 20.22),
    )

    parts = [
        "/* Auto-generated by mods/arri_logc3/build_plugin.py -- DO NOT COMMIT. */",
        "#ifndef LOGC3_ASSETS_H",
        "#define LOGC3_ASSETS_H",
        "",
        f"#define LOGC3_CUBE_SIZE {len(cube)}u",
        _format_u8_array("k_logc3_cube", cube),
        "",
        f"#define LOGC3_TONE_CURVE_SIZE {len(curve)}u",
        _format_u8_array("k_logc3_tone_curve", curve),
        "",
        f"#define LOGC3_COLOR_REC_SIZE {len(color_rec)}u",
        _format_u8_array("k_logc3_color_rec", color_rec),
        "",
        f"#define LOGC3_TITLE_LEN {len(title_units) - 1}u",
        _format_u16_array("k_logc3_title", title_units),
        "",
        f"#define LOGC3_SM_W {sw}u",
        f"#define LOGC3_SM_H {sh}u",
        f"#define LOGC3_SM_COLOR {scol}u",
        f"#define LOGC3_SM_NCMDS {len(scmds)}u",
        f"#define LOGC3_SM_NCOORDS {len(scoords)}u",
        _format_u8_array("k_icon_sm_cmds", scmds),
        _format_u32_array("k_icon_sm_coords", scoords),
        "",
        f"#define LOGC3_LG_W {lw}u",
        f"#define LOGC3_LG_H {lh}u",
        f"#define LOGC3_LG_COLOR {lcol}u",
        f"#define LOGC3_LG_NCMDS {len(lcmds)}u",
        f"#define LOGC3_LG_NCOORDS {len(lcoords)}u",
        _format_u8_array("k_icon_lg_cmds", lcmds),
        _format_u32_array("k_icon_lg_coords", lcoords),
        "",
        "#endif /* LOGC3_ASSETS_H */",
        "",
    ]
    return "\n".join(parts)


def generate_synthetic_header() -> str:
    """Minimal synthetic asset header for host compile/link unit tests when firmware assets are absent."""
    cube = bytes(S1_CUBE_SIZE)
    curve = bytes(S1_CURVE_SIZE)
    color_rec = bytes(S1_COLOR_REC_SIZE)
    title_units = [ord(c) for c in "ARRI LogC3"] + [0]
    cmds = bytes([0x02, 0x04, 0x00])
    coords = [0x00000000, 0x00000000, 0x41200000, 0x41200000]
    parts = [
        "/* Synthetic test header for host build verification. */",
        "#ifndef LOGC3_ASSETS_H",
        "#define LOGC3_ASSETS_H",
        f"#define LOGC3_CUBE_SIZE {len(cube)}u",
        _format_u8_array("k_logc3_cube", cube),
        f"#define LOGC3_TONE_CURVE_SIZE {len(curve)}u",
        _format_u8_array("k_logc3_tone_curve", curve),
        f"#define LOGC3_COLOR_REC_SIZE {len(color_rec)}u",
        _format_u8_array("k_logc3_color_rec", color_rec),
        f"#define LOGC3_TITLE_LEN {len(title_units) - 1}u",
        _format_u16_array("k_logc3_title", title_units),
        "#define LOGC3_SM_W 37u",
        "#define LOGC3_SM_H 15u",
        "#define LOGC3_SM_COLOR 7u",
        f"#define LOGC3_SM_NCMDS {len(cmds)}u",
        f"#define LOGC3_SM_NCOORDS {len(coords)}u",
        _format_u8_array("k_icon_sm_cmds", cmds),
        _format_u32_array("k_icon_sm_coords", coords),
        "#define LOGC3_LG_W 52u",
        "#define LOGC3_LG_H 24u",
        "#define LOGC3_LG_COLOR 7u",
        f"#define LOGC3_LG_NCMDS {len(cmds)}u",
        f"#define LOGC3_LG_NCOORDS {len(coords)}u",
        _format_u8_array("k_icon_lg_cmds", cmds),
        _format_u32_array("k_icon_lg_coords", coords),
        "#endif /* LOGC3_ASSETS_H */",
        "",
    ]
    return "\n".join(parts)


def build_logc3_lmd(
    out: Path,
    dec_v37: Path | None = None,
    dec_s1m2e: Path | None = None,
    slot: int | None = None,
    synthetic: bool = False,
    reloc: bool | None = None,
) -> Path:
    src = Path(__file__).with_name("logc3_plugin.c")
    out.parent.mkdir(parents=True, exist_ok=True)
    if reloc is None:
        reloc = slot is None
    if synthetic:
        hdr_text = generate_synthetic_header()
    else:
        if dec_v37 is None or dec_s1m2e is None:
            raise ValueError("dec_v37 and dec_s1m2e are required unless synthetic=True")
        hdr_text = generate_assets_header(dec_v37, dec_s1m2e)

    with tempfile.TemporaryDirectory(prefix="logc3-lmd-") as td:
        td_p = Path(td)
        (td_p / "logc3_assets.h").write_text(hdr_text, encoding="ascii")
        lmod_build(
            src,
            "LOGC3",
            None if reloc else slot,
            out,
            TARGET_FW,
            None,
            include_dirs=(td_p,),
            reloc=reloc,
        )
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
    build_logc3_lmd(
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
