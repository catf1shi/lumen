#!/usr/bin/env python3
"""ptrs.py -- pointer / literal-pool census for a raw AArch64 dump.

The compiler emits 64-bit VA constants into literal pools interleaved with the
code ("adrp xN, page; ldr xN, [xN, #off]").  Because the image is linked at
VA = PA - 0x3_00000000 (working hypothesis, see docs/61), every such constant
is an 8-byte word whose high half is 0x00000001.  That makes them trivially
detectable and turns the dump into a map of the program's global objects and
function-pointer tables.

Usage:
    python3 analysis/tools/ptrs.py <dump.bin> <base-pa-hex> [--va-delta 0x300000000]
"""
from __future__ import annotations

import struct
import sys
from collections import Counter

VA_LO, VA_HI = 0x1_00000000, 0x1_40000000      # candidate VA window
PA_DELTA = 0x3_00000000                          # VA = PA - PA_DELTA


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    delta = PA_DELTA
    if "--va-delta" in argv:
        delta = int(argv[argv.index("--va-delta") + 1], 0)
    blob = open(path, "rb").read()
    lo, hi = base, base + len(blob)

    # ---- 1. 64-bit literal scan ------------------------------------------
    n64 = len(blob) // 8
    vals = struct.unpack_from(f"<{n64}Q", blob, 0)
    hits = [(base + 8 * i, v) for i, v in enumerate(vals) if VA_LO <= v < VA_HI]
    print(f"== {path} @ {base:#x} ==")
    print(f"64-bit words: {n64}; in VA window 0x{VA_LO:x}..0x{VA_HI:x}: {len(hits)} "
          f"({100.0*len(hits)/n64:.1f}%)")

    # ---- 2. runs of consecutive pointer slots (candidate tables) ---------
    runs, cur = [], []
    for addr, v in hits:
        if cur and addr == cur[-1][0] + 8:
            cur.append((addr, v))
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = [(addr, v)]
    if len(cur) >= 2:
        runs.append(cur)
    runs.sort(key=len, reverse=True)
    print(f"\npointer runs (>=2 consecutive 8-byte slots): {len(runs)}")
    for r in runs[:12]:
        tgt = [v for _, v in r]
        print(f"  {r[0][0]:#x}  {len(r):3d} slots  "
              f"-> {tgt[0]:#x}..{tgt[-1]:#x}")

    # ---- 3. where do the constants point? -------------------------------
    print("\n-- target ranges of all 64-bit constants (VA>>20, i.e. 1 MiB pages) --")
    for page, n in sorted(Counter(v >> 20 for _, v in hits).items()):
        print(f"   VA 0x{page<<20:09x}  (PA 0x{(page<<20)+delta:09x})  {n:5d} refs")

    # ---- 4. how many point into the dumped window? ----------------------
    into = [v for _, v in hits if lo <= v + delta < hi]
    print(f"\nconstants pointing into this dump window: {len(into)}")
    if into:
        print("  (these are self/rodata references; showing histogram of low 4 KiB page)")
        for page, n in sorted(Counter(v >> 12 for v in into).items())[:20]:
            print(f"    VA 0x{page<<12:09x}  {n}")

    # ---- 5. 32-bit pointer tables ---------------------------------------
    n32 = len(blob) // 4
    w = struct.unpack_from(f"<{n32}I", blob, 0)
    w32 = [(base + 4 * i, v) for i, v in enumerate(w) if VA_LO <= v < VA_HI]
    runs32, cur = [], []
    for addr, v in w32:
        if cur and addr == cur[-1][0] + 4:
            cur.append((addr, v))
        else:
            if len(cur) >= 4:
                runs32.append(cur)
            cur = [(addr, v)]
    if len(cur) >= 4:
        runs32.append(cur)
    runs32.sort(key=len, reverse=True)
    print(f"\n32-bit VA-lookalike runs (>=4 consecutive): {len(runs32)}, "
          f"total slots {sum(len(r) for r in runs32)}")
    for r in runs32[:12]:
        print(f"  {r[0][0]:#x}  {len(r):3d} slots  -> {r[0][1]:#x}..{r[-1][1]:#x}")

    # ---- 6. sanity: is every pointer 4-byte aligned? ---------------------
    odd = [v for _, v in hits if v & 3]
    print(f"\nVA constants not 4-byte aligned: {len(odd)}"
          + ("" if not odd else f"  e.g. {odd[:5]}"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
