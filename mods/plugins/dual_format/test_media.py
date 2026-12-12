"""Disposable images only. No camera, local firmware assets or mounted devices."""
from pathlib import Path
import tempfile
import unittest
import zlib

from mods.plugins.dual_format.media import create, describe, open_fs, snapshot
from mods.plugins.dual_format.verify import compare, manifest


class MediaTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.card = Path(scratch.name) / 'one.raw'
        self.tree = {'/LUMIX': None, '/LUMIX/EMPTY': None, '/LUMIX/ZERO': b'',
                     '/LUMIX/FILE.DAT': bytes(range(256)) * 1025 + b'!'}
        create(self.card, 'exfat', None, self.tree)

    def test_sparse_sdxc_and_multicluster(self):
        info = describe(self.card)
        self.assertEqual((info['fs'], info['label'], info['cluster'], info['size']),
                         ('exfat', 'TESTONE', 131072, 64 << 30))
        self.assertEqual(info['upcase'], 260)
        self.assertEqual(snapshot(self.card), ({'LUMIX'}, self.tree))
        with self.assertRaises(FileExistsError):
            create(self.card, 'exfat', None, {})
        self.assertEqual(snapshot(self.card)[1], self.tree)

    def test_backup_boot_checksum(self):
        with self.card.open('r+b') as f:
            fs = open_fs(f)
            f.seek((fs.geom.partition_lba + 12) * 512 + 120)
            f.write(b'X')
        with self.assertRaisesRegex(ValueError, 'BootChecksum'):
            describe(self.card)

    def test_directory_checksum(self):
        with self.card.open('r+b') as f:
            entry = open_fs(f).ls('/LUMIX')[0]
            f.seek(entry.offsets[0] + 2)
            checksum = f.read(1)[0]
            f.seek(entry.offsets[0] + 2)
            f.write(bytes([checksum ^ 1]))
        with self.assertRaisesRegex(ValueError, 'entry checksum'):
            snapshot(self.card)

    def test_unallocated_cluster(self):
        with self.card.open('r+b') as f:
            fs = open_fs(f)
            entry = next(e for e in fs.ls('/LUMIX') if e.name == 'FILE.DAT')
            bit = entry.first_cluster - 2 + 2  # last of three contiguous clusters
            f.seek(fs.geom.cluster_offset(fs.bitmap_cluster) + bit // 8)
            f.write(bytes([fs.bitmap[bit // 8] & ~(1 << (bit % 8))]))
        with self.assertRaisesRegex(ValueError, 'unallocated cluster'):
            snapshot(self.card)

    def test_kv_body_and_full_file_comparison(self):
        # A CRC-protected record has a constant CRC residue over the whole file.
        def record(gen):
            data = b'S5KV' + bytes(4) + gen.to_bytes(4, 'little')
            return data + zlib.crc32(data).to_bytes(4, 'little')

        a, b = '/LUMIX/UD_A.BIN', '/LUMIX/UD_B.BIN'
        tree = {a: record(35), b: record(36)}
        self.assertEqual(manifest(tree)[a]['crc32'], manifest(tree)[b]['crc32'])
        self.assertNotEqual(manifest(tree)[a]['body_crc32'], manifest(tree)[b]['body_crc32'])
        with self.assertRaises(AssertionError):
            compare(tree, {a: record(37), b: record(36)})
        corrupt = {a: record(35), b: record(36)[:-1] + bytes([record(36)[-1] ^ 1])}
        with self.assertRaises(AssertionError):
            compare(corrupt, corrupt)
