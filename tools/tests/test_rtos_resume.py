#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rtos_resume.py 的离线测试（不碰设备）。"""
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

from tools.probes.rtos_resume import resume_dump  # noqa: E402


class FakeReader:
    def __init__(self, fail_at=None):
        self.calls = []
        self.fail_at = fail_at

    def read_half(self, index):
        self.calls.append(index)
        if self.fail_at is not None and len(self.calls) >= self.fail_at:
            raise RuntimeError("boom")
        return (index * 3) & 0xFFFF


class TestResume(unittest.TestCase):
    def test_fresh(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.bin"
            prog = Path(str(out) + ".json")
            r = FakeReader()
            n = resume_dump(r, 0x100, 10, out, chunk=4, log=lambda *a: None)
            self.assertEqual(n, 10)
            self.assertEqual(len(out.read_bytes()), 20)
            self.assertEqual(json.loads(prog.read_text())["done"], 10)
            self.assertEqual(struct.unpack_from("<H", out.read_bytes(), 0)[0], 0x300)
            self.assertEqual(r.calls, [0x100 + i for i in range(10)])

    def test_resume_appends_not_duplicates(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.bin"
            # 先写 4 个半字
            first = FakeReader()
            resume_dump(first, 0x200, 4, out, chunk=2, log=lambda *a: None)
            self.assertEqual(len(out.read_bytes()), 8)
            # 再续到 10
            r = FakeReader()
            n = resume_dump(r, 0x200, 10, out, chunk=4, log=lambda *a: None)
            self.assertEqual(n, 10)
            self.assertEqual(len(out.read_bytes()), 20)
            self.assertEqual(r.calls[0], 0x204)
            self.assertEqual(r.calls, [0x204 + i for i in range(6)])

    def test_error_flushes_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.bin"
            prog = Path(str(out) + ".json")
            r = FakeReader(fail_at=4)
            with self.assertRaises(RuntimeError):
                resume_dump(r, 0x300, 10, out, chunk=1, log=lambda *a: None)
            self.assertEqual(len(out.read_bytes()), 6)  # 3 个成功
            self.assertEqual(json.loads(prog.read_text())["done"], 3)
            # 续读补完
            r2 = FakeReader()
            n = resume_dump(r2, 0x300, 10, out, chunk=3, log=lambda *a: None)
            self.assertEqual(n, 10)
            self.assertEqual(len(out.read_bytes()), 20)
            self.assertEqual(r2.calls[0], 0x303)

    def test_already_complete(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.bin"
            resume_dump(FakeReader(), 0x400, 5, out, chunk=2, log=lambda *a: None)
            r = FakeReader()
            n = resume_dump(r, 0x400, 5, out, chunk=2, log=lambda *a: None)
            self.assertEqual(n, 5)
            self.assertEqual(r.calls, [])

    def test_odd_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.bin"
            out.write_bytes(b"\x00")
            with self.assertRaises(ValueError):
                resume_dump(FakeReader(), 0, 5, out, log=lambda *a: None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
