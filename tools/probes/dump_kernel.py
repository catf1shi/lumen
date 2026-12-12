#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S5M2 内核 dump —— 交互式，一次快门搬 67,584 字节

原理（docs/78 §6 的实现）
------------------------
`0x5C` 只能寻址低 4 GB，读不到 `0x4_xxxxxxxx` 的 DRAM。所以让 EL3 stub 把
DRAM 搬进片上 SRAM，再用 `0x5C`（537 KB/s）读回来：

    SRAM 洞（一次搬 67,584 B）
      0x08215400  27,648
      0x0821E800   4,096
      0x08400800  13,312
      0x08405000  11,264
      0x08409000  11,264

    邮箱 0x0820C700：{+0x00 u64 源, +0x08 u32 长度, +0x0C u32 状态}
    stub 0x0820C580（176 字节）
    换入 BL：0x0820CC2C 半字 0xFC64 → 0xFE55
    拍照 → SMC → stub 执行 → 状态置 2 → 还原 BL

协议要点（来自 tools/probes/svc_probe.py 的真机实测记录）
    0x9B  绝对半字读  addr u32 @[4:8]                    → op 0x36，值在 [4:6]
    0x9C  绝对半字写  addr u32 @[4:8]，value u16 @[8:10] → op 0x01，status [4] == 0
    0x5C  1 KiB 块读  start @[4:8]，end=start+1024 @[8:12] → op 0x05，数据 @[4:1028]

    ⚠ 0x9B/0x9C 都是**半字**操作，写 32 位要拆成两次。

用法
----
    python3 tools/probes/dump_kernel.py                 # 默认 dump 到 research/artifacts/ram/kernel_gz.bin
    python3 tools/probes/dump_kernel.py --resume        # 断点续传
    python3 tools/probes/dump_kernel.py --validate-only # 只做结构验证

相机必须在服务模式（USB 04DA:2370）。**不要点回放**（会重启相机）。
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

# ---- 常量 ---------------------------------------------------------------
STUB_BASE = 0x0820C580
MAILBOX = 0x0820C700
BL_ADDR = 0x0820CC2C
BL_HALF_ORIG = 0xFC64          # bl 0x0820BDBC 的低半字
BL_HALF_STUB = 0xFE55          # bl 0x0820C580 的低半字

# 运行时由 --single 决定（见 get_stub）
SEGMENTS = [(0x08215400, 27648)]
CHUNK = sum(s for _, s in SEGMENTS)      # 27648
SINGLE = True

KERNEL_ADDR = 0x4_00200000
KERNEL_LEN = 5_625_856
ROUNDS = (KERNEL_LEN + CHUNK - 1) // CHUNK


# ---- 服务协议封装 -------------------------------------------------------
class Svc:
    def __init__(self):
        R.READ_DELAY = 0.0          # 我们自己做节流
        self.s = R.Svc()
        self.s.drain()

    def close(self):
        try:
            self.s._close_handle()
        except Exception:
            pass

    @staticmethod
    def _chk(f):
        f[14] = sum(f[1:14]) & 0xFF
        f[15] = 0
        return bytes(f)

    def _xfer(self, frame, want, tmo=800):
        self.s._ctrl(0)
        if self.s._wr(frame) != 0:
            return None
        self.s._ctrl(1)
        for _ in range(30):
            rc, k = self.s._rd(1, 60)
            if len(k) == 1:
                break
        else:
            return None
        if k != b"\x08":
            return None
        self.s._ctrl(1)
        rx = self.s._rd(want, tmo)[1]
        return rx if len(rx) == want else None

    def read16(self, addr):
        f = bytearray(16)
        f[0], f[2], f[3] = 8, 0xFF, 0x9B
        struct.pack_into("<I", f, 4, addr)
        rx = self._xfer(self._chk(bytearray(f)), 16)
        if rx is None or rx[3] != 0x36:
            return None
        return struct.unpack_from("<H", rx, 4)[0]

    def write16(self, addr, val):
        f = bytearray(16)
        f[0], f[2], f[3] = 8, 0xFF, 0x9C
        struct.pack_into("<I", f, 4, addr)
        f[8], f[9] = val & 0xFF, (val >> 8) & 0xFF
        rx = self._xfer(self._chk(f), 16)
        return rx is not None and rx[3] == 0x01 and rx[4] == 0x00

    def read32(self, addr):
        lo = self.read16(addr)
        hi = self.read16(addr + 2)
        if lo is None or hi is None:
            return None
        return lo | (hi << 16)

    def write32(self, addr, val):
        return (self.write16(addr, val & 0xFFFF)
                and self.write16(addr + 2, (val >> 16) & 0xFFFF))

    def read1k(self, addr):
        f = bytearray(1030)
        f[0], f[2], f[3] = 1, 0xFF, 0x5C
        struct.pack_into("<I", f, 4, addr)
        struct.pack_into("<I", f, 8, addr + 1024)
        f[1028] = sum(f[1:1028]) & 0xFF
        f[1029] = 0
        rx = self._xfer(bytes(f), 1030, 1500)
        if rx is None or rx[3] != 0x05:
            return None
        return rx[4:1028]

    def read_region(self, addr, length):
        out = bytearray()
        for off in range(0, length, 1024):
            blk = self.read1k(addr + off)
            if blk is None:
                return None
            out += blk
            time.sleep(0.0005)
        return bytes(out[:length])


