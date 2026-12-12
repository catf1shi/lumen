#!/usr/bin/env python3
"""型号码候选扫描：在 0x100–0x200 区间内的小整数（u8/u16 LE/BE/BCD/位域）。

用法:
    python3 analysis/tools/eeprom_modelhunt.py work/eeprom/*.bin
"""
import sys


def scan(path):
    d = open(path, "rb").read()
    print(f"\n===== {path} ({len(d)} B) =====")

    # 1) u16 LE / BE 值在 0x100..0x200
    print("-- u16 LE in [0x100,0x200] --")
    n = 0
    for i in range(0, len(d) - 1):
        v = d[i] | (d[i + 1] << 8)
        if 0x100 <= v <= 0x200:
            print(f"  {i:#07x} u16le=0x{v:04x} ({v})  ctx={d[max(0,i-4):i+6].hex()}")
            n += 1
    print(f"  → {n} hits")
    print("-- u16 BE in [0x100,0x200] --")
    n = 0
    for i in range(0, len(d) - 1):
        v = (d[i] << 8) | d[i + 1]
        if 0x100 <= v <= 0x200:
            print(f"  {i:#07x} u16be=0x{v:04x} ({v})  ctx={d[max(0,i-4):i+6].hex()}")
            n += 1
    print(f"  → {n} hits")

    # 2) u8 在 0x35..0x60，且相邻字节为 0x00 或 0x01（可能是 u16 低字节）
    print("-- u8 in [0x35,0x60] with neighbour 0x00/0x01 --")
    n = 0
    for i in range(len(d)):
        b = d[i]
        if 0x35 <= b <= 0x60:
            prev = d[i - 1] if i else 0
            nxt = d[i + 1] if i + 1 < len(d) else 0
            if prev in (0, 1) or nxt in (0, 1):
                print(f"  {i:#07x} u8=0x{b:02x} ({b}) prev=0x{prev:02x} next=0x{nxt:02x}")
                n += 1
    print(f"  → {n} hits")

    # 3) BCD：0x0157 的两种摆法
    for pat, name in ((b"\x01\x57", "BCD 0157 (BE)"), (b"\x57\x01", "BCD 0157 (LE)"),
                      (b"\x01\x60", "BCD 0160 (BE)"), (b"\x60\x01", "BCD 0160 (LE)")):
        idx = []
        s = 0
        while True:
            j = d.find(pat, s)
            if j < 0:
                break
            idx.append(j)
            s = j + 1
        print(f"-- {name}: {len(idx)} hits {[hex(x) for x in idx[:10]]}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        scan(p)
