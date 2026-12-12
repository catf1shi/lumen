#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""put_package_on_card.py —— 把更新包写进 FAT32 卡镜像里已有的更新文件

与 patch-card.py 的区别：以**卡上当前内容**为基准逐字节对齐，
因此不会因为"新包与官方包相同"而漏写（例如签名首字节 0x220）。
最后校验：卡上内容 == 本地文件，且 CRC32(卡[0x200:]) == 卡[0x40]。
"""
import struct, sys, zlib
from pathlib import Path

SHORT_NAME = b"S5M2_V37BIN"


def locate(f):
    mbr = f.read(512)
    part = struct.unpack_from("<I", mbr, 454)[0] * 512
    f.seek(part); boot = f.read(512)
    bps, spc, res, nfat = struct.unpack_from("<HBHB", boot, 11)
    fatsz = struct.unpack_from("<I", boot, 36)[0]
    root = struct.unpack_from("<I", boot, 44)[0]
    fat = part + res * bps
    data = fat + nfat * fatsz * bps
    csize = bps * spc

    def chain(c):
        while 2 <= c < 0x0FFFFFF8:
            yield c
            f.seek(fat + 4 * c)
            c = struct.unpack("<I", f.read(4))[0] & 0x0FFFFFFF

    buf = b""
    for c in chain(root):
        f.seek(data + (c - 2) * csize); buf += f.read(csize)
    for i in range(0, len(buf), 32):
        e = buf[i:i + 32]
        if e[8:11] != b"BIN":
            continue
        cl = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
        size = struct.unpack_from("<I", e, 28)[0]
        return list(chain(cl)), csize, data, size
    raise SystemExit("卡上找不到更新文件")


def main(card_path, new_path):
    f = Path(card_path).open("r+b")
    clusters, csize, data, size = locate(f)
    new = Path(new_path).read_bytes()
    assert len(new) == size, f"长度不符 {len(new)} != {size}"
    cur = bytearray()
    for c in clusters:
        f.seek(data + (c - 2) * csize); cur += f.read(csize)
    cur = cur[:size]
    written = 0
    for idx, c in enumerate(clusters):
        start = idx * csize
        if start >= size:
            break
        end = min(start + csize, size)
        old_chunk = cur[start:end]
        new_chunk = new[start:end]
        if old_chunk != new_chunk:
            f.seek(data + (c - 2) * csize)
            f.write(new_chunk)
            written += sum(1 for a, b in zip(old_chunk, new_chunk) if a != b)
    print(f"卡上与目标不同: {written} 字节")
    f.flush()
    cur2 = bytearray()
    for c in clusters:
        f.seek(data + (c - 2) * csize); cur2 += f.read(csize)
    cur2 = bytes(cur2[:size])
    crc = zlib.crc32(cur2[0x200:]) & 0xFFFFFFFF
    hdr = struct.unpack_from("<I", cur2, 0x40)[0]
    print(f"写完 {written} 字节；卡上==本地: {cur2 == new}；CRC 头 {hdr:#010x} 实算 {crc:#010x} "
          f"{'OK' if crc == hdr else '★不符'}")
    return 0 if cur2 == new and crc == hdr else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
