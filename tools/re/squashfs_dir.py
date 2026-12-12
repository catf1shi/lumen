#!/usr/bin/env python3
"""解析从 RAM dump 出来的 squashfs 目录表（metadata block 未压缩的情形）。

用法：
    python3 tools/re/squashfs_dir.py research/artifacts/ram/rootfs_dir.bin --offset 1 --out research/artifacts/ram/rootfs_listing.txt
"""
import argparse, struct

TYPES = {1: "dir", 2: "file", 3: "symlink", 4: "blkdev", 5: "chrdev", 6: "fifo", 7: "socket"}


def parse(d, offset=0):
    blocks, p = [], offset
    while p + 2 <= len(d):
        hdr = struct.unpack_from("<H", d, p)[0]
        uncompressed = bool(hdr & 0x8000)
        size = hdr & 0x7FFF
        if size == 0 or p + 2 + size > len(d):
            break
        blocks.append((uncompressed, d[p + 2:p + 2 + size]))
        p += 2 + size
    data = b"".join(b for _, b in blocks)
    out, i = [], 0
    while i + 12 <= len(data):
        count, start_block, inode_num = struct.unpack_from("<III", data, i)
        i += 12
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
            out.append((TYPES.get(typ, typ), name))
    return blocks, out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--out")
    a = ap.parse_args()
    d = open(a.dump, "rb").read()
    blocks, items = parse(d, a.offset)
    lines = [f"[{t}] {n}" for t, n in items]
    print(f"metadata blocks={len(blocks)} 项={len(items)}")
    if a.out:
        open(a.out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print("已写入", a.out)
    else:
        print("\n".join(lines[:40]))
