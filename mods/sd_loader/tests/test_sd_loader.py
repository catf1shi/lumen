"""mods/sd_loader/tests/test_sd_loader.py -- offline contract tests for the LMOD loader.

Run with the decrypted V3.7 assets present (the repo default):

    python3 -m unittest mods/sd_loader/tests/test_sd_loader.py -v
"""
from __future__ import annotations

import os
import shutil
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mods.registry import ModContext, ModVerifyError, compose_mods  # noqa: E402

import mods.sd_loader as sl  # noqa: E402
from mods.sd_loader.tests.mount_harness import MountExecutionTests  # noqa: E402,F401

DEC = Path(os.environ.get("S5M2_DEC_V37", str(ROOT / "work/dec_v37_full")))
HAS_ASSETS = (DEC / "05_program.bin").is_file() and (DEC / "06_compress_pr_raw.bin").is_file()
HAS_CLANG = shutil.which("clang") is not None


def _stock():
    from mods.build import load_stock_parts

    parts, _, _ = load_stock_parts(DEC)
    return parts


class ContractTests(unittest.TestCase):
    def test_hook_points_at_mount_complete_site(self):
        self.assertEqual(sl.HOOK_OFF, 0x4FE84C)
        self.assertEqual(sl.HOOK_ORIG, 0x794233E1)  # ldrh w1, [sp, #0x118]
        self.assertEqual(sl.RESUME_VA, sl.BASE06 + sl.HOOK_OFF + 4)

    def test_branch_encoding_roundtrip(self):
        insn = sl.branch_encoding(sl.BASE06 + sl.HOOK_OFF, sl.LOADER_VA)
        self.assertEqual(insn >> 26, 0x05)
        delta = (insn & 0x03FFFFFF) << 2
        if delta & (1 << 27):
            delta -= 1 << 28
        self.assertEqual(sl.BASE06 + sl.HOOK_OFF + delta, sl.LOADER_VA)

    def test_loader_hole_does_not_overlap_slots_or_foreign_zones(self):
        loader = set(range(sl.LOADER_OFF, sl.LOADER_LIMIT))
        for off, cap in sl.MOD_SLOTS:
            self.assertFalse(loader & set(range(off, off + cap)), f"slot {off:#x} overlaps loader")
        for lo, hi in sl.FOREIGN_ZONES:
            self.assertFalse(loader & set(range(lo, hi)), f"foreign zone {lo:#x} overlaps loader")

    def test_candidate_paths_are_8_3_and_exfat_safe(self):
        """The sole entry candidate must satisfy 8.3 (the RTOS parser rejects .LMOD with
        0xA402) and be uppercase: FAT32 stores short names uppercase and exFAT compares
        through its up-case table, so the same path works on a FAT32 test card and on
        a camera-formatted exFAT SDXC card. Legacy AUTO.LMD / AUTO.LMOD / S5M2DK.LMD paths
        must remain removed."""
        import re

        src = (ROOT / "mods/sd_loader/loader.c").read_text()
        names = [raw.strip('"') for raw in re.findall(r'"\\\\[A-Z0-9\\\\]+(?:\.[A-Z0-9]+)?"', src)]
        self.assertEqual(names, ["\\\\LUMIX\\\\LUMEN.LMD"], "loader.c candidate paths must be solely \\LUMIX\\LUMEN.LMD")
        for path in names:
            for part in [p for p in path.split("\\\\") if p]:
                stem, _, ext = part.partition(".")
                self.assertEqual(part, part.upper(), f"{path}: must be uppercase")
                self.assertLessEqual(len(stem), 8, f"{path}: base name > 8")
                self.assertLessEqual(len(ext), 3, f"{path}: 8.3 extension must be <= 3")

    @unittest.skipUnless(HAS_CLANG, "clang missing")
    def test_exclusives_are_pinned_to_l1_entry(self):
        from tools.packaging.build_lmod import audit_instructions

        flat = sl.SdLoaderMod().build_loader()
        entry = [(0, 0xDC)]
        with self.assertRaisesRegex(ValueError, "forbidden instruction"):
            audit_instructions(flat, sl.LOADER_VA, entry)
        for off in (0x58, 0x64, 0x6C, 0x94):
            with self.subTest(off=off), self.assertRaisesRegex(ValueError, "lock instruction"):
                bad = bytearray(flat)
                struct.pack_into("<I", bad, off, 0xD503201F)  # nop
                audit_instructions(bad, sl.LOADER_VA, entry, l1_entry=True)
        for word in (0x885FFD4B, 0xF8200020, 0x1E602800, 0x4E201C00):
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, "forbidden instruction"):
                bad = bytearray(flat)
                struct.pack_into("<I", bad, 0x98, word)
                audit_instructions(bad, sl.LOADER_VA, entry, l1_entry=True)

    @unittest.skipUnless(HAS_CLANG, "clang missing")
    def test_loader_fits_hole_and_admits_dual_sd_slots(self):
        flat = sl.SdLoaderMod().build_loader()
        self.assertLessEqual(len(flat), sl.LOADER_LIMIT - sl.LOADER_OFF)

        capstone_path = str(ROOT / "work" / "capstone")
        if capstone_path not in sys.path:
            sys.path.insert(0, capstone_path)
        from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs

        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        insns = [(i.mnemonic, i.op_str) for i in md.disasm(flat[:0x100], sl.LOADER_VA)]
        self.assertIn(("cmp", "w1, #1"), insns, "lmod_entry must admit drive 0 and drive 1")
        self.assertTrue(
            any(m == "b.hi" for m, _ in insns),
            "lmod_entry must skip only drive > 1",
        )
        self.assertNotIn(("cbnz", "w1, #0x11cbc6224"), insns)


