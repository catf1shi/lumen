#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
detour_stage_b.py —— 阶段 B 的单 halfword 白名单工具（docs/61 §6.1）
================================================================================

只允许一个地址：

    S PA    = 0x4_1EE5D090
    S index = 0x0F72E848
    原值    = 0x0000
    测试值  = 0xBEEF

语义（fail-closed）
-------------------
- `arm`：严格读 S，必须 = 0x0000；否则**不发 0x76**。
  写 0xBEEF；严格回读，必须 = 0xBEEF；否则停止、不重试、不自动恢复。
- `restore`：严格读 S，必须 = 0xBEEF；否则**不发 0x76**。
  写 0x0000；严格回读，必须 = 0x0000。
- `baseline` / `verify`：只读并打印，不写。
- 任何读/写响应异常、掉线、校验失败：立即抛错；不自动重启、不重试。
- 地址白名单在**任何 USB 操作之前**检查；其他地址一律拒绝。
- `arm`/`restore` 必须显式 `--i-understand`；它只是工具门，不是机主授权。

这不是 hook 工具，也不做热重启；热重启是手动步骤。即使 `arm` 成功，
也只证明“写进去了”，不证明 cave 跨热重启保留，更不证明代码可执行。

用法（**先跑离线测试，且获得机主当场授权后才上机**）
------------------------------------------------------
    python3 tools/test_detour_stage_b.py -v

    python3 tools/probes/detour_stage_b.py --device baseline
    python3 tools/probes/detour_stage_b.py --device --i-understand arm
    # 手动 OFF→ON，Playback+AF-ON 回服务模式
    python3 tools/probes/detour_stage_b.py --device verify
    python3 tools/probes/detour_stage_b.py --device --i-understand restore
