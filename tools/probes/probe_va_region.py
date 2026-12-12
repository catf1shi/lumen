#!/usr/bin/env python3
"""Read an arbitrary physical region through the stage-2c stager.

The stager copies `chunks` x 64 KiB from a physical source into the 256 KiB
window at STAGE, triggered by taking one photo; the window is then read back
with 0x5C (480 KB/s).

Safety: nothing is written to flash or the SD card. The only writes are the
stager body at STUB_BASE and the BL halfword at BL_ADDR, both plain RAM, and
BL is restored in a finally block whatever happens.

Unlike dump_kernel_stage2c.py this does not call input(), so it can run
unattended: after arming it polls the mailbox for --wait seconds while the
operator takes one photo.

Usage:

    tools/probes/probe_va_region.py --src 0x41FD20000 --chunks 1 --out /tmp/p.bin

First run confirms the RTOS virtual -> physical mapping: VA 0x1_1FD238E8 holds
the string "lcd_driver", so if 0x1_xxxxxxxx -> 0x4_xxxxxxxx holds, staging
from 0x4_1FD20000 must show that string at offset 0x38E8.
"""
import argparse
import importlib.util
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def load_driver():
    path = os.path.join(HERE, "dump_kernel_stage2c.py")
    spec = importlib.util.spec_from_file_location("stage2c", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def arm(svc, d, src, chunks):
    """Program the mailbox and swap the BL in. Returns the expected req."""
    for off, val in ((0x00, src & 0xFFFFFFFF), (0x04, (src >> 32) & 0xFFFFFFFF),
                     (0x08, chunks), (0x10, 1)):
        what = "src" if off < 8 else ("total" if off == 0x08 else "op")
        if not svc.write16(d.MB2 + off, val & 0xFFFF, what):
            raise RuntimeError(f"MB2 +0x{off:X} 写失败")
        if off < 8:
            if not svc.write16(d.MB2 + off + 2, (val >> 16) & 0xFFFF, "src"):
                raise RuntimeError(f"MB2 +0x{off+2:X} 写失败")
    req = (svc.read16(d.MB2 + 0x0A) or 0) + 1
    if not svc.write16(d.MB2 + 0x0A, req, "req"):
        raise RuntimeError("req 写失败")
    if not svc.write16(d.BL_ADDR, d.BL_HALF_STUB, "bl"):
        raise RuntimeError("BL 换入失败")
    return req


def wait_done(svc, d, req, seconds):
    """Poll the mailbox until the stager reports req complete."""
    deadline = time.time() + seconds
    last = None
    while time.time() < deadline:
        time.sleep(0.25)
        done = svc.read16(d.MB2 + 0x0C)
        if done != last:
            print(f"    done={done} req={req}", flush=True)
            last = done
        if done == req:
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="physical source address")
    ap.add_argument("--chunks", type=int, default=1, choices=(1, 2, 3, 4),
                    help="64 KiB chunks to move (max 4 = 256 KiB)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect", default=None)
    ap.add_argument("--expect-off", type=lambda s: int(s, 0), default=None)
    ap.add_argument("--wait", type=float, default=180.0,
                    help="seconds to wait for the shutter (default 180)")
    a = ap.parse_args()

    d = load_driver()
    blob = d.load_stub()
    src = int(a.src, 0)

    print("=" * 66)
    print("stage 2c 通用区域读取")
    print("=" * 66)
    print(f"  stager   0x{d.STUB_BASE:08X}  {len(blob)} 字节")
    print(f"  源       0x{src:X}  {a.chunks * 64} KiB")
    print(f"  窗口     0x{d.STAGE:08X}", flush=True)

    svc = d.Svc()
    try:
        print("\n[前置检查]", flush=True)
        cur = svc.read16(d.BL_ADDR)
        print(f"  BL 半字 @0x{d.BL_ADDR:08X} = "
              f"{('0x%04X' % cur) if cur is not None else 'None'}", flush=True)
        if cur != d.BL_HALF_OFF:
            print(f"  ✗ 期望 0x{d.BL_HALF_OFF:04X}，拒绝继续", flush=True)
            return 1
        print("  ✅ 原厂状态", flush=True)

        if not d.install(svc, blob):
            return 1

        print(f"\n[武装] 源 0x{src:X}  {a.chunks * 64} KiB", flush=True)
        req = arm(svc, d, src, a.chunks)
        print(f"  ✅ 已武装 req={req}", flush=True)
        print(f"\n  >>> 请现在按一次快门（单张），等待窗口最多 {a.wait:.0f} 秒 <<<\n",
              flush=True)

        ok = wait_done(svc, d, req, a.wait)
        # 先恢复 BL，任何情况下都不留后患
        svc.write16(d.BL_ADDR, d.BL_HALF_OFF, "bl")
        if not ok:
            print("  ✗ 超时未完成，BL 已恢复", flush=True)
            return 1
        print("  ✅ 搬运完成，BL 已恢复", flush=True)

        time.sleep(1.0)
        status = svc.read16(d.MB2 + 0x16)
        if status != d.STATUS_OK:
            print(f"  ✗ stager 拒绝: status=0x{status:04X}", flush=True)
            return 1

        length = a.chunks * d.CHUNK
        print(f"\n[读取] 窗口 {length // 1024} KiB", flush=True)
        data = svc.read_window(length, progress=True)
        if data is None:
            print("  ✗ 窗口读取失败", flush=True)
            return 1

        open(a.out, "wb").write(data)
        print(f"\n  写入 {a.out}  {len(data):,} 字节", flush=True)
        print(f"  前 16 字节: {data[:16].hex(' ')}", flush=True)

        if a.expect and a.expect_off is not None:
            got = data[a.expect_off:a.expect_off + len(a.expect)]
            okp = got == a.expect.encode()
            print(f"\n  期望 @+0x{a.expect_off:X}: {a.expect!r}", flush=True)
            print(f"  实际: {got!r}", flush=True)
            print(f"  {'✅ 映射成立' if okp else '❌ 不匹配'}", flush=True)
            return 0 if okp else 2
        return 0
    finally:
        try:
            if svc.read16(d.BL_ADDR) != d.BL_HALF_OFF:
                svc.write16(d.BL_ADDR, d.BL_HALF_OFF, "bl")
                print("  [finally] BL 已恢复", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  [finally] 恢复失败: {type(e).__name__}: {e}", flush=True)
        svc.close()


if __name__ == "__main__":
    sys.exit(main())
