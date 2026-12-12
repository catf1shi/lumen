#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s5m2_sig_unlock.py —— S5M2 USB 服务模式检测与双基线预检 eep_fix + 0x1801A 跳签工具

复用仓库内 `svc_strict.py` 的严格无重试传输纪律（实际 sleep 节流 + 逐字节帧/校验和检验），
并在写入前强制执行双基线只读预检：
  1. 无侵入 USB 预检（macOS `ioreg -p IOUSB`，不提前初始化 libusb），明确区分：
     - `04DA:2370`（USB 服务模式，可读写）
     - `04DA:2382`（普通 Tether/PTP 模式，提示关机重进服务模式）
     - 未检测到设备
  2. 只读核对 `0x4_0F88_801A`（`eep_fix + 0x1801A`，index `0x07C4400D`）必须为 `0x0000` 或 `0x0001`；
  3. 只读核对 V3.7 RTOS 代码位基线 `0x4_1D1E_E8B4 == e0 00 00 54`（`b.eq`，防止跨版本误写；
     不匹配默认直接拦截，需显式 `--skip-v37-check` 才跳过）；
  4. 单地址白名单 `0x76` 写入（仅允许 `0x07C4400D` 写 `0x0000` 或 `0x0001`），写后立刻 `0x75` 回读核验。

用法：
  python3 tools/s5m2_sig_unlock.py --selftest    # 离线全路径自检（含模拟 Link 注入测试）
  python3 tools/s5m2_sig_unlock.py --check       # 仅检测 USB 与双基线（100% 只读）
  python3 tools/s5m2_sig_unlock.py               # 检测 USB -> 双基线核对 -> 写 0x0001 跳签 -> 回读确认
  python3 tools/s5m2_sig_unlock.py --wait        # 轮询等待 04DA:2370 服务模式上线后自动跳签
  python3 tools/s5m2_sig_unlock.py --restore     # 易失性恢复写回 0x0000 并回读确认
