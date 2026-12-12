#!/usr/bin/env python3
"""极简 squashfs 4.0 读取器（支持 LZO / gzip / 未压缩元数据）。

用法：
    python3 tools/squashfs_ls.py <image>            # 列出全部路径
    python3 tools/squashfs_ls.py <image> --find init # 只列名字里含 init 的
    python3 tools/squashfs_ls.py <image> --stat     # 打印超级块
"""
import sys
import struct
import argparse
import zlib

try:
    import lzo as _lzo
except Exception:                       # pragma: no cover
    _lzo = None

MAGIC = 0x73717368
COMP_GZIP, COMP_LZMA, COMP_LZO, COMP_XZ, COMP_LZ4, COMP_ZSTD = 1, 2, 3, 4, 5, 6


class Sb:
    pass


def read_superblock(d):
    s = Sb()
    (magic, s.inodes, s.mkfs_time, s.block_size, s.fragments,
     s.compression, s.block_log, s.flags, s.no_ids,
     s.s_major, s.s_minor, s.root_inode, s.bytes_used,
     s.id_table_start, s.xattr_id_table_start, s.inode_table_start,
     s.directory_table_start, s.fragment_table_start,
     s.lookup_table_start) = struct.unpack("<IIIIIHHHHHHQQQQQQQQ", d[:96])
    if magic != MAGIC:
        raise SystemExit("不是 squashfs 镜像：magic=0x%08X" % magic)
    return s


def decompress(comp, data, out_size):
    if comp == COMP_GZIP:
        return zlib.decompress(data)
    if comp == COMP_LZO:
        if _lzo is None:
            raise SystemExit("需要 python-lzo 才能解 LZO 块")
        return _lzo.decompress(data, False, out_size)
    raise SystemExit("暂不支持的压缩算法 %d" % comp)


class Meta:
    """按需解压元数据块流。"""

    def __init__(self, img, start, comp):
        self.img = img
        self.start = start
        self.comp = comp
        self.cache = {}          # 块起始偏移 -> 解压后的 bytes

    def block_at(self, off):
        if off in self.cache:
            return self.cache[off]
        hdr = self.img[off:off + 2]
        if len(hdr) < 2:
            return b""
        v = struct.unpack("<H", hdr)[0]
        size = v & 0x7FFF
        uncompressed = bool(v & 0x8000)
        raw = self.img[off + 2:off + 2 + size]
        if uncompressed:
            out = raw
        else:
            out = decompress(self.comp, raw, 8192)
        self.cache[off] = out
        return out

    def read(self, off, length):
        """从元数据流的绝对偏移 off 读 length 字节。"""
        out = bytearray()
        cur = off
        while len(out) < length:
            blk_off = self.start + (cur & ~0x1FFF)
            inblk = cur & 0x1FFF
            blk = self.block_at(blk_off)
            if inblk >= len(blk):
                break
            take = min(length - len(out), len(blk) - inblk)
            out += blk[inblk:inblk + take]
            cur += take
        return bytes(out)


