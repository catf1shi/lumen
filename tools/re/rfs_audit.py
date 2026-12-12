#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rfs_audit.py —— rfs1 / rfs2 squashfs 镜像的「带元数据」审计工具
================================================================================

为什么需要这个工具
------------------
仓库自带的 `tools/rfs1_image.py` / `tools/rfs2_image.py` 的 `list` 只打印
`dir|file  大小  路径`，**丢掉了 mode / uid / gid / 符号链接目标 / 设备号**，
而本任务（找配置注入点、执行入口、持久化路径）恰恰完全依赖这些字段：

* 哪些 `.sh` 有可执行位（`x` 位）→ 能否被执行；
* 哪些文件是符号链接、指向哪里（相对路径可劫持）→ rfs1 ↔ rfs2 的拼接结构；
* `/etc/passwd` / `/etc/shadow` / 配置文件属于谁 → 谁能改。

另外这两个脚本的 `dump-all` 有一个 bug：`cmd_dump_all()` 里调用的是
`open_image(args.outdir)`（把输出目录当镜像打开），所以 `dump-all` 必然失败。
本工具不依赖它们，自己实现带 mode 的完整导出。

用法
----
    # 富清单（mode/uid/gid/类型/大小/链接目标），可直接 diff
    python3 tools/re/rfs_audit.py manifest research/artifacts/ram/rfs1.image research/artifacts/rfs1_tree.txt

    # 完整解包（保留 mode 与符号链接；需要 root 才能 mknod 设备的会跳过并记录）
    python3 tools/re/rfs_audit.py extract research/artifacts/ram/rfs1.image /tmp/rfs1

    # 只查符号链接
    python3 tools/re/rfs_audit.py symlinks research/artifacts/ram/rfs2.image

    # 只查可执行位
    python3 tools/re/rfs_audit.py exec research/artifacts/ram/rfs1.image

    # 只查 setuid/setgid
    python3 tools/re/rfs_audit.py setuid research/artifacts/ram/rfs1.image

依赖：PySquashfsImage + python-lzo（用系统 python3，见 tools/re/rfs1_image.py 头部说明）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys

DEFAULT_IMAGES = {
    "rfs1": "research/artifacts/ram/rfs1.image",
    "rfs2": "research/artifacts/ram/rfs2.image",
}


def open_image(path: str):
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


def kind_of(f) -> str:
    if f.is_dir:
        return "d"
    if f.is_symlink:
        return "l"
    if f.is_char_device:
        return "c"
    if f.is_block_device:
        return "b"
    if f.is_fifo:
        return "p"
    if f.is_socket:
        return "s"
    return "-"


def mode_str(f) -> str:
    m = f.mode
    t = kind_of(f)
    bits = ""
    for shift in (6, 3, 0):
        bits += "r" if m & (4 << shift) else "-"
        bits += "w" if m & (2 << shift) else "-"
        if m & (1 << shift):
            bits += "s" if (shift == 6 and m & 0o4000) or (shift == 0 and m & 0o2000) else "x"
        else:
            bits += "S" if (shift == 6 and m & 0o4000) or (shift == 0 and m & 0o2000) else "-"
    return t + bits


def extra_of(f) -> str:
    if f.is_symlink:
        try:
            return " -> " + f.readlink()
        except Exception as e:  # pragma: no cover
            return f" -> <err {e}>"
    if f.is_char_device or f.is_block_device:
        return f" [{f.major},{f.minor}]"
    return ""


def iter_all(img):
    for f in img:
        yield f


