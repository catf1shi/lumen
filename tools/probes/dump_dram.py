#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 stage 2c stager 从任意 DRAM 地址做小体量 dump。

和 `dump_kernel_stage2c.py` 是同一套机制（同一份 376 字节 stager、同一个
MB2 邮箱、同一个 256 KB 读窗口），区别只是**源地址可指定**：

    每轮：写 MB2(src, blocks) → 换入 stub → 你按一次快门 → stub 把
         最多 256 KB 搬进窗口 → 还原 stub → 0x5C 读回

所以：**每 256 KB 需要按一次快门**（单张拍摄），脚本会在每轮提示。

用法
----
    # 单个地址（默认 256 KB）
    python3 tools/probes/dump_dram.py 0x4_2D800000 0x40000

    # 一次跑多个目标（每个都各按快门）
    python3 tools/probes/dump_dram.py --dir research/artifacts/ram \\
        --target 0x4_C27E0000:0x40000 \\
        --target 0x4_2D800000:0x40000 \\
        --target 0x4_2C500000:0x40000

    # 只搬 64 KB 试通路
    python3 tools/probes/dump_dram.py --probe 0x4_C27E0000

    # 中断后用 --resume 接着搬（状态写在 <out>.state）
"""
from __future__ import annotations

import argparse
import hashlib
import math
import os
import struct
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dump_kernel_stage2c as K  # noqa: E402

DRAM_BASE = 0x4_00000000
DRAM_LIMIT = 0x5_00000000          # 36 位空间的合理上界（保守）


def parse_addr(text):
    return int(text.replace("_", ""), 0)


def parse_target(text):
    parts = text.split(":")
    if len(parts) not in (1, 2, 3):
        raise argparse.ArgumentTypeError("格式：ADDR[:SIZE[:OUT]]")
    addr = parse_addr(parts[0])
    size = parse_addr(parts[1]) if len(parts) > 1 and parts[1] else 4 * K.CHUNK
    out = parts[2] or None if len(parts) == 3 else None
    return addr, size, out


def summarize(path):
    data = open(path, "rb").read()
    if not data:
        print("  （空文件）")
        return
    nz = sum(1 for b in data if b)
    cnt = Counter(data)
    ent = -sum((c / len(data)) * math.log2(c / len(data)) for c in cnt.values())
    print(f"  大小        {len(data):,} 字节")
    print(f"  非零        {nz:,} ({100 * nz / len(data):.1f}%)")
    print(f"  字节熵      {ent:.2f} bit/byte")
    print(f"  SHA-256     {hashlib.sha256(data).hexdigest()}")
    print(f"  头 32 字节  {data[:32].hex(' ')}")
    ascii_head = "".join(chr(b) if 32 <= b < 127 else "." for b in data[:32])
    print(f"              {ascii_head}")
    for name, magic in (("JPEG", b"\xff\xd8\xff"), ("PNG", b"\x89PNG"),
                        ("gzip", b"\x1f\x8b\x08"), ("frame?", b"\x00\x00\x00\x00")):
        pos = data.find(magic)
        if pos >= 0:
            print(f"  发现 {name} 魔数 @+0x{pos:X}")


def install_with_retry(svc, blob, rounds=4):
    """写 stub 并多轮校验（0x9C 偶发写不进去，见 docs/87）。"""
    for rnd in range(1, rounds + 1):
        bad = []
        for off in range(0, len(blob), 2):
            want = struct.unpack_from("<H", blob, off)[0]
            got = svc.read16(K.STUB_BASE + off)
            if got != want:
                bad.append((off, want, got))
        if not bad:
            print(f"  ✅ stager 校验通过（第 {rnd} 轮）")
            return True
        print(f"  第 {rnd}/{rounds} 轮：{len(bad)} 处不符 "
              f"{[(hex(o), '%04X' % w, 'None' if g is None else '%04X' % g) for o, w, g in bad[:3]]}")
        for off, want, _got in bad:
            for _ in range(3):
                if svc.write16(K.STUB_BASE + off, want, "stub", retries=5):
                    break
                time.sleep(0.02)
        time.sleep(0.05)
    print("  ✗ 重试 4 轮仍不一致")
    return False


def dump_one(svc, addr, size, out_path, resume=False, validate=True):
    state_path = out_path + ".state"
    done = 0
    if resume and os.path.exists(state_path):
        done = int(open(state_path).read().strip() or "0")
        print(f"  续跑：已完成 {done} 轮")

    rounds = (size + K.WINDOW - 1) // K.WINDOW
    print(f"\n=== 目标 0x{addr:X}  {size:,} 字节（{rounds} 轮，每轮最多 256 KB）===")

    out = bytearray()
    if done and os.path.exists(out_path):
        out += open(out_path, "rb").read()[:done * K.WINDOW]

    for r in range(done, rounds):
        chunk_bytes = min(K.WINDOW, size - r * K.WINDOW)
        blocks = (chunk_bytes + K.CHUNK - 1) // K.CHUNK
        src = addr + r * K.WINDOW
        print(f"\n--- 第 {r + 1}/{rounds} 轮  src=0x{src:X}  {blocks} 块 "
              f"（{chunk_bytes:,} 字节）---")
        data = K.stage_once(svc, src, blocks)
        if data is None:
            print("  ✗ 本轮失败；用 --resume 继续")
            break
        out += data[:chunk_bytes]
        open(out_path, "wb").write(bytes(out))
        open(state_path, "w").write(str(r + 1))
        print(f"  ✅ 累计 {len(out):,}/{size:,} 字节")

    print(f"\n已写入 {out_path}（{len(out):,} 字节）")
    if validate and out:
        summarize(out_path)
    return len(out) >= size


def main():
    ap = argparse.ArgumentParser(
        description="从任意 DRAM 地址 dump（stage 2c，每 256 KB 需按一次快门）")
    ap.add_argument("addr", nargs="?", type=parse_addr, help="源地址，如 0x4_2D800000")
    ap.add_argument("size", nargs="?", type=parse_addr, default=4 * K.CHUNK,
                    help="字节数（默认 256 KB）")
    ap.add_argument("--target", action="append", type=parse_target, default=[],
                    metavar="ADDR[:SIZE[:OUT]]", help="可重复，一次跑多个目标")
    ap.add_argument("--dir", default="research/artifacts/ram", help="输出目录")
    ap.add_argument("--out", default=None, help="单目标时的输出文件名")
    ap.add_argument("--probe", action="store_true", help="只搬 64 KB 验证通路")
    ap.add_argument("--resume", action="store_true", help="从 .state 续跑")
    ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印计划，不碰相机")
    ap.add_argument("--summarize", metavar="FILE",
                    help="只分析已有 dump 文件（不碰相机）")
    a = ap.parse_args()

    if a.summarize:
        summarize(a.summarize)
        return 0

    targets = []
    if a.target:
        targets = [(t[0], t[1], t[2]) for t in a.target]
    elif a.addr is not None:
        targets = [(a.addr, a.size, a.out)]
    else:
        ap.error("需要一个地址，或用 --target 指定")

    if a.probe:
        targets = [(t[0], K.CHUNK, t[2]) for t in targets]

    for addr, size, _ in targets:
        if not (DRAM_BASE <= addr < DRAM_LIMIT):
            ap.error(f"0x{addr:X} 不在 DRAM 空间（0x4_00000000 起）——"
                     "外设区请用 dump5c.py，且先确认地址在 docs/67 白名单内")
        if addr + size > DRAM_LIMIT:
            ap.error(f"0x{addr:X} + {size:#x} 超出 DRAM 上界")
        if addr & 0xFFF:
            ap.error(f"0x{addr:X} 未按 4 KB 对齐 —— stager 会拒绝，"
                     f"请对齐到 0x{addr & ~0xFFF:X}")

    os.makedirs(a.dir, exist_ok=True)
    plan = []
    for addr, size, out in targets:
        path = out or os.path.join(a.dir, f"dram_{addr:09X}_{size:X}.bin")
        plan.append((addr, size, path))

    if a.dry_run:
        print("（dry-run，不访问相机）")
        for addr, size, path in plan:
            rounds = (size + K.WINDOW - 1) // K.WINDOW
            print(f"  0x{addr:X}  {size:,} 字节  {rounds} 轮  →  {path}")
        return 0

    print("=" * 70)
    print("DRAM dump —— stage 2c（每 256 KB 需要按一次快门）")
    print("=" * 70)
    for addr, size, path in plan:
        print(f"  0x{addr:X}  {size:,} 字节  →  {path}")
    total_rounds = sum((s + K.WINDOW - 1) // K.WINDOW for _, s, _ in plan)
    print(f"  合计 {total_rounds} 轮 → 需要按 {total_rounds} 次快门")

    blob = K.load_stub()
    svc = K.Svc()
    ok = True
    try:
        print("\n[前置检查]")
        cur = svc.read16(K.BL_ADDR)
        print(f"  BL 半字 @0x{K.BL_ADDR:08X} = "
              f"{('0x%04X' % cur) if cur is not None else 'None'}")
        if cur != K.BL_HALF_OFF:
            print(f"  ✗ 期望 0x{K.BL_HALF_OFF:04X} —— 相机不是原厂状态，拒绝继续")
            return 1
        # 窗口只读探测（0x9B，短超时）：确认窗口可读
        probe = svc.read16(K.STAGE)
        print(f"  窗口 0x{K.STAGE:08X} 可读(0x9B): "
              f"{('0x%04X ✅' % probe) if probe is not None else '❌'}")

        # 写入自检：先写 stub 首个半字，确认 0x9C 通路健康
        print("  写入自检...", end=" ", flush=True)
        probe_val = int.from_bytes(blob[:2], "little")
        if not svc.write16(K.STUB_BASE, probe_val, "stub"):
            print("❌ 0x9C 写不通 —— 相机状态不好，请重新进服务模式")
            return 1
        got = svc.read16(K.STUB_BASE)
        if got != probe_val:
            print(f"❌ 写进去读出 {got if got is None else hex(got)}，"
                  f"期望 0x{probe_val:04X}")
            return 1
        print("✅")

        if not install_with_retry(svc, blob):
            print("  ✗ stager 安装失败")
            return 1
        for addr, size, path in plan:
            try:
                ok &= dump_one(svc, addr, size, path, resume=a.resume,
                               validate=not a.no_validate)
            except EOFError:
                print("\n  ⚠ 等不到回车（非交互环境？）—— 中断本轮，BL 会还原")
                ok = False
                break
    except KeyboardInterrupt:
        print("\n中断；BL 会还原，下次加 --resume 接着搬")
        ok = False
    finally:
        try:
            if svc.read16(K.BL_ADDR) not in (K.BL_HALF_OFF, None):
                svc.write16(K.BL_ADDR, K.BL_HALF_OFF, "bl")
                print("  BL 已还原")
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠ 还原 BL 时出错：{exc}")
        svc.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
