#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rfs1_extract.py —— 把 rfs1 squashfs 镜像完整导出为目录树 + 元数据清单
===============================================================================

用途
----
`tools/rfs1_image.py` 只做单文件读取；本脚本做**全量导出**，并保留 squashfs 里
最容易被忽略的元数据（这些往往比文件内容本身更有情报价值）：

* 文件类型（dir / file / symlink / char / block / fifo / socket）
* **权限位**（找 setuid/setgid、world-writable）
* uid / gid（squashfs 的 id 表只有 4 项，说明整棵树只用了 4 个 uid）
* mtime
* 符号链接的**目标**（rfs1 里 536 个条目是软链，指向 /mnt/rfs2/… 的跨分区布局）
* 字符/块设备节点的 **major:minor**（能反推相机用了哪些驱动）

输出
----
    <outdir>/                 真实文件树（软链按原样创建；设备节点只记录不创建）
    <outdir>.manifest.json    每个条目的完整元数据
    <outdir>.listing.txt      `类型 大小 权限 uid:gid 路径 -> 目标` 的文本清单

用法
----
    python3 tools/rfs1_extract.py                      # 默认导出到 artifacts/rfs1_full/
    python3 tools/rfs1_extract.py --outdir artifacts/rfs1_full
    python3 tools/rfs1_extract.py --list-only          # 只生成清单，不落文件

注意
----
* 用**系统 python3**（3.9）跑：`lzo` 与 `PySquashfsImage` 装在用户 site-packages，
  venv 里没有；
* 镜像压缩算法是 LZO（裸 lzo1x），`PySquashfsImage` 需要 `python-lzo` 才能解压；
* 导出的树里有大量厂商二进制，**不要提交进 git**（`.gitignore` 已排除 `artifacts/rfs1_full/`）。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys

DEFAULT_IMAGE = "artifacts/ram/rfs1.image"
DEFAULT_OUT = "artifacts/rfs1_full"


def kind_of(entry) -> str:
    if entry.is_dir:
        return "dir"
    if entry.is_symlink:
        return "symlink"
    if entry.is_char_device:
        return "char"
    if entry.is_block_device:
        return "block"
    if entry.is_fifo:
        return "fifo"
    if entry.is_socket:
        return "socket"
    return "file"


def perm_string(mode: int) -> str:
    """drwxr-xr-x 形式（只取低 12 位，含 setuid/setgid/sticky）。"""
    return stat.filemode(mode)


def raw_inode_times(path: str) -> dict[int, int]:
    """自己按 squashfs 4.0 结构扫 inode 表，返回 {inode_number: mtime}。

    为什么不用 PySquashfsImage 的 `entry.time`：它解 dir/symlink inode 时字段偏移是错的
    （同一镜像实测：普通文件全 0 是对的，但 symlink 只报出 73/269 个非零、dir 只报出 4/19 个）。
    这里直接解 `<u16 type, u16 mode, u16 uid, u16 guid, u32 mtime, u32 inode_number>` 头，
    并按类型跳过各自的变长部分。
    """
    import struct

    with open(path, "rb") as fh:
        d = fh.read()
    (_magic, _inodes, _mtime, block_size, _frags, _comp, _blog, _flags,
     _no_ids, _ma, _mi, _root, _used, _idt, _xtid, itab, dtab,
     _ftab, _lnk) = struct.unpack_from("<IIIIIHHHHHHQQQQQQQQ", d, 0)

    blocks = []
    off = itab
    while off < dtab:
        h = struct.unpack_from("<H", d, off)[0]
        size = h & 0x7FFF
        body = d[off + 2:off + 2 + size]
        if not h & 0x8000:  # 压缩的 metadata block
            import lzo
            body = lzo.decompress(body, False, 8192)
        blocks.append(body)
        off += 2 + size
    raw = b"".join(blocks)

    times: dict[int, int] = {}
    pos = 0
    while pos + 16 <= len(raw):
        t, _mode, _uid, _gid, mtime, inum = struct.unpack_from("<HHHHII", raw, pos)
        if t == 1:                                        # dir
            total = 16 + 16
        elif t == 8:                                      # ldir
            total = 16 + 24
        elif t == 2:                                      # file
            _sb, frag, _o, fsz = struct.unpack_from("<IIII", raw, pos + 16)
            nb = 0 if frag != 0xFFFFFFFF else (fsz + block_size - 1) // block_size
            total = 16 + 16 + 4 * nb
        elif t == 9:                                      # lreg
            _sb, fsz, _sp, _nl, frag, _o, _xa = struct.unpack_from(
                "<QQQIIII", raw, pos + 16)
            nb = 0 if frag != 0xFFFFFFFF else (fsz + block_size - 1) // block_size
            total = 16 + 40 + 4 * nb
        elif t == 3:                                      # symlink
            total = 16 + 8 + struct.unpack_from("<I", raw, pos + 20)[0]
        elif t == 10:                                     # lsymlink
            total = 16 + 12 + struct.unpack_from("<I", raw, pos + 20)[0]
        elif t in (4, 5, 6, 7):                           # blk/chr/fifo/sock
            total = 16 + 8
        elif t in (11, 12, 13, 14):                       # 扩展版
            total = 16 + 12
        else:
            break
        times[inum] = mtime
        pos += total
    return times


