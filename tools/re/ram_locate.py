#!/usr/bin/env python3
"""在未知布局的 RAM 转储里，用包内 h1 反查某个分区的明文镜像落在哪。

为什么需要它：DC-S5 的主核 program 镜像地址（0x86280000）在 S5M2 上一个都不能照搬。
与其先猜基址，不如把「一段 RAM」和「包内目录的明文 SHA-256」直接对上：
h1 是分区的**明文内容哈希**，所以只要这块明文真的在转储里，哈希一比就中，
不依赖地址表、不依赖密钥、不需要看懂代码。

适用条件：该分区在 RAM 里是**原样明文**（未解压、未重定位）。
  - ✅ program / loader / postboot* / osd* 这类「解密后直接装载」的镜像
  - ❌ compress_pr 这类「压缩态」分区（装载后会被解压，哈希必然对不上）

成本：窗口数 = 区域长度 / 对齐粒度；每个窗口哈希一次分区大小。
  例：4 GB 区域、1 MB 对齐、46.9 MB 分区 → 4096 窗 × 46.9 MB ≈ 192 GB 哈希 ≈ 2 分钟（单核）。

用法：
    # 看包里哪些分区适合拿来做定位（列名字/大小/h1）
    python3 tools/ram_locate.py --upd S5m2_V37.bin --list

    # 在转储里找 program（默认 64 KiB 对齐）
    python3 tools/ram_locate.py --upd S5m2_V37.bin --image dump.bin --partition program --align 0x10000

    # 大区域 + 多进程
    python3 tools/ram_locate.py --upd ... --image dump.bin --align 0x100000 --jobs 8

    # 自检（合成转储 + 合成包，不需要真实固件）
    python3 tools/ram_locate.py --selftest

只读本地文件，不联网、不接触设备。
"""
import argparse
import hashlib
import mmap
import os
import struct
import sys
import time

from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

_STATE = {}


def load_entries(upd_path):
    buf = open(upd_path, "rb").read()
    _, table_off, count = find_table(buf)
    return buf, parse_entries(buf, table_off, count)


def pick(entries, name):
    cand = [e for e in entries if e["flags"] == 3 and e["size"] > 0]
    if not cand:
        raise SystemExit("包里没有加密分区")
    if name:
        hit = [e for e in cand if e["name"] == name]
        if not hit:
            raise SystemExit(f"没有名为 {name} 的加密分区；可选：{', '.join(e['name'] for e in cand)}")
        return hit[0]
    hit = [e for e in cand if e["name"] == "program"]
    return hit[0] if hit else max(cand, key=lambda e: e["size"])


def windows(start, end, size, align):
    last = end - size
    if last < start:
        return
    off = start - (start % align)
    while off <= last:
        yield off
        off += align


def _init_worker(image_path, size, h1):
    f = open(image_path, "rb")
    _STATE["f"] = f
    _STATE["mm"] = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    _STATE["size"], _STATE["h1"] = size, h1


def _check(off):
    mm, size, h1 = _STATE["mm"], _STATE["size"], _STATE["h1"]
    view = memoryview(mm)[off:off + size]
    return off if hashlib.sha256(view).hexdigest() == h1 else None


