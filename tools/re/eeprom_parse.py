#!/usr/bin/env python3
"""解析 ROM BACKUP → DSC→SD 生成的 EEPROM 十六进制文本。

用法：
    python3 tools/eeprom_parse.py S5M2U.TXT [--bin out.bin] [--strings]
"""
import argparse, re, sys


def parse(path):
    hdr, data = {}, bytearray()
    for line in open(path, encoding="ascii", errors="replace"):
        if line.startswith("#@"):
            m = re.match(r"#@(\d):(\S+)\s*:\s*([^:]+):\s*(.*)", line)
            if m:
                hdr[m.group(3).strip()] = m.group(4).strip()
            continue
        m = re.match(r"H([0-9a-fA-F]+)\s+(.*)", line)
        if not m:
            continue
        for v in m.group(2).strip().rstrip(",").split(","):
            try:
                data.append(int(v, 16))
            except ValueError:
                data.append(0)
    return hdr, bytes(data)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--bin", help="把解析结果写到 <bin>.<area>.bin")
    ap.add_argument("--strings", action="store_true")
    a = ap.parse_args()
    for f in a.files:
        hdr, d = parse(f)
        nz = sum(1 for b in d if b)
        print(f"{f}: AREA={hdr.get('AREA','?')} SIZE={len(d)} 非零={nz}")
        if a.bin:
            out = f"{a.bin}.{hdr.get('AREA','x').replace(' ','_')}.bin"
            open(out, "wb").write(d)
            print("  →", out)
        if a.strings:
            for m in re.finditer(rb"[ -~]{4,}", d):
                print(f"  {m.start():#06x}: {m.group().decode('ascii','ignore')[:60]}")