"""
from __future__ import annotations

import argparse
import struct
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.probes.svc_strict import (Link, RealLink, StrictError, StrictReader, checksum,
                                     parse_reply)

S_INDEX = 0x0F72E848
S_PA = 0x4_1EE5D090
S_ORIG = 0x0000
S_TEST = 0xBEEF


class StageBError(RuntimeError):
    pass


# 0x76 的 ack 与 0x75 读应答不同：实测 status=0x01（不是 0x36）。
# 仍校验 type/checksum/term；status 只接受 0x01 或 0x36。
WRITE_ACK_STATUSES = (0x01, 0x36)


def validate_write_ack(reply: bytes) -> None:
    if len(reply) != 16:
        raise StageBError(f"write ack length {len(reply)} != 16: {reply.hex()}")
    if reply[0] != 0x08 or reply[1] != 0x00 or reply[2] != 0xFF:
        raise StageBError(f"write ack header {reply[:4].hex()} != 08 00 ff")
    if reply[3] not in WRITE_ACK_STATUSES:
        raise StageBError(f"write ack status {reply[3]:#04x} not in {WRITE_ACK_STATUSES}: {reply.hex()}")
    if reply[14] != (sum(reply[1:14]) & 0xFF):
        raise StageBError(f"write ack checksum {reply[14]:#04x} != {sum(reply[1:14]) & 0xFF:#04x}: {reply.hex()}")
    if reply[15] != 0x00:
        raise StageBError(f"write ack terminator {reply[15]:#04x} != 0: {reply.hex()}")


def write_frame(index: int, value: int) -> bytes:
    if index != S_INDEX:
        raise StageBError(f"address {index:#x} not whitelisted (only {S_INDEX:#x})")
    if not (0 <= value <= 0xFFFF):
        raise StageBError(f"value {value:#x} out of 16-bit range")
    f = bytearray(16)
    f[0] = 0x08
    f[1] = 0x00
    f[2] = 0xFF
    f[3] = 0x76
    f[4:8] = struct.pack("<I", index)
    f[8:12] = struct.pack("<I", value)
    f[14] = checksum(f)
    f[15] = 0
    return bytes(f)


class StrictWriter:
    """唯一的写路径；白名单 + 严格 ack 校验，无重试。"""

    def __init__(self, link: Link, delay: float = 0.002, sleep=time.sleep):
        self.link = link
        self.delay = delay
        self.sleep = sleep

    def write_half(self, index: int, value: int) -> None:
        f = write_frame(index, value)       # 白名单/范围检查在这里，先于任何 USB
        if self.delay:
            self.sleep(self.delay)
        self.link.ctrl(0)
        if self.link.wr(f) != 0:
            raise StageBError("OUT-timeout")
        self.link.ctrl(1)
        kind = self.link.rd(1, 100)
        if len(kind) != 1:
            raise StageBError(f"kind length {len(kind)} != 1")
        if kind[0] != 0x08:
            raise StageBError(f"kind byte {kind[0]:#04x} != 0x08")
        self.link.ctrl(1)
        reply = self.link.rd(16, 200)
        validate_write_ack(reply)            # 0x76 ack：status 0x01/0x36 + 全校验


def read_s(reader: StrictReader) -> int:
    return reader.read_half(S_INDEX)


def arm(reader: StrictReader, writer: StrictWriter) -> tuple[int, int]:
    before = read_s(reader)
    if before != S_ORIG:
        raise StageBError(f"pre-read S={before:#06x} != {S_ORIG:#06x}; no write sent")
    try:
        writer.write_half(S_INDEX, S_TEST)
    except Exception as exc:
        state = None
        try:
            state = read_s(reader)
        except Exception as exc2:
            state = f"read-failed({exc2})"
        raise StageBError(f"arm write failed: {exc}; read-only S={state}; no retry") from exc
    after = read_s(reader)
    if after != S_TEST:
        raise StageBError(f"post-read S={after:#06x} != {S_TEST:#06x}; stop, no retry")
    return before, after


def restore(reader: StrictReader, writer: StrictWriter) -> tuple[int, int]:
    before = read_s(reader)
    if before != S_TEST:
        raise StageBError(f"pre-read S={before:#06x} != {S_TEST:#06x}; no write sent")
    try:
        writer.write_half(S_INDEX, S_ORIG)
    except Exception as exc:
        state = None
        try:
            state = read_s(reader)
        except Exception as exc2:
            state = f"read-failed({exc2})"
        raise StageBError(f"restore write failed: {exc}; read-only S={state}; no retry") from exc
    after = read_s(reader)
    if after != S_ORIG:
        raise StageBError(f"post-read S={after:#06x} != {S_ORIG:#06x}; stop, no retry")
    return before, after


def _open(args):
    if not args.device:
        print("拒绝打开设备：需要显式 --device。离线测试：python3 tools/test_detour_stage_b.py -v",
              file=sys.stderr)
        raise SystemExit(2)
    link = RealLink()
    link.drain()
    reader = StrictReader(link, delay=args.delay)
    writer = StrictWriter(link, delay=args.delay)
    return link, reader, writer


def _close(link) -> None:
    try:
        link.close()
    except Exception:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="阶段 B：只对 S=0x0F72E848 的 fail-closed 单 halfword 工具")
    ap.add_argument("--device", action="store_true", help="显式允许打开真实设备")
    ap.add_argument("--delay", type=float, default=0.002, help="每次读/写前的实际等待（秒）")
    ap.add_argument("--max-restarts", type=int, default=0, choices=[0],
                    help="只接受 0：失败即停止，不自动重启")
    ap.add_argument("--i-understand", action="store_true",
                    help="arm/restore 必须显式确认风险；这不是机主授权")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("baseline", "verify", "arm", "restore"):
        sub.add_parser(name)
    args = ap.parse_args(argv)

    if args.cmd in ("arm", "restore") and not args.i_understand:
        print("拒绝：arm/restore 需要 --i-understand；且仍需机主当场明确授权。",
              file=sys.stderr)
        return 2

    link, reader, writer = _open(args)
    try:
        if args.cmd in ("baseline", "verify"):
            v = read_s(reader)
            print(f"S = 0x{v:04X}")
            if v == S_ORIG:
                print("状态：0x0000（未写入 / 已恢复）")
            elif v == S_TEST:
                print("状态：0xBEEF（当前值；是否跨热重启保留，需在热重启后 verify）")
            else:
                print("状态：异常值；停止，按真断电流程处理")
            return 0

        if args.cmd == "arm":
            before, after = arm(reader, writer)
            print(f"ARM OK: 0x{before:04X} -> 0x{after:04X}")
            print("现在手动：正常 OFF→ON（不拔电池）→ Playback+AF-ON 回服务模式")
            print("然后运行：python3 tools/probes/detour_stage_b.py --device verify")
            print("若 verify=0xBEEF：再运行 --i-understand restore")
            print("若 verify=0x0000：停止 detour，报告 cave 不保留")
            return 0

        if args.cmd == "restore":
            before, after = restore(reader, writer)
            print(f"RESTORE OK: 0x{before:04X} -> 0x{after:04X}")
            return 0
    except (StageBError, StrictError) as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 3
    finally:
        _close(link)
    return 0


if __name__ == "__main__":
    sys.exit(main())
