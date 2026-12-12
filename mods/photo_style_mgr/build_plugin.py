#!/usr/bin/env python3
"""Build PS_MGR.LMD (S5M2 Photo Style Manager service, LMOD v2 relocatable by default)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.packaging.build_lmod import TARGET_FW, build as lmod_build, info as lmod_info


def build_ps_mgr_lmd(out: Path, slot: int | None = None, reloc: bool | None = None) -> Path:
    src = Path(__file__).with_name("ps_mgr_plugin.c")
    if reloc is None:
        reloc = slot is None
    out.parent.mkdir(parents=True, exist_ok=True)
    lmod_build(src, "PS_MGR", None if reloc else slot, out, TARGET_FW, None, reloc=reloc)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slot", type=int, default=None, help="optional fixed slot (LMOD v1)")
    ap.add_argument("--reloc", action="store_true", help="build LMOD v2 relocatable package (default)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    reloc = True if args.reloc else (args.slot is None)
    build_ps_mgr_lmd(args.out, slot=args.slot, reloc=reloc)
    print(lmod_info(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
