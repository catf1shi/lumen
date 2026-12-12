#!/usr/bin/env python3
"""Build ISP_CLEAN.LMD (LMOD v2 relocatable) for S5M2 V3.7 Core ABI v8."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.packaging.build_lmod import TARGET_FW, build as lmod_build, info as lmod_info


def build_isp_clean_lmd(out_path: Path, slot: int | None = None, reloc: bool | None = None) -> Path:
    src = Path(__file__).resolve().parent / "isp_clean_plugin.c"
    if reloc is None:
        reloc = slot is None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lmod_build(src, "ISPCLEAN", None if reloc else slot, out_path, TARGET_FW, None, reloc=reloc)
    return out_path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=REPO / "work/lmod/ISPCLEAN.LMD")
    ap.add_argument("--slot", type=int, default=None, help="Optional fixed v1 slot (omit for --reloc)")
    ap.add_argument("--no-reloc", action="store_true", help="Force legacy v1 fixed-slot build")
    args = ap.parse_args()
    out = build_isp_clean_lmd(args.out, slot=args.slot, reloc=not args.no_reloc)
    print(lmod_info(out))


if __name__ == "__main__":
    main()
