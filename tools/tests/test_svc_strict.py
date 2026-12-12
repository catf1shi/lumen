#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""svc_strict.py 的离线 fake-transport 测试（docs/61 §5.1 要求）。

运行：
    python3 tools/tests/test_svc_strict.py -v
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.probes import svc_strict as S  # noqa: E402


def make_reply(value: int = 0x7F19, status: int = 0x36, *,
               delta: int = 0, term: int = 0,
               b0: int = 0x08, b1: int = 0x00, b2: int = 0xFF) -> bytes:
    r = bytearray(16)
    r[0], r[1], r[2], r[3] = b0, b1, b2, status
    r[4] = value & 0xFF
    r[5] = (value >> 8) & 0xFF
    r[14] = (sum(r[1:14]) + delta) & 0xFF
    r[15] = term
    return bytes(r)


class FakeLink(S.Link):
    def __init__(self):
        self.reads = []          # [(kind_bytes, reply_bytes), ...]
        self.frames = []
        self.wr_rc = 0
        self.ctrls = []
        self._reply = b""

    def add(self, value=None, kind=b"\x08", reply=None, **kw):
        if reply is None:
            reply = make_reply(value if value is not None else 0, **kw)
        self.reads.append((kind, reply))

    def ctrl(self, idx):
        self.ctrls.append(idx)

    def wr(self, data):
        self.frames.append(bytes(data))
        return self.wr_rc

    def rd(self, n, timeout):
        if n == 1:
            kind, self._reply = self.reads.pop(0)
            return kind
        if n == 16:
            return self._reply
        return b""

    def drain(self):
        pass

    def close(self):
        pass


class SleepSpy:
    def __init__(self):
        self.calls = []

    def __call__(self, d):
        self.calls.append(d)


class DummySvc:
    def __init__(self, rc, data):
        self.rc, self.data = rc, data

    def _rd(self, n, t):
        return self.rc, self.data


class TestRealLinkRc(unittest.TestCase):
    def link(self, rc, data):
        l = S.RealLink.__new__(S.RealLink)
        l._svc = DummySvc(rc, data)
        return l

    def test_read_rc_zero_passes(self):
        self.assertEqual(self.link(0, b"\x08").rd(1, 100), b"\x08")

    def test_read_rc_nonzero_raises(self):
        with self.assertRaises(S.StrictError):
            self.link(-7, b"").rd(16, 200)


class TestFrameAndReply(unittest.TestCase):
    def test_request_frame_is_0x75_and_checksum_ok(self):
        f = S.request_frame(0x0F72E060)
        self.assertEqual(len(f), 16)
        self.assertEqual(f[3], 0x75)
        self.assertEqual(struct.unpack("<I", f[4:8])[0], 0x0F72E060)
        self.assertEqual(f[14], (sum(f[1:14]) & 0xFF))
        self.assertEqual(f[15], 0x00)

    def test_request_frame_rejects_out_of_range(self):
        with self.assertRaises(S.StrictError):
            S.request_frame(0x1_00000000)

    def test_parse_reply_valid(self):
        self.assertEqual(S.parse_reply(make_reply(0x7F19)), 0x7F19)

    def test_parse_reply_rejects_each_bad_field(self):
        bads = [
            make_reply(b0=0x01),
            make_reply(b1=0xFF),
            make_reply(b2=0x00),
            make_reply(status=0x01),
            make_reply(delta=1),
            make_reply(term=1),
            make_reply()[:8],
        ]
        for r in bads:
            with self.assertRaises(S.StrictError):
                S.parse_reply(r)


