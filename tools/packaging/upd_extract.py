#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""upd_extract.py —— 把一个 LUMIX UPD 包**全量**解成逐分区明文 + manifest。

和 `upd_decrypt.py` 的区别（也是它一直失败的原因）：
  目录里 `addr_a` 是**相对数据区**的偏移，真正的文件偏移是 `addr_a + 0x200`
  （docs/79 §三、docs/112 §二）。upd_decrypt.py 拿 `addr_a` 直接当文件偏移，
  所以对 flags=3 的分区永远对不上 h1。本工具按 `+0x200` 取数、用 h1 校验，
  解不出来就报错，不做"多配方试探"。

用法：
    python3 tools/upd_extract.py --upd firmware/S5m2_V37.bin \\
        --key <hex> --out work/dec_v37_full --jobs 6

    # 顺带把 program 里的内核 / 两个 rootfs 切出来
    python3 tools/upd_extract.py ... --carve

产物：
    <out>/00_boot.bin …            按目录索引命名的分区明文（空分区也保留 0 字节文件）
    <out>/manifest.csv / .json     索引/名字/flags/大小/地址/SHA-256/h1 校验结果
    <out>/carved/                  --carve 时：内核 Image、rfs1/rfs2 squashfs

速度：5 轮 AES 没有硬件加速（cryptography 只支持标准轮数），纯 Python 约 40 KB/s/核，
所以按分区并行（--jobs）。S5M2 全量 171 MB 在 6 核上约 10–15 分钟。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import struct
import sys
import time
from pathlib import Path
from multiprocessing import Pool

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging import aes_pure  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

DATA_OFF = 0x200          # 分区数据相对目录 addr 的固定偏移
EMPTY_SHA = hashlib.sha256(b"").hexdigest()


def _job(task):
    """解一个分区。task 必须是可 pickle 的简单元组（macOS 用 spawn）。"""
    path, off, size, flags, iv_hex, key_hex = task
    with open(path, "rb") as f:
        f.seek(off + DATA_OFF)
        blob = f.read(size)
    if len(blob) != size:
        raise RuntimeError(f"读不满：要 {size} 实际 {len(blob)}")
    if flags == 3:
        blob = bytes(aes_pure.cbc_decrypt(bytes.fromhex(key_hex), bytes.fromhex(iv_hex), blob, 5))
    return blob


def carve(program_path: Path, outdir: Path) -> None:
    """从解好的 program 里切内核与两份 squashfs（偏移来自存储表）。"""
    import gzip
    p = program_path.read_bytes()
    if len(p) < 0x100:
        print("  program 太短，跳过 carve")
        return
    entries = []
    for i in range(8):
        addr = struct.unpack_from("<Q", p, i * 0x20)[0]
        sector, count = struct.unpack_from("<II", p, i * 0x20 + 16)
        entries.append((addr, sector, count))
    outdir.mkdir(parents=True, exist_ok=True)

    # [3] 压缩内核，[4] DTB，[5] rfs1，[6] rfs2
    addr, sector, count = entries[3]
    blob = p[sector * 512:sector * 512 + count * 512]
    if blob[:2] == b"\x1f\x8b":
        img = gzip.decompress(blob)
        (outdir / "kernel_Image").write_bytes(img)
        print(f"  内核：压缩 {len(blob):,} B → Image {len(img):,} B")
    for name, idx in (("rfs1", 5), ("rfs2", 6)):
        addr, sector, count = entries[idx]
        blob = p[sector * 512:sector * 512 + count * 512]
        if blob[:4] != b"hsqs":
            print(f"  {name}: 不是 hsqs，跳过")
            continue
        used = struct.unpack_from("<Q", blob, 40)[0]
        (outdir / f"{name}.sqsh").write_bytes(blob[:used])
        print(f"  {name}: squashfs {used:,} B")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--upd", required=True, type=Path)
    ap.add_argument("--key", required=True, help="16 字节密钥 hex")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--carve", action="store_true", help="切出内核与 rfs1/rfs2")
    args = ap.parse_args(argv)

    key = bytes.fromhex(args.key)
    if len(key) != 16:
        print("密钥必须是 16 字节", file=sys.stderr)
        return 2

    buf = args.upd.read_bytes()
    _, table_off, count = find_table(buf)
    entries = parse_entries(buf, table_off, count)
    args.out.mkdir(parents=True, exist_ok=True)

    todo = [e for e in entries if e["size"] > 0]
    print(f"{args.upd.name}: {count} 项，非空 {len(todo)} 项，"
          f"合计 {sum(e['size'] for e in todo):,} B，{args.jobs} 进程")

    tasks = [(str(args.upd), e["off"], e["size"], e["flags"], e["aux16"], key.hex())
             for e in todo]
    t0 = time.time()
    results = {}
    with Pool(args.jobs) as pool:
        for e, blob in zip(todo, pool.imap(_job, tasks)):
            results[e["idx"]] = blob
            got = hashlib.sha256(blob).hexdigest()
            ok = got == e["h1"]
            print(f"  [{e['idx']:2}] {e['name']:14} {e['size']:>10,} B "
                  f"flags={e['flags']} h1={'OK' if ok else '★FAIL'}")
            if not ok:
                raise SystemExit(f"{e['name']}: h1 不符，密钥或偏移不对")
    dt = time.time() - t0

    rows = []
    for e in entries:
        idx = e["idx"]
        if e["size"] == 0:
            blob = b""
        else:
            blob = results[idx]
        fn = f"{idx:02d}_{e['name']}.bin"
        (args.out / fn).write_bytes(blob)
        sha = hashlib.sha256(blob).hexdigest()
        rows.append(dict(idx=idx, name=e["name"], flags=e["flags"], size=e["size"],
                         addr=hex(e["off"]), sha256=sha, h1=e["h1"],
                         h1_ok=sha == e["h1"], file=fn))

    with open(args.out / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (args.out / "manifest.json").write_text(
        json.dumps(dict(upd=str(args.upd), count=count, entries=rows),
                   ensure_ascii=False, indent=1), encoding="utf-8")

    bad = [r for r in rows if not r["h1_ok"]]
    print(f"\n写入 {len(rows)} 个文件 → {args.out}（{dt:.1f}s，{dt / max(1, len(todo)):.1f}s/分区）")
    print(f"h1 校验：{len(rows) - len(bad)}/{len(rows)} 通过" + (f"，失败 {len(bad)}" if bad else ""))

    if args.carve:
        prog = args.out / [r["file"] for r in rows if r["name"] == "program"][0]
        carve(prog, args.out / "carved")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
