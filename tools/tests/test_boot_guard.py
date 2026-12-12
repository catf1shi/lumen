#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boot_guard.py 的离线回归测试（不碰设备、不需要 179 MB 官方包）。

用最小的合成 UPD 覆盖 R1–R5：目录冻结、引导项为空、loader1 白名单、
真机模式、未声明改动。
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.guards import boot_guard as bg  # noqa: E402

COUNT_OFF = 0x2E8
TABLE_OFF = 0x2EC
ENTRY = 92
DATA0 = 0x1600                    # 第一个分区目录 off
L1 = (DATA0, 0x20000)             # loader1
PROG = (DATA0 + 0x20000, 0x400)   # program
EEP = (DATA0 + 0x20400, 0x400)    # eep_fix
TOTAL = DATA0 + 0x20800

NAMES = ("boot", "loader1", "program", "eep_fix", "loader2", "loader3", "storage")


def build(*, loader1=None, loader1_h1=bg.STOCK_LOADER1_H1_V37,
          eep=None, eep_h1="00" * 32, boot_size=0) -> bytes:
    loader1 = bytes([0x11]) * L1[1] if loader1 is None else loader1
    eep = bytes([0x22]) * EEP[1] if eep is None else eep
    buf = bytearray(TOTAL)
    buf[0:4] = b"UPD\0"
    for off in (0x1C, 0x1E, 0x2BC, 0x2BE):
        struct.pack_into("<H", buf, off, 0x0380)
    struct.pack_into("<I", buf, COUNT_OFF, len(NAMES))
    specs = [
        ("boot", 0x1000, boot_size, 2, "00" * 32, "00" * 32),
        ("loader1", L1[0], L1[1], 3, loader1_h1, "00" * 32),
        ("program", PROG[0], PROG[1], 3, "00" * 32, "00" * 32),
        ("eep_fix", EEP[0], EEP[1], 3, eep_h1, "00" * 32),
        ("loader2", 0x1000, 0, 2, "00" * 32, "00" * 32),
        ("loader3", 0x1000, 0, 2, "00" * 32, "00" * 32),
        ("storage", 0x1000, 0, 2, "00" * 32, "00" * 32),
    ]
    for i, (name, off, size, flags, h1, aux) in enumerate(specs):
        p = TABLE_OFF + i * ENTRY
        buf[p:p + 12] = name.encode().ljust(12, b"\0")
        struct.pack_into("<IIII", buf, p + 12, off, size, 0, flags)
        buf[p + 28:p + 60] = bytes.fromhex(h1)
        buf[p + 60:p + 92] = bytes.fromhex(aux)
    # 载荷写在 off+0x200
    buf[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = loader1
    buf[PROG[0] + 0x200:PROG[0] + 0x200 + PROG[1]] = bytes([0x33]) * PROG[1]
    buf[EEP[0] + 0x200:EEP[0] + 0x200 + EEP[1]] = eep
    return bytes(buf)


class TestBootGuard(unittest.TestCase):
    def setUp(self):
        self.stock = build()

    def test_identity_sim_passes(self):
        r = bg.check_package(self.stock, self.stock, allow=set(), real_hardware=False)
        self.assertEqual(r["changed"], [])
        self.assertEqual(r["loader1"]["kind"], "stock")
        self.assertTrue(r["warnings"])

    def test_identity_real_rejects_stock_loader1(self):
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, self.stock, allow=set(), real_hardware=True)
        self.assertIn("掉桩", str(ctx.exception))

    def test_opt_a_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x44]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v2_87insn_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x45]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V2)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v3_play_lvf_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x46]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V3_LVF)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v4_play_lvf_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x47]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V4_LVF)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v5_play_lvf_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x48]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V5_LVF)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v6_play_lvf_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x49]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V6_LVF)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_opt_a_v7_play_lvf_in_real_passes(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200:L1[0] + 0x200 + L1[1]] = bytes([0x4A]) * L1[1]
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37_V7_LVF)
        r = bg.check_package(self.stock, bytes(new),
                             allow={("loader1", 1)}, real_hardware=True)
        self.assertEqual(r["loader1"]["kind"], "opta")

    def test_h1_only_change_rejected(self):
        new = bytearray(self.stock)
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes.fromhex(bg.OPTA_LOADER1_H1_V37)
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(new), allow={("loader1", 1)})
        self.assertIn("载荷没变", str(ctx.exception))

    def test_unknown_loader1_h1_rejected(self):
        new = bytearray(self.stock)
        new[L1[0] + 0x200] ^= 0xFF
        p = TABLE_OFF + 1 * ENTRY
        new[p + 28:p + 60] = bytes([0xAA]) * 32
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(new), allow={("loader1", 1)})
        self.assertIn("白名单", str(ctx.exception))

    def test_boot_partition_size_rejected(self):
        bad = bytearray(self.stock)
        struct.pack_into("<I", bad, TABLE_OFF + 0 * ENTRY + 16, 0x100)
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(bad), allow=set())
        self.assertIn("size", str(ctx.exception))

    def test_directory_layout_frozen(self):
        bad = bytearray(self.stock)
        struct.pack_into("<I", bad, TABLE_OFF + 2 * ENTRY + 12, PROG[0] + 0x2000)
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(bad), allow=set())
        self.assertIn("off/addrA", str(ctx.exception))

    def test_undeclared_change_rejected(self):
        bad = bytearray(self.stock)
        bad[EEP[0] + 0x200] ^= 0xFF
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(bad), allow=set())
        self.assertIn("不在改动名单", str(ctx.exception))

    def test_declared_eep_change_passes(self):
        new = bytearray(self.stock)
        new[EEP[0] + 0x200] ^= 0xFF
        p = TABLE_OFF + 3 * ENTRY
        new[p + 28:p + 60] = bytes([0x55]) * 32
        r = bg.check_package(self.stock, bytes(new), allow={("eep_fix", 3)})
        self.assertEqual(r["changed"], [("eep_fix", 3)])

    def test_program_without_proof_rejected(self):
        new = bytearray(self.stock)
        new[PROG[0] + 0x200] ^= 0xFF
        with self.assertRaises(bg.GuardError) as ctx:
            bg.check_package(self.stock, bytes(new), allow={("program", 2)})
        self.assertIn("无法证明", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
