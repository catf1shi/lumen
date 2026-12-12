#!/usr/bin/env python3
"""合并 squashfs 的目录表 + inode 表，重建完整路径树。

用法：
  python3 tools/re/squashfs_tree.py --dir research/artifacts/ram/rootfs_dir.bin --inode research/artifacts/ram/rootfs_inode.bin \
          --dir-offset 1 --inode-offset 1 --out research/artifacts/ram/rootfs_tree.txt
"""
import argparse, struct, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.re.squashfs_inode import blocks as ib, parse as parse_inodes
from tools.re.squashfs_dir import parse as parse_dirs


def parse_dirs_detailed(d, offset=0):
    """返回 [(dir_inode, [(name, typ, inode)])]，按目录分组。"""
    bl, out, p = [], [], offset
    while p + 2 <= len(d):
        hdr = struct.unpack_from("<H", d, p)[0]
        size = hdr & 0x7FFF
        if size == 0:
            break
        chunk = d[p + 2:p + 2 + size]
        if not chunk:
            break
        bl.append(chunk)
        p += 2 + size
        if p >= len(d):
            break
    data = b"".join(bl)
    i = 0
    while i + 12 <= len(data):
        count, start_block, inode_num = struct.unpack_from("<III", data, i)
        i += 12
        entries = []
        for _ in range(count + 1):
            if i + 8 > len(data):
                break
            off, ino_delta, typ, sz = struct.unpack_from("<HhHH", data, i)
            i += 8
            n = sz + 1
            if i + n > len(data):
                break
            name = data[i:i + n].decode("utf-8", "replace")
            i += n
            entries.append((name, typ, inode_num + ino_delta))
        out.append((inode_num, entries))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--inode", required=True)
    ap.add_argument("--dir-offset", type=int, default=0)
    ap.add_argument("--inode-offset", type=int, default=0)
    ap.add_argument("--out")
    a = ap.parse_args()

    dirs = parse_dirs_detailed(open(a.dir, "rb").read(), a.dir_offset)
    inodes = {x["inode"]: x for x in parse_inodes(open(a.inode, "rb").read(), a.inode_offset)}

    # inode -> (name, parent_dir_inode)
    name_of, parent_of = {}, {}
    for dir_ino, entries in dirs:
        for name, typ, ino in entries:
            name_of[ino] = name
            parent_of[ino] = dir_ino

    def path_of(ino, depth=0):
        if depth > 32:
            return "<循环>"
        n = name_of.get(ino)
        if n is None:
            return ""
        p = path_of(parent_of.get(ino, 0), depth + 1)
        return (p + "/" + n) if p else "/" + n

    lines = []
    for ino, rec in sorted(inodes.items()):
        p = path_of(ino) or f"<inode {ino}>"
        t = rec["type"]
        if t in ("symlink", "lsymlink"):
            extra = f" -> {rec.get('target','')}"
        elif t in ("file", "lreg"):
            extra = f"  size={rec.get('size',0)}  blocks_start={rec.get('blocks_start',0):#x}  frag={rec.get('fragment',0xFFFFFFFF)}"
        elif t in ("dir", "ldir"):
            extra = f"  parent={rec.get('parent',0)}"
        elif t in ("chrdev", "blkdev", "lchrdev", "lblkdev"):
            extra = f"  {rec.get('major','?')}:{rec.get('minor','?')}"
        else:
            extra = ""
        lines.append(f"{t:9} {p}{extra}")

    lines.sort(key=lambda x: x.split(None, 1)[1] if " " in x else x)
    txt = "\n".join(lines)
    print(f"inode {len(inodes)}，目录 {len(dirs)}，路径项 {len(lines)}")
    if a.out:
        open(a.out, "w", encoding="utf-8").write(txt + "\n")
        print("已写入", a.out)
    else:
        print(txt[:3000])


if __name__ == "__main__":
    main()
