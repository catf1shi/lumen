#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""detour_stage_b.py 的离线 fake-transport 测试（docs/61 §6.1）。

运行：
    python3 tools/tests/test_detour_stage_b.py -v
"""
from __future__ import annotations

import os
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.probes import detour_stage_b as B  # noqa: E402
from tools.probes import svc_strict as S  # noqa: E402
from tools.tests.test_svc_strict import FakeLink, SleepSpy  # noqa: E402


def wf(r):
    return [f for f in r.link.frames if f[3] == 0x76]


class Rig:
    def __init__(self):
        self.link = FakeLink()
        self.spy = SleepSpy()
        self.reader = S.StrictReader(self.link, delay=0.002, sleep=self.spy)
        self.writer = B.StrictWriter(self.link, delay=0.002, sleep=self.spy)

    def arm_sequences(self, before, ack, after, *, ack_kw=None):
        self.link.add(value=before)
        self.link.add(value=0, **(ack_kw or {}))
        self.link.add(value=after)


class TestFrame(unittest.TestCase):
    def test_frame_is_0x76_at_S_with_checksum(self):
        f = B.write_frame(B.S_INDEX, B.S_TEST)
        self.assertEqual(len(f), 16)
        self.assertEqual(f[3], 0x76)
        self.assertEqual(struct.unpack("<I", f[4:8])[0], B.S_INDEX)
        self.assertEqual(struct.unpack("<I", f[8:12])[0], B.S_TEST)
        self.assertEqual(f[14], sum(f[1:14]) & 0xFF)
        self.assertEqual(f[15], 0)

    def test_frame_rejects_other_address(self):
        with self.assertRaises(B.StageBError):
            B.write_frame(0x0F72E849, B.S_TEST)

    def test_frame_rejects_value_out_of_range(self):
        with self.assertRaises(B.StageBError):
            B.write_frame(B.S_INDEX, 0x1_0000)


class TestArm(unittest.TestCase):
    def test_arm_ok_writes_beef(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0xBEEF)
        before, after = B.arm(r.reader, r.writer)
        self.assertEqual((before, after), (0x0000, 0xBEEF))
        self.assertEqual(len(wf(r)), 1)
        f = wf(r)[0]
        self.assertEqual(f[3], 0x76)
        self.assertEqual(struct.unpack("<I", f[4:8])[0], B.S_INDEX)
        self.assertEqual(struct.unpack("<I", f[8:12])[0], B.S_TEST)

    def test_arm_refuses_nonzero_without_write(self):
        r = Rig()
        r.link.add(value=0x0001)
        with self.assertRaises(B.StageBError):
            B.arm(r.reader, r.writer)
        self.assertEqual(wf(r), [])

    def test_arm_refuses_read_error_without_write(self):
        r = Rig()
        r.link.add(kind=b"\x01")
        with self.assertRaises(S.StrictError):
            B.arm(r.reader, r.writer)
        self.assertEqual(wf(r), [])

    def test_arm_accepts_0x01_write_ack(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0xBEEF, ack_kw={"status": 0x01})
        before, after = B.arm(r.reader, r.writer)
        self.assertEqual((before, after), (0x0000, 0xBEEF))
        self.assertEqual(len(wf(r)), 1)

    def test_arm_bad_ack_stops_without_retry_or_restore(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0xBEEF, ack_kw={"status": 0x02})
        with self.assertRaises(B.StageBError):
            B.arm(r.reader, r.writer)
        self.assertEqual(len(wf(r)), 1)
        self.assertEqual(wf(r)[0][3], 0x76)
        self.assertEqual(struct.unpack("<I", wf(r)[0][8:12])[0], B.S_TEST)

    def test_arm_postread_mismatch_stops_without_retry(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0x0000)
        with self.assertRaises(B.StageBError):
            B.arm(r.reader, r.writer)
        self.assertEqual(len(wf(r)), 1)

    def test_arm_actual_sleep_per_operation(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0xBEEF)
        B.arm(r.reader, r.writer)
        self.assertEqual(r.spy.calls, [0.002, 0.002, 0.002])


class TestRestore(unittest.TestCase):
    def test_restore_ok_writes_zero(self):
        r = Rig()
        r.link.add(value=0xBEEF)
        r.link.add(value=0)
        r.link.add(value=0x0000)
        before, after = B.restore(r.reader, r.writer)
        self.assertEqual((before, after), (0xBEEF, 0x0000))
        self.assertEqual(len(wf(r)), 1)
        f = wf(r)[0]
        self.assertEqual(f[3], 0x76)
        self.assertEqual(struct.unpack("<I", f[8:12])[0], B.S_ORIG)

    def test_restore_refuses_zero_without_write(self):
        r = Rig()
        r.link.add(value=0x0000)
        with self.assertRaises(B.StageBError):
            B.restore(r.reader, r.writer)
        self.assertEqual(wf(r), [])

    def test_restore_refuses_read_error_without_write(self):
        r = Rig()
        r.link.add(kind=b"\x01")
        with self.assertRaises(S.StrictError):
            B.restore(r.reader, r.writer)
        self.assertEqual(wf(r), [])


class TestWhitelistAndCli(unittest.TestCase):
    def test_writer_rejects_other_address_before_usb(self):
        r = Rig()
        with self.assertRaises(B.StageBError):
            r.writer.write_half(0x0F72E849, B.S_TEST)
        self.assertEqual(wf(r), [])

    def test_only_0x76_at_S_and_no_0x9c(self):
        r = Rig()
        r.arm_sequences(0x0000, 0x0000, 0xBEEF)
        B.arm(r.reader, r.writer)
        for f in wf(r):
            self.assertEqual(f[3], 0x76)
            self.assertEqual(struct.unpack("<I", f[4:8])[0], B.S_INDEX)
        for f in r.link.frames:
            self.assertNotEqual(f[3], 0x9C)
            if f[3] == 0x75:
                self.assertEqual(struct.unpack("<I", f[4:8])[0], B.S_INDEX)

    def test_cli_requires_device(self):
        with self.assertRaises(SystemExit) as cm:
            B.main(["baseline"])
        self.assertEqual(cm.exception.code, 2)

    def test_cli_arm_requires_i_understand_before_device(self):
        self.assertEqual(B.main(["--device", "arm"]), 2)

    def test_cli_rejects_nonzero_max_restarts(self):
        with self.assertRaises(SystemExit):
            B.main(["--max-restarts", "1", "baseline"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
