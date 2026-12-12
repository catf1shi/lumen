#!/usr/bin/env python3
"""S5M2 服务模式 RAM 读取工具（0x75 相对半字读）。

为什么要它：0x75 每次只读 2 字节，而且地址空间里**有洞**——读到未映射地址会
把 dispatcher 打挂，必须断电重启。所以长距离读取必须**可断点续读**。

用法：
    # 单点探测（最安全，用来找边界/验证地址）
    python3 tools/probes/ram_read.py probe 0x01B80000

    # 向下/向上逐格探测，遇到不可读立即停（判断区域边界）
    python3 tools/probes/ram_read.py boundary 0x01B80000 --dir down --steps 1,2,4,8,0x10

    # 连续读一段（撞洞会记录断点后退出）
    python3 tools/probes/ram_read.py dump 0x01B80000 0x1000 --out /tmp/ram_a.bin

    # 大步扫描（找特征）
    python3 tools/probes/ram_read.py scan 0x0 0x7FFFFFFF --step 0x8000 --match 03e0

断点文件：<out>.json —— 重启后加 --resume 继续。

风险提示：读到洞会让相机卡死（需断电重启）。工具会在 OUT 超时时立即停手。
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time

import ctypes as C

# 全局读间隔（秒）：某些固件在高频命令下会卡死，可用 --delay 放慢
READ_DELAY = 0.0
BURST = 0        # >0 时每读 BURST 次暂停 PAUSE 秒
PAUSE = 0.0
RECONNECT = True
AUTO_WAIT = False

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LIB_CANDIDATES = (
    "/tmp/libusb-inst/lib/libusb-1.0.0.dylib",
    os.path.join(_REPO, "vendor/local/libusb/libusb-1.0.0.dylib"),
    os.path.expanduser("~/lib/libusb-1.0.dylib"),
    os.path.expanduser("~/lib/libusb-1.0.0.dylib"),
    "/opt/homebrew/lib/libusb-1.0.0.dylib",
    "/opt/homebrew/opt/libusb/lib/libusb-1.0.0.dylib",
    "/usr/local/lib/libusb-1.0.0.dylib",
    "/usr/local/opt/libusb/lib/libusb-1.0.0.dylib",
    "libusb-1.0.dylib",
    "libusb-1.0.0.dylib",
    "libusb-1.0.so.0",
)


class DevDesc(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("bcdUSB", C.c_uint16), ("bDeviceClass", C.c_uint8),
                ("bDeviceSubClass", C.c_uint8), ("bDeviceProtocol", C.c_uint8),
                ("bMaxPacketSize0", C.c_uint8), ("idVendor", C.c_uint16),
                ("idProduct", C.c_uint16), ("bcdDevice", C.c_uint16),
                ("iManufacturer", C.c_uint8), ("iProduct", C.c_uint8),
                ("iSerialNumber", C.c_uint8), ("bNumConfigurations", C.c_uint8)]


def load():
    override = os.environ.get("S5M2_LIBUSB")
    if override:
        return C.CDLL(override)
    for n in LIB_CANDIDATES:
        try:
            return C.CDLL(n)
        except OSError:
            continue
    # 最后再问一次系统（Homebrew / 自定义 DYLD 路径都可能只有 find_library 认得）
    try:
        import ctypes.util

        found = ctypes.util.find_library("usb-1.0")
    except Exception:  # noqa: BLE001
        found = None
    if found:
        try:
            return C.CDLL(found)
        except OSError:
            pass
    raise SystemExit(
        "找不到 libusb\n"
        "  已尝试: " + "\n          ".join(LIB_CANDIDATES) + "\n"
        "  可设置环境变量 S5M2_LIBUSB=<path> 指定")


class Svc:
    PID = 0x2370

    def __init__(self):
        self.l = load()
        P = C.POINTER
        self.l.libusb_init.argtypes = [P(C.c_void_p)]
        self.l.libusb_get_device_list.argtypes = [C.c_void_p, P(P(C.c_void_p))]
        self.l.libusb_get_device_list.restype = C.c_ssize_t
        self.l.libusb_get_device_descriptor.argtypes = [C.c_void_p, P(DevDesc)]
        self.l.libusb_open.argtypes = [C.c_void_p, P(C.c_void_p)]
        self.l.libusb_set_auto_detach_kernel_driver.argtypes = [C.c_void_p, C.c_int]
        self.l.libusb_claim_interface.argtypes = [C.c_void_p, C.c_int]
        self.l.libusb_release_interface.argtypes = [C.c_void_p, C.c_int]
        self.l.libusb_close.argtypes = [C.c_void_p]
        self.l.libusb_exit.argtypes = [C.c_void_p]
        self.l.libusb_exit.restype = None
        self.l.libusb_bulk_transfer.argtypes = [C.c_void_p, C.c_ubyte, P(C.c_ubyte),
                                                C.c_int, P(C.c_int), C.c_uint]
        self.l.libusb_control_transfer.argtypes = [C.c_void_p, C.c_uint8, C.c_uint8,
                                                   C.c_uint16, C.c_uint16, P(C.c_ubyte),
                                                   C.c_uint16, C.c_uint]
        self.ctx = C.c_void_p(); self.l.libusb_init(C.byref(self.ctx))
        self.h = None
        self._open()
        self.dead = False

    def _close_handle(self):
        """安全关闭句柄（幂等）。"""
        if getattr(self, "h", None) is None:
            return
        try:
            self.l.libusb_release_interface(self.h, 0)
        except Exception:
            pass
        try:
            self.l.libusb_close(self.h)
        except Exception:
            pass
        self.h = None

    def _reinit_context(self):
        """macOS 上 libusb 不能 exit 后重新 init（返回 NULL）。
        因此这里只关闭句柄，靠外层 shell 循环重启进程来获得全新上下文。"""
        self._close_handle()

    def _open(self):
        P = C.POINTER
        lst = P(C.c_void_p)(); n = self.l.libusb_get_device_list(self.ctx, C.byref(lst))
        dev = None
        for i in range(n):
            d = DevDesc(); self.l.libusb_get_device_descriptor(lst[i], C.byref(d))
            if d.idVendor == 0x04DA and d.idProduct == self.PID:
                dev = lst[i]; break
        if not dev:
            raise SystemExit(f"{self.PID:#06x} 不在（需服务模式）")
        self.h = C.c_void_p()
        self.l.libusb_open(dev, C.byref(self.h))
        self.l.libusb_set_auto_detach_kernel_driver(self.h, 1)
        self.l.libusb_claim_interface(self.h, 0)

    def wait_for_device(self, timeout=1800, interval=1.0):
        """轮询等待拔插：每次尝试都重建 libusb 上下文，成功读通则返回 True。"""
        t0 = time.time()
        last_msg = 0.0
        attempt = 0
        while time.time() - t0 < timeout:
            attempt += 1
            self._reinit_context()
            try:
                self._open()
            except SystemExit:
                if time.time() - last_msg > 10:
                    print(f"  [等待] {time.time()-t0:4.0f}s：设备未出现（第 {attempt} 次扫描）", flush=True)
                    last_msg = time.time()
                time.sleep(interval)
                continue
            except Exception as e:
                if time.time() - last_msg > 10:
                    print(f"  [等待] {time.time()-t0:4.0f}s：打开异常 {e}", flush=True)
                    last_msg = time.time()
                time.sleep(interval)
                continue

            time.sleep(0.5)          # 设备刚枚举完，给它一点稳定时间
            try:
                self.drain()
                v, err = self._read75_once(0x01B80000)
            except Exception as e:
                v, err = None, str(e)
            if err is None:
                print(f"  [恢复] 设备已就绪（第 {attempt} 次尝试，{time.time()-t0:.1f}s，读到 {v:#06x}）", flush=True)
                self.dead = False
                return True
            if time.time() - last_msg > 10:
                print(f"  [等待] {time.time()-t0:4.0f}s：设备在但读不通（{err}）", flush=True)
                last_msg = time.time()
            time.sleep(interval)
        return False

    def reopen(self):
        """端点卡住时重开句柄（不 reset 设备，避免掉线）。"""
        try:
            self.l.libusb_release_interface(self.h, 0)
            self.l.libusb_close(self.h)
        except Exception:
            pass
        time.sleep(0.4)
        self._open()
        self.dead = False
        self.drain()

    def _ctrl(self, idx):
        return self.l.libusb_control_transfer(self.h, 0x40, 0x00, 0, idx, None, 0, 2000)

    def _rd(self, n, tmo=500):
        b = (C.c_ubyte * n)(); g = C.c_int()
        rc = self.l.libusb_bulk_transfer(self.h, 0x81, b, n, C.byref(g), tmo)
        return rc, bytes(b[:g.value])

    def _wr(self, data, tmo=800):
        b = (C.c_ubyte * len(data)).from_buffer_copy(data); g = C.c_int()
        return self.l.libusb_bulk_transfer(self.h, 0x01, b, len(data), C.byref(g), tmo)

    def drain(self):
        for _ in range(6):
            self._ctrl(1)
            rc, _ = self._rd(4096, 100)
            if rc != 0:
                break

    def read75(self, index, retries=3):
        """返回 (值, 错误)。瞬时错误（short-frame/no-kind）会重试，OUT 超时则判死。"""
        for attempt in range(retries):
            v, err = self._read75_once(index)
            if err is None or err == "OUT-timeout（dispatcher 可能已挂）":
                return v, err
            # 瞬时错误：直接重试同一条命令，不发 drain（drain 会打乱相机状态机）
            time.sleep(0.005)
        return v, err

    def _read75_once(self, index):
        if self.dead:
            return None, "dead"
        if READ_DELAY:
            time.sleep(READ_DELAY)
        f = bytearray(16); f[0] = 8; f[2] = 0xFF; f[3] = 0x75
        struct.pack_into("<I", f, 4, index & 0xFFFFFFFF)
        f[14] = sum(f[1:14]) & 0xFF; f[15] = 0
        self._ctrl(0)
        if self._wr(bytes(f)) != 0:
            self.dead = True
            return None, "OUT-timeout（dispatcher 可能已挂）"
        self._ctrl(1)
        for _ in range(30):
            rc, k = self._rd(1, 50)
            if len(k) == 1:
                break
        else:
            self.dead = True
            return None, "no-kind"
        if k != b"\x08":
            return None, f"kind={k.hex()}"
        self._ctrl(1)
        rc, rx = self._rd(16, 700)
        if len(rx) != 16:
            self.dead = True
            return None, "short-frame"
        return struct.unpack_from("<H", rx, 4)[0], None


def cmd_probe(s, idx):
    s.drain()
    v, err = s.read75(idx)
    print(f"idx {idx:#010x} → {'FAIL: ' + err if v is None else hex(v)}")


def cmd_boundary(s, idx, direction, steps):
    s.drain()
    v, err = s.read75(idx)
    print(f"基准 idx {idx:#010x} = {'FAIL: ' + err if v is None else hex(v)}")
    if v is None:
        return
    for st in steps:
        t = (idx - st) if direction == "down" else (idx + st)
        t &= 0xFFFFFFFF
        v2, err2 = s.read75(t)
        if v2 is None:
            print(f"  idx {t:#010x} ({direction} {st:#x}) → 不可读: {err2}")
            print("  ★ 这是区域边界")
            return
        print(f"  idx {t:#010x} ({direction} {st:#x}) → {v2:#06x}")


def cmd_dump(s, start, count, out, resume):
    jpath = out + ".json"
    done = 0
    buf = bytearray()
    if resume and os.path.exists(jpath) and os.path.exists(out):
        meta = json.load(open(jpath))
        done = meta.get("done", 0)
        buf = bytearray(open(out, "rb").read())
        print(f"续读：已有 {done} 个半字")
    s.drain()
    t0 = time.time()
    for k in range(done, count):
        if BURST and k > done and (k - done) % BURST == 0 and PAUSE:
            time.sleep(PAUSE)
        v, err = s.read75(start + k)
        if v is None and AUTO_WAIT:
            print(f"\n  第 {k} 个半字处卡住 —— 请拔插 USB 线（进程会自动等待）…", flush=True)
            if s.wait_for_device():
                print("  设备已恢复，继续读", flush=True)
                v, err = s.read75(start + k)
        if v is None and RECONNECT:
            try:
                s.reopen()
                v, err = s.read75(start + k)
            except SystemExit:
                raise
            except Exception as e:
                err = f"reopen 失败: {e}"
        if v is None:
            json.dump({"start": start, "done": k}, open(jpath, "w"))
            open(out, "wb").write(buf)
            print(f"\n在第 {k} 个半字处失败：{err}")
            print(f"已保存 {len(buf)} B 到 {out}")
            sys.exit(3)
        buf += struct.pack("<H", v)
        if (k + 1) % 256 == 0:
            dt = time.time() - t0
            print(f"  {k+1}/{count} ({100*(k+1)/count:.1f}%)  {len(buf)} B  {len(buf)/dt:.0f} B/s", flush=True)
            json.dump({"start": start, "done": k + 1}, open(jpath, "w"))
            open(out, "wb").write(buf)
    json.dump({"start": start, "done": count}, open(jpath, "w"))
    open(out, "wb").write(buf)
    print(f"完成：{len(buf)} B → {out}")


def cmd_scan(s, start, end, step, match):
    pat = int(match, 16) if match else None
    s.drain()
    t0 = time.time(); n = 0; hits = []
    idx = start
    while idx <= end:
        v, err = s.read75(idx)
        if v is None:
            print(f"\n在 idx {idx:#010x} 失败：{err}")
            break
        n += 1
        if pat is not None and v == pat:
            hits.append(idx)
            print(f"  ★ 命中 idx {idx:#010x} = {v:#06x}  (≈ 地址 base+{2*idx:#x})")
        if n % 512 == 0:
            dt = time.time() - t0
            print(f"  {n} 点  {n/dt:.0f}/s  当前 idx {idx:#010x}", flush=True)
        idx += step
    print(f"\n扫描结束：{n} 点，{time.time()-t0:.0f}s，命中 {len(hits)}")


def main():
    global READ_DELAY, BURST, PAUSE, AUTO_WAIT
    ap = argparse.ArgumentParser(description="S5M2 服务模式 RAM 读取（0x75）")
    ap.add_argument("--delay", type=float, default=0.0, help="每次读之后的延时（秒），放慢可避免固件卡死")
    ap.add_argument("--burst", type=int, default=0, help="每读 N 次暂停一次（配合 --pause）")
    ap.add_argument("--pause", type=float, default=0.0, help="突发之间的暂停秒数")
    ap.add_argument("--auto-wait", action="store_true", help="卡住后自动等待拔插并继续（配合 --resume）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("probe"); p1.add_argument("index", type=lambda x: int(x, 0))
    p2 = sub.add_parser("boundary")
    p2.add_argument("index", type=lambda x: int(x, 0))
    p2.add_argument("--dir", choices=["up", "down"], default="down")
    p2.add_argument("--steps", default="1,2,4,8,0x10,0x100,0x800")
    p3 = sub.add_parser("dump")
    p3.add_argument("start", type=lambda x: int(x, 0))
    p3.add_argument("count", type=lambda x: int(x, 0))
    p3.add_argument("--out", default="/tmp/ram.bin")
    p3.add_argument("--resume", action="store_true")
    p4 = sub.add_parser("scan")
    p4.add_argument("start", type=lambda x: int(x, 0))
    p4.add_argument("end", type=lambda x: int(x, 0))
    p4.add_argument("--step", type=lambda x: int(x, 0), default=0x8000)
    p4.add_argument("--match", default=None)
    a = ap.parse_args()
    READ_DELAY = a.delay
    BURST = a.burst
    PAUSE = a.pause
    AUTO_WAIT = a.auto_wait
    s = Svc()
    if a.cmd == "probe":
        cmd_probe(s, a.index)
    elif a.cmd == "boundary":
        cmd_boundary(s, a.index, a.dir, [int(x, 0) for x in a.steps.split(",")])
    elif a.cmd == "dump":
        cmd_dump(s, a.start, a.count, a.out, a.resume)
    elif a.cmd == "scan":
        cmd_scan(s, a.start, a.end, a.step, a.match)


if __name__ == "__main__":
    main()
