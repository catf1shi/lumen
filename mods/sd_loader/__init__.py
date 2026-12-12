"""mods/sd_loader -- RTOS boot-time .LMOD test-module loader (SD card hot load).

The whole feature is:

  * one branch instruction patched over the unlocked common exit of DFS_Mount
    (06+0x4FE84C, VA 0x11CF3484C).  It runs after every mount path (cold Phase-1
    fast-mount AND warm-reboot Phase-2 IPC mount) once dfs_tab is populated and
    the per-drive mutex is released;
  * a 3.2 KiB freestanding routine placed into an otherwise unreachable 4 KiB
    errata-trampoline zero area at 06+0x174040;
  * a Tier-2 DRAM state/stack/IOBUF/scratch block at 0x102900000..0x102917000
    (leaving 06+0x21A7550..0x21BE550 100% stock untouched).

At runtime the routine reads `\\LUMIX\\LUMEN.LMD` (8.3 name; the RTOS path parser
rejects the 4-character `.LMOD` extension with 0xA402) from SD slot 1 first,
falling back to SD slot 2 if slot 1 is empty or has no `LUMEN.LMD`.  It validates
the 64-byte header, verifies CRC32, copies the payload into one of four module
slots (also errata zero areas), flushes the I-cache and calls
`mod_main(&lmod_api)`.  Any failure leaves memory untouched and the caller continues
into the original function: no card, no file, bad header, bad CRC all mean "boot as
stock".

Kept intentionally disjoint from `cinelike_a2` (06+0x818000 page, 0x21ED360+ data)
and `mp4lite_4k60` (06+0x550108 hook, 07/27 tables); `compose_mods()` asserts it.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path
from typing import Dict

from mods.registry import FirmwareMod, ModContext, ModVerifyError
from tools.packaging.build_lmod import BASE06, REPO, compile_link

RAW_SIZE_06 = 0x225C580

HOOK_OFF = 0x4FE84C        # unlocked common exit of DFS_Mount (cold + warm paths)
HOOK_ORIG = 0x794233E1     # ldrh w1, [sp, #0x118]
RESUME_VA = BASE06 + 0x4FE850

LOADER_OFF = 0x174040
LOADER_LIMIT = 0x175000
LOADER_VA = BASE06 + LOADER_OFF
CAVE_MARK_OFF = 0x174024   # 01 00 00 00 | 00 04 00 14 (b +0x1000)
CAVE_MARK = struct.pack("<II", 0x00000001, 0x14000400)

STATE_VA = 0x102900000
STATE_SIZE = 0x17000
STACK_TOP_VA = STATE_VA + 0x6000
UNTOUCHED_STR_ZONE = (0x21A7550, 0x21BE550)

MOD_SLOTS = (
    (0x1690B0, 3920),
    (0x1801A0, 3680),
    (0x1A7170, 3728),
    (0x1E40C0, 3904),
)

# Bytes owned by other registered features; must stay stock in the merged image.
FOREIGN_ZONES = (
    (0x818000, 0x819000),      # cinelike_a2 code caves
    (0x21ED360, 0x21FEA80),    # cinelike_a2 3D LUT + relocated tables
    (0x21FC000, 0x2200000),    # cinelike_a2 relocated tables (upper bound)
)
MP4LITE_HOOKS = (0x550108,)

LOADER_SRC = Path(__file__).with_name("loader.c")


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise ModVerifyError(f"[sd_loader] {msg}")


def branch_encoding(from_va: int, to_va: int) -> int:
    """Encode `b to_va` placed at `from_va` (AArch64, 4-byte aligned, +-128 MiB)."""
    delta = to_va - from_va
    _check(delta % 4 == 0, f"branch target not 4-byte aligned: {delta:#x}")
    imm26 = (delta >> 2) & 0x03FFFFFF
    return 0x14000000 | imm26


def decode_entry_targets(flat: bytes) -> tuple[int, int, bool]:
    """Disassemble lmod_entry prologue/epilogue and return (stack_top_va, resume_va, replayed_orig)."""
    capstone_path = str(REPO / "work" / "capstone")
    if capstone_path not in sys.path:
        sys.path.insert(0, capstone_path)
    from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
    from capstone.arm64_const import ARM64_OP_IMM, ARM64_OP_REG

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    reg_val: dict[int, int] = {}
    stack_top = None
    resume_va = None
    replayed = False
    for insn in md.disasm(flat[:0x140], LOADER_VA):
        if insn.mnemonic in ("mov", "movz") and len(insn.operands) == 2:
            dst, src = insn.operands
            if dst.type == ARM64_OP_REG and src.type == ARM64_OP_IMM:
                reg_val[dst.reg] = src.imm & 0xFFFF
            elif dst.type == ARM64_OP_REG and src.type == ARM64_OP_REG and src.reg in reg_val:
                if "sp" in insn.op_str.split(",")[0].strip():
                    stack_top = reg_val[src.reg]
                else:
                    reg_val[dst.reg] = reg_val[src.reg]
        elif insn.mnemonic == "movk" and len(insn.operands) == 2:
            dst, src = insn.operands
            if dst.type == ARM64_OP_REG and src.type == ARM64_OP_IMM and dst.reg in reg_val:
                shift = src.shift.value if src.shift.type else 0
                mask = ~(0xFFFF << shift)
                reg_val[dst.reg] = (reg_val[dst.reg] & mask) | ((src.imm & 0xFFFF) << shift)
        elif insn.bytes == struct.pack("<I", HOOK_ORIG):
            replayed = True
        elif insn.mnemonic == "br" and len(insn.operands) == 1 and insn.operands[0].type == ARM64_OP_REG:
            resume_va = reg_val.get(insn.operands[0].reg)
            break
    _check(stack_top is not None, "could not decode stack_top_va from lmod_entry")
    _check(resume_va is not None, "could not decode resume_va from lmod_entry")
    return stack_top, resume_va, replayed


class SdLoaderMod(FirmwareMod):
    name = "sd_loader"
    aliases = ("lmod",)
    summary = (
        "RTOS boot-time .LMOD micro-loader: 1 branch + 1 4 KiB errata hole "
        "reads \\LUMIX\\LUMEN.LMD from SD slot 1 (fallback slot 2), validates CRC32 and runs it"
    )
    partitions = ("06u_raw",)
    qemu_checks = (
        "No card / no LUMEN.LMD on either slot: viewfinder and all other features unchanged",
        "LUMEN.LMD on slot 1 or slot 2 (with slot 1 empty or shooting-only): sentinel shows LMOD magic + active_drive, CORE.LOG written, camera reaches viewfinder",
        "Swapping HELLO.LMOD for a different build changes the sentinel tag and LOADER.LOG (hot load, no NAND reflash)",
        "Corrupted payload: loader rejects it (last_rc=6) and the camera still reaches the viewfinder",
        "Module returning -1: host rolls its patch back (last_rc=7, flags&0xff==1, scratch restored) and boot continues",
        "Holding Playback key during mount: physical fuse skips module (last_rc=10) and boot continues",
    )

    def build_loader(self) -> bytes:
        if not LOADER_SRC.is_file():
            raise RuntimeError(f"missing {LOADER_SRC}")
        flat, total, syms = compile_link(LOADER_SRC, LOADER_VA, require_symbol="lmod_entry")
        _check(syms["lmod_entry"] == LOADER_VA,
               f"lmod_entry at {syms['lmod_entry']:#x}, expected {LOADER_VA:#x}")
        _check(total == len(flat), f"loader needs {total - len(flat)} B of .bss; must be 0")
        _check(len(flat) <= LOADER_LIMIT - LOADER_OFF,
               f"loader is {len(flat)} B, hole only holds {LOADER_LIMIT - LOADER_OFF} B")
        return flat

    def apply(self, ctx: ModContext) -> Dict[str, bytes]:
        stock06 = ctx.stock_parts["06u_raw"]
        _check(len(stock06) == RAW_SIZE_06, f"06u_raw size {len(stock06):#x}")

        img = bytearray(stock06)
        _check(struct.unpack_from("<I", img, HOOK_OFF)[0] == HOOK_ORIG,
               f"hook site 06+{HOOK_OFF:#x} is not the expected prologue")
        _check(img[CAVE_MARK_OFF:CAVE_MARK_OFF + 8] == CAVE_MARK,
               f"errata trampoline signature missing at 06+{CAVE_MARK_OFF:#x}")
        _check(all(b == 0 for b in img[CAVE_MARK_OFF + 16:LOADER_LIMIT]),
               f"loader hole 06+{CAVE_MARK_OFF + 16:#x}..{LOADER_LIMIT:#x} is not zero")
        for off, cap in MOD_SLOTS:
            _check(all(b == 0 for b in img[off:off + cap]),
                   f"module slot 06+{off:#x} is not zero")

        flat = self.build_loader()
        img[LOADER_OFF:LOADER_OFF + len(flat)] = flat
        struct.pack_into("<I", img, HOOK_OFF, branch_encoding(BASE06 + HOOK_OFF, LOADER_VA))
        return {"06u_raw": bytes(img)}

    def verify_static(self, merged: Dict[str, bytes], stock: Dict[str, bytes]) -> None:
        m06 = merged["06u_raw"]
        s06 = stock["06u_raw"]

        hook = struct.unpack_from("<I", m06, HOOK_OFF)[0]
        _check((hook >> 26) == 0x05, f"hook 06+{HOOK_OFF:#x} is not a b instruction")
        _check(hook == branch_encoding(BASE06 + HOOK_OFF, LOADER_VA),
               "hook does not branch to the loader hole")
        _check(RESUME_VA == BASE06 + HOOK_OFF + 4, "resume address drifted")

        _check(m06[CAVE_MARK_OFF:CAVE_MARK_OFF + 8] == CAVE_MARK,
               "errata trampoline signature was overwritten")
        flat = self.build_loader()
        stack_top, resume_va, replayed = decode_entry_targets(flat)
        _check(stack_top == STACK_TOP_VA,
               f"lmod_entry stack_top {stack_top:#x} != {STACK_TOP_VA:#x}")
        _check(resume_va == RESUME_VA,
               f"lmod_entry resume_va {resume_va:#x} != {RESUME_VA:#x}")
        _check(replayed, "lmod_entry did not replay displaced instruction")
        _check(m06[LOADER_OFF:LOADER_OFF + len(flat)] == flat,
               "loader payload in the image does not match loader.c")
        tail = m06[LOADER_OFF + len(flat):LOADER_LIMIT]
        _check(all(b == 0 for b in tail),
               f"loader hole tail 06+{LOADER_OFF + len(flat):#x} is not zero")

        _check(m06[UNTOUCHED_STR_ZONE[0]:UNTOUCHED_STR_ZONE[1]] == s06[UNTOUCHED_STR_ZONE[0]:UNTOUCHED_STR_ZONE[1]],
               "06+0x21A7550..0x21BE550 string table must remain stock untouched")
        for off, cap in MOD_SLOTS:
            _check(all(b == 0 for b in m06[off:off + cap]),
                   f"module slot 06+{off:#x} is not zero")
            _check(m06[off:off + cap] == s06[off:off + cap],
                   f"module slot 06+{off:#x} diverged from stock")

        # "Does not touch another feature" is a property of *this* patch, so compare the
        # patch we generate against stock -- the merged image legitimately differs there
        # because cinelike_a2 / mp4lite_4k60 own those bytes.
        mine = self.apply(ModContext(stock_parts=stock))["06u_raw"]
        for lo, hi in FOREIGN_ZONES:
            _check(mine[lo:hi] == s06[lo:hi],
                   f"sd_loader would modify 06+{lo:#x}..{hi:#x} (owned by another feature)")
        for off in MP4LITE_HOOKS:
            _check(mine[off:off + 4] == s06[off:off + 4],
                   f"sd_loader would modify mp4lite_4k60 hook 06+{off:#x}")
        _check(m06[HOOK_OFF:HOOK_OFF + 4] == branch_encoding(BASE06 + HOOK_OFF, LOADER_VA).to_bytes(4, "little"),
               "merged image lost the sd_loader hook (another feature overwrote it)")
