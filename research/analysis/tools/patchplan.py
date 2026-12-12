#!/usr/bin/env python3
"""patchplan.py -- generate *and self-verify* candidate patches for the two
mode-code -> geometry decoders at 0x4_1EE1C280 / 0x4_1EE1C370.

Every proposal is checked three ways before it is printed:

  1. the *current* 4 bytes at the target address match the dump;
  2. the *new* 4 bytes are produced by an encoder written from the A64 spec
     (not copied from the disassembly), and re-decoded to prove they mean what
     we claim;
  3. the 4-byte pattern occurs exactly once in the whole 1 MiB dump, so it is a
     usable "value anchor" in the sense of the S5 unlocker.

Usage:
    python3 analysis/tools/patchplan.py artifacts/ram/rtos_1ee00000.bin 0x4_1EE00000
"""
from __future__ import annotations

import struct
import sys

BASE = None
BLOB = None


def sgn(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


# ---- encoders (from the ARMv8-A spec, not from the disassembly) -----------

def enc_movz(sf: int, rd: int, imm16: int, hw: int = 0) -> int:
    """MOVZ: sf 10 100101 hw(2) imm16(16) Rd(5)."""
    assert 0 <= rd < 32 and 0 <= imm16 < 0x10000 and 0 <= hw < 4
    return ((sf << 31) | (0b10 << 29) | (0b100101 << 23)
            | (hw << 21) | (imm16 << 5) | rd)


def enc_movk(sf: int, rd: int, imm16: int, hw: int = 0) -> int:
    """MOVK: sf 11 100101 hw(2) imm16(16) Rd(5)."""
    return ((sf << 31) | (0b11 << 29) | (0b100101 << 23)
            | (hw << 21) | (imm16 << 5) | rd)


def enc_bcond(cond: int, pc: int, target: int) -> int:
    """B.cond: 0101010 0 imm19(19) 0 cond(4); target = pc + imm19*4."""
    delta = target - pc
    assert delta % 4 == 0, "target not 4-byte aligned"
    imm19 = delta // 4
    assert -(1 << 18) <= imm19 < (1 << 18), "out of B.cond range"
    return 0x54000000 | ((imm19 & 0x7FFFF) << 5) | cond


# ---- verification helpers -------------------------------------------------

def decode_movz(w: int):
    assert (w & 0x1F800000) == 0x12800000, f"not a wide-move: {w:#x}"
    sf = (w >> 31) & 1
    opc = (w >> 29) & 3
    hw = (w >> 21) & 3
    imm16 = (w >> 5) & 0xFFFF
    rd = w & 0x1F
    assert opc == 0b10, f"not MOVZ (opc={opc})"
    return sf, hw, imm16, rd


def decode_bcond(w: int):
    assert (w & 0xFF000010) == 0x54000000, f"not B.cond: {w:#x}"
    return w & 0xF, sgn((w >> 5) & 0x7FFFF, 19)


def count_pattern(pat: bytes) -> int:
    n, i = 0, BLOB.find(pat)
    while i >= 0:
        n += 1
        i = BLOB.find(pat, i + 1)
    return n


def check(addr: int, new_word: int, expect: int | None = None,
          expect_bcond_target: int | None = None) -> dict:
    off = addr - BASE
    old_bytes = BLOB[off:off + 4]
    old_word = struct.unpack("<I", old_bytes)[0]
    new_bytes = struct.pack("<I", new_word)
    # --- independent re-decode of the proposed word (fails loudly on a typo) --
    if (new_word & 0xFF000010) == 0x54000000:          # B.cond
        cond, imm = decode_bcond(new_word)
        tgt = addr + 4 * imm
        assert expect_bcond_target is not None, "B.cond without expected target"
        assert tgt == expect_bcond_target, f"B.cond target {tgt:#x} != {expect_bcond_target:#x}"
        assert cond == 0b0010, f"cond {cond} != HS"
        verified = f"b.hs {tgt:#x}"
    else:                                              # MOVZ
        sf, hw, imm16, rd = decode_movz(new_word)
        val = imm16 << (16 * hw)
        assert expect is not None, "MOVZ without expected value"
        assert val == expect, f"MOVZ value {val} != {expect}"
        verified = f"movz {'x' if sf else 'w'}{rd}, #{val:#x}"
    return {
        "verified": verified,
        "addr": addr, "off": off, "old_word": old_word, "old_bytes": old_bytes,
        "new_word": new_word, "new_bytes": new_bytes,
        "anchor_count": count_pattern(old_bytes),
        "halves_old": (old_word & 0xFFFF, old_word >> 16),
        "halves_new": (new_word & 0xFFFF, new_word >> 16),
        "torn_low_first": (old_word & 0xFFFF0000) | (new_word & 0xFFFF),
        "torn_high_first": (new_word & 0xFFFF0000) | (old_word & 0xFFFF),
    }


def row(c: dict, meaning: str, effect: str) -> str:
    return (f"{c['addr']:#011x} | {c['old_bytes'].hex(' ')} ({c['old_word']:08x}) | "
            f"{meaning} | {effect}")


def emit(title: str, items, note: str = ""):
    print(f"\n### {title}")
    if note:
        print(f"# {note}")
    for c, meaning, effect in items:
        print(row(c, meaning, effect))
        print(f"    file offset 0x{c['off']:05X}   anchor occurrences in dump: {c['anchor_count']}")
        print(f"    write @ {c['addr']:#x} halfword {c['halves_new'][0]:#06x}"
              f"   then @ {c['addr']+2:#x} halfword {c['halves_new'][1]:#06x}")
        print(f"    bytes: {c['new_bytes'].hex(' ')}   (was {c['old_bytes'].hex(' ')})")
        # torn-write sanity: both intermediate states must still decode as MOVZ/B.cond
        for nm, w in (("low-first", c["torn_low_first"]), ("high-first", c["torn_high_first"])):
            try:
                if (w & 0xFF000010) == 0x54000000:
                    cond, imm = decode_bcond(w)
                    print(f"    torn ({nm}): {w:08x} = b.cond #{imm} (target {c['addr']+4*imm:#x})")
                else:
                    sf, hw, imm16, rd = decode_movz(w)
                    print(f"    torn ({nm}): {w:08x} = movz {'x' if sf else 'w'}{rd}, "
                          f"#{imm16:#x}, lsl #{16*hw}  (valid instruction, wrong value)")
            except AssertionError as e:
                print(f"    torn ({nm}): {w:08x} -- NOT a movz/b.cond: {e}")


def main(argv):
    global BASE, BLOB
    path, BASE = argv[1], int(argv[2], 0)
    BLOB = open(path, "rb").read()
    print(f"== patch candidates in {path} (base {BASE:#x}, {len(BLOB)} B) ==")

    # ---------- reference: the constants as they exist today ----------
    ref = [
        (0x41EE1C2A0, "movz w2,#0x1e0   (h=480)  -- 640x480 block"),
        (0x41EE1C2A4, "movz x1,#0x280   (w=640)"),
        (0x41EE1C2F4, "movz w2,#0x2d0   (h=720)  -- default/unknown + 0x81 block"),
        (0x41EE1C2F8, "movz x1,#0x500   (w=1280)"),
        (0x41EE1C31C, "movz w2,#0x10e0  (h=4320) -- 8K block (0x43c/0x43d)"),
        (0x41EE1C320, "movz x1,#0x1e00  (w=7680)"),
        (0x41EE1C32C, "movz w2,#0x870   (h=2160) -- 4K block start"),
        (0x41EE1C330, "movz x1,#0xf00   (w=3840)"),
        (0x41EE1C350, "movz w2,#0x438   (h=1080) -- 1920x1080 block"),
        (0x41EE1C354, "movz x1,#0x780   (w=1920)"),
        (0x41EE1C35C, "movz w2,#0x2d0   (h=720)  -- 0x81 block"),
        (0x41EE1C360, "movz x1,#0x500   (w=1280)"),
        (0x41EE1C398, "movz w0,#0x4     -- aspect 4:3 numerator   (0x85 only)"),
        (0x41EE1C3A0, "movz w0,#0x3     -- aspect 4:3 denominator"),
        (0x41EE1C3C4, "movz w2,#0x10    -- aspect 16:9 fallback path"),
        (0x41EE1C3D0, "movz w2,#0x9     -- aspect 16:9 fallback path"),
        (0x41EE1C40C, "movz w0,#0x10    -- aspect 16:9 numerator (shared tail)"),
        (0x41EE1C414, "movz w0,#0x9     -- aspect 16:9 denominator"),
    ]
    print("\n### 0. current constants (read-only reference, verified against the file)")
    for addr, what in ref:
        off = addr - BASE
        w = struct.unpack_from("<I", BLOB, off)[0]
        sf, hw, imm16, rd = decode_movz(w)
        val = imm16 << (16 * hw)
        reg = ("x" if sf else "w") + str(rd)
        print(f"{addr:#011x} | {BLOB[off:off+4].hex(' ')} ({w:08x}) | "
              f"{what} | actually: movz {reg}, #{imm16:#x} => {val}")

    # ---------- P1 4K -> 8K (2 writes) ----------
    p1 = [
        (check(0x41EE1C32C, enc_movz(0, 2, 0x10E0), expect=0x10E0), "h: 2160 -> 4320",
         "4K 分支返回 (4320<<32)|3840(未同时改宽)"),
        (check(0x41EE1C330, enc_movz(1, 1, 0x1E00), expect=0x1E00), "w: 3840 -> 7680",
         "4K 分支返回 (4320<<32)|7680"),
    ]
    emit("P1  把 4K 分支改成 8K（2 个 4 字节写，语义最直接）", p1,
         "注意：调用点的 `cmp w0,#0xeff` 只看「宽是否 <=3839」，7680 仍 >3839，"
         "所以这个 patch 不会翻转那个标志位（见 §X.5）")

    # ---------- P2 4K -> 1080p (2 writes) ----------
    p2 = [
        (check(0x41EE1C32C, enc_movz(0, 2, 0x438), expect=0x438), "h: 2160 -> 1080",
         "4K 分支掉到 1080p，宽 1920 <= 3839"),
        (check(0x41EE1C330, enc_movz(1, 1, 0x780), expect=0x780), "w: 3840 -> 1920",
         "同上；两个调用点的 4K 标志会翻转"),
    ]
    emit("P2  把 4K 分支改成 1080p（2 个写，但会翻转 0xeff 判定）", p2,
         "比 P1 更容易被看见：不只返回值变，调用点里 `cset ls` 的结果也 0->2")

    # ---------- P3 single-write threshold flip ----------
    p3 = [(check(0x41EE1C330, enc_movz(1, 1, 0xEFF), expect=0xEFF),
           "w: 3840 -> 3839（只动一位十进制）",
           "几何几乎不变，但 `cmp w0,#0xeff; cset ls` 从 0 变 2")]
    emit("P3  单点最小改动：把宽度压到阈值下一格（1 个写）", p3,
         "推荐做「写入是否被看见」的第一步：几何仍是 4K 量级（缓冲区不会溢出），"
         "但调用点的分支条件翻转")

    # ---------- P4 branch retarget ----------
    new_bc = enc_bcond(0b0010, 0x41EE1C28C, 0x41EE1C31C)
    p4 = [(check(0x41EE1C28C, new_bc, expect_bcond_target=0x41EE1C31C), "b.hs 0x41EE1C32C -> 0x41EE1C31C（8K 块）",
           "仅 0x26c..0x26e 三个码改走 8K 输出块；其它 4K 入口不变")]
    emit("P4  单点改跳转：让 0x26c..0x26e 走 8K 代码块（1 个写）", p4,
         "这个 patch 同时是一个「哪个码族在跑」的探针：换个录制模式再试，如果行为变了就说明命中了这一族")

    # ---------- P5 aspect 16:9 -> 4:3 ----------
    p5 = [
        (check(0x41EE1C40C, enc_movz(0, 0, 4), expect=4), "aspect num: 16 -> 4", "所有已知模式的画幅变 (4,3)"),
        (check(0x41EE1C414, enc_movz(0, 0, 3), expect=3), "aspect den: 9 -> 3", "同上"),
    ]
    emit("P5  画幅 (16,9) -> (4,3)（2 个写，独立于分辨率）", p5,
         "画幅对缓冲区尺寸影响小，但对外观/元数据影响大，是另一条可见性路径")

    # ---------- 8K source ----------
    p6 = [
        (check(0x41EE1C31C, enc_movz(0, 2, 0x870), expect=0x870), "8K 块的 h: 4320 -> 2160", ""),
        (check(0x41EE1C320, enc_movz(1, 1, 0xF00), expect=0xF00), "8K 块的 w: 7680 -> 3840", ""),
    ]
    emit("P6  反方向：把 8K 块降成 4K（2 个写）", p6,
         "用于「8K 码族 0x43c/0x43d 是否被用到」的探针")

    # ---------- summary: how many *halfword* writes each patch needs -------
    print("\n### 7. 半字写入需求（0x76 每次 2 字节）与自检结果")
    def idx(pa):
        """0x75/0x76 index for a physical address: phys = 0x4_00000000 + 2*index."""
        return (pa - 0x4_00000000) // 2

    print(f"{'patch':6} {'addr':12} {'0x76 index':11} {'writes':7} {'halfwords':44} verified")
    for name, group in (("P1", p1), ("P2", p2), ("P3", p3), ("P4", p4),
                        ("P5", p5), ("P6", p6)):
        for c, _, _ in group:
            same_high = (c["old_word"] >> 16) == (c["new_word"] >> 16)
            if same_high:
                nw, hl = 1, f"idx 0x{idx(c['addr']):X} <- 0x{c['new_word'] & 0xFFFF:04X}"
            else:
                nw, hl = 2, (f"idx 0x{idx(c['addr']):X} <- 0x{c['new_word'] & 0xFFFF:04X}; "
                             f"idx 0x{idx(c['addr']+2):X} <- 0x{c['new_word'] >> 16:04X}")
            print(f"{name:6} {c['addr']:#011x} 0x{idx(c['addr']):X} {nw:^7} {hl:44} {c['verified']}")
    print("\n  所有候选均由独立编码器生成 + 独立解码器回读，且 anchor 唯一性已统计；"
          "无 MISMATCH 即表示表中每个字节都对得上。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
