#!/usr/bin/env python3
"""xref.py -- are the 64-bit VA constants really pointers?

Takes every 8-byte word in the dump whose value falls in [VA_LO, VA_HI),
translates it to a physical address with `--va-delta` (default 0x300000000,
i.e. PA = VA + 0x3_00000000), and classifies the *target* using the
disassembly of the same dump:

  * exact hit on a `bl` target      -> function pointer into code
  * starts with a stack prologue    -> function start (uncalled in window)
  * decodable but mid-function      -> "inside code", suspicious for a pointer
  * not decodable (data island)     -> data pointer

If a large fraction of in-window constants land exactly on function starts,
the VA = PA - 0x3_00000000 hypothesis is corroborated.

Usage:
    python3 analysis/tools/xref.py <dump.bin> <base-pa-hex> [--va-delta 0x300000000]
"""
from __future__ import annotations

import struct
import sys
from collections import Counter

import a64

VA_LO, VA_HI = 0x1_00000000, 0x1_40000000


def is_prologue(i):
    if not i.code:
        return False
    if i.mn == "stp" and "[sp, #-" in i.ops:
        return True
    if i.mn == "str" and i.ops.startswith("x30, [sp, #-"):
        return True
    if i.mn == "sub" and i.ops.startswith("sp, sp, #"):
        return True
    if i.mn == "stp" and i.ops.endswith("[sp]"):
        return True
    return False


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    delta = 0x3_00000000
    if "--va-delta" in argv:
        delta = int(argv[argv.index("--va-delta") + 1], 0)
    blob = open(path, "rb").read()
    lo, hi = base, base + len(blob)
    ins = a64.disasm_file(path, base)
    by_addr = {i.addr: i for i in ins}

    bl_targets = set()
    for i in ins:
        if i.mn == "bl":
            bl_targets.add(a64.branch_target(i))

    n64 = len(blob) // 8
    vals = struct.unpack_from(f"<{n64}Q", blob, 0)
    hits = [(base + 8 * i, v) for i, v in enumerate(vals) if VA_LO <= v < VA_HI]

    into = [(slot, v) for slot, v in hits if lo <= v + delta < hi]
    print(f"64-bit constants in VA window: {len(hits)}; "
          f"pointing into this window (VA+{delta:#x}): {len(into)}")

    cls = Counter()
    examples = {}
    for slot, v in into:
        pa = v + delta
        t = by_addr.get(pa)
        if pa in bl_targets:
            k = "exact bl target (function pointer)"
        elif t is None:
            k = "outside decoded range"
        elif is_prologue(t):
            k = "starts with prologue"
        elif t.code:
            k = "decodable, mid-function"
        else:
            k = "not decodable (data island)"
        cls[k] += 1
        examples.setdefault(k, []).append((slot, pa))

    print("\nclassification of the targets:")
    for k, n in cls.most_common():
        print(f"  {k:<36} {n:5d}  ({100.0*n/max(1,len(into)):5.1f}%)")
        for slot, pa in examples[k][:4]:
            t = by_addr.get(pa)
            txt = f"{t.mn} {t.ops}" if t else "<no insn>"
            print(f"      slot {slot:#x} -> {pa:#x}: {txt}")

    # ---- where does each pointer class live (1 MiB page histogram) -------
    print("\n-- all VA constants, by target 1 MiB page and target kind --")
    rows = Counter()
    for slot, v in hits:
        pa = v + delta
        t = by_addr.get(pa)
        if lo <= pa < hi:
            kind = "code(window)" if (pa in bl_targets or (t and t.code)) else "data(window)"
        else:
            kind = "outside"
        rows[(v >> 20, kind)] += 1
    for (page, kind), n in sorted(rows.items()):
        print(f"   VA 0x{page<<20:09x}  {kind:<12} {n:5d}")

    # ---- 32-bit pointer lookalikes --------------------------------------
    n32 = len(blob) // 4
    w = struct.unpack_from(f"<{n32}I", blob, 0)
    cand = [(base + 4 * i, x) for i, x in enumerate(w) if 0x10000000 <= x < 0x20000000]
    print(f"\n32-bit words in [0x10000000,0x20000000): {len(cand)} "
          f"({100.0*len(cand)/n32:.2f}%) -- would be the low 32 bits of a VA")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
