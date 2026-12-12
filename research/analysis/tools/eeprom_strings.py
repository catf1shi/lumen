#!/usr/bin/env python3
"""字节串提取：ASCII / UTF-16LE / UTF-16BE / Shift-JIS。

用法:
    python3 analysis/tools/eeprom_strings.py work/eeprom/UPDATE.bin [--min 4] [--all]
"""
import argparse
import re


def ascii_runs(d, minlen):
    for m in re.finditer(rb"[ -~]{%d,}" % minlen, d):
        yield m.start(), m.group().decode("ascii", "replace")


def utf16_runs(d, minlen, endian):
    """扫描 UTF-16 字符串：字符高字节仅 0x00/0x00-0x00 或 ASCII 范围。"""
    out = []
    i = 0
    n = len(d)
    while i + 1 < n:
        chars = []
        j = i
        while j + 1 < n:
            if endian == "le":
                lo, hi = d[j], d[j + 1]
            else:
                hi, lo = d[j], d[j + 1]
            if hi == 0 and 0x20 <= lo <= 0x7E:
                chars.append(chr(lo))
                j += 2
            elif hi == 0 and lo == 0:
                break
            else:
                break
        if len(chars) >= minlen:
            out.append((i, "".join(chars)))
            i = j + 2
        else:
            i += 1
    return out


def sjis_runs(d, minlen):
    best = []
    i = 0
    n = len(d)
    while i < n:
        j = i
        chars = []
        while j < n:
            b = d[j]
            if 0x20 <= b <= 0x7E:
                chars.append(bytes([b]))
                j += 1
            elif 0xA1 <= b <= 0xDF:
                chars.append(bytes([b]))
                j += 1
            elif 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xEF:
                if j + 1 < n and (0x40 <= d[j + 1] <= 0xFC and d[j + 1] != 0x7F):
                    chars.append(bytes([b, d[j + 1]]))
                    j += 2
                else:
                    break
            else:
                break
        if len(chars) >= minlen:
            raw = b"".join(chars)
            try:
                s = raw.decode("shift_jis")
            except Exception:
                s = None
            if s and any(ord(c) > 0x7F for c in s):
                best.append((i, s))
                i = j + 1
                continue
        i = j + 1 if j > i else i + 1
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--min", type=int, default=4)
    ap.add_argument("--all", action="store_true", help="含纯 ASCII 的 UTF-16 结果")
    ap.add_argument("--no-ascii", action="store_true")
    a = ap.parse_args()
    for f in a.files:
        d = open(f, "rb").read()
        print(f"\n===== {f} ({len(d)} B) =====")
        if not a.no_ascii:
            print("-- ASCII --")
            for off, s in ascii_runs(d, a.min):
                print(f"  {off:#07x}  {s}")
        for endian in ("le", "be"):
            res = utf16_runs(d, a.min, endian)
            if res:
                print(f"-- UTF-16{endian.upper()} --")
                for off, s in res:
                    print(f"  {off:#07x}  {s}")
        res = sjis_runs(d, a.min)
        if res:
            print("-- Shift-JIS --")
            for off, s in res:
                print(f"  {off:#07x}  {s}")


if __name__ == "__main__":
    main()
