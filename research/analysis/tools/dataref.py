#!/usr/bin/env python3
"""dataref.py -- resolve `adrp + ldr` literal-pool references and print who
touches a given address.

A64 position-independent code loads a global's address from a literal pool:

    adrp xN, <page>          ; 2 instructions earlier
    ldr  xN, [xN, #<off>]    ; slot address = page + off

so every statically referenced global has at least one slot address, and each
slot has a list of code sites.  This tool rebuilds that map.

Usage:
    python3 analysis/tools/dataref.py <dump.bin> <base-pa-hex> [--slot ADDR]
        [--list-top N]

With --slot it prints the readers of that slot; with --list-top it prints the
N most-referenced slots.
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict

import a64


def build_map(ins):
    """slot_addr -> [code sites]  for simple adrp/ldr pairs."""
    slots = defaultdict(list)
    for idx, i in enumerate(ins):
        if i.mn != "adrp":
            continue
        tgt = a64.branch_target(i)
        if tgt is None:
            continue
        reg = i.ops.split(",")[0].strip()
        # the pool load is normally 1-3 instructions later, same register
        for j in range(idx + 1, min(idx + 4, len(ins))):
            n = ins[j]
            if n.mn == "ldr" and n.ops.startswith(reg + ",") and f"[{reg}" in n.ops:
                imm = a64.imm_operands(n)
                if imm:
                    slots[tgt + imm[0]].append(i.addr)
                break
            if n.mn in ("ret", "bl", "b", "br", "blr"):
                break
    return slots


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    blob = open(path, "rb").read()
    ins = a64.disasm_file(path, base)
    slots = build_map(ins)
    total = sum(len(v) for v in slots.values())
    inside = sum(1 for s in slots if base <= s < base + len(blob))
    print(f"== {path} @ {base:#x} ==")
    print(f"resolved literal-pool slots: {len(slots)} (~{total} ldr sites)")
    print(f"  slots inside this window: {inside}")
    print(f"  slots outside:            {len(slots)-inside}  "
          f"(their pools are in other 4 KiB pages)")

    if "--slot" in argv:
        a = int(argv[argv.index("--slot") + 1], 0)
        print(f"\nreaders of slot {a:#x}: {len(slots.get(a, []))}")
        for s in slots.get(a, [])[:40]:
            print(f"  {s:#x}")
        # also: who is it near?
        near = sorted(s for s in slots if abs(s - a) < 0x4000)
        print(f"  slots within 16 KiB of it: {len(near)}, "
              f"range {near[0]:#x}..{near[-1]:#x}" if near else "")

    if "--list-top" in argv:
        n = int(argv[argv.index("--list-top") + 1])
        print(f"\n-- {n} most referenced slots --")
        for s, v in sorted(slots.items(), key=lambda kv: -len(kv[1]))[:n]:
            print(f"  {s:#x}  {len(v):4d} readers")

    # distribution of slot offsets inside their 4 KiB page
    print("\n-- slot offset inside its own 4 KiB page (page-relative pool layout) --")
    hist = Counter(s & 0xFFF for s in slots)
    for bucket in range(0, 0x1000, 0x100):
        n = sum(v for k, v in hist.items() if bucket <= k < bucket + 0x100)
        print(f"   +0x{bucket:03x}..+0x{bucket+0xff:03x}: {n:5d}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
