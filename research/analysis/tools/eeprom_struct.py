#!/usr/bin/env python3
"""结构切分：把每份 dump 按「非零簇」切段，并对每段做自相关估计步长（record stride）。

用法:
    python3 analysis/tools/eeprom_struct.py work/eeprom/UPDATE.bin [--gap 0x40]
"""
import argparse
from collections import Counter


def clusters(d, gap):
    nz = [i for i, b in enumerate(d) if b]
    if not nz:
        return []
    out = []
    start = prev = nz[0]
    for i in nz[1:]:
        if i - prev > gap:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def stride_score(d, a, b, maxstride=0x400):
    """对区间 [a,b] 的非零位置做差值众数，返回候选步长列表。"""
    nz = [i for i in range(a, b + 1) if d[i]]
    if len(nz) < 3:
        return []
    c = Counter()
    for i in range(len(nz)):
        for j in range(i + 1, min(i + 12, len(nz))):
            step = nz[j] - nz[i]
            if 2 <= step <= maxstride:
                c[step] += 1
    return c.most_common(6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--gap", type=lambda s: int(s, 0), default=0x40)
    a = ap.parse_args()
    d = open(a.file, "rb").read()
    print(f"== {a.file} ({len(d)} B, {len(d)//1024} KiB) ==")
    for a0, b0 in clusters(d, a.gap):
        ln = b0 - a0 + 1
        nz = sum(1 for i in range(a0, b0 + 1) if d[i])
        st = stride_score(d, a0, b0)
        st_s = ", ".join(f"{s:#x}×{c}" for s, c in st[:4])
        print(f"  0x{a0:06x}..0x{b0:06x}  len={ln:6d} nz={nz:5d}  步长候选: {st_s}")


if __name__ == "__main__":
    main()
