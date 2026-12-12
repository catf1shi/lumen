#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ptp_fuzz.py —— S5M2 正常模式 PTP raw harness（04DA:2382）

用途
----
- `smoke`：只读 GetDeviceInfo + 0x9408，确认相机在正常 PTP 模式、端点可用；
- `fuzz`：发畸形 PTP 容器（声明长度/参数个数/data phase），每次后做 liveness；
- `control`：发 raw USB control transfer（打 usbd 的描述符/控制面）。

安全默认
--------
- 默认只读 opcode：0x1001 / 0x9408 / 0x9402 / 0x9104 / 0x9106 / 0x9108 / 0x910A；
- 写/设置类 opcode（0x9403/0x9409/0x910B/0x9422/0x9902/0x9904）必须显式 `--allow-write`；
- 无自动重试；liveness 失败立即停止并保存 case；
- `--dry-run` 不打开设备，只打印帧。

用法
----
    python3 tools/probes/ptp_fuzz.py --device smoke
    python3 tools/probes/ptp_fuzz.py --device --out work/ptp_fuzz.jsonl fuzz
    python3 tools/probes/ptp_fuzz.py --device --allow-write --opcodes 0x9422 fuzz
    python3 tools/probes/ptp_fuzz.py --dry-run fuzz

依赖：libusb（优先 /tmp/libusb-inst/lib/libusb-1.0.0.dylib）。
"""
from __future__ import annotations

import argparse
import ctypes as C
import json
import os
import struct
import sys
import time

VID, PID = 0x04DA, 0x2382
EP_OUT, EP_IN = 0x01, 0x81

PTP_CMD, PTP_DATA, PTP_RESP, PTP_EVENT = 1, 2, 3, 4

READ_ONLY = (0x1001, 0x9408, 0x9402, 0x9104, 0x9106, 0x9108, 0x910A)
WRITE = (0x9403, 0x9409, 0x910B, 0x9422, 0x9902, 0x9904)


class PtpError(RuntimeError):
    pass


def build_container(code: int, params=(), data=None, tid: int = 1,
                    declared_len: int | None = None, ctype: int | None = None):
    """返回 (frame, actual_len)。data=None → command；data!=None → data phase。"""
    if data is None:
        body = b"".join(struct.pack("<I", p & 0xFFFFFFFF) for p in params)
        ctype = PTP_CMD if ctype is None else ctype
    else:
        body = bytes(data)
        ctype = PTP_DATA if ctype is None else ctype
    actual = 12 + len(body)
    ln = actual if declared_len is None else declared_len
    if not (0 <= ln <= 0xFFFFFFFF):
        raise PtpError(f"declared_len out of range: {ln}")
    return struct.pack("<IHHI", ln, ctype, code, tid) + body, actual


class Link:
    def out(self, data: bytes) -> int: ...
    def in_(self, n: int, timeout: int = 1500): ...
    def close(self) -> None: ...


class LibusbLink(Link):
    """复用 ptp_quality.Ptp 的 libusb 初始化；只加 raw out/in。"""

    def __init__(self):
        from ptp_quality import Ptp
        self.p = Ptp()

    def out(self, data: bytes) -> int:
        return int(self.p._out(data))

    def in_(self, n: int, timeout: int = 1500):
        return self.p._in(n, timeout)

    def close(self) -> None:
        self.p.close()


class PtpSession:
    def __init__(self, link: Link, tid: int = 1):
        self.link = link
        self.tid = tid & 0xFFFFFFFF

    def next_tid(self) -> int:
        t = self.tid
        self.tid = (self.tid + 1) & 0xFFFFFFFF
        return t

    def send(self, code: int, params=(), data=None, tid: int | None = None,
             declared_len: int | None = None) -> int:
        if tid is None:
            tid = self.next_tid()
        frame, actual = build_container(code, params, data, tid, declared_len)
        rc = self.link.out(frame)
        if rc != 0:
            raise PtpError(f"bulk OUT rc={rc}")
        return actual

    def read(self, timeout: int = 1500):
        """返回 (resp_code, data)。超时/短帧返回 (None, data)。"""
        data = bytearray()
        for _ in range(8):
            rc, raw = self.link.in_(65536, timeout)
            if rc != 0 or len(raw) < 12:
                return None, bytes(data)
            ln, typ, code, tid = struct.unpack_from("<IHHI", raw, 0)
            if typ == PTP_DATA:
                data += raw[12:max(12, ln)]
                continue
            if typ == PTP_RESP:
                return code, bytes(data)
            return None, bytes(data)
        return None, bytes(data)

    def transaction(self, code: int, params=(), data=None,
                    declared_len: int | None = None,
                    data_declared_len: int | None = None,
                    timeout: int = 1500):
        tid = self.next_tid()
        self.send(code, params, tid=tid, declared_len=declared_len)
        if data is not None:
            self.send(code, data=data, tid=tid, declared_len=data_declared_len)
        return self.read(timeout)

    def liveness(self) -> bool:
        try:
            rc, _ = self.transaction(0x1001, timeout=1000)
            return rc is not None
        except Exception:
            return False


def base_params(code: int):
    if code == 0x9408:
        return [0x06000010]
    if code in (0x9104, 0x9106, 0x9108, 0x910A):
        return [0]
    return []


def iter_cases(opcodes, max_cases: int):
    """生成畸形容器用例；不发送写 opcode 的语义数据，只变异长度/参数/data。"""
    n = 0
    for code in opcodes:
        params = base_params(code)
        actual = 12 + 4 * len(params)
        cases = [{"code": code, "params": params, "data": None,
                  "declared_len": None, "data_declared_len": None,
                  "label": "valid"}]
        for dl in (0, 11, 12, 13, actual + 1, max(0, actual - 1), 0xFFFF, 0x10000):
            cases.append({"code": code, "params": params, "data": None,
                          "declared_len": dl, "data_declared_len": None,
                          "label": f"cmd_len={dl:#x}"})
        for cnt in (0, 1, 4, 16):
            cases.append({"code": code, "params": [0] * cnt, "data": None,
                          "declared_len": None, "data_declared_len": None,
                          "label": f"params={cnt}"})
        for dlen in (0, 1, 16, 512):
            d = b"\x00" * dlen
            cases.append({"code": code, "params": params, "data": d,
                          "declared_len": None, "data_declared_len": None,
                          "label": f"data={dlen}"})
            cases.append({"code": code, "params": params, "data": d,
                          "declared_len": None, "data_declared_len": 0xFFFF,
                          "label": f"data={dlen}+decl=0xffff"})
        for c in cases:
            if n >= max_cases:
                return
            n += 1
            yield c


def _open(args):
    if not args.device:
        print("拒绝打开设备：需要显式 --device。离线检查：--dry-run。", file=sys.stderr)
        raise SystemExit(2)
    return PtpSession(LibusbLink())


def cmd_smoke(args) -> int:
    s = _open(args)
    try:
        rc_open, _ = s.transaction(0x1002, (1,))
        print(f"0x1002 OpenSession(1) rc={rc_open if rc_open is None else hex(rc_open)}")
        rc, _ = s.transaction(0x1001)
        print(f"0x1001 GetDeviceInfo rc={rc if rc is None else hex(rc)}")
        rc2, data = s.transaction(0x9408, (0x06000010,))
        print(f"0x9408[0x06000010] rc={rc2 if rc2 is None else hex(rc2)} data={len(data)} B")
        if rc2 == 0x2003:
            rc_v, _ = s.transaction(0x9102, (0x00010001,), data=b"")
            print(f"0x9102 LuxOpenSession rc={rc_v if rc_v is None else hex(rc_v)}")
            rc2, data = s.transaction(0x9408, (0x06000010,))
            print(f"0x9408 retry rc={rc2 if rc2 is None else hex(rc2)} data={len(data)} B")
        s.transaction(0x1003)
        return 0 if rc is not None and rc2 is not None else 3
    finally:
        s.link.close()


def cmd_fuzz(args) -> int:
    opcodes = [int(x, 0) for x in args.opcodes.split(",") if x.strip()]
    if not args.allow_write:
        bad = [x for x in opcodes if x in WRITE]
        if bad:
            print(f"拒绝写/设置类 opcode {bad}；如确需，加 --allow-write", file=sys.stderr)
            return 2
    if args.dry_run:
        for c in iter_cases(opcodes, args.max_cases):
            print(c)
        return 0
    s = _open(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    out = open(args.out, "w")
    try:
        for i, c in enumerate(iter_cases(opcodes, args.max_cases)):
            rec = {"i": i, **c}
            try:
                rc, data = s.transaction(
                    c["code"], c["params"], c["data"],
                    c["declared_len"], c["data_declared_len"])
                rec["rc"] = rc
                rec["data_len"] = len(data)
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {e}"
                rc = None
            live = s.liveness()
            rec["live"] = live
            out.write(json.dumps(rec) + "\n")
            out.flush()
            print(f"[{i}] {c['label']} opcode={c['code']:#06x} rc={rec.get('rc')} live={live}")
            if not live:
                print("STOP: liveness failed; 保存 case，不重试", file=sys.stderr)
                return 3
            time.sleep(max(0.0, args.delay))
        return 0
    finally:
        out.close()
        s.link.close()


def cmd_control(args) -> int:
    if args.dry_run:
        print(f"bmRequestType={args.bm_request_type:#04x} bRequest={args.b_request:#04x} "
              f"wValue={args.w_value:#06x} wIndex={args.w_index:#06x} "
              f"len={args.length} data={args.data}")
        return 0
    link = LibusbLink()
    try:
        p = link.p
        if args.data:
            data = bytes.fromhex(args.data)
            buf = (C.c_ubyte * len(data)).from_buffer_copy(data)
            n = len(data)
        else:
            n = args.length
            buf = (C.c_ubyte * n)()
        rc = p.l.libusb_control_transfer(
            p.h, args.bm_request_type, args.b_request,
            args.w_value, args.w_index, buf, n, args.timeout)
        print(f"control rc={rc} data={bytes(buf[:max(0, rc)]).hex()}")
        return 0 if rc >= 0 else 3
    finally:
        link.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="S5M2 PTP raw harness（默认只读）")
    ap.add_argument("--device", action="store_true", help="显式允许打开 04DA:2382")
    ap.add_argument("--dry-run", action="store_true", help="不打开设备，只打印")
    ap.add_argument("--allow-write", action="store_true", help="允许写/设置类 opcode")
    ap.add_argument("--opcodes", default=",".join(hex(x) for x in READ_ONLY))
    ap.add_argument("--max-cases", type=int, default=200)
    ap.add_argument("--delay", type=float, default=0.02)
    ap.add_argument("--out", default="work/ptp_fuzz.jsonl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("smoke")
    f = sub.add_parser("fuzz")
    # 允许把 fuzz 专用参数放在子命令后；不覆盖全局默认值
    f.add_argument("--opcodes", default=argparse.SUPPRESS)
    f.add_argument("--max-cases", type=int, default=argparse.SUPPRESS)
    f.add_argument("--delay", type=float, default=argparse.SUPPRESS)
    f.add_argument("--out", default=argparse.SUPPRESS)
    c = sub.add_parser("control")
    c.add_argument("--bm-request-type", type=lambda x: int(x, 0), default=0x80)
    c.add_argument("--b-request", type=lambda x: int(x, 0), default=0x06)
    c.add_argument("--w-value", type=lambda x: int(x, 0), default=0x0100)
    c.add_argument("--w-index", type=lambda x: int(x, 0), default=0)
    c.add_argument("--length", type=int, default=0x40)
    c.add_argument("--data", default=None, help="hex；OUT 时使用")
    c.add_argument("--timeout", type=int, default=1000)
    a = ap.parse_args(argv)
    if a.cmd == "smoke":
        return cmd_smoke(a)
    if a.cmd == "fuzz":
        return cmd_fuzz(a)
    return cmd_control(a)


if __name__ == "__main__":
    sys.exit(main())