# ---- stub ---------------------------------------------------------------
def get_stub(single=True):
    import gen_multiseg_stub as G
    global SEGMENTS, CHUNK, SINGLE
    SINGLE = single
    if single:
        G.SEGMENTS = G.SEGMENTS_SAFE
        G.SEG_TOTAL = sum(sz for _, sz in G.SEGMENTS_SAFE)
    else:
        G.SEGMENTS = G.SEGMENTS_ALL
        G.SEG_TOTAL = sum(sz for _, sz in G.SEGMENTS_ALL)
    SEGMENTS = list(G.SEGMENTS)
    CHUNK = G.SEG_TOTAL
    blob, _, _ = G.build()
    assert len(blob) <= 640, f"stub 太大: {len(blob)}"
    return blob


def install_stub(svc, blob):
    n = len(blob)
    print(f"  写入 {n} 字节 stub 到 0x{STUB_BASE:08X}（{n//2} 个半字）...")
    for off in range(0, n, 2):
        val = struct.unpack_from("<H", blob + b"\x00\x00", off)[0]
        if not svc.write16(STUB_BASE + off, val):
            print(f"  ✗ 写失败 @ +0x{off:X}")
            return False
    print("  校验...")
    bad = 0
    for off in range(0, n, 2):
        want = struct.unpack_from("<H", blob + b"\x00\x00", off)[0]
        got = svc.read16(STUB_BASE + off)
        if got != want:
            bad += 1
            if bad <= 3:
                print(f"  ✗ +0x{off:X} 期望 0x{want:04X} 实读 "
                      f"{('0x%04X' % got) if got is not None else 'None'}")
    if bad:
        print(f"  ✗ {bad} 个半字不匹配")
        return False
    print("  ✅ stub 校验通过")
    return True


# ---- 验证 ---------------------------------------------------------------
def validate(raw_path, kernel_2mb_path=None):
    print("\n" + "=" * 66)
    print("结构验证")
    print("=" * 66)
    ok = True

    if not os.path.exists(raw_path):
        print(f"✗ 文件不存在: {raw_path}")
        return False
    d = open(raw_path, "rb").read()
    print(f"  文件大小      {len(d):,} 字节")

    gz = d[:3] == b"\x1f\x8b\x08"
    print(f"  gzip 魔数     {'✅' if gz else '❌ ' + d[:8].hex(' ')}")
    ok &= gz

    if gz:
        try:
            img = gzip.GzipFile(fileobj=io.BytesIO(d)).read()
        except Exception as e:
            print(f"  gunzip        ❌ {type(e).__name__}: {e}")
            print("                dump 不完整，用 --resume 继续")
            return False
        print(f"  gunzip        ✅ {len(img):,} 字节")
    else:
        img = d

    magic = img[56:60] if len(img) > 60 else b""
    armd = magic == b"ARM" + bytes([0x64])
    print(f"  ARM64 magic   {'✅ ARMd' if armd else '❌ ' + repr(magic)}")
    ok &= armd

    if armd:
        to, isz, flags = struct.unpack_from("<QQQ", img, 8)
        print(f"  text_offset   0x{to:X}")
        print(f"  image_size    0x{isz:X} ({isz/1048576:.2f} MB)")
        print(f"  flags         0x{flags:X}"
              f"  (页 {'4K' if (flags>>1)&3==0 else '16K' if (flags>>1)&3==1 else '64K'}"
              f"{', 可任意放置' if (flags>>3)&1 else ', 2MB 对齐'})")
        sane = 0x100000 <= isz <= 0x4000000
        print(f"  image_size 合理 {'✅' if sane else '❌'}")
        ok &= sane
        if len(img) >= isz:
            print(f"  实际长度 ≥ image_size ✅")
        else:
            print(f"  ⚠ 实际 {len(img):,} < image_size {isz:,}"
                  f"（差 {isz-len(img):,} 字节）")

    # 可读字符串（真内核应有大量）
    n_str = 0
    run = 0
    for b in img[:4 << 20]:
        if 32 <= b < 127:
            run += 1
        else:
            if run >= 8:
                n_str += 1
            run = 0
    print(f"  前 4MB 可读串  {n_str:,} 条 {'✅' if n_str > 2000 else '⚠ 偏少'}")
    for kw in (b"Linux version", b"socionext", b"milbeaut", b"initramfs",
               b"/sbin/init", b"el0_svc"):
        hit = img.find(kw)
        print(f"    {kw.decode():<16} {'✅ 0x%08X' % hit if hit >= 0 else '—'}")

    return ok


