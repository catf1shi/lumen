#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s9_unpack.py —— 解密 S9 更新包并解出其中的 squashfs（rfs1 / rfs2）

用法：
    python3 tools/packaging/s9_unpack.py firmware/S9_V21.bin --outdir /tmp/s9-v21
"""
from __future__ import annotations
import argparse, os, struct, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging import aes_pure  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

DEFAULT_KEY_FILE = REPO / "research/keys/s9.txt"


def resolve_key(key_arg: str) -> bytes:
    raw = (key_arg or os.environ.get("S9_AES_KEY", "")).strip()
    if not raw and DEFAULT_KEY_FILE.is_file():
        raw = DEFAULT_KEY_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        raise SystemExit(f"缺少密钥：请传 --key、设置 S9_AES_KEY 或放到 {DEFAULT_KEY_FILE}")
    return bytes.fromhex(raw)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("package", type=Path)
    ap.add_argument("--outdir", type=Path, required=True)
    ap.add_argument("--key", default="", help="32-hex S9 AES-5 载荷密钥（默认读取 research/keys/s9.txt）")
    ap.add_argument("--part", default="program")
    args = ap.parse_args(argv)

    key = resolve_key(args.key)
    d = args.package.read_bytes()
    _, t, c = find_table(d)
    ents = parse_entries(d, t, c)
    e = next(x for x in ents if x["name"] == args.part and x["size"] > 0)
    ct = d[e["off"]:e["off"] + e["size"]]
    iv = bytes.fromhex(e["aux16"])
    pt = aes_pure.cbc_decrypt(key, iv, ct, 5)
    args.outdir.mkdir(parents=True, exist_ok=True)
    (args.outdir / f"{args.part}.bin").write_bytes(pt)
    print(f"{args.part}: {len(pt):,} B → {args.outdir / (args.part + '.bin')}")

    i = 0
    n = 0
    while True:
        i = pt.find(b"hsqs", i)
        if i < 0:
            break
        sb = pt[i:i + 96]
        try:
            block = struct.unpack_from("<I", sb, 12)[0]
            comp = struct.unpack_from("<H", sb, 20)[0]
            used = struct.unpack_from("<Q", sb, 40)[0]
        except struct.error:
            i += 1
            continue
        if not (1 <= block <= 1 << 20) or used == 0 or i + used > len(pt) or comp > 6:
            i += 1
            continue
        out = args.outdir / f"rfs{n + 1}-{i:#x}.img"
        out.write_bytes(pt[i:i + used])
        print(f"  squashfs @ {i:#x}: block={block} comp={comp} bytes_used={used:,} → {out}")
        n += 1
        i += used
    print(f"共 {n} 个 squashfs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
