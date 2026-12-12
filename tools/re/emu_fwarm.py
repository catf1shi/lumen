#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
emu_fwarm.py — 相机主核 ARM 固件的函数级仿真脚手架（Unicorn + Capstone）

为什么是 Unicorn 而不是 QEMU
--------------------------
QEMU 全系统仿真需要目标 SoC 的 machine model（DRAM 控制器 / GIC / 定时器 / UART /
IPCU 等）。Socionext Milbeaut SC2006A 上游 QEMU **没有** machine，
`qemu-system-aarch64 -M help | grep -i milbeaut` 为空；而且我们手上没有任何
解密后的整机镜像。函数级仿真只要「函数级明文 + 手工内存映射」，不需要外设。

2026-11-19 实测（原代 DC-S5 主核明文 program_0x86280000.bin，30,932,992 B）：
  * 头 16B = 70f09fe5b02f10ee032002e29f00a0e3，与第三方逆向文档逐字节一致
  * 入口 `ldr pc,[pc,#0x70]` 跳到物理 0x068F9A0C（= 文档记录的主核入口分支）
  * AES S-box @0x86F50454 = 63 7c 77 7b f2 6b 6f c5 …（一致）
  * memcpy @0x866C22B4 单函数完整仿真：100 B 正确复制，返回 dst+n
  → 结论：unicorn 函数级仿真可行且有效；整机 QEMU 那条路走不通。

用法
----
    # 只看反汇编
    python3 tools/emu_fwarm.py dump.bin --base 0x86280000 --at 0x866C22B4 --disasm 8

    # 跑函数：r0=dst r1=src r2=n，返回后打印 r0 与目标区
    python3 tools/emu_fwarm.py dump.bin --base 0x86280000 --at 0x866C22B4 \
        --set r0=0x0B000000,r1=0x0B100000,r2=0x100 \
        --fill 0x0B100000:0x100:pattern --verify 0x0B000000:0x100:pattern

要点（踩过的坑，务必遵守）
------------------------
1. **双映射**：代码按物理地址执行（0x06xxxxxx），而 literal / 只读数据按别名引用
   （0x86xxxxxx）。同一份镜像必须同时映射到两个基址，否则立刻读未映射。
2. **暂存区别放镜像内**：镜像自身占满一大段地址，scratch 用 0x0B000000、
   stack 用 0x0C000000 这类远离区。
3. **部分固件函数用 VFP 实现**（例：__aeabi_memclr），unicorn 会报
   UC_ERR_INSN_INVALID —— 需要用 Python 接管该函数，而不是硬跑。
4. **不能证明副作用**：仿真通过 ≠ 真机安全。任何写入动作仍要在真机上按
   「先读、再写、逐半字读回」的纪律走。

