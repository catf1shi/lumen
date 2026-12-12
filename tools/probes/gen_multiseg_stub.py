#!/usr/bin/env python3
"""Generate the s5m2 multi-segment EL3 DRAM-copy stub.

Background: docs/78 proved a single-segment stub works, but it only stages
27,648 B per SMC because it targets one SRAM hole.  docs/78 §6 planned a
"copy all five holes in one SMC" version and never built it.

This generator emits that stub.  It copies a fixed 67,584 bytes from a 64-bit
source address into the five verified-free SRAM holes, in order, driven by a
table so the host can reassemble by concatenation.

Mailbox (0x0820C600):
    +0x00  u64  source physical address (36-bit DRAM: 0x4_xxxxxxxx)
    +0x08  u32  length  (ignored; the stub always copies SEG_TOTAL bytes)
    +0x0C  u32  status  (host writes 1; stub sets 2 when done)

The stub is installed at 0x0820C580 (inside the 724-byte zero padding below
the SMC vector table) and invoked by redirecting the BL at 0x0820CC2C from
0xFC64 (bl 0x0820BDBC) to 0xFE55 (bl 0x0820C580).

Usage:
    gen_multiseg_stub.py <out.bin> [--elf out.elf]
"""
import argparse
import struct

STUB_BASE = 0x0820C580
RETURN_TO = 0x0820BDBC          # original BL target in the SMC dispatcher
MAILBOX = 0x0820C700   # moved from 0x0820C600: the segment table would overlap it

# Verified-free SRAM holes (docs/78 §6); order defines reassembly order.
SEGMENTS_ALL = [
    (0x08215400, 27648),
    (0x0821E800,  4096),
    (0x08400800, 13312),
    (0x08405000, 11264),
    (0x08409000, 11264),
]

# --single: 只用 0x08215400 —— docs/78 唯一做过「写入并读回」验证的区域。
# 其余四个只被读成过零，写它们会在 docs/85 记录的事故里把相机弄得剧烈震动。
SEGMENTS_SAFE = [(0x08215400, 27648)]

SEGMENTS = SEGMENTS_ALL
SEG_TOTAL = sum(size for _, size in SEGMENTS)

assert SEG_TOTAL == 67584, SEG_TOTAL


# ---- instruction encoders ------------------------------------------------
def ldr_x_literal(rt, offset):
    """LDR Xt, [PC + offset]"""
    assert offset % 4 == 0
    return 0x58000000 | (((offset >> 2) & 0x7FFFF) << 5) | rt


def ldr_x_imm(rt, rn, off):
    assert off % 8 == 0
    return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt


def ldr_w_imm(rt, rn, off):
    assert off % 4 == 0
    return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt


def str_w_imm(rt, rn, off):
    assert off % 4 == 0
    return 0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt


def movz_w(rd, imm16):
    return 0x52800000 | (imm16 << 5) | rd


def subs_w_imm(rd_wzr, rn, imm12):
    return 0x71000000 | (imm12 << 10) | (rn << 5) | rd_wzr


def add_x_imm(rd, rn, imm12):
    return 0x91000000 | (imm12 << 10) | (rn << 5) | rd


def b_imm(offset):
    assert offset % 4 == 0
    return 0x14000000 | ((offset >> 2) & 0x3FFFFFF)


def b_cond(cond, offset):
    assert offset % 4 == 0
    imm19 = (offset >> 2) & 0x7FFFF
    return 0x54000000 | (imm19 << 5) | cond


NE = 0x1
EQ = 0x0