@unittest.skipUnless(HAS_ASSETS and HAS_CLANG, "decrypted V3.7 assets or clang missing")
class PatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = _stock()
        cls.mod = sl.SdLoaderMod()
        cls.out = cls.mod.apply(ModContext(stock_parts=cls.stock, dec_s1m2e=None))
        cls.merged, cls.stats = compose_mods(cls.stock, [("sd_loader", cls.out)])

    def test_apply_changes_only_loader_hole_and_hook(self):
        before = self.stock["06u_raw"]
        after = self.merged["06u_raw"]
        self.assertEqual(len(before), len(after))
        diff = [i for i in range(len(before)) if before[i] != after[i]]
        self.assertTrue(diff)
        allowed = set(range(sl.LOADER_OFF, sl.LOADER_LIMIT)) | set(range(sl.HOOK_OFF, sl.HOOK_OFF + 4))
        outside = [i for i in diff if i not in allowed]
        self.assertEqual(outside, [], f"{len(outside)} bytes changed outside the loader footprint")
        self.assertEqual(before[0x21A7550:0x21BE550], after[0x21A7550:0x21BE550])

    def test_hook_is_a_branch_to_the_loader(self):
        img = self.merged["06u_raw"]
        self.assertEqual(
            struct.unpack_from("<I", img, sl.HOOK_OFF)[0],
            sl.branch_encoding(sl.BASE06 + sl.HOOK_OFF, sl.LOADER_VA),
        )

    def test_loader_payload_is_embedded(self):
        img = self.merged["06u_raw"]
        flat = self.mod.build_loader()
        stack_top, resume_va, replayed = sl.decode_entry_targets(flat)
        self.assertEqual(stack_top, sl.STACK_TOP_VA)
        self.assertEqual(resume_va, sl.RESUME_VA)
        self.assertTrue(replayed)
        self.assertEqual(img[sl.LOADER_OFF:sl.LOADER_OFF + len(flat)], flat)
        self.assertLessEqual(len(flat), sl.LOADER_LIMIT - sl.LOADER_OFF)
        self.assertTrue(all(b == 0 for b in img[sl.LOADER_OFF + len(flat):sl.LOADER_LIMIT]))

    def test_slots_stay_zero(self):
        img = self.merged["06u_raw"]
        for off, cap in sl.MOD_SLOTS:
            self.assertTrue(all(b == 0 for b in img[off:off + cap]), f"slot {off:#x}")

    def test_verify_static_passes(self):
        self.mod.verify_static(self.merged, self.stock)

    def test_verify_static_rejects_broken_hook(self):
        img = bytearray(self.merged["06u_raw"])
        struct.pack_into("<I", img, sl.HOOK_OFF, 0xD503201F)  # nop
        merged = dict(self.merged)
        merged["06u_raw"] = bytes(img)
        with self.assertRaises(ModVerifyError):
            self.mod.verify_static(merged, self.stock)

    def test_own_patch_never_touches_foreign_zones(self):
        mine = self.mod.apply(ModContext(stock_parts=self.stock, dec_s1m2e=None))["06u_raw"]
        for lo, hi in sl.FOREIGN_ZONES:
            self.assertEqual(mine[lo:hi], self.stock["06u_raw"][lo:hi], f"foreign zone {lo:#x}")
        for off in sl.MP4LITE_HOOKS:
            self.assertEqual(mine[off:off + 4], self.stock["06u_raw"][off:off + 4])

    def test_apply_rejects_unexpected_hook_site(self):
        stock = dict(self.stock)
        broken = bytearray(stock["06u_raw"])
        struct.pack_into("<I", broken, sl.HOOK_OFF, 0xD503201F)
        stock["06u_raw"] = bytes(broken)
        with self.assertRaises((ModVerifyError, AssertionError, ValueError)):
            self.mod.apply(ModContext(stock_parts=stock, dec_s1m2e=None))


@unittest.skipUnless(HAS_CLANG, "clang missing")
class ModuleBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(ROOT / "work/lmod-test")
        cls.tmp.mkdir(parents=True, exist_ok=True)
        from tools.packaging.build_lmod import compile_link, BASE06

        cls.built = {}
        for name, src in (("HELLO", "hello_mod.c"), ("HELLO2", "hello_mod_v2.c"), ("FAILMOD", "fail_mod.c")):
            flat, total, syms = compile_link(
                ROOT / "mods/sd_loader/tests" / src, BASE06 + sl.MOD_SLOTS[0][0],
                require_symbol="mod_main", force_text_entry=True,
            )
            cls.built[name] = (flat, total, syms)

    def test_modules_fit_slot_zero(self):
        cap = sl.MOD_SLOTS[0][1]
        for name, (flat, total, _) in self.built.items():
            self.assertLessEqual(total, cap, f"{name} needs {total} B > {cap} B")
            self.assertEqual(len(flat), total, f"{name} needs .bss")

    def test_hot_swap_changes_payload_only(self):
        a, _, syms_a = self.built["HELLO"]
        b, _, syms_b = self.built["HELLO2"]
        self.assertNotEqual(a, b)
        self.assertEqual(syms_a["mod_main"], syms_b["mod_main"])

    def test_fail_module_calls_the_api_indirectly(self):
        flat, _, _ = self.built["FAILMOD"]
        words = struct.unpack_from(f"<{len(flat)//4}I", flat, 0)
        # blr xN / br xN through the lmod_api function pointers
        self.assertTrue(
            any((w & 0xFFFFFC1F) == 0xD63F0000 for w in words),
            "fail_mod must call through an api function pointer",
        )


if __name__ == "__main__":
    unittest.main()
