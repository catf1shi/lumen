#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
strxref.py —— 在 AArch64 ELF 里找「字符串 → 引用代码」的交叉引用
================================================================================

用途
----
相机固件/根文件系统里的二进制是 stripped 的，`nm` 什么也看不到。
但只要字符串还在 `.rodata`，就能用 `adrp + add` 的立即数组合反推它的虚拟地址，
再全表扫一遍「哪条指令算出这个地址」——这就是 xref。

用法
----
    python3 tools/strxref.py <elf> '<子串>' [--ctx N] [--max N]

例（本仓库 analysis/sd-consumer.md 里的结论全部由它复现）：

    python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/dfs     'modprobe sdd'
    python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/dfs     'FAT32'
    python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/nwa     '/etc/init.d/mediastart'
    python3 tools/strxref.py work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko io_sd_ch1_uhs1_virt

实现要点
--------
* 只用 `llvm-objdump -d`（macOS 自带），不需要 binutils / capstone；
* 解析 `adrp xN, 0x...` 记录页基址，再看后随的 `add xN, xM, #imm` 是否落在同一寄存器；
  编译器生成的 `adrp+add` 之间通常只隔几条指令，但本脚本不强求相邻（寄存器表一直保留到被覆盖）；
* 目标字符串可以是 `.rodata` 里任意子串，脚本会先把命中的 vaddr 全部列出来。

局限
----
* 只认 `adrp+add` 形态；`adrp+ldr`（GOT / 指针表）与 `movz+movk`（字面量地址）不覆盖；
* 对 .ko 需要先 `llvm-objdump -dr` 才有重定位信息，本脚本只做原型匹配，不解重定位。
"""

from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys

OBJDUMP = ("/Applications/Xcode.app/Contents/Developer/Toolchains/"
           "XcodeDefault.xctoolchain/usr/bin/llvm-objdump")


def load_segments(path: str):
    """返回 [(file_off, vaddr, filesz)]，用于 文件偏移 ↔ 虚拟地址 换算。"""
    d = open(path, "rb").read()
    if d[:4] != b"\x7fELF":
        sys.exit(f"{path} 不是 ELF")
    e_phoff = struct.unpack_from("<Q", d, 0x20)[0]
    e_phentsize = struct.unpack_from("<H", d, 0x36)[0]
    e_phnum = struct.unpack_from("<H", d, 0x38)[0]
    segs = []
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        typ, _flags, off, vaddr, _paddr, filesz, _memsz, _align = \
            struct.unpack_from("<IIQQQQQQ", d, o)
        if typ == 1 and filesz:
            segs.append((off, vaddr, filesz))
    return d, segs


def f2v(segs, off: int):
    for o, v, s in segs:
        if o <= off < o + s:
            return v + (off - o)
    return None


def find_strings(d, segs, needle: str):
    nb = needle.encode()
    out = []
    i = d.find(nb)
    while i >= 0:
        v = f2v(segs, i)
        if v is not None:
            out.append((i, v))
        i = d.find(nb, i + 1)
    return out


ADDR_RE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\S+)\s*(.*)$")
ADRP_RE = re.compile(r"adrp\s+x(\d+), 0x([0-9a-f]+)")
ADD_RE = re.compile(r"add\s+x(\d+), x(\d+), #0x([0-9a-f]+)")


def disassemble(path: str) -> str:
    return subprocess.run([OBJDUMP, "-d", "--print-imm-hex", path],
                          capture_output=True, text=True, check=True).stdout


def xrefs(dis: str, targets: dict):
    reg = {}
    hits = {}
    for ln in dis.splitlines():
        m = ADDR_RE.match(ln)
        if not m:
            continue
        pc = int(m.group(1), 16)
        ins, ops = m.group(3), m.group(4)
        a = ADRP_RE.match(ins + " " + ops)
        if a:
            reg[a.group(1)] = int(a.group(2), 16)
            continue
        d = ADD_RE.match(ins + " " + ops)
        if d:
            rd, rn, imm = d.group(1), d.group(2), int(d.group(3), 16)
            if rn in reg:
                v = reg[rn] + imm
                if v in targets:
                    hits.setdefault(v, []).append(pc)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="AArch64 ELF 字符串 xref")
    ap.add_argument("elf")
    ap.add_argument("needle")
    ap.add_argument("--ctx", type=int, default=24, help="上下文行数（正负各 N 行）")
    ap.add_argument("--dis", default=None, help="缓存的反汇编文件（可选）")
    a = ap.parse_args()

    d, segs = load_segments(a.elf)
    found = find_strings(d, segs, a.needle)
    if not found:
        print(f"[miss] {a.needle!r} 不在 {a.elf} 的任何一个 PT_LOAD 段里")
        return 1
    print(f"[str ] {a.needle!r}: {len(found)} 处")
    for off, v in found:
        print(f"       file=0x{off:x}  vaddr=0x{v:x}")

    dis = open(a.dis).read() if a.dis else disassemble(a.elf)
    targets = {v: a.needle for _o, v in found}
    hits = xrefs(dis, targets)
    if not hits:
        print("[xref] 0 —— 没有 adrp+add 引用（可能是 adrp+ldr 取指针、或字面量地址）")
        return 0
    lines = dis.splitlines()
    for v, pcs in hits.items():
        print(f"[xref] 0x{v:x} <- {len(pcs)} 处: " + ", ".join(f"0x{p:x}" for p in pcs))
        if a.ctx:
            idx = {int(ADDR_RE.match(l).group(1), 16): i
                   for i, l in enumerate(lines) if ADDR_RE.match(l)}
            for p in pcs:
                i = idx.get(p)
                if i is None:
                    continue
                print("       ---- context ----")
                for l in lines[max(0, i - a.ctx):i + a.ctx + 1]:
                    print("       " + l)
    return 0


if __name__ == "__main__":
    sys.exit(main())
