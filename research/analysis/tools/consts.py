#!/usr/bin/env python3
"""consts.py -- search for interesting constants two ways.

1. Raw value search over the bytes (u16 / u32 / u64), which finds data tables
   and literal pools.
2. Immediate-operand search over the disassembly, which finds constants that
   are encoded inside instructions (`mov w0, #3840`, `cmp w1, #0xf00`,
   `lsl x2, x3, #12`), i.e. exactly the constants a raw byte search misses.

Usage:
    python3 analysis/tools/consts.py <dump.bin> <base-pa-hex>
"""
from __future__ import annotations

import struct
import sys
from collections import Counter

import a64

# name: (value, note)
TARGETS = [
    # --- resolutions
    ("1920", 1920), ("1080", 1080), ("1280", 1280), ("720", 720),
    ("3840", 3840), ("2160", 2160), ("4096", 4096), ("2304", 2304),
    ("2880", 2880), ("4320", 4320), ("5760", 5760), ("7680", 7680),
    ("4096*2160", 4096 * 2160), ("3840*2160", 3840 * 2160),
    # --- frame rates, in Hz and in millifps / timebase units
    ("24", 24), ("25", 25), ("30", 30), ("48", 48), ("50", 50), ("60", 60),
    ("100", 100), ("120", 120),
    ("2997", 2997), ("3000", 3000), ("24000", 24000), ("25000", 25000),
    ("30000", 30000), ("48000", 48000), ("50000", 50000), ("60000", 60000),
    ("120000", 120000),
    # --- known PSM internal format codes (docs/44)
    ("fmt_0x348", 0x348), ("fmt_0x1af", 0x1AF), ("fmt_0x1ae", 0x1AE),
    ("fmt_0xb1", 0xB1), ("fmt_0xb2", 0xB2), ("fmt_0x16e", 0x16E),
    ("fmt_0x184", 0x184), ("fmt_0x2de", 0x2DE),
    # --- bitrates (bps)
    ("20Mbps", 20_000_000), ("50Mbps", 50_000_000), ("100Mbps", 100_000_000),
    ("200Mbps", 200_000_000), ("800Mbps", 800_000_000),
    # --- classic magic numbers
    ("0xDEADBEEF", 0xDEADBEEF), ("0xCAFEBABE", 0xCAFEBABE),
    ("0xA5A5A5A5", 0xA5A5A5A5), ("0x5A5A5A5A", 0x5A5A5A5A),
    ("0x12345678", 0x12345678), ("0xFFFFFFFF", 0xFFFFFFFF),
    ("0x4D494C42", 0x4D494C42),  # 'MILB'
]


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    blob = open(path, "rb").read()
    ins = a64.disasm_file(path, base)

    # ---------- 1. immediate operands actually used by instructions ---------
    immcount = Counter()
    immwhere = {}
    for i in ins:
        for v in a64.imm_operands(i):
            immcount[v] += 1
            immwhere.setdefault(v, []).append(i.addr)
    print(f"== {path} @ {base:#x} ==")
    print(f"distinct immediate operands in stream: {len(immcount)}; "
          f"total {sum(immcount.values())}")
    print("  most common immediates:")
    for v, n in immcount.most_common(12):
        print(f"    {v:#x} ({v})  x{n}")

    # ---------- 2. targeted constants --------------------------------------
    print("\n-- targeted constants --")
    n32 = len(blob) // 4
    w32 = struct.unpack_from(f"<{n32}I", blob, 0)
    n16 = len(blob) // 2
    w16 = struct.unpack_from(f"<{n16}H", blob, 0)
    n64 = len(blob) // 8
    w64 = struct.unpack_from(f"<{n64}Q", blob, 0)
    by_addr = {i.addr: i for i in ins}

    for name, val in TARGETS:
        imm = immcount.get(val, 0)
        h32 = [base + 4 * i for i, x in enumerate(w32) if x == val]
        h64 = [base + 8 * i for i, x in enumerate(w64) if x == val] if val else []
        h16 = []
        if val < 0x10000:
            h16 = [base + 2 * i for i, x in enumerate(w16) if x == val]
        if not (imm or h32 or h64 or h16):
            continue
        print(f"\n  {name} = {val:#x} ({val})")
        print(f"    as instruction immediate : {imm}")
        if imm:
            for a in set(immwhere[val][:8]):
                print(f"        {a:#x}: {by_addr[a].mn} {by_addr[a].ops}")
        if h32:
            print(f"    as u32 word in data      : {len(h32)} @ "
                  + ", ".join(f"{a:#x}" for a in h32[:8]))
        if h64:
            print(f"    as u64 word              : {len(h64)} @ "
                  + ", ".join(f"{a:#x}" for a in h64[:8]))
        if h16 and len(h16) <= 400:
            print(f"    as u16 halfword (0x10000>): {len(h16)} @ "
                  + ", ".join(f"{a:#x}" for a in h16[:8]))

    # ---------- 3. 16-bit table shape probes --------------------------------
    print("\n-- adjacent (w,h) pair probes in data (u16 x2) --")
    shapes = [(3840, 2160), (1920, 1080), (4096, 2160), (7680, 4320),
              (2880, 2880), (5760, 4320)]
    for a, b in shapes:
        hits = [base + 2 * i for i in range(n16 - 1)
                if w16[i] == a and w16[i + 1] == b]
        if hits:
            print(f"    u16 pair {a}x{b}: {len(hits)} @ "
                  + ", ".join(f"{x:#x}" for x in hits[:6]))
    for a, b in shapes:
        hits = [base + 4 * i for i in range(n32 - 1)
                if w32[i] == a and w32[i + 1] == b]
        if hits:
            print(f"    u32 pair {a}x{b}: {len(hits)} @ "
                  + ", ".join(f"{x:#x}" for x in hits[:6]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
