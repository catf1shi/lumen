"""Exercise the freestanding LMOD checks through a host C harness."""

import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path


INCLUDE_DIR = Path(__file__).resolve().parents[2] / "mods" / "sd_loader"
HEADER = struct.Struct("<4sHHIIQIIII16sQ")
PAYLOAD = bytes.fromhex("0123456789abcdef")
SLOT0_VA = 0x1_2345_6780
SLOT1_VA = 0x2_2345_6780

HARNESS = r"""
#include <stdio.h>
#include "lmod_check.h"

int main(int argc, char **argv)
{
    const u64 slot_va[] = {0x123456780ULL, 0x223456780ULL};
    const u32 slot_cap[] = {32u, 16u};
    union {
        u64 alignment;
        u8 bytes[256];
    } input;
    /* Force an unaligned header and payload. */
    u8 *file = input.bytes + 1;
    struct lmod_hdr_view h;
    FILE *stream;
    size_t len;
    int read_failed, result;
    u32 i;

    if (argc != 2 || (stream = fopen(argv[1], "rb")) == NULL)
        return 1;
    len = fread(file, 1, sizeof input.bytes - 1, stream);
    read_failed = ferror(stream) || !feof(stream);
    if (fclose(stream) != 0 || read_failed)
        return 1;

    result = lmod_verify(file, (u32)len, slot_va, slot_cap, 2, &h);
    printf("%d\n", result);
    if (result >= 0) {
        printf("%llu %u %u %u %u %u %u %u\n", h.load_va, h.entry_off,
               h.code_size, h.bss_size, h.crc32, h.target_fw, h.min_api_ver, h.flags);
        for (i = 0; i < sizeof h.name; ++i)
            printf("%02x", (unsigned int)h.name[i]);
        putchar('\n');
    }
    return 0;
}
"""


def make_module(*, magic=b"LMOD", abi=1, flags=3, fw=0x0374, api=1, load_va=SLOT0_VA,
                entry_off=4, payload=PAYLOAD, code_size=None, bss_size=5, reserved=0):
    if code_size is None:
        code_size = len(payload)
    return HEADER.pack(
        magic, abi, flags, fw, api, load_va, entry_off, code_size, bss_size,
        zlib.crc32(payload), b"Fixture", reserved,
    ) + payload


class LmodCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clang = shutil.which("clang")
        if clang is None:
            raise unittest.SkipTest("clang is required for the LMOD harness")
        tempdir = tempfile.TemporaryDirectory(prefix="lmod-check-")
        cls.addClassCleanup(tempdir.cleanup)
        directory = Path(tempdir.name)
        source = directory / "harness.c"
        source.write_text(HARNESS, encoding="ascii")
        cls.harness = directory / "harness"
        cls.module = directory / "fixture.LMOD"
        subprocess.run(
            [clang, "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
             "-I", str(INCLUDE_DIR), str(source), "-o", str(cls.harness)],
            check=True,
        )

    def verify(self, raw):
        self.module.write_bytes(raw)
        result = subprocess.run(
            [str(self.harness), str(self.module)], capture_output=True, text=True, check=True,
        )
        return result.stdout.splitlines()

    def assert_rejected(self, raw, code):
        self.assertEqual(self.verify(raw), [str(code)])

    def test_valid_module_and_parsed_fields(self):
        slot, fields, name = self.verify(make_module())
        self.assertEqual(slot, "0")
        self.assertEqual(
            list(map(int, fields.split())),
            [SLOT0_VA, 4, len(PAYLOAD), 5, zlib.crc32(PAYLOAD), 0x0374, 1, 3],
        )
        self.assertEqual(bytes.fromhex(name), b"Fixture".ljust(16, b"\0"))

    def test_second_slot_at_capacity(self):
        slot, *_ = self.verify(make_module(load_va=SLOT1_VA, bss_size=8))
        self.assertEqual(slot, "1")
        self.assert_rejected(make_module(load_va=SLOT1_VA, bss_size=9), -6)

    def test_invalid_header_fields(self):
        for fields, code in (
            ({"magic": b"NOPE"}, -1),
            ({"abi": 0x101}, -2),
            ({"flags": 4}, -11),
            ({"flags": 0x8000}, -11),
            ({"fw": 0x0380}, -3),
            ({"api": 0}, -4),
            ({"api": 2}, -4),
            ({"reserved": 1}, -5),
            ({"reserved": 1 << 63}, -5),
        ):
            with self.subTest(fields=fields):
                self.assert_rejected(make_module(**fields), code)

    def test_unmatched_load_address(self):
        for load_va in (SLOT0_VA + 4, SLOT0_VA & 0xFFFFFFFF, SLOT1_VA + (1 << 32)):
            with self.subTest(load_va=load_va):
                self.assert_rejected(make_module(load_va=load_va), -8)

    def test_invalid_slot_sizes(self):
        for fields in (
            {"payload": b"", "entry_off": 0},
            {"payload": PAYLOAD[:3], "entry_off": 0},
            {"payload": bytes(36), "bss_size": 0},
            {"bss_size": 25},
            {"bss_size": 0xFFFFFFFF},
            {"code_size": 0xFFFFFFFC},
        ):
            with self.subTest(fields=fields):
                self.assert_rejected(make_module(**fields), -6)

    def test_invalid_entry_offset(self):
        for entry_off in (1, len(PAYLOAD), 0xFFFFFFFC):
            with self.subTest(entry_off=entry_off):
                self.assert_rejected(make_module(entry_off=entry_off), -7)

    def test_crc_mismatch(self):
        for offset in (0x24, len(make_module()) - 1):
            with self.subTest(offset=offset):
                raw = bytearray(make_module())
                raw[offset] ^= 1
                self.assert_rejected(raw, -9)

    def test_short_header(self):
        for size in (0, HEADER.size - 1):
            with self.subTest(size=size):
                self.assert_rejected(make_module()[:size], -10)

    def test_wrong_payload_length(self):
        raw = make_module()
        for invalid in (raw[:HEADER.size], raw[:-1], raw + b"\0"):
            with self.subTest(size=len(invalid)):
                self.assert_rejected(invalid, -6)


if __name__ == "__main__":
    unittest.main()
