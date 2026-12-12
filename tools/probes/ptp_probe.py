#!/usr/bin/env python3
"""S5M2 PTP 只读探针 —— 把相机里的录制质量表捞出来。

严格只读：本脚本只会发 3 个命令
    0x1002 OpenSession        （建立会话，标准）
    0x1001 GetDeviceInfo      （读型号/固件版本，标准）
    0x9408 [0x06000010]       （读录制配置+质量表，松下私有读命令）

绝不发送任何 Set/写命令（0x9108 等）。拔线即走，不改相机任何设置。

用法（需要 USB 权限，故用 sudo）：
    sudo -n /home/admin/.venvs/ptp/bin/python ptp_probe.py --out ./dump

输出：
    <out>/deviceinfo.bin     GetDeviceInfo 原始响应
    <out>/movcfg_06000010.bin 0x9408[0x06000010] 原始响应（2852 字节量级）
    <out>/quality_table.json  解析后的记录列表（若解析成功）
"""
import argparse
import json
import os
import struct
import sys
import time

try:
    import usb.core
    import usb.util
except ImportError:
    sys.exit("需要 pyusb：~/.venvs/ptp/bin/pip install pyusb")

VID_PANASONIC = 0x04DA
# 0x2382 = PTP/Tether, 0x2384 = Flow/LUMIX Lab, 其余为常见备选
CANDIDATE_PIDS = (0x2382, 0x2384, 0x2381, 0x2390)

PTP_CMD, PTP_DATA, PTP_RESP, PTP_EVENT = 1, 2, 3, 4
CHUNK = 512 * 1024


def find_device():
    for pid in CANDIDATE_PIDS:
        dev = usb.core.find(idVendor=VID_PANASONIC, idProduct=pid)
        if dev is not None:
            return dev, pid
    # 兜底：任何松下设备都列出来，方便人工判断
    found = [d for d in usb.core.find(find_all=True, idVendor=VID_PANASONIC)]
    if found:
        print("发现松下设备但 PID 不在预期列表：", [(hex(d.idProduct), d.product) for d in found])
    raise SystemExit(
        "未找到松下 PTP 设备。请确认：\n"
        "  1) 相机已用 USB 线连到本机\n"
        "  2) 相机菜单里 USB 连接方式设为 [PTP] / [PC(Tether)]（不是 存储/USB-SSD）\n"
        "  3) lsusb 能看到 04da:2382"
    )


class PtpSession:
    def __init__(self, dev):
        self.dev = dev
        self.tid = 1
        cfg = dev.get_active_configuration()
        self.ifaces = []
        # 遍历所有接口，找真正带 bulk 端点的那个（有些机型 interface 0 是别的）
        for intf in cfg:
            eps = list(intf)
            bulk_out = [e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT
                        and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK]
            bulk_in = [e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN
                       and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK]
            intr_in = [e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN
                       and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_INTR]
            self.ifaces.append((intf.bInterfaceNumber, len(bulk_out), len(bulk_in), len(intr_in),
                                [hex(e.bEndpointAddress) for e in eps]))
            if bulk_out and bulk_in and not getattr(self, "ep_out", None):
                self.ep_out, self.ep_in = bulk_out[0], bulk_in[0]
                self.ep_int = intr_in[0] if intr_in else None
                self.iface_num = intf.bInterfaceNumber
        if not getattr(self, "ep_out", None):
            raise SystemExit("接口里没找到 bulk 端点对，接口布局：%r" % (self.ifaces,))

    def describe(self):
        d = self.dev
        print(f"设备: {hex(d.idVendor)}:{hex(d.idProduct)}  "
              f"{getattr(d, 'manufacturer', '?')} / {getattr(d, 'product', '?')}")
        print(f"用接口 {self.iface_num}，bulk_out={hex(self.ep_out.bEndpointAddress)} "
              f"bulk_in={hex(self.ep_in.bEndpointAddress)}")
        print("所有接口 (num, #bulkout, #bulkin, #intrin, endpoints):")
        for i in self.ifaces:
            print("   ", i)

    def _send_cmd(self, code, params=()):
        params = list(params)
        body = struct.pack("<IHHI", 12 + 4 * len(params), PTP_CMD, code, self.tid)
        body += b"".join(struct.pack("<I", p & 0xFFFFFFFF) for p in params)
        self.ep_out.write(body, timeout=5000)
        self.tid = (self.tid + 1) & 0xFFFFFFFF

    def _read_container_head(self):
        raw = bytes(self.ep_in.read(CHUNK, timeout=15000))
        if len(raw) < 12:
            raise IOError("容器头太短: %r" % raw[:32])
        length, ctype, code, tid = struct.unpack("<IHHI", raw[:12])
        rest = raw[12:]
        while len(rest) + 12 < length:
            rest += bytes(self.ep_in.read(min(CHUNK, length - 12 - len(rest)), timeout=15000))
        return length, ctype, code, tid, rest[: max(0, length - 12)]

    def transaction(self, code, params=(), expect_data=False):
        self._send_cmd(code, params)
        data = b""
        if expect_data:
            length, ctype, dcode, tid, payload = self._read_container_head()
            if ctype != PTP_DATA:
                # 有的相机会直接给响应（错误），把这次当响应处理
                return dcode, b"", (ctype, dcode)
            data = payload
        length, ctype, rcode, tid, payload = self._read_container_head()
        return rcode, data, (ctype, length)


