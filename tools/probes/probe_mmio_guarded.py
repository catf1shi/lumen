#!/usr/bin/env python3
"""高风险 MMIO 单点探测：先验链路 → 只读一次 → 再验链路。

只做 `0x9B` 半字读，**不写任何寄存器**（唯一会写的是 finally 里把 BL 半字
恢复原厂值 —— 如果它本来就不是原厂值）。

用途：`docs/67` 里没列进白名单的外设地址（例如 `0x16480000` 显示通路），
单次探测看它是否映射、是否会把 dispatcher 打死。

    python3 tools/probes/probe_mmio_guarded.py 0x16480000
    python3 tools/probes/probe_mmio_guarded.py 0x16480000 --words 4 --out /tmp/disp.bin

判定：
  - 健康检查失败 → 链路本来就不通，直接退出，**不碰目标地址**；
  - 目标读取失败/超时 → 报告「可能未映射或时钟门控」，并立刻再验链路；
  - 探测后链路断裂 → 说明该地址有风险，脚本会明确写出来。
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# docs/67 里已验证可读的地址，用来做前后健康检查
HEALTH = (0x0D152000, 0x0C851000, 0x1BA00200)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("addr", type=lambda s: int(s, 0))
    ap.add_argument("--words", type=int, default=1,
                    help="要读的 32 位寄存器个数（默认 1，先只探一个）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--good", type=lambda s: int(s, 0), action="append",
                    default=None, help="健康检查地址，可重复")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印计划，不碰相机")
    a = ap.parse_args()

    if a.dry_run:
        print("（dry-run，不访问相机）")
        print(f"  健康检查地址: {[hex(g) for g in (a.good or HEALTH)]}")
        print(f"  目标: 0x{a.addr:08X}，{a.words} 个 32 位寄存器")
        print(f"  输出: {a.out or '（不保存）'}")
        return 0

    d = load("stage2c", os.path.join(HERE, "dump_kernel_stage2c.py"))
    pm = load("peek_mmio", os.path.join(HERE, "peek_mmio.py"))
    goods = a.good or list(HEALTH)

    svc = d.Svc()
    try:
        print("=" * 66)
        print(f"受控探测  0x{a.addr:08X}  {a.words} 个 32 位寄存器（只读）")
        print("=" * 66, flush=True)

        print("\n[1/3] 链路健康检查（只读已验证地址）")
        healthy = 0
        for g in goods:
            v = pm.peek16(svc, d, g)
            print(f"  0x{g:08X} -> " + (f"0x{v:04X} ✅" if v is not None else "读取失败"))
            healthy += v is not None
        if not healthy:
            print("\n✗ 健康检查全部失败 —— 链路本身就不通，"
                  "不碰目标地址，请先重进服务模式")
            return 1
        print(f"  链路正常（{healthy}/{len(goods)}）")

        print(f"\n[2/3] 探测目标 0x{a.addr:08X}")
        print("      如果相机在这里卡死，只能拔电池；请知悉后再继续")
        vals = []
        for i in range(a.words):
            addr = a.addr + i * 4
            lo = pm.peek16(svc, d, addr)
            hi = pm.peek16(svc, d, addr + 2)
            if lo is None or hi is None:
                vals.append(None)
                print(f"  +0x{i*4:04X}  读取失败（可能未映射/时钟门控）")
                break
            v = lo | (hi << 16)
            vals.append(v)
            print(f"  +0x{i*4:04X}  0x{v:08X}")

        print("\n[3/3] 探测后再次健康检查")
        alive = 0
        for g in goods:
            v = pm.peek16(svc, d, g)
            alive += v is not None
        print(f"  链路存活 {alive}/{len(goods)}", flush=True)

        ok = [v for v in vals if v is not None]
        if a.out and ok:
            blob = b"".join(struct.pack("<I", v) for v in ok)
            open(a.out, "wb").write(blob)
            print(f"  写入 {a.out}（{len(blob)} 字节）")

        print("\n=== 判定 ===")
        if not ok:
            print("  目标地址读不到：很可能未映射或时钟门控 —— **不要批量读**")
        elif alive == 0:
            print("  读到了数据，但探测后链路死了 —— 这个地址有副作用，别再用")
        else:
            print("  ✅ 目标可读且链路存活，可以继续做更大范围的 dump")
        return 0 if ok else 2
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
