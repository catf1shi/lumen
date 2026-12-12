#!/usr/bin/env python3
"""区域分布图：按 256B 块统计非零字节数 / 熵，并给出连续非零段。

用法：
    python3 analysis/tools/eeprom_map.py work/eeprom/UPDATE.bin [--block 256]
"""
import argparse
import math


def load(p):
    return open(p, "rb").read()


def entropy(buf):
    if not buf:
        return 0.0
    h = [0] * 256
    for b in buf:
        h[b] += 1
    n = len(buf)
    e = 0.0
    for c in h:
        if c:
            p = c / n
            e -= p * math.log2(p)
    return e


def runs(data):
    """返回 [(offset, length, is_nonzero)]，合并相邻同性质字节。"""
    out = []
    if not data:
        return out
    cur = data[0] != 0
    start = 0
    for i in range(1, len(data)):
        nz = data[i] != 0
        if nz != cur:
            out.append((start, i - start, cur))
            start, cur = i, nz
    out.append((start, len(data) - start, cur))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--block", type=int, default=256)
    ap.add_argument("--bar", type=int, default=40)
    ap.add_argument("--runs", action="store_true", help="列出非零段")
    ap.add_argument("--minrun", type=int, default=1)
    a = ap.parse_args()

    d = load(a.file)
    bs = a.block
    print(f"== {a.file}  size={len(d)} ({len(d)//1024} KiB)  nonzero={sum(1 for b in d if b)}")
    print(f"{'off':>8} {'nz':>4} {'nz%':>5} {'H':>5}  bar")
    for off in range(0, len(d), bs):
        blk = d[off:off + bs]
        nz = sum(1 for b in blk if b)
        e = entropy(blk)
        bar = "#" * int(round(nz / bs * a.bar))
        print(f"0x{off:06x} {nz:4d} {nz*100//bs:4d}% {e:5.2f}  {bar}")

    if a.runs:
        print("\n== 非零段（>= %d B）==" % a.minrun)
        for off, ln, is_nz in runs(d):
            if is_nz and ln >= a.minrun:
                print(f"0x{off:06x} .. 0x{off+ln-1:06x}  len={ln:5d} ({ln:#x})")


if __name__ == "__main__":
    main()
