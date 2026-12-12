#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rtos_sample.py 的离线测试（不碰设备）。"""
from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

import sys
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.probes.rtos_sample import classify_sample, sample_scan  # noqa: E402


class FakeReader:
    def __init__(self, half=0):
        self.half = half
        self.calls = []

    def read_half(self, index):
        self.calls.append(index)
        return self.half


class TestSample(unittest.TestCase):
    def test_classify_zero_ff_code(self):
        z = classify_sample(b"\x00" * 64)
        self.assertTrue(z["all_zero"])
        self.assertFalse(z["all_ff"])
        f = classify_sample(b"\xff" * 64)
        self.assertTrue(f["all_ff"])
        self.assertFalse(f["all_zero"])
        code = struct.pack("<I", 0xA9BA7BFD) * 8 + struct.pack("<I", 0x94000000)
        c = classify_sample(code)
        self.assertGreater(c["prologues"], 0)
        self.assertGreater(c["bl"], 0)

    def test_scan_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "s.json"
            r1 = FakeReader(0)
            res1 = sample_scan(r1, 0x100, 0x1000, out, step=0x400, sample=0x100,
                               max_points=2, log=lambda *a: None)
            self.assertEqual(len(res1["points"]), 2)
            self.assertTrue(res1["points"][0]["all_zero"])
            # 续跑：从第 3 个点（off=0x800, half=0x400）开始
            r2 = FakeReader(0xFFFF)
            res2 = sample_scan(r2, 0x100, 0x1000, out, step=0x400, sample=0x100,
                               log=lambda *a: None)
            self.assertEqual(len(res2["points"]), 4)
            self.assertEqual(r2.calls[0], 0x100 + 0x400)
            self.assertTrue(res2["points"][2]["all_ff"])
            # JSON 可重读
            loaded = json.loads(out.read_text())
            self.assertEqual(len(loaded["points"]), 4)

    def test_reject_bad_sample(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "s.json"
            with self.assertRaises(ValueError):
                sample_scan(FakeReader(), 0, 0x1000, out, step=0x400, sample=0x101)
            with self.assertRaises(ValueError):
                sample_scan(FakeReader(), 0, 0x1000, out, step=0, sample=0x100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
