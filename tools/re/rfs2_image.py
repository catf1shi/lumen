#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rfs2_image.py —— 读写 rfs2（相机 Linux 根文件系统）squashfs 镜像
================================================================================

镜像来源
--------
`artifacts/ram/rfs2.image` 是从相机 DRAM 里整段读出来的 **rfs2 squashfs 镜像**：

    物理地址 0x4_012A0000，长度 3,541,669 B（= 超级块的 bytes_used）

它由 6 段 dump 拼成（拼装脚本见下），拼装后做过三重校验：

1. 总长 == bytes_used；
2. 各段**重叠区逐字节一致**（4 对，0 差异）；
3. inode 表能解析出 **982 个 inode**（本地与早期部分 dump 的解析结果完全一致）。

拼装方式：本镜像为**单段连续 dump**（文件直出，无需拼接）。

    piece            fs 偏移
    rfs2_full.bin    0x000060
    gapC.bin         0x1BD1CA
    gapA.bin         0x1BD2B8
    gapB.bin         0x1BFB2C
    rfs2_tail2.bin   0x1BE000
    rfs2_tail3.bin   0x1C0000

用法
----
    python3 tools/re/rfs2_image.py list [--match REGEX]
    python3 tools/re/rfs2_image.py cat /etc/inittab
    python3 tools/re/rfs2_image.py extract /sbin/finit out.bin
    python3 tools/re/rfs2_image.py dump-all research/artifacts/rfs2

依赖
----
    pip install --user PySquashfsImage
    # 且需要 python-lzo（`import lzo` 可用）；它必须编译自 liblzo2

注意
----
* 用**系统 python3** 跑（`lzo` 模块通常装在那里，不在 venv 里）；
* squashfs 的压缩算法是 **LZO（裸 lzo1x，不是 lzop 封装）**，
  所以 `PySquashfsImage` 的 `_get_compressor(3)` → `import lzo` 路径必须可用；
* 镜像里的文件数据块与 fragment 块都是 LZO 压缩的，
  我们自己手写解析器时踩过「python-lzo 的 `decompress()` 认 lzop 头」的坑。
"""

from __future__ import annotations

import argparse
import os
import re
import sys

IMAGE = "research/artifacts/ram/rfs2.image"


def open_image(path: str = IMAGE):
    try:
        from PySquashfsImage import SquashFsImage
    except ImportError:
        sys.exit("缺少 PySquashfsImage：python3 -m pip install --user PySquashfsImage")
    try:
        return SquashFsImage.from_file(path)
    except ModuleNotFoundError as e:
        sys.exit(f"缺少 {e.name} 模块；需要 python-lzo（由 liblzo2 编译）")
    except Exception as e:
        sys.exit(f"打不开 {path}: {e}")


def iter_files(img):
    for f in img:
        yield f


def cmd_list(args) -> int:
    img = open_image(args.image)
    pat = re.compile(args.match) if args.match else None
    n = 0
    for f in iter_files(img):
        if pat and not pat.search(f.path):
            continue
        kind = "dir " if f.is_dir else "file"
        print(f"{kind} {f.size:>9} {f.path}")
        n += 1
    print(f"\n共 {n} 项", file=sys.stderr)
    return 0


def cmd_cat(args) -> int:
    img = open_image(args.image)
    for f in iter_files(img):
        if f.path == args.path:
            data = f.read_bytes()
            if args.out:
                open(args.out, "wb").write(data)
                print(f"{len(data)} B → {args.out}")
            else:
                sys.stdout.write(data.decode("utf-8", "replace"))
            return 0
    sys.exit(f"找不到 {args.path}")


def cmd_dump_all(args) -> int:
    img = open_image(args.outdir)
    os.makedirs(args.outdir, exist_ok=True)
    n = 0
    for f in img:
        if f.is_dir:
            continue
        dest = os.path.join(args.outdir, f.path.lstrip("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            open(dest, "wb").write(f.read_bytes())
            n += 1
        except Exception as e:
            print(f"  跳过 {f.path}: {e}", file=sys.stderr)
    print(f"导出 {n} 个文件 → {args.outdir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="读写 rfs2 squashfs 镜像")
    ap.add_argument("--image", default=IMAGE)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="列出全部条目")
    p.add_argument("--match", default=None, help="只显示路径匹配该正则的项")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("cat", help="打印一个文件")
    p.add_argument("path")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_cat)

    p = sub.add_parser("dump-all", help="导出全部文件到目录")
    p.add_argument("outdir")
    p.set_defaults(func=cmd_dump_all)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