依赖：pip install unicorn capstone
"""
from __future__ import annotations

import argparse
import struct
import sys

DEFAULT_SCRATCH = 0x0B000000
DEFAULT_STACK = 0x0C000000
STACK_SIZE = 0x00400000

REGS = {
    "r0": "UC_ARM_REG_R0", "r1": "UC_ARM_REG_R1", "r2": "UC_ARM_REG_R2",
    "r3": "UC_ARM_REG_R3", "r4": "UC_ARM_REG_R4", "r5": "UC_ARM_REG_R5",
    "r6": "UC_ARM_REG_R6", "r7": "UC_ARM_REG_R7", "r8": "UC_ARM_REG_R8",
    "r9": "UC_ARM_REG_R9", "r10": "UC_ARM_REG_R10", "r11": "UC_ARM_REG_R11",
    "r12": "UC_ARM_REG_R12", "sp": "UC_ARM_REG_SP", "lr": "UC_ARM_REG_LR",
    "pc": "UC_ARM_REG_PC",
}


def need(mod: str, pkg: str):
    try:
        return __import__(mod)
    except ImportError:
        sys.exit(f"缺少依赖 {pkg}：pip install {pkg}")


def parse_kv(spec: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        k, _, v = item.partition("=")
        out[k.strip().lower()] = int(v, 0)
    return out


def parse_region(spec: str) -> tuple[int, int, str]:
    parts = spec.split(":")
    addr, size = int(parts[0], 0), int(parts[1], 0)
    kind = parts[2] if len(parts) > 2 else "zero"
    return addr, size, kind


def make_pattern(size: int) -> bytes:
    return bytes((i * 7 + 1) & 0xFF for i in range(size))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="主核 ARM 固件函数级仿真脚手架")
    ap.add_argument("image", help="解密后的固件镜像（如 program_0x86280000.bin）")
    ap.add_argument("--base", default="0x86280000", help="镜像的别名基址（默认 0x86280000）")
    ap.add_argument("--phys-base", default="0x06280000",
                    help="镜像的物理基址（默认 别名-0x80000000）")
    ap.add_argument("--at", required=True, help="要执行的函数地址（用别名，如 0x866C22B4）")
    ap.add_argument("--disasm", type=int, default=0, help="只反汇编 N 条后退出")
    ap.add_argument("--set", dest="sets", default="", help="初始寄存器 r0=0x..,r1=0x..")
    ap.add_argument("--fill", action="append", default=[],
                    help="预填内存 addr:size:pattern|zero")
    ap.add_argument("--verify", default="", help="跑完核对 addr:size:pattern")
    ap.add_argument("--count", type=int, default=2_000_000, help="最大指令数")
    ap.add_argument("--return-to", default=None, help="返回哨兵地址（默认 stack 顶）")
    args = ap.parse_args(argv)

    cs_mod = need("capstone", "capstone")
    uc_mod = need("unicorn", "unicorn")
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    import unicorn as U

    img = open(args.image, "rb").read()
    alias, phys = int(args.base, 0), int(args.phys_base, 0)
    entry = int(args.at, 0)

    def img_off(addr: int) -> int:
        """别名地址 -> 镜像内偏移"""
        return addr - alias

    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    if args.disasm:
        o = img_off(entry)
        if o < 0 or o >= len(img):
            sys.exit(f"地址 0x{entry:x} 不在镜像范围内")
        print(f"== 反汇编 @0x{entry:08x}（镜像偏移 0x{o:x}）==")
        for ins in md.disasm(img[o:o + args.disasm * 4 + 16], entry):
            print(f"  0x{ins.address:08x}  {ins.mnemonic:<10}{ins.op_str}")
            if ins.address >= entry + (args.disasm - 1) * 4:
                break
        return 0

    size = (len(img) + 0xFFFFF) & ~0xFFFFF
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(phys, size)
    mu.mem_map(alias, size)
    mu.mem_write(phys, img)
    mu.mem_write(alias, img)

    scratch_size = 0x00200000
    mu.mem_map(DEFAULT_SCRATCH, scratch_size)
    mu.mem_map(DEFAULT_STACK, STACK_SIZE)
    ret_sentinel = int(args.return_to, 0) if args.return_to else (DEFAULT_STACK + STACK_SIZE - 0x100)

    for spec in args.fill:
        addr, sz, kind = parse_region(spec)
        if addr < DEFAULT_SCRATCH or addr >= DEFAULT_SCRATCH + scratch_size:
            sys.exit("--fill 目前只支持 scratch 区内（0x%08x 起 2 MiB）" % DEFAULT_SCRATCH)
        mu.mem_write(addr, make_pattern(sz) if kind == "pattern" else b"\x00" * sz)

    regs = parse_kv(args.sets) if args.sets else {}
    r = getattr(U, "arm_const")
    for name, val in regs.items():
        if name not in REGS:
            sys.exit(f"未知寄存器 {name}")
        mu.reg_write(getattr(r, REGS[name]), val)
    mu.reg_write(getattr(r, "UC_ARM_REG_LR"), ret_sentinel)
    if "sp" not in regs:
        mu.reg_write(getattr(r, "UC_ARM_REG_SP"), DEFAULT_STACK + STACK_SIZE - 0x100)

    print(f"== 执行 @0x{entry:08x}（phys 0x{entry - (alias - phys):08x}），上限 {args.count} 条 ==")
    err = None
    try:
        mu.emu_start(entry, ret_sentinel, count=args.count)
    except U.UcError as e:
        err = e
    print("  结束:", "正常返回哨兵" if err is None else f"异常 {err}")
    print("  PC = 0x%08x" % mu.reg_read(getattr(r, "UC_ARM_REG_PC")))
    for name in ("r0", "r1", "r2", "r3"):
        print(f"  {name} = 0x{mu.reg_read(getattr(r, REGS[name])):08x}")

    ok = True
    if args.verify:
        addr, sz, kind = parse_region(args.verify)
        got = bytes(mu.mem_read(addr, sz))
        exp = make_pattern(sz) if kind == "pattern" else b"\x00" * sz
        ok = got == exp
        print(f"\n== 核对 0x{addr:08x} 长 {sz} ==")
        print(f"  符合预期: {ok}   前 16B: {got[:16].hex(' ')}")
    return 0 if ok and err is None else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
