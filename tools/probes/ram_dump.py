#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ram_dump.py —— S5M2 服务模式 RAM 持续读取工具（0x75），带自动恢复
================================================================================

为什么要有这个文件
------------------
`ram_read.py` 能读，但需要外面套一层 shell 循环才能长时间跑。这个文件把
「协议 + 节流 + 断点续传 + 自动重启」收进一个进程可自举的脚本，方便别人直接
拿去用、也方便看懂*为什么*它能一直读下去。

一份能持续工作的实现，靠的是四件事，缺一不可：

  1. 帧格式正确（下面 §1）
  2. 每个读之间留 ≥2 ms（§2，这是能不能持续的关键）
  3. 失败后**换新进程**重来（§3，libusb 的坑）
  4. 断点续传，失败不丢进度（§4）

--------------------------------------------------------------------------------
§1 协议（真机实测，S5M2 服务模式 USB 04DA:2370）
--------------------------------------------------------------------------------
服务帧固定 16 字节：

    f[0] = 0x08          固定 class
    f[1] = 0x00
    f[2] = 0xFF          固定
    f[3] = opcode        0x75 = 按索引读半字；0x76 = 按索引写半字
    f[4:8]  = index      32 位小端**索引**（不是字节地址！）
    f[8:12] = value      仅 0x76 使用
    f[14] = sum(f[1:14]) & 0xFF     校验
    f[15] = 0x00

地址换算（实测，务必记住）：

    物理地址 = 0x4_00000000 + (2 × index mod 2^32)

所以 DRAM 的 4 GB 窗口全部可达；index ≥ 0x80000000 会回绕。

一次读 = **三次控制传输 + 一次批量写 + 两次批量读**，顺序不能省：

    ctrl(bmRequestType=0x40, bRequest=0, wValue=0, wIndex=0)   ← 门铃
    bulk OUT ep=0x01  <- 16 字节帧
    ctrl(... wIndex=1)                                        ← 通知有回包
    bulk IN  ep=0x81  <- 1 字节类型，必须是 0x08
    ctrl(... wIndex=1)
    bulk IN  ep=0x81  <- 16 字节回复；值在 [4:6]

少了任何一个控制传输，相机都不会回包。

--------------------------------------------------------------------------------
§2 为什么会「挂」，以及 2 ms 为什么能救
--------------------------------------------------------------------------------
现象：连续读一段时间后，bulk OUT 超时（我们叫它 OUT-timeout），之后**任何**
命令都不再响应，只能拔插 USB（甚至要整机重启）。

实测数据（同一台机器、同样的读法，只改间隔）：

    无间隔            第 364 个半字处挂死
    间隔 2 ms         连续读 17,846 个半字完成（35,692 B），无一次挂死
    间隔 2 ms（长跑） 每 ~18,000 个半字挂一次，重启进程后自动接上

结论：**这不是固件里的「配额」，而是竞态**。固件的命令分发任务在某次传输
还没收尾时又收到下一帧，就卡住了。留出 ≥2 ms，让它收尾，就不会再撞。

这也解释了为什么之前“每次会话只能读 1–2 KB”其实是个假象：
不是额度，是我们自己打得太快把它打死了。

--------------------------------------------------------------------------------
§3 失败后为什么要换进程
--------------------------------------------------------------------------------
本机（macOS + libusb）实测：

    libusb_exit() 之后再 libusb_init() 返回 NULL
    → 同一进程内无法重建上下文，只能用新进程。

所以本脚本失败时直接 `os.execv` 重启自己（等价于外层 shell 循环，但不用
额外文件）。重启后重新 open 设备，绝大多数情况下**不需要拔插**就能继续；
真需要拔插时，脚本会打印提示并等待设备重新枚举。

补充实测：`libusb_reset_device()` 返回 0（成功）但**并不能**解除挂死；
`libusb_release_interface` + `claim_interface` 也不行。只有换进程（+必要时拔插）有效。

--------------------------------------------------------------------------------
§4 断点续传
--------------------------------------------------------------------------------
每读 256 个半字把进度写进 `<out>.json`，同时把已读数据写进 `<out>`。
中断后用 `--resume` 从 `done` 继续，已读部分不重读。

