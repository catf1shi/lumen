#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nand_boot_guard.py —— 刷入后从 NAND 回读证明「引导链没被覆盖」（docs/103 §5.2）

与 `tools/guards/boot_guard.py`（打包期）配对：这个工具在 **刷完之后** 读 NAND，
按逻辑块还原分区，逐项证明：

  B1 `01_loader1` 的 4 份物理冗余块（PB0–PB3）都等于包里的载荷；
     真机模式下必须等于 optA 桩的目录 h1（桩还在）。
  B2 NAND 的 MBR 块（逻辑块 0）与分区起始 LBA 在刷前刷后一致。
  B3 `05_program` 里的存储表 / U-Boot / Linux 内核 / DTB 逐字节未变。
  B4 列出刷前刷后真正变化的分区；任何「包内未声明」的变化给出警告，
     但不会把运行期写入（设置/历史/校准缓存）误判成事故。

判据：B1–B3 任一不通过 → 退出码 1，这份 NAND 不能拿去做冷启动验收。

用法
----
    python3 tools/guards/nand_boot_guard.py \
        --stock firmware/S5m2_V37.bin \
        --package work/build/pkg-lite50-optA.bin \
        --before work/evals/verify-bypass/v36/nandA.raw \
        --after  work/build/nand-50.raw --real-hardware
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util as ilu
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.guards import boot_guard  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

MBR_LBA_FIELD = 454          # MBR 里第一个分区的起始 LBA（u32）
BLOCK = 0x20000
RAW_BLOCK = 0x21000


def _nand_module():
    emu = ROOT / "s5m2-emulator/emulator/tools"
    sys.path.insert(0, str(emu))
    spec = ilu.spec_from_file_location("pnb", emu / "prepare-nand-boot.py")
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_lb(raw: bytes, blocks: dict, offset: int, size: int) -> bytes:
    """按逻辑块偏移读取任意区间（跨块时自动拼接，丢掉 OOB）。"""
    if size <= 0:
        return b""
    lb = offset // BLOCK
    last = (offset + size - 1) // BLOCK
    out = bytearray()
    for i in range(lb, last + 1):
        st = blocks.get(i)
        if st is None:
            raise ValueError(f"NAND 缺少逻辑块 {i:#x}")
        for p in range(st, st + RAW_BLOCK, 0x840):
            out += raw[p:p + 2048]
    s = offset - lb * BLOCK
    return bytes(out[s:s + size])


def loader1_copy(raw: bytes, physical_block: int) -> bytes:
    """PBn 的 64 个数据页拼成 128 KiB（docs/110：PB0–PB3 各一份）。"""
    st = physical_block * RAW_BLOCK
    out = bytearray()
    for p in range(st, st + RAW_BLOCK, 0x840):
        out += raw[p:p + 2048]
    return bytes(out)


def entries_of(pkg: bytes):
    _, table, count = find_table(pkg)
    return parse_entries(pkg, table, count)


