#!/usr/bin/env python3
"""patchmap.py -- byte-exact decoder for small A64 windows (patch planning).

Deliberately hand-decodes the instruction forms that matter here instead of
shelling out to a disassembler, so that the numbers used for a physical write
come from the bytes themselves and can be re-verified independently of
`llvm-objdump`.

It prints one line per 4-byte word:

    physical addr | file offset | raw word | decode | resolved literal slot

and `describe()` is imported by gendoc_section.py so the report and the tool can
never disagree.

Usage:
    python3 analysis/tools/patchmap.py artifacts/ram/rtos_1ee00000.bin \\
        0x4_1EE00000 0x4_1EE1C280 0x4_1EE1C440
"""
from __future__ import annotations

import struct
import sys

COND = ["eq", "ne", "hs", "lo", "mi", "pl", "vs", "vc",
        "hi", "ls", "ge", "lt", "gt", "le", "al", "nv"]


def sgn(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


# ---- field extractors -----------------------------------------------------

def movz_movk_movn(w):
    if (w & 0x1F800000) != 0x12800000:
        return None
    sf = (w >> 31) & 1
    opc = (w >> 29) & 3
    hw = (w >> 21) & 3
    imm16 = (w >> 5) & 0xFFFF
    rd = w & 0x1F
    return {0: "movn", 2: "movz", 3: "movk", 1: "mov?"}[opc], sf, hw, imm16, rd


def orr_shifted(w):
    if (w & 0x7F200000) != 0x2A000000:
        return None
    return ((w >> 31) & 1, (w >> 22) & 3, (w >> 16) & 0x1F,
            (w >> 10) & 0x3F, (w >> 5) & 0x1F, w & 0x1F)


def bcond(w):
    if (w & 0xFF000010) != 0x54000000:
        return None
    return w & 0xF, sgn((w >> 5) & 0x7FFFF, 19)


def b_uncond(w):
    if (w & 0xFC000000) != 0x14000000:
        return None
    return sgn(w & 0x03FFFFFF, 26)


def bl(w):
    if (w & 0xFC000000) != 0x94000000:
        return None
    return sgn(w & 0x03FFFFFF, 26)


def adrp(w):
    if (w & 0x9F000000) != 0x90000000:
        return None
    return w & 0x1F, sgn((((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 3), 21)


def ldr_unsigned(w):
    if (w & 0xFFC00000) not in (0xF9400000, 0xB9400000, 0x39400000,
                                0x79400000, 0xB9800000, 0xF9800000):
        return None
    return ((w >> 30) & 3, (w >> 10) & 0xFFF, (w >> 5) & 0x1F, w & 0x1F)


def ldr_st_imm9(w):
    if (w & 0xFFE00000) not in (0xF8400000, 0xF8000000):
        return None
    idx = (w >> 10) & 3
    if idx not in (1, 3):
        return None
    return ((w >> 30) & 3, bool(w & (1 << 22)), "post" if idx == 1 else "pre",
            sgn((w >> 12) & 0x1FF, 9), (w >> 5) & 0x1F, w & 0x1F)


def str_unsigned(w):
    if (w & 0xFFC00000) not in (0xB9000000, 0x39000000):
        return None
    return (w >> 30) & 3, (w >> 10) & 0xFFF, (w >> 5) & 0x1F, w & 0x1F


def addsubs_imm(w):
    if (w & 0x1F000000) != 0x11000000:
        return None
    return ((w >> 31) & 1, (w >> 30) & 1, (w >> 29) & 1,
            (w >> 22) & 3, (w >> 10) & 0xFFF, (w >> 5) & 0x1F, w & 0x1F)


SZ = {0: "b", 1: "h", 2: "w", 3: "x"}


# ---- one clean describe() used by every consumer ---------------------------

def describe(addr, w, blob=None, base=None, adrp_reg=None):
    """Return a human string for the word `w` at address `addr`."""
    m = movz_movk_movn(w)
    if m:
        kind, sf, hw, imm16, rd = m
        val = imm16 << (16 * hw)
        return (f"{kind} {'x' if sf else 'w'}{rd}, #{imm16:#x}, lsl #{16*hw}"
                f"   => {val:#x} ({val})")

    o = orr_shifted(w)
    if o:
        sf, shift, rm, imm6, rn, rd = o
        reg = "x" if sf else "w"
        sh = {0: "lsl", 1: "lsr", 2: "asr", 3: "ror"}[shift]
        if rn == 31 and imm6 == 0 and shift == 0:
            return f"mov {reg}{rd}, {reg}{rm}"
        if rn == 31:
            return f"{sh} {reg}{rd}, {reg}{rm}, #{imm6}"
        return f"orr x{rd}, x{rn}, x{rm}, {sh} #{imm6}   => (x{rm} << {imm6}) | x{rn}"

    bc = bcond(w)
    if bc:
        return f"b.{COND[bc[0]]} {addr + 4 * bc[1]:#x}"

    bp = b_uncond(w)
    if bp is not None:
        return f"b {addr + 4 * bp:#x}"

    blv = bl(w)
    if blv is not None:
        return f"bl {addr + 4 * blv:#x}"

    ad = adrp(w)
    if ad:
        rd, imm = ad
        page = ((addr >> 12) << 12) + (imm << 12)
        if adrp_reg is not None:
            adrp_reg[rd] = page
        return f"adrp x{rd}, {page:#x}"

    ld = ldr_unsigned(w)
    if ld:
        size, imm12, rn, rt = ld
        off = imm12 * (1 << size)
        s = f"ldr {SZ[size]}{rt}, [x{rn}, #{off:#x}]"
        if adrp_reg is not None and rn in adrp_reg:
            tgt = adrp_reg[rn] + off
            s += f"   -> 槽 {tgt:#x}"
            if blob is not None and base is not None and base <= tgt < base + len(blob):
                v = struct.unpack_from("<Q", blob, tgt - base)[0]
                s += f" = {v:#x}"
        return s

    st = str_unsigned(w)
    if st:
        size, imm12, rn, rt = st
        return f"str {SZ[size]}{rt}, [x{rn}, #{imm12 * (1 << size):#x}]"

    li = ldr_st_imm9(w)
    if li:
        size, is_load, mode, imm9, rn, rt = li
        rn_s = "sp" if rn == 31 else f"x{rn}"
        mn = "ldr" if is_load else "str"
        if mode == "post":
            return f"{mn} {SZ[size]}{rt}, [{rn_s}], #{imm9:#x}   ({mode}-index)"
        return f"{mn} {SZ[size]}{rt}, [{rn_s}, #{imm9:#x}]!   ({mode}-index)"

    asu = addsubs_imm(w)
    if asu:
        sf, op, sbit, shift, imm12, rn, rd = asu
        reg = "x" if sf else "w"
        imm = imm12 << (12 if shift else 0)
        if op == 1 and sbit == 1 and rd == 31:
            return f"cmp {reg}{rn}, #{imm:#x}"
        if op == 1 and sbit == 1:
            return f"subs {reg}{rd}, {reg}{rn}, #{imm:#x}"
        if op == 1 and sbit == 0:
            return f"sub {reg}{rd}, {reg}{rn}, #{imm:#x}"
        if op == 0 and sbit == 0:
            return f"add {reg}{rd}, {reg}{rn}, #{imm:#x}"
        return f"addsubs {reg}{rd}, {reg}{rn}, #{imm:#x} (s={sbit}, op={op})"

    if w == 0xD65F03C0:
        return "ret"
    return ""


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    lo, hi = int(argv[3], 0), int(argv[4], 0)
    blob = open(path, "rb").read()
    print(f"== {path}  base {base:#x}  range {lo:#x}..{hi:#x} ==")
    print(f"   file offset of {lo:#x} = 0x{lo-base:X}\n")
    adrp_reg = {}
    for a in range(lo, hi, 4):
        off = a - base
        if off < 0 or off + 4 > len(blob):
            print(f"{a:#x}: <past end of dump>")
            continue
        w = struct.unpack_from("<I", blob, off)[0]
        txt = describe(a, w, blob, base, adrp_reg)
        if txt:
            print(f"{a:#x}  off=0x{off:05X}  {w:08x}  {txt}")
        else:
            print(f"{a:#x}  off=0x{off:05X}  {w:08x}  <data>  "
                  f"halves low={w & 0xffff:#06x} high={w >> 16:#06x}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
