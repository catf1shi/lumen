#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用自制 EL3 stager 在**正常模式**下读 MMIO 寄存器。

为什么需要它：服务模式下显示通路等外设是时钟门控的，用 0x9B 直接读会把
dispatcher 打死（见 docs/67）。而 stage 2c 的注入通道是在相机正常运行时
由快门触发、跑在 EL3 的代码 —— 那时外设是上电的。

本工具把原来的 376 字节 DRAM stager 换成等长的 **MMIO 版**
（`tools/probes/stage2c/stager_mmio_only.bin`，272 字节，协议兼容 MB2），
读到的寄存器值写进可读窗口 0x0FBC0000，再用 0x5C 取回。

    # 第 1 步：先拿一个已知可读的地址对拍（不碰显示通路）
    python3 tools/probes/mmiostager.py 0x0D152000 --words 1

    # 第 2 步：确认机制没问题后再读显示通路
    python3 tools/probes/mmiostager.py 0x16480000 --words 16 --out research/artifacts/periph/disp_16480000.bin

每次执行需要按一次快门（stub 由拍照路径上的 BL 换入触发）。
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dump_kernel_stage2c as K  # noqa: E402

STUB_FILE = os.path.join(HERE, "stage2c", "stager_mmio_only.bin")
MAX_WORDS = 16384         # stub 上限：16K 字 = 64 KiB 窗口


def load_stub():
    blob = open(STUB_FILE, "rb").read()
    if len(blob) > K.STUB_LEN:
        raise SystemExit(f"{STUB_FILE} 有 {len(blob)} 字节，超过 "
                         f"{K.STUB_LEN} 字节的槽位")
    return blob


def write_mb2(addr, words):
    """MB2: src(64) = addr, total = words, op = 3"""
    return (addr, words)


def install(svc, blob):
    print(f"  写入 MMIO stager {len(blob)} 字节到 0x{K.STUB_BASE:08X}")
    for off in range(0, len(blob), 2):
        v = struct.unpack_from("<H", blob, off)[0]
        if not svc.write16(K.STUB_BASE + off, v, "stub"):
            print(f"  ✗ 写失败 @+0x{off:X}")
            return False
    for rnd in range(1, 5):
        bad = []
        for off in range(0, len(blob), 2):
            want = struct.unpack_from("<H", blob, off)[0]
            got = svc.read16(K.STUB_BASE + off)
            if got != want:
                bad.append((off, want, got))
        if not bad:
            print(f"  ✅ stager 校验通过（第 {rnd} 轮）")
            return True
        print(f"  第 {rnd}/4 轮：{len(bad)} 处不符 "
              f"{[(hex(o), '%04X' % w, 'None' if g is None else '%04X' % g) for o, w, g in bad[:4]]}",
              flush=True)
        for off, want, _got in bad:
            for attempt in range(3):
                if svc.write16(K.STUB_BASE + off, want, "stub", retries=5):
                    break
                time.sleep(0.02)
        time.sleep(0.05)
    print("  ✗ 校验失败：重试 4 轮仍不一致")
    return False
    print("  ✅ stager 校验通过")
    return True


def set_request(svc, addr, words):
    regs = ((0x00, addr & 0xFFFFFFFF), (0x04, (addr >> 32) & 0xFFFFFFFF),
            (0x08, words), (0x10, 3))
    for off, val in regs:
        lo, hi = val & 0xFFFF, (val >> 16) & 0xFFFF
        what = "src" if off < 8 else ("total" if off == 8 else "op")
        if not svc.write16(K.MB2 + off, lo, what):
            print(f"  ✗ MB2 +0x{off:X} 写失败")
            return None
        if off < 8 and not svc.write16(K.MB2 + off + 2, hi, what):
            return None
    svc.write16(K.MB2 + 0x16, 0, "total")     # 清掉上一轮的状态字
    req = (svc.read16(K.MB2 + 0x0A) or 0) + 1
    if not svc.write16(K.MB2 + 0x0A, req, "req"):
        print("  ✗ req 写失败")
        return None
    return req


