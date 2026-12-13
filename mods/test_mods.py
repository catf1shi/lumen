#!/usr/bin/env python3
"""mods/test_mods.py -- Automated contract, conflict-detection, and non-regression tests for mods/.

Run:
  python3 -m unittest mods/test_mods.py tools/tests/test_boot_guard.py

To run the full static integration regression test against local decrypted V3.7 assets:
  S5M2_DEC_V37=/path/to/dec_v37_full python3 -m unittest mods/test_mods.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mods.build import load_stock_parts
from mods.registry import (
    FirmwareMod,
    ModConflictError,
    ModContext,
    compose_mods,
    get_registered_mods,
    resolve_mods,
)


class RegistryAndConflictTests(unittest.TestCase):
    def test_registered_mods_contract(self):
        mods = get_registered_mods()
        self.assertGreaterEqual(len(mods), 1)
        names = set()
        for m in mods:
            self.assertIsInstance(m, FirmwareMod)
            self.assertTrue(m.name and m.name not in names, f"Duplicate/empty mod name: {m.name}")
            names.add(m.name)
            self.assertTrue(m.summary)
            self.assertTrue(m.partitions)
            self.assertTrue(m.qemu_checks, f"Mod {m.name} must declare QEMU regression checks")

    def test_resolve_all_and_aliases(self):
        all_mods = resolve_mods("all")
        self.assertEqual([m.name for m in all_mods], [m.name for m in get_registered_mods()])
        by_alias = resolve_mods("lmod")
        self.assertEqual([m.name for m in by_alias], ["sd_loader"])
        with self.assertRaises(ValueError):
            resolve_mods("nonexistent_feature")

    def test_compose_disjoint_succeeds(self):
        stock = {"part": bytes(range(32))}
        a = bytearray(stock["part"])
        a[2] = 0xAA
        b = bytearray(stock["part"])
        b[10] = 0xBB
        merged, stats = compose_mods(stock, [("mod_a", {"part": bytes(a)}), ("mod_b", {"part": bytes(b)})])
        self.assertEqual(merged["part"][2], 0xAA)
        self.assertEqual(merged["part"][10], 0xBB)
        self.assertEqual(stats["part"], {"mod_a": 1, "mod_b": 1})

    def test_compose_conflict_raises(self):
        stock = {"part": bytes(32)}
        a = bytearray(32)
        a[7] = 0x11
        b = bytearray(32)
        b[7] = 0x22
        with self.assertRaises(ModConflictError) as ctx:
            compose_mods(stock, [("mod_a", {"part": bytes(a)}), ("mod_b", {"part": bytes(b)})])
        self.assertIn("0x7", str(ctx.exception))
        self.assertIn("mod_a", str(ctx.exception))
        self.assertIn("mod_b", str(ctx.exception))


class FullStaticRegressionTests(unittest.TestCase):
    """Compose ALL registered mods onto real stock V3.7 plaintexts and verify zero conflict + every mod's invariants."""

    def _locate_assets(self):
        dec_v37 = Path(os.environ.get("S5M2_DEC_V37", str(ROOT / "work/dec_v37_full")))
        if not (dec_v37 / "05_program.bin").is_file() or not (dec_v37 / "06_compress_pr_raw.bin").is_file():
            return None, None
        dec_s1 = Path(os.environ.get("S1M2E_DEC", str(ROOT / "work/dec_s1m2e_full")))
        return dec_v37, (dec_s1 if (dec_s1 / "06_compress_pr_raw.bin").is_file() else None)

    def test_lumen_full_sd_set(self):
        from mods.build import main
        from tools.packaging.build_lmod import info

        v37, s1 = self._locate_assets()
        if v37 is None or s1 is None:
            self.skipTest("Local V3.7 and S1M2E assets required for the full SD build")
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(main(["--features", "all", "--all-plugins", td,
                                   "--dec-v37", str(v37), "--dec-s1m2e", str(s1)]), 0)
            out = Path(td)
            names = (out / "LIST.TXT").read_text(encoding="ascii").splitlines()
            self.assertEqual(names[0], "PS_MGR.LMD")
            self.assertCountEqual(names, ["PS_MGR.LMD", "LITE60.LMD", "CINEA2.LMD", "LOGC3.LMD",
                                          "SHUTTER.LMD", "FLSHFST.LMD", "ISPCLEAN.LMD", "DUALFMT.LMD", "LUTPLUS.LMD"])
            self.assertIn("ABI=1 fw=0x0374 slot=4", info(out / "LUMEN.LMD"))
            for name in names:
                self.assertIn("ABI=2 fw=0x0374 reloc=1 load_va=dynamic", info(out / name))

    def test_all_registered_mods_compose_and_verify_static(self):
        dec_v37, dec_s1 = self._locate_assets()
        if dec_v37 is None:
            self.skipTest("Local decrypted V3.7 assets not present (set S5M2_DEC_V37 to run)")

        stock_parts, _, _ = load_stock_parts(dec_v37)
        ctx = ModContext(stock_parts=stock_parts, dec_s1m2e=dec_s1)
        mods = get_registered_mods()

        # Every mod must compose cleanly with ZERO byte conflicts
        mod_outputs = [(m.name, m.apply(ctx)) for m in mods]
        merged, stats = compose_mods(stock_parts, mod_outputs)

        # Every mod's static regression checks MUST pass on the final merged image
        for m in mods:
            m.verify_static(merged, stock_parts)

        # Sanity check: boot regions of 05_program untouched
        from tools.guards import boot_guard
        boot_guard.check_program_plaintext(stock_parts["05_program"], merged["05_program"])
        self.assertTrue(all(sum(d.values()) > 0 for d in stats.values()))


if __name__ == "__main__":
    unittest.main()
