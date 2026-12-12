#!/usr/bin/env python3
"""flow.py -- control-flow statistics for a raw AArch64 dump.

Answers: is the code coherent?  where are the function boundaries?  how much
of the callee set lives outside the dumped window?

Usage:
    python3 analysis/tools/flow.py <dump.bin> <base-vaddr-hex> [--top N]
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict

import a64

PROLOGUES = (
    ("stp_fp", lambda i: i.mn == "stp" and "x29, x30, [sp, #-" in i.ops),
    ("stu_fp", lambda i: i.mn == "stp" and ("[sp, #-" in i.ops)),
    ("str_lr", lambda i: i.mn == "str" and i.ops.startswith("x30, [sp, #-")),
    ("sub_sp", lambda i: i.mn == "sub" and i.ops.startswith("sp, sp, #")),
    ("stp_regs", lambda i: i.mn == "stp" and i.ops.endswith("[sp]")),
    ("paciasp", lambda i: i.mn == "paciasp"),
)


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    top = 20
    if "--top" in argv:
        top = int(argv[argv.index("--top") + 1])
    blob = open(path, "rb").read()
    lo, hi = base, base + len(blob)
    ins = a64.disasm_file(path, base)
    by_addr = {i.addr: i for i in ins}

    # ---------- direct branches -------------------------------------------
    bls, bs, bconds, bcmp = [], [], [], []
    for i in ins:
        c = a64.category(i.mn)
        t = a64.branch_target(i)
        if t is None:
            continue
        if c == "bl":
            bls.append((i.addr, t))
        elif c == "b":
            bs.append((i.addr, t))
        elif c == "bcond":
            bconds.append((i.addr, t))
        elif c == "bcmp":
            bcmp.append((i.addr, t))

    misaligned = [x for x in bls + bs if x[1] & 3]
    print(f"== control flow of {path} @ {base:#x} ==")
    print(f"bl={len(bls)}  b={len(bs)}  b.cc={len(bconds)}  cbz/tbz={len(bcmp)}  "
          f"misaligned targets={len(misaligned)}")

    def in_range(a):
        return lo <= a < hi

    for name, lst in (("bl", bls), ("b", bs)):
        inside = [t for _, t in lst if in_range(t)]
        below = [t for _, t in lst if t < lo]
        above = [t for _, t in lst if t >= hi]
        print(f"\n-- {name} target location --")
        print(f"  inside window : {len(inside):6d} ({100.0*len(inside)/len(lst):5.1f}%)")
        print(f"  below  window : {len(below):6d} ({100.0*len(below)/len(lst):5.1f}%)"
              f"   min {min(below) if below else 0:#x}")
        print(f"  above  window : {len(above):6d} ({100.0*len(above)/len(lst):5.1f}%)"
              f"   max {max(above) if above else 0:#x}")

    # ---------- callee census --------------------------------------------
    callees = Counter(t for _, t in bls if in_range(t))
    print(f"\n-- {len(callees)} distinct in-window bl targets (function candidates) --")
    print("  calls/function histogram (targets with >=1 call):")
    hist = Counter(v for v in callees.values())
    for k in sorted(hist, reverse=True)[:12]:
        print(f"    called {k:4d}x : {hist[k]:5d} functions")
    print(f"  top {top} hottest callees:")
    for t, n in callees.most_common(top):
        print(f"    {t:#x}  {n:4d}x   {by_addr[t].mn} {by_addr[t].ops}" if t in by_addr
              else f"    {t:#x}  {n:4d}x   <not decoded>")

    # ---------- boundary quality -----------------------------------------
    print("\n-- is the word before each bl target a plausible function boundary? --")
    prevkinds = Counter()
    for t in callees:
        p = by_addr.get(t - 4)
        if p is None:
            prevkinds["<outside>"] += 1
        elif p.mn == "ret":
            prevkinds["ret"] += 1
        elif p.mn == "b":
            prevkinds["b (tail-call/gap)"] += 1
        elif p.mn == "nop":
            prevkinds["nop"] += 1
        elif p.word == 0:
            prevkinds["zero filler"] += 1
        elif p.mn == "udf":
            prevkinds["udf (data)"] += 1
        elif p.mn == "br":
            prevkinds["br"] += 1
        else:
            prevkinds["inside another function"] += 1
    for k, v in prevkinds.most_common():
        print(f"    {k:<26} {v:5d}  ({100.0*v/max(1,len(callees)):5.1f}%)")

    # ---------- prologue census ------------------------------------------
    print("\n-- prologue census at bl targets --")
    for name, pred in PROLOGUES:
        n = sum(1 for t in callees if t in by_addr and pred(by_addr[t]))
        print(f"    {name:<10} {n:5d}  ({100.0*n/max(1,len(callees)):5.1f}% of targets)")

    print("\n-- prologue census over the whole window (any address) --")
    for name, pred in PROLOGUES:
        n = sum(1 for i in ins if pred(i))
        print(f"    {name:<10} {n:5d}")

    # ---------- function size distribution --------------------------------
    tgts = sorted(callees)
    gaps = [b - a for a, b in zip(tgts, tgts[1:])]
    if gaps:
        gaps.sort()
        q = lambda p: gaps[min(len(gaps) - 1, int(p * len(gaps)))]
        print(f"\n-- spawn between consecutive bl targets (n={len(gaps)}) --")
        print(f"  median {q(.5)}  p10 {q(.1)}  p90 {q(.9)}  max {gaps[-1]}")
        print(f"  distinct targets per KiB: {len(tgts)/(len(blob)/1024):.2f}")

    # ---------- indirect calls -------------------------------------------
    ind = [(i.addr, i.mn, i.ops) for i in ins if a64.category(i.mn) in ("blr", "br")]
    print(f"\n-- indirect branch sites: {len(ind)} (blr/br) --")
    for a, m, o in ind[:top * 2]:
        print(f"    {a:#x}: {m} {o}")

    # ---------- tail/recursive -------------------------------------------
    print("\n-- bl whose target is the instruction itself or next (recursion) --")
    for a, t in bls:
        if abs(t - a) <= 8:
            print(f"    {a:#x} -> {t:#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
