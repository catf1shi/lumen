#!/usr/bin/env python3
"""Fast DRAM dump for the S5M2 via an EL3 stub + 0x5C block reads.

Why this exists
---------------
docs/55 established that 0x5C only addresses the low 4 GB, so it cannot read
DRAM at 0x4_xxxxxxxx.  docs/78 then proved an EL3 stub can copy DRAM into the
on-chip SRAM, and §6 planned a version that fills all five free SRAM holes in
one SMC (67,584 B per trigger) so the host can read them back with 0x5C at
537 KB/s instead of 0x9B at 770 B/s.

That stub is `tools/probes/gen_multiseg_stub.py`; this script drives it.

Per round
---------
    host: write mailbox {src, len, status=1}
    host: patch the SMC dispatcher BL  (0x97FFFC64 -> 0x97FFFE55)
    you : take one photo (this is what makes the camera raise an SMC)
    host: wait for mailbox status == 2
    host: read the five SRAM holes with 0x5C and append
    host: restore the BL (0x97FFFC64)

The kernel lives at 0x4_00200000 and is 5,625,856 bytes -> 84 rounds.

Usage
-----
    tools/probes/dump_kernel_el3.py research/artifacts/ram/kernel_gz.bin [--resume] [--rounds N]

The camera must be in service mode (USB 04DA:2370).  Do NOT click "playback"
while in service mode: that reboots the camera and clears SRAM.
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ram_read as R  # noqa: E402

STUB_BASE = 0x0820C580
MAILBOX = 0x0820C700
BL_ADDR = 0x0820CC2C
BL_ORIG = 0x97FFFC64          # bl 0x0820BDBC
BL_STUB = 0x97FFFE55          # bl 0x0820C580
CHUNK = 67584                 # sum of the five SRAM holes

SEGMENTS = [
    (0x08215400, 27648),
    (0x0821E800, 4096),
    (0x08400800, 13312),
    (0x08405000, 11264),
    (0x08409000, 11264),
]

# DRAM target for the camera's compressed kernel (docs/84)
KERNEL_ADDR = 0x4_00200000
KERNEL_LEN = 5_625_856


class Svc9c:
    """0x9C 32-bit write / 0x9B 32-bit read / 0x5C 1 KiB block read."""

    def __init__(self, delay=0.002):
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
        return sum(f[1:-2]) & 0xFF

    def _frame9c(self, op, addr, value):
        f = bytearray(16)
        f[0] = 0x08
        f[2] = 0xFF
        f[3] = op
        struct.pack_into("<I", f, 4, addr)
        struct.pack_into("<I", f, 8, value)
        f[14] = self._ck(f)
        f[15] = 0
        return bytes(f)

    def write32(self, addr, value):
        self.s._ctrl(0)
        self.s._wr(self._frame9c(0x9C, addr, value))
        self.s._ctrl(1)
        rc, k = self.s._rd(1, 800)
        self.s._ctrl(1)
        rx = self.s._rd(16, 800)[1]
        if len(rx) != 16:
            return False
        return rx[4] == 0x00          # rx[3] is the opcode echo, rx[4] is status

    def read32(self, addr):
        self.s._ctrl(0)
        self.s._wr(self._frame9c(0x9B, addr, 0))
        self.s._ctrl(1)
        self.s._rd(1, 800)
        self.s._ctrl(1)
        rx = self.s._rd(16, 800)[1]
        if len(rx) != 16:
            return None
        return struct.unpack_from("<I", rx, 4)[0]

    def read1k(self, addr):
        f = bytearray(1030)
        f[0] = 1
        f[2] = 0xFF
        f[3] = 0x5C
        struct.pack_into("<I", f, 4, addr)
        struct.pack_into("<I", f, 8, addr + 1024)
        f[1028] = self._ck(f)
        f[1029] = 0
        self.s._ctrl(0)
        self.s._wr(bytes(f))
        self.s._ctrl(1)
        self.s._rd(1, 800)
        self.s._ctrl(1)
        rx = self.s._rd(1030, 1500)[1]
        return rx[4:1028] if len(rx) == 1030 else None

    def read_block(self, addr, length):
        out = bytearray()
        for off in range(0, length, 1024):
            blk = self.read1k(addr + off)
            if blk is None:
                # short tail: read the remainder through 0x5B word reads
                for k in range(0, min(1024, length - off), 4):
                    v = self.read32(addr + off + k)
                    if v is None:
                        return None
                    out += struct.pack("<I", v)
                break
            out += blk
        return bytes(out[:length])


def load_stub():
    bin_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "work", "stub_multiseg.bin")
    if not os.path.exists(bin_path):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import gen_multiseg_stub as G
        blob, _, _ = G.build()
        os.makedirs(os.path.dirname(bin_path), exist_ok=True)
        open(bin_path, "wb").write(blob)
        return bin_path, blob
    return bin_path, open(bin_path, "rb").read()


def install_stub(svc, blob):
    print(f"installing {len(blob)}-byte stub at 0x{STUB_BASE:08X}")
    # write 32-bit words
    for off in range(0, len(blob), 4):
        word = struct.unpack_from("<I", blob + b"\x00" * 4, off)[0]
        if not svc.write32(STUB_BASE + off, word):
            print(f"  write failed at +0x{off:X}")
            return False
    # verify by reading back
    for off in range(0, len(blob), 4):
        want = struct.unpack_from("<I", blob, off)[0]
        got = svc.read32(STUB_BASE + off)
        if got != want:
            print(f"  verify failed at +0x{off:X}: want 0x{want:08X} got "
                  f"{('0x%08X' % got) if got is not None else 'None'}")
            return False
    print("  stub verified")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--rounds", type=int, default=None)
    ap.add_argument("--addr", type=lambda x: int(x, 0), default=KERNEL_ADDR)
    ap.add_argument("--len", type=lambda x: int(x, 0), default=KERNEL_LEN)
    ap.add_argument("--pause", action="store_true", default=True,
                    help="wait for Enter before each photo (default on)")
    a = ap.parse_args()

    _, blob = load_stub()
    n_rounds = (a.len + CHUNK - 1) // CHUNK
    if a.rounds:
        n_rounds = min(n_rounds, a.rounds)

    start_round = 0
    state_path = a.out + ".state"
    if a.resume and os.path.exists(state_path):
        start_round = int(open(state_path).read().strip())
        print(f"resuming at round {start_round}/{n_rounds}")

    svc = Svc9c()
    try:
        # checks
        cur = svc.read32(BL_ADDR)
        print(f"BL word at 0x{BL_ADDR:08X} = "
              f"{('0x%08X' % cur) if cur is not None else 'None'}")
        if cur != BL_ORIG:
            print("ERROR: unexpected value; expected the original BL "
                  f"0x{BL_ORIG:08X}. Aborting so nothing is left patched.")
            return 1

        if not install_stub(svc, blob):
            return 1

        out = bytearray()
        if start_round and os.path.exists(a.out):
            out = bytearray(open(a.out, "rb").read())
            print(f"existing data: {len(out)} bytes")

        for r in range(start_round, n_rounds):
            src = a.addr + r * CHUNK
            remain = a.len - r * CHUNK
            if remain <= 0:
                break
            print(f"\n--- round {r+1}/{n_rounds}  src=0x{src:X}  "
                  f"({len(out)}/{a.len} bytes) ---")

            if not svc.write32(MAILBOX + 0x00, src & 0xFFFFFFFF):
                print("mailbox src write failed"); break
            if not svc.write32(MAILBOX + 0x04, src >> 32):
                print("mailbox src hi write failed"); break
            if not svc.write32(MAILBOX + 0x08, CHUNK):
                print("mailbox len write failed"); break
            if not svc.write32(MAILBOX + 0x0C, 1):
                print("mailbox status write failed"); break

            if not svc.write32(BL_ADDR, BL_STUB):
                print("BL patch failed"); break

            print("  >>> TAKE A PHOTO NOW (single shot), then wait")
            input("  >>> press Enter AFTER the photo completed... ")

            ok = False
            for _ in range(20):
                time.sleep(0.5)
                st = svc.read32(MAILBOX + 0x0C)
                if st == 2:
                    ok = True
                    break
            svc.write32(BL_ADDR, BL_ORIG)
            if not ok:
                print("  stub did not complete (status != 2); BL restored")
                break

            chunk = b""
            for addr, size in SEGMENTS:
                part = svc.read_block(addr, size)
                if part is None:
                    print(f"  0x5C read failed at 0x{addr:08X}")
                    break
                chunk += part
            if len(chunk) != CHUNK:
                print(f"  short read: {len(chunk)}/{CHUNK}")
                break

            out += chunk[:remain]
            open(a.out, "wb").write(bytes(out))
            open(state_path, "w").write(str(r + 1))
            print(f"  got {len(out)}/{a.len} bytes "
                  f"({100*len(out)/a.len:.1f}%)")

        print(f"\nfinished: {len(out)} bytes -> {a.out}")
        return 0
    finally:
        # always leave the BL restored
        try:
            cur = svc.read32(BL_ADDR)
            if cur is not None and cur != BL_ORIG:
                svc.write32(BL_ADDR, BL_ORIG)
                print("BL restored on exit")
        except Exception:
            pass
        svc.close()


if __name__ == "__main__":
    sys.exit(main())
