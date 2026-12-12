#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rebuild_program.py —— 在 program 明文里打补丁并重加密（docs/102）

保留第一个密文块不动，从被改动的块起重新做 CBC 加密：
    C_i = E_key(P_i XOR C_{i-1})  (i >= start_block)
这样未知的首块明文根本不用碰，机身解密出来的 P_0 仍是原值。

用法：
    python3 tools/packaging/rebuild_program.py --stock firmware/S5m2_V37.bin \
        --out work/build/program-marked.bin --marker LUMIX-MARK-4K60!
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


def resolve_key(key_arg: str) -> bytes:
    raw = (key_arg or os.environ.get("S5M2_AES_KEY", "") or os.environ.get("LUMIX_KEY_HEX", "")).strip()
    if not raw and DEFAULT_KEY_FILE.is_file():
        raw = DEFAULT_KEY_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        raise SystemExit(f"缺少密钥：请传 --key、设置 S5M2_AES_KEY 或放到 {DEFAULT_KEY_FILE}")
    return bytes.fromhex(raw)


def load_entry(path: Path, name: str = "program"):
    data = path.read_bytes()
    _, table_off, count = find_table(data)
    for e in parse_entries(data, table_off, count):
        if e["name"] == name and e["size"] > 0:
            off = e["off"]
            return data[off:off + e["size"]], bytes.fromhex(e["aux16"]), e
    raise SystemExit(f"找不到分区 {name}")


def patch_and_encrypt(ct: bytes, iv: bytes, patches: list[tuple[int, bytes]], key: bytes):
    """patches: [(offset, bytes)]，offset 必须 >= 16。返回 (new_ct, new_pt)。"""
    if not patches:
        raise SystemExit("没有补丁")
    low = min(o for o, _ in patches)
    if low < 16:
        raise SystemExit("补丁不能落在第一个 16 字节块（该块明文未知）")
    pt = bytearray(aes_pure.cbc_decrypt(key, iv, ct, 5))
    for off, blob in patches:
        pt[off:off + len(blob)] = blob

    start_block = (low // 16)  # 从包含补丁的块开始重算
    chunk_blocks = 65536  # 1 MiB 一次，CBC 链在块间自然衔接
    out = bytearray(ct)
    prev = ct[(start_block - 1) * 16:start_block * 16]
    b = start_block
    total = len(ct) // 16
    while b < total:
        e = min(b + chunk_blocks, total)
        plain = bytes(pt[b * 16:e * 16])
        enc = aes_pure.cbc_encrypt(key, prev, plain, 5)
        out[b * 16:e * 16] = enc
        prev = enc[-16:]
        b = e
    # 往返校验
    back = aes_pure.cbc_decrypt(key, iv, bytes(out), 5)
    if bytes(back) != bytes(pt):
        raise SystemExit("往返校验失败")
    return bytes(out), bytes(pt)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--marker", default="LUMIX-MARK-4K60!")
    ap.add_argument("--key", default="", help="32-hex S5M2 AES-5 载荷密钥（默认读取 research/keys/KEY_DC-S5M2.txt）")
    ap.add_argument("--offset", type=lambda s: int(s, 0), default=0x1000,
                    help="写入偏移，必须落在填充区（默认 0x1000）")
    args = ap.parse_args(argv)

    key = resolve_key(args.key)
    ct, iv, entry = load_entry(args.stock)
    pt = aes_pure.cbc_decrypt(key, iv, ct, 5)
    region = pt[args.offset:args.offset + len(args.marker)]
    if any(region):
        raise SystemExit(f"偏移 {args.offset:#x} 不是填充区：{region.hex()}")

    new_ct, new_pt = patch_and_encrypt(ct, iv, [(args.offset, args.marker.encode())], key)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(new_ct)
    print(f"program {len(ct):,} B，补丁 @ {args.offset:#x} = {args.marker!r}")
    print(f"新密文 sha256 = {hashlib.sha256(new_ct).hexdigest()[:16]}")
    print(f"新明文 sha256 = {hashlib.sha256(new_pt).hexdigest()[:16]}（写进 `--out` 的是密文）")
    args.out.with_suffix(".h1").write_text(hashlib.sha256(new_pt).hexdigest() + "\n")
    print(f"明文哈希已存 {args.out.with_suffix('.h1')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