def locate(image_path, e, align=0x10000, start=0, end=None, jobs=1, quiet=False):
    fsize = os.path.getsize(image_path)
    end = min(end if end is not None else fsize, fsize)
    if e["size"] > end - start:
        raise SystemExit(f"区域只有 {end - start:,} B，装不下 {e['name']}（{e['size']:,} B）")
    offs = list(windows(start, end, e["size"], align))
    if not offs:
        raise SystemExit("窗口数为 0：检查 --align / --start / --end")

    print(f"目标分区 : {e['name']}  {e['size']:,} B  h1={e['h1'][:16]}…")
    print(f"转储     : {image_path}  ({fsize:,} B)")
    print(f"扫描范围 : {start:#x}..{end:#x}  对齐 {align:#x}  窗口 {len(offs):,} 个"
          f"  预计哈希 {len(offs) * e['size'] / 1e9:.1f} GB")

    hits, t0 = [], time.time()
    if jobs > 1:
        import multiprocessing as mp
        ctx = mp.get_context("spawn" if sys.platform == "darwin" else "fork")
        with ctx.Pool(jobs, initializer=_init_worker,
                      initargs=(image_path, e["size"], e["h1"])) as pool:
            for i, r in enumerate(pool.imap_unordered(_check, offs, chunksize=8), 1):
                if r is not None:
                    hits.append(r)
                if not quiet and i % max(1, len(offs) // 10) == 0:
                    el = time.time() - t0
                    print(f"  ... {i}/{len(offs)} 窗口 / {el:.1f}s "
                          f"({i * e['size'] / 1e9 / max(el, 1e-9):.2f} GB/s)", flush=True)
    else:
        _init_worker(image_path, e["size"], e["h1"])
        for i, off in enumerate(offs, 1):
            r = _check(off)
            if r is not None:
                hits.append(r)
            if not quiet and (i % max(1, len(offs) // 10) == 0 or i == len(offs)):
                el = time.time() - t0
                print(f"  ... {i}/{len(offs)} 窗口 / {el:.1f}s "
                      f"({i * e['size'] / 1e9 / max(el, 1e-9):.2f} GB/s)", flush=True)

    el = time.time() - t0
    if not hits:
        print(f"\n未命中（{el:.1f}s）。可能原因：\n"
              f"  ① 该分区在 RAM 里不是原样明文（被压缩/解压/重定位）\n"
              f"  ② 扫描范围没覆盖到（换 --start/--end，或加大范围）\n"
              f"  ③ 基址不是 align 的整数倍（用 --align 0x1000 再跑一次）")
        return 1
    print(f"\n🎯 命中 {len(hits)} 处（{el:.1f}s）：")
    for off in hits:
        print(f"   转储偏移 {off:#x}（{off:,}）＝ 该镜像的起始位置")
        with open(image_path, "rb") as f:
            f.seek(off)
            print(f"   首 32 字节: {f.read(32).hex()}")
    if len(hits) > 1:
        print("   ⚠️ 多处命中说明转储里有重复副本（例如 A/B 双镜像或残留副本），需要按现场判断哪份是活动副本。")
    return 0


def selftest():
    import random
    rnd = random.Random(20261122)
    size = 3 * 1024 * 1024
    img = bytes(rnd.getrandbits(8) for _ in range(4096)) * (size // 4096)
    h1 = hashlib.sha256(img).hexdigest()
    dump = bytearray(rnd.getrandbits(8) for _ in range(8 * 1024 * 1024))
    at = 0x300000
    dump[at:at + size] = img

    entries = [dict(name="program", flags=3, off=0x800, size=size, h1=h1,
                    aux16="00" * 16, ram_hint=0)]
    buf = bytearray(0x800)
    buf[0:4] = b"UPD\x00"
    struct.pack_into("<I", buf, 4, 512)
    buf[0x0C:0x14] = b"MC8223\x00\x00"
    struct.pack_into("<I", buf, 0x2E8, 1)
    p = 0x2EC
    buf[p:p + 12] = b"program".ljust(12, b"\x00")
    struct.pack_into("<IIII", buf, p + 12, 0x800, size, 0, 3)
    buf[p + 28:p + 60] = bytes.fromhex(h1)
    buf[p + 60:p + 76] = b"\x00" * 16

    d = os.environ.get("TMPDIR") or "/tmp"
    f_upd, f_img = os.path.join(d, "selftest_locate_upd.bin"), os.path.join(d, "selftest_locate_ram.bin")
    open(f_upd, "wb").write(bytes(buf))
    open(f_img, "wb").write(bytes(dump))
    print(f"[selftest] 假包 {f_upd} / 假转储 {f_img}（镜像放在 {at:#x}）")
    e = dict(name="program", flags=3, off=0x800, size=size, h1=h1)
    rc = locate(f_img, e, align=0x10000, quiet=True)
    print("[selftest] " + ("PASS ✅（哈希定位链路通过）" if rc == 0 else "FAIL ❌"))
    return rc


def main():
    ap = argparse.ArgumentParser(description="用包内 h1 在 RAM 转储里定位分区明文镜像")
    ap.add_argument("--upd")
    ap.add_argument("--image")
    ap.add_argument("--partition", help="分区名（默认 program，否则取最大加密分区）")
    ap.add_argument("--align", default="0x10000")
    ap.add_argument("--start", default="0x0")
    ap.add_argument("--end", default=None)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--list", action="store_true", help="列出可定位的加密分区")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.upd:
        ap.error("需要 --upd（或用 --selftest）")
    _, entries = load_entries(args.upd)
    if args.list:
        cand = [e for e in entries if e["flags"] == 3 and e["size"] > 0]
        print(f"可定位的加密分区 {len(cand)} 个：")
        for e in sorted(cand, key=lambda x: -x["size"]):
            print(f"  {e['name']:16} {e['size']:>12,} B  h1={e['h1'][:16]}…")
        return 0
    if not args.image:
        ap.error("需要 --image")
    e = pick(entries, args.partition)
    return locate(args.image, e, int(args.align, 0), int(args.start, 0),
                  int(args.end, 0) if args.end else None, args.jobs)


if __name__ == "__main__":
    sys.exit(main())
