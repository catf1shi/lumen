#!/usr/bin/env python3
"""Minimal GDB remote-serial-protocol client, just enough to breakpoint a
guest PC and read registers.

Why this exists: `-d in_asm` only logs *translation*, not execution, and
`-dfilter` did not constrain the log as expected. Any conclusion about
control flow drawn from an in_asm sequence is therefore unsound. This talks
to QEMU's `-s` stub directly so a breakpoint means an actual execution stop.

Usage:

    tools/probes/rsp_probe.py --addr 0x10f988bbc --reads 3 --timeout 30

Prints, for each hit, the PC and the general-purpose registers that matter
for the MPIDR dispatch (x0, x1) plus the ARM64 registers needed to see which
exception level the core is in.
"""
import argparse
import socket
import struct
import sys
import time

REG_NAMES = ["x%d" % i for i in range(31)] + ["sp", "pc", "cpsr"]


class Rsp:
    def __init__(self, host, port, timeout=30.0):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)
        self.buf = b""

    def _recv_pkt(self):
        """Read one $...#xx packet, acking it."""
        while True:
            i = self.buf.find(b"$")
            if i < 0:
                self.buf += self.s.recv(65536)
                continue
            j = self.buf.find(b"#", i)
            if j < 0 or len(self.buf) < j + 3:
                self.buf += self.s.recv(65536)
                continue
            body = self.buf[i + 1:j]
            self.buf = self.buf[j + 3:]
            self.s.sendall(b"+")
            return body.decode("latin-1")

    def cmd(self, payload):
        data = payload.encode()
        ck = sum(data) & 0xFF
        self.s.sendall(b"$" + data + b"#" + ("%02x" % ck).encode())
        return self._recv_pkt()

    def read_regs(self):
        r = self.cmd("g")
        if r.startswith("E"):
            return None
        raw = bytes.fromhex(r)
        n = len(raw) // 8
        return {REG_NAMES[i] if i < len(REG_NAMES) else "r%d" % i:
                struct.unpack_from("<Q", raw, i * 8)[0] for i in range(n)}

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1234)
    ap.add_argument("--addr", required=True, type=lambda s: int(s, 0))
    ap.add_argument("--reads", type=int, default=1, help="hits to capture")
    ap.add_argument("--timeout", type=float, default=30.0)
    a = ap.parse_args()

    r = Rsp(a.host, a.port, a.timeout)
    try:
        hello = r.cmd("qSupported")
        print(f"  qSupported: {hello[:120]}")
        # 断点：Z0,addr,kind  (kind = 4 字节 ARM64 指令)
        # 枚举线程：SMP 下 Z0 只作用于「当前线程」，必须每核都下
        threads = []
        resp = r.cmd("qfThreadInfo")
        while resp and resp[0] == "m":
            for t in resp[1:].split(","):
                if t:
                    threads.append(t)
            resp = r.cmd("qsThreadInfo")
        print(f"  线程: {threads}")

        set_ok = 0
        for t in threads:
            h = r.cmd("Hg%s" % t)
            z = r.cmd("Z0,%x,4" % a.addr)
            if z == "OK":
                set_ok += 1
            else:
                print(f"    线程 {t}: Hg={h!r} Z0={z!r}")
        print(f"  断点下在 {set_ok}/{len(threads)} 个线程上")
        if set_ok == 0:
            print("  ✗ 断点被全部拒绝")
            return 1

        # Hc-1 = 后续继续/单步作用于全部线程（否则只恢复 CPU0）
        print(f"  Hc-1 -> {r.cmd('Hc-1')!r}")

        for hit in range(a.reads):
            r.cmd("vCont;c")
            regs = r.read_regs()
            if regs is None:
                print("  ✗ 读寄存器失败")
                return 1
            pc = regs.get("pc", 0)
            print(f"\n=== 命中 #{hit+1}  PC=0x{pc:016x} ===")
            for k in ("x0", "x1", "x2", "x3", "x16", "x17", "sp", "cpsr"):
                if k in regs:
                    print(f"    {k:<4} = 0x{regs[k]:016x}")
            if "cpsr" in regs:
                print(f"    M[3:0] = {regs['cpsr'] & 0xF} "
                      f"({'EL1h' if (regs['cpsr'] & 0xF) == 5 else 'EL1t' if (regs['cpsr'] & 0xF) == 4 else hex(regs['cpsr'] & 0xF)})")
        for t in threads:
            r.cmd("Hg%s" % t)
            r.cmd("z0,%x,4" % a.addr)
        return 0
    finally:
        r.close()


if __name__ == "__main__":
    sys.exit(main())
