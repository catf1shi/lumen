#!/usr/bin/env python3
"""解析从 RAM dump 出来的 squashfs inode 表。

用法： python3 tools/squashfs_inode.py artifacts/ram/rootfs_inode.bin --offset 1 --json out.json
"""
import argparse, json, struct

TYPES = {1: "dir", 2: "file", 3: "symlink", 4: "blkdev", 5: "chrdev", 6: "fifo", 7: "socket",
         8: "ldir", 9: "lreg", 10: "lsymlink", 11: "lblkdev", 12: "lchrdev", 13: "lfifo", 14: "lsocket"}


def blocks(d, offset=0):
    out, p = [], offset
    while p + 2 <= len(d):
        hdr = struct.unpack_from("<H", d, p)[0]
        size = hdr & 0x7FFF
        if size == 0:
            break
        chunk = d[p + 2:p + 2 + size]
        if not chunk:
            break
        out.append(chunk)          # 最后一块可能被 dump 截断，也要收
        p += 2 + size
        if p >= len(d):
            break
    return out


def parse(d, offset=0, block_size=131072):
    data = b"".join(blocks(d, offset)) + b"\x00" * 64   # 允许最后一条 inode 被截断
    inodes, i = [], 0
    while i + 16 <= len(data):
        typ, mode, uid, gid, mtime, ino = struct.unpack_from("<HHHHII", data, i)
        if typ == 0 or typ > 14:
            break
        i += 16
        rec = {"inode": ino, "type": TYPES[typ], "mode": oct(mode), "uid": uid, "gid": gid, "mtime": mtime}
        if typ == 1:  # dir
            start_block, nlink, file_size, off, parent = struct.unpack_from("<IIHHI", data, i)
            i += 16
            rec.update(dir_start=start_block, dir_size=file_size, dir_offset=off, parent=parent)
        elif typ == 2:  # file
            blocks_start, fragment, frag_off, file_size = struct.unpack_from("<IIII", data, i)
            i += 16
            # 带 fragment 的文件：完整块仍占 block_sizes；无 fragment 才含尾块
            if fragment == 0xFFFFFFFF:
                nblk = (file_size + block_size - 1) // block_size
            else:
                nblk = file_size // block_size
            sizes = list(struct.unpack_from("<%dI" % nblk, data, i)) if nblk else []
            i += 4 * nblk
            rec.update(blocks_start=blocks_start, fragment=fragment, frag_offset=frag_off,
                       size=file_size, nblocks=nblk, block_sizes=sizes)
        elif typ == 3:  # symlink
            nlink, tsize = struct.unpack_from("<II", data, i)
            i += 8
            target = data[i:i + tsize].decode("utf-8", "replace")
            i += tsize
            rec.update(size=tsize, target=target)
        elif typ == 8:  # ldir
            nlink, file_size, start_block, parent, icount, off = struct.unpack_from("<IIIIHH", data, i)
            i += 20
            i += 12 * (icount + 1)          # index entries
            i += (8 - (i % 8)) % 8          # 8 字节对齐
            rec.update(dir_start=start_block, dir_size=file_size, dir_offset=off, parent=parent)
        elif typ == 9:  # lreg
            start_block, file_size, sparse, nlink, fragment, frag_off, xattr = struct.unpack_from("<QQQIIII", data, i)
            i += 40
            if fragment == 0xFFFFFFFF:
                nblk = (file_size + block_size - 1) // block_size
            else:
                nblk = file_size // block_size
            sizes = list(struct.unpack_from("<%dI" % nblk, data, i)) if nblk else []
            i += 4 * nblk
            rec.update(blocks_start=start_block, fragment=fragment, frag_offset=frag_off,
                       size=file_size, nblocks=nblk, block_sizes=sizes)
        elif typ == 10:  # lsymlink
            nlink, tsize = struct.unpack_from("<II", data, i)
            i += 8
            target = data[i:i + tsize].decode("utf-8", "replace")
            i += tsize
            rec.update(size=tsize, target=target)
        elif typ in (4, 5, 11, 12):  # dev
            nlink, rdev = struct.unpack_from("<II", data, i)
            i += 8
            rec.update(rdev=hex(rdev), major=(rdev >> 8) & 0xFF, minor=rdev & 0xFF)
        else:
            nlink, = struct.unpack_from("<I", data, i)
            i += 4
        inodes.append(rec)
    return inodes


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--json")
    a = ap.parse_args()
    ins = parse(open(a.dump, "rb").read(), a.offset)
    print(f"解析出 {len(ins)} 个 inode")
    from collections import Counter
    print("类型分布:", Counter(x["type"] for x in ins))
    if a.json:
        json.dump(ins, open(a.json, "w"), indent=1)
        print("已写入", a.json)
