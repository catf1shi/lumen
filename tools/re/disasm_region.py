#!/usr/bin/env python3
"""把裸二进制的一段包成最小 ELF，交给 llvm-objdump 反汇编。

macOS 自带的 objdump 不认 `-b binary`，所以反汇编固件片段需要一个
带正确虚拟地址的 ELF 外壳。这个脚本生成外壳并调用 llvm-objdump，
输出里保留了原始地址，便于和 monitor 读到的 PC 对照。

用法：
    tools/disasm_region.py artifacts/ram/rtos.bin \
        --base 0x40F926000 --start 0x40F9894C0 --end 0x40F989700
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile

EM_AARCH64 = 183
PT_LOAD = 1
PF_R, PF_X = 4, 1


def build_elf(data: bytes, vaddr: int) -> bytes:
    """单个 PT_LOAD + .text/.shstrtab 两个节区；llvm-objdump -d 需要节区表。"""
    ehsize, phentsize, phnum = 64, 56, 1
    data_off = ehsize + phentsize

    shstr = b"\x00.text\x00.shstrtab\x00"
    shstr_off = data_off + len(data)
    shoff = shstr_off + len(shstr)
    shnum = 3

    e_ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH",
        2, EM_AARCH64, 1,
        vaddr,            # e_entry
        ehsize + phentsize,  # e_phoff
        shoff,            # e_shoff
        0,                # e_flags
        ehsize, phentsize, phnum,
        64, shnum, 2,     # e_shentsize, e_shnum, e_shstrndx
    )
    phdr = struct.pack(
        "<IIQQQQQQ",
        PT_LOAD, PF_R | PF_X,
        data_off, vaddr, vaddr,
        len(data), len(data),
        0x1000,
    )

    def shdr(name_off, sh_type, flags, addr, offset, size, addralign):
        return struct.pack("<IIQQQQIIQQ",
                           name_off, sh_type, flags, addr, offset,
                           size, 0, 0, addralign, 0)

    sh_null = b"\x00" * 64
    sh_text = shdr(1, 1, 0x6, vaddr, data_off, len(data), 4)      # PROGBITS, AX
    sh_str = shdr(7, 3, 0, 0, shstr_off, len(shstr), 1)           # STRTAB

    return ehdr + phdr + data + shstr + sh_null + sh_text + sh_str


def find_llvm_objdump() -> str:
    cand = shutil.which("llvm-objdump")
    if cand:
        return cand
    xc = ("/Applications/Xcode.app/Contents/Developer/Toolchains/"
          "XcodeDefault.xctoolchain/usr/bin/llvm-objdump")
    if os.path.exists(xc):
        return xc
    sys.exit("找不到 llvm-objdump")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", help="裸二进制文件")
    ap.add_argument("--base", required=True, type=lambda s: int(s, 0),
                    help="文件偏移 0 对应的虚拟地址")
    ap.add_argument("--start", required=True, type=lambda s: int(s, 0))
    ap.add_argument("--end", required=True, type=lambda s: int(s, 0))
    ap.add_argument("--va-base", type=lambda s: int(s, 0), default=None,
                    help="反汇编时使用的虚拟基址；默认等于 --base。"
                         "当镜像按物理地址加载、但代码按更高 VA 运行时，"
                         "用它来让 ADRP/分支目标算对")
    a = ap.parse_args()
    if a.va_base is None:
        a.va_base = a.base

    blob = open(a.image, "rb").read()
    lo, hi = a.start - a.base, a.end - a.base
    if lo < 0 or hi > len(blob) or hi <= lo:
        sys.exit(f"范围越界：文件 {len(blob):#x} 字节，"
                 f"请求 [{lo:#x}, {hi:#x})")

    elf = build_elf(blob[lo:hi], a.va_base + lo)
    with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
        f.write(elf)
        path = f.name
    try:
        out = subprocess.run(
            [find_llvm_objdump(), "-d", "--no-show-raw-insn", path],
            capture_output=True, text=True)
        text = out.stdout
        # 去掉 llvm-objdump 的文件头，只留指令行
        import re
        for line in text.splitlines():
            if re.match(r"^\s*[0-9a-f]+:", line):
                print(line[:110])
        if out.returncode != 0:
            print(out.stderr[:400], file=sys.stderr)
    finally:
        os.unlink(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