def payload(pkg: bytes, e: dict) -> bytes:
    start = e["off"] + boot_guard.PAYLOAD_DELTA
    return pkg[start:start + e["size"]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="刷后 NAND 引导链校验（docs/103 §5.2）")
    ap.add_argument("--stock", type=Path, required=True, help="官方 UPD 包（算改动集合）")
    ap.add_argument("--package", type=Path, required=True, help="本次刷入的 UPD 包")
    ap.add_argument("--before", type=Path, required=True, help="刷前 NAND 原始镜像")
    ap.add_argument("--after", type=Path, required=True, help="刷后回读的 NAND 原始镜像")
    ap.add_argument("--real-hardware", action="store_true", help="按真机要求：loader1 必须 optA")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    pnb = _nand_module()
    stock = args.stock.read_bytes()
    pkg = args.package.read_bytes()
    before = args.before.read_bytes()
    after = args.after.read_bytes()
    if len(before) != len(after):
        raise SystemExit(f"NAND 大小不同：{len(before):,} != {len(after):,}")

    se, ne = entries_of(stock), entries_of(pkg)
    prog_n = next(e for e in ne if e["name"] == "program")
    changed = set()
    for s, n in zip(se, ne):
        if s["size"] and payload(stock, s) != payload(pkg, n):
            changed.add((s["name"], s["idx"]))

    bb, ab = pnb.logical_blocks(before), pnb.logical_blocks(after)
    problems, warnings, notes = [], [], []

    # ---- B1 loader1 ×4
    h1_dir = ne[1]["h1"]           # 目录 h1 = sha256(loader1 明文)，可直接对 NAND 比对
    copies = [loader1_copy(after, pb) for pb in range(4)]
    hashes = [hashlib.sha256(c).hexdigest() for c in copies]
    if len(set(hashes)) != 1:
        problems.append("PB0–PB3 四份 loader1 彼此不一致（冗余被写坏）")
    if h1_dir in boot_guard.OPTA_H1S:
        # 包内是 optA：NAND 四份都必须正好是这份桩，否则就是掉桩
        for pb, got in enumerate(hashes):
            if got != h1_dir:
                problems.append(f"PB{pb} 的 loader1 不是包内 optA 桩"
                                f"（NAND {got[:16]}… / 包内 {h1_dir[:16]}…）")
    elif hashes[0] != h1_dir:
        warnings.append(
            f"NAND 里的 loader1（{hashes[0][:16]}…）与包内官方 loader1"
            f"（{h1_dir[:16]}…）不同：可能是设备原厂版本，模拟器可接受；"
            "上真机前必须确认桩是否还在")
    real = args.real_hardware
    if real and h1_dir not in boot_guard.OPTA_H1S:
        problems.append("真机模式下包内 loader1 不是 optA 桩（会掉桩）")
    notes.append(f"loader1：4 份冗余一致，sha256={hashes[0][:16]}…"
                 f"（包内目录 h1 {h1_dir[:16]}…）")

    # ---- B2 MBR
    mbr_b = read_lb(before, bb, 0, BLOCK)
    mbr_a = read_lb(after, ab, 0, BLOCK)
    if mbr_b != mbr_a:
        problems.append("逻辑块 0（MBR / 分区表）在刷入后变了")
    lba_b = struct.unpack_from("<I", mbr_b, MBR_LBA_FIELD)[0]
    lba_a = struct.unpack_from("<I", mbr_a, MBR_LBA_FIELD)[0]
    if lba_b != lba_a:
        problems.append(f"MBR 首个分区起始 LBA 变化：{lba_b} → {lba_a}（分区被重排）")
    prog_start = lba_a * 512
    if prog_start % BLOCK:
        raise SystemExit(f"MBR 分区起点未按 128 KiB 对齐：{prog_start:#x}")
    notes.append(f"MBR：逻辑块 0 未变，首个分区 LBA={lba_a}（{prog_start:#x}）")

    # ---- B3 program 引导头
    prog_head = read_lb(before, bb, prog_start, 0x754C00)
    regions = boot_guard.program_boot_regions(prog_head)
    base = regions["base"]
    notes.append("program 引导区：" + "，".join(
        f"{n} {off:#x}+{size:#x}" for n, off, size in regions["regions"]))
    for name, off, size in regions["regions"]:
        a = read_lb(before, bb, prog_start + off, size)
        b = read_lb(after, ab, prog_start + off, size)
        if a != b:
            spans = boot_guard.diff_spans(a, b)
            problems.append(f"program 的 {name} 区被刷改（{off:#x}+{size:#x}，"
                            f"首段 {spans[0][0]:#x}）")

    # ---- B4 变化分区清单（对比逻辑内容，不是物理块）
    payload_base = prog_n["off"] + boot_guard.PAYLOAD_DELTA - prog_start  # payload→NAND
    rows = []
    for s, n in zip(se, ne):
        if s["size"] == 0 or s["name"] == "loader1":
            continue
        off = n["off"] + boot_guard.PAYLOAD_DELTA - payload_base
        try:
            a = read_lb(before, bb, off, n["size"])
            b = read_lb(after, ab, off, n["size"])
        except ValueError as exc:
            warnings.append(f"{n['name']}#{n['idx']} 无法读取：{exc}")
            continue
        if a != b:
            spans = boot_guard.diff_spans(a, b, limit=200)
            rows.append((n["idx"], n["name"], len(spans), spans[0][0], spans[-1][1]))
            if (n["name"], n["idx"]) not in changed:
                warnings.append(
                    f"{n['name']}#{n['idx']} 有变化但不在包内改动集合里"
                    f"（{len(spans)} 段，多为运行期写入，请人工确认）")
    missing = changed - {(n["name"], n["idx"]) for n in ne if n["size"]}
    for name, idx in sorted(missing):
        if name != "loader1":
            warnings.append(f"{name}#{idx} 声明要改，但 NAND 回读没看到变化")

    if not args.quiet:
        print(f"刷前：{args.before}   刷后：{args.after}")
        for note in notes:
            print(f"  · {note}")
        print("  变化分区（逻辑内容）：")
        if not rows:
            print("    （无）")
        for idx, name, segs, first, last in rows:
            mark = "包内" if (name, idx) in changed else "运行期"
            print(f"    {idx:2d} {name:<12} {mark}  {segs} 段  "
                  f"{first:#08x}..{last:#08x}")
        for w in warnings:
            print(f"  ⚠ {w}")

    if problems:
        print("\n✗ 引导链校验失败：")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\n✓ 引导链未被覆盖：loader1 四份冗余 / MBR / program 引导头（存储表+U-Boot+内核+DTB）"
          + ("；符合真机要求" if real else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
