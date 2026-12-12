#!/usr/bin/env python3
"""跨区比对：找出同时出现在多个 AREA 同一偏移上的非零字节。

用法:
    python3 analysis/tools/eeprom_cross.py work/eeprom/*.bin [--tol 0] [--minareas 2]
"""
import argparse
import os

AREAS = ["UPDATE.bin", "ADJUST_ONLY.bin", "FIX_ONLY.bin", "XTK_ONLY.bin", "KIZU_ONLY.bin"]
SHORT = {"UPDATE.bin": "U", "ADJUST_ONLY.bin": "A", "FIX_ONLY.bin": "F",
         "XTK_ONLY.bin": "X", "KIZU_ONLY.bin": "K"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--minareas", type=int, default=2)
    ap.add_argument("--maxoff", type=lambda s: int(s, 0), default=0x10000)
    a = ap.parse_args()

    data = {}
    for f in AREAS:
        p = os.path.join(a.dir, f)
        if os.path.exists(p):
            data[f] = open(p, "rb").read()
    n = max(len(v) for v in data.values())
    print(f"比对 {len(data)} 个区域，长度上限 {n:#x}，只看前 {a.maxoff:#x}")
    rows = []
    for off in range(min(n, a.maxoff)):
        who = [SHORT[f] for f, d in data.items() if off < len(d) and d[off]]
        if len(who) >= a.minareas:
            vals = " ".join(f"{SHORT[f]}=0x{d[off]:02x}" for f, d in data.items()
                            if off < len(d) and d[off])
            rows.append((off, "".join(who), vals))
    print(f"命中 {len(rows)} 个偏移")
    for off, who, vals in rows:
        print(f"  {off:#07x} [{who}] {vals}")


if __name__ == "__main__":
    main()