def parse_deviceinfo(raw):
    """宽松解析：提取所有 PTPString 与可打印串，够看型号和固件版本即可。"""
    out = {"strings": []}
    i = 0
    printable = bytearray()
    for b in raw:
        if 32 <= b < 127:
            printable.append(b)
        else:
            if len(printable) >= 4:
                out["strings"].append(printable.decode("ascii", "replace"))
            printable = bytearray()
    if len(printable) >= 4:
        out["strings"].append(printable.decode("ascii", "replace"))
    return out


def parse_quality_table(raw):
    """从 0x9408[0x06000010] 响应里切出 0x0600001A 的记录。

    先按 **S5M2 实测布局**（子标签 TLV + 6 字节头 count/stride/cur 均为 u16 + 18 B 记录）解析；
    解析不到再退回 S1M2 的 `114×24`（12 字节头）保守扫描。两种都失败就只保留原始字节。
    """
    # ---- S5M2 布局（docs/08，2026-11-22 实测）----
    try:
        import os as _os, sys as _sys
        _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
        import quality_table as _qt
        off, ln = _qt.find_table(raw)
        if off is not None:
            count, stride, cur = struct.unpack_from("<HHH", raw, off)
            if stride == 18 and 0 < count <= 256:
                recs = []
                body = raw[off + 6:off + ln]
                for n in range(count):
                    r = body[n * stride:(n + 1) * stride]
                    if len(r) < 18:
                        break
                    qid, fps, f46, res, flags, mbps = struct.unpack_from("<6H", r, 0)
                    recs.append({"index": n, "qid": qid, "fps": fps / 100.0,
                                 "res": res, "flags": flags, "mbps": mbps,
                                 "raw_hex": r.hex()})
                return {"raw_len": len(raw), "records": recs,
                        "note": f"S5M2 布局：count={count} stride={stride} cur={cur:#06x}"}
    except Exception as _e:
        pass

    result = {"raw_len": len(raw), "records": [], "note": ""}
    REC = 24
    # 已知 S1M2 V1.4 的 0x0600001A 头部：count(4) + stride(4) + current_id(4)
    for off in range(0, max(0, len(raw) - 12), 2):
        count, stride = struct.unpack("<II", raw[off:off + 8])
        if stride != REC:
            continue
        if not (60 <= count <= 400):
            continue
        start = off + 12
        if start + count * REC > len(raw):
            continue
        recs = []
        for n in range(count):
            r = raw[start + n * REC: start + (n + 1) * REC]
            recs.append({
                "index": n,
                "raw_hex": r.hex(),
                "u32": list(struct.unpack("<6I", r)),
            })
        result["records"] = recs
        result["note"] = f"在偏移 0x{off:x} 命中 {count} 条 x {stride}B"
        break
    if not result["records"]:
        result["note"] = "未命中已知布局 —— 只保存原始字节，待人工分析（不要当成空表）"
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="./dump")
    ap.add_argument("--skip-deviceinfo", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    dev, pid = find_device()
    print(f"找到设备 PID={hex(pid)}")
    try:
        dev.set_configuration()
    except Exception as e:
        print("set_configuration:", e)
    try:
        if dev.is_kernel_driver_active(0):
            dev.detach_kernel_driver(0)
            print("已 detach 内核驱动（interface 0）")
    except Exception:
        pass

    s = PtpSession(dev)
    s.describe()

    # 1) OpenSession
    rc, _, meta = s.transaction(0x1002, [1])
    print(f"OpenSession -> 0x{rc:04x} {meta}")

    # 2) GetDeviceInfo
    if not args.skip_deviceinfo:
        rc, data, meta = s.transaction(0x1001, [], expect_data=True)
        print(f"GetDeviceInfo -> 0x{rc:04x}, {len(data)} 字节")
        if data:
            p = os.path.join(args.out, "deviceinfo.bin")
            open(p, "wb").write(data)
            info = parse_deviceinfo(data)
            print("  可读串:", [x for x in info["strings"] if len(x) > 3][:15])

    # 3) 0x9408 [0x06000010] —— 核心：录制配置 + 质量表
    rc, data, meta = s.transaction(0x9408, [0x06000010], expect_data=True)
    print(f"0x9408[0x06000010] -> 0x{rc:04x}, {len(data)} 字节 {meta}")
    if data:
        p = os.path.join(args.out, "movcfg_06000010.bin")
        open(p, "wb").write(data)
        print(f"  原始响应已保存: {p}")
        table = parse_quality_table(data)
        open(os.path.join(args.out, "quality_table.json"), "w").write(
            json.dumps(table, ensure_ascii=False, indent=1))
        print(f"  {table['note']}")
        if table["records"]:
            print(f"  前 3 条: {[r['raw_hex'] for r in table['records'][:3]]}")

    # 4) 收尾：CloseSession（标准，无副作用）
    try:
        rc, _, _ = s.transaction(0x1003)
        print(f"CloseSession -> 0x{rc:04x}")
    except Exception as e:
        print("CloseSession 失败（不影响）:", e)

    usb.util.dispose_resources(dev)
    print("\n完成。全程只读，未修改相机任何设置。")


if __name__ == "__main__":
    main()
