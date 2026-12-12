#!/usr/bin/env python3
"""build_sddat_logtest.py -- Build diagnostic /SD.DAT (SD_LOGTEST.DAT) for S5M2 V3.7.

Produces a 129,024-byte standalone Stage-1 SPL (no AES key required) that hooks
01_loader1's nand_read (0x08205E08) once on first ch==0 call, writes one
diagnostic line to /SDTEST.LOG in the FAT32 root directory, cleanly shuts down
SDHCI, and falls straight through to stock internal NAND boot into the
viewfinder.
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parents[1]
sys.path.insert(0, str(SCRIPT_DIR))
from build_sddat import (  # noqa: E402
    CAVE_LIMIT,
    CAVE_VA,
    HOOK_VA,
    LOADER1_BASE_VA,
    LOADER1_HDR_LEN,
    ORIG_INSN,
    link_aarch64_elf,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build diagnostic one-line logger /SD.DAT (SD_LOGTEST.DAT)")
    ap.add_argument("--src", default=str(SCRIPT_DIR / "sd_log_test.c"))
    ap.add_argument("--loader1", default=str(REPO / "work/dec_v37_full/01_loader1.bin"))
    ap.add_argument("--out", default=str(REPO / "work/sd-recovery/SD_LOGTEST.DAT"))
    args = ap.parse_args()

    src_c = Path(args.src)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    obj_path = out_path.parent / "sd_log_test.o"

    cmd = [
        "clang",
        "-target", "aarch64-none-elf",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-mgeneral-regs-only",
        "-mstrict-align",
        "-fno-jump-tables",
        "-Os",
        "-Wall",
        "-Wextra",
        "-c", str(src_c),
        "-o", str(obj_path),
    ]
    print("[cc] " + " ".join(cmd))
    subprocess.run(cmd, check=True)

    flat, total_sz, syms = link_aarch64_elf(obj_path, CAVE_VA, ext_blobs={})
    if syms.get("_sd_log_entry") != CAVE_VA:
        raise RuntimeError(f"_sd_log_entry at 0x{syms.get('_sd_log_entry', 0):x}, expected 0x{CAVE_VA:x}")
    if CAVE_VA + total_sz > CAVE_LIMIT:
        raise RuntimeError(f"Payload + BSS exceeds 24 KiB cave: 0x{CAVE_VA + total_sz:x} > 0x{CAVE_LIMIT:x}")

    for nm in ("_sd_log_entry", "sd_log_once"):
        print(f"[sym]  {nm:16s} = 0x{syms[nm]:08x}")

    l1_raw = bytearray(Path(args.loader1).read_bytes())
    if len(l1_raw) != 0x20000:
        raise RuntimeError(f"Expected 01_loader1.bin size 0x20000, got 0x{len(l1_raw):x}")

    hook_off = LOADER1_HDR_LEN + (HOOK_VA - LOADER1_BASE_VA)
    orig = struct.unpack_from("<I", l1_raw, hook_off)[0]
    if orig != ORIG_INSN:
        raise RuntimeError(f"Unexpected instruction at 0x{HOOK_VA:x}: 0x{orig:08x} != 0x{ORIG_INSN:08x}")

    branch_delta = CAVE_VA - HOOK_VA
    branch_insn = 0x14000000 | ((branch_delta >> 2) & 0x03FFFFFF)
    struct.pack_into("<I", l1_raw, hook_off, branch_insn)

    cave_off = LOADER1_HDR_LEN + (CAVE_VA - LOADER1_BASE_VA)
    cave_end = LOADER1_HDR_LEN + (CAVE_LIMIT - LOADER1_BASE_VA)
    if any(b != 0 for b in l1_raw[cave_off:cave_end]):
        raise RuntimeError("01_loader1 zero cave 0x08216000..0x0821BFFF is not all zero!")
    l1_raw[cave_off : cave_off + len(flat)] = flat

    sd_dat = bytes(l1_raw[LOADER1_HDR_LEN:])
    assert len(sd_dat) == 129024
    out_path.write_bytes(sd_dat)
    print(f"[out]  {out_path} ({len(sd_dat)} B) sha256={hashlib.sha256(sd_dat).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
