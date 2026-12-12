#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ioctl_scan.py —— 扫 AArch64 ELF 里传给 ioctl() 的第三个参数（request 号）并解码
================================================================================

用途
----
相机用户态程序对私有字符设备（如 `sdd.ko` 的 `/dev/sdd0`）只走 ioctl。
request 号都是 `_IO(type,nr,size)` 宏编出来的 32 位常量，编译器不管优化级别都会用
`mov xN,#lo` + `movk xN,#hi,lsl#16` 两条指令拼出来。本脚本顺着反汇编找这个模式，
在随后遇到 `bl ioctl@plt` 时把攒下的常量解码成 `_IOWR/_IOW/_IOR(type,nr,size)`。

用法
----
    python3 tools/ioctl_scan.py work/sd/rfs1/usr/pvc/bin/dfs
    python3 tools/ioctl_scan.py <elf> --dis work/sd/dfs.dis     # 复用已有反汇编

输出（DFS 实例，14 条互不相同）：

    0xc0105d0e  _IORW(0x5d, 0x0e,  16)  first@0x40f468
    0x80045d10  _IOR (0x5d, 0x10,   4)  first@0x40f4a8
    ...

局限
----
* 只认 `mov`/`movk` 立即数拼装；若 request 从变量/表里取，会漏；
* 不区分 ioctl(fd, req, arg) 的第三个参数是值还是指针（本脚本不解释）。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

OBJDUMP = ("/Applications/Xcode.app/Contents/Developer/Toolchains/"
           "XcodeDefault.xctoolchain/usr/bin/llvm-objdump")

DIRNAME = {0: "none", 1: "W", 2: "R", 3: "RW"}

LINE_RE = re.compile(r"^\s*([0-9a-f]+):\s+[0-9a-f]{8}\s+(\S+)\s*(.*)$")
MOV_RE = re.compile(r"mov\s+x(\d+), #(0x[0-9a-f]+)")
MOVK_RE = re.compile(r"movk\s+x(\d+), #(0x[0-9a-f]+), lsl #16")


def decode(req: int):
    d = (req >> 30) & 3
    size = (req >> 16) & 0x3FFF
    typ = (req >> 8) & 0xFF
    nr = req & 0xFF
    return d, size, typ, nr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("elf")
    ap.add_argument("--dis", default=None)
    a = ap.parse_args()

    if a.dis:
        dis = open(a.dis).read()
    else:
        dis = subprocess.run([OBJDUMP, "-d", "--print-imm-hex", a.elf],
                             capture_output=True, text=True, check=True).stdout

    reg: dict[str, int] = {}
    pending: list[int] = []
    seen = set()
    for ln in dis.splitlines():
        m = LINE_RE.match(ln)
        if not m:
            continue
        pc = int(m.group(1), 16)
        ins, ops = m.group(2), m.group(3)
        mm = MOV_RE.match(ins + " " + ops)
        if mm:
            reg[mm.group(1)] = int(mm.group(2), 16)
            continue
        mk = MOVK_RE.match(ins + " " + ops)
        if mk and mk.group(1) in reg:
            reg[mk.group(1)] |= int(mk.group(2), 16) << 16
            pending.append(reg.pop(mk.group(1)))
            continue
        if ins == "bl" and "ioctl" in ops:
            for req in pending:
                if req in seen:
                    continue
                seen.add(req)
                d, size, typ, nr = decode(req)
                print(f"0x{req:08x}  _{'IO' + DIRNAME[d]:5s}(0x{typ:02x}, 0x{nr:02x}, {size:3d})"
                      f"  first@0x{pc:x}")
            pending.clear()
        elif ins.startswith("b") or ins in ("ret", "blr"):
            # 控制流断开：攒下的常量不再可信
            reg.clear()
            pending.clear()
    print(f"--- {len(seen)} 个互不相同的 request ---")
    return 0


if __name__ == "__main__":
    sys.exit(main())
