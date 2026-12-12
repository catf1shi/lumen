#!/usr/bin/env python3
"""List and edit files in an offline MBR/FAT32 SD card image."""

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
ENTRY_SIZE = 32
FAT_MASK = 0x0FFFFFFF
END_OF_CHAIN = 0x0FFFFFF8
DIRECTORY = 0x10
VOLUME_LABEL = 0x08
LONG_NAME = 0x0F
DELETED = 0xE5
SHORT_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789$%'-_@~`!(){}^#&"


@dataclass(frozen=True)
class BPB:
    partition_lba: int
    total_sectors: int
    sectors_per_cluster: int
    reserved_sectors: int
    fat_count: int
    fat_sectors: int
    root_cluster: int
    label: str

    @property
    def cluster_size(self):
        return self.sectors_per_cluster * SECTOR_SIZE

    @property
    def fat_size(self):
        return self.fat_sectors * SECTOR_SIZE

    @property
    def fat_offset(self):
        return (self.partition_lba + self.reserved_sectors) * SECTOR_SIZE

    @property
    def data_offset(self):
        return self.fat_offset + self.fat_count * self.fat_size

    @property
    def cluster_count(self):
        data_sectors = self.total_sectors - self.reserved_sectors - self.fat_count * self.fat_sectors
        return data_sectors // self.sectors_per_cluster

    def cluster_offset(self, cluster):
        return self.data_offset + (cluster - 2) * self.cluster_size


def parse_mbr(mbr, image_size):
    if len(mbr) != SECTOR_SIZE or mbr[510:] != b'\x55\xaa':
        raise ValueError("invalid MBR signature")
    partitions = [entry for entry in range(446, 510, 16) if mbr[entry + 4]]
    if len(partitions) != 1 or mbr[partitions[0] + 4] not in (0x0B, 0x0C):
        raise ValueError("expected one FAT32 MBR partition")
    start, sectors = struct.unpack_from('<II', mbr, partitions[0] + 8)
    if not start or not sectors or (start + sectors) * SECTOR_SIZE > image_size:
        raise ValueError("partition extends outside the image")
    return start, sectors


def parse_bpb(boot, partition_lba, partition_sectors):
    if len(boot) != SECTOR_SIZE or boot[510:] != b'\x55\xaa':
        raise ValueError("invalid FAT32 boot sector signature")
    bps, spc, reserved, copies, root_entries, total16, _, fat16 = struct.unpack_from(
        '<HBHBHHBH', boot, 11)
    total, fat_sectors, flags, version, root = struct.unpack_from('<IIHHI', boot, 32)
    if (bps != SECTOR_SIZE or not 0 < spc <= 128 or spc & (spc - 1)
            or not reserved or copies not in (1, 2) or root_entries or total16 or fat16
            or not 0 < total <= partition_sectors or not fat_sectors or version):
        raise ValueError("unsupported FAT32 BPB geometry")
    if flags & 0x80:
        raise ValueError("expected mirrored FATs")
    bpb = BPB(partition_lba, total, spc, reserved, copies, fat_sectors, root,
              boot[71:82].decode('cp437').rstrip())
    if (not 65525 <= bpb.cluster_count <= 0x0FFFFFEE
            or bpb.cluster_count + 2 > bpb.fat_size // 4
            or not 2 <= root < bpb.cluster_count + 2):
        raise ValueError("invalid FAT32 data area or root cluster")
    return bpb


def fat_entry(fat, cluster):
    return struct.unpack_from('<I', fat, cluster * 4)[0] & FAT_MASK


def set_fat_entry(fat, cluster, value):
    offset = cluster * 4
    reserved_bits = struct.unpack_from('<I', fat, offset)[0] & ~FAT_MASK
    struct.pack_into('<I', fat, offset, reserved_bits | value)


def cluster_chain(fat, start, cluster_count):
    chain = []
    seen = set()
    while True:
        if not 2 <= start < cluster_count + 2 or start in seen:
            raise ValueError(f"invalid or cyclic FAT chain at cluster {start}")
        seen.add(start)
        chain.append(start)
        start = fat_entry(fat, start)
        if start >= END_OF_CHAIN:
            return chain


def free_clusters(fat, cluster_count):
    return (cluster for cluster in range(2, cluster_count + 2) if fat_entry(fat, cluster) == 0)


def link_clusters(fat, clusters):
    for cluster, following in zip(clusters, clusters[1:]):
        set_fat_entry(fat, cluster, following)
    if clusters:
        set_fat_entry(fat, clusters[-1], FAT_MASK)


