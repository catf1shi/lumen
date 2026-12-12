"""Exercise the host plugin, stock V3.7 contracts, and real audio conversions."""
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from mods import build as mod_build
from mods.plugins.shutter_sound import convert_shutter_sound as conv
from mods.plugins.shutter_sound.build_plugin import build_shutter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


class PluginTests(unittest.TestCase):
    def test_host_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "test_runtime"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(HERE / "test_runtime.c"), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    def test_lmod_build(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "SHUTTER.LMD"
            build_shutter(out)
            self.assertEqual(out.read_bytes()[:4], b"LMOD")
            integrated = Path(folder) / "combined" / "SHUTTER.LMD"
            self.assertEqual(mod_build.main(["--features", "all", "--shutter-lmd", str(integrated)]), 0)
            self.assertEqual(integrated.read_bytes(), out.read_bytes())

    def test_native_directory_contract(self):
        parts = ROOT / "work/dec_v37_full"
        binary = parts / "07_postboot1_r.bin"
        if not binary.exists():
            self.skipTest("V3.7 directory caller unavailable")
        image = binary.read_bytes()
        base = 0x11EDB6000

        def word(pc):
            return struct.unpack_from("<I", image, pc-base)[0]

        def branch(pc):
            opcode = word(pc)
            self.assertEqual(opcode >> 26, 0x25)
            return pc + (((opcode & 0x3ffffff) ^ 0x2000000) - 0x2000000) * 4

        def pointer(pc):
            return struct.unpack_from("<Q", image, pc-base)[0]

        source = (HERE / "shutter_catalog.h").read_text().lower()
        for pc, target in ((0x11EE5E558, 0x11CF33620), (0x11EE5A564, 0x11CF33AE0),
                           (0x11EE5A574, 0x11CF33E10)):
            self.assertEqual(branch(pc), target)
            self.assertIn(hex(target) + "ull", source)
        self.assertEqual(pointer(0x11EE5A5D8), 0x11EE59870)
        self.assertEqual(word(0x11EE59878), 0xF9400426)  # callback context[1]
        error_offset = pointer(0x11EE5A5E0) - base
        self.assertTrue(image.startswith(b"ERROR : DFS_FindFirst", error_offset))

    def test_firmware_contracts(self):
        parts = ROOT / "work/dec_v37_full"
        if not all((parts / name).is_file() for name in ("06_compress_pr_raw.bin", "05_program.bin")):
            self.skipTest("Local V3.7 plaintext unavailable")
        image = (parts / "06_compress_pr_raw.bin").read_bytes()
        base = 0x11CA36000
        program = (parts / "05_program.bin").read_bytes()
        table = 0x10FA3DE80 - 0x10F926000 + 0x200
        source = (HERE / "shutter_sound.c").read_text()
        self.assertEqual(conv.MAX_FRAMES * 4, int(re.search(r"#define MAX_BYTES (\d+)u", source)[1]))
        for addr, expected in re.findall(r"FP\((\w+), (0x\w+|1)\)", source):
            va = int(addr if addr.startswith("0x") else
                     re.search(r"#define " + addr + r"\s+(0x[\da-f]+)", source)[1], 16)
            self.assertEqual(struct.unpack_from("<I", image, va-base)[0], int(expected, 0), addr)
        self.assertEqual(struct.unpack_from("<Q", image, 0x11ce1b858-base)[0],
                         base + image.index(b"audio_soundplay_get_data(id:"))
        self.assertEqual(struct.unpack_from("<Q", image, 0x11ce1ba88-base)[0],
                         base + image.index(b"\\sound.raw\0"))
        self.assertIn(b"SampleFreq(0:48KHz, 1:96KHz) BitDepth(0:16bit 1:24bit)", image)
        instructions = {
            0x11CE1D148: 0x110008E0,  # map test selector to driver enums 2/3
            0x11CE1ABB0: 0x52804041,  # 0x0202 packed channel configuration
            0x11CE1B594: 0x9279E294,  # align destination of the stock copy to 128
            0x11CE1AC60: 0xF27E1C7F,  # test page size before rounding down to 1024
            0x11D5D9094: 0xF240181F,  # check 128-byte DMA address alignment
            0x11CE18E28: 0xEB40685F,  # compare start and end in the 64 MiB window
        }
        for address, word in instructions.items():
            self.assertEqual(struct.unpack_from("<I", image, address - base)[0], word)
        lengths = []
        for i in range(28):
            row = struct.unpack_from("<8Q", program, table + i*64)
            self.assertEqual(row[0], i)
            if 14 <= i <= 22:
                lengths.append(row[5])
                for j, addr in enumerate(row[1:5]):
                    size = row[5] * (1 + int(j >= 2))
                    self.assertEqual(addr % 128, 0)
                    pcm = image[addr-base:addr-base+size]
                    self.assertEqual(len(pcm), size)
                    self.assertFalse(pcm.startswith(b"RIFF"))
                    self.assertTrue(any(pcm))
                    self.assertTrue(all(l == r for l, r in struct.iter_unpack("<hh", pcm)))
        self.assertEqual(lengths, [38400,38400,28800,38400,48000,48000,38528,49984,49984])


class ConversionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src = Path(folder.name) / "source.wav"
        self.out = Path(folder.name) / "output.raw"

    def wav(self, data, rate=48000, width=2, channels=1):
        with wave.open(str(self.src), "wb") as stream:
            stream.setparams((channels, width, rate, 0, "NONE", "PCM"))
            stream.writeframes(data)

    @patch.object(shutil, "which", return_value=None)
    def test_wave_endian_channels_resampling(self, _):
        self.wav(bytes([0, 128, 255]), rate=24000, width=1)
        self.assertEqual(conv.convert(self.src, self.out, gain_db=0), 24)
        self.assertEqual(list(struct.iter_unpack("<hh", self.out.read_bytes())),
                         [(x,x) for x in (-32768,-16384,0,16256,32512,32512)])
        self.wav(struct.pack("<4i", -65536, 3*65536, 4*65536, 6*65536), width=4, channels=2)
        conv.convert(self.src, self.out, gain_db=0)
        self.assertEqual(self.out.read_bytes(), struct.pack("<4h",1,1,5,5))
        self.wav(b"\x00\xff\xff", width=3)
        conv.convert(self.src, self.out, gain_db=0)
        self.assertEqual(self.out.read_bytes(), b"\xff"*4)

    @patch.object(shutil, "which", return_value=None)
    def test_boundaries_and_atomic_output(self, _):
        self.wav(b"\x01\x00"*conv.MAX_FRAMES)
        self.assertEqual(conv.convert(self.src, self.out), 65536)
        saved = self.out.read_bytes()
        self.wav(b"\x02\x00"*(conv.MAX_FRAMES + 1))
        with self.assertRaisesRegex(ValueError, "--trim"):
            conv.convert(self.src, self.out)
        self.assertEqual(self.out.read_bytes(), saved)
        self.assertEqual(conv.convert(self.src, self.out, trim=True), 65536)
        with self.assertRaises(ValueError):
            conv.convert(self.src, self.src)
        self.wav(b"")
        with self.assertRaisesRegex(ValueError, "No audio"):
            conv.convert(self.src, self.out)
        self.wav(b"\0\0"*100)
        self.src.write_bytes(self.src.read_bytes()[:-5])
        with self.assertRaisesRegex(ValueError, "Truncated"):
            conv.convert(self.src, self.out)

    def test_gain_and_clipping(self):
        self.wav(b"\x01\x00")
        with patch.object(conv, "decode", return_value=[48000]):
            with self.assertRaisesRegex(ValueError, "clip"):
                conv.convert(self.src, self.out, gain_db=0)
            conv.convert(self.src, self.out, gain_db=-6)
        for gain in [1, -97, float("nan")]:
            with self.assertRaises(ValueError):
                conv.convert(self.src, self.out, gain_db=gain)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg for compressed fixtures")
    def test_real_codecs(self):
        self.wav(struct.pack("<hh", 10000, -6000) * 4410, rate=44100, channels=2)
        for ext in ("wav", "mp3", "m4a", "flac"):
            with self.subTest(ext=ext):
                encoded = self.src.with_name("encoded." + ext)
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.src),
                                str(encoded)], check=True)
                size = conv.convert(encoded, self.out)
                raw = self.out.read_bytes()
                self.assertTrue(15000 <= size <= 24000, size)
                self.assertFalse(raw.startswith(b"RIFF"))
                self.assertTrue(any(raw))
                self.assertTrue(all(a == b for a,b in struct.iter_unpack("<hh",raw)))
