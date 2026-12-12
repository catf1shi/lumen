#!/usr/bin/env python3
"""Build the relocatable S5M2 V3.7 Flash Fast plugin."""
from pathlib import Path
import argparse
import os
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.packaging.build_lmod import HEADER, ModuleHeader, TARGET_FW, build, info


def build_flash_fast(out: Path) -> ModuleHeader:
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        candidate = Path(scratch) / out.name
        build(Path(__file__).with_name("flash_fast_plugin.c"), "FLSHFST",
              None, candidate, TARGET_FW, None, reloc=True)
        raw = candidate.read_bytes()
        header = ModuleHeader(*HEADER.unpack_from(raw))
        header.validate(raw[HEADER.size:])
        if header.code_size + header.bss_size >= 65536:
            raise ValueError("FLSHFST code + BSS must fit below 64 KiB")
        os.replace(candidate, out)
    return header


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "work/lmod/FLSHFST.LMD")
    path = parser.parse_args().out
    header = build_flash_fast(path)
    print(info(path))
    raw = path.read_bytes()
    print(f"{path} | code+bss={header.code_size + header.bss_size} "
          f"file_size={len(raw)} file_crc32=0x{zlib.crc32(raw):08x}")
