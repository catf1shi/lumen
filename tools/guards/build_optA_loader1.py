#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_optA_loader1.py —— 生成 S5M2 V3.7 加固版 Option A loader1 防砖桩

基于官方 S5M2 V3.7 解密后的 `01_loader1.bin`（131,072 B，SHA-256 `f2fd6cd3...`），
仅改动两处：
  1. 入口 `0x08200000`（文件 `+0x800`）：`mov x0, xzr` → `b 0x08216000`（4 B）
  2. 空洞 `0x08216000..0x0821BFFF`（24 KiB 全零空洞）：
     写入按键检测汇编跳板 + Stage-2 自包含裸机 C `/SD.DAT` 加载器

支持热键模式（默认 `play-lvf` v7）：
  - `play-lvf`（v7 默认，纯自包含裸机 C 版：Core-0 专属 + 零 Mask Boot ROM 调用 + 零 NAND PHY/时钟触碰）：
    - 入口先读 `MPIDR_EL1` & 0x3：非 Core 0（唤醒从核 1/2/3）直接清零回跳 `0x08200004`，绝不误触发；
    - 先开 GPIO 时钟门控 `0x0D1520C0 = 0x2000`，先读外部上拉的 `Playback`（bit 7）：未按直接零延时走正常开机快路径；
    - 按住 `Playback` 后再对 `Fn2`（bit 0）/`LVF`（bit 3）开内部上拉、等待 `0x40000`（给拔电池冷启动电容充电），再 32 次采样校验 `cbz w1` + `tbz #0` + `Playback==0` + `LVF==0`；
    - 保持 `SCTLR_EL3` / `CPUECTLR_EL1` / `VBAR_EL3` 原样（`M=C=I=0` 非缓存一致），将放置在 `0x08216100` 的 Stage-2 裸机 C 加载器搬运至 SRAM `0x08400000` 并清零 `.bss`，切栈 `SP=0x0840F000`（`SPSel=1`），刷新 `ic iallu` 后跳入 `0x08400000`；
    - Stage-2（`tools/sd_recovery/optA_sd_loader.c`）全程**零调用 Mask Boot ROM `0x0000xxxx`**、**零修改 NAND PHY (`0x1BA0xxxx`)/NAND 时钟/USB/SPI/GIC**：依次尝试 Slot 1（`0x19820000`）与 Slot 2（`0x19824000`）3.3V VDD1/VOL 上电与 PIO SDHCI + FAT32 只读加载 `/SD.DAT`（<= 129,024 B）直写 `0x08200000`；
    - 找到 `/SD.DAT` 并校验首字后：关闭 SDHCI 与卡槽电源、掩码恢复 SD1/SD2 时钟（绝不改高 16 位）、刷 `ic iallu`、清零通用寄存器直跳 `0x08200000`；
    - 无卡或无 `/SD.DAT` 或任何错误：关闭 SDHCI 与卡槽电源、掩码恢复 SD1/SD2 时钟、清零通用寄存器无条件回退 `0x08200004` 原厂开机（Fail-Safe）。
  - `play-half`（v2 87 指令加固版 / `--legacy-80` 80 指令初版，保留历史基准）：
    - `0x0D15101C` bit 7 == 0（Playback）+ `0x0D151030` bit 2 == 0（Half-Shutter）。

用法：
  python3 tools/build_optA_loader1.py --selftest
  python3 tools/build_optA_loader1.py --out work/optA/loader1-optA-v7-lvf.bin
  python3 tools/build_optA_loader1.py --hotkey play-half --out work/optA/loader1-optA-v2.bin
  python3 tools/build_optA_loader1.py --legacy-80 --out work/optA/loader1-optA-legacy80.bin
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_IN = REPO / "work/dec_v37_full/01_loader1.bin"
DEFAULT_OUT = REPO / "work/optA/loader1-optA-v7-lvf.bin"
STAGE2_SRC = REPO / "tools/recovery/optA_sd_loader.c"