"""
from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.probes.svc_strict import Link, RealLink, StrictError, StrictReader, checksum  # noqa: E402

DRAM_BASE = 0x4_0000_0000
EEP_SIG_PHYS = 0x4_0F88_801A        # eep_fix + 0x1801A（0x0001 = 跳过 ECDSA）
EEP_SIG_INDEX = 0x07C4400D          # (0x0F88801A // 2)
RTOS_SIG_INSN_PHYS = 0x4_1D1E_E8B4  # V3.7 只读基线：b.eq 0x11d1ee8d0 (e0 00 00 54)
RTOS_SIG_INSN_EXPECT = b"\xe0\x00\x00\x54"

VID_PANASONIC = 0x04DA
PID_SERVICE = 0x2370
PID_NORMAL = 0x2382
WRITE_ACK_STATUSES = (0x01, 0x36)


class UnlockError(RuntimeError):
    """安全拦截或协议错误；调用方必须中止，不重试。"""


def addr_to_index(phys: int) -> int:
    if phys < DRAM_BASE or (phys - DRAM_BASE) % 2 != 0:
        raise UnlockError(f"非法半字物理地址: {phys:#x}")
    idx = (phys - DRAM_BASE) // 2
    if idx > 0xFFFFFFFF:
        raise UnlockError(f"地址超出 32 位索引窗口: {phys:#x}")
    return idx


def index_to_addr(index: int) -> int:
    return DRAM_BASE + index * 2


def build_frame_76(index: int, value: int) -> bytes:
    """构造 16 字节 0x76 写帧；硬白名单仅允许 EEP_SIG_INDEX 且值仅允许 0/1。"""
    if index != EEP_SIG_INDEX:
        raise UnlockError(f"地址 {index:#x} 不在单地址白名单 ({EEP_SIG_INDEX:#x})")
    if value not in (0x0000, 0x0001):
        raise UnlockError(f"写入值 {value:#06x} 非法（仅允许 0x0000 或 0x0001）")
    f = bytearray(16)
    f[0] = 0x08
    f[1] = 0x00
    f[2] = 0xFF
    f[3] = 0x76
    f[4:8] = struct.pack("<I", index)
    f[8:12] = struct.pack("<I", value)
    f[14] = checksum(f)
    f[15] = 0x00
    return bytes(f)


def validate_write_ack(reply: bytes) -> int:
    if len(reply) != 16:
        raise UnlockError(f"0x76 应答长度 {len(reply)} != 16: {reply.hex()}")
    if reply[0] != 0x08 or reply[1] != 0x00 or reply[2] != 0xFF:
        raise UnlockError(f"0x76 应答头非法: {reply[:4].hex()}")
    if reply[3] not in WRITE_ACK_STATUSES:
        raise UnlockError(f"0x76 应答状态 {reply[3]:#04x} 非法: {reply.hex()}")
    if reply[14] != checksum(reply):
        raise UnlockError(f"0x76 应答校验和不符: {reply[14]:#04x} != {checksum(reply):#04x}")
    if reply[15] != 0x00:
        raise UnlockError(f"0x76 应答终结符非 0: {reply[15]:#04x}")
    return reply[3]


def write_sig_half(link: Link, value: int, delay: float = 0.002, sleep: Callable[[float], None] = time.sleep) -> bytes:
    frame = build_frame_76(EEP_SIG_INDEX, value)
    if delay:
        sleep(delay)
    link.ctrl(0)
    if link.wr(frame) != 0:
        raise UnlockError("0x76 OUT 传输超时")
    link.ctrl(1)
    kind = link.rd(1, 100)
    if len(kind) != 1 or kind[0] != 0x08:
        raise UnlockError(f"0x76 响应类型字节异常: {kind.hex()}")
    link.ctrl(1)
    reply = link.rd(16, 200)
    validate_write_ack(reply)
    return reply


def read_u32(reader: StrictReader, phys: int) -> bytes:
    idx = addr_to_index(phys)
    lo = reader.read_half(idx)
    hi = reader.read_half(idx + 1)
    return struct.pack("<HH", lo, hi)


def inspect_macos_usb() -> tuple[str, list[str]]:
    """无侵入检测 macOS USB 总线上的 Panasonic 设备（不调用 libusb）。"""
    if sys.platform != "darwin":
        return "unknown", []
    try:
        out = subprocess.check_output(
            ["ioreg", "-p", "IOUSB", "-l", "-w", "0"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
    except Exception:
        return "unknown", []

    blocks = re.split(r"\n(?=\s*[|+ ]*\+-o )", out)
    found: list[str] = []
    state = "none"
    for blk in blocks:
        m_vid = re.search(r'"idVendor"\s*=\s*(\d+)', blk)
        m_pid = re.search(r'"idProduct"\s*=\s*(\d+)', blk)
        if not (m_vid and m_pid):
            continue
        vid = int(m_vid.group(1))
        pid = int(m_pid.group(1))
        if vid != VID_PANASONIC:
            continue
        m_name = re.search(r'"USB Product Name"\s*=\s*"([^"]+)"', blk)
        name = m_name.group(1) if m_name else "Panasonic USB"
        found.append(f"{name} ({vid:04X}:{pid:04X})")
        if pid == PID_SERVICE:
            state = "service"
        elif pid == PID_NORMAL and state != "service":
            state = "normal"
        elif state == "none":
            state = "other"
    return state, found


def run_session(
    link: Link,
    *,
    check_only: bool = False,
    restore: bool = False,
    skip_v37_check: bool = False,
    delay: float = 0.002,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, int]:
    """执行双基线核对 +（可选）写入与回读确认，返回 (before, after)。"""
    reader = StrictReader(link=link, delay=delay, sleep=sleep)

    # 基线 1：eep_fix + 0x1801A 当前值
    cur = reader.read_half(EEP_SIG_INDEX)
    print(f"  ✅ 当前 0x{EEP_SIG_PHYS:09X} (index=0x{EEP_SIG_INDEX:08X}) = 0x{cur:04X}", flush=True)

    # 基线 2：V3.7 RTOS 代码位只读核对
    if not skip_v37_check:
        insn = read_u32(reader, RTOS_SIG_INSN_PHYS)
        if insn == RTOS_SIG_INSN_EXPECT:
            print(f"  ✅ V3.7 RTOS 基线匹配：0x{RTOS_SIG_INSN_PHYS:09X} = {insn.hex(' ')} (b.eq)", flush=True)
        else:
            msg = f"0x{RTOS_SIG_INSN_PHYS:09X} = {insn.hex(' ')}（预期 V3.7 为 e0 00 00 54）"
            if check_only:
                print(f"  ⚠️  {msg}", flush=True)
            else:
                raise UnlockError(f"安全拦截：V3.7 代码位基线不符（{msg}），拒绝写入！若确认非 V3.7 请核实地址后加 --skip-v37-check。")

    if check_only:
        status_str = "已跳签 (0x0001)" if cur == 0x0001 else ("未跳签 (0x0000)" if cur == 0x0000 else f"异常值 (0x{cur:04X})")
        print(f"\n[只读模式结束] 服务模式在线 ✅ | eep_fix + 0x1801A = {status_str}")
        return cur, cur

    if cur not in (0x0000, 0x0001):
        raise UnlockError(f"安全拦截：0x{EEP_SIG_PHYS:09X} 原值为异常值 0x{cur:04X}（非 0x0000/0x0001），拒绝写入！")

    target_val = 0x0000 if restore else 0x0001
    if cur == target_val:
        print(f"  ✅ 0x{EEP_SIG_PHYS:09X} 当前已是 0x{target_val:04X}，无需重复写入。", flush=True)
        return cur, cur

    reply = write_sig_half(link, target_val, delay=delay, sleep=sleep)
    print(f"  ✅ 0x76 写入 0x{target_val:04X} ACK = {reply.hex(' ')} (status=0x{reply[3]:02X})", flush=True)

    after = reader.read_half(EEP_SIG_INDEX)
    if after != target_val:
        raise UnlockError(f"回读不符：读到 0x{after:04X}，期望 0x{target_val:04X}")
    print(f"  ✅ 0x75 回读验证通过：0x{EEP_SIG_PHYS:09X} = 0x{after:04X}", flush=True)
    return cur, after


def selftest() -> int:
    assert addr_to_index(EEP_SIG_PHYS) == EEP_SIG_INDEX
    assert index_to_addr(EEP_SIG_INDEX) == EEP_SIG_PHYS
    f1 = build_frame_76(EEP_SIG_INDEX, 0x0001)
    assert len(f1) == 16 and f1[0:4] == b"\x08\x00\xff\x76"
    assert struct.unpack_from("<II", f1, 4) == (EEP_SIG_INDEX, 1)
    assert f1[14] == checksum(f1) and f1[15] == 0

    class MockLink(Link):
        def __init__(self, mem: dict[int, int]):
            self.mem = dict(mem)
            self.queue: list[bytes] = []
            self.writes: list[tuple[int, int]] = []

        def ctrl(self, idx: int) -> None:
            pass

        def wr(self, data: bytes) -> int:
            op = data[3]
            idx = struct.unpack_from("<I", data, 4)[0]
            if op == 0x75:
                val = self.mem.get(idx, 0)
                rep = bytearray(16)
                rep[0:4] = b"\x08\x00\xff\x36"
                struct.pack_into("<H", rep, 4, val)
                rep[14] = checksum(rep)
                self.queue = [b"\x08", bytes(rep)]
            elif op == 0x76:
                val = struct.unpack_from("<I", data, 8)[0]
                self.mem[idx] = val & 0xFFFF
                self.writes.append((idx, val))
                rep = bytearray(16)
                rep[0:4] = b"\x08\x00\xff\x01"
                rep[14] = checksum(rep)
                self.queue = [b"\x08", bytes(rep)]
            return 0

        def rd(self, n: int, timeout: int) -> bytes:
            return self.queue.pop(0)[:n]

        def drain(self) -> None:
            pass

        def close(self) -> None:
            pass

    r_idx = addr_to_index(RTOS_SIG_INSN_PHYS)
    lo, hi = struct.unpack("<HH", RTOS_SIG_INSN_EXPECT)
    noop = lambda _t: None

    # 1) 正常 unlock -> check -> restore
    lnk = MockLink({EEP_SIG_INDEX: 0x0000, r_idx: lo, r_idx + 1: hi})
    assert run_session(lnk, delay=0, sleep=noop) == (0, 1)
    assert lnk.mem[EEP_SIG_INDEX] == 1 and len(lnk.writes) == 1
    assert run_session(lnk, check_only=True, delay=0, sleep=noop) == (1, 1)
    assert run_session(lnk, restore=True, delay=0, sleep=noop) == (1, 0)
    assert lnk.mem[EEP_SIG_INDEX] == 0 and len(lnk.writes) == 2

    # 2) 原值异常拦截（绝不发 0x76）
    bad_val = MockLink({EEP_SIG_INDEX: 0xBEEF, r_idx: lo, r_idx + 1: hi})
    try:
        run_session(bad_val, delay=0, sleep=noop)
        raise AssertionError("应拦截异常原值")
    except UnlockError:
        assert not bad_val.writes

    # 3) V3.7 代码位基线不符拦截（绝不发 0x76）
    bad_ver = MockLink({EEP_SIG_INDEX: 0x0000, r_idx: 0x1234, r_idx + 1: 0x5678})
    try:
        run_session(bad_ver, delay=0, sleep=noop)
        raise AssertionError("应拦截 V3.7 基线不符")
    except UnlockError:
        assert not bad_ver.writes

    state, devs = inspect_macos_usb()
    print(f"\n✅ selftest 全部通过 | 目标=0x{EEP_SIG_PHYS:09X} (index=0x{EEP_SIG_INDEX:08X})")
    print(f"   写 0x0001 帧 = {f1.hex(' ')}")
    print(f"   当前 USB 状态 = {state} {devs}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="S5M2 USB 服务模式检测与双基线预检 eep_fix + 0x1801A (0x4_0F88_801A) 跳签工具"
    )
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="仅检测 USB 与双基线（100%% 只读）")
    mode.add_argument("--restore", action="store_true", help="将 0x4_0F88_801A 恢复写回 0x0000")
    mode.add_argument("--selftest", action="store_true", help="离线全路径自检（不访问 USB）")
    ap.add_argument("--wait", action="store_true", help="轮询等待 04DA:2370 服务模式上线后再执行")
    ap.add_argument("--delay", type=float, default=0.002, help="事务节流间隔（秒，默认 0.002）")
    ap.add_argument("--skip-v37-check", action="store_true", help="跳过 0x4_1D1E_E8B4 只读基线核对")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    print("[1/3] 检测 USB 口状态...", flush=True)
    if args.wait:
        while True:
            state, devs = inspect_macos_usb()
            if state == "service":
                print(f"  ✅ 检测到服务模式设备：{', '.join(devs)}", flush=True)
                break
            if state == "normal":
                print(f"  ⏳ 当前为普通模式 {', '.join(devs)}，请拔线关机后按 [Playback]+[AF-ON]+开机 2 秒再插线...", flush=True)
            else:
                print("  ⏳ 等待 Panasonic 04DA:2370 服务模式接入...", flush=True)
            time.sleep(1.5)
    else:
        state, devs = inspect_macos_usb()
        if state == "service":
            print(f"  ✅ 检测到服务模式设备：{', '.join(devs)}", flush=True)
        elif state == "normal":
            print(f"  ❌ 当前 USB 为普通模式：{', '.join(devs)}（非服务模式 04DA:2370）")
            print("  👉 请先拔掉 USB 并关机 → 按住 [Playback] + [AF-ON] 开机约 2 秒松手 → 再插 USB。")
            return 2
        elif state == "none":
            print("  ❌ USB 口未检测到任何 Panasonic (04DA) 设备。")
            print("  👉 请关机按住 [Playback] + [AF-ON] 开机约 2 秒松手后插 USB（或加 --wait 等待）。")
            return 2
        else:
            print(f"  ℹ️  预检结果={state} {devs}，尝试直接打开 04DA:2370...", flush=True)

    print("[2/3] 打开 04DA:2370 严格服务模式会话...", flush=True)
    link = RealLink()
    try:
        link.drain()
        print("[3/3] 执行双基线预检与操作...", flush=True)
        _, after = run_session(
            link,
            check_only=args.check,
            restore=args.restore,
            skip_v37_check=args.skip_v37_check,
            delay=args.delay,
        )
        if not args.check:
            if not args.restore and after == 0x0001:
                print("\n🎉 跳签成功！请【不要关机】，直接拔掉 USB 线，进机身菜单：设置 → 固件版本 → 固件更新。")
            elif args.restore and after == 0x0000:
                print("\n✅ 已易失性恢复为 0x0000。")
        return 0
    except (StrictError, UnlockError) as exc:
        print(f"  ❌ {exc}", file=sys.stderr)
        return 4
    finally:
        link.close()


if __name__ == "__main__":
    raise SystemExit(main())