def do_request(svc, addr, words, out=None):
    """发一次请求、等快门、读回窗口。返回 (ok, data)。"""
    req = set_request(svc, addr, words)
    if req is None:
        return False, None
    if not svc.write16(K.BL_ADDR, K.BL_HALF_STUB, "bl"):
        print("  ✗ BL 换入失败")
        return False, None
    print()
    print(f"  ┌──────────────────────────────────────────────┐")
    print(f"  │  >>> 按一次快门（单张），然后回车             │")
    print(f"  │      本次读 {words} 字（{words*4} 字节）            │")
    print(f"  └──────────────────────────────────────────────┘")
    input("  拍完按 Enter... ")
    ok = False
    for _ in range(60):
        time.sleep(0.25)
        if svc.read16(K.MB2 + 0x0C) == req:
            ok = True
            break
    svc.write16(K.BL_ADDR, K.BL_HALF_OFF, "bl")
    if not ok:
        print(f"  ⚠ 未完成（done={svc.read16(K.MB2 + 0x0C)}，req={req}）")
        return False, None
    status = svc.read16(K.MB2 + 0x16)
    if status != 0:
        print(f"  ✗ stager 拒绝：status=0x{status:04X}")
        return False, None
    time.sleep(0.3)
    data = svc.read_window(words * 4, progress=False)
    if data is None:
        print("  ✗ 窗口读取失败")
        return False, None
    return True, data


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("addr", type=lambda s: int(s.replace("_", ""), 0))
    ap.add_argument("--words", type=int, default=1,
                    help=f"要读的 32 位寄存器个数（1..{MAX_WORDS}）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--ramp", action="store_true",
                    help="分段递增读：1 → 8 → 64 → 512 → 4096 → --words，"
                         "每段一次快门；某段失败就停（说明那段范围里有洞）")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if not (1 <= a.words <= MAX_WORDS):
        ap.error(f"--words 必须在 1..{MAX_WORDS}")
    if a.addr & 3:
        ap.error("地址必须 4 字节对齐")
    if a.addr >> 32:
        ap.error("地址必须落在 32 位空间")

    if a.dry_run:
        print("（dry-run）")
        print(f"  目标 0x{a.addr:08X}  {a.words} 字  ({a.words*4} 字节)")
        if a.ramp:
            steps = [s for s in (1, 64, 4096) if s <= a.words]
            if not steps or steps[-1] != a.words:
                steps.append(a.words)
            print(f"  分段：{steps}（每段一次快门）")
        print(f"  stager {STUB_FILE}")
        return 0

    blob = load_stub()
    svc = K.Svc()
    try:
        print("=" * 66)
        print(f"MMIO stager 读取  0x{a.addr:08X}  {a.words} 字")
        print("=" * 66, flush=True)

        cur = svc.read16(K.BL_ADDR)
        print(f"  BL 半字 @0x{K.BL_ADDR:08X} = "
              f"{('0x%04X' % cur) if cur is not None else 'None'}")
        if cur != K.BL_HALF_OFF:
            print("  ✗ 不是原厂状态，拒绝继续")
            return 1

        if not install(svc, blob):
            return 1

        if a.ramp:
            steps = [s for s in (1, 64, 4096) if s <= a.words]
            if not steps or steps[-1] != a.words:
                steps.append(a.words)
            print(f"  分段读取：{steps}")
            good = None
            for n in steps:
                print(f"\n--- 试读 {n} 字（{n*4} 字节）---")
                ok, data = do_request(svc, a.addr, n)
                if not ok:
                    print(f"  ✗ {n} 字这一步失败 —— 洞在前一段({good or 0})与本段({n})之间")
                    print("    如果相机挂了，拔电池；结论：表格里的地址可以读到 "
                          f"{(good or 0)*4} 字节为止")
                    return 1
                print(f"  ✅ {n} 字成功")
                good = n
                if a.out:
                    open(a.out, "wb").write(data)
            print(f"\n全部成功，最后一次 {good} 字已写入 {a.out or '(未保存)'}")
            return 0

        ok, data = do_request(svc, a.addr, a.words, a.out)
        if not ok:
            return 1
        print(f"\n  读回 {len(data)} 字节")
        for i in range(min(a.words, 32)):
            print(f"    +0x{i*4:04X}  0x{struct.unpack_from('<I', data, i*4)[0]:08X}")
        if a.out:
            open(a.out, "wb").write(data)
            print(f"  写入 {a.out}（{len(data)} 字节）")
        return 0
    finally:
        try:
            if svc.read16(K.BL_ADDR) not in (K.BL_HALF_OFF, None):
                svc.write16(K.BL_ADDR, K.BL_HALF_OFF, "bl")
                print("  BL 已还原")
        except Exception:  # noqa: BLE001
            pass
        svc.close()


if __name__ == "__main__":
    sys.exit(main())
