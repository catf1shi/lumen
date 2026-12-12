"""Offline LUMIX fixture I/O. Never copy a whole 64 GiB source image."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from tools.packaging.exfat_image import (
    ExFATImage, ETYPE_LABEL, ETYPE_UPCASE, format_exfat, name_hash, parse_vbr, _rot_checksum16,
)
from tools.packaging.fat32_image import FAT32Image


def open_fs(stream):
    stream.seek(450)
    return ExFATImage(stream) if stream.read(1) == b'\x07' else FAT32Image(stream)


def describe(card):
    with card.open('rb') as stream:
        fs = open_fs(stream)
        ex = isinstance(fs, ExFATImage)
        geom = fs.geom if ex else fs.bpb
        info = dict(fs='exfat' if ex else 'fat32', size=card.stat().st_size,
                    lba=geom.partition_lba, cluster=geom.cluster_size, label=None)
        if ex:
            # Verify the independent backup VBR too. Mutable flags may differ.
            backup = fs._read((geom.partition_lba + 12) * 512, 12 * 512)
            if parse_vbr(backup, geom.partition_lba, geom.volume_sectors) != geom:
                raise ValueError('exFAT backup geometry differs')
            for _, row in fs._iter_dir_slots(geom.root_cluster):
                if not row[0]:
                    break
                if row[0] == ETYPE_LABEL:
                    info['label'] = row[2:2+2*row[1]].decode('utf-16le')
                elif row[0] == ETYPE_UPCASE:
                    info['upcase'] = struct.unpack_from('<Q', row, 24)[0]
        else:
            info['bpb_label'] = geom.label
            for _, row in fs._slots(fs._chain(geom.root_cluster)):
                if not row[0]:
                    break
                if row[0] != 0xe5 and row[11] == 8:
                    info['label'] = row[:11].decode('cp437').rstrip()
        info['root'] = sorted(e.name + ('/' if e.is_directory else '') for e in fs.ls('/'))
        # The camera may finish creating PRIVATE after the second mount.
        # Record what was actually on this card at shutdown.
        info['native'] = []
        pending = [p for p in ('DCIM/', 'PRIVATE/') if p in info['root']]
        while pending:
            parent = pending.pop()
            for e in fs.ls('/' + parent):
                key = parent + e.name + ('/' if e.is_directory else '')
                info['native'].append(key)
                if e.is_directory:
                    pending.append(key)
        info['native'].sort()
        return info


def check_entry(fs, entry, key):
    rows = b''.join(fs._read(pos, 32) for pos in entry.offsets)
    if _rot_checksum16(rows, skip=(2, 3)) != int.from_bytes(rows[2:4], 'little'):
        raise ValueError(f'exFAT entry checksum mismatch: {key}')
    if name_hash(entry.name, fs.upcase) != int.from_bytes(rows[36:38], 'little'):
        raise ValueError(f'exFAT name hash mismatch: {key}')
    for cluster in fs._chain(entry.first_cluster, entry.data_length, entry.no_fat_chain):
        bit = cluster - 2
        if not fs.bitmap[bit // 8] & (1 << (bit % 8)):
            raise ValueError(f'exFAT unallocated cluster: {key}')


def snapshot(card):
    with card.open('rb') as stream:
        fs = open_fs(stream)
        entries = fs.ls('/')
        root = {entry.name for entry in entries}
        if isinstance(fs, ExFATImage):
            for entry in entries:
                if entry.name == 'LUMIX':
                    check_entry(fs, entry, '/LUMIX')
        result = {}
        pending = ['/LUMIX'] if 'LUMIX' in root else []
        while pending:
            path = pending.pop()
            result[path] = None
            for entry in fs.ls(path):
                key = path + '/' + entry.name
                if key in result or key in pending:
                    raise ValueError(f'duplicate entry: {key}')
                if isinstance(fs, ExFATImage):
                    check_entry(fs, entry, key)
                if entry.is_directory:
                    pending.append(key)
                elif isinstance(fs, ExFATImage):
                    if entry.data_length != entry.valid_data_length:
                        raise ValueError(f'partially initialized stream: {key}')
                    result[key] = fs._read_contiguous_or_chained(
                        entry.first_cluster, entry.data_length, entry.no_fat_chain)
                    if len(result[key]) != entry.data_length:
                        raise ValueError(f'short stream: {key}')
                else:
                    result[key] = b''.join(fs._file_chunks(entry))
        return root, result


def create(card: Path, kind, emulator, tree):
    if card.exists() or card.is_symlink():
        raise FileExistsError(card)
    if kind == 'exfat':
        format_exfat(card, size_gib=64, label='TEST' + card.stem.upper())
    elif kind == 'fat32':
        subprocess.run([sys.executable, emulator / 'emulator/tools/make-sd-card.py', card], check=True)
    else:
        raise ValueError(kind)
    with card.open('r+b') as stream, tempfile.TemporaryFile(dir=card.parent) as tmp:
        fs = open_fs(stream)
        for key, data in sorted(tree.items()):
            if data is None:
                fs.mkdir(key)
            else:
                tmp.seek(0)
                tmp.truncate()
                tmp.write(data)
                tmp.seek(0)
                fs.put(tmp, key)
