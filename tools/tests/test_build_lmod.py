"""Host-only CLI and binary layout tests for the LMOD builder."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path


TOOL = Path(__file__).resolve().parents[1] / "packaging" / "build_lmod.py"
HEADER = struct.Struct("<4sHHIIQIIII16sQ")
BASE06 = 0x11CA36000
SLOT0 = 0x1690B0
SLOT0_VA = BASE06 + SLOT0
GOOD_SOURCE = "int mod_main(void *p) { (void)p; return 0; }\n"
RETURN = bytes.fromhex("c0035fd6")


class LmodTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.out = self.directory / "HELLO.LMOD"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *map(str, args)],
            cwd=self.directory, capture_output=True, text=True, check=False,
        )

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assert_failure(self, result, message):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(message, result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class InfoTests(LmodTestCase):
    def sample_module(self):
        return HEADER.pack(
            b"LMOD", 1, 1, 0x0374, 1, SLOT0_VA, 0, 4, 0,
            zlib.crc32(RETURN), b"HELLO", 0,
        ) + RETURN

    def test_slots(self):
        result = self.cli("slots")
        self.assert_success(result)
        rows = result.stdout.splitlines()[1:]
        self.assertEqual(
            [row.split() for row in rows],
            [
                ["0", "0x1690b0", "0x11cb9f0b0", "3920"],
                ["1", "0x1801a0", "0x11cbb61a0", "3680"],
                ["2", "0x1a7170", "0x11cbdd170", "3728"],
                ["3", "0x1e40c0", "0x11cc1a0c0", "3904"],
                ["4", "-", "0x102a00000", "262144"],
                ["5", "-", "0x102a60000", "65536"],
                ["6", "-", "0x102a70000", "65536"],
                ["7", "-", "0x102a80000", "65536"],
                ["8", "-", "0x102a90000", "65536"],
                ["9", "-", "0x102ae0000", "262144"],
                ["10", "-", "0x102b20000", "262144"],
                ["11", "-", "0x102b60000", "262144"],
                ["12", "-", "0x102ba0000", "262144"],
            ],
        )

    def test_info_rejects_corrupt_payload(self):
        raw = bytearray(self.sample_module())
        raw[-1] ^= 1
        self.out.write_bytes(raw)
        self.assert_failure(self.cli("info", self.out), "CRC32 mismatch")

    def test_info_rejects_invalid_header_fields(self):
        for offset, fmt, value, message in (
            (0x00, "4s", b"NOPE", "magic"),
            (0x04, "H", 3, "ABI"),
            (0x04, "H", 2, "FLAG_RELOC"),
            (0x06, "H", 4, "flags"),
            (0x08, "I", 0x0380, "target_fw"),
            (0x0C, "I", 2, "min_api_ver"),
            (0x10, "Q", BASE06 + 0x174040, "load_va"),
            (0x18, "I", 1, "entry_off"),
            (0x18, "I", 4, "entry_off"),
            (0x1C, "I", 3, "code_size"),
            (0x20, "I", 3917, "capacity"),
            (0x28, "16s", b"A" * 16, "NUL-terminated"),
            (0x38, "Q", 1, "reserved"),
        ):
            with self.subTest(offset=offset, value=value):
                raw = bytearray(self.sample_module())
                struct.pack_into("<" + fmt, raw, offset, value)
                self.out.write_bytes(raw)
                self.assert_failure(self.cli("info", self.out), message)

    def test_info_rejects_wrong_file_lengths(self):
        valid = self.sample_module()
        for raw, message in (
            (valid[:63], "truncated"), (valid[:-1], "payload length"),
            (valid + b"\0", "payload length"),
        ):
            with self.subTest(size=len(raw)):
                self.out.write_bytes(raw)
                self.assert_failure(self.cli("info", self.out), message)


@unittest.skipUnless(shutil.which("clang"), "clang is required for build tests")
class BuildTests(LmodTestCase):
    def build(self, source=GOOD_SOURCE, slot=0, name="HELLO", extra=()):
        src = self.directory / "module source.c"
        src.write_text(source, encoding="ascii")
        return self.cli(
            "build", "--src", src, "--name", name, "--slot", slot, "--out", self.out, *extra,
        )

    def test_build_and_info(self):
        self.assert_success(self.build())
        raw = self.out.read_bytes()
        payload = raw[64:]
        fields = HEADER.unpack(raw[:64])
        crc = zlib.crc32(payload)
        self.assertGreater(len(payload), 0)
        self.assertEqual(len(payload) % 4, 0)
        self.assertEqual(
            fields,
            (b"LMOD", 1, 1, 0x0374, 1, SLOT0_VA, 0, len(payload), 0, crc,
             b"HELLO" + b"\0" * 11, 0),
        )
        result = self.cli("info", self.out)
        self.assert_success(result)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertIn("HELLO", result.stdout)
        self.assertIn(f"code_size={len(payload)}", result.stdout)
        self.assertIn(f"CRC32=0x{crc:08x}", result.stdout)

    def test_entry_and_aligned_bss_after_initialized_data(self):
        source = """
            volatile unsigned int marker = 0x1e602800;
            volatile unsigned char seed = 7;
            _Alignas(32) volatile unsigned char buffer[32];
            static __attribute__((noinline)) int helper(void) { return seed + marker; }
            __attribute__((section(".text.mod_main")))
            int mod_main(void *p) { (void)p; return helper() + buffer[0]; }
        """
        self.assert_success(self.build(source))
        raw = self.out.read_bytes()
        _, _, _, _, _, load_va, entry_off, code_size, bss_size, *_ = HEADER.unpack(raw[:64])
        self.assertGreater(entry_off, 0)
        self.assertEqual(entry_off % 4, 0)
        self.assertEqual(code_size % 4, 0)
        self.assertEqual((load_va + code_size + bss_size) % 32, 0)
        self.assertGreaterEqual(bss_size, 32)
        self.assertIn(struct.pack("<I", 0x1e602800), raw[64:])
        self.assert_success(self.cli("info", self.out))

    def test_undefined_symbols_with_and_without_relocation(self):
        for source in (
            "extern int missing(void); int mod_main(void *p) { (void)p; return missing(); }",
            '__asm__(".global missing"); ' + GOOD_SOURCE,
        ):
            with self.subTest(source=source):
                self.assert_failure(self.build(source), "undefined ELF symbols: missing")
                self.assertFalse(self.out.exists())

    def test_missing_entry(self):
        self.assert_failure(self.build("int other(void) { return 0; }"), "mod_main")

    def test_forbidden_instructions(self):
        for word, mnemonic in (
            (0x1E602800, "fadd"), (0x4E201C00, "and"), (0x3DC00000, "ldr"),
            (0xC85FFC00, "ldaxr"), (0xC800FC00, "stlxr"), (0xF8200020, "ldadd"),
        ):
            with self.subTest(mnemonic=mnemonic):
                source = f'int mod_main(void *p) {{ (void)p; __asm__(".inst {word:#x}"); return 0; }}'
                result = self.build(source)
                self.assert_failure(result, "forbidden instruction")
                self.assertIn(f": {mnemonic} ", result.stderr)
                self.assertFalse(self.out.exists())

    def test_rejects_undecodable_code(self):
        source = 'int mod_main(void *p) { (void)p; __asm__(".inst 0xffffffff"); return 0; }'
        self.assert_failure(self.build(source), "undecodable AArch64 instruction")

    def test_rejects_oversize_slot(self):
        source = "volatile char b[3920]; int mod_main(void *p) { (void)p; return b[0]; }"
        self.assert_failure(self.build(source), "exceeds slot 0 capacity")
        self.assertFalse(self.out.exists())

    def test_rejects_invalid_build_arguments(self):
        for args, message in (
            ({"slot": -1}, "slot must be"), ({"slot": 13}, "slot must be"),
            ({"name": "a" * 16}, "15 ASCII"), ({"name": "相机"}, "15 ASCII"),
            ({"extra": ("--target-fw", "0x0380")}, "target_fw"),
        ):
            with self.subTest(args=args):
                self.assert_failure(self.build(**args), message)

    def test_build_tier2_slots(self):
        for slot, exp_va in ((4, 0x102A00000), (5, 0x102A60000), (9, 0x102AE0000)):
            with self.subTest(slot=slot):
                self.assert_success(self.build(slot=slot, name=f"TIER2_{slot}"))
                raw = self.out.read_bytes()
                fields = HEADER.unpack(raw[:64])
                self.assertEqual(fields[5], exp_va)
                self.assert_success(self.cli("info", self.out))

    def test_build_with_include_dir(self):
        inc_dir = self.directory / "inc"
        inc_dir.mkdir()
        (inc_dir / "custom_def.h").write_text("#define CUSTOM_RET 0\n", encoding="ascii")
        src = '#include "custom_def.h"\nint mod_main(void *p) { (void)p; return CUSTOM_RET; }\n'
        self.assert_success(self.build(source=src, slot=9, name="INCD", extra=("-I", inc_dir)))
        self.assert_success(self.cli("info", self.out))

    def test_checks_image_including_bss_without_overwriting_failed_output(self):
        source = "volatile char b[32]; int mod_main(void *p) { (void)p; return b[0]; }"
        image = self.directory / "image.bin"
        with image.open("wb") as stream:
            stream.truncate(SLOT0 + 3920)
        extra = ("--image", image, "--target-fw", "0x0374")
        self.assert_success(self.build(source, extra=extra))
        valid = self.out.read_bytes()
        _, _, _, _, _, _, _, code_size, bss_size, *_ = HEADER.unpack(valid[:64])
        self.assertGreater(bss_size, 0)
        with image.open("r+b") as stream:
            stream.seek(SLOT0 + code_size + bss_size - 1)
            stream.write(b"\x01")
        self.assert_failure(self.build(source, extra=extra), "not all zero")
        with image.open("r+b") as stream:
            stream.truncate(SLOT0 + code_size + bss_size - 1)
        self.assert_failure(self.build(source, extra=extra), "too short")
        self.assertEqual(self.out.read_bytes(), valid)

    def test_reloc_and_oneshot_cli(self):
        src = self.directory / "os.c"
        src.write_text(GOOD_SOURCE, encoding="ascii")
        self.assert_failure(
            self.cli("build", "--src", src, "--name", "OS", "--slot", "5", "--oneshot", "--out", self.out),
            "--oneshot requires --reloc",
        )
        self.assert_success(
            self.cli("build", "--src", src, "--name", "OS", "--reloc", "--oneshot", "--out", self.out)
        )
        res = self.cli("info", self.out)
        self.assert_success(res)
        self.assertIn("reloc=1 oneshot=1", res.stdout)


if __name__ == "__main__":
    unittest.main()
