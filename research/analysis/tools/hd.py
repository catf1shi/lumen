#!/usr/bin/env python3
"""十六进制查看器：python3 analysis/tools/hd.py file off [len]"""
import sys

def main():
    path = sys.argv[1]
    off = int(sys.argv[2], 0)
    ln = int(sys.argv[3], 0) if len(sys.argv) > 3 else 256
    d = open(path, "rb").read()
    end = min(off + ln, len(d))
    print(f"{path}  0x{off:06x}..0x{end-1:06x}  ({end-off} B)")
    for a in range(off, end, 16):
        chunk = d[a:a + 16]
        hx = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 0x20 <= b <= 0x7e else "." for b in chunk)
        print(f"{a:06x}  {hx:<47}  |{asc}|")

if __name__ == "__main__":
    main()