def allocate_clusters(fat, count, cluster_count):
    clusters = []
    if count:
        for cluster in free_clusters(fat, cluster_count):
            clusters.append(cluster)
            if len(clusters) == count:
                break
        if len(clusters) != count:
            raise ValueError("not enough free clusters")
    link_clusters(fat, clusters)
    return clusters


def short_name(raw, case_flags=0):
    if raw[0] == 0x05:
        raw = b'\xe5' + raw[1:]
    stem = raw[:8].rstrip(b' ').decode('cp437')
    ext = raw[8:].rstrip(b' ').decode('cp437')
    if case_flags & 0x08:
        stem = stem.lower()
    if case_flags & 0x10:
        ext = ext.lower()
    return f'{stem}.{ext}' if ext else stem


def short_checksum(raw):
    result = 0
    for byte in raw:
        result = (((result >> 1) | ((result & 1) << 7)) + byte) & 0xFF
    return result


def decode_long_name(rows, raw_short):
    if not rows or len(rows) > 20 or rows[0][0] != (len(rows) | 0x40):
        return None
    checksum = short_checksum(raw_short)
    pieces = []
    for order, row in enumerate(reversed(rows), 1):
        if order == len(rows):
            order |= 0x40
        if row[0] != order or row[12] or row[13] != checksum or row[26:28] != b'\0\0':
            return None
        pieces.append(row[1:11] + row[14:26] + row[28:32])
    units = struct.unpack(f'<{13 * len(rows)}H', b''.join(pieces))
    if 0 in units:
        end = units.index(0)
        if any(unit != 0xFFFF for unit in units[end + 1:]):
            return None
        units = units[:end]
    if not 0 < len(units) <= 255 or 0xFFFF in units:
        return None
    try:
        return struct.pack(f'<{len(units)}H', *units).decode('utf-16le')
    except UnicodeDecodeError:
        return None


@dataclass(frozen=True)
class DirectoryEntry:
    name: str
    alias: str
    row: bytes
    offsets: tuple

    @property
    def is_directory(self):
        return bool(self.row[11] & DIRECTORY)

    @property
    def cluster(self):
        high = struct.unpack_from('<H', self.row, 20)[0]
        low = struct.unpack_from('<H', self.row, 26)[0]
        return ((high << 16) | low) & FAT_MASK

    @property
    def size(self):
        return struct.unpack_from('<I', self.row, 28)[0]


def directory_entries(slots):
    """Parse (image offset, raw directory row) pairs, in FAT chain order."""
    long_slots = []
    for offset, row in slots:
        if row[0] == 0:
            break
        if row[0] == DELETED:
            long_slots.clear()
            continue
        if row[11] == LONG_NAME:
            if row[0] & 0x40:
                long_slots.clear()
            if len(long_slots) <= 20:
                long_slots.append((offset, row))
            continue
        if not row[11] & VOLUME_LABEL and row[:11] not in (b'.          ', b'..         '):
            alias = short_name(row[:11], row[12])
            name = decode_long_name([long_row for _, long_row in long_slots], row[:11])
            offsets = tuple(long_offset for long_offset, _ in long_slots) if name else ()
            yield DirectoryEntry(name or alias, alias, row, offsets + (offset,))
        long_slots.clear()


def path_components(path):
    if not path.startswith('/'):
        raise ValueError("card paths must start with /")
    if path == '/':
        return []
    parts = path.removesuffix('/').split('/')[1:]
    for name in parts:
        if (not name or name[-1] in ' .' or len(name.encode('utf-16le')) > 510
                or any(ord(char) < 32 or char in '"*/:<>?\\|\uffff' for char in name)):
            raise ValueError(f"invalid FAT filename: {name!r}")
    return parts


def name_entries(name, existing):
    """Return the unique short alias and any preceding VFAT entries."""
    stem, dot, ext = name.rpartition('.')
    if not dot:
        stem, ext = name, ''
    occupied = {name.casefold() for entry in existing for name in (entry.name, entry.alias)}

    def pack_short(stem, ext):
        return (stem.ljust(8) + ext.ljust(3)).encode('ascii')

    stem, ext = stem.upper(), ext.upper()
    if 0 < len(stem) <= 8 and len(ext) <= 3 and all(char in SHORT_CHARS for char in stem + ext):
        alias = pack_short(stem, ext)
        if short_name(alias).casefold() not in occupied:
            return alias, encode_long_name(name, alias) if name != short_name(alias) else []

    stem = ''.join(char for char in stem if char in SHORT_CHARS) or '_'
    ext = ''.join(char for char in ext if char in SHORT_CHARS)[:3]
    for number in range(1, len(occupied) + 2):
        suffix = f'~{number}'
        alias = pack_short(stem[:8 - len(suffix)] + suffix, ext)
        if short_name(alias).casefold() not in occupied:
            return alias, encode_long_name(name, alias)
    raise ValueError("no unused short filename alias")


