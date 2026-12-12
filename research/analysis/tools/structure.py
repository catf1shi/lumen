#!/usr/bin/env python3
"""structure.py -- code/data segmentation of a raw AArch64 dump.

Prints, in order:
  1. per-4KiB code-density map, run-length encoded
  2. maximal runs of all-zero words, with what precedes/follows them
  3. the boundary bytes around every transition (code -> not-code)

Usage:
    python3 analysis/tools/structure.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000
"""
from __future__ import annotations

import sys

import a64


def rle(items):
    """items: list[(key, value)] -> list[(key, value, start, stop)]"""
    out = []
    for key, val in items:
        if out and out[-1][1] == val:
            out[-1] = (out[-1][0], val, out[-1][2], key)
        else:
            out.append((key, val, key, key))
    return out


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    blob = open(path, "rb").read()
    ins = a64.disasm_file(path, base)
    n = len(ins)

    # ---- 1. 4 KiB density map -------------------------------------------------
    print(f"== {path}  {len(blob)} B @ {base:#x} ==")
    print(f"words={n}  decodable={sum(i.code for i in ins)} "
          f"({100.0*sum(i.code for i in ins)/n:.1f}%)  "
          f"zero={sum(1 for i in ins if i.word == 0)}")

    print("\n-- 4 KiB page density (decodable fraction), RLE --")
    pages = []
    for p in range(0, len(blob), 4096):
        chunk = ins[p // 4:(p + 4096) // 4]
        frac = sum(i.code for i in chunk) / len(chunk)
        pages.append((p, frac))
    # bucket to 10 % steps so the map is readable
    buck = [((p, round(f, 1))) for p, f in pages]
    prev = None
    for p, f in buck:
        if f != prev:
            print(f"  {base+p:#x}  {f*100:5.1f}%")
            prev = f

    # ---- 2. zero runs --------------------------------------------------------
    print("\n-- all-zero runs (>= 32 B) --")
    runs, start = [], None
    for i in ins:
        if i.word == 0:
            if start is None:
                start = i.addr
        else:
            if start is not None and i.addr - start >= 32:
                runs.append((start, i.addr))
            start = None
    if start is not None and base + len(blob) - start >= 32:
        runs.append((start, base + len(blob)))
    for s, e in runs:
        pre = next((x for x in reversed(ins) if x.addr < s), None)
        post = next((x for x in ins if x.addr >= e), None)
        print(f"  {s:#x}..{e:#x}  len {e-s:6d}  pre: {pre.mn} {pre.ops}   post: {post.mn} {post.ops}")

    # ---- 3. code<->data transitions -----------------------------------------
    print("\n-- transitions (code -> not code) --")
    for a, b in zip(ins, ins[1:]):
        if a.code and not b.code:
            print(f"  code ends after {a.addr:#x}: {a.mn} {a.ops}")
    print("\n-- transitions (not code -> code) --")
    for a, b in zip(ins, ins[1:]):
        if not a.code and b.code:
            print(f"  code starts at {b.addr:#x}: {b.mn} {b.ops}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
