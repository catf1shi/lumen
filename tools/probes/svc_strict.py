#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
svc_strict.py —— 服务模式**严格只读**工具（docs/61 §5.1 门控）
================================================================================

只做 0x75 半字读。没有 0x76、没有 0x9C、没有自动重启、没有内部重试。

严格语义
--------
1. 每次设备读操作前 `sleep(delay)`（默认 2 ms），实际执行，不是只设变量。
2. 首次短帧 / 错误类型 / 错误状态 / 校验失败 / 掉线 → 立即 `StrictError`，不重试。
3. 没有 `--max-restarts` 的自动重启；`--max-restarts` 只接受 0。
4. 只读路径只发送 `f[3]=0x75`；任何写命令都不会被发送。
5. `count` 单位是**半字（2 字节）**，与 docs/61 §5.1 一致。

响应判据（16 字节）
-------------------
    reply[0]  = 0x08
    reply[1]  = 0x00
    reply[2]  = 0xFF
    reply[3]  = 0x36
    reply[14] = sum(reply[1:14]) & 0xFF
    reply[15] = 0x00
    value     = reply[4] | (reply[5] << 8)

用法（**先通过 test_svc_strict.py，再上机**）
--------------------------------------------
    python3 tools/probes/svc_strict.py --device probe 0x0F72E060
    python3 tools/probes/svc_strict.py --device --delay 0.002 \
        dump 0x0F72E060 2040 work/detour/cave_a.bin

没有 `--device` 时拒绝打开设备；离线测试请跑：

    python3 tools/test_svc_strict.py -v
"""
from __future__ import annotations

import argparse
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


class StrictError(RuntimeError):
    """任何一次读不严格符合协议就抛出；调用方必须停止，不得重试未知地址。"""


def checksum(frame: bytes) -> int:
    return sum(frame[1:14]) & 0xFF


def request_frame(index: int) -> bytes:
    if not (0 <= index <= 0xFFFFFFFF):
        raise StrictError(f"index out of range: {index:#x}")
    f = bytearray(16)
    f[0] = 0x08
    f[1] = 0x00
    f[2] = 0xFF
    f[3] = 0x75
    f[4:8] = struct.pack("<I", index)
    f[14] = checksum(f)
    f[15] = 0
    return bytes(f)


def parse_reply(reply: bytes) -> int:
    """严格校验 16 字节应答；任何不符都抛 StrictError。"""
    if len(reply) != 16:
        raise StrictError(f"reply length {len(reply)} != 16")
    if reply[0] != 0x08:
        raise StrictError(f"reply[0]={reply[0]:#04x} != 0x08")
    if reply[1] != 0x00:
        raise StrictError(f"reply[1]={reply[1]:#04x} != 0x00")
    if reply[2] != 0xFF:
        raise StrictError(f"reply[2]={reply[2]:#04x} != 0xff")
    if reply[3] != 0x36:
        raise StrictError(f"status reply[3]={reply[3]:#04x} != 0x36")
    if reply[14] != (sum(reply[1:14]) & 0xFF):
        raise StrictError(
            f"checksum reply[14]={reply[14]:#04x} != {sum(reply[1:14]) & 0xFF:#04x}")
    if reply[15] != 0x00:
        raise StrictError(f"terminator reply[15]={reply[15]:#04x} != 0x00")
    return reply[4] | (reply[5] << 8)


class Link:
    """最小传输接口；RealLink 与 FakeLink 都实现它。"""

    def ctrl(self, idx: int) -> None: ...
    def wr(self, data: bytes) -> int: ...
    def rd(self, n: int, timeout: int) -> bytes: ...
    def drain(self) -> None: ...
    def close(self) -> None: ...


class RealLink(Link):
    """真实 libusb 传输；延迟导入 ram_read，离线测试不需要 libusb。"""

    def __init__(self):
        repo_root = str(Path(__file__).resolve().parents[2])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from tools.probes import ram_read  # noqa: WPS433
        self._svc = ram_read.Svc()

    def ctrl(self, idx: int) -> None:
        self._svc._ctrl(idx)

    def wr(self, data: bytes) -> int:
        return int(self._svc._wr(data))

    def rd(self, n: int, timeout: int) -> bytes:
        rc, data = self._svc._rd(n, timeout)
        if rc != 0:
            raise StrictError(f"USB read rc={rc}")
        return data

    def drain(self) -> None:
        self._svc.drain()

    def close(self) -> None:
        self._svc._close_handle()


@dataclass
class StrictReader:
    link: Link
    delay: float = 0.002
    sleep: Callable[[float], None] = time.sleep

    def read_half(self, index: int) -> int:
        """一次严格的 0x75 读；失败立即抛 StrictError，不重试。"""
        if self.delay:
            self.sleep(self.delay)          # ★ 实际节流
        f = request_frame(index)
        self.link.ctrl(0)
        if self.link.wr(f) != 0:
            raise StrictError("OUT-timeout")
        self.link.ctrl(1)
        kind = self.link.rd(1, 100)
        if len(kind) != 1:
            raise StrictError(f"kind length {len(kind)} != 1")
        if kind[0] != 0x08:
            raise StrictError(f"kind byte {kind[0]:#04x} != 0x08")
        self.link.ctrl(1)
        reply = self.link.rd(16, 200)
        return parse_reply(reply)

    def read_block(self, start: int, count: int) -> bytes:
        """count 为半字数；全部成功才返回，任何失败抛错，不写部分文件。"""
        if count < 0:
            raise StrictError("count < 0")
        buf = bytearray()
        for i in range(count):
            v = self.read_half((start + i) & 0xFFFFFFFF)
            buf += struct.pack("<H", v)
        return bytes(buf)


def cmd_probe(args) -> int:
    reader = _open(args)
    try:
        v = reader.read_half(args.index)
        print(f"0x{args.index:08X} -> 0x{v:04X}")
        return 0
    finally:
        _close(reader)


def cmd_dump(args) -> int:
    reader = _open(args)
    try:
        data = reader.read_block(args.start, args.count)
    finally:
        _close(reader)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"读 {len(data)} B（{args.count} 个半字）→ {out}")
    return 0


def _open(args) -> StrictReader:
    if not args.device:
        print("拒绝打开设备：本工具要求显式 --device。离线测试：python3 tools/test_svc_strict.py -v",
              file=sys.stderr)
        raise SystemExit(2)
    link = RealLink()
    link.drain()
    return StrictReader(link, delay=args.delay)


def _close(reader: StrictReader) -> None:
    try:
        reader.link.close()
    except Exception:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="服务模式严格只读（0x75）；无写命令、无重试、无自动重启")
    ap.add_argument("--device", action="store_true", help="显式允许打开真实设备")
    ap.add_argument("--delay", type=float, default=0.002, help="每次读前实际等待（秒）")
    ap.add_argument("--max-restarts", type=int, default=0, choices=[0],
                    help="只接受 0：失败即停止，不自动重启")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe", help="读一个半字")
    p.add_argument("index", type=lambda s: int(s, 0))
    p.set_defaults(func=cmd_probe)
    d = sub.add_parser("dump", help="连续读；count 单位是半字")
    d.add_argument("start", type=lambda s: int(s, 0))
    d.add_argument("count", type=int)
    d.add_argument("out")
    d.set_defaults(func=cmd_dump)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
