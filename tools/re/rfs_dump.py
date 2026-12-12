#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rfs_dump.py —— 把 rfs1/rfs2 squashfs 镜像整树导出（symlink 跳过，不报错）
================================================================================

为什么需要它
------------
`tools/rfs1_image.py dump-all` 目前有 bug：`cmd_dump_all()` 里写的是
`img = open_image(args.outdir)`（把输出目录当镜像打开），所以 dump-all 必失败。
本脚本只做一件事、做对。

用法
----
    python3 tools/rfs_dump.py artifacts/ram/rfs1.image work/sd/rfs1
    python3 tools/rfs_dump.py artifacts/ram/rfs2.image work/sd/rfs2

依赖：PySquashfsImage + python-lzo（与 tools/rfs1_image.py 相同）。
"""

from __future__ import annotations

import os
import sys

from PySquashfsImage import SquashFsImage


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    img_path, outdir = sys.argv[1], sys.argv[2]
    img = SquashFsImage.from_file(img_path)
    n = skipped = 0
    for f in img:
        if f.is_dir:
            continue
        dest = os.path.join(outdir, f.path.lstrip("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            open(dest, "wb").write(f.read_bytes())
            n += 1
        except Exception:
            skipped += 1        # symlink / device node：没有文件体，跳过
    print(f"{n} files -> {outdir}（{skipped} 个非普通文件跳过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