class TestStrictReader(unittest.TestCase):
    def reader(self, fake, delay=0.002):
        spy = SleepSpy()
        return S.StrictReader(fake, delay=delay, sleep=spy), spy

    def test_actual_sleep_before_each_read(self):
        fake = FakeLink()
        fake.add(value=0x1234)
        fake.add(value=0x5678)
        r, spy = self.reader(fake)
        self.assertEqual(r.read_half(1), 0x1234)
        self.assertEqual(r.read_half(2), 0x5678)
        self.assertEqual(spy.calls, [0.002, 0.002])

    def test_valid_read(self):
        fake = FakeLink()
        fake.add(value=0x7F19)
        r, _ = self.reader(fake)
        self.assertEqual(r.read_half(0x0F72E060), 0x7F19)

    def test_wrong_kind_fails_and_does_not_retry(self):
        fake = FakeLink()
        fake.add(kind=b"\x01")
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)
        self.assertEqual(len(fake.frames), 1)

    def test_short_kind_fails(self):
        fake = FakeLink()
        fake.add(kind=b"")
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)

    def test_wrong_status_fails(self):
        fake = FakeLink()
        fake.add(value=0, status=0x01)
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)

    def test_bad_checksum_fails(self):
        fake = FakeLink()
        fake.add(value=0, delta=1)
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)

    def test_bad_terminator_fails(self):
        fake = FakeLink()
        fake.add(value=0, term=1)
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)

    def test_short_reply_fails(self):
        fake = FakeLink()
        fake.add(reply=make_reply(0)[:8])
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)

    def test_out_timeout_fails(self):
        fake = FakeLink()
        fake.wr_rc = 1
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_half(0)
        self.assertEqual(len(fake.frames), 1)

    def test_only_0x75_is_ever_sent(self):
        fake = FakeLink()
        fake.add(value=1)
        fake.add(value=2)
        r, _ = self.reader(fake)
        r.read_half(0)
        r.read_half(1)
        for f in fake.frames:
            self.assertEqual(f[3], 0x75)
            self.assertNotIn(f[3], (0x76, 0x9C))

    def test_read_block_count_is_halfwords(self):
        fake = FakeLink()
        fake.add(value=0x1111)
        fake.add(value=0x2222)
        r, _ = self.reader(fake)
        data = r.read_block(0x100, 2)
        self.assertEqual(len(data), 4)
        self.assertEqual(data, struct.pack("<HH", 0x1111, 0x2222))

    def test_read_block_stops_on_first_failure(self):
        fake = FakeLink()
        fake.add(value=0x1111)
        fake.add(kind=b"\x01")
        fake.add(value=0x3333)
        r, _ = self.reader(fake)
        with self.assertRaises(S.StrictError):
            r.read_block(0, 3)
        self.assertEqual(len(fake.frames), 2)   # 第二次失败即停，没有第三次


class TestCli(unittest.TestCase):
    def test_requires_device_flag(self):
        with self.assertRaises(SystemExit) as cm:
            S.main(["probe", "0"])
        self.assertEqual(cm.exception.code, 2)

    def test_rejects_nonzero_max_restarts(self):
        with self.assertRaises(SystemExit):
            S.main(["--max-restarts", "1", "probe", "0"])

    def test_dump_writes_only_after_complete_success(self):
        fake = FakeLink()
        fake.add(value=0xAAAA)
        fake.add(value=0xBBBB)
        reader = S.StrictReader(fake, delay=0)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.bin"
            with mock.patch.object(S, "_open", return_value=reader):
                rc = S.cmd_dump(SimpleNamespace(start=0, count=2, out=str(out)))
            self.assertEqual(rc, 0)
            self.assertEqual(out.read_bytes(), struct.pack("<HH", 0xAAAA, 0xBBBB))

    def test_dump_does_not_write_partial_file_on_failure(self):
        fake = FakeLink()
        fake.add(value=0xAAAA)
        fake.add(kind=b"\x01")
        reader = S.StrictReader(fake, delay=0)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "y.bin"
            with mock.patch.object(S, "_open", return_value=reader):
                with self.assertRaises(S.StrictError):
                    S.cmd_dump(SimpleNamespace(start=0, count=2, out=str(out)))
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