def read_inode(meta, s, ref):
    """ref = (block, offset) 相对 inode_table_start。返回 (dict, inode_end_ref)。"""
    blk, off = ref
    abs_off = blk * 8192 + off
    hdr = meta.read(abs_off, 16)
    itype, mode, uid, gid, mtime, ino = struct.unpack("<HHHHII", hdr[:16])
    basic = itype & 0xFF
    d = dict(type=basic, mode=mode, uid=uid, gid=gid, mtime=mtime, ino=ino,
             raw_type=itype)
    pos = abs_off + 16

    if basic in (1, 8):                     # 目录
        if basic == 1:
            (start_block, nlink, file_size, block_offset,
             parent_ino) = struct.unpack("<IIHHI", meta.read(pos, 16))
            pos += 16
        else:
            (nlink, file_size, start_block, parent_ino, icount,
             block_offset, xattr) = struct.unpack("<IIIIHHI", meta.read(pos, 24))
            pos += 24
        d.update(kind="dir", dir_start=start_block, dir_offset=block_offset,
                 file_size=file_size)
    elif basic in (2, 9):                   # 普通文件
        if basic == 2:
            (start_block, frag, block_offset,
             file_size) = struct.unpack("<IIII", meta.read(pos, 16))
            pos += 16
            blocks_start = pos
        else:
            (start_block, file_size, sparse, nlink, frag, block_offset,
             xattr) = struct.unpack("<QQQIIII", meta.read(pos, 40))
            pos += 40
            blocks_start = pos
        nblocks = 0 if frag == 0xFFFFFFFF else (file_size + s.block_size - 1) // s.block_size
        if frag != 0xFFFFFFFF and file_size % s.block_size:
            nblocks = file_size // s.block_size
        d.update(kind="file", file_size=file_size, frag=frag,
                 blocks=nblocks, blocks_start=blocks_start,
                 data_start=start_block)
    elif basic == 3:                        # 符号链接
        (nlink, size) = struct.unpack("<II", meta.read(pos, 8))
        pos += 8
        target = meta.read(pos, size)
        d.update(kind="link", target=target.decode("latin1"))
    else:
        d.update(kind="other")
    return d


def walk(img, s, meta, ref, path, out, depth=0, maxdepth=99):
    try:
        ino = read_inode(meta, s, ref)
    except Exception as e:
        out.append((path, "ERR", str(e)))
        return
    if ino["kind"] == "dir":
        out.append((path + "/", "dir", ino["file_size"]))
        if depth >= maxdepth:
            return
        # 目录表
        dmeta = Meta(img, s.directory_table_start, s.compression)
        abs_off = ino["dir_offset"]
        base = ino["dir_start"] * 8192
        consumed = 0
        entries = []
        while consumed < ino["file_size"] - 3:
            hdr = dmeta.read(base + abs_off + consumed, 12)
            if len(hdr) < 12:
                break
            count, sblock, inum = struct.unpack("<III", hdr)
            consumed += 12
            for _ in range(count + 1):
                e = dmeta.read(base + abs_off + consumed, 8)
                if len(e) < 8:
                    break
                eoff, idelta, etype, size = struct.unpack("<HhHH", e)
                consumed += 8
                name = dmeta.read(base + abs_off + consumed, size + 1)
                consumed += size + 1
                entries.append((name.decode("latin1"), inum + idelta, sblock, eoff, etype))
        for name, cino, sblock, eoff, etype in entries:
            if name in (".", ".."):
                continue
            walk(img, s, meta, (sblock, eoff), path + "/" + name, out,
                 depth + 1, maxdepth)
    else:
        out.append((path, ino["kind"], ino.get("file_size",
                                               ino.get("target", ""))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--find", default=None)
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--maxdepth", type=int, default=99)
    a = ap.parse_args()

    img = open(a.image, "rb").read()
    s = read_superblock(img)
    if a.stat:
        print("  magic        : 0x%08X" % MAGIC)
        print("  inodes       : %d" % s.inodes)
        print("  block_size   : %d" % s.block_size)
        print("  compression  : %d" % s.compression)
        print("  bytes_used   : %d" % s.bytes_used)
        print("  root_inode   : 0x%X" % s.root_inode)
        print("  inode_table  : 0x%X" % s.inode_table_start)
        print("  dir_table    : 0x%X" % s.directory_table_start)
        print("  frag_table   : 0x%X" % s.fragment_table_start)
        return

    meta = Meta(img, s.inode_table_start, s.compression)
    root_ref = (s.root_inode >> 16, s.root_inode & 0xFFFF)
    out = []
    walk(img, s, meta, root_ref, "", out, 0, a.maxdepth)

    if a.find:
        needle = a.find.lower()
        hits = [x for x in out if needle in x[0].lower()]
        for p, k, sz in hits:
            print("  %-58s %-6s %s" % (p, k, sz))
        print("  （%d / %d 条匹配）" % (len(hits), len(out)))
    else:
        for p, k, sz in out:
            print("  %-58s %-6s %s" % (p, k, sz))
        print("  （共 %d 条）" % len(out))


if __name__ == "__main__":
    main()