def encode_long_name(name, alias):
    raw = name.encode('utf-16le')
    if len(raw) % 26:
        raw += b'\0\0' + b'\xff\xff' * ((-len(raw) - 2) % 26 // 2)
    rows = []
    checksum = short_checksum(alias)
    for offset in range(0, len(raw), 26):
        piece = raw[offset:offset + 26]
        order = len(rows) + 1
        if offset + 26 == len(raw):
            order |= 0x40
        rows.append(bytes([order]) + piece[:10] + bytes([LONG_NAME, 0, checksum])
                    + piece[10:22] + b'\0\0' + piece[22:])
    return rows[::-1]


def update_short_entry(row, cluster, size):
    entry = bytearray(row)
    now = datetime.now()
    date = (min(2107, max(1980, now.year)) - 1980) << 9 | now.month << 5 | now.day
    time = now.hour << 11 | now.minute << 5 | now.second // 2
    if entry[16:18] == b'\0\0':
        struct.pack_into('<HHH', entry, 14, time, date, date)
    struct.pack_into('<H', entry, 20, cluster >> 16)
    struct.pack_into('<HHHI', entry, 22, time, date, cluster & 0xFFFF, size)
    return entry


def new_short_entry(alias, attr, cluster, size=0):
    return update_short_entry(alias + bytes([attr]) + bytes(20), cluster, size)


def find_entry(entries, name):
    key = name.casefold()
    return next((entry for entry in entries if key in (entry.name.casefold(), entry.alias.casefold())),
                None)


class FAT32Image:
    """Read and edit a seekable, offline card image."""

    def __init__(self, image):
        self.image = image
        metadata = os.fstat(image.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("expected a regular raw image file")
        start, sectors = parse_mbr(self._read(0, SECTOR_SIZE), metadata.st_size)
        self.bpb = parse_bpb(self._read(start * SECTOR_SIZE, SECTOR_SIZE), start, sectors)
        self.fat = self._read_fat()

    def _read(self, offset, count):
        self.image.seek(offset)
        data = self.image.read(count)
        if len(data) != count:
            raise OSError(f"short image read at byte {offset}")
        return data

    def _write(self, offset, data):
        self.image.seek(offset)
        if self.image.write(data) != len(data):
            raise OSError(f"short image write at byte {offset}")

    def _read_fat(self):
        bpb = self.bpb
        fat = self._read(bpb.fat_offset, bpb.fat_size)
        for copy in range(1, bpb.fat_count):
            if self._read(bpb.fat_offset + copy * bpb.fat_size, bpb.fat_size) != fat:
                raise ValueError("FAT copies disagree")
        return fat

    @contextmanager
    def _edit(self):
        """Save modified live bytes for rollback if the edit raises an exception."""
        original_fat = self.fat
        undo = []
        with tempfile.TemporaryFile() as backup:
            def write(offset, data, preserve=True):
                if preserve:
                    previous = self._read(offset, len(data))
                    position = backup.tell()
                    backup.write(previous)
                    undo.append((offset, position, len(previous)))
                self._write(offset, data)

            try:
                yield write
                self.image.flush()
                os.fsync(self.image.fileno())
            except BaseException:
                self.fat = original_fat
                for offset, position, size in reversed(undo):
                    backup.seek(position)
                    self._write(offset, backup.read(size))
                self.image.flush()
                os.fsync(self.image.fileno())
                raise

    def _commit_fat(self, write, fat):
        bpb = self.bpb
        for sector in range(0, bpb.fat_size, SECTOR_SIZE):
            new = fat[sector:sector + SECTOR_SIZE]
            if new != self.fat[sector:sector + SECTOR_SIZE]:
                for copy in range(bpb.fat_count):
                    write(bpb.fat_offset + copy * bpb.fat_size + sector, new)
        self.image.flush()
        self.fat = self._read_fat()
        if self.fat != fat:
            raise OSError("FAT readback verification failed")

    def _chain(self, start):
        return cluster_chain(self.fat, start, self.bpb.cluster_count)

    def _slots(self, chain):
        for cluster in chain:
            base = self.bpb.cluster_offset(cluster)
            data = self._read(base, self.bpb.cluster_size)
            for index in range(0, len(data), ENTRY_SIZE):
                yield base + index, data[index:index + ENTRY_SIZE]

    def _entries(self, cluster):
        return list(directory_entries(self._slots(self._chain(cluster))))

    def _directory(self, parts):
        cluster = self.bpb.root_cluster
        for part in parts:
            entry = find_entry(self._entries(cluster), part)
            if entry is None:
                raise FileNotFoundError(part)
            if not entry.is_directory:
                raise NotADirectoryError(part)
            cluster = entry.cluster
        return cluster

    def _parent(self, path):
        parts = path_components(path)
        if not parts:
            raise ValueError("the path must name an entry inside the root directory")
        return self._directory(parts[:-1]), parts[-1]

    def ls(self, path='/'):
        return self._entries(self._directory(path_components(path)))

    def _file(self, path):
        parent, name = self._parent(path)
        entry = find_entry(self._entries(parent), name)
        if entry is None:
            raise FileNotFoundError(path)
        if entry.is_directory:
            raise IsADirectoryError(path)
        return entry

    def _file_chain(self, entry):
        clusters = self._chain(entry.cluster) if entry.cluster else []
        expected = (entry.size + self.bpb.cluster_size - 1) // self.bpb.cluster_size
        if len(clusters) != expected:
            raise ValueError(f"FAT chain length does not match file size: {entry.name}")
        return clusters

    def _file_chunks(self, entry):
        remaining = entry.size
        for cluster in self._file_chain(entry):
            count = min(remaining, self.bpb.cluster_size)
            yield self._read(self.bpb.cluster_offset(cluster), count)
            remaining -= count

    def _reserve_slots(self, parent, count, fat):
        chain = self._chain(parent)
        slots = self._slots(chain)
        available = []
        past_end = False
        for offset, row in slots:
            past_end = past_end or row[0] == 0
            if past_end or row[0] == DELETED:
                available.append(offset)
                if len(available) == count:
                    following = next(slots, None) if past_end else None
                    return available, following[0] if following else None, []
            else:
                available.clear()

        slots_per_cluster = self.bpb.cluster_size // ENTRY_SIZE
        needed = count - len(available)
        extension = allocate_clusters(fat, (needed + slots_per_cluster - 1) // slots_per_cluster,
                                      self.bpb.cluster_count)
        set_fat_entry(fat, chain[-1], extension[0])
        for cluster in extension:
            base = self.bpb.cluster_offset(cluster)
            available.extend(range(base, base + self.bpb.cluster_size, ENTRY_SIZE))
        return available[:count], None, extension

    def _insert(self, write, fat, reservation, rows):
        offsets, end, extension = reservation
        for cluster in extension:
            write(self.bpb.cluster_offset(cluster), bytes(self.bpb.cluster_size), preserve=False)
        self._commit_fat(write, fat)
        if end is not None:
            write(end, b'\0')
        for offset, row in zip(offsets, rows):
            write(offset, row)

    def mkdir(self, path):
        parent, name = self._parent(path)
        entries = self._entries(parent)
        if find_entry(entries, name) is not None:
            raise FileExistsError(path)
        alias, long_rows = name_entries(name, entries)
        fat = bytearray(self.fat)
        reservation = self._reserve_slots(parent, len(long_rows) + 1, fat)
        cluster, = allocate_clusters(fat, 1, self.bpb.cluster_count)
        parent_ref = 0 if parent == self.bpb.root_cluster else parent
        dots = (new_short_entry(b'.          ', DIRECTORY, cluster)
                + new_short_entry(b'..         ', DIRECTORY, parent_ref))
        with self._edit() as write:
            write(self.bpb.cluster_offset(cluster), dots.ljust(self.bpb.cluster_size, b'\0'),
                  preserve=False)
            self._insert(write, fat, reservation,
                         long_rows + [new_short_entry(alias, DIRECTORY, cluster)])

    def put(self, source, path):
        source_stat = os.fstat(source.fileno())
        if not stat.S_ISREG(source_stat.st_mode) or source_stat.st_size > 0xFFFFFFFF:
            raise ValueError("expected a regular source file of at most 4 GiB minus one byte")
        if os.path.samestat(source_stat, os.fstat(self.image.fileno())):
            raise ValueError("source file is the image itself")

        parent, name = self._parent(path)
        entries = self._entries(parent)
        existing = find_entry(entries, name)
        fat = bytearray(self.fat)
        old_clusters = set()
        if existing is None:
            alias, long_rows = name_entries(name, entries)
            reservation = self._reserve_slots(parent, len(long_rows) + 1, fat)
        else:
            if existing.is_directory:
                raise IsADirectoryError(path)
            old_clusters = set(self._file_chain(existing))
            for cluster in old_clusters:
                set_fat_entry(fat, cluster, 0)

        size = source_stat.st_size
        cluster_size = self.bpb.cluster_size
        chain = allocate_clusters(fat, (size + cluster_size - 1) // cluster_size,
                                  self.bpb.cluster_count)
        start = chain[0] if chain else 0
        source.seek(0)
        with self._edit() as write:
            input_crc = 0
            remaining = size
            for cluster in chain:
                count = min(remaining, cluster_size)
                chunk = source.read(count)
                if len(chunk) != count:
                    raise OSError("source file shrank during copy")
                input_crc = zlib.crc32(chunk, input_crc)
                write(self.bpb.cluster_offset(cluster), chunk, preserve=cluster in old_clusters)
                remaining -= count
            if source.read(1):
                raise OSError("source file grew during copy")

            if existing is None:
                row = new_short_entry(alias, 0x20, start, size)
                self._insert(write, fat, reservation, long_rows + [row])
            else:
                self._commit_fat(write, fat)
                write(existing.offsets[-1], update_short_entry(existing.row, start, size))

            self.image.flush()
            entry = self._file(path)
            if entry.size != size or entry.cluster != start:
                raise OSError("directory entry readback verification failed")
            source.seek(0)
            card_crc = 0
            for chunk in self._file_chunks(entry):
                if source.read(len(chunk)) != chunk:
                    raise OSError("file readback differs from source")
                card_crc = zlib.crc32(chunk, card_crc)
            if source.read(1) or card_crc != input_crc:
                raise OSError("file readback CRC32 differs from source")
        return size, card_crc

    def get(self, path, output):
        entry = self._file(path)
        if output.exists() and os.path.samestat(output.stat(), os.fstat(self.image.fileno())):
            raise ValueError("output file is the image itself")
        fd, name = tempfile.mkstemp(dir=output.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'wb') as extracted:
                for chunk in self._file_chunks(entry):
                    extracted.write(chunk)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)

    def rm(self, path):
        entry = self._file(path)
        fat = bytearray(self.fat)
        for cluster in self._file_chain(entry):
            set_fat_entry(fat, cluster, 0)
        with self._edit() as write:
            for offset in entry.offsets:
                write(offset, bytes([DELETED]))
            self._commit_fat(write, fat)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    ls = commands.add_parser('ls', help='list a directory')
    ls.add_argument('img', type=Path)
    ls.add_argument('--path', default='/')
    for name, help_text in (
        ('mkdir', 'create a directory under an existing parent'),
        ('put', 'copy a host file onto the image and verify the readback'),
        ('get', 'extract a file to the host'),
        ('rm', 'delete a file'),
        ('info', 'show FAT32 volume geometry'),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument('img', type=Path)
        if name == 'put':
            command.add_argument('host_file', type=Path)
        if name != 'info':
            command.add_argument('path')
        if name == 'get':
            command.add_argument('host_out', type=Path)
    args = parser.parse_args()
    writing = args.command in ('mkdir', 'put', 'rm')
    try:
        with args.img.open('r+b' if writing else 'rb') as image:
            if os.name == 'posix':
                import fcntl
                lock = fcntl.LOCK_EX if writing else fcntl.LOCK_SH
                fcntl.flock(image, lock | fcntl.LOCK_NB)
            card = FAT32Image(image)
            if args.command == 'ls':
                for entry in card.ls(args.path):
                    print(entry.name + ('/' if entry.is_directory else ''))
            elif args.command == 'info':
                bpb = card.bpb
                free = sum(1 for _ in free_clusters(card.fat, bpb.cluster_count))
                print(f'FAT32 volume {bpb.label}\n'
                      f'Partition start LBA: {bpb.partition_lba}\n'
                      f'Bytes per sector: {SECTOR_SIZE}\n'
                      f'Bytes per cluster: {bpb.cluster_size}\n'
                      f'Reserved sectors: {bpb.reserved_sectors}\n'
                      f'FAT copies: {bpb.fat_count} ({bpb.fat_sectors} sectors each)\n'
                      f'Root cluster: {bpb.root_cluster}\n'
                      f'Free clusters: {free}/{bpb.cluster_count}')
            elif args.command == 'mkdir':
                card.mkdir(args.path)
            elif args.command == 'put':
                with args.host_file.open('rb') as source:
                    size, crc = card.put(source, args.path)
                print(f'{args.path}: {size} bytes verified, CRC32 {crc:08x}')
            elif args.command == 'get':
                card.get(args.path, args.host_out)
            elif args.command == 'rm':
                card.rm(args.path)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')


if __name__ == '__main__':
    main()
