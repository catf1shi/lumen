#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rampatch.py —— spec 驱动的 RAM-only 功能补丁工具（docs/100）
================================================================================

设计原则（与 tools/probes/detour_stage_b.py 同一套纪律）
------------------------------------------------
- **fail-closed**：锚点或原值任何一条不符，一个半字都不写，直接中止。
- **逐半字回读**：写完立刻读回比对；不符即停，不重试、不自动恢复。
- **可逆**：`restore` 用"当前值必须等于目标值"作为前置门，回写原值。
- **先离线**：`--selftest` 全绿、`--dry-run` 通过，才考虑上机。

后端
----
- `fake`：内存模型，供自测；不发任何 USB / TCP。
- `gdb` ：QEMU gdbstub，`qemu.PhyMemMode:1` 切物理模式。**模拟器验证用，
          写的是 guest 物理地址，与真机 `0x76` 落点等价。**
- `usb` ：真机服务模式，`0x76` 写 / `0x75` 读（复用 svc_strict + StrictWriter）。

spec 格式（JSON）
-----------------
    {
      "name": "example",
      "entries": [
        {"name": "cap_ret",
         "pa": "0x4_1CA36000",
         "orig": "0x4628",
         "want": "0x2000",
         "anchors": [{"pa": "0x4_1CA35FFC", "value": "0x460D"}]}
      ]
    }

用法
----
    python3 tools/probes/rampatch.py --selftest

    # 模拟器（QEMU 需带 -gdb tcp::1234）
    python3 tools/probes/rampatch.py --spec spec.json --backend gdb --port 1234 verify-anchors
    python3 tools/probes/rampatch.py --spec spec.json --backend gdb --port 1234 apply --dry-run
    python3 tools/probes/rampatch.py --spec spec.json --backend gdb --port 1234 apply
    python3 tools/probes/rampatch.py --spec spec.json --backend gdb --port 1234 restore

    # 真机（服务模式，仍需机主当场授权）
    python3 tools/probes/rampatch.py --spec spec.json --backend usb --i-understand apply
