#!/usr/bin/env python3
"""Extract the S5M2 RTOS image from the decrypted `program` component.

`program` layout (verified against docs/84's storage table):

    +0x000  ~0x200   descriptor header; the first two words are 0x4_0F926000,
                     i.e. the RTOS load address
    +0x200  ...      the RTOS image itself, loaded at 0x4_0F926000

Two independent checks that +0x200 is right:

  * the first instruction is `mrs x0, MPIDR_EL1` (a0 00 38 d5), the classic
    SMP entry sequence
  * docs/84 records the RTOS entry as 0x4_0F938020 = 0x4_0F926000 + 0x12020,
    and the word there is exactly `b +0x50B70` (0x140142DC)

Usage:
    tools/extract_rtos.py /tmp/dec/all/program_21600.bin artifacts/ram/rtos_program.bin
"""
import hashlib
import os
import struct
import sys

RTOS_OFF = 0x200
RTOS_SIZE = 3369 * 512          # storage-table entry 0: sector 1, 3369 sectors
LOAD_ADDR = 0x4_0F926000
ENTRY = 0x4_0F938020
ENTRY_BRANCH = 0x140142DC        # b +0x50B70


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src, dst = sys.argv[1], sys.argv[2]
    d = open(src, "rb").read()

    hdr, = struct.unpack_from("<Q", d, 0)
    sec, cnt = struct.unpack_from("<II", d, 0x10)
    print(f"program      {len(d):,} bytes")
    print(f"table[0]     addr=0x{hdr:X} sector={sec} count={cnt} "
          f"({cnt * 512:,} bytes)")
    print(f"  load address {'✅' if hdr == LOAD_ADDR else '❌'}")
    print(f"  size         {'✅' if cnt * 512 == RTOS_SIZE else '❌'}")

    first = struct.unpack_from("<I", d, RTOS_OFF)[0]
    print(f"first insn   0x{first:08X}  {'✅ mrs x0, MPIDR_EL1' if first == 0xD53800A0 else '❌'}")

    eoff = RTOS_OFF + (ENTRY - LOAD_ADDR)
    word = struct.unpack_from("<I", d, eoff)[0]
    print(f"entry        +0x{eoff:X} = 0x{word:08X}  "
          f"{'✅ b +0x50B70' if word == ENTRY_BRANCH else '❌'}")

    if (hdr != LOAD_ADDR or cnt * 512 != RTOS_SIZE
            or first != 0xD53800A0 or word != ENTRY_BRANCH):
        print("refusing to extract: layout does not match")
        return 1

    img = d[RTOS_OFF:RTOS_OFF + RTOS_SIZE]
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    open(dst, "wb").write(img)
    print(f"\nwrote {dst}: {len(img):,} bytes, load at 0x{LOAD_ADDR:X}")
    print(f"  SHA-256 {hashlib.sha256(img).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