HDR_SIZE = 0x800
BASE = 0x08200000
STUB_VA = 0x08216000
STAGE2_STORE_VA = 0x08216100
STAGE2_RUN_VA = 0x08400000
CAVE_LIMIT = 0x0821C000
STOCK_V37_LOADER1_SHA256 = "f2fd6cd3d04f30e4aa55068a76197068e06d6487853df872a63fb0b65522a7ad"
GOLDEN_V7_PLAY_LVF_SHA256 = "98c12d5173d481cb661128bda552a16c4d6ff450880569961fcf5cfbbbc574fd"
GOLDEN_V6_PLAY_LVF_SHA256 = "a60d3bf92636dfbf08c3e48b3c732b45a85210fa3a5026e331449c482f53cad2"
GOLDEN_V5_PLAY_LVF_SHA256 = "fba4a44f2637e0cd2db3913863e071ece4a9f170e0975a328e100e8d7254505a"
GOLDEN_V2_87_SHA256 = "331d79f0477562128386069cc6881a3ad84a6229a93db2bcc32fe02983a025a4"
GOLDEN_LEGACY_80_SHA256 = "d3539255b9550f905c0e5cfc4e412c25df4dd80bb3ad9ab73e7f4638998a0d2a"


def movz_x(rd: int, imm16: int, hw: int = 0) -> int:
    return 0xD2800000 | (hw << 21) | (imm16 << 5) | rd


def movk_x(rd: int, imm16: int, hw: int = 0) -> int:
    return 0xF2800000 | (hw << 21) | (imm16 << 5) | rd


def movz_w(rd: int, imm16: int, hw: int = 0) -> int:
    return 0x52800000 | (hw << 21) | (imm16 << 5) | rd


def movk_w(rd: int, imm16: int, hw: int = 0) -> int:
    return 0x72800000 | (hw << 21) | (imm16 << 5) | rd


def ldr_w(rt: int, rn: int, imm12: int = 0) -> int:
    assert imm12 % 4 == 0
    return 0xB9400000 | ((imm12 >> 2) << 10) | (rn << 5) | rt


def str_w(rt: int, rn: int, imm12: int = 0) -> int:
    assert imm12 % 4 == 0
    return 0xB9000000 | ((imm12 >> 2) << 10) | (rn << 5) | rt


def cbz_w(rt: int, delta_insns: int) -> int:
    return 0x34000000 | ((delta_insns & 0x7FFFF) << 5) | rt


def cbnz_w(rt: int, delta_insns: int) -> int:
    return 0x35000000 | ((delta_insns & 0x7FFFF) << 5) | rt


def cbnz_x(rt: int, delta_insns: int) -> int:
    return 0xB5000000 | ((delta_insns & 0x7FFFF) << 5) | rt


def b_cond(cond: int, delta_insns: int) -> int:
    return 0x54000000 | ((delta_insns & 0x7FFFF) << 5) | (cond & 0xF)


def tbz(rt: int, bit: int, delta_insns: int) -> int:
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1F
    return 0x36000000 | (b5 << 31) | (b40 << 19) | ((delta_insns & 0x3FFF) << 5) | rt


def tbnz(rt: int, bit: int, delta_insns: int) -> int:
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1F
    return 0x37000000 | (b5 << 31) | (b40 << 19) | ((delta_insns & 0x3FFF) << 5) | rt


def b_rel(from_va: int, to_va: int) -> int:
    return 0x14000000 | (((to_va - from_va) >> 2) & 0x3FFFFFF)


def blr(rn: int) -> int:
    return 0xD63F0000 | (rn << 5)


def br(rn: int) -> int:
    return 0xD61F0000 | (rn << 5)


def emit_call_rom(code: list[int], rom_addr: int) -> None:
    code.append(movz_x(16, rom_addr & 0xFFFF, 0))
    if rom_addr >> 16:
        code.append(movk_x(16, (rom_addr >> 16) & 0xFFFF, 1))
    code.append(blr(16))


