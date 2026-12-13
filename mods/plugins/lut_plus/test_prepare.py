import re
import subprocess
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from mods.plugins.lut_plus.prepare import prepare, title, convert, HEADER, RECORD


class LutTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bank = self.root / "Film"
        self.bank.mkdir()
        self.cube = self.bank / "b.cube"
        self.source = 'TITLE "琥珀"\nLUT_3D_SIZE 9\n' + "0 0.5 1\n"*729
        self.cube.write_text(self.source)

    def test_catalog(self):
        (self.bank / 'A.CUBE').write_text(self.source.replace("琥珀", "First"))
        dest = prepare(self.root, [self.bank])
        index = (dest / "INDEX.BIN").read_bytes()
        rows = index[16:]
        self.assertEqual(HEADER.unpack_from(index), (b'LUT1', 1, 228, zlib.crc32(rows)))
        self.assertEqual(RECORD.unpack_from(rows, 76)[3][:10], title('First'))
        rgb = (dest / "B01S02.LUT").read_bytes()
        self.assertEqual(rgb, struct.pack('<3H', 0, 32768, 65535)*729)
        self.assertEqual(RECORD.unpack_from(rows, 152)[:3], (9, len(rgb), zlib.crc32(rgb)))
        with self.assertRaises(FileExistsError):
            prepare(self.root, [self.bank])

    def test_limits(self):
        for i in range(38):
            (self.bank / f'{i}.cube').write_text(self.source)
        self.assertTrue((prepare(self.root, [self.bank]) / "B01S39.LUT").is_file())
        (self.bank / "overflow.cube").write_text(self.source)
        with self.assertRaises(ValueError):
            prepare(self.root / "new", [self.bank])
        for name in ("", "a"*32, "a\0b", "🙂"*16):
            with self.assertRaises(ValueError):
                title(name)

    def test_invalid(self):
        for text in (self.source[:-10], self.source+"1 0 0", self.source.replace("0.5", "nan"),
                     self.source.replace("0.5", "1.1"), "DOMAIN_MIN -1 0 0\n"+self.source):
            self.cube.write_text(text)
            with self.assertRaises(ValueError):
                convert(self.cube)

    def test_host(self):
        exe = self.root / "test-runtime"
        src = Path(__file__).with_name("test_runtime.c")
        subprocess.run(["clang", "-std=c11", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

    def test_raw_cube(self):
        exe = self.root / "test-cube"
        src = Path(__file__).with_name("test_cube.c")
        subprocess.run(["clang", "-std=c11", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

    def test_v37(self):
        raw = next(Path('work/dec_v37_full').glob('06*raw*'), None)
        if not raw:
            self.skipTest("local 06 image unavailable")
        data = raw.read_bytes()
        sites = Path(__file__).with_name('sites.h').read_text()
        sites += Path(__file__).with_name('raw_catalog.h').read_text()
        pairs = re.findall(r'(0x[0-9a-f]+)ULL,\s*(0x[0-9a-f]+)u', sites)
        self.assertGreaterEqual(len(pairs), 41)
        for addr, word in pairs:
            self.assertEqual(struct.unpack_from('<I', data, int(addr, 16)-0x11ca36000)[0],
                             int(word, 16), addr)
