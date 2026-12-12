#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S5M2 内核 dump —— 移植 S5IIX 的 stage 2c stager（已验证方案）

来源
----
`lumix-s5iix-research-main/analysis/key-recovery/s5iix-27-stage1-port-20261124/`
  payloads/stage2c_dram_stager_27.S   376 字节 stager（逐指令手写编码）
  s5iix_stage2c_27.py                 驱动（含严格地址白名单）

原理（他们验证过的）
------------------
EL3 stub 把 DRAM 搬进 **RTOS 的 256 KB Normal 窗口 0x0FBC0000** —— 这是个
**32 位地址**，所以 0x5C（537 KB/s）能直接读！完全不需要碰片上 SRAM。

    邮箱 MB2 = 0x08400740
      +0x00 u64 src        DRAM 源地址
      +0x08 u16 total      64 KB 块数 1..4
      +0x0A u16 req        请求号（主机最后写）
      +0x0C u16 done       = req 表示完成
      +0x0E u16 n          完成时的计数器值
      +0x10 u16 op         1 = 搬运，2 = 清零
      +0x12 u16 cur        stub 内部
      +0x14 u16 progress   stub 内部
      +0x16 u16 status     0 = ok，0x0BAD = 拒绝
      +0x18 u64 src_done   完成时的 src

    窗口 0x0FBC0000 + k*64KB，k = 0..3
    stub 0x0820C680（376 B），BL 0x0820CC2C 半字 0xFC64 ↔ 0xFE95
    计数器 0x084024D0

安全约束（照抄他们的白名单）
--------------------------
    0x9C 写只允许：stub 范围、BL 半字、MB2 的 src/total/op/req
    0x9B 读只允许：BL、stub 范围、计数器、MB2（32 B）、256 KB 窗口
    0x5C 读只允许：256 KB 窗口

用法
----
    python3 tools/probes/dump_kernel_stage2c.py --probe    # 只搬 64 KB，验证通路
    python3 tools/probes/dump_kernel_stage2c.py --full     # 22 轮搬完 5.6 MB
    python3 tools/probes/dump_kernel_stage2c.py --validate-only
