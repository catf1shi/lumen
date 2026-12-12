#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_program_rfs1.py —— 把重打包的 rfs1 塞回 program 并重加密（docs/102 / M3）

- 区域必须等长：新镜像不足 0x361000 的用 0 填满，多余的拒绝；
- 只从改动块起重算 CBC，首块密文保持原样；
- 输出：新的 program 密文 + 明文 SHA-256（供目录 h1 用）。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging import aes_pure  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

DEFAULT_KEY_FILE = REPO / "research/keys/KEY_DC-S5M2.txt"
RFS1_OFFSET = 0x754E00
RFS1_REGION = 0x361000


def resolve_key(key_arg: str) -> bytes:
    raw = (key_arg or os.environ.get("S5M2_AES_KEY", "") or os.environ.get("LUMIX_KEY_HEX", "")).strip()
    if not raw and DEFAULT_KEY_FILE.is_file():
        raw = DEFAULT_KEY_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        raise SystemExit(f"缺少密钥：请传 --key、设置 S5M2_AES_KEY 或放到 {DEFAULT_KEY_FILE}")
    return bytes.fromhex(raw)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", type=Path, default=Path("firmware/S5m2_V37.bin"))
    ap.add_argument("--image", type=Path, action="append", required=True,
                    help="新的 squashfs（可重复，配合 --offset/--region 成对使用）")
    ap.add_argument("--out", type=Path, required=True, help="输出的 program 密文")
    ap.add_argument("--key", default="", help="32-hex S5M2 AES-5 载荷密钥（默认读取 research/keys/KEY_DC-S5M2.txt）")
    ap.add_argument("--offset", type=lambda s: int(s, 0), action="append")
    ap.add_argument("--region", type=lambda s: int(s, 0), action="append")
    args = ap.parse_args(argv)
    key = resolve_key(args.key)

    data = args.stock.read_bytes()
    _, table_off, count = find_table(data)
    entry = next(e for e in parse_entries(data, table_off, count)
                 if e["name"] == "program" and e["size"] > 0)
    ct = data[entry["off"]:entry["off"] + entry["size"]]
    iv = bytes.fromhex(entry["aux16"])

    offsets = args.offset or [RFS1_OFFSET]
    regions = args.region or [RFS1_REGION]
    if not (len(args.image) == len(offsets) == len(regions)):
        raise SystemExit("--image / --offset / --region 数量必须一致")

    pt = bytearray(aes_pure.cbc_decrypt(key, iv, ct, 5))
    for img_path, off, reg in zip(args.image, offsets, regions):
        image = img_path.read_bytes()
        if len(image) > reg:
            raise SystemExit(f"{img_path}: 镜像 {len(image):,} B 超过区域 {reg:,} B")
        print(f"{img_path.name}: {len(image):,} B @ {off:#x}，区域 {reg:,} B，填零 {reg - len(image):,} B")
        pt[off:off + reg] = image + b"\0" * (reg - len(image))

    start_block = min(o for o in offsets) // 16
    total = len(ct) // 16
    out = bytearray(ct)
    prev = ct[(start_block - 1) * 16:start_block * 16]
    b = start_block
    chunk = 65536
    while b < total:
        e = min(b + chunk, total)
        enc = aes_pure.cbc_encrypt(key, prev, bytes(pt[b * 16:e * 16]), 5)
        out[b * 16:e * 16] = enc
        prev = enc[-16:]
        b = e
        if (b // chunk) % 8 == 0:
            print(f"  重加密 {b * 16 / len(ct) * 100:5.1f}%", flush=True)

    back = aes_pure.cbc_decrypt(key, iv, bytes(out), 5)
    if bytes(back) != bytes(pt):
        raise SystemExit("往返校验失败")
    print("往返校验 OK")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(out)
    h1 = hashlib.sha256(bytes(pt)).hexdigest()
    args.out.with_suffix(".h1").write_text(h1 + "\n")
    print(f"写出 {args.out}  {len(out):,} B")
    print(f"明文 h1 = {h1[:16]}…（已存 .h1）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
