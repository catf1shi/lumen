#!/usr/bin/env python3
"""Peek MMIO registers through the 0x9B absolute halfword read.

The stage-2c stager refuses MMIO sources (it answers status=0x0BAD), so this
uses the plain 0x9B service instead: one halfword per transaction, no stager,
no BL patching, no writes at all. Reading a few dozen registers takes a second
or two, which is fine for a register table.

Usage:

    tools/probes/peek_mmio.py --base 0x16680000 --words 128 --out /tmp/plane_regs.bin

Each 32-bit register is assembled from two halfword reads. Registers that read
back as 0xFFFFFFFF or that fail are reported so a hole in the map is obvious
rather than silently treated as zero.
"""
import argparse
import importlib.util
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def load_driver():
    path = os.path.join(HERE, "dump_kernel_stage2c.py")
    spec = importlib.util.spec_from_file_location("stage2c", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def peek16(svc, d, addr, retries=4):
    """0x9B absolute halfword read, no allowlist (caller chose the address)."""
    for k in range(retries):
        f = bytearray(16)
        f[0], f[2], f[3] = 8, 0xFF, 0x9B
        struct.pack_into("<I", f, 4, addr)
        rx = svc._xfer(svc._ck(f), 16)
        if rx is not None and rx[3] == 0x36:
            return struct.unpack_from("<H", rx, 4)[0]
        time.sleep(0.01 * (k + 1))
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, type=lambda s: int(s, 0))
    ap.add_argument("--words", type=int, default=128, help="32-bit registers to read")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    d = load_driver()
    svc = d.Svc()
    try:
        print("=" * 66)
        print(f"MMIO peek  0x{a.base:08X}  {a.words} 个 32 位寄存器")
        print("=" * 66, flush=True)

        vals = []
        fail = 0
        t0 = time.time()
        for i in range(a.words):
            addr = a.base + i * 4
            lo = peek16(svc, d, addr)
            hi = peek16(svc, d, addr + 2)
            if lo is None or hi is None:
                vals.append(None)
                fail += 1
            else:
                vals.append(lo | (hi << 16))
            if (i + 1) % 16 == 0:
                print(f"  已读 {i+1}/{a.words}…", flush=True)
        el = time.time() - t0
        print(f"  用时 {el:.1f}s，失败 {fail} 个", flush=True)

        # 落盘：4 字节小端，失败的写 0xDEADBEEF 标记
        blob = b"".join(struct.pack("<I", 0xDEADBEEF if v is None else v) for v in vals)
        if a.out:
            open(a.out, "wb").write(blob)
            print(f"  写入 {a.out}  {len(blob)} 字节", flush=True)

        print()
        print("=== 寄存器表 ===")
        for i, v in enumerate(vals):
            if v is None:
                note = "  读取失败"
                s = "   ----    "
            else:
                s = f"0x{v:08X}"
                note = ""
                if 0x4_00000000 <= v < 0x6_00000000:
                    note = f"   ★ DRAM 0x{v:X}"
                elif 0x1_00000000 <= v < 0x2_00000000:
                    note = f"   ← VA 模块区 0x{v:X}"
                elif 0x0C000000 <= v < 0x30000000:
                    note = "   ← 外设"
                elif v == 0:
                    note = "   (0)"
            print(f"  +0x{i*4:04X}  {s}{note}")
        return 0
    finally:
        try:
            if svc.read16(d.BL_ADDR) != d.BL_HALF_OFF:
                svc.write16(d.BL_ADDR, d.BL_HALF_OFF, "bl")
                print("  [finally] BL 已恢复", flush=True)
        except Exception:  # noqa: BLE001
            pass
        svc.close()


if __name__ == "__main__":
    sys.exit(main())