# ---- 主流程 -------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="research/artifacts/ram/kernel_gz.bin")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--rounds", type=int, default=None)
    ap.add_argument("--validate-only", action="store_true")
    ap.add_argument("--multi", action="store_true",
                    help="⚠ 危险：用全部 5 个 SRAM 区（docs/85 事故）")
    a = ap.parse_args()

    if a.validate_only:
        return 0 if validate(a.out) else 1

    state_path = a.out + ".state"
    start = 0
    if a.resume and os.path.exists(state_path):
        start = int(open(state_path).read().strip())
    elif os.path.exists(state_path):
        os.remove(state_path)

    blob = get_stub(single=not a.multi)
    print(f"  stub 模式   {'单段(安全)' if not a.multi else '多段(⚠ 危险)'}"
          f"  每轮 {CHUNK:,} 字节")
    if a.multi:
        print("  ⚠ 多段模式会写 4 个只被读成过零、从未验证可写的 SRAM 区。"
              "docs/85 记录过这会让相机剧烈震动。")
    total_rounds = a.rounds or ((KERNEL_LEN + CHUNK - 1) // CHUNK)

    print("=" * 66)
    print("S5M2 内核 dump —— EL3 + 0x5C")
    print("=" * 66)
    print(f"  源地址      0x{KERNEL_ADDR:X}")
    print(f"  总长度      {KERNEL_LEN:,} 字节")
    print(f"  每轮         {CHUNK:,} 字节")
    print(f"  轮数        {total_rounds}")
    print(f"  输出        {a.out}")
    if start:
        print(f"  续传起始    第 {start+1} 轮")

    svc = Svc()
    try:
        # ---- 前置检查
        print("\n[前置检查]")
        cur = svc.read16(BL_ADDR)
        print(f"  BL 低半字 @0x{BL_ADDR:08X} = "
              f"{('0x%04X' % cur) if cur is not None else 'None'}")
        if cur != BL_HALF_ORIG:
            print(f"  ✗ 期望 0x{BL_HALF_ORIG:04X}。可能在别处已打过补丁，"
                  f"拒绝继续以免留下残余状态。")
            return 1
        print("  ✅ 是原厂值")

        if not install_stub(svc, blob):
            return 1

        # ---- 主循环
        out = bytearray()
        if start and os.path.exists(a.out):
            out = bytearray(open(a.out, "rb").read())
            print(f"  已有数据 {len(out):,} 字节")

        for r in range(start, total_rounds):
            src = KERNEL_ADDR + r * CHUNK
            print("\n" + "-" * 66)
            print(f"第 {r+1}/{total_rounds} 轮   src=0x{src:X}   "
                  f"已完成 {len(out):,}/{KERNEL_LEN:,} "
                  f"({100*len(out)/KERNEL_LEN:.1f}%)")
            print("-" * 66)

            # 邮箱
            if not (svc.write32(MAILBOX + 0x00, src & 0xFFFFFFFF)
                    and svc.write32(MAILBOX + 0x04, (src >> 32) & 0xFFFFFFFF)
                    and svc.write32(MAILBOX + 0x08, CHUNK)
                    and svc.write32(MAILBOX + 0x0C, 0)
                    and svc.write32(MAILBOX + 0x0C, 1)):
                print("  ✗ 邮箱写入失败")
                break

            if not svc.write16(BL_ADDR, BL_HALF_STUB):
                print("  ✗ BL 换入失败")
                break

            print()
            print("  ┌─────────────────────────────────────────┐")
            print("  │  >>>  现在按一次快门（单张）           │")
            print("  └─────────────────────────────────────────┘")
            input("  拍完后按 Enter 继续... ")

            status = None
            for _ in range(24):
                time.sleep(0.25)
                status = svc.read32(MAILBOX + 0x0C)
                if status == 2:
                    break
            svc.write16(BL_ADDR, BL_HALF_ORIG)

            if status != 2:
                print(f"  ⚠ stub 未完成（状态 {status}）。"
                      f"可能快门没触发，或相机不在菜单界面。")
                print("  再试一次：按 Enter 重拍，或 Ctrl-C 退出")
                input("  ...")
                continue

            chunk = b""
            fail = None
            for addr, size in SEGMENTS:
                part = svc.read_region(addr, size)
                if part is None:
                    fail = addr
                    break
                chunk += part
            if fail is not None:
                print(f"  ✗ 0x5C 读失败 @0x{fail:08X}")
                break
            if len(chunk) != CHUNK:
                print(f"  ✗ 读回 {len(chunk)}/{CHUNK}")
                break

            out += chunk
            open(a.out, "wb").write(bytes(out))
            open(state_path, "w").write(str(r + 1))
            print(f"  ✅ +{CHUNK:,} → 共 {len(out):,}/{KERNEL_LEN:,} 字节")

        print(f"\n已写入 {a.out}（{len(out):,} 字节）")
    finally:
        try:
            cur = svc.read16(BL_ADDR)
            if cur is not None and cur != BL_HALF_ORIG:
                svc.write16(BL_ADDR, BL_HALF_ORIG)
                print("  BL 已还原")
        except Exception:
            pass
        svc.close()

    if len(out) >= KERNEL_LEN:
        validate(a.out)
    else:
        print(f"\n未完成（{len(out):,}/{KERNEL_LEN:,}），用 --resume 继续")
    return 0


if __name__ == "__main__":
    sys.exit(main())