"""
from __future__ import annotations

import argparse
import gzip
import io
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ram_read as R  # noqa: E402

# ---- 从 S5IIX 源码逐字节照抄的 stager --------------------------------
STUB_BASE = 0x0820C680
STUB_LEN = 376
STUB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "stager_s5iix.bin")

BL_ADDR = 0x0820CC2C
BL_HALF_OFF = 0xFC64          # 原厂 bl 0x0820BDBC
BL_HALF_STUB = 0xFE95         # bl 0x0820C680

MB2 = 0x08400740
COUNTER = 0x084024D0
STAGE = 0x0FBC0000
CHUNK = 0x10000               # 64 KB
WINDOW = 4 * CHUNK            # 256 KB

KERNEL_ADDR = 0x4_00200000
KERNEL_LEN = 5_625_856

STATUS_OK = 0x0000
STATUS_BAD = 0x0BAD


# ---- 白名单 ------------------------------------------------------------
def read_allowed(a):
    return (a in (BL_ADDR,) or STUB_BASE <= a < STUB_BASE + STUB_LEN
            or a == COUNTER or MB2 <= a < MB2 + 0x20
            or STAGE <= a < STAGE + WINDOW)


def write_allowed(a, what):
    if STUB_BASE <= a < STUB_BASE + STUB_LEN:
        return "stub"
    if a == BL_ADDR:
        return "bl"
    if what in ("src", "total", "op", "req"):
        return "mb2"
    raise SystemExit(f"拒绝写入 0x{a:08X}（{what}）—— 不在白名单内")


# ---- 服务封装（0x9B / 0x9C 半字，0x5C 块读）--------------------------
class Svc:
    def __init__(self, delay=0.002):
        # ram_dump.py 的实测结论：每次读之间必须 ≥2 ms，调成 0 会打死 dispatcher
        R.READ_DELAY = delay
        self.s = R.Svc()
        self.s.drain()

    def close(self):
        try:
            self.s._close_handle()
        except Exception:
            pass

    @staticmethod
    def _ck(f):
        f[14] = sum(f[1:14]) & 0xFF
        f[15] = 0
        return bytes(f)

    def _xfer(self, frame, want, tmo=250):
        """0x9B/0x9C 的回复是微秒级，用短超时；失败就快速放弃并重试。
        只有 0x5C 才用 read1k() 里的 4 秒超时。"""
        time.sleep(0.002)      # 节流：连续 USB 事务之间必须留间隔
        self.s._ctrl(0)
        if self.s._wr(frame) != 0:
            return None
        self.s._ctrl(1)
        got = b""
        for _ in range(3):
            rc, k = self.s._rd(1, tmo)
            if len(k) == 1:
                got = k
                break
        if got != b"\x08":
            return None
        self.s._ctrl(1)
        rx = self.s._rd(want, tmo)[1]
        return rx if len(rx) == want else None

    def read16(self, a):
        if not read_allowed(a):
            raise SystemExit(f"拒绝读取 0x{a:08X} —— 不在白名单内")
        f = bytearray(16)
        f[0], f[2], f[3] = 8, 0xFF, 0x9B
        struct.pack_into("<I", f, 4, a)
        rx = self._xfer(self._ck(f), 16)
        if rx is None or rx[3] != 0x36:
            return None
        return struct.unpack_from("<H", rx, 4)[0]

    def write16(self, a, v, what="unknown", retries=10):
        """0x9C 偶发失败（本机实测），必须重试。"""
        write_allowed(a, what)
        for k in range(retries):
            f = bytearray(16)
            f[0], f[2], f[3] = 8, 0xFF, 0x9C
            struct.pack_into("<I", f, 4, a)
            f[8], f[9] = v & 0xFF, (v >> 8) & 0xFF
            rx = self._xfer(self._ck(f), 16)
            if rx is not None and rx[3] == 0x01 and rx[4] == 0x00:
                return True
            time.sleep(0.008)
        return False

    def read32(self, a):
        lo = self.read16(a)
        hi = self.read16(a + 2)
        return None if lo is None or hi is None else lo | (hi << 16)

    def read1k(self, a, retries=8):
        """1 KiB 块读。帧与超时完全照抄 S5IIX 的 s5iix_dump5c.py
        （实测 480 KB/s）。关键：类型字节和回复都要 4 秒超时。"""
        if not (STAGE <= a < STAGE + WINDOW):
            raise SystemExit(f"拒绝 0x5C 读取 0x{a:08X}")
        for k in range(retries):
            b = self._read1k_once(a)
            if b is not None:
                return b
            time.sleep(0.02 * (k + 1))
        return None

    def _read1k_once(self, a):
        f = bytearray(1030)
        f[0], f[2], f[3] = 0x01, 0xFF, 0x5C
        f[4:8] = a.to_bytes(4, "little")
        f[8:12] = (a + 1024).to_bytes(4, "little")
        f[1028] = sum(f[1:1028]) & 0xFF
        f[1029] = 0
        self.s._ctrl(0)
        if self.s._wr(bytes(f)) != 0:
            return None
        self.s._ctrl(1)
        t = b""
        for _ in range(4):
            rc, k = self.s._rd(1, 4000)
            if len(k) == 1:
                t = k
                break
        if t != b"\x01":
            return None
        self.s._ctrl(1)
        rx = self.s._rd(8192, 4000)[1]
        if len(rx) != 1030 or rx[0:4] != b"\x01\x00\xFF\x05":
            return None
        if (sum(rx[1:1028]) & 0xFF) != rx[1028]:
            return None
        return rx[4:1028]

    def read_window(self, length, progress=False):
        """用 0x5C 块读（实测 480 KB/s）。整窗最多重试 3 轮。"""
        t0 = time.time()
        for attempt in range(3):
            out = bytearray()
            bad = None
            for off in range(0, length, 1024):
                b = self.read1k(STAGE + off)
                if b is None:
                    bad = off
                    break
                out += b
            if bad is None:
                if progress and length:
                    el = time.time() - t0
                    print(f"    窗口读出 {length//1024} KB，"
                          f"{el*1000:.0f} ms，{length/el/1024:.0f} KB/s",
                          flush=True)
                return bytes(out[:length])
            print(f"    第 {attempt+1}/3 次读窗口在 +0x{bad:X} 失败（"
                  f"已读 {len(out)}），2 秒后整窗重读", flush=True)
            # 健康检查：BL 还读得到吗
            if self.read16(BL_ADDR) is None:
                print("    ✗ BL 也读不到 —— dispatcher 卡了，需要重新进服务模式")
                return None
            time.sleep(2.0)
        return None


# ---- stager 安装 -------------------------------------------------------
def load_stub():
    if os.path.exists(STUB_FILE):
        b = open(STUB_FILE, "rb").read()
        if len(b) == STUB_LEN:
            return b
    raise SystemExit(f"缺少 {STUB_FILE}（376 字节 stager，应随仓库提供）")


def install(svc, blob):
    print(f"  写入 stager {len(blob)} 字节到 0x{STUB_BASE:08X}"
          f"（{len(blob)//2} 个半字）")
    for off in range(0, len(blob), 2):
        v = struct.unpack_from("<H", blob, off)[0]
        if not svc.write16(STUB_BASE + off, v, "stub"):
            print(f"  ✗ 写失败 @+0x{off:X}")
            return False
    bad = []
    for off in range(0, len(blob), 2):
        want = struct.unpack_from("<H", blob, off)[0]
        if svc.read16(STUB_BASE + off) != want:
            bad.append(off)
    if bad:
        print(f"  {len(bad)} 处不匹配，重写一次...")
        for off in bad:
            svc.write16(STUB_BASE + off, struct.unpack_from("<H", blob, off)[0],
                        "stub", retries=10)
        bad = [off for off in range(0, len(blob), 2)
               if svc.read16(STUB_BASE + off) != struct.unpack_from("<H", blob, off)[0]]
    if bad:
        print(f"  ✗ 校验失败 {len(bad)} 处: {[hex(x) for x in bad[:6]]}")
        return False
    print("  ✅ stager 校验通过")
    return True


# ---- 一次搬运 ----------------------------------------------------------
def stage_once(svc, src, chunks):
    """chunks 个 64 KB 块从 src 搬到 STAGE。返回读回的字节。"""
    assert 1 <= chunks <= 4
    # MB2：先写 src/total/op，req 最后写
    for off, val in ((0x00, src & 0xFFFFFFFF), (0x04, (src >> 32) & 0xFFFFFFFF),
                     (0x08, chunks), (0x10, 1)):
        if not svc.write16(MB2 + off, val & 0xFFFF,
                           "src" if off < 8 else ("total" if off == 8 else "op")):
            print(f"  ✗ MB2 +0x{off:X} 写失败")
            return None
        if off < 8:
            if not svc.write16(MB2 + off + 2, (val >> 16) & 0xFFFF, "src"):
                return None
    req = (svc.read16(MB2 + 0x0A) or 0) + 1
    if not svc.write16(MB2 + 0x0A, req, "req"):
        print("  ✗ req 写失败")
        return None

    if not svc.write16(BL_ADDR, BL_HALF_STUB, "bl"):
        print("  ✗ BL 换入失败")
        return None

    print()
    print("  ┌──────────────────────────────────────────┐")
    print("  │  >>>  按一次快门（单张），然后回车       │")
    print("  └──────────────────────────────────────────┘")
    input("  拍完按 Enter... ")

    ok = False
    for _ in range(40):
        time.sleep(0.25)
        done = svc.read16(MB2 + 0x0C)
        if done == req:
            ok = True
            break
    svc.write16(BL_ADDR, BL_HALF_OFF, "bl")
    if not ok:
        print(f"  ⚠ 未完成（done={svc.read16(MB2 + 0x0C)}，req={req}）")
        return None

    time.sleep(1.0)          # 让相机把照片处理完，再读窗口
    status = svc.read16(MB2 + 0x16)
    if status != STATUS_OK:
        print(f"  ✗ stager 拒绝：status=0x{status:04X}")
        return None

    return svc.read_window(chunks * CHUNK)


# ---- 验证 --------------------------------------------------------------
def validate(path):
    print("\n" + "=" * 66)
    print("结构验证")
    print("=" * 66)
    if not os.path.exists(path):
        print(f"✗ 不存在: {path}")
        return False
    d = open(path, "rb").read()
    print(f"  大小          {len(d):,} 字节")
    ok = True
    gz = d[:3] == b"\x1f\x8b\x08"
    print(f"  gzip 魔数     {'✅' if gz else '❌ ' + d[:8].hex(' ')}")
    ok &= gz
    img = None
    if gz:
        try:
            img = gzip.GzipFile(fileobj=io.BytesIO(d)).read()
            print(f"  gunzip        ✅ {len(img):,} 字节")
        except Exception as e:
            print(f"  gunzip        ❌ {type(e).__name__}: {e}")
            print("                dump 不完整")
            return False
    else:
        img = d
    if len(img) > 60:
        magic = img[56:60]
        armd = magic == b"ARM" + bytes([0x64])
        print(f"  ARM64 magic   {'✅ ARMd' if armd else '❌ ' + repr(magic)}")
        ok &= armd
        if armd:
            to, isz, fl = struct.unpack_from("<QQQ", img, 8)
            print(f"  text_offset   0x{to:X}")
            print(f"  image_size    0x{isz:X} ({isz/1048576:.2f} MB)")
            print(f"  flags         0x{fl:X}")
    n = 0
    run = 0
    for b in img[:4 << 20]:
        if 32 <= b < 127:
            run += 1
        else:
            if run >= 8:
                n += 1
            run = 0
    print(f"  前 4MB 可读串  {n:,} 条 {'✅' if n > 2000 else '⚠'}")
    for kw in (b"Linux version", b"socionext", b"milbeaut", b"/sbin/init"):
        p = img.find(kw)
        print(f"    {kw.decode():<16} {'✅ 0x%08X' % p if p >= 0 else '—'}")
    return ok


# ---- 主流程 ------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="research/artifacts/ram/kernel_gz.bin")
    ap.add_argument("--probe", action="store_true", help="只搬 64 KB")
    ap.add_argument("--full", action="store_true", help="搬完 5.6 MB")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--validate-only", action="store_true")
    a = ap.parse_args()

    if a.validate_only:
        return 0 if validate(a.out) else 1

    blob = load_stub()
    state_path = a.out + ".state2c"
    done_chunks = 0
    if a.resume and os.path.exists(state_path):
        done_chunks = int(open(state_path).read().strip())

    print("=" * 66)
    print("S5M2 内核 dump —— stage 2c（S5IIX 已验证方案）")
    print("=" * 66)
    print(f"  stager     0x{STUB_BASE:08X}  {len(blob)} 字节")
    print(f"  邮箱 MB2   0x{MB2:08X}")
    print(f"  窗口       0x{STAGE:08X}  256 KB")
    print(f"  源         0x{KERNEL_ADDR:X}  {KERNEL_LEN:,} 字节")

    svc = Svc()
    try:
        print("\n[前置检查]")
        cur = svc.read16(BL_ADDR)
        print(f"  BL 半字 @0x{BL_ADDR:08X} = "
              f"{('0x%04X' % cur) if cur is not None else 'None'}")
        if cur != BL_HALF_OFF:
            print(f"  ✗ 期望 0x{BL_HALF_OFF:04X}，拒绝继续")
            return 1
        print("  ✅ 原厂状态")

        # 窗口只读探测：必须用 0x9B（0x5C 会打死 dispatcher，见 docs/86）
        probe = svc.read16(STAGE)
        print(f"  窗口 0x{STAGE:08X} 可读(0x9B): "
              f"{('0x%04X ✅' % probe) if probe is not None else '❌'}")
        if probe is None:
            print("  ✗ 读不到窗口，停止")
            return 1

        # 写入自检：先试写 stub 的首个半字，确认 0x9C 通路健康
        print("  写入自检...", end=" ", flush=True)
        probe_val = struct.unpack_from("<H", blob, 0)[0]
        if not svc.write16(STUB_BASE, probe_val, "stub"):
            print("❌ 0x9C 写不通 —— 相机状态不好，请重新进服务模式")
            return 1
        got = svc.read16(STUB_BASE)
        if got != probe_val:
            print(f"❌ 写进去读出 0x{got:04X}，期望 0x{probe_val:04X}" if got is not None
                  else "❌ 读不回来")
            return 1
        print("✅")

        if not install(svc, blob):
            return 1

        # ---- 单块 probe
        if a.probe:
            print("\n[probe] 搬一块 64 KB")
            data = stage_once(svc, KERNEL_ADDR, 1)
            if data is None:
                return 1
            print(f"  读回 {len(data):,} 字节")
            print(f"  前 16: {data[:16].hex(' ')}")
            good = data[:3] == b"\x1f\x8b\x08" and b"Image" in data[:32]
            print(f"  gzip + Image 文件名: {'✅' if good else '❌'}")
            open(a.out, "wb").write(data)
            open(state_path, "w").write("0")
            print(f"  已存 {a.out}")
            return 0 if good else 1

        # ---- 全量
        if not a.full:
            print("\n用 --probe 或 --full")
            return 0

        out = bytearray()
        if done_chunks and os.path.exists(a.out):
            out = bytearray(open(a.out, "rb").read())
            print(f"  续传：已有 {len(out):,} 字节")

        rounds = (KERNEL_LEN + WINDOW - 1) // WINDOW
        for r in range(done_chunks, rounds):
            src = KERNEL_ADDR + r * WINDOW
            n = min(4, (KERNEL_LEN - r * WINDOW + CHUNK - 1) // CHUNK)
            print(f"\n--- 第 {r+1}/{rounds} 轮  src=0x{src:X}  {n} 块  "
                  f"{len(out):,}/{KERNEL_LEN:,} ---")
            data = stage_once(svc, src, n)
            if data is None:
                print("  中断；用 --resume 继续")
                break
            out += data[:KERNEL_LEN - r * WINDOW]
            open(a.out, "wb").write(bytes(out))
            open(state_path, "w").write(str(r + 1))
            print(f"  ✅ 共 {len(out):,}/{KERNEL_LEN:,} 字节")

        print(f"\n已写入 {a.out}（{len(out):,} 字节）")
    finally:
        try:
            if svc.read16(BL_ADDR) not in (BL_HALF_OFF, None):
                svc.write16(BL_ADDR, BL_HALF_OFF, "bl")
                print("  BL 已还原")
        except Exception:
            pass
        svc.close()

    if os.path.exists(a.out) and os.path.getsize(a.out) >= KERNEL_LEN:
        validate(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
