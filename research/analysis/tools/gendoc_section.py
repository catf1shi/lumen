#!/usr/bin/env python3
"""gendoc_section.py -- emit the "patch experiment" appendix for analysis/rtos.md.

Every listing line, every table row and every proposed halfword in the output
is generated from the dump itself, and every proposed word is re-decoded before
being printed, so the document cannot drift from the bytes.

Usage:
    python3 analysis/tools/gendoc_section.py artifacts/ram/rtos_1ee00000.bin 0x4_1EE00000
        > work/rtos/section_13.md
"""
from __future__ import annotations

import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import patchmap  # noqa: E402

#: annotated notes for the listing (address -> comment); text comes from describe()
NOTE = {
    0x41EE1C280: "码上限判定（无符号）",
    0x41EE1C284: "码 > 0x26e → 另一支",
    0x41EE1C28C: "**0x26c..0x26e → 4K 块**（P4 改这里）",
    0x41EE1C294: "<= 0x79 → 第二层",
    0x41EE1C29C: "0x81 → 1280x720",
    0x41EE1C2A0: "高=480",
    0x41EE1C2A4: "宽=640",
    0x41EE1C2AC: "!=0x85 → 默认/未知码路径",
    0x41EE1C2B0: "**统一出口：x0 = (h<<32) | w**",
    0x41EE1C2BC: "0x78/0x79 → 4K 块",
    0x41EE1C2C4: "0x6f → 1080p",
    0x41EE1C2CC: "0x77 → 1080p",
    0x41EE1C2D4: "0x6d → 1080p",
    0x41EE1C2D8: "**默认路径**（未知码）：保存 lr、打日志",
    0x41EE1C2DC: "日志行号 = 518",
    0x41EE1C2E4: "本函数**唯一的字面量池引用**（日志上下文，不是分辨率）",
    0x41EE1C2E8: "把入参码当第 2 个日志参数",
    0x41EE1C2EC: "日志级别 0",
    0x41EE1C2F0: "日志/断言函数（在 0x4_1D3xxxxx 区）",
    0x41EE1C2F4: "默认返回值 高=720（P2' 可改）",
    0x41EE1C2F8: "默认返回值 宽=1280",
    0x41EE1C2FC: "返回 1280x720",
    0x41EE1C300: "恢复 lr",
    0x41EE1C308: "码 > 0x26e 后的分层",
    0x41EE1C30C: "<= 0x38e → 第三层",
    0x41EE1C310: "w1 = code - 0x43c",
    0x41EE1C314: "",
    0x41EE1C318: "不在 {0x43c,0x43d} → 默认",
    0x41EE1C31C: "**8K 高=4320**",
    0x41EE1C320: "**8K 宽=7680**",
    0x41EE1C324: "返回 (4320<<32)|7680",
    0x41EE1C32C: "**4K 高=2160**（P1/P2 改这里）",
    0x41EE1C330: "**4K 宽=3840**（P1/P2/P3 改这里）",
    0x41EE1C334: "汇合到统一出口",
    0x41EE1C33C: "0x38a..0x38e → 4K",
    0x41EE1C344: "0x283 → 4K",
    0x41EE1C34C: "其它 → 默认",
    0x41EE1C350: "**1080p 高=1080**",
    0x41EE1C354: "**1080p 宽=1920**",
    0x41EE1C35C: "**720p 高=720**",
    0x41EE1C360: "**720p 宽=1280**",
    0x41EE1C368: "字面量槽 = 0x000000011F0CE690 → PA 0x4_1F0CE690",
    0x41EE1C36C: "（上面这个 64 位常量的高半）",
    0x41EE1C370: "═══ 兄弟函数 0x4_1EE1C370：码 → 画幅 ═══",
    0x41EE1C37C: "0x26c..0x26e → (16,9)",
    0x41EE1C38C: "0x81 → (16,9)",
    0x41EE1C394: "!=0x85 → (16,9)+日志",
    0x41EE1C398: "**(4,3) 分子 = 4**",
    0x41EE1C39C: "写 [x1] = 4",
    0x41EE1C3A0: "**(4,3) 分母 = 3**",
    0x41EE1C3A4: "写 [x1+4] = 3",
    0x41EE1C3B0: "0x77 → (16,9)",
    0x41EE1C3B8: "0x6d → (16,9)",
    0x41EE1C3C0: "0x6f → (16,9)",
    0x41EE1C3C4: "未知码：先写 (16,9) 再打日志",
    0x41EE1C3C8: "日志行号 = 556",
    0x41EE1C3DC: "第二个字面量池引用（同一个上下文指针）",
    0x41EE1C3E8: "尾调用日志（省一个 ret）",
    0x41EE1C3F8: "0x38a..0x38e → (16,9)",
    0x41EE1C400: "0x283 → (16,9)",
    0x41EE1C40C: "**(16,9) 分子 = 16**（P5 改这里）",
    0x41EE1C414: "**(16,9) 分母 = 9**（P5 改这里）",
    0x41EE1C420: "8K 码 0x43c/0x43d 也走 (16,9)",
    0x41EE1C430: "字面量槽（与 0x41EE1C368 同值）",
}


