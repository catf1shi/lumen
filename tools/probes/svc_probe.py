#!/usr/bin/env python3
"""Lumix 服务模式（04DA:2370）通用探针 —— 只读为默认，写操作需显式开关。

协议与帧格式来自本仓库真机实测（docs/23、docs/26）：

    0x38  设置区读    index u16 @[4:6]，area 字节 @[6]      → 回复 op 0x36，值在 [4:6]
    0x35  索引缓冲区读 index u16 @[4:6]，selector @[6]      → 回复 op 0x36，值在 [4:6]
    0x9B  绝对半字读  addr u32 @[4:8]                       → 回复 op 0x36，值在 [4:6]
    0x9C  绝对半字写  addr u32 @[4:8]，value u16 @[8:10]    → 成功 op 0x01 status 0x00
    0x75  相对半字读  index u32 @[4:8]（地址 = base + 2×index）
    0x5C  1 KiB 块读  start u32 @[4:8]，end=start+1024 @[8:12] → 回复 op 0x05，数据 @[4:1028]
    0x3A  区域元数据  → 262 B class-0x10 帧，op 0x3B

用法（写操作默认拒绝，需 --allow-write）：
    python3 tools/probes/svc_probe.py identify
    python3 tools/probes/svc_probe.py area-map
    python3 tools/probes/svc_probe.py settings 0x22 0xC000 32
    python3 tools/probes/svc_probe.py rel 0x01B80000
    python3 tools/probes/svc_probe.py block 0x08200000 --out svc.bin --count 128
    python3 tools/probes/svc_probe.py write16 0x08408000 0x1234 --allow-write
"""
from __future__ import annotations

import argparse
import ctypes as C
import struct
import sys
import time

VID, PID = 0x04DA, 0x2370
EP_OUT, EP_IN = 0x01, 0x81          # S5M2 实测；S5 为 0x82（见 docs/26）
CLASS = {0x08: 16, 0x01: 1030, 0x10: 262, 0x05: 106}


class DevDesc(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("bcdUSB", C.c_uint16), ("bDeviceClass", C.c_uint8),
                ("bDeviceSubClass", C.c_uint8), ("bDeviceProtocol", C.c_uint8),
                ("bMaxPacketSize0", C.c_uint8), ("idVendor", C.c_uint16),
                ("idProduct", C.c_uint16), ("bcdDevice", C.c_uint16),
                ("iManufacturer", C.c_uint8), ("iProduct", C.c_uint8),
                ("iSerialNumber", C.c_uint8), ("bNumConfigurations", C.c_uint8)]


def load_libusb():
    for name in ("/tmp/libusb-inst/lib/libusb-1.0.0.dylib",
                 "/opt/homebrew/lib/libusb-1.0.0.dylib",
                 "/usr/local/lib/libusb-1.0.0.dylib",
                 "libusb-1.0.dylib", "libusb-1.0.so.0", "libusb-1.0.so"):
        try:
            return C.CDLL(name)
        except OSError:
            continue
    raise SystemExit("找不到 libusb（macOS: brew install libusb；Linux: apt install libusb-1.0-0）")




def _declare(l):
    """声明 libusb 函数签名 —— 不声明会让 64 位指针被截断成 int，直接段错误。"""
    P = C.POINTER
    l.libusb_init.argtypes = [P(C.c_void_p)]
    l.libusb_get_device_list.argtypes = [C.c_void_p, P(P(C.c_void_p))]
    l.libusb_get_device_list.restype = C.c_ssize_t
    l.libusb_get_device_descriptor.argtypes = [C.c_void_p, P(DevDesc)]
    l.libusb_open.argtypes = [C.c_void_p, P(C.c_void_p)]
    l.libusb_set_auto_detach_kernel_driver.argtypes = [C.c_void_p, C.c_int]
    l.libusb_claim_interface.argtypes = [C.c_void_p, C.c_int]
    l.libusb_release_interface.argtypes = [C.c_void_p, C.c_int]
    l.libusb_close.argtypes = [C.c_void_p]
    l.libusb_bulk_transfer.argtypes = [C.c_void_p, C.c_ubyte, P(C.c_ubyte),
                                       C.c_int, P(C.c_int), C.c_uint]
    l.libusb_control_transfer.argtypes = [C.c_void_p, C.c_uint8, C.c_uint8, C.c_uint16,
                                          C.c_uint16, P(C.c_ubyte), C.c_uint16, C.c_uint]