def build_stage2_blob(src_c: Path = STAGE2_SRC) -> tuple[bytes, int]:
    """Compile & link optA_sd_loader.c at 0x08400000; returns (flat_16B_aligned, total_sz_8B_aligned)."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tools.recovery.build_sddat import link_aarch64_elf  # noqa: E402

    with tempfile.TemporaryDirectory() as td:
        obj_path = Path(td) / "optA_sd_loader.o"
        cmd = [
            "clang",
            "-target", "aarch64-none-elf",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-stack-protector",
            "-mgeneral-regs-only",
            "-mstrict-align",
            "-fno-jump-tables",
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-c", str(src_c),
            "-o", str(obj_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        flat, total_sz, syms = link_aarch64_elf(obj_path, STAGE2_RUN_VA, ext_blobs={})
    if syms.get("_optA_stage2_entry") != STAGE2_RUN_VA:
        raise RuntimeError(
            f"_optA_stage2_entry at 0x{syms.get('_optA_stage2_entry', 0):x}, expected 0x{STAGE2_RUN_VA:x}"
        )
    pad = (-len(flat)) & 15
    if pad:
        flat = flat + b"\x00" * pad
    total_aligned = (total_sz + 7) & ~7
    if total_aligned <= len(flat):
        total_aligned = len(flat) + 8
    return flat, total_aligned


def build_stub(
    *,
    hotkey: str = "play-lvf",
    hardened_87: bool = True,
    stage2_init_len: int | None = None,
    stage2_total_len: int | None = None,
) -> list[int]:
    if hotkey not in ("play-lvf", "play-half"):
        raise ValueError(f"Unsupported hotkey: {hotkey}")
    code: list[int] = []

    cbnz_core_idx = None
    tbnz0_idx = None
    cbz1_idx = bne1_idx = tbz1_idx = tbnz1_idx = None
    cbz2_idx = bne2_idx = tbnz2_idx = None
    tbnz3_idx = None

    if hotkey == "play-lvf":
        if stage2_init_len is None or stage2_total_len is None:
            s2_flat, s2_total = build_stage2_blob()
            stage2_init_len = len(s2_flat)
            stage2_total_len = s2_total
        assert stage2_init_len > 0 and stage2_init_len % 16 == 0 and stage2_init_len < 0x10000
        assert stage2_total_len > stage2_init_len and stage2_total_len % 8 == 0 and stage2_total_len < 0xA000

        # 0. Core-0 专属门槛：被唤醒的从核 1/2/3 直接回跳 0x08200004（此时 0x0 已重映射为 SRAM）
        code.append(0xD53800A0)                 # mrs x0, MPIDR_EL1
        code.append(0x92400400)                 # and x0, x0, #0x3
        cbnz_core_idx = len(code); code.append(0)  # cbnz x0, fast_normal

        # 1. 开 GPIO pinctrl 时钟门控（0x0D1520C0 = 0x2000）并读外部上拉的 Playback (bit 7)
        code.append(movz_x(0, 0x1000, 0))
        code.append(movk_x(0, 0x0D15, 1))       # x0 = 0x0D151000
        code.append(movz_w(1, 0x2000, 0))
        code.append(str_w(1, 0, 0x10C0))        # *(0x0D1520C0) = 0x2000
        code.append(movz_w(1, 0x0080, 1))       # w1 = 0x00800000 (bit 7 mask)
        code.append(str_w(1, 0, 0x21C))         # 0x0D15121C EPCR: bit 7 GPIO
        code.append(str_w(1, 0, 0x11C))         # 0x0D15111C DDR: bit 7 input
        code.append(0xD5033F9F)                 # dsb sy
        code.append(ldr_w(1, 0, 0x1C))          # w1 = *(0x0D15101C)
        tbnz0_idx = len(code); code.append(0)   # tbnz w1, #7, fast_normal (Playback 未按)

        # Playback 已按下：对 Fn2 (bit 0) 与 LVF (bit 3) 开启内部上拉，等待 0x40000 给冷启动电容充电
        code.append(movz_w(1, 0x0009, 0))
        code.append(movk_w(1, 0x0009, 1))       # w1 = 0x00090009 (bit 0, 3)
        code.append(str_w(1, 0, 0x41C))         # 0x0D15141C PUDCR: bits 0,3 Pull-UP
        code.append(str_w(1, 0, 0x31C))         # 0x0D15131C PUDER: bits 0,3 Pull enable
        code.append(movz_w(1, 0x0089, 1))       # w1 = 0x00890000 (bit 0, 3, 7)
        code.append(str_w(1, 0, 0x21C))         # 0x0D15121C EPCR: GPIO
        code.append(str_w(1, 0, 0x11C))         # 0x0D15111C DDR: input
        code.append(0xD5033F9F)                 # dsb sy
        code.append(movz_w(3, 0x0004, 1))       # w3 = 0x40000
        settle_top = len(code)
        code.append(0x51000463)                 # sub w3, w3, #1
        code.append(cbnz_w(3, settle_top - len(code)))

        # 2. 32 次连续采样消抖：Playback (bit 7 == 0) + LVF (bit 3 == 0) + Fn2 上拉签名 (bit 0 == 1)
        code.append(movz_w(3, 32, 0))
        debounce_top = len(code)
        code.append(ldr_w(1, 0, 0x1C))          # w1 = *(0x0D15101C)
        cbz1_idx = len(code); code.append(0)    # cbz w1, fast_normal
        tbz1_idx = len(code); code.append(0)    # tbz w1, #0, fast_normal
        tbnz1_idx = len(code); code.append(0)   # tbnz w1, #7, fast_normal
        tbnz2_idx = len(code); code.append(0)   # tbnz w1, #3, fast_normal
        code.append(0x51000463)                 # sub w3, w3, #1
        code.append(cbnz_w(3, debounce_top - len(code)))

        # 3. 将 Stage-2 (0x08216100, init_len) 搬运到 SRAM 0x08400000，并清零 .bss 至 0x08400000 + total_len
        #    保持 SCTLR_EL3 / CPUECTLR_EL1 / VBAR_EL3 原样 (M=C=I=0 非缓存一致)
        code.append(movz_x(0, STAGE2_STORE_VA & 0xFFFF, 0))
        code.append(movk_x(0, STAGE2_STORE_VA >> 16, 1))   # x0 = 0x08216100
        code.append(movz_x(1, STAGE2_RUN_VA & 0xFFFF, 0))
        code.append(movk_x(1, STAGE2_RUN_VA >> 16, 1))     # x1 = 0x08400000
        code.append(movz_x(2, stage2_init_len, 0))         # x2 = init_len (16B aligned)
        copy_top = len(code)
        code.append(0xA8C11404)                 # ldp x4, x5, [x0], #0x10
        code.append(0xA8811424)                 # stp x4, x5, [x1], #0x10
        code.append(0xD1004042)                 # sub x2, x2, #0x10
        code.append(cbnz_x(2, copy_top - len(code)))

        code.append(movz_x(2, stage2_total_len, 0))
        code.append(movk_x(2, STAGE2_RUN_VA >> 16, 1))     # x2 = 0x08400000 + total_len
        bss_top = len(code)
        code.append(0xF800843F)                 # str xzr, [x1], #8
        code.append(0xEB02003F)                 # cmp x1, x2
        code.append(b_cond(3, bss_top - len(code)))  # b.lo bss_top

        # 4. 切 SP = 0x0840F000 (SPSel=1)，刷 icache，直跳 Stage-2 (0x08400000)
        code.append(movz_x(0, 1, 0))
        code.append(0xD5184200)                 # msr SPSel, x0
        code.append(movz_x(0, 0xF000, 0))
        code.append(movk_x(0, 0x0840, 1))
        code.append(0x9100001F)                 # mov sp, x0
        code.append(0xD5033F9F)                 # dsb sy
        code.append(0xD508751F)                 # ic iallu
        code.append(0xD5033F9F)                 # dsb sy
        code.append(0xD5033FDF)                 # isb
        code.append(movz_x(16, STAGE2_RUN_VA & 0xFFFF, 0))
        code.append(movk_x(16, STAGE2_RUN_VA >> 16, 1))
        code.append(br(16))                     # br x16 -> 0x08400000

        # --- 正常开机快路径回跳（零副作用） ---
        normal_idx = len(code)
        code[cbnz_core_idx] = cbnz_x(0, normal_idx - cbnz_core_idx)
        code[tbnz0_idx] = tbnz(1, 7, normal_idx - tbnz0_idx)
        code[cbz1_idx] = cbz_w(1, normal_idx - cbz1_idx)
        code[tbz1_idx] = tbz(1, 0, normal_idx - tbz1_idx)
        code[tbnz1_idx] = tbnz(1, 7, normal_idx - tbnz1_idx)
        code[tbnz2_idx] = tbnz(1, 3, normal_idx - tbnz2_idx)

        code.append(0xAA1F03E0)                 # mov x0, xzr
        code.append(0xAA1F03E1)                 # mov x1, xzr
        code.append(0xAA1F03E2)                 # mov x2, xzr
        code.append(0xAA1F03E3)                 # mov x3, xzr
        code.append(0xAA1F03E4)                 # mov x4, xzr
        cur_va = STUB_VA + len(code) * 4
        code.append(b_rel(cur_va, BASE + 4))    # b 0x08200004 (原厂 Loader1)
        return code

    # --- 历史 play-half (87 / 80 insns) 保留 bit-exact ---
    # Playback (0x0D15101C bit 7 == 0) + Half-Shutter (0x0D151030 bit 2 == 0)
    code.append(movz_x(0, 0x101C, 0))
    code.append(movk_x(0, 0x0D15, 1))
    code.append(movz_w(3, 32, 0))           # w3 = 32 连续采样计数
    debounce_top = len(code)

    code.append(ldr_w(1, 0, 0))             # w1 = *(0x0D15101C)
    cbz1_idx = len(code); code.append(0)    # cbz w1, normal_boot
    if hardened_87:
        # 实机释放态 0x38F，低 4 位恒为 0xF（上拉签名位防总线毛刺）
        code.append(0x12000C24)             # and w4, w1, #0xf
        code.append(0x71003C9F)             # cmp w4, #0xf
        bne1_idx = len(code); code.append(0)  # b.ne normal_boot
    tbnz1_idx = len(code); code.append(0)   # tbnz w1, #7, normal_boot (Playback 松开)

    code.append(ldr_w(2, 0, 0x14))          # w2 = *(0x0D151030)
    cbz2_idx = len(code); code.append(0)    # cbz w2, normal_boot
    if hardened_87:
        # 实机释放态 0x73F，bit 5:3 恒为 0x38（上拉签名位防总线毛刺）
        code.append(0x121D0844)             # and w4, w2, #0x38
        code.append(0x7100E09F)             # cmp w4, #0x38
        bne2_idx = len(code); code.append(0)  # b.ne normal_boot
    tbnz2_idx = len(code); code.append(0)   # tbnz w2, #2, normal_boot (Half-Shutter 松开)

    code.append(0x51000463)                 # sub w3, w3, #1
    code.append(cbnz_w(3, debounce_top - len(code)))

    # 保存 w2 (0x0D151030) 到 w20，后续检查可选第 3 键 Full-Shutter (bit 1)
    code.append(0x2A0203F4)                 # mov w20, w2

    # 2. 复跑 Mask Boot ROM crt0（精确镜像 0x00000F88..0x0000101C）
    code.append(movz_x(0, 0x0C0E, 0))       # SCR_EL3 = 0x0C0E
    code.append(0xD51E1100)                 # msr SCR_EL3, x0

    # memcpy(dst=0x08400000, src=0x00015380, len=0x300)
    code.append(movz_x(0, 0x5380, 0))
    code.append(movk_x(0, 0x0001, 1))
    code.append(movz_x(1, 0x0000, 0))
    code.append(movk_x(1, 0x0840, 1))
    code.append(movz_x(2, 0x0300, 0))
    code.append(0xA8C11404)                 # ldp x4, x5, [x0], #0x10
    code.append(0xA8811424)                 # stp x4, x5, [x1], #0x10
    code.append(0xD1004042)                 # sub x2, x2, #0x10
    code.append(0xB5FFFFA2)                 # cbnz x2, -3 insns

    # memset(0x08400400..0x08408478, 0)
    code.append(movz_x(1, 0x0400, 0))
    code.append(movk_x(1, 0x0840, 1))
    code.append(movz_x(2, 0x8478, 0))
    code.append(movk_x(2, 0x0840, 1))
    code.append(0xF800843F)                 # str xzr, [x1], #8
    code.append(0xEB02003F)                 # cmp x1, x2
    code.append(0x54FFFFC3)                 # b.lo -2 insns

    # 清/失效缓存 + 切独立栈 SP=0x08410000（避免加载 /SD.DAT 到 0x08200000 时自覆盖）
    emit_call_rom(code, 0x00001050)
    code.append(0xD5033F9F)                 # dsb sy
    code.append(0xD5033FDF)                 # isb
    code.append(movz_x(0, 1, 0))
    code.append(0xD5184200)                 # msr SPSel, x0
    code.append(movz_x(0, 0x0000, 0))
    code.append(movk_x(0, 0x0841, 1))
    code.append(0x9100001F)                 # mov sp, x0

    # Boot ROM 外设/GIC/定时器初始化（0x1004..0x101C）
    emit_call_rom(code, 0x0000EBA4)
    emit_call_rom(code, 0x0000EBD4)
    emit_call_rom(code, 0x0000E960)
    emit_call_rom(code, 0x0000EAC8)
    code.append(movz_x(0, 0x5DC0, 0))
    code.append(movz_x(1, 1, 0))
    emit_call_rom(code, 0x0000EAF4)

    # 3. 优先：Boot ROM Mode 2（SD 卡槽 1 @0x19820000，加载 /SD.DAT -> 0x08200000）
    code.append(movz_x(19, 0x7C68, 0))
    code.append(movk_x(19, 0x0840, 1))      # x19 = &boot_mode (0x08407C68)
    code.append(movz_w(0, 2, 0))
    code.append(str_w(0, 19, 0))
    emit_call_rom(code, 0x00014B64)
    code.append(movz_w(0, 2, 0))
    emit_call_rom(code, 0x0000E190)

    # 4. 其次：Boot ROM Mode 3（SD 卡槽 2 @0x19824000，加载 /SD.DAT -> 0x08200000）
    code.append(movz_w(0, 3, 0))
    code.append(str_w(0, 19, 0))
    emit_call_rom(code, 0x00014B64)
    code.append(movz_w(0, 3, 0))
    emit_call_rom(code, 0x0000E190)

    tbnz3_idx = len(code); code.append(0)   # tbnz w20, #1, normal_boot (Full-Shutter)
    code.append(movz_w(0, 4, 0))
    code.append(str_w(0, 19, 0))
    code.append(0xD10103FF)                 # sub sp, sp, #0x40
    code.append(movz_x(16, 0xE518, 0))
    code.append(br(16))

    # --- 正常开机快路径回跳（零副作用） ---
    normal_idx = len(code)
    code[cbz1_idx] = cbz_w(1, normal_idx - cbz1_idx)
    if bne1_idx is not None:
        code[bne1_idx] = b_cond(1, normal_idx - bne1_idx)  # cond=1 (NE)
    code[tbnz1_idx] = tbnz(1, 7, normal_idx - tbnz1_idx)
    code[cbz2_idx] = cbz_w(2, normal_idx - cbz2_idx)
    if bne2_idx is not None:
        code[bne2_idx] = b_cond(1, normal_idx - bne2_idx)  # cond=1 (NE)
    code[tbnz2_idx] = tbnz(2, 2, normal_idx - tbnz2_idx)
    code[tbnz3_idx] = tbnz(20, 1, normal_idx - tbnz3_idx)

    code.append(0xAA1F03E0)                 # mov x0, xzr
    code.append(0xAA1F03E1)                 # mov x1, xzr
    code.append(0xAA1F03E2)                 # mov x2, xzr
    code.append(0xAA1F03E3)                 # mov x3, xzr
    if hardened_87:
        code.append(0xAA1F03E4)             # mov x4, xzr
    cur_va = STUB_VA + len(code) * 4
    code.append(b_rel(cur_va, BASE + 4))    # b 0x08200004 (原厂 Loader1)
    return code


def patch_loader1(
    raw_bytes: bytes,
    *,
    hotkey: str = "play-lvf",
    hardened_87: bool = True,
    allow_nonstock: bool = False,
) -> bytes:
    if len(raw_bytes) != 0x20000:
        raise ValueError(f"01_loader1.bin 长度应为 0x20000 (131072 B)，收到 {len(raw_bytes)}")
    in_sha = hashlib.sha256(raw_bytes).hexdigest()
    if not allow_nonstock and in_sha != STOCK_V37_LOADER1_SHA256:
        raise ValueError(
            f"输入 01_loader1.bin SHA-256 ({in_sha}) 与官方 V3.7 ({STOCK_V37_LOADER1_SHA256}) 不符！\n"
            "严禁跨大版本硬塞桩；若确为新版本研究请先人工核查 0x08200000 与 0x08216000 空洞并加 --allow-nonstock。"
        )
    raw = bytearray(raw_bytes)
    cave_off = HDR_SIZE + (STUB_VA - BASE)
    check_span = (CAVE_LIMIT - STUB_VA) if hotkey == "play-lvf" else 0x400
    if any(b != 0 for b in raw[cave_off : cave_off + check_span]):
        raise ValueError(f"0x{STUB_VA:08X}..0x{STUB_VA + check_span - 1:08X} 空洞不全为零，拒绝打桩！")
    if struct.unpack_from("<I", raw, HDR_SIZE)[0] != 0xAA1F03E0:
        raise ValueError("0x08200000 首指令不是预期 mov x0, xzr (0xAA1F03E0)！")

    if hotkey == "play-lvf":
        s2_flat, s2_total = build_stage2_blob()
        stub = build_stub(
            hotkey=hotkey,
            hardened_87=hardened_87,
            stage2_init_len=len(s2_flat),
            stage2_total_len=s2_total,
        )
        stub_bytes = b"".join(struct.pack("<I", insn) for insn in stub)
        s2_off = HDR_SIZE + (STAGE2_STORE_VA - BASE)
        if len(stub_bytes) > (STAGE2_STORE_VA - STUB_VA):
            raise ValueError(f"play-lvf 跳板 {len(stub_bytes)} B 超出 0x{STAGE2_STORE_VA - STUB_VA:X} B")
        if (STAGE2_STORE_VA - STUB_VA) + len(s2_flat) > (CAVE_LIMIT - STUB_VA):
            raise ValueError(
                f"Stage-2 载荷 {len(s2_flat)} B 超出 24 KiB 空洞上界 0x{CAVE_LIMIT:X}"
            )
        struct.pack_into("<I", raw, HDR_SIZE, b_rel(BASE, STUB_VA))
        raw[cave_off : cave_off + len(stub_bytes)] = stub_bytes
        raw[s2_off : s2_off + len(s2_flat)] = s2_flat
        return bytes(raw)

    stub = build_stub(hotkey=hotkey, hardened_87=hardened_87)
    stub_bytes = b"".join(struct.pack("<I", insn) for insn in stub)
    if len(stub_bytes) > 0x400:
        raise ValueError(f"stub 长度 {len(stub_bytes)} 超出 0x400 空洞检查范围")
    struct.pack_into("<I", raw, HDR_SIZE, b_rel(BASE, STUB_VA))
    raw[cave_off : cave_off + len(stub_bytes)] = stub_bytes
    return bytes(raw)


def selftest(in_path: Path) -> int:
    s2_flat, s2_total = build_stage2_blob()
    slvf = build_stub(
        hotkey="play-lvf",
        hardened_87=True,
        stage2_init_len=len(s2_flat),
        stage2_total_len=s2_total,
    )
    s87 = build_stub(hotkey="play-half", hardened_87=True)
    s80 = build_stub(hotkey="play-half", hardened_87=False)
    assert len(s87) == 87, f"expected 87 insns, got {len(s87)}"
    assert len(s80) == 80, f"expected 80 insns, got {len(s80)}"
    # 校验关键指令编码（v7 Core-0 门槛 / 0x0D1520C0 / Stage-2 自包含加载器搬运至 0x08400000 / 零 Boot ROM 调用 + 87/80 旧版）
    assert len(slvf) * 4 <= (STAGE2_STORE_VA - STUB_VA), (
        f"play-lvf trampoline too large: {len(slvf)*4} B > {STAGE2_STORE_VA - STUB_VA} B"
    )
    assert (STAGE2_STORE_VA - STUB_VA) + len(s2_flat) <= (CAVE_LIMIT - STUB_VA)
    assert slvf[0] == 0xD53800A0 and slvf[1] == 0x92400400  # mrs x0, MPIDR_EL1; and x0, x0, #0x3
    assert (slvf[2] >> 24) == 0xB5                          # cbnz x0, fast_normal
    assert movz_w(1, 0x2000, 0) in slvf and str_w(1, 0, 0x10C0) in slvf  # 0x0D1520C0 = 0x2000
    assert movz_x(0, STAGE2_STORE_VA & 0xFFFF, 0) in slvf
    assert movz_x(16, STAGE2_RUN_VA & 0xFFFF, 0) in slvf and br(16) in slvf
    # 确保 v7 跳板与 Stage-2 零 blr(16)/ROM 调用
    assert blr(16) not in slvf
    assert s87[5] == 0x12000C24 and s87[6] == 0x71003C9F    # and w4,w1,#0xf; cmp w4,#0xf
    assert s87[11] == 0x121D0844 and s87[12] == 0x7100E09F  # and w4,w2,#0x38; cmp w4,#0x38
    assert s87[-2] == 0xAA1F03E4 and s87[-1] == 0x17FFA7AB  # mov x4,xzr; b 0x08200004
    assert s80[-1] == 0x17FFA7B2

    if in_path.exists():
        stock = in_path.read_bytes()
        outlvf = patch_loader1(stock, hotkey="play-lvf", hardened_87=True)
        out87 = patch_loader1(stock, hotkey="play-half", hardened_87=True)
        out80 = patch_loader1(stock, hotkey="play-half", hardened_87=False)
        shalvf = hashlib.sha256(outlvf).hexdigest()
        sha87 = hashlib.sha256(out87).hexdigest()
        sha80 = hashlib.sha256(out80).hexdigest()
        if GOLDEN_V7_PLAY_LVF_SHA256 is not None:
            assert shalvf == GOLDEN_V7_PLAY_LVF_SHA256, f"play-lvf v7 SHA mismatch: {shalvf}"
        assert sha87 == GOLDEN_V2_87_SHA256, f"87-insn SHA mismatch: {sha87}"
        assert sha80 == GOLDEN_LEGACY_80_SHA256, f"80-insn SHA mismatch: {sha80}"
        print(f"✅ selftest 通过（含实包 SHA-256 精确核验）:")
        print(f"   v7 play-lvf ({len(slvf)} insn tramp + {len(s2_flat)} B C Stage-2): {shalvf}")
        print(f"   87-insn play-half   : {sha87}")
        print(f"   80-insn legacy      : {sha80}")
    else:
        print(f"✅ selftest 通过（指令级校验 OK；未找到 {in_path}，跳过整文件 SHA-256 比对）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 S5M2 V3.7 加固版 Option A loader1 防砖桩")
    ap.add_argument("--input", type=Path, default=DEFAULT_IN, help="官方解密 01_loader1.bin 路径")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出完整 131,072 B 分区路径")
    ap.add_argument("--hotkey", choices=("play-lvf", "play-half"), default="play-lvf",
                    help="救砖触发热键：play-lvf（默认，Playback+LVF）或 play-half（Playback+半按快门）")
    ap.add_argument("--legacy-80", action="store_true", help="生成旧版 80 指令 play-half 桩")
    ap.add_argument("--allow-nonstock", action="store_true", help="允许非 V3.7 原厂输入（仅限研究）")
    ap.add_argument("--selftest", action="store_true", help="运行指令编码与黄金 SHA-256 自检")
    args = ap.parse_args()

    if args.selftest:
        return selftest(args.input)

    hotkey = "play-half" if args.legacy_80 else args.hotkey
    hardened = not args.legacy_80
    out_bytes = patch_loader1(
        args.input.read_bytes(), hotkey=hotkey, hardened_87=hardened, allow_nonstock=args.allow_nonstock
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(out_bytes)
    body_path = args.out.with_name(args.out.stem + "-body.bin")
    body_path.write_bytes(out_bytes[HDR_SIZE:])
    h1_path = args.out.with_suffix(".h1")
    sha = hashlib.sha256(out_bytes).hexdigest()
    h1_path.write_text(sha + "\n")
    mode = f"{hotkey} ({len(build_stub(hotkey=hotkey, hardened_87=hardened))}-insn)"
    print(f"[optA] {mode}: wrote {args.out} ({len(out_bytes)} B), {body_path} ({len(out_bytes)-HDR_SIZE} B), {h1_path} (64-hex)")
    print(f"[optA] sha256 = {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
