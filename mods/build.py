#!/usr/bin/env python3
"""mods/build.py -- Unified S5M2 V3.7 modular firmware package builder.

Composes all (or selected) firmware features registered in `mods/registry.py`,
enforcing:
  1. Pairwise zero-byte conflict check across all active mods (`compose_mods`)
  2. Post-merge static regression verification of EVERY active mod (`verify_static`)
  3. AES-5 CBC re-encryption from first changed block (preserving header & program C0) + full roundtrip check
  4. UPD packaging via `tools/packaging/build_package.py` (--version 0x0380, --eep-fix-policy 1, tools/guards/boot_guard.py)

Usage:
  python3 mods/build.py --list
  python3 mods/build.py --key <32-hex> --out work/build/pkg-all.bin
  python3 mods/build.py --key <32-hex> --loader1-optA <optA.bin> --real-hardware --out work/build/pkg-all-optA.bin
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lz4.block as lz
from tools.packaging import aes_pure
from tools.packaging.upd_oracle import find_table, parse_entries
from tools.guards import boot_guard
from mods.registry import ModContext, compose_mods, get_registered_mods, resolve_mods

DEFAULT_VERSION = 0x0380
RAW_SIZE_06 = 0x225C580


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise RuntimeError(msg)


def load_stock_parts(dec_v37: Path) -> tuple[Dict[str, bytes], bytes, int]:
    """Load stock V3.7 native decrypted partitions + decompressed 06u."""
    pt05 = (dec_v37 / "05_program.bin").read_bytes()
    pt06 = (dec_v37 / "06_compress_pr.bin").read_bytes()
    pt07 = (dec_v37 / "07_postboot1_r.bin").read_bytes()
    pt26 = (dec_v37 / "26_osdover.bin").read_bytes()
    pt27 = (dec_v37 / "27_osddata.bin").read_bytes()

    raw_sz, packed_sz = struct.unpack_from("<II", pt06, 0)
    require(raw_sz == RAW_SIZE_06, f"06_compress_pr raw_size {raw_sz:#x} != {RAW_SIZE_06:#x}")
    raw06 = lz.decompress(pt06[0x800 : 0x800 + packed_sz], uncompressed_size=raw_sz)

    stock_parts = {
        "05_program": pt05,
        "06u_raw": raw06,
        "07_postboot1": pt07,
        "26_osdover": pt26,
        "27_osddata": pt27,
    }
    return stock_parts, pt06, packed_sz


def encrypt_slice(
    stock_upd: bytes,
    entry: dict,
    new_pt: bytes,
    stock_pt: bytes,
    key_hex: str,
    aes5_bin: Path | None,
    tmp_parent: Path,
) -> bytes:
    """Encrypt modified partition plaintext using exact [off+0x200 : off+0x200+size] bounds."""
    require(len(new_pt) == entry["size"] == len(stock_pt), f"{entry['name']}: size mismatch")
    start = entry["off"] + 0x200
    orig_ct = bytearray(stock_upd[start : start + entry["size"]])
    fb = next((i // 16 for i in range(entry["size"]) if new_pt[i] != stock_pt[i]), None)
    require(fb is not None, f"no changes in {entry['name']}")
    if entry["name"] == "program":
        require(fb >= 1, "program must preserve first ciphertext block C0!")
    iv_hex = entry["aux16"] if fb == 0 else orig_ct[(fb - 1) * 16 : fb * 16].hex()

    if aes5_bin is not None and aes5_bin.is_file():
        with tempfile.TemporaryDirectory(prefix="mod-enc-", dir=str(tmp_parent)) as td:
            pt_p = Path(td) / "slice.pt"
            ct_p = Path(td) / "slice.ct"
            dec_p = Path(td) / "check.pt"
            full_ct_p = Path(td) / "full.ct"
            pt_p.write_bytes(new_pt[fb * 16 :])
            subprocess.run([str(aes5_bin), "enc", key_hex, iv_hex, str(pt_p), str(ct_p)], check=True)
            enc_bytes = ct_p.read_bytes()
            require(len(enc_bytes) == entry["size"] - fb * 16, "aes5 enc size mismatch")
            orig_ct[fb * 16 :] = enc_bytes
            full_ct_p.write_bytes(bytes(orig_ct))
            subprocess.run([str(aes5_bin), "dec", key_hex, entry["aux16"], str(full_ct_p), str(dec_p)], check=True)
            require(dec_p.read_bytes() == new_pt, f"aes5 roundtrip mismatch for {entry['name']}")
    else:
        key_b = bytes.fromhex(key_hex)
        iv_b = bytes.fromhex(iv_hex)
        enc_bytes = aes_pure.cbc_encrypt(key_b, iv_b, new_pt[fb * 16 :], 5)
        orig_ct[fb * 16 :] = enc_bytes
        dec_bytes = aes_pure.cbc_decrypt(key_b, bytes.fromhex(entry["aux16"]), bytes(orig_ct), 5)
        require(dec_bytes == new_pt, f"aes_pure roundtrip mismatch for {entry['name']}")

    print(f"  [enc {entry['name']:12s}#{entry['idx']:02d}] from block {fb} ({len(orig_ct):,} B) roundtrip OK", flush=True)
    return bytes(orig_ct)


def extract_opta(
    path: Path,
    stock_upd: bytes,
    stock_entry: dict,
    dec_v37: Path,
    key_hex: str,
    aes5_bin: Path | None,
    tmp_parent: Path,
) -> tuple[bytes, str]:
    """Load loader1-optA ciphertext + directory h1 from either a full UPD package or a raw 128 KiB plaintext."""
    data = path.read_bytes()
    if data[:4] == b"UPD\0":
        _, to, cnt = find_table(data)
        e = next(x for x in parse_entries(data, to, cnt) if x["name"] == "loader1" and x["idx"] == 1)
        require(e["aux16"].lower() == stock_entry["aux16"].lower(), "optA loader1 IV mismatch")
        require(e["h1"] in boot_guard.OPTA_H1S, f"UPD loader1 h1 {e['h1']} not in boot_guard optA whitelist")
        return data[e["off"] + 0x200 : e["off"] + 0x200 + e["size"]], e["h1"]

    require(len(data) == stock_entry["size"], f"--loader1-optA raw file must be {stock_entry['size']} B (got {len(data)})")
    h1_hex = hashlib.sha256(data).hexdigest()
    require(h1_hex in boot_guard.OPTA_H1S, f"raw loader1 sha256 {h1_hex} not in boot_guard optA whitelist")
    stock_l1_pt = (dec_v37 / "01_loader1.bin").read_bytes()
    require(hashlib.sha256(stock_l1_pt).hexdigest() == stock_entry["h1"], "stock 01_loader1.bin does not match UPD h1")
    ct = encrypt_slice(stock_upd, stock_entry, data, stock_l1_pt, key_hex, aes5_bin, tmp_parent)
    return ct, h1_hex


def print_registry() -> None:
    print("Registered S5M2 V3.7 firmware feature mods:")
    for m in get_registered_mods():
        aliases = f" (aliases: {', '.join(m.aliases)})" if m.aliases else ""
        print(f"  - {m.name}{aliases}")
        print(f"      Summary    : {m.summary}")
        print(f"      Partitions : {', '.join(m.partitions)}")
        for chk in m.qemu_checks:
            print(f"      QEMU check : {chk}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Unified S5M2 V3.7 modular firmware package builder (mods/).")
    ap.add_argument("--list", action="store_true", help="List all registered firmware feature mods and exit")
    ap.add_argument("--key", default=os.environ.get("LUMIX_KEY_HEX", ""), help="32-hex S5M2 AES-5 payload key (docs/79)")
    ap.add_argument("--features", default="all", help="Feature list or 'all' (default: all)")
    ap.add_argument("--stock", type=Path, default=ROOT / "firmware/S5m2_V37.bin")
    ap.add_argument("--dec-v37", type=Path, default=ROOT / "work/dec_v37_full")
    ap.add_argument("--dec-s1m2e", type=Path, default=ROOT / "work/dec_s1m2e_full")
    ap.add_argument("--aes5", type=Path, default=ROOT / "work/photostyle/aes5")
    ap.add_argument("--work-dir", type=Path, default=ROOT / "work/build/a2-lite4k60")
    ap.add_argument("--out", type=Path, default=None, help="Output UPD package path")
    ap.add_argument("--version", type=lambda s: int(s, 0), default=DEFAULT_VERSION, help="UPD version (default: 0x0380)")
    ap.add_argument("--loader1-optA", type=Path, default=None, help="Optional UPD package or raw 128 KiB V3.7 loader1-optA")
    ap.add_argument("--real-hardware", action="store_true", help="Enforce real-hardware boot_guard checks")
    ap.add_argument("--shutter-lmd", type=Path, metavar="OUT",
                    help="Build SHUTTER.LMD (plugin only unless --out also requests an L1 package)")
    modules = ap.add_mutually_exclusive_group()
    modules.add_argument("--osd-plugins", type=Path, metavar="DIR",
                    help="Build the matching LUMEN, ISPCLEAN, FLSHFST and SHUTTER menu modules")
    modules.add_argument("--all-plugins", type=Path, metavar="DIR",
                         help="Build LUMEN, all nine relocatable plugins and LIST.TXT using the local assets")
    args = ap.parse_args(argv)

    if args.list:
        print_registry()
        return 0
    if args.osd_plugins or args.all_plugins:
        from tools.packaging.build_lmod import build, TARGET_FW
        from mods.plugins.isp_clean.build_plugin import build_isp_clean_lmd
        from mods.plugins.flash_fast.build_plugin import build_flash_fast
        from mods.plugins.shutter_sound.build_plugin import build_shutter

        directory = args.osd_plugins or args.all_plugins
        directory.mkdir(parents=True, exist_ok=True)
        build(ROOT / "mods/sd_loader/core_main.c", "LUMEN", 4,
              directory / "LUMEN.LMD", TARGET_FW, None)
        build_isp_clean_lmd(directory / "ISPCLEAN.LMD")
        build_flash_fast(directory / "FLSHFST.LMD")
        build_shutter(directory / "SHUTTER.LMD")
        if args.all_plugins:
            from mods.photo_style_mgr.build_plugin import build_ps_mgr_lmd
            from mods.plugins.cinelike_a2.build_plugin import build_cinea2_lmd
            from mods.plugins.arri_logc3.build_plugin import build_logc3_lmd

            build_ps_mgr_lmd(directory / "PS_MGR.LMD")
            build(ROOT / "mods/plugins/mp4lite_4k60/lite60_plugin.c", "LITE60", None,
                  directory / "LITE60.LMD", TARGET_FW, None, reloc=True)
            build_cinea2_lmd(directory / "CINEA2.LMD", args.dec_v37, args.dec_s1m2e)
            build_logc3_lmd(directory / "LOGC3.LMD", args.dec_v37, args.dec_s1m2e)
            build(ROOT / "mods/plugins/dual_format/dual_format.c", "DUALFMT", None,
                  directory / "DUALFMT.LMD", TARGET_FW, None, reloc=True)
            build(ROOT / "mods/plugins/lut_plus/lut_plus.c", "LUTPLUS", None,
                  directory / "LUTPLUS.LMD", TARGET_FW, None, reloc=True)
            # The style service must load before any style providers.
            order = ("PS_MGR", "LITE60", "CINEA2", "LOGC3", "SHUTTER", "FLSHFST", "ISPCLEAN", "DUALFMT", "LUTPLUS")
            (directory / "LIST.TXT").write_text("".join(f"{name}.LMD\n" for name in order), encoding="ascii")
        if args.out is None and not args.shutter_lmd:
            return 0
    if args.shutter_lmd:
        from mods.plugins.shutter_sound.build_plugin import build_shutter
        build_shutter(args.shutter_lmd)
        if args.out is None:
            return 0
    if not args.key:
        ap.error("Missing --key (or LUMIX_KEY_HEX); see docs/79")

    mods = resolve_mods(args.features)
    work_dir = args.work_dir.resolve()
    parts_dir = work_dir / "partitions"
    parts_dir.mkdir(parents=True, exist_ok=True)
    out_pkg = (args.out or (work_dir / f"pkg-{'-'.join(m.name for m in mods)}.bin")).resolve()

    stock_upd = args.stock.read_bytes()
    _, to, cnt = find_table(stock_upd)
    by_idx = {e["idx"]: e for e in parse_entries(stock_upd, to, cnt)}

    stock_parts, stock_pt06, packed_sz = load_stock_parts(args.dec_v37)
    ctx = ModContext(stock_parts=stock_parts, dec_s1m2e=args.dec_s1m2e if args.dec_s1m2e.exists() else None)

    print(f"=== 1) Applying & composing mods: {[m.name for m in mods]} ===", flush=True)
    mod_outputs = [(m.name, m.apply(ctx)) for m in mods]
    merged, stats = compose_mods(stock_parts, mod_outputs)
    for part_key, per_mod in stats.items():
        detail = ", ".join(f"{mn}={cnt:,} B" for mn, cnt in per_mod.items())
        print(f"  [merge {part_key:12s}] {detail}, overlap=0 B -> OK", flush=True)

    print("\n=== 2) Running post-merge static regression checks for EVERY active mod ===", flush=True)
    for m in mods:
        m.verify_static(merged, stock_parts)
        print(f"  [verify_static] {m.name:<16s} -> PASS", flush=True)

    # Recompress 06u_raw -> 06_compress_pr
    if merged["06u_raw"] != stock_parts["06u_raw"]:
        block06 = lz.compress(merged["06u_raw"], mode="high_compression", compression=12, store_size=False)
        require(lz.decompress(block06, uncompressed_size=RAW_SIZE_06) == merged["06u_raw"], "06 HC12 roundtrip failed")
        require(0x800 + len(block06) <= len(stock_pt06) - 0x200, "06 compressed block overflow")
        new_pt06 = bytearray(b"\xff" * len(stock_pt06))
        new_pt06[:0x800] = stock_pt06[:0x800]
        struct.pack_into("<II", new_pt06, 0, RAW_SIZE_06, len(block06))
        new_pt06[0x800 : 0x800 + len(block06)] = block06
        new_pt06 = bytes(new_pt06)
        print(f"  [06_compress_pr] HC12 packed {packed_sz:#x} -> {len(block06):#x} (roundtrip OK)", flush=True)
    else:
        new_pt06 = stock_pt06

    print("\n=== 3) Encrypting modified partitions (AES-5 CBC roundtrip verified) ===", flush=True)
    aes5_bin = args.aes5 if args.aes5.is_file() else None
    print(f"  Crypto backend: {aes5_bin if aes5_bin else 'tools/packaging/aes_pure.py (fallback)'}", flush=True)

    replaces = []
    part_specs = [
        (5, "program", stock_parts["05_program"], merged["05_program"]),
        (6, "compress_pr", stock_pt06, new_pt06),
        (7, "postboot1_r#7", stock_parts["07_postboot1"], merged["07_postboot1"]),
        (26, "osdover#26", stock_parts["26_osdover"], merged["26_osdover"]),
        (27, "osddata#27", stock_parts["27_osddata"], merged["27_osddata"]),
    ]
    for idx, rname, s_pt, n_pt in part_specs:
        if n_pt == s_pt:
            continue
        stem = f"{idx:02d}_{by_idx[idx]['name']}"
        (parts_dir / f"{stem}.bin").write_bytes(n_pt)
        enc_bytes = encrypt_slice(stock_upd, by_idx[idx], n_pt, s_pt, args.key, aes5_bin, parts_dir)
        enc_path = parts_dir / f"{stem}.enc"
        enc_path.write_bytes(enc_bytes)
        replaces.append(f"{rname}={enc_path}")

    if args.loader1_optA is not None:
        l1_ct, l1_h1 = extract_opta(args.loader1_optA, stock_upd, by_idx[1], args.dec_v37, args.key, aes5_bin, parts_dir)
        l1_path = parts_dir / "01_loader1.enc"
        l1_path.write_bytes(l1_ct)
        l1_path.with_suffix(".h1").write_text(l1_h1 + "\n")
        replaces.insert(0, f"loader1={l1_path}")
        print(f"  [loader1-optA  ] injected h1={l1_h1[:16]}… from {args.loader1_optA}", flush=True)

    print("\n=== 4) Packing UPD via tools/packaging/build_package.py (boot_guard + eep_fix=1) ===", flush=True)
    cmd = [
        sys.executable, str(ROOT / "tools/packaging/build_package.py"),
        "--stock", str(args.stock),
        "--out", str(out_pkg),
        "--version", hex(args.version),
        "--eep-fix-policy", "1",
        "--key", args.key,
    ]
    if merged["05_program"] != stock_parts["05_program"]:
        cmd.extend(["--program-plaintext", f"{args.dec_v37 / '05_program.bin'}={parts_dir / '05_program.bin'}"])
    if args.real_hardware:
        cmd.append("--real-hardware")
    for r in replaces:
        cmd.extend(["--replace", r])
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    pkg = out_pkg.read_bytes()
    crc_hdr = struct.unpack_from("<I", pkg, 0x40)[0]
    crc_calc = zlib.crc32(pkg[0x200:]) & 0xFFFFFFFF
    require(crc_hdr == crc_calc, f"CRC32 mismatch: hdr={crc_hdr:#x} calc={crc_calc:#x}")
    print("\n=== BUILD COMPLETE ===")
    print(f"  Mods    : {', '.join(m.name for m in mods)}")
    print(f"  Package : {out_pkg}")
    print(f"  Size    : {len(pkg):,} B")
    print(f"  CRC32   : {crc_hdr:#010x}")
    print(f"  SHA-256 : {hashlib.sha256(pkg).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