def cmd_manifest(args) -> int:
    img = open_image(args.image)
    out = []
    for f in iter_all(img):
        out.append(
            f"{mode_str(f)} {f.uid:>5}:{f.gid:<5} {f.size:>9}  {f.path}{extra_of(f)}"
        )
    text = "\n".join(out) + "\n"
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
        print(f"{len(out)} 项 → {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def cmd_symlinks(args) -> int:
    img = open_image(args.image)
    n = 0
    for f in iter_all(img):
        if f.is_symlink:
            print(f"{mode_str(f)} {f.path} -> {f.readlink()}")
            n += 1
    print(f"\n共 {n} 个符号链接", file=sys.stderr)
    return 0


def cmd_exec(args) -> int:
    img = open_image(args.image)
    n = 0
    for f in iter_all(img):
        if f.is_file and (f.mode & 0o111):
            print(f"{mode_str(f)} {f.uid}:{f.gid} {f.size:>9}  {f.path}")
            n += 1
    print(f"\n共 {n} 个带可执行位的普通文件", file=sys.stderr)
    return 0


def cmd_setuid(args) -> int:
    img = open_image(args.image)
    n = 0
    for f in iter_all(img):
        if f.is_file and (f.mode & 0o6000):
            print(f"{mode_str(f)} {f.uid}:{f.gid} {f.size:>9}  {f.path}")
            n += 1
    print(f"\n共 {n} 个 setuid/setgid 文件", file=sys.stderr)
    return 0


def cmd_json(args) -> int:
    """机器可读清单（给后续脚本用）。"""
    img = open_image(args.image)
    rows = []
    for f in iter_all(img):
        row = {
            "path": f.path,
            "type": kind_of(f),
            "mode": f"{f.mode:04o}",
            "uid": f.uid,
            "gid": f.gid,
            "size": f.size,
            "mtime": f.time,
        }
        if f.is_symlink:
            row["target"] = f.readlink()
        if f.is_char_device or f.is_block_device:
            row["dev"] = [f.major, f.minor]
        rows.append(row)
    text = json.dumps(rows, indent=1, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(text + "\n")
        print(f"{len(rows)} 项 → {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


def cmd_extract(args) -> int:
    img = open_image(args.image)
    root = args.outdir
    os.makedirs(root, exist_ok=True)
    nfile = nlink = ndir = nskip = 0
    for f in iter_all(img):
        dest = os.path.join(root, f.path.lstrip("/"))
        try:
            if f.is_dir:
                os.makedirs(dest, exist_ok=True)
                ndir += 1
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if f.is_symlink:
                target = f.readlink()
                if os.path.lexists(dest):
                    os.remove(dest)
                os.symlink(target, dest)
                nlink += 1
                continue
            if f.is_char_device or f.is_block_device or f.is_fifo or f.is_socket:
                # 普通用户 mknod 会被拒；设备节点不影响静态分析，跳过即可
                nskip += 1
                continue
            data = f.read_bytes()
            with open(dest, "wb") as fh:
                fh.write(data)
            os.chmod(dest, f.mode & 0o7777)
            nfile += 1
        except Exception as e:  # pragma: no cover
            print(f"  跳过 {f.path}: {e}", file=sys.stderr)
            nskip += 1
    # 目录权限最后统一补（先建目录才能写文件）
    for f in iter_all(img):
        if f.is_dir:
            dest = os.path.join(root, f.path.lstrip("/"))
            try:
                os.chmod(dest, f.mode & 0o7777)
            except OSError:
                pass
    print(
        f"导出 {nfile} 文件 / {nlink} 链接 / {ndir} 目录，跳过 {nskip} → {root}",
        file=sys.stderr,
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="rfs1/rfs2 squashfs 元数据审计工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("manifest", help="带 mode/uid/gid 的富清单")
    p.add_argument("image")
    p.add_argument("out", nargs="?", default=None)
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("symlinks", help="列出所有符号链接及目标")
    p.add_argument("image")
    p.set_defaults(func=cmd_symlinks)

    p = sub.add_parser("exec", help="列出所有带可执行位的普通文件")
    p.add_argument("image")
    p.set_defaults(func=cmd_exec)

    p = sub.add_parser("setuid", help="列出 setuid/setgid 文件")
    p.add_argument("image")
    p.set_defaults(func=cmd_setuid)

    p = sub.add_parser("json", help="JSON 清单")
    p.add_argument("image")
    p.add_argument("out", nargs="?", default=None)
    p.set_defaults(func=cmd_json)

    p = sub.add_parser("extract", help="保留 mode 与符号链接地整树解包")
    p.add_argument("image")
    p.add_argument("outdir")
    p.set_defaults(func=cmd_extract)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
