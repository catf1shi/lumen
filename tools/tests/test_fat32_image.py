"""Tests against sparse cards created by the emulator's own formatter."""

from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.packaging import fat32_image as fat32


EMULATOR = ROOT / 's5m2-emulator' / 'emulator'
FORMATTER = runpy.run_path(str(EMULATOR / 'tools' / 'make-sd-card.py'))
PHOTO = EMULATOR / 'tests' / 'fixtures' / 'P1000001.JPG'
PHOTO_PATH = '/DCIM/100_PANA/P1000001.JPG'
CLUSTER_SIZE = FORMATTER['CLUSTER_BYTES']


class FAT32ImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.image = self.directory / 'card.raw'
        self.source = self.directory / 'source'
        self.output = self.directory / 'output'
        self.file = self.image.open('w+b')
        self.addCleanup(self.file.close)
        FORMATTER['write_volume'](self.file)
        self.card = fat32.FAT32Image(self.file)

    def cli(self, command, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'packaging' / 'fat32_image.py'), command, str(self.image),
             *map(str, args)], check=True, capture_output=True, text=True,
        ).stdout

    def put(self, path, data):
        self.source.write_bytes(data)
        with self.source.open('rb') as source:
            return self.card.put(source, path)

    def read_file(self, path):
        self.card.get(path, self.output)
        return self.output.read_bytes()

    def raw(self, offset, length):
        self.file.seek(offset)
        return self.file.read(length)

    def cluster_contents(self, cluster):
        return self.raw(self.card.bpb.cluster_offset(cluster), CLUSTER_SIZE)

    def assert_fat_copies_equal(self):
        bpb = self.card.bpb
        self.assertEqual(self.raw(bpb.fat_offset, bpb.fat_size),
                         self.raw(bpb.fat_offset + bpb.fat_size, bpb.fat_size))

    def test_empty_card_ls_and_info(self):
        self.assertEqual(self.card.ls(), [])
        self.assertEqual(self.cli('ls'), '')
        info = self.cli('info')
        for line in ('FAT32 volume LUMIX', 'Partition start LBA: 8192',
                     'Bytes per cluster: 32768', 'FAT copies: 2 (1023 sectors each)'):
            self.assertIn(line, info)

    def test_cli_mkdir_put_get_ls(self):
        data = bytes(range(256)) * 389
        self.source.write_bytes(data)
        self.cli('mkdir', '/LUMIX')
        status = self.cli('put', self.source, '/LUMIX/AUTO.LMOD')
        self.assertIn(f'{len(data)} bytes verified, CRC32 {zlib.crc32(data):08x}', status)
        self.assertEqual(self.cli('ls'), 'LUMIX/\n')
        self.assertEqual(self.cli('ls', '--path', '/lumix'), 'AUTO.LMOD\n')
        self.cli('get', '/lumix/auto.lmod', self.output)
        self.assertEqual(self.output.read_bytes(), data)
        with self.image.open('rb') as image:
            entry, = fat32.FAT32Image(image).ls('/LUMIX')
        self.assertEqual(entry.alias, 'AUTO~1.LMO')
        self.assertEqual(len(entry.offsets), 2)
        self.assert_fat_copies_equal()

    def test_overwrite_shrinks_and_grows_without_duplicate_entries(self):
        path = '/AUTO.LMOD'
        self.put(path, b'A' * (2 * CLUSTER_SIZE + 33))
        initial_entry, = self.card.ls()
        initial_chain = fat32.cluster_chain(self.card.fat, initial_entry.cluster,
                                            self.card.bpb.cluster_count)
        data = b'new'
        self.assertEqual(self.put('/auto.lmod', data), (len(data), zlib.crc32(data)))
        short_entry, = self.card.ls()
        self.assertEqual(short_entry.name, 'AUTO.LMOD')
        self.assertEqual(short_entry.offsets, initial_entry.offsets)
        for cluster in set(initial_chain) - {short_entry.cluster}:
            self.assertEqual(fat32.fat_entry(self.card.fat, cluster), 0)
        self.assertEqual(self.read_file(path), data)

        data = b'xyz' * CLUSTER_SIZE + b'longer'
        self.put('/AUTO~1.LMO', data)
        large_entry, = self.card.ls()
        self.assertEqual(large_entry.offsets, initial_entry.offsets)
        self.assertEqual(self.read_file(path), data)
        self.assert_fat_copies_equal()

    def test_nested_directories_and_required_names(self):
        self.card.mkdir('/LUMIX')
        self.card.mkdir('/LUMIX/MODS')
        self.card.mkdir('/LUMIX/MODS/LMOD')
        for name in ('A.LMOD', 'HELLO.LMOD', 'LOADER.CFG'):
            self.put(f'/LUMIX/MODS/{name}', name.encode())
            self.assertEqual(self.read_file(f'/lumix/mods/{name.lower()}'), name.encode())
        lumix, = self.card.ls()
        mods, = self.card.ls('/LUMIX')
        entries = {entry.name: entry for entry in self.card.ls('/LUMIX/MODS')}
        self.assertEqual(entries['LMOD'].alias, 'LMOD')
        self.assertEqual(entries['HELLO.LMOD'].alias, 'HELLO~1.LMO')
        self.assertEqual(entries['LOADER.CFG'].alias, 'LOADER.CFG')
        self.assertEqual(len(entries['LOADER.CFG'].offsets), 1)
        self.assertEqual(len(entries['LMOD'].offsets), 1)

        for entry, parent in ((lumix, 0), (mods, lumix.cluster)):
            rows = self.cluster_contents(entry.cluster)
            for row, name, cluster in ((rows[:32], b'.', entry.cluster),
                                       (rows[32:64], b'..', parent)):
                self.assertEqual(row[:11], name.ljust(11))
                self.assertEqual(row[11], 0x10)
                self.assertEqual(struct.unpack_from('<H', row, 26)[0], cluster)

    def test_preserves_entire_reserved_area_and_existing_photo(self):
        with PHOTO.open('rb') as photo:
            FORMATTER['add_photo'](self.file, photo)
        self.card = fat32.FAT32Image(self.file)
        self.assertEqual(self.read_file(PHOTO_PATH), PHOTO.read_bytes())
        bpb = self.card.bpb
        protected = self.raw(0, bpb.fat_offset)
        photo_entry, = self.card.ls('/DCIM/100_PANA')
        last_photo_cluster = photo_entry.cluster + (photo_entry.size - 1) // CLUSTER_SIZE
        dcim_offset = bpb.cluster_offset(3)
        dcim_size = bpb.cluster_offset(last_photo_cluster + 1) - dcim_offset
        dcim_data = self.raw(dcim_offset, dcim_size)

        self.card.mkdir('/LUMIX')
        self.put('/LUMIX/AUTO.LMOD', b'\xA5' * (CLUSTER_SIZE + 1))
        self.put('/LUMIX/AUTO.LMOD', b'overwrite')
        self.assertEqual(self.raw(0, bpb.fat_offset), protected)
        self.assertEqual(self.raw(dcim_offset, dcim_size), dcim_data)
        self.assertEqual(self.read_file(PHOTO_PATH), PHOTO.read_bytes())
        self.assert_fat_copies_equal()

    def test_long_name_collision_and_zero_length_delete(self):
        self.put('/AUTO~1.LMO', b'first')
        self.put('/AUTO.LMOD', b'second')
        self.put('/AUTO LOAD.LMOD', b'third')
        self.assertEqual([entry.alias for entry in self.card.ls()],
                         ['AUTO~1.LMO', 'AUTO~2.LMO', 'AUTOLO~1.LMO'])
        entry, = [entry for entry in self.card.ls() if entry.name == 'AUTO.LMOD']
        self.assertEqual(self.read_file('/auto~2.lmo'), b'second')
        self.card.rm('/AUTO~2.LMO')
        self.assertEqual(fat32.fat_entry(self.card.fat, entry.cluster), 0)
        for offset in entry.offsets:
            self.assertEqual(self.raw(offset, 1), b'\xe5')
        self.assertEqual(self.put('/HELLO.LMOD', b''), (0, 0))
        new_entry, = [entry for entry in self.card.ls() if entry.name == 'HELLO.LMOD']
        self.assertEqual(new_entry.offsets, entry.offsets)
        self.assertEqual(new_entry.cluster, 0)
        self.assertEqual(self.read_file('/HELLO.LMOD'), b'')
        self.assertEqual(self.read_file('/AUTO~1.LMO'), b'first')
        self.assertEqual(self.read_file('/AUTO LOAD.LMOD'), b'third')

    def test_lfn_crosses_directory_cluster_boundary(self):
        bpb = self.card.bpb
        # Leave a single slot at the end of the root cluster.
        self.file.seek(bpb.cluster_offset(bpb.root_cluster) + 32)
        for number in range(CLUSTER_SIZE // 32 - 2):
            self.file.write(f'F{number:07d}DAT'.encode() + b'\x20' + bytes(20))
        self.file.flush()
        path = '/目录跨簇名称 😀.LMOD'
        self.put(path, b'across a cluster boundary')
        chain = fat32.cluster_chain(self.card.fat, bpb.root_cluster, bpb.cluster_count)
        self.assertEqual(len(chain), 2)
        entry = self.card.ls()[-1]
        self.assertEqual(entry.name, path[1:])
        self.assertEqual(entry.offsets[0], bpb.cluster_offset(bpb.root_cluster) + CLUSTER_SIZE - 32)
        self.assertEqual(entry.offsets[1], bpb.cluster_offset(chain[1]))
        self.assertEqual(self.read_file(path), b'across a cluster boundary')

    def test_overwrite_rolls_back_on_readback_mismatch(self):
        path = '/AUTO.LMOD'
        data = b'original' * (CLUSTER_SIZE // 4)
        self.put(path, data)
        prefix_size = self.card.bpb.data_offset + 3 * CLUSTER_SIZE
        before = self.raw(0, prefix_size)
        with patch.object(self.card, '_file_chunks', return_value=iter([b'wrong'])):
            with self.assertRaisesRegex(OSError, 'readback differs'):
                self.put(path, b'new data')
        self.assertEqual(self.raw(0, prefix_size), before)
        self.assertEqual(self.read_file(path), data)

    def test_invalid_bpb_and_mismatched_fat_are_rejected(self):
        boot = bytearray(self.raw(self.card.bpb.partition_lba * 512, 512))
        boot[13] = 3
        with self.assertRaisesRegex(ValueError, 'BPB geometry'):
            fat32.parse_bpb(boot, self.card.bpb.partition_lba, self.card.bpb.total_sectors)
        self.file.seek(self.card.bpb.fat_offset + self.card.bpb.fat_size + 12)
        self.file.write(b'\x01')
        with self.assertRaisesRegex(ValueError, 'FAT copies disagree'):
            fat32.FAT32Image(self.file)


class FAT32FormatTests(unittest.TestCase):
    def test_allocator_skips_allocated_bad_and_padding_entries(self):
        fat = bytearray(struct.pack('<8I', 0, 0, fat32.FAT_MASK, 0xA0000000,
                                    0x0FFFFFF7, 0, 0, 0))
        self.assertEqual(fat32.allocate_clusters(fat, 2, 4), [3, 5])
        self.assertEqual(struct.unpack_from('<I', fat, 3 * 4)[0], 0xA0000005)
        self.assertEqual(fat32.cluster_chain(fat, 3, 4), [3, 5])
        before = bytes(fat)
        with self.assertRaisesRegex(ValueError, 'not enough free clusters'):
            fat32.allocate_clusters(fat, 1, 4)
        self.assertEqual(fat, before)
        fat32.set_fat_entry(fat, 5, 3)
        with self.assertRaisesRegex(ValueError, 'cyclic FAT chain'):
            fat32.cluster_chain(fat, 3, 4)

    def test_lfn_codec_and_invalid_checksum(self):
        alias = b'AUTO~1  LMO'
        for name in ('AUTO.LMOD', 'A' * 13, '相机文件 😀' * 25, 'A' * 255):
            with self.subTest(name=name):
                rows = fat32.encode_long_name(name, alias)
                self.assertEqual(fat32.decode_long_name(rows, alias), name)
                self.assertIsNone(fat32.decode_long_name(rows, b'AUTO~2  LMO'))


if __name__ == '__main__':
    unittest.main()
