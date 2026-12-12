#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nand_inject.py —— 把更新包的分区内容直接写进 NAND（跳过升级流程）

实测规律（已核对到 100%）：
  flash 上每个分区＝[16 字节载入头] + 明文[0x210:]
    · 有载入地址的分区，头是 'LOAD' + 0 + u64 addr
    · 没有的，头是全零
  `program` 的头恰好等于它自己的明文[0x200:0x210]，所以看起来像"从 0x200 开始"

做法：用产生这份 NAND 的那个包（--ref）按内容搜索反推每个分区的 flash 起点，
      写新内容时保留原 16 字节头，只替换明文[0x210:]。

用法：
  python3 tools/nand_inject.py --base nand.raw --ref pkg-made-it.bin \
      --package pkg-new.bin --key <hex> --out nand-new.raw --only program,postboot1_r
"""
from __future__ import annotations
import argparse, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging import aes_pure  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

PAGE, OOB = 2048, 64
RAW_PAGE = PAGE + OOB
PAGES = 64
BLOCK = PAGE * PAGES
RAW_BLOCK = RAW_PAGE * PAGES
HEAD = 0x210          # 明文里"数据"起点（前 16 字节是 flash 载入头）


def logical_blocks(raw: bytes) -> dict[int, int]:
    out = {}
    for phys in range(len(raw) // RAW_BLOCK):
        start = phys * RAW_BLOCK
        for page in (start, start + RAW_PAGE):
            spare = raw[page + PAGE:page + RAW_PAGE]
            if spare[:3] == b"\xff\xff\x00" and spare[5] != 0xFF:
                out[int.from_bytes(spare[3:5], "big")] = start
                break
    return out


def plain(d: bytes, e, key: bytes) -> bytes:
    blob = d[e["off"]:e["off"] + e["size"]]
    return (aes_pure.cbc_decrypt(key, bytes.fromhex(e["aux16"]), blob, 5)
            if e["flags"] == 3 else bytes(blob))


def read_flash(raw: bytes, blocks: dict[int, int]) -> bytearray:
    n = max(blocks) + 1
    buf = bytearray(n * BLOCK)
    for lb, start in blocks.items():
        for p in range(PAGES):
            buf[lb * BLOCK + p * PAGE: lb * BLOCK + (p + 1) * PAGE] = \
                raw[start + p * RAW_PAGE: start + p * RAW_PAGE + PAGE]
    return buf


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--ref", type=Path, required=True)
    ap.add_argument("--package", type=Path, required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)

    key = bytes.fromhex(args.key)
    raw = bytearray(args.base.read_bytes())
    blocks = logical_blocks(bytes(raw))
    buf = read_flash(bytes(raw), blocks)
    print(f"基准 NAND：逻辑块 {len(blocks)}，数据区 {len(buf):,} B")

    ref = args.ref.read_bytes()
    _, tr, cr = find_table(ref)
    refs = {e["idx"]: e for e in parse_entries(ref, tr, cr) if e["size"] > 0}

    d = args.package.read_bytes()
    _, tp, cp = find_table(d)
    ents = [e for e in parse_entries(d, tp, cp) if e["size"] > 0]
    only = {x for x in args.only.split(",") if x}

    for e in ents:
        if only and e["name"] not in only:
            continue
        r = refs.get(e["idx"])
        if not r:
            print(f"  ⚠ 跳过 {e['name']}#{e['idx']}：参考包无此项")
            continue
        rpt = plain(ref, r, key)
        # 选一个"够随机"的 64 字节窗口当签名（避免全零段误命中）
        w = HEAD
        while w + 64 <= len(rpt):
            cand = rpt[w:w + 64]
            if cand.count(0) < 16:
                break
            w += 0x200
        else:
            print(f"  ⚠ 跳过 {e['name']}#{e['idx']}：找不到可用签名")
            continue
        sig = rpt[w:w + 64]
        pos = buf.find(sig)
        if pos < 0:
            print(f"  ⚠ 跳过 {e['name']}#{e['idx']}：未在 NAND 中定位")
            continue
        # 数据在 flash+16 起；签名在明文 w 处
        flash = pos - (w - HEAD) - 16
        tag = bytes(buf[flash:flash + 16])
        pt = plain(d, e, key)
        data = pt[HEAD:]
        dst = flash + 16
        for k in range(0, len(data), BLOCK):
            chunk = data[k:k + BLOCK]
            buf[dst + k: dst + k + len(chunk)] = chunk
        print(f"  {e['name']:16s} idx={e['idx']:2d} flash={flash:#x} "
              f"头={tag[:8].hex()} 写入 {len(data):,} B")

    for lb, start in blocks.items():
        for p in range(PAGES):
            off = lb * BLOCK + p * PAGE
            raw[start + p * RAW_PAGE: start + p * RAW_PAGE + PAGE] = buf[off:off + PAGE]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(raw)
    print(f"写出 {args.out}  {len(raw):,} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