class Service:
    def __init__(self, settle=0.008):
        self.l = load_libusb()
        _declare(self.l)
        self.settle = settle
        ctx = C.c_void_p()
        self.l.libusb_init(C.byref(ctx))
        lst = C.POINTER(C.c_void_p)()
        n = self.l.libusb_get_device_list(ctx, C.byref(lst))
        self.dev = None
        for i in range(n):
            d = DevDesc()
            self.l.libusb_get_device_descriptor(lst[i], C.byref(d))
            if d.idVendor == VID and d.idProduct == PID:
                self.dev = lst[i]
                break
        if not self.dev:
            raise SystemExit(f"{VID:04X}:{PID:04X} 不在（相机需在服务模式）")
        self.h = C.c_void_p()
        self.l.libusb_open(self.dev, C.byref(self.h))
        self.l.libusb_set_auto_detach_kernel_driver(self.h, 1)
        self.l.libusb_claim_interface(self.h, 0)

    def close(self):
        self.l.libusb_release_interface(self.h, 0)
        self.l.libusb_close(self.h)

    def _ctrl(self, i):
        self.l.libusb_control_transfer(self.h, 0x40, 0, 0, i, None, 0, 2000)

    def _out(self, data):
        b = (C.c_ubyte * len(data)).from_buffer_copy(data)
        g = C.c_int()
        return self.l.libusb_bulk_transfer(self.h, EP_OUT, b, len(data), C.byref(g), 2500)

    def _in(self, n, tmo=2500):
        b = (C.c_ubyte * n)()
        g = C.c_int()
        rc = self.l.libusb_bulk_transfer(self.h, EP_IN, b, n, C.byref(g), tmo)
        return rc, bytes(b[:g.value])

    def exchange(self, frame):
        size = CLASS.get(frame[0], 16)
        self._ctrl(0)
        if self._out(frame) != 0:
            raise RuntimeError("OUT 失败（dispatcher 可能已挂，需断电重启）")
        time.sleep(self.settle)
        self._ctrl(1)
        rc, kind = self._in(1)
        if kind != bytes([frame[0]]):
            raise RuntimeError(f"类型字节异常: {kind.hex() or rc}")
        self._ctrl(1)
        rc, rx = self._in(size)
        if len(rx) != size:
            raise RuntimeError(f"短帧 {len(rx)}/{size}")
        return rx


def chk(f):
    f[14] = sum(f[1:14]) & 0xFF
    f[15] = 0
    return bytes(f)


def f38(index, area):
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x38
    f[4], f[5], f[6] = index & 0xFF, (index >> 8) & 0xFF, area
    return chk(f)


def f35(index, sel):
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x35
    f[4], f[5], f[6] = index & 0xFF, (index >> 8) & 0xFF, sel
    return chk(f)


def f9b(addr):
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x9B
    f[4:8] = struct.pack("<I", addr)
    return chk(f)


def f9c(addr, val):
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x9C
    f[4:8] = struct.pack("<I", addr); f[8] = val & 0xFF; f[9] = (val >> 8) & 0xFF
    return chk(f)


def f75(index):
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x75
    f[4:8] = struct.pack("<I", index)
    return chk(f)


def f5c(addr, length=1024):
    f = bytearray(1030); f[0] = 1; f[2] = 0xFF; f[3] = 0x5C
    f[4:8] = struct.pack("<I", addr); f[8:12] = struct.pack("<I", addr + length)
    f[1028] = sum(f[1:1028]) & 0xFF; f[1029] = 0
    return bytes(f)


def f3a():
    f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x3A
    return chk(f)