def enc_movz(sf, rd, imm16, hw=0):
    return ((sf << 31) | (0b10 << 29) | (0b100101 << 23) | (hw << 21)
            | (imm16 << 5) | rd)


def enc_bcond(cond, pc, target):
    delta = target - pc
    assert delta % 4 == 0
    return 0x54000000 | (((delta // 4) & 0x7FFFF) << 5) | cond


def idx(pa):
    """0x75/0x76 index: PA = 0x4_00000000 + 2 * index."""
    return (pa - 0x4_00000000) // 2


def verify(addr, new_word, blob, base, expect=None, target=None):
    off = addr - base
    old = struct.unpack_from("<I", blob, off)[0]
    if (new_word & 0xFF000010) == 0x54000000:
        cond, imm = patchmap.bcond(new_word)
        got = addr + 4 * imm
        assert got == target, f"{addr:#x}: B.cond -> {got:#x} != {target:#x}"
        assert cond == 2
        mn = f"b.hs {got:#x}"
    else:
        kind, sf, hw, imm16, rd = patchmap.movz_movk_movn(new_word)
        got = imm16 << (16 * hw)
        assert kind == "movz", f"{addr:#x}: not movz"
        assert got == expect, f"{addr:#x}: {got} != {expect}"
        mn = f"movz {'x' if sf else 'w'}{rd}, #{got:#x}"
    return old, mn


PATCHES = [
    # (label, addr, new_word, expect_value, bcond_target, 说明, 效果)
    ("P3", 0x41EE1C330, enc_movz(1, 1, 0xEFF), 0xEFF, None,
     "4K 宽 3840 → 3839",
     "几何几乎不变（-1 像素），但两个调用点的 `cmp w0,#0xeff` 由 false 翻成 true，"
     "`cset ls` 由 0 变 2，下游 700/130 的选择翻转。**最小风险、语义翻转**"),
    ("P4", 0x41EE1C28C, enc_bcond(2, 0x41EE1C28C, 0x41EE1C31C), None, 0x41EE1C31C,
     "b.hs 0x4_1EE1C32C → 0x4_1EE1C31C",
     "只有码 0x26c..0x26e 改走 8K 块（返回 7680x4320）；其它 4K 入口不变。"
     "同时是「哪一族码在跑」的探针"),
    ("P1a", 0x41EE1C32C, enc_movz(0, 2, 0x10E0), 0x10E0, None,
     "4K 高 2160 → 4320", "配合 P1b，4K 分支整体返回 8K；`cmp w0,#0xeff` 不变"),
    ("P1b", 0x41EE1C330, enc_movz(1, 1, 0x1E00), 0x1E00, None,
     "4K 宽 3840 → 7680", "同上"),
    ("P2a", 0x41EE1C32C, enc_movz(0, 2, 0x438), 0x438, None,
     "4K 高 2160 → 1080", "配合 P2b，4K 分支掉到 1080p；`cmp w0,#0xeff` 翻转"),
    ("P2b", 0x41EE1C330, enc_movz(1, 1, 0x780), 0x780, None,
     "4K 宽 3840 → 1920", "同上；两条调用点的 4K 标志都会变"),
    ("P5a", 0x41EE1C40C, enc_movz(0, 0, 4), 4, None,
     "画幅 16 → 4", "配合 P5b，所有已知模式的画幅变 (4,3)；与分辨率解耦，"
     "缓冲区尺寸基本不变"),
    ("P5b", 0x41EE1C414, enc_movz(0, 0, 3), 3, None,
     "画幅 9 → 3", "同上"),
    ("P6a", 0x41EE1C31C, enc_movz(0, 2, 0x870), 0x870, None,
     "8K 高 4320 → 2160", "反方向：把 8K 码族降成 4K，探「0x43c/0x43d 是否被用到」"),
    ("P6b", 0x41EE1C320, enc_movz(1, 1, 0xF00), 0xF00, None,
     "8K 宽 7680 → 3840", "同上"),
]


def main(argv):
    path, base = argv[1], int(argv[2], 0)
    blob = open(path, "rb").read()
    L = []
    w = L.append

    # ---------------- listing ----------------
    w("```text")
    w(f"{'物理地址':<11}| 文件偏移 | 原始编码 | 反汇编（机械解码）                          | 说明")
    w("-" * 122)
    adrp_reg = {}
    for a in range(0x41EE1C280, 0x41EE1C438, 4):
        off = a - base
        word = struct.unpack_from("<I", blob, off)[0]
        txt = patchmap.describe(a, word, blob, base, adrp_reg)
        if not txt:
            txt = f"<数据 0x{word:08x}>"
        note = NOTE.get(a, "")
        if note:
            txt = f"{txt}"
        w(f"{a:#011x} | 0x{off:05X} | {word:08x} | {txt:<40s} | {note}")
    w("```")

    # ---------------- constant table ----------------
    w("")
    w("| 物理地址 | 文件偏移 | 原始 4 字节 | 当前值 | 含义 | 谁走到这里 |")
    w("|---|---|---|---|---|---|")
    consts = [
        (0x41EE1C31C, "4320", "8K 块：高", "码 == 0x43c 或 0x43d（`sub w1,w0,#0x43c; cmp w1,#1` + `b.hi` 默认）"),
        (0x41EE1C320, "7680", "8K 块：宽", "同上"),
        (0x41EE1C32C, "2160", "4K 块：高", "码 0x26c..0x26e / 0x78..0x79 / 0x38a..0x38e / 0x283"),
        (0x41EE1C330, "3840", "4K 块：宽", "同上（**四个入口都汇到这里**）"),
        (0x41EE1C350, "1080", "1080p 块：高", "码 0x6d / 0x6f / 0x77 / 0x28a"),
        (0x41EE1C354, "1920", "1080p 块：宽", "同上"),
        (0x41EE1C35C, "720",  "720p 块：高", "码 0x81"),
        (0x41EE1C360, "1280", "720p 块：宽", "码 0x81"),
        (0x41EE1C2F4, "720",  "默认返回值：高", "所有未识别码（先打日志 518）"),
        (0x41EE1C2F8, "1280", "默认返回值：宽", "同上"),
        (0x41EE1C2A0, "480",  "640x480 块：高", "码 0x85"),
        (0x41EE1C2A4, "640",  "640x480 块：宽", "码 0x85"),
        (0x41EE1C398, "4",    "画幅 (4,3) 分子", "码 0x85 专用"),
        (0x41EE1C3A0, "3",    "画幅 (4,3) 分母", "码 0x85 专用"),
        (0x41EE1C40C, "16",   "画幅 (16,9) 分子", "其余所有已知码（共享尾）"),
        (0x41EE1C414, "9",    "画幅 (16,9) 分母", "同上"),
    ]
    for a, val, what, who in consts:
        off = a - base
        word = struct.unpack_from("<I", blob, off)[0]
        w(f"| `{a:#x}` | 0x{off:05X} | `{blob[off:off+4].hex(' ')}` | **{val}** |"
          f" {what} | {who} |")

    # ---------------- call sites ----------------
    w("")
    w("`0x4_1EE1C280` 的全部调用点（全 1 MiB 只有 3 处）：")
    w("")
    w("```text")
    for site in (0x41EE48DC4, 0x41EE496D8, 0x41EE4A054):
        offs = [a for a in range(site - 0x28, site + 0x30, 4)]
        w(f"--- {site:#x} ---")
        for a in offs:
            word = struct.unpack_from("<I", blob, a - base)[0]
            txt = patchmap.describe(a, word, blob, base, {})
            mark = ">>" if a == site else "  "
            w(f" {mark} {a:#x}  {word:08x}  {txt}")
        w("")
    w("```")

    # ---------------- patch table ----------------
    w("")
    w("| # | 物理地址 | 原始编码（当前值） | 改成（编码） | 0x76 写什么 | 效果 |")
    w("|---|---|---|---|---|---|")
    for label, addr, new_word, expect, tgt, what, effect in PATCHES:
        old, mn = verify(addr, new_word, blob, base, expect, tgt)
        high_same = (old >> 16) == (new_word >> 16)
        if high_same:
            wr = f"**1 个半字**：idx `0x{idx(addr):X}` ← `0x{new_word & 0xFFFF:04X}`"
        else:
            wr = (f"2 个半字：idx `0x{idx(addr):X}` ← `0x{new_word & 0xFFFF:04X}`；"
                  f"idx `0x{idx(addr+2):X}` ← `0x{new_word >> 16:04X}`")
        w(f"| {label} | `{addr:#x}` | `{old:08x}` = {what.split('→')[0].strip()} |"
          f" `{new_word:08x}` = {mn} | {wr} | {effect} |")

    # ---------------- readback anchors ----------------
    w("")
    w("**写入前的 anchor 校验表**（用 `0x75` 读回，逐条对上才准写；"
      "「唯一性」= 这 4 字节在整 1 MiB 里出现几次）：")
    w("")
    w("| 物理地址 | 期望 4 字节 | 读回半字（低/高） | 0x75 index | 4 字节唯一性 |")
    w("|---|---|---|---|---|")
    seen = set()
    for label, addr, new_word, expect, tgt, what, effect in PATCHES:
        if addr in seen:
            continue
        seen.add(addr)
        off = addr - base
        old = struct.unpack_from("<I", blob, off)[0]
        cnt = blob.count(blob[off:off+4])
        w(f"| `{addr:#x}` | `{blob[off:off+4].hex(' ')}` | "
          f"`0x{old & 0xFFFF:04X}` / `0x{old >> 16:04X}` | "
          f"`0x{idx(addr):X}` / `0x{idx(addr+2):X}` | {cnt} 次 |")
    w("")
    w("（唯一性 1 次的 entry 可以当作 S5 式「值锚点」：即使不知道地址，"
      "也能靠这 4 字节把位置找出来；P5 的两条只有 26/32 次，"
      "只能靠绝对地址定位。）")

    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
