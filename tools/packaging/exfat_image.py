#!/usr/bin/env python3
"""Create, inspect, and edit offline MBR/exFAT SDXC card images in pure Python."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import stat
import struct
import tempfile
import zlib


SECTOR_SIZE = 512
SECTOR_SHIFT = 9
ENTRY_SIZE = 32
EXFAT_EOC = 0xFFFFFFFF
EXFAT_BAD = 0xFFFFFFF7

ATTR_DIRECTORY = 0x0010
ATTR_ARCHIVE = 0x0020

ETYPE_END = 0x00
ETYPE_BITMAP = 0x81
ETYPE_UPCASE = 0x82
ETYPE_LABEL = 0x83
ETYPE_FILE = 0x85
ETYPE_STREAM = 0xC0
ETYPE_NAME = 0xC1

FLAG_ALLOC = 0x01
FLAG_NO_FAT_CHAIN = 0x02

_POPCOUNT = tuple(bin(i).count("1") for i in range(256))


def _rot_checksum32(data: bytes, skip: tuple[int, ...] = ()) -> int:
    checksum = 0
    for idx, b in enumerate(data):
        if idx in skip:
            continue
        checksum = (((checksum & 1) << 31) | (checksum >> 1)) + b
        checksum &= 0xFFFFFFFF
    return checksum


def _rot_checksum16(data: bytes, skip: tuple[int, ...] = ()) -> int:
    checksum = 0
    for idx, b in enumerate(data):
        if idx in skip:
            continue
        checksum = (((checksum & 1) << 15) | (checksum >> 1)) + b
        checksum &= 0xFFFF
    return checksum


def boot_checksum(boot_sectors_0_to_10: bytes) -> int:
    if len(boot_sectors_0_to_10) != 11 * SECTOR_SIZE:
        raise ValueError("expected 11 sectors for exFAT boot checksum")
    return _rot_checksum32(boot_sectors_0_to_10, skip=(106, 107, 112))


def default_upcase_table() -> bytes:
    """Standard compressed exFAT Up-case Table (260 B: ASCII a..z->A..Z + 0xFFFF,0xFF80 run).

    S5M2 V3.7 RTOS tracks the Up-case Table byte offset in a 16-bit counter
    (06+0x6c98fc: `and w25, w25, #0xffff`), so an uncompressed 128 KiB table
    loops infinitely while a standard compressed table (< 64 KiB) loads cleanly.
    """
    ascii_entries = [
        (ch - 0x20 if ord("a") <= ch <= ord("z") else ch)
        for ch in range(0x80)
    ]
    return struct.pack("<128H", *ascii_entries) + struct.pack("<HH", 0xFFFF, 0xFF80)


def expand_upcase_table(raw: bytes) -> bytes:
    """Expand a compressed (or raw) exFAT Up-case Table to a 65536-entry BMP u16 table."""
    if len(raw) == 65536 * 2:
        return raw
    out = list(range(65536))
    words = struct.unpack(f"<{len(raw) // 2}H", raw)
    idx = 0
    cp = 0
    while idx < len(words) and cp < 65536:
        w = words[idx]
        idx += 1
        if w == 0xFFFF and idx < len(words):
            cp += words[idx]
            idx += 1
        else:
            out[cp] = w
            cp += 1
    return struct.pack("<65536H", *out)


def upcase_name(name: str, upcase: bytes) -> bytes:
    raw = name.encode("utf-16le")
    out = bytearray(len(raw))
    for i in range(0, len(raw), 2):
        cp = struct.unpack_from("<H", raw, i)[0]
        if cp * 2 + 2 <= len(upcase):
            cp = struct.unpack_from("<H", upcase, cp * 2)[0]
        struct.pack_into("<H", out, i, cp)
    return bytes(out)


def name_hash(name: str, upcase: bytes) -> int:
    return _rot_checksum16(upcase_name(name, upcase))


def _dos_timestamp(dt: datetime | None = None) -> int:
    dt = dt or datetime.now()
    year = min(2107, max(1980, dt.year))
    return (
        ((year - 1980) << 25)
        | (dt.month << 21)
        | (dt.day << 16)
        | (dt.hour << 11)
        | (dt.minute << 5)
        | (dt.second // 2)
    )


def _partition_chs(lba: int) -> bytes:
    if lba >= 1024 * 255 * 63:
        return b"\xfe\xff\xff"
    cylinder, offset = divmod(lba, 255 * 63)
    head, sector = divmod(offset, 63)
    return bytes((head, (sector + 1) | ((cylinder >> 2) & 0xC0), cylinder & 0xFF))


@dataclass(frozen=True)
class ExFATGeometry:
    partition_lba: int
    volume_sectors: int
    sector_shift: int
    cluster_shift: int
    fat_offset_sectors: int
    fat_length_sectors: int
    cluster_heap_offset_sectors: int
    cluster_count: int
    root_cluster: int
    fat_count: int
    serial: int

    @property
    def sector_size(self) -> int:
        return 1 << self.sector_shift

    @property
    def cluster_size(self) -> int:
        return 1 << (self.sector_shift + self.cluster_shift)

    @property
    def fat_offset(self) -> int:
        return (self.partition_lba + self.fat_offset_sectors) * self.sector_size

    @property
    def fat_size(self) -> int:
        return self.fat_length_sectors * self.sector_size

    @property
    def heap_offset(self) -> int:
        return (self.partition_lba + self.cluster_heap_offset_sectors) * self.sector_size

    def cluster_offset(self, cluster: int) -> int:
        if not 2 <= cluster < self.cluster_count + 2:
            raise ValueError(f"cluster out of range: {cluster}")
        return self.heap_offset + (cluster - 2) * self.cluster_size


@dataclass(frozen=True)
class ExFATEntry:
    name: str
    attributes: int
    flags: int
    first_cluster: int
    valid_data_length: int
    data_length: int
    offsets: tuple[int, ...]

    @property
    def is_directory(self) -> bool:
        return bool(self.attributes & ATTR_DIRECTORY)

    @property
    def no_fat_chain(self) -> bool:
        return bool(self.flags & FLAG_NO_FAT_CHAIN)


def parse_mbr(mbr: bytes, image_size: int) -> tuple[int, int]:
    if len(mbr) != SECTOR_SIZE or mbr[510:] != b"\x55\xaa":
        raise ValueError("invalid MBR signature")
    parts = [off for off in range(446, 510, 16) if mbr[off + 4]]
    if len(parts) != 1 or mbr[parts[0] + 4] != 0x07:
        raise ValueError("expected single MBR partition of type 0x07 (exFAT)")
    start, sectors = struct.unpack_from("<II", mbr, parts[0] + 8)
    if not start or not sectors or (start + sectors) * SECTOR_SIZE > image_size:
        raise ValueError("exFAT partition extends past end of image")
    return start, sectors


def parse_vbr(region: bytes, part_lba: int, part_sectors: int) -> ExFATGeometry:
    if len(region) != 12 * SECTOR_SIZE:
        raise ValueError("truncated exFAT boot region")
    vbr = region[:SECTOR_SIZE]
    if vbr[3:11] != b"EXFAT   " or vbr[510:] != b"\x55\xaa":
        raise ValueError("invalid exFAT VBR signature")
    if any(vbr[11:64]):
        raise ValueError("exFAT VBR MustBeZero region is non-zero")
    (
        part_off, vol_len, fat_off, fat_len, heap_off, cluster_cnt,
        root_cluster, serial, fs_rev, vol_flags, bps_shift, spc_shift,
        num_fats, drive_sel, pct_in_use,
    ) = struct.unpack_from("<QQIIIIIIHHBBBBB", vbr, 64)
    if bps_shift != SECTOR_SHIFT or not 0 <= spc_shift <= 25 - bps_shift:
        raise ValueError(f"unsupported exFAT sector/cluster shift: {bps_shift}/{spc_shift}")
    if num_fats not in (1, 2) or fs_rev != 0x0100 or vol_len > part_sectors:
        raise ValueError("unsupported exFAT volume parameters")
    if part_off not in (0, part_lba):
        raise ValueError(f"VBR PartitionOffset {part_off} != MBR {part_lba}")
    expected_cksum = boot_checksum(region[: 11 * SECTOR_SIZE])
    cksum_sector = struct.unpack_from("<128I", region, 11 * SECTOR_SIZE)
    if any(w != expected_cksum for w in cksum_sector):
        raise ValueError("exFAT VBR BootChecksum mismatch")
    if not 2 <= root_cluster < cluster_cnt + 2:
        raise ValueError("invalid exFAT root cluster")
    if (cluster_cnt + 2) * 4 > fat_len * SECTOR_SIZE:
        raise ValueError("exFAT FAT too small for cluster count")
    return ExFATGeometry(
        partition_lba=part_lba,
        volume_sectors=vol_len,
        sector_shift=bps_shift,
        cluster_shift=spc_shift,
        fat_offset_sectors=fat_off,
        fat_length_sectors=fat_len,
        cluster_heap_offset_sectors=heap_off,
        cluster_count=cluster_cnt,
        root_cluster=root_cluster,
        fat_count=num_fats,
        serial=serial,
    )


def format_exfat(path: Path, size_gib: int = 64, label: str = "LUMIX") -> None:
    if size_gib < 4 or size_gib > 2048 or (size_gib & (size_gib - 1)):
        raise ValueError("size_gib must be a power of 2 in 4..2048")
    if len(label) > 11 or not label.isascii():
        raise ValueError("volume label must be <= 11 ASCII characters")

    total_sectors = size_gib * 1024 * 1024 * 2
    part_start = 32768 if size_gib >= 8 else 8192
    vol_len = total_sectors - part_start
    spc_shift = 8 if size_gib >= 32 else 6  # 128 KiB for >=32 GiB SDXC, 32 KiB otherwise
    spc = 1 << spc_shift
    fat_offset = 16384
    heap_offset = 32768
    fat_length = heap_offset - fat_offset
    cluster_count = (vol_len - heap_offset) // spc
    if (cluster_count + 2) * 4 > fat_length * SECTOR_SIZE:
        raise ValueError("FAT region too small for cluster count")

    # Cluster 2: Allocation Bitmap, Cluster 3: Up-case Table, Cluster 4: Root Directory
    cluster_size = SECTOR_SIZE * spc
    bitmap_len = (cluster_count + 7) // 8
    bitmap_clusters = (bitmap_len + cluster_size - 1) // cluster_size
    upcase = default_upcase_table()
    upcase_len = len(upcase)
    upcase_clusters = (upcase_len + cluster_size - 1) // cluster_size
    bitmap_first = 2
    upcase_first = bitmap_first + bitmap_clusters
    root_cluster = upcase_first + upcase_clusters
    first_free_cluster = root_cluster + 1
    used_meta_clusters = first_free_cluster - 2

    geom = ExFATGeometry(
        partition_lba=part_start,
        volume_sectors=vol_len,
        sector_shift=SECTOR_SHIFT,
        cluster_shift=spc_shift,
        fat_offset_sectors=fat_offset,
        fat_length_sectors=fat_length,
        cluster_heap_offset_sectors=heap_offset,
        cluster_count=cluster_count,
        root_cluster=root_cluster,
        fat_count=1,
        serial=0x53200037,
    )

    with path.open("w+b") as f:
        f.truncate(total_sectors * SECTOR_SIZE)

        # MBR
        mbr = bytearray(SECTOR_SIZE)
        struct.pack_into(
            "<B3sB3sII", mbr, 446,
            0x00, _partition_chs(part_start), 0x07, _partition_chs(total_sectors - 1),
            part_start, vol_len,
        )
        mbr[510:] = b"\x55\xaa"
        f.seek(0)
        f.write(mbr)

        # Main & Backup Boot Regions (sectors 0..11 and 12..23 of partition)
        region = bytearray(12 * SECTOR_SIZE)
        region[0:3] = b"\xEB\x76\x90"
        region[3:11] = b"EXFAT   "
        struct.pack_into(
            "<QQIIIIIIHHBBBBB", region, 64,
            part_start, vol_len, fat_offset, fat_length, heap_offset, cluster_count,
            root_cluster, geom.serial, 0x0100, 0x0000, SECTOR_SHIFT, spc_shift,
            1, 0x80, 0xFF,
        )
        region[510:512] = b"\x55\xaa"
        for ext_idx in range(1, 9):
            region[ext_idx * SECTOR_SIZE + 510 : ext_idx * SECTOR_SIZE + 512] = b"\x55\xaa"
        cksum = boot_checksum(bytes(region[: 11 * SECTOR_SIZE]))
        struct.pack_into("<128I", region, 11 * SECTOR_SIZE, *([cksum] * 128))
        for boot_off in (part_start * SECTOR_SIZE, (part_start + 12) * SECTOR_SIZE):
            f.seek(boot_off)
            f.write(region)

        # FAT entries 0..root_cluster
        fat_head = bytearray(4 * (first_free_cluster))
        struct.pack_into("<II", fat_head, 0, 0xFFFFFFF8, 0xFFFFFFFF)
        for c in range(bitmap_first, root_cluster + 1):
            is_end = (
                c == bitmap_first + bitmap_clusters - 1
                or c == upcase_first + upcase_clusters - 1
                or c == root_cluster
            )
            struct.pack_into("<I", fat_head, c * 4, EXFAT_EOC if is_end else c + 1)
        f.seek(geom.fat_offset)
        f.write(fat_head)

        # Cluster 2+: Allocation Bitmap
        bitmap = bytearray(bitmap_len)
        for bit_idx in range(used_meta_clusters):
            bitmap[bit_idx >> 3] |= 1 << (bit_idx & 7)
        f.seek(geom.cluster_offset(bitmap_first))
        f.write(bitmap)

        # Up-case Table
        f.seek(geom.cluster_offset(upcase_first))
        f.write(upcase)

        # Root Directory
        root_entries = bytearray(3 * ENTRY_SIZE)
        # 0x83 Volume Label
        root_entries[0] = ETYPE_LABEL
        root_entries[1] = len(label)
        lbl_bytes = label.encode("utf-16le")
        root_entries[2 : 2 + len(lbl_bytes)] = lbl_bytes
        # 0x81 Allocation Bitmap
        e_bmp = bytearray(ENTRY_SIZE)
        e_bmp[0] = ETYPE_BITMAP
        struct.pack_into("<IQ", e_bmp, 20, bitmap_first, bitmap_len)
        root_entries[ENTRY_SIZE : 2 * ENTRY_SIZE] = e_bmp
        # 0x82 Up-case Table
        e_upc = bytearray(ENTRY_SIZE)
        e_upc[0] = ETYPE_UPCASE
        struct.pack_into("<I", e_upc, 4, _rot_checksum32(upcase))
        struct.pack_into("<IQ", e_upc, 20, upcase_first, upcase_len)
        root_entries[2 * ENTRY_SIZE : 3 * ENTRY_SIZE] = e_upc
        f.seek(geom.cluster_offset(root_cluster))
        f.write(root_entries)

        f.flush()
        os.fsync(f.fileno())


def _path_parts(path: str) -> list[str]:
    if not path.startswith("/"):
        raise ValueError("card paths must start with /")
    if path == "/":
        return []
    parts = path.removesuffix("/").split("/")[1:]
    for name in parts:
        if not name or len(name) > 255 or any(ord(c) < 32 or c in '"*/:<>?\\|' for c in name):
            raise ValueError(f"invalid exFAT path component: {name!r}")
    return parts


class ExFATImage:
    """Read and edit an offline MBR/exFAT raw SDXC card image."""

    def __init__(self, image):
        self.image = image
        st = os.fstat(image.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("expected a regular raw image file")
        part_lba, part_sectors = parse_mbr(self._read(0, SECTOR_SIZE), st.st_size)
        self.geom = parse_vbr(
            self._read(part_lba * SECTOR_SIZE, 12 * SECTOR_SIZE),
            part_lba, part_sectors,
        )
        self.bitmap_cluster, self.bitmap_len, self.upcase = self._load_metadata()
        self.bitmap = bytearray(self._read(self.geom.cluster_offset(self.bitmap_cluster), self.bitmap_len))

    def _read(self, offset: int, count: int) -> bytes:
        self.image.seek(offset)
        data = self.image.read(count)
        if len(data) != count:
            raise OSError(f"short read at {offset:#x} ({len(data)} != {count})")
        return data

    def _write(self, offset: int, data: bytes) -> None:
        self.image.seek(offset)
        if self.image.write(data) != len(data):
            raise OSError(f"short write at {offset:#x}")

    def _fat_get(self, cluster: int) -> int:
        return struct.unpack_from("<I", self._read(self.geom.fat_offset + cluster * 4, 4))[0]

    def _fat_set(self, write, cluster: int, val: int) -> None:
        raw = struct.pack("<I", val)
        for copy in range(self.geom.fat_count):
            write(self.geom.fat_offset + copy * self.geom.fat_size + cluster * 4, raw)

    def _chain(self, first_cluster: int, data_length: int, no_fat_chain: bool) -> list[int]:
        if first_cluster == 0 or data_length == 0:
            return []
        need = (data_length + self.geom.cluster_size - 1) // self.geom.cluster_size
        if no_fat_chain:
            clusters = list(range(first_cluster, first_cluster + need))
            for c in clusters:
                if not 2 <= c < self.geom.cluster_count + 2:
                    raise ValueError(f"invalid contiguous cluster {c}")
            return clusters
        clusters = []
        seen = set()
        cur = first_cluster
        while True:
            if not 2 <= cur < self.geom.cluster_count + 2 or cur in seen:
                raise ValueError(f"invalid/cyclic exFAT FAT chain at cluster {cur}")
            seen.add(cur)
            clusters.append(cur)
            nxt = self._fat_get(cur)
            if nxt >= 0xFFFFFFF8:
                break
            cur = nxt
        if len(clusters) < need:
            raise ValueError(f"exFAT FAT chain truncated ({len(clusters)} < {need})")
        return clusters[:need]

    def _dir_chain(self, first_cluster: int) -> list[int]:
        clusters = []
        seen = set()
        cur = first_cluster
        while True:
            if not 2 <= cur < self.geom.cluster_count + 2 or cur in seen:
                raise ValueError(f"invalid/cyclic directory chain at cluster {cur}")
            seen.add(cur)
            clusters.append(cur)
            nxt = self._fat_get(cur)
            if nxt >= 0xFFFFFFF8 or nxt == 0:
                break
            cur = nxt
        return clusters

    def _read_contiguous_or_chained(self, first: int, length: int, no_fat_chain: bool) -> bytes:
        clusters = self._chain(first, length, no_fat_chain)
        out = bytearray()
        rem = length
        for c in clusters:
            take = min(rem, self.geom.cluster_size)
            out.extend(self._read(self.geom.cluster_offset(c), take))
            rem -= take
        return bytes(out)

    def _load_metadata(self) -> tuple[int, int, bytes]:
        bmp_cluster = bmp_len = 0
        upc_cluster = upc_len = 0
        upc_cksum = 0
        for c in self._dir_chain(self.geom.root_cluster):
            buf = self._read(self.geom.cluster_offset(c), self.geom.cluster_size)
            for off in range(0, len(buf), ENTRY_SIZE):
                et = buf[off]
                if et == ETYPE_END:
                    break
                if et == ETYPE_BITMAP:
                    bmp_cluster, bmp_len = struct.unpack_from("<IQ", buf, off + 20)
                elif et == ETYPE_UPCASE:
                    upc_cksum = struct.unpack_from("<I", buf, off + 4)[0]
                    upc_cluster, upc_len = struct.unpack_from("<IQ", buf, off + 20)
        if not bmp_cluster or not bmp_len:
            raise ValueError("missing exFAT Allocation Bitmap")
        if not upc_cluster or not upc_len:
            raise ValueError("missing exFAT Up-case Table")
        upcase_raw = self._read_contiguous_or_chained(upc_cluster, upc_len, True)
        if _rot_checksum32(upcase_raw) != upc_cksum:
            raise ValueError("exFAT Up-case Table checksum mismatch")
        return bmp_cluster, bmp_len, expand_upcase_table(upcase_raw)

    def free_cluster_count(self) -> int:
        pop = _POPCOUNT
        used = sum(pop[b] for b in self.bitmap)
        # Mask out trailing padding bits in the final bitmap byte
        rem = self.geom.cluster_count & 7
        if rem:
            used -= pop[self.bitmap[-1] >> rem]
        return max(0, self.geom.cluster_count - used)

    def _alloc_clusters(self, count: int) -> list[int]:
        if count == 0:
            return []
        out = []
        for idx in range(self.geom.cluster_count):
            if not (self.bitmap[idx >> 3] & (1 << (idx & 7))):
                out.append(idx + 2)
                if len(out) == count:
                    return out
        raise ValueError("not enough free clusters in exFAT volume")

    @contextmanager
    def _edit(self):
        orig_bitmap = bytearray(self.bitmap)
        undo: list[tuple[int, bytes]] = []

        def write(offset: int, data: bytes, preserve: bool = True) -> None:
            if preserve:
                undo.append((offset, self._read(offset, len(data))))
            self._write(offset, data)

        try:
            yield write
            self.image.flush()
            os.fsync(self.image.fileno())
        except BaseException:
            self.bitmap = orig_bitmap
            for offset, prev in reversed(undo):
                self._write(offset, prev)
            self.image.flush()
            os.fsync(self.image.fileno())
            raise

    def _set_bitmap_bits(self, write, clusters: list[int], allocated: bool) -> None:
        touched_bytes = set()
        for c in clusters:
            idx = c - 2
            byte_i = idx >> 3
            mask = 1 << (idx & 7)
            if allocated:
                self.bitmap[byte_i] |= mask
            else:
                self.bitmap[byte_i] &= ~mask
            touched_bytes.add(byte_i)
        bmp_base = self.geom.cluster_offset(self.bitmap_cluster)
        for byte_i in sorted(touched_bytes):
            write(bmp_base + byte_i, bytes([self.bitmap[byte_i]]))

    def _iter_dir_slots(self, dir_cluster: int):
        for c in self._dir_chain(dir_cluster):
            base = self.geom.cluster_offset(c)
            buf = self._read(base, self.geom.cluster_size)
            for off in range(0, len(buf), ENTRY_SIZE):
                yield base + off, buf[off : off + ENTRY_SIZE]

    def _entries(self, dir_cluster: int) -> list[ExFATEntry]:
        slots = list(self._iter_dir_slots(dir_cluster))
        entries: list[ExFATEntry] = []
        i = 0
        while i < len(slots):
            off, row = slots[i]
            et = row[0]
            if et == ETYPE_END:
                break
            if et != ETYPE_FILE:
                i += 1
                continue
            sec_cnt = row[1]
            if sec_cnt < 2 or i + sec_cnt >= len(slots):
                i += 1
                continue
            set_slots = slots[i : i + 1 + sec_cnt]
            stream_row = set_slots[1][1]
            if stream_row[0] != ETYPE_STREAM:
                i += 1
                continue
            attrs = struct.unpack_from("<H", row, 4)[0]
            flags = stream_row[1]
            name_len = stream_row[3]
            valid_len = struct.unpack_from("<Q", stream_row, 8)[0]
            first_c = struct.unpack_from("<I", stream_row, 20)[0]
            data_len = struct.unpack_from("<Q", stream_row, 24)[0]
            name_bytes = bytearray()
            ok = True
            for _, nrow in set_slots[2:]:
                if nrow[0] != ETYPE_NAME:
                    ok = False
                    break
                name_bytes.extend(nrow[2:32])
            if ok and len(name_bytes) >= name_len * 2:
                name = bytes(name_bytes[: name_len * 2]).decode("utf-16le", errors="replace")
                entries.append(
                    ExFATEntry(
                        name=name,
                        attributes=attrs,
                        flags=flags,
                        first_cluster=first_c,
                        valid_data_length=valid_len,
                        data_length=data_len,
                        offsets=tuple(o for o, _ in set_slots),
                    )
                )
                i += 1 + sec_cnt
                continue
            i += 1
        return entries

    def _find(self, entries: list[ExFATEntry], name: str) -> ExFATEntry | None:
        key = upcase_name(name, self.upcase)
        for e in entries:
            if upcase_name(e.name, self.upcase) == key:
                return e
        return None

    def _resolve_dir(self, parts: list[str]) -> int:
        cur = self.geom.root_cluster
        for part in parts:
            e = self._find(self._entries(cur), part)
            if e is None:
                raise FileNotFoundError(part)
            if not e.is_directory:
                raise NotADirectoryError(part)
            cur = e.first_cluster
        return cur

    def _parent(self, path: str) -> tuple[int, str]:
        parts = _path_parts(path)
        if not parts:
            raise ValueError("path must name an entry inside root")
        return self._resolve_dir(parts[:-1]), parts[-1]

    def ls(self, path: str = "/") -> list[ExFATEntry]:
        return self._entries(self._resolve_dir(_path_parts(path)))

    def _build_entry_set(
        self, name: str, attrs: int, first_cluster: int, size: int, no_fat_chain: bool,
    ) -> list[bytes]:
        name_utf16 = name.encode("utf-16le")
        name_units = len(name_utf16) // 2
        name_rows = (name_units + 14) // 15
        sec_cnt = 1 + name_rows
        ts = _dos_timestamp()

        f_row = bytearray(ENTRY_SIZE)
        f_row[0] = ETYPE_FILE
        f_row[1] = sec_cnt
        struct.pack_into("<HHI I I", f_row, 4, attrs, 0, ts, ts, ts)

        s_row = bytearray(ENTRY_SIZE)
        s_row[0] = ETYPE_STREAM
        s_row[1] = FLAG_ALLOC | (FLAG_NO_FAT_CHAIN if no_fat_chain else 0)
        s_row[3] = name_units
        struct.pack_into("<HHQ", s_row, 4, name_hash(name, self.upcase), 0, size)
        struct.pack_into("<IIQ", s_row, 16, 0, first_c := first_cluster, size)
        _ = first_c

        n_rows: list[bytes] = []
        for idx in range(name_rows):
            nr = bytearray(ENTRY_SIZE)
            nr[0] = ETYPE_NAME
            chunk = name_utf16[idx * 30 : (idx + 1) * 30]
            nr[2 : 2 + len(chunk)] = chunk
            n_rows.append(bytes(nr))

        blob = bytes(f_row) + bytes(s_row) + b"".join(n_rows)
        cksum = _rot_checksum16(blob, skip=(2, 3))
        struct.pack_into("<H", f_row, 2, cksum)
        return [bytes(f_row), bytes(s_row), *n_rows]

    def _reserve_dir_slots(self, write, dir_cluster: int, count: int) -> list[int]:
        chain = self._dir_chain(dir_cluster)
        free_run: list[int] = []
        past_end = False
        for c in chain:
            base = self.geom.cluster_offset(c)
            buf = self._read(base, self.geom.cluster_size)
            for off in range(0, len(buf), ENTRY_SIZE):
                et = buf[off]
                if et == ETYPE_END:
                    past_end = True
                if past_end or (et & 0x80) == 0:
                    free_run.append(base + off)
                    if len(free_run) == count:
                        return free_run
                else:
                    free_run.clear()

        new_c = self._alloc_clusters(1)[0]
        self._set_bitmap_bits(write, [new_c], True)
        self._fat_set(write, chain[-1], new_c)
        self._fat_set(write, new_c, EXFAT_EOC)
        new_base = self.geom.cluster_offset(new_c)
        write(new_base, bytes(self.geom.cluster_size), preserve=False)
        for off in range(0, self.geom.cluster_size, ENTRY_SIZE):
            free_run.append(new_base + off)
            if len(free_run) == count:
                return free_run
        raise RuntimeError("directory cluster too small")

    def mkdir(self, path: str) -> None:
        parent, name = self._parent(path)
        entries = self._entries(parent)
        if self._find(entries, name) is not None:
            raise FileExistsError(path)
        rows = self._build_entry_set(name, ATTR_DIRECTORY, 0, 0, True)
        with self._edit() as write:
            c = self._alloc_clusters(1)[0]
            self._set_bitmap_bits(write, [c], True)
            self._fat_set(write, c, EXFAT_EOC)
            write(self.geom.cluster_offset(c), bytes(self.geom.cluster_size), preserve=False)
            rows = self._build_entry_set(name, ATTR_DIRECTORY, c, self.geom.cluster_size, True)
            offsets = self._reserve_dir_slots(write, parent, len(rows))
            for off, row in zip(offsets, rows):
                write(off, row)

    def put(self, source, path: str) -> tuple[int, int]:
        st = os.fstat(source.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("expected a regular source file")
        size = st.st_size
        parent, name = self._parent(path)
        entries = self._entries(parent)
        existing = self._find(entries, name)
        if existing is not None and existing.is_directory:
            raise IsADirectoryError(path)

        csize = self.geom.cluster_size
        need = (size + csize - 1) // csize if size > 0 else 0
        source.seek(0)
        with self._edit() as write:
            if existing is not None:
                old_clusters = self._chain(existing.first_cluster, existing.data_length, existing.no_fat_chain)
                if old_clusters:
                    self._set_bitmap_bits(write, old_clusters, False)
                    for oc in old_clusters:
                        self._fat_set(write, oc, 0)

            clusters = self._alloc_clusters(need)
            if clusters:
                self._set_bitmap_bits(write, clusters, True)
                for c1, c2 in zip(clusters, clusters[1:]):
                    self._fat_set(write, c1, c2)
                self._fat_set(write, clusters[-1], EXFAT_EOC)

            input_crc = 0
            rem = size
            for c in clusters:
                take = min(rem, csize)
                chunk = source.read(take)
                if len(chunk) != take:
                    raise OSError("source shrank during write")
                input_crc = zlib.crc32(chunk, input_crc)
                write(self.geom.cluster_offset(c), chunk.ljust(csize, b"\x00"), preserve=False)
                rem -= take

            contiguous = len(clusters) <= 1 or all(b == a + 1 for a, b in zip(clusters, clusters[1:]))
            first_c = clusters[0] if clusters else 0
            rows = self._build_entry_set(name, ATTR_ARCHIVE, first_c, size, contiguous)
            if existing is not None and len(existing.offsets) == len(rows):
                offsets = list(existing.offsets)
            else:
                if existing is not None:
                    for off in existing.offsets:
                        prev_b = self._read(off, 1)[0]
                        write(off, bytes([prev_b & 0x7F]))
                offsets = self._reserve_dir_slots(write, parent, len(rows))
            for off, row in zip(offsets, rows):
                write(off, row)

            self.image.flush()
            # Readback verification
            rb_entry = self._find(self._entries(parent), name)
            if rb_entry is None or rb_entry.data_length != size or rb_entry.first_cluster != first_c:
                raise OSError("exFAT directory entry readback mismatch")
            rb_data = self._read_contiguous_or_chained(
                rb_entry.first_cluster, rb_entry.data_length, rb_entry.no_fat_chain
            )
            source.seek(0)
            if rb_data != source.read():
                raise OSError("exFAT payload readback mismatch")
            rb_crc = zlib.crc32(rb_data)
            if rb_crc != input_crc:
                raise OSError("exFAT payload CRC32 mismatch")
            return size, rb_crc

    def get(self, path: str, output: Path) -> None:
        parent, name = self._parent(path)
        entry = self._find(self._entries(parent), name)
        if entry is None:
            raise FileNotFoundError(path)
        if entry.is_directory:
            raise IsADirectoryError(path)
        data = self._read_contiguous_or_chained(
            entry.first_cluster, entry.valid_data_length, entry.no_fat_chain
        )
        if entry.data_length > entry.valid_data_length:
            data += b"\x00" * (entry.data_length - entry.valid_data_length)
        fd, tmp_name = tempfile.mkstemp(dir=output.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out_f:
                out_f.write(data)
            tmp_path.replace(output)
        finally:
            tmp_path.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_mkfs = sub.add_parser("mkfs", help="format a new sparse MBR/exFAT SDXC image")
    p_mkfs.add_argument("img", type=Path)
    p_mkfs.add_argument("--size-gib", type=int, default=64)
    p_mkfs.add_argument("--label", default="LUMIX")

    p_info = sub.add_parser("info", help="show exFAT volume geometry")
    p_info.add_argument("img", type=Path)

    p_ls = sub.add_parser("ls", help="list a directory")
    p_ls.add_argument("img", type=Path)
    p_ls.add_argument("--path", default="/")

    p_mkdir = sub.add_parser("mkdir", help="create a directory")
    p_mkdir.add_argument("img", type=Path)
    p_mkdir.add_argument("path")

    p_put = sub.add_parser("put", help="copy a host file into the exFAT image and verify readback")
    p_put.add_argument("img", type=Path)
    p_put.add_argument("host_file", type=Path)
    p_put.add_argument("path")

    p_get = sub.add_parser("get", help="extract a file from the exFAT image")
    p_get.add_argument("img", type=Path)
    p_get.add_argument("path")
    p_get.add_argument("host_out", type=Path)

    args = ap.parse_args()
    try:
        if args.command == "mkfs":
            format_exfat(args.img, size_gib=args.size_gib, label=args.label)
            print(f"Created {args.img} ({args.size_gib} GiB SDXC, MBR, exFAT)")
            return
        writing = args.command in ("mkdir", "put")
        with args.img.open("r+b" if writing else "rb") as fh:
            card = ExFATImage(fh)
            if args.command == "info":
                g = card.geom
                print(
                    f"exFAT partition LBA={g.partition_lba}, sectors={g.volume_sectors}, "
                    f"cluster_size={g.cluster_size}, clusters={g.cluster_count}, "
                    f"root={g.root_cluster}, free={card.free_cluster_count()}"
                )
            elif args.command == "ls":
                for e in card.ls(args.path):
                    print(e.name + ("/" if e.is_directory else f" ({e.data_length} B)"))
            elif args.command == "mkdir":
                card.mkdir(args.path)
            elif args.command == "put":
                with args.host_file.open("rb") as src:
                    sz, crc = card.put(src, args.path)
                print(f"{args.path}: {sz} bytes verified, CRC32 {crc:08x}")
            elif args.command == "get":
                card.get(args.path, args.host_out)
    except (OSError, ValueError) as exc:
        ap.exit(1, f"{ap.prog}: {exc}\n")


if __name__ == "__main__":
    main()
