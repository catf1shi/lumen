#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ptp_fuzz.py 的离线 fake-link 测试（不打开设备）。

运行：
    python3 tools/tests/test_ptp_fuzz.py -v
"""
from __future__ import annotations

import contextlib
import io
import os
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.probes import ptp_fuzz as F  # noqa: E402


def make_data(code, tid, data: bytes) -> bytes:
    return struct.pack("<IHHI", 12 + len(data), 2, code, tid) + data


def make_resp(code, tid, data: bytes = b"") -> bytes:
    return struct.pack("<IHHI", 12 + len(data), 3, code, tid) + data


class FakeLink(F.Link):
    def __init__(self, responses=None):
        self.frames = []
        self.responses = list(responses or [])

    def out(self, data):
        self.frames.append(bytes(data))
        return 0

    def in_(self, n, timeout=1500):
        if not self.responses:
            return 0, b""
        return 0, self.responses.pop(0)

    def close(self):
        pass


class TestBuild(unittest.TestCase):
    def test_command_header_and_params(self):
        frame, actual = F.build_container(0x1001, (1, 2), tid=7)
        self.assertEqual(actual, 20)
        ln, typ, code, tid = struct.unpack("<IHHI", frame[:12])
        self.assertEqual((ln, typ, code, tid), (20, 1, 0x1001, 7))
        self.assertEqual(frame[12:], struct.pack("<II", 1, 2))

    def test_data_header_and_override(self):
        frame, actual = F.build_container(0x9408, data=b"abc", tid=9,
                                          declared_len=0xFFFF)
        self.assertEqual(actual, 15)
        ln, typ, code, tid = struct.unpack("<IHHI", frame[:12])
        self.assertEqual((ln, typ, code, tid), (0xFFFF, 2, 0x9408, 9))
        self.assertEqual(frame[12:], b"abc")

    def test_declared_len_out_of_range(self):
        with self.assertRaises(F.PtpError):
            F.build_container(0x1001, declared_len=0x1_00000000)


class TestSession(unittest.TestCase):
    def test_transaction_sends_same_tid_for_cmd_and_data(self):
        link = FakeLink([make_data(0x9408, 1, b"xyz"), make_resp(0x2001, 1)])
        s = F.PtpSession(link)
        rc, data = s.transaction(0x9408, (0x06000010,), data=b"abc")
        self.assertEqual(len(link.frames), 2)
        self.assertEqual(link.frames[0][8:12], link.frames[1][8:12])
        self.assertEqual(rc, 0x2001)
        self.assertEqual(data, b"xyz")

    def test_transaction_returns_none_on_short_read(self):
        link = FakeLink([])
        s = F.PtpSession(link)
        rc, data = s.transaction(0x1001)
        self.assertIsNone(rc)
        self.assertEqual(data, b"")

    def test_liveness_true(self):
        link = FakeLink([make_resp(0x2001, 1)])
        self.assertTrue(F.PtpSession(link).liveness())

    def test_liveness_false(self):
        link = FakeLink([])
        self.assertFalse(F.PtpSession(link).liveness())


class TestCases(unittest.TestCase):
    def test_default_opcodes_are_read_only(self):
        for code in F.READ_ONLY:
            self.assertNotIn(code, F.WRITE)
        for code in F.WRITE:
            self.assertNotIn(code, F.READ_ONLY)

    def test_cases_include_length_param_data_mutations(self):
        cs = list(F.iter_cases([0x1001], 100))
        labels = [c["label"] for c in cs]
        self.assertTrue(any(x.startswith("cmd_len=") for x in labels))
        self.assertTrue(any(x.startswith("params=") for x in labels))
        self.assertTrue(any(x.startswith("data=") for x in labels))

    def test_cases_respect_max(self):
        self.assertEqual(len(list(F.iter_cases([0x1001], 5))), 5)


class TestCli(unittest.TestCase):
    def test_dry_run_fuzz_no_device(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = F.main(["--dry-run", "fuzz", "--opcodes", "0x1001"])
        self.assertEqual(rc, 0)
        self.assertIn("valid", buf.getvalue())

    def test_smoke_without_device_refuses(self):
        with self.assertRaises(SystemExit) as cm:
            F.main(["smoke"])
        self.assertEqual(cm.exception.code, 2)

    def test_write_opcode_refused_without_allow(self):
        self.assertEqual(F.main(["--device", "fuzz", "--opcodes", "0x9403"]), 2)

    def test_dry_run_control_no_device(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = F.main(["--dry-run", "control"])
        self.assertEqual(rc, 0)
        self.assertIn("bmRequestType", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