def build():
    """Two-pass: emit with placeholders, then resolve branches/literals."""
    ins = []
    labels = {}
    fixups = []          # (index, kind, name)

    def emit(word, label=None):
        if label:
            labels[label] = len(ins)
        ins.append(word)

    # --- prologue
    emit(0, 'start')                    # LDR x16, mbx_lit      (fixup)
    fixups.append((len(ins) - 1, 'lit_x', 'mbx_lit', 16))
    emit(ldr_w_imm(17, 16, 0x0C))       # ldr w17, [x16, #12]
    emit(subs_w_imm(31, 17, 1))         # cmp w17, #1
    emit(0, 'done_patch')               # b.ne done            (fixup)
    fixups.append((len(ins) - 1, 'bcond', 'done', NE))

    emit(ldr_x_imm(1, 16, 0x00))        # ldr x1, [x16]         ; src
    emit(0)                             # LDR x5, tbl_lit      (fixup)
    fixups.append((len(ins) - 1, 'lit_x', 'tbl_lit', 5))
    emit(movz_w(6, len(SEGMENTS)))      # mov w6, #5

    # --- outer: per segment
    emit(0, 'outer')                    # ldr x3, [x5]          (plain, no label)
    ins[-1] = ldr_x_imm(3, 5, 0x00)     # ldr x3, [x5]          ; dst
    emit(ldr_w_imm(7, 5, 0x08))         # ldr w7, [x5, #8]      ; size
    emit(add_x_imm(5, 5, 16))           # add x5, x5, #16

    # --- inner: byte-quad copy
    emit(ldr_w_imm(4, 1, 0x00), 'inner')  # ldr w4, [x1]
    ins[-1] = 0xB9400024                  # ensure ldr w4,[x1]
    emit(str_w_imm(4, 3, 0x00))         # str w4, [x3]
    emit(add_x_imm(1, 1, 4))            # add x1, x1, #4
    emit(add_x_imm(3, 3, 4))            # add x3, x3, #4
    emit(subs_w_imm(7, 7, 4))           # subs w7, w7, #4
    emit(0)                             # b.ne inner           (fixup)
    fixups.append((len(ins) - 1, 'bcond', 'inner', NE))

    emit(subs_w_imm(6, 6, 1))           # subs w6, w6, #1
    emit(0)                             # b.ne outer           (fixup)
    fixups.append((len(ins) - 1, 'bcond', 'outer', NE))

    # --- success
    emit(movz_w(17, 2))                 # mov w17, #2
    emit(str_w_imm(17, 16, 0x0C))       # str w17, [x16, #12]

    # --- done
    emit(0, 'done')                     # b <return>           (fixup)
    fixups.append((len(ins) - 1, 'b', 'return'))

    # --- literals (8-byte aligned)
    while len(ins) % 2:
        emit(0xD503201F)                # nop
    labels['mbx_lit'] = len(ins)
    emit(MAILBOX & 0xFFFFFFFF)
    emit(MAILBOX >> 32)

    labels['tbl_lit'] = len(ins)
    tbl_index = len(ins)
    for _ in SEGMENTS:
        emit(0)
        emit(0)

    # segment table data
    tbl = b"".join(struct.pack("<QQ", addr, size) for addr, size in SEGMENTS)
    assert len(tbl) == len(SEGMENTS) * 16

    # resolve ('return' is an absolute branch out of the stub, handled below)
    for fx in fixups:
        idx, kind, name = fx[0], fx[1], fx[2]
        if name == 'return':
            continue
        if kind == 'lit_x':
            # LDR (literal): offset relative to the instruction itself
            off = (labels[name] * 4) - (idx * 4)
            ins[idx] = ldr_x_literal(fx[3], off)
        elif kind == 'bcond':
            off = (labels[name] - idx) * 4
            ins[idx] = b_cond(fx[3], off)
        elif kind == 'b':
            off = (labels[name] - idx) * 4
            ins[idx] = b_imm(off)
        else:
            raise AssertionError(kind)

    # 'return' is not a stub label: it is an absolute branch out of the stub
    ret_idx = labels['done']
    ins[ret_idx] = b_imm(RETURN_TO - (STUB_BASE + ret_idx * 4))

    code = b"".join(struct.pack("<I", w) for w in ins)
    blob = code[:tbl_index * 4] + tbl + code[tbl_index * 4 + len(tbl):]
    return blob, ins, tbl_index


def write_elf(path, blob):
    shstr = b"\x00.text\x00.shstrtab\x00"
    do = 120
    so = do + len(blob)
    sho = so + len(shstr)
    eh = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    eh += struct.pack("<HHI", 2, 0xB7, 0)
    eh += struct.pack("<Q", STUB_BASE)
    eh += struct.pack("<Q", 64)
    eh += struct.pack("<Q", sho)
    eh += struct.pack("<I", 0)
    eh += struct.pack("<H", 64) + struct.pack("<H", 56) + struct.pack("<H", 1)
    eh += struct.pack("<H", 64) + struct.pack("<H", 3) + struct.pack("<H", 2)
    ph = struct.pack("<IIQQQQQQ", 1, 5, do, STUB_BASE, STUB_BASE,
                     len(blob), len(blob), 0x1000)
    sh0 = b"\x00" * 64
    sh1 = struct.pack("<IIQQQQIIQQ", 1, 1, 6, STUB_BASE, do, len(blob), 0, 0, 4, 0)
    sh2 = struct.pack("<IIQQQQIIQQ", 7, 3, 0, 0, so, len(shstr), 0, 0, 1, 0)
    open(path, "wb").write(bytes(eh + ph) + blob + shstr + sh0 + sh1 + sh2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--elf", default=None)
    ap.add_argument("--single", action="store_true",
                    help="只用 0x08215400（已验证可写），27,648 B/次")
    a = ap.parse_args()

    if a.single:
        globals()['SEGMENTS'] = SEGMENTS_SAFE
        globals()['SEG_TOTAL'] = sum(s for _, s in SEGMENTS_SAFE)

    blob, ins, tbl_index = build()
    open(a.out, "wb").write(blob)
    print(f"stub: {len(blob)} bytes, {len(ins)} instructions")
    print(f"  base           0x{STUB_BASE:08X}")
    print(f"  mailbox        0x{MAILBOX:08X}")
    print(f"  returns to     0x{RETURN_TO:08X}")
    print(f"  copies         {SEG_TOTAL} bytes per invocation")
    print(f"  segments:")
    for addr, size in SEGMENTS:
        print(f"    0x{addr:08X}  {size:6d} B")
    print(f"  slots used: {len(ins)} x 4 B = {len(ins)*4} B "
          f"(padding budget 0x0820C580..0x0820C800 = 640 B)")
    if len(blob) > 640:
        raise SystemExit("ERROR: stub does not fit in the zero padding")
    if a.elf:
        write_elf(a.elf, blob)
        print(f"elf: {a.elf}")
