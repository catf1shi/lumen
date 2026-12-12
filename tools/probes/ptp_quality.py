#!/usr/bin/env python3
"""用 PTP（04DA:2382）读 S5M2 的录制质量表：0x9408[0x06000010]。

严格只读：只发 GetDeviceInfo / OpenSession(失败可忽略) / 0x9408 读 / CloseSession。
不实现任何 Set 类命令。

用法：
    python3 tools/probes/ptp_quality.py --out cap_mov.bin
    python3 tools/probes/ptp_quality.py --out cap_lite.bin --parse
"""
from __future__ import annotations

import argparse
import ctypes as C
import struct
import sys
import time

VID, PID = 0x04DA, 0x2382
EP_OUT, EP_IN = 0x01, 0x81
GET_CFG = 0x9408
PARAM = 0x06000010


class DevDesc(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("bcdUSB", C.c_uint16), ("bDeviceClass", C.c_uint8),
                ("bDeviceSubClass", C.c_uint8), ("bDeviceProtocol", C.c_uint8),
                ("bMaxPacketSize0", C.c_uint8), ("idVendor", C.c_uint16),
                ("idProduct", C.c_uint16), ("bcdDevice", C.c_uint16),
                ("iManufacturer", C.c_uint8), ("iProduct", C.c_uint8),
                ("iSerialNumber", C.c_uint8), ("bNumConfigurations", C.c_uint8)]


def load():
    for n in ("/tmp/libusb-inst/lib/libusb-1.0.0.dylib",
              "/opt/homebrew/lib/libusb-1.0.0.dylib",
              "/usr/local/lib/libusb-1.0.0.dylib",
              "libusb-1.0.dylib", "libusb-1.0.so.0", "libusb-1.0.so"):
        try:
            return C.CDLL(n)
        except OSError:
            continue
    raise SystemExit("找不到 libusb")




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

class Ptp:
    def __init__(self):
        self.l = load()
        _declare(self.l)
        ctx = C.c_void_p(); self.l.libusb_init(C.byref(ctx))
        lst = C.POINTER(C.c_void_p)(); n = self.l.libusb_get_device_list(ctx, C.byref(lst))
        dev = None
        for i in range(n):
            d = DevDesc(); self.l.libusb_get_device_descriptor(lst[i], C.byref(d))
            if d.idVendor == VID and d.idProduct == PID:
                dev = lst[i]; break
        if not dev:
            raise SystemExit(f"{VID:04X}:{PID:04X} 不在（需正常模式 + PC(Tether)）")
        self.h = C.c_void_p()
        self.l.libusb_open(dev, C.byref(self.h))
        self.l.libusb_set_auto_detach_kernel_driver(self.h, 1)
        self.l.libusb_claim_interface(self.h, 0)
        self.tid = 1

    def close(self):
        self.l.libusb_release_interface(self.h, 0)
        self.l.libusb_close(self.h)

    def _out(self, data):
        b = (C.c_ubyte * len(data)).from_buffer_copy(data); g = C.c_int()
        return self.l.libusb_bulk_transfer(self.h, EP_OUT, b, len(data), C.byref(g), 2500)

    def _in(self, n, tmo=1500):
        b = (C.c_ubyte * n)(); g = C.c_int()
        rc = self.l.libusb_bulk_transfer(self.h, EP_IN, b, n, C.byref(g), tmo)
        return rc, bytes(b[:g.value])

    def cmd(self, code, params=()):
        p = struct.pack("<IHHI", 12 + 4 * len(params), 1, code, self.tid)
        self.tid += 1
        for x in params:
            p += struct.pack("<I", x)
        rc = self._out(p)
        if rc != 0:
            return None, b""
        data = b""
        for _ in range(4):
            rc, rx = self._in(65536)
            if rc != 0:
                break
            if len(rx) < 12:
                break
            ln, typ = struct.unpack_from("<IH", rx, 0)
            if typ == 2:
                data += rx[12:12 + ln - 12]
                continue
            if typ == 3:
                return struct.unpack_from("<H", rx, 6)[0], data
            break
        return None, data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="quality_capture.bin")
    ap.add_argument("--parse", action="store_true")
    a = ap.parse_args()
    p = Ptp()
    try:
        rc, _ = p.cmd(0x1001)                     # GetDeviceInfo（不需要会话）
        rc2, data = p.cmd(GET_CFG, (PARAM,))
        print(f"0x9408[0x{PARAM:08X}] rc={rc2 if rc2 is None else hex(rc2)} 数据 {len(data)} B")
        open(a.out, "wb").write(data)
        print("已保存", a.out)
    finally:
        p.close()
    if a.parse:
        sys.path.insert(0, __import__("os").path.dirname(__file__))
        import quality_table
        t = quality_table.parse(open(a.out, "rb").read())
        print(f"count={t['count']} stride={t['stride']}")
        for r in t["rows"]:
            print(f"  #{r['idx']:2d} qid={r['qid']:5d} fps={r['fps']:7.2f} "
                  f"res={r['res']:3d} flags={r['flags']:#06x} {r['mbps']:4d}Mbps")


if __name__ == "__main__":
    main()
