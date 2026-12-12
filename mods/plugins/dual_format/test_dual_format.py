"""Run the production state machine on the host and verify V3.7 call sites."""
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
IMAGE = HERE.parents[2] / "work/dec_v37_full/06_compress_pr_raw.bin"


class DualFormatTests(unittest.TestCase):
    def test_transfer_and_async_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "workflow"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            HERE / "test_workflow.c", "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=10)

    @unittest.skipUnless(IMAGE.is_file(), "requires the local V3.7 RTOS image")
    def test_fingerprints_and_direct_calls(self):
        image = IMAGE.read_bytes()
        header = (HERE / "native.h").read_text()
        symbols = dict(re.findall(r"#define (\w+)\s+(0x[0-9a-f]+)ULL", header))

        def word(pc):
            return struct.unpack_from("<I", image, pc - 0x11ca36000)[0]

        fps = re.findall(r"FP\((\w+),(0x[0-9a-f]+)\)", header)
        self.assertEqual(len(fps), 19)
        for location, expected in fps:
            pc = int(symbols.get(location, location), 16)
            self.assertEqual(word(pc), int(expected, 16), hex(pc))
        for pc, target in {
            0x11d169b18: 0x11d18f290, 0x11d09a044: 0x11cf9dbd0,
            0x11ce542a0: 0x11cf346a0, 0x11ce53cbc: 0x11cf346a0,
            0x11d095c14: 0x11ce484e0, 0x11d3925c8: 0x11cf83db0,
            0x11d163650: 0x11cf33ae0, 0x11d16365c: 0x11cf33e10,
            0x11ce56034: 0x11cf34a30,
        }.items():
            bl = word(pc)
            self.assertEqual(bl >> 26, 0x25, hex(pc))
            offset = ((bl & 0x3ffffff) ^ 0x2000000) - 0x2000000
            self.assertEqual(pc + offset * 4, target, hex(pc))