def majmin(inode):
    """从 squashfs 设备号还原 major:minor（Linux old dev 编码：major 12 位 / minor 20 位）。"""
    dev = getattr(inode, "device", None)
    if dev is None:
        return None
    return f"{(dev >> 8) & 0xFFF}:{dev & 0xFF | ((dev >> 12) & 0xFFF00)}"


def main() -> int:
    ap = argparse.ArgumentParser(description="导出 rfs1 squashfs 镜像")
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    ap.add_argument("--outdir", default=DEFAULT_OUT)
    ap.add_argument("--list-only", action="store_true", help="只生成清单，不写文件树")
    a = ap.parse_args()

    try:
        from PySquashfsImage import SquashFsImage
    except ImportError:
        sys.exit("缺少 PySquashfsImage：python3 -m pip install --user PySquashfsImage")

    try:
        img = SquashFsImage.from_file(a.image)
    except ModuleNotFoundError as e:
        sys.exit(f"缺少 {e.name} 模块；需要 python-lzo（由 liblzo2 编译）")

    if not a.list_only:
        if os.path.isdir(a.outdir) and not a.list_only:
            shutil.rmtree(a.outdir)
        os.makedirs(a.outdir, exist_ok=True)

    # 拿一份准确的 mtime 表（PySquashfsImage 的 entry.time 对 dir/symlink 不可靠）
    try:
        times = raw_inode_times(a.image)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ mtime 用原值（自解析失败：{exc}）", file=sys.stderr)
        times = {}

    entries = []
    lines = []
    nbytes = 0
    errs = []

    for e in img:
        k = kind_of(e)
        rec = {
            "path": e.path,
            "type": k,
            "mode": f"0o{e.mode & 0o7777:04o}",
            "perm": perm_string(e.mode),
            "uid": e.uid,
            "gid": e.gid,
            "mtime": times.get(e.inode.inode_number, int(e.time)),
        }
        target = None
        if k == "symlink":
            try:
                target = e.readlink()
            except Exception as exc:  # noqa: BLE001
                errs.append((e.path, f"readlink: {exc}"))
            rec["target"] = target
        elif k in ("char", "block"):
            rec["dev"] = majmin(e.inode)
        elif k == "file":
            rec["size"] = e.size
        else:
            rec["size"] = e.size

        dest = os.path.join(a.outdir, e.path.lstrip("/") or ".")

        if not a.list_only:
            try:
                if k == "dir":
                    os.makedirs(dest, exist_ok=True)
                elif k == "file":
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    data = e.read_bytes()
                    if len(data) != e.size:
                        errs.append((e.path, f"size {len(data)} != {e.size}"))
                    with open(dest, "wb") as fh:
                        fh.write(data)
                    nbytes += len(data)
                elif k == "symlink" and target is not None:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    if os.path.lexists(dest):
                        os.unlink(dest)
                    os.symlink(target, dest)
            except Exception as exc:  # noqa: BLE001
                errs.append((e.path, f"write: {exc}"))

        entries.append(rec)
        tgt = f" -> {target}" if target else ""
        dev = f" [{rec['dev']}]" if rec.get("dev") else ""
        size = rec.get("size", 0)
        lines.append(
            f"{k:<7} {size:>9} {rec['mode']} {e.uid}:{e.gid} {e.path}{tgt}{dev}"
        )

    listing = f"{a.outdir}.listing.txt"
    with open(listing, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    man = f"{a.outdir}.manifest.json"
    with open(man, "w", encoding="utf-8") as fh:
        json.dump({"image": a.image, "count": len(entries), "entries": entries},
                  fh, ensure_ascii=False)

    print(f"条目 {len(entries)}　导出 {nbytes:,} B → {a.outdir}")
    print(f"清单 → {listing}\n元数据 → {man}")
    if errs:
        print(f"⚠ {len(errs)} 个问题：", file=sys.stderr)
        for p, m in errs[:20]:
            print(f"   {p}: {m}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