"""
from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
from pathlib import Path

DRAM_BASE = 0x4_00000000
DRAM_END = 0x5_00000000  # 36 位窗口上界的保守假设；实际可用范围以 docs/67 为准


class RampatchError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# spec
# --------------------------------------------------------------------------- #
def _num(v) -> int:
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        return int(v.replace("_", ""), 0)
    raise RampatchError(f"不是数字: {v!r}")


class Entry:
    def __init__(self, raw: dict):
        self.name = raw.get("name", "?")
        self.pa = _num(raw["pa"])
        self.orig = _num(raw["orig"]) & 0xFFFF
        self.want = _num(raw["want"]) & 0xFFFF
        self.anchors = [(_num(a["pa"]), _num(a["value"]) & 0xFFFF)
                        for a in raw.get("anchors", [])]
        if self.pa % 2:
            raise RampatchError(f"{self.name}: 地址未按半字对齐: {self.pa:#x}")
        if not DRAM_BASE <= self.pa < DRAM_END:
            raise RampatchError(f"{self.name}: 地址不在 DRAM 窗口: {self.pa:#x}")
        if self.orig == self.want:
            raise RampatchError(f"{self.name}: orig == want，无意义")

    def index(self) -> int:
        """0x76 的索引：PA = 0x4_00000000 + 2×index。"""
        return (self.pa - DRAM_BASE) // 2

    def __repr__(self) -> str:
        return f"<{self.name} {self.pa:#x}: {self.orig:#06x}->{self.want:#06x}>"


class Spec:
    def __init__(self, raw: dict):
        self.name = raw.get("name", "unnamed")
        self.entries = [Entry(e) for e in raw.get("entries", [])]
        if not self.entries:
            raise RampatchError("spec 里没有 entries")
        seen = set()
        for e in self.entries:
            if e.pa in seen:
                raise RampatchError(f"重复地址: {e.pa:#x}")
            seen.add(e.pa)

    @classmethod
    def load(cls, path: Path) -> "Spec":
        return cls(json.loads(Path(path).read_text()))


# --------------------------------------------------------------------------- #
# 后端
# --------------------------------------------------------------------------- #
class Backend:
    def read_half(self, pa: int) -> int: raise NotImplementedError
    def write_half(self, pa: int, value: int) -> None: raise NotImplementedError
    def close(self) -> None: pass


class FakeBackend(Backend):
    """内存模型；可注入故障，供自测。"""

    def __init__(self, mem: dict[int, int] | None = None):
        self.mem = dict(mem or {})
        self.writes: list[tuple[int, int]] = []
        self.fail_write_at: int | None = None
        self.fail_read_at: int | None = None

    def read_half(self, pa: int) -> int:
        if self.fail_read_at is not None and pa == self.fail_read_at:
            raise RampatchError("注入的读故障")
        return self.mem.get(pa, 0)

    def write_half(self, pa: int, value: int) -> None:
        if self.fail_write_at is not None and pa == self.fail_write_at:
            raise RampatchError("注入的写故障")
        self.mem[pa] = value & 0xFFFF
        self.writes.append((pa, value & 0xFFFF))


class GdbBackend(Backend):
    """QEMU gdbstub，物理内存模式。用于模拟器验证。"""

    def __init__(self, port: int = 1234, host: str = "127.0.0.1", timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        # QEMU 的 gdbstub 在连接时不发问候，直接等客户端发包；首个包的 '+' 回执
        # 由 _cmd 里的 _ack() 读取。
        if self._cmd("Qqemu.PhyMemMode:1") != "OK":
            raise RampatchError("gdbstub 不支持 qemu.PhyMemMode（需要 QEMU 物理内存模式）")

    # --- RSP 基础 ---
    def _ack(self) -> None:
        c = self._recv(1)
        if c != b"+":
            raise RampatchError(f"gdbstub 未确认连接: {c!r}")

    def _recv(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise RampatchError("gdbstub 连接中断")
            out += chunk
        return out

    def _cmd(self, payload: str) -> str:
        data = payload.encode()
        cs = sum(data) & 0xFF
        self.sock.sendall(b"$" + data + b"#" + f"{cs:02x}".encode())
        self._ack()
        start = self._recv(1)
        while start not in (b"$", b"-"):
            start = self._recv(1)
        body = b""
        while True:
            c = self._recv(1)
            if c == b"#":
                break
            body += c
        self._recv(2)  # 校验和
        self.sock.sendall(b"+")
        return body.decode(errors="replace")

    # --- 半字 ---
    def read_half(self, pa: int) -> int:
        reply = self._cmd(f"m{pa:x},2")
        if not reply or reply.startswith("E"):
            raise RampatchError(f"读失败 PA={pa:#x}: {reply!r}")
        raw = bytes.fromhex(reply)
        if len(raw) != 2:
            raise RampatchError(f"读长度异常 PA={pa:#x}: {raw!r}")
        return struct.unpack("<H", raw)[0]

    def write_half(self, pa: int, value: int) -> None:
        reply = self._cmd(f"M{pa:x},2:{struct.pack('<H', value & 0xFFFF).hex()}")
        if reply != "OK":
            raise RampatchError(f"写失败 PA={pa:#x}: {reply!r}")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class UsbBackend(Backend):
    """真机服务模式：0x76 写 / 0x75 读。延迟导入，避免离线环境依赖。"""

    def __init__(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from svc_strict import RealLink, StrictReader  # noqa: WPS433
        from detour_stage_b import StrictWriter  # noqa: WPS433

        self.link = RealLink()
        self.reader = StrictReader(self.link)
        self.writer = StrictWriter(self.link)

    def _index(self, pa: int) -> int:
        if pa % 2:
            raise RampatchError(f"地址未按半字对齐: {pa:#x}")
        if not DRAM_BASE <= pa < DRAM_END:
            raise RampatchError(f"地址不在 DRAM 窗口: {pa:#x}")
        return (pa - DRAM_BASE) // 2

    def read_half(self, pa: int) -> int:
        return self.reader.read_half(self._index(pa))

    def write_half(self, pa: int, value: int) -> None:
        self.writer.write_half(self._index(pa), value & 0xFFFF)

    def close(self) -> None:
        try:
            self.link.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# 核心流程
# --------------------------------------------------------------------------- #
def verify_anchors(spec: Spec, be: Backend, expect_orig: bool = True) -> None:
    """只读检查：所有锚点 + 所有原值。任何不符立即抛错，不做任何写入。"""
    problems = []
    for e in spec.entries:
        for pa, want in e.anchors:
            got = be.read_half(pa)
            if got != want:
                problems.append(f"{e.name}: 锚点 {pa:#x} 期望 {want:#06x}，实际 {got:#06x}")
        if expect_orig:
            got = be.read_half(e.pa)
            if got != e.orig:
                problems.append(f"{e.name}: 原值 {e.pa:#x} 期望 {e.orig:#06x}，实际 {got:#06x}")
    if problems:
        raise RampatchError("前置校验失败，未写入任何字节：\n  " + "\n  ".join(problems))


def apply(spec: Spec, be: Backend, dry_run: bool = False) -> None:
    verify_anchors(spec, be, expect_orig=True)
    if dry_run:
        print(f"[dry-run] {len(spec.entries)} 个半字通过锚点/原值校验，未写入")
        return
    for e in spec.entries:
        be.write_half(e.pa, e.want)
        got = be.read_half(e.pa)
        if got != e.want:
            raise RampatchError(
                f"{e.name}: 回读不符 {e.pa:#x} 期望 {e.want:#06x} 实际 {got:#06x}；"
                "已停止，不重试")
        print(f"  {e.name:28s} {e.pa:#x}  {e.orig:#06x} -> {e.want:#06x}  ✓")


def restore(spec: Spec, be: Backend, dry_run: bool = False) -> None:
    problems = []
    for e in spec.entries:
        got = be.read_half(e.pa)
        if got != e.want:
            problems.append(f"{e.name}: {e.pa:#x} 当前 {got:#06x}，不是补丁值 {e.want:#06x}")
    if problems:
        raise RampatchError("restore 前置失败，未写入任何字节：\n  " + "\n  ".join(problems))
    if dry_run:
        print(f"[dry-run] {len(spec.entries)} 个半字处于补丁态，未还原")
        return
    for e in spec.entries:
        be.write_half(e.pa, e.orig)
        got = be.read_half(e.pa)
        if got != e.orig:
            raise RampatchError(f"{e.name}: 还原回读不符 {e.pa:#x} {got:#06x}；已停止")
        print(f"  {e.name:28s} {e.pa:#x}  {e.want:#06x} -> {e.orig:#06x}  ✓")


# --------------------------------------------------------------------------- #
# 自测
# --------------------------------------------------------------------------- #
def _selftest() -> int:
    ok = 0
    fail = 0

    def case(name, fn):
        nonlocal ok, fail
        try:
            fn()
            print(f"PASS  {name}")
            ok += 1
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  {name}: {exc}")
            fail += 1

    def make_spec():
        return Spec({"name": "t", "entries": [
            {"name": "a", "pa": "0x4_10000000", "orig": "0x0000", "want": "0xBEEF",
             "anchors": [{"pa": "0x4_0FFFFFFE", "value": "0x1234"}]},
            {"name": "b", "pa": "0x4_10000010", "orig": "0x5555", "want": "0x2000",
             "anchors": []},
        ]})

    def mem():
        return {0x4_0FFFFFFE: 0x1234, 0x4_10000000: 0x0000, 0x4_10000010: 0x5555}

    def t_apply():
        spec, be = make_spec(), FakeBackend(mem())
        apply(spec, be)
        assert be.mem[0x4_10000000] == 0xBEEF and be.mem[0x4_10000010] == 0x2000
        assert len(be.writes) == 2

    def t_dry_run_no_writes():
        spec, be = make_spec(), FakeBackend(mem())
        apply(spec, be, dry_run=True)
        assert be.writes == []

    def t_anchor_mismatch_writes_nothing():
        spec, be = make_spec(), FakeBackend({**mem(), 0x4_0FFFFFFE: 0x9999})
        try:
            apply(spec, be)
        except RampatchError as exc:
            assert "锚点" in str(exc)
        else:
            raise AssertionError("应当失败")
        assert be.writes == [], "锚点不符时不得有任何写入"

    def t_orig_mismatch_writes_nothing():
        spec, be = make_spec(), FakeBackend({**mem(), 0x4_10000010: 0x1111})
        try:
            apply(spec, be)
        except RampatchError as exc:
            assert "原值" in str(exc)
        else:
            raise AssertionError("应当失败")
        assert be.writes == []

    def t_readback_mismatch_stops():
        spec, be = make_spec(), FakeBackend(mem())
        original_write = be.write_half

        def lying_write(pa, value):
            original_write(pa, value ^ 0xFFFF)  # 写进去但内容不对

        be.write_half = lying_write
        try:
            apply(spec, be)
        except RampatchError as exc:
            assert "回读不符" in str(exc)
        else:
            raise AssertionError("应当失败")

    def t_restore():
        spec, be = make_spec(), FakeBackend(mem())
        apply(spec, be)
        restore(spec, be)
        assert be.mem[0x4_10000000] == 0x0000 and be.mem[0x4_10000010] == 0x5555

    def t_restore_guard():
        spec, be = make_spec(), FakeBackend(mem())
        try:
            restore(spec, be)  # 尚未打补丁
        except RampatchError as exc:
            assert "不是补丁值" in str(exc)
        else:
            raise AssertionError("应当失败")
        assert be.writes == []

    def t_bad_alignment():
        try:
            Entry({"name": "x", "pa": "0x4_10000001", "orig": "0", "want": "1"})
        except RampatchError as exc:
            assert "对齐" in str(exc)
        else:
            raise AssertionError("应当失败")

    def t_out_of_window():
        try:
            Entry({"name": "x", "pa": "0x1_0F88801A", "orig": "0", "want": "1"})
        except RampatchError as exc:
            assert "DRAM" in str(exc)
        else:
            raise AssertionError("应当失败")

    def t_index_mapping():
        e = Entry({"name": "x", "pa": "0x4_1CA36000", "orig": "0", "want": "1"})
        assert e.pa == DRAM_BASE + 2 * e.index()

    def t_duplicate():
        try:
            Spec({"name": "d", "entries": [
                {"name": "a", "pa": "0x4_10000000", "orig": "0", "want": "1"},
                {"name": "b", "pa": "0x4_10000000", "orig": "0", "want": "1"},
            ]})
        except RampatchError as exc:
            assert "重复" in str(exc)
        else:
            raise AssertionError("应当失败")

    for name, fn in [
        ("apply 正常路径", t_apply),
        ("dry-run 不写", t_dry_run_no_writes),
        ("锚点不符 → 零写入", t_anchor_mismatch_writes_nothing),
        ("原值不符 → 零写入", t_orig_mismatch_writes_nothing),
        ("回读不符 → 停止", t_readback_mismatch_stops),
        ("restore 正常路径", t_restore),
        ("restore 前置门", t_restore_guard),
        ("地址未对齐拒绝", t_bad_alignment),
        ("越界地址拒绝", t_out_of_window),
        ("PA↔index 映射", t_index_mapping),
        ("重复地址拒绝", t_duplicate),
    ]:
        case(name, fn)

    print(f"\n{ok} passed, {fail} failed")
    return 0 if fail == 0 else 1


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RAM-only 补丁工具（docs/100）")
    ap.add_argument("--selftest", action="store_true", help="跑离线自测，不连任何设备")
    ap.add_argument("--spec", type=Path, help="补丁 spec JSON")
    ap.add_argument("--backend", choices=("fake", "gdb", "usb"), default="fake")
    ap.add_argument("--port", type=int, default=1234, help="gdbstub 端口（--backend gdb）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--i-understand", action="store_true",
                    help="真机写入必须显式确认；这不是机主授权")
    ap.add_argument("cmd", nargs="?", choices=("apply", "restore", "verify-anchors"))
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()

    if not args.spec or not args.cmd:
        ap.error("需要 --spec 与子命令")

    spec = Spec.load(args.spec)
    print(f"spec: {spec.name}  entries={len(spec.entries)}  backend={args.backend}")
    for e in spec.entries:
        print(f"  {e}")

    if args.backend == "usb" and args.cmd in ("apply", "restore") and not args.i_understand:
        print("拒绝：真机写入需要 --i-understand；且仍需机主当场授权。", file=sys.stderr)
        return 2

    be: Backend
    if args.backend == "fake":
        be = FakeBackend()
    elif args.backend == "gdb":
        be = GdbBackend(port=args.port)
    else:
        be = UsbBackend()

    try:
        if args.cmd == "verify-anchors":
            verify_anchors(spec, be, expect_orig=True)
            print("锚点与原值全部符合")
        elif args.cmd == "apply":
            apply(spec, be, dry_run=args.dry_run)
        else:
            restore(spec, be, dry_run=args.dry_run)
    except RampatchError as exc:
        print(f"\n中止：{exc}", file=sys.stderr)
        return 2
    finally:
        be.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
