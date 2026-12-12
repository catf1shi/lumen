#!/usr/bin/env python3
"""Unit tests for tools/packaging/exfat_image.py."""

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.packaging.exfat_image import (  # noqa: E402
    ExFATImage,
    SECTOR_SIZE,
    boot_checksum,
    default_upcase_table,
    expand_upcase_table,
    format_exfat,
    name_hash,
)


class ExFATImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="exfat-test-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.img = self.dir / "card64g.raw"
        format_exfat(self.img, size_gib=64, label="LUMIX")

    def test_mkfs_64g_sparse_and_checksums(self):
        self.assertEqual(self.img.stat().st_size, 64 * 1024 * 1024 * 1024)
        with self.img.open("rb") as fh:
            card = ExFATImage(fh)
            self.assertEqual(card.geom.cluster_size, 128 * 1024)
            self.assertEqual(card.geom.root_cluster, 4)
            self.assertGreater(card.free_cluster_count(), 500000)
            # Backup VBR matches main VBR byte-for-byte
            part_off = card.geom.partition_lba * SECTOR_SIZE
            main_boot = card._read(part_off, 12 * SECTOR_SIZE)
            bak_boot = card._read(part_off + 12 * SECTOR_SIZE, 12 * SECTOR_SIZE)
            self.assertEqual(main_boot, bak_boot)
            ck = boot_checksum(main_boot[: 11 * SECTOR_SIZE])
            self.assertEqual(struct.unpack_from("<I", main_boot, 11 * SECTOR_SIZE)[0], ck)
            raw_uc = default_upcase_table()
            self.assertLess(len(raw_uc), 0x10000)
            self.assertEqual(len(expand_upcase_table(raw_uc)), 65536 * 2)

    def test_mkdir_put_get_and_overwrite(self):
        src1 = self.dir / "a.bin"
        src1.write_bytes(b"HELLO.LMOD!" * 20)
        src2 = self.dir / "b.bin"
        src2.write_bytes(b"\x5A" * (128 * 1024 + 777))  # >1 cluster (multi-cluster)

        with self.img.open("r+b") as fh:
            card = ExFATImage(fh)
            before_free = card.free_cluster_count()
            card.mkdir("/LUMIX")
            with src1.open("rb") as s:
                sz, _ = card.put(s, "/LUMIX/AUTO.LMD")
                self.assertEqual(sz, len(src1.read_bytes()))
            # Case-insensitive lookup via Up-case Table
            out1 = self.dir / "out1.bin"
            card.get("/lumix/auto.lmd", out1)
            self.assertEqual(out1.read_bytes(), src1.read_bytes())

            # Overwrite growing across cluster boundary
            with src2.open("rb") as s:
                card.put(s, "/LUMIX/AUTO.LMD")
            out2 = self.dir / "out2.bin"
            card.get("/LUMIX/AUTO.LMD", out2)
            self.assertEqual(out2.read_bytes(), src2.read_bytes())

            # Overwrite shrinking back
            with src1.open("rb") as s:
                card.put(s, "/LUMIX/AUTO.LMD")
            out3 = self.dir / "out3.bin"
            card.get("/LUMIX/AUTO.LMD", out3)
            self.assertEqual(out3.read_bytes(), src1.read_bytes())
            self.assertEqual(card.free_cluster_count(), before_free - 2)

    def test_fat_chained_read_supported(self):
        """Simulate an RTOS-written file that clears NoFatChain and uses FAT links."""
        src = self.dir / "log.txt"
        src.write_bytes(b"HELLO.LMOD OK\n")
        with self.img.open("r+b") as fh:
            card = ExFATImage(fh)
            card.mkdir("/LUMIX")
            with src.open("rb") as s:
                card.put(s, "/LUMIX/LOADER.LOG")
            entry = card._find(card.ls("/LUMIX"), "LOADER.LOG")
            # Clear NoFatChain bit (0x03 -> 0x01) and recompute SetChecksum
            from tools.packaging.exfat_image import _rot_checksum16
            stream_off = entry.offsets[1]
            row = bytearray(card._read(stream_off, 32))
            row[1] = 0x01
            card._write(stream_off, bytes(row))
            set_blob = b"".join(card._read(o, 32) for o in entry.offsets)
            new_ck = _rot_checksum16(set_blob, skip=(2, 3))
            f_row = bytearray(card._read(entry.offsets[0], 32))
            struct.pack_into("<H", f_row, 2, new_ck)
            card._write(entry.offsets[0], bytes(f_row))

            out = self.dir / "log_out.txt"
            card.get("/LUMIX/LOADER.LOG", out)
            self.assertEqual(out.read_bytes(), b"HELLO.LMOD OK\n")

    def test_cli_roundtrip_and_name_hash(self):
        img4 = self.dir / "card4g.raw"
        subprocess.run([sys.executable, str(ROOT / "tools/packaging/exfat_image.py"), "mkfs", str(img4), "--size-gib", "4"], check=True)
        subprocess.run([sys.executable, str(ROOT / "tools/packaging/exfat_image.py"), "mkdir", str(img4), "/LUMIX"], check=True)
        src = self.dir / "mod.bin"
        src.write_bytes(b"\x11\x22\x33\x44" * 16)
        subprocess.run([sys.executable, str(ROOT / "tools/packaging/exfat_image.py"), "put", str(img4), str(src), "/LUMIX/AUTO.LMD"], check=True)
        out = self.dir / "got.bin"
        subprocess.run([sys.executable, str(ROOT / "tools/packaging/exfat_image.py"), "get", str(img4), "/LUMIX/AUTO.LMD", str(out)], check=True)
        self.assertEqual(out.read_bytes(), src.read_bytes())
        with img4.open("rb") as fh:
            card = ExFATImage(fh)
            self.assertEqual(name_hash("auto.lmd", card.upcase), name_hash("AUTO.LMD", card.upcase))


if __name__ == "__main__":
    unittest.main()