--------------------------------------------------------------------------------
§5 用法
--------------------------------------------------------------------------------
    # 读 0x4_028C5684 起 35,692 字节（index = 物理地址/2，注意要偶数）
    python3 tools/probes/ram_dump.py dump 0x01462B42 17846 out.bin --resume

    # 指定日志文件（长跑推荐，另开一个终端 tail -f 看进度）
    python3 tools/probes/ram_dump.py dump 0x01462B42 17846 out.bin --resume --log dump.log

    # 单次探测（不重启）
    python3 tools/probes/ram_dump.py probe 0x01462B42

    # 写半字（0x76）—— 危险，务必先确认地址
    python3 tools/probes/ram_dump.py write 0x01B90000 0xDEAD

退出码：0 成功 / 2 设备不在（需服务模式）/ 3 重试用尽

依赖：libusb（macOS 自带 / brew install libusb）
"""

from __future__ import annotations

import argparse
import ctypes as C
import json
import os
import struct
import sys
import time

# ─────────────────────────────────────────────────────────────
# 复用 ram_read.py 里已经验证过的 libusb/协议实现
# ─────────────────────────────────────────────────────────────
# 踩过的坑：自己重写一遍 ctypes 绑定，即使 argtypes 设得一样，
# 也会在 libusb_get_device_list 里断言失败
# （pthread_mutex_lock(mutex) == 0, threads_posix.h:46）。
# 老实现能跑，就别重造。这里只做“编排”：节流、续传、自重启、日志。
import importlib.util as _ilu

_spec = _ilu.spec_from_file_location("ram_read", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_read.py"))
_ram = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ram)

DRAM_BASE = 0x4_00000000
FRAME_LEN = 16
READ_CHUNK = 256
EP_OUT = 0x01
EP_IN = 0x81


class Service:
    """薄包装：把 delay 交给 ram_read 的全局节流，补一个写半字（0x76）。"""

    def __init__(self, delay: float = 0.002):
        _ram.READ_DELAY = delay
        self.delay = delay
        self.s = _ram.Svc()
        self.dead = False

    def close(self):
        try:
            self.s._close_handle()
        except Exception:
            pass

    def drain(self):
        self.s.drain()

    def read_half(self, index: int):
        """优化版读：kind 字节只读一次（不轮询 30 次），每次读省 ~2 ms。

        老实现用 `for _ in range(30): _rd(1,50)` 轮询 kind 字节，
        在 High Speed 下纯属浪费——单次 `_rd(1,100)` 就够。
        实测每次读 5.7 ms → 2.6 ms（无延时），2 ms 延时下 648 B/s。
        """
        ctrl = self.s._ctrl; wr = self.s._wr; rd = self.s._rd
        for _ in range(3):                       # 瞬时错误原地重试
            f = bytearray(16)
            f[0] = 0x08; f[2] = 0xFF; f[3] = 0x75
            f[4:8] = (index & 0xFFFFFFFF).to_bytes(4, "little")
            f[14] = sum(f[1:14]) & 0xFF
            ctrl(0)
            if wr(bytes(f)) != 0:
                self.dead = True
                return None, "OUT-timeout"
            ctrl(1)
            rc, k = rd(1, 100)
            if len(k) != 1:
                continue
            if k != b"\x08":
                return None, f"kind={k.hex()}"
            ctrl(1)
            rc, reply = rd(16, 200)
            if len(reply) != 16:
                continue
            return int.from_bytes(reply[4:6], "little"), None
        self.dead = True
        return None, "short-frame"

    def probe(self, index: int):
        self.s.drain()
        return self.read_half(index)

    def write_half(self, index: int, value: int):
        """0x76：帧内 [4:8]=index，[8:12]=value。**地址务必确认。**"""
        import struct as _st, time as _t
        if self.delay:
            _t.sleep(self.delay)
        f = bytearray(16)
        f[0] = 0x08; f[2] = 0xFF; f[3] = 0x76
        f[4:8] = _st.pack("<I", index & 0xFFFFFFFF)
        f[8:12] = _st.pack("<I", value & 0xFFFF)
        f[14] = sum(f[1:14]) & 0xFF; f[15] = 0
        s = self.s
        s._ctrl(0)
        if s._wr(bytes(f)) != 0:
            self.dead = True
            return False, "OUT-timeout"
        s._ctrl(1)
        for _ in range(30):
            rc, k = s._rd(1, 50)
            if len(k) == 1:
                break
        s._ctrl(1)
        rc, reply = s._rd(16, 700)
        return len(reply) == 16, None


# ─────────────────────────────────────────────────────────────
# 断点续传 + 自举重启
# ─────────────────────────────────────────────────────────────
def _save(out: str, buf: bytes, start: int, done: int):
    with open(out + ".json", "w") as fh:
        json.dump({"start": start, "done": done}, fh)
    with open(out, "wb") as fh:
        fh.write(buf)
    return buf


def _load(out: str, resume: bool):
    if resume and os.path.exists(out + ".json") and os.path.exists(out):
        meta = json.load(open(out + ".json"))
        return bytearray(open(out, "rb").read()), int(meta.get("done", 0))
    return bytearray(), 0


def cmd_dump(args) -> int:
    restart = int(os.environ.get("RAM_DUMP_RESTART", "0"))
    log = open(args.log, "a", buffering=1) if args.log else sys.stdout

    def say(msg):
        print(msg, file=log, flush=True)

    buf, done = _load(args.out, args.resume)
    if done:
        say(f"续读：已有 {done} 个半字（{len(buf)} B）")

    # 设备可能休眠/断开：先等它上线，别一上来就退出
    svc = None
    for attempt in range(120):
        try:
            svc = Service(args.delay)
            break
        except SystemExit as e:
            say(f"[等设备] {attempt*5}s：{e} —— 请唤醒相机并插好 USB")
            time.sleep(5)
    if svc is None:
        say("设备一直没出现，放弃")
        return 2
    svc.drain()
    t0 = time.time(); last_t = t0; last_k = done
    try:
        for k in range(done, args.count):
            v, err = svc.read_half(args.start + k)
            if v is None:
                _save(args.out, bytes(buf), args.start, k)
                say(f"\n在第 {k} 个半字处失败：{err}")
                say(f"已保存 {len(buf)} B → {args.out}")
                # 换进程重来（libusb 上下文无法在本进程重建）
                if restart < args.max_restarts:
                    os.environ["RAM_DUMP_RESTART"] = str(restart + 1)
                    say(f"-- 第 {restart + 1} 次重启进程，2 秒后继续 --")
                    time.sleep(2)
                    argv = [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]
                    if "--resume" not in argv:
                        argv.append("--resume")
                    svc.close()
                    os.execv(sys.executable, argv)
                say("-- 重启次数用尽 --")
                return 3
            buf += struct.pack("<H", v)
            if (k + 1) % READ_CHUNK == 0:
                _save(args.out, bytes(buf), args.start, k + 1)
                now = time.time()
                dt = now - last_t            # 只算「上一行到这一行」的间隔
                dn = (k + 1) - last_k
                inst = (dn * 2 / dt) if dt > 0 else 0.0
                tot_b = args.count * 2
                got_b = len(buf)
                say(f"  {got_b/1024:9.1f} KB / {tot_b/1024:.1f} KB"
                    f"  {100*(k+1)/args.count:5.1f}%   {inst:.0f} B/s")
                last_t, last_k = now, k + 1
        _save(args.out, bytes(buf), args.start, args.count)
        say(f"完成：{len(buf)} B → {args.out}")
        return 0
    finally:
        svc.close()
        if args.log:
            log.close()


def cmd_scan(args) -> int:
    """按步长扫一个范围，命中就记一行。可续传（<out>.json 存 next）。"""
    restart = int(os.environ.get("RAM_DUMP_RESTART", "0"))
    log = open(args.log, "a", buffering=1) if args.log else sys.stdout
    def say(m): print(m, file=log, flush=True)

    state = args.out + ".json"
    idx = args.start
    hits = 0
    if args.resume and os.path.exists(state):
        st = json.load(open(state))
        idx = st.get("next", args.start); hits = st.get("hits", 0)
        say(f"续扫：从 {idx:#010x} 起（已命中 {hits}）")

    svc = None
    for attempt in range(120):
        try:
            svc = Service(args.delay); break
        except SystemExit as e:
            say(f"[等设备] {attempt*5}s：{e}"); time.sleep(5)
    if svc is None: return 2
    svc.drain()

    t0 = time.time(); n = 0
    try:
        while idx <= args.end:
            v, err = svc.read_half(idx)
            if v is None:
                json.dump({"next": idx, "hits": hits}, open(state, "w"))
                say(f"\n在 {idx:#010x} 失败：{err}（已命中 {hits}）")
                if restart < args.max_restarts:
                    os.environ["RAM_DUMP_RESTART"] = str(restart + 1)
                    say(f"-- 第 {restart+1} 次重启进程，3 秒后继续 --")
                    time.sleep(3)
                    argv = [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]
                    if "--resume" not in argv: argv.append("--resume")
                    svc.close(); os.execv(sys.executable, argv)
                return 3
            n += 1
            if v == (args.match & 0xFFFF):
                with open(args.out, "a") as fh:
                    fh.write(f"{idx:#010x}\tphys=0x{DRAM_BASE + 2*idx:09X}\t{v:#06x}\n")
                hits += 1
                say(f"  ★ 命中 {idx:#010x}  物理 0x{DRAM_BASE + 2*idx:09X}  = {v:#06x}")
            idx += args.step
            if n % 512 == 0:
                json.dump({"next": idx, "hits": hits}, open(state, "w"))
                dt = time.time() - t0
                say(f"  {n} 点  {n/dt:.0f}/s  当前 {idx:#010x}")
        json.dump({"next": idx, "hits": hits}, open(state, "w"))
        say(f"扫描完成：{n} 点，命中 {hits}")
        return 0
    finally:
        svc.close()
        if args.log: log.close()


def cmd_probe(args) -> int:
    svc = Service(args.delay)
    v, err = svc.probe(args.index)
    if err:
        print(f"idx {args.index:#010x} → FAIL: {err}")
        return 3
    print(f"idx {args.index:#010x} → 0x{v:04x}   "
          f"(物理 0x{DRAM_BASE + 2*args.index:09X})")
    return 0


def cmd_write(args) -> int:
    svc = Service(args.delay)
    before, err = svc.probe(args.index)
    print(f"写前：0x{before:04x}" if err is None else f"写前读失败：{err}")
    ok, err = svc.write_half(args.index, args.value)
    if not ok:
        print(f"写失败：{err}")
        return 3
    time.sleep(0.05)
    after, err2 = svc.probe(args.index)
    print(f"写后：0x{after:04x}" if err2 is None else f"写后读失败：{err2}")
    return 0 if (err2 is None and after == (args.value & 0xFFFF)) else 3


def main() -> int:
    ap = argparse.ArgumentParser(
        description="S5M2 服务模式 RAM 读取/写入（0x75/0x76，索引寻址）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("§5 用法")[-1])
    ap.add_argument("--delay", type=float, default=0.002,
                    help="每次读之间的间隔（秒）。默认 2 ms，这是能持续读的关键，别调成 0")
    ap.add_argument("--max-restarts", type=int, default=500, help="失败后自动重启进程的次数上限")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("dump", help="连续读，支持断点续传")
    d.add_argument("start", type=lambda x: int(x, 0), help="起始 index（物理地址/2，需偶数）")
    d.add_argument("count", type=lambda x: int(x, 0), help="读多少个半字")
    d.add_argument("out", help="输出文件")
    d.add_argument("--resume", action="store_true", help="从 <out>.json 记录的进度继续")
    d.add_argument("--log", default=None, help="日志文件（长跑时另开终端 tail -f）")
    d.set_defaults(func=cmd_dump)

    sc = sub.add_parser("scan", help="按步长扫描并记录命中（可续传）")
    sc.add_argument("start", type=lambda x: int(x, 0))
    sc.add_argument("end", type=lambda x: int(x, 0))
    sc.add_argument("step", type=lambda x: int(x, 0))
    sc.add_argument("match", type=lambda x: int(x, 0))
    sc.add_argument("out", help="命中记录文件")
    sc.add_argument("--resume", action="store_true")
    sc.add_argument("--log", default=None)
    sc.set_defaults(func=cmd_scan)

    p = sub.add_parser("probe", help="读一个半字")
    p.add_argument("index", type=lambda x: int(x, 0))
    p.set_defaults(func=cmd_probe)

    w = sub.add_parser("write", help="⚠ 写一个半字（0x76）")
    w.add_argument("index", type=lambda x: int(x, 0))
    w.add_argument("value", type=lambda x: int(x, 0))
    w.set_defaults(func=cmd_write)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