def main():
    ap = argparse.ArgumentParser(description="Lumix 服务模式探针（默认只读）")
    ap.add_argument("cmd", choices=["identify", "area-map", "settings", "buf", "word",
                                    "rel", "relscan", "block", "write16"])
    ap.add_argument("args", nargs="*", type=lambda s: int(s, 0))
    ap.add_argument("--out")
    ap.add_argument("--count", type=int, default=1, help="block 模式读多少块（1 KiB/块）")
    ap.add_argument("--allow-write", action="store_true", help="允许 0x9C 写")
    a = ap.parse_args()

    s = Service()
    try:
        if a.cmd == "identify":
            ver = s.exchange(f9b(0))[4:6].hex()
            print("基线 0x0 半字:", ver)
        elif a.cmd == "area-map":
            rx = s.exchange(f3a())
            p = rx[4:-2]
            n = p[0]
            print(f"区域表（{n} 项）:")
            for k in range(n):
                r = p[1 + 5 * k:1 + 5 * (k + 1)]
                if len(r) < 5:
                    break
                print(f"  area={r[0]:#04x} capacity={struct.unpack_from('<I', r, 1)[0]:,} words")
        elif a.cmd == "settings":
            area, start = a.args[0], a.args[1]
            cnt = a.args[2] if len(a.args) > 2 else 16
            for i in range(cnt):
                idx = start + i
                rx = s.exchange(f38(idx, area))
                val = struct.unpack_from("<H", rx, 4)[0] if rx[3] == 0x36 else None
                print(f"  area={area:#04x} idx={idx:#06x} -> " +
                      (f"{val:#06x}" if val is not None else f"op={rx[3]:#04x} status={rx[4]:#04x}"))
        elif a.cmd == "buf":
            sel, start = a.args[0], a.args[1]
            cnt = a.args[2] if len(a.args) > 2 else 8
            for i in range(cnt):
                rx = s.exchange(f35(start + i, sel))
                print(f"  sel={sel:#04x} idx={start+i:#06x} -> {rx[4:6].hex()} op={rx[3]:#04x}")
        elif a.cmd == "word":
            rx = s.exchange(f9b(a.args[0]))
            print(f"  0x{a.args[0]:08X} -> {rx[4:6].hex()} op={rx[3]:#04x}")
        elif a.cmd == "rel":
            for idx in a.args:
                rx = s.exchange(f75(idx))
                val = struct.unpack_from("<H", rx, 4)[0] if rx[3] == 0x36 else None
                print(f"  idx={idx:#010x} -> " + (f"{val:#06x}" if val is not None else f"op={rx[3]:#04x}"))
        elif a.cmd == "relscan":
            # relscan <start_index> <count> <target_hex>：找 0x75 读到目标值的 index
            start, count, target = a.args[0], a.args[1], a.args[2] & 0xFFFF
            hits = []
            for i in range(count):
                idx = start + i
                rx = s.exchange(f75(idx))
                if rx[3] != 0x36:
                    print(f"  idx={idx:#010x} op={rx[3]:#04x} 停止")
                    break
                if struct.unpack_from("<H", rx, 4)[0] == target:
                    hits.append(idx)
                    print(f"  🎯 idx={idx:#010x} = {target:#06x}")
                if (i + 1) % 256 == 0:
                    print(f"  …已扫 {i+1}/{count}", flush=True)
            print(f"扫完 {count} 个索引，命中 {len(hits)}")
        elif a.cmd == "block":
            addr = a.args[0]
            out = bytearray()
            for i in range(a.count):
                rx = s.exchange(f5c(addr + 1024 * i))
                if rx[3] != 0x05:
                    print(f"  0x{addr+1024*i:08X} op={rx[3]:#04x} 停止")
                    break
                out += rx[4:1028]
            print(f"读 {len(out)} B")
            if a.out:
                open(a.out, "wb").write(out)
                print("已写", a.out)
        elif a.cmd == "write16":
            if not a.allow_write:
                raise SystemExit("拒绝写入：需要 --allow-write")
            addr, val = a.args[0], a.args[1]
            before = s.exchange(f9b(addr))[4:6]
            rx = s.exchange(f9c(addr, val))
            after = s.exchange(f9b(addr))[4:6]
            print(f"  写前 {before.hex()} → op={rx[3]:#04x} status={rx[4]:#04x} → 写后 {after.hex()}")
    finally:
        s.close()


if __name__ == "__main__":
    main()
