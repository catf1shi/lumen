#!/usr/bin/env python3
"""Build and inspect little-endian LMOD v1 (fixed slot) and v2 (relocatable) files."""

from __future__ import annotations

import argparse
import contextlib
import io
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.recovery.build_sddat import align_up, link_aarch64_elf

BASE06 = 0x11CA36000
SLOTS = (
    (BASE06 + 0x1690B0, 3920, 0x1690B0),
    (BASE06 + 0x1801A0, 3680, 0x1801A0),
    (BASE06 + 0x1A7170, 3728, 0x1A7170),
    (BASE06 + 0x1E40C0, 3904, 0x1E40C0),
    # Tier-2 continuous slots (VA 0x1_02A0_0000..0x1_02BE_0000, between rfs2 and Linux RAM)
    (0x102A00000, 262144, None),   # Slot 4: L2 Core runtime (LUMEN.LMD, 256 KiB)
    (0x102A60000, 65536, None),    # Slot 5: L3 Plugin slot 0 (64 KiB)
    (0x102A70000, 65536, None),    # Slot 6: L3 Plugin slot 1 (64 KiB)
    (0x102A80000, 65536, None),    # Slot 7: L3 Plugin slot 2 (64 KiB)
    (0x102A90000, 65536, None),    # Slot 8: L3 Plugin slot 3 (64 KiB)
    # Tier-2 large plugin slots (after 256 KiB Core I/O staging @ 0x102AA0000..0x102ADFFFF)
    (0x102AE0000, 262144, None),   # Slot 9: L3 Large plugin slot 0 (CINEA2.LMD, 256 KiB)
    (0x102B20000, 262144, None),   # Slot 10: L3 Large plugin slot 1 (256 KiB)
    (0x102B60000, 262144, None),   # Slot 11: L3 Large plugin slot 2 (256 KiB)
    (0x102BA0000, 262144, None),   # Slot 12: L3 Large plugin slot 3 (256 KiB)
)
LOADER_HOLE = (0x174040, 4032)

MAGIC = b"LMOD"
ABI_VER = 1
ABI_VER_V2 = 2
AUTO_RUN = 1 << 0
KEEP_RESIDENT = 1 << 1
FLAG_RELOC = 1 << 2
FLAG_ONESHOT = 1 << 3
TARGET_FW = 0x0374
MIN_API_VER = 1
V2_MAX_CONTIG = 1024 * 1024  # Largest contiguous Tier-2 code segment (Seg 1: 1 MiB)
HEADER = struct.Struct("<4sHHIIQIIII16sQ")

CLANG_FLAGS = (
    "-target", "aarch64-none-elf", "-ffreestanding", "-fno-builtin",
    "-fno-stack-protector", "-mgeneral-regs-only", "-mstrict-align",
    "-mno-outline-atomics", "-fno-jump-tables", "-Os", "-Wall", "-Wextra",
)

ELF_SECTION = struct.Struct("<IIQQQQIIQQ")
ELF_SYMBOL = struct.Struct("<IBBHQQ")
SHT_SYMTAB = 2
SHT_RELA = 4
SHT_NOBITS = 8
SHF_WRITE = 0x1
SHF_ALLOC = 0x2
SHF_EXECINSTR = 0x4
STT_FUNC = 2

# Some Capstone versions omit the LSE group, even for known LSE instructions.
FORBIDDEN_PREFIXES = (
    # floating point / SIMD mnemonics
    "f", "sq", "uq", "suq", "usq", "shl", "sri", "sli", "sqdmlal", "fcmeq",
    # Atomics are forbidden by default, including all LSE forms.
    "cas", "swp", "ldadd", "ldclr", "ldeor", "ldset", "ldsmax", "ldsmin",
    "ldumax", "ldumin", "stadd", "stclr", "steor", "stset", "stsmax", "stsmin",
    "stumax", "stumin", "ldxr", "ldaxr", "ldxp", "ldaxp", "stxr", "stlxr",
    "stxp", "stlxp", "clrex", "ldapr", "stllr", "stlr", "ldar", "ld64b", "st64b",
)
FP_VECTOR_REG = re.compile(r"\b(?:[bhsdqvzp][0-9]+|fpcr|fpsr|ffr)\b")


@dataclass(frozen=True)
class ModuleHeader:
    magic: bytes
    abi_ver: int
    flags: int
    target_fw: int
    min_api_ver: int
    load_va: int
    entry_off: int
    code_size: int
    bss_size: int
    crc32: int
    name: bytes
    reserved: int

    @property
    def reloc_count(self) -> int:
        return self.reserved & 0xFFFFFFFF if self.abi_ver == ABI_VER_V2 else 0

    def pack(self) -> bytes:
        return HEADER.pack(
            self.magic, self.abi_ver, self.flags, self.target_fw, self.min_api_ver,
            self.load_va, self.entry_off, self.code_size, self.bss_size,
            self.crc32, self.name, self.reserved,
        )

    def validate(self, tail: bytes) -> int:
        if self.magic != MAGIC:
            raise ValueError("invalid LMOD magic")
        if self.target_fw != TARGET_FW:
            raise ValueError(f"unsupported target_fw 0x{self.target_fw:x}; expected 0x{TARGET_FW:04x}")
        if self.min_api_ver != MIN_API_VER:
            raise ValueError(f"unsupported min_api_ver {self.min_api_ver}")
        decode_name(self.name)
        if not self.code_size or self.code_size % 4:
            raise ValueError("code_size must be a positive multiple of 4")
        if self.entry_off % 4 or self.entry_off >= self.code_size:
            raise ValueError("entry_off must be 4-byte aligned and within code_size")

        if self.abi_ver == ABI_VER:
            if self.flags & ~(AUTO_RUN | KEEP_RESIDENT):
                raise ValueError(f"unknown LMOD v1 flags 0x{self.flags:x}")
            if self.reserved != 0:
                raise ValueError("reserved must be zero for LMOD v1")
            slot = next((i for i, (load_va, _, _) in enumerate(SLOTS) if self.load_va == load_va), None)
            if slot is None:
                raise ValueError(f"load_va 0x{self.load_va:x} does not match a module slot")
            if self.code_size + self.bss_size > SLOTS[slot][1]:
                raise ValueError(f"code_size + bss_size exceeds slot {slot} capacity ({SLOTS[slot][1]} bytes)")
            if len(tail) != self.code_size:
                raise ValueError(f"payload length {len(tail)} does not match code_size {self.code_size}")
            actual_crc = zlib.crc32(tail)
            if actual_crc != self.crc32:
                raise ValueError(f"CRC32 mismatch: header=0x{self.crc32:08x}, actual=0x{actual_crc:08x}")
            return slot

        if self.abi_ver == ABI_VER_V2:
            if self.flags & ~(AUTO_RUN | KEEP_RESIDENT | FLAG_RELOC | FLAG_ONESHOT):
                raise ValueError(f"unknown LMOD v2 flags 0x{self.flags:x}")
            if (self.flags & FLAG_RELOC) == 0:
                raise ValueError("LMOD v2 requires FLAG_RELOC")
            if self.load_va != 0:
                raise ValueError(f"LMOD v2 requires load_va=0, got 0x{self.load_va:x}")
            if (self.reserved >> 32) != 0:
                raise ValueError("reserved high 32 bits must be zero for LMOD v2")
            reloc_count = self.reloc_count
            if self.code_size + self.bss_size > V2_MAX_CONTIG:
                raise ValueError(f"LMOD v2 image ({self.code_size + self.bss_size} B) exceeds max segment")
            expected_tail = self.code_size + reloc_count * 4
            if len(tail) != expected_tail:
                raise ValueError(f"tail length {len(tail)} != code_size + 4*reloc_count ({expected_tail})")
            reloc_blob = tail[self.code_size:]
            for idx in range(reloc_count):
                off, = struct.unpack_from("<I", reloc_blob, idx * 4)
                if off % 8 != 0 or off + 8 > self.code_size:
                    raise ValueError(f"invalid ABS64 reloc offset 0x{off:x} (code_size=0x{self.code_size:x})")
            actual_crc = zlib.crc32(tail)
            if actual_crc != self.crc32:
                raise ValueError(f"CRC32 mismatch: header=0x{self.crc32:08x}, actual=0x{actual_crc:08x}")
            return -1

        raise ValueError(f"unsupported ABI version {self.abi_ver}")


def decode_name(raw: bytes) -> str:
    name, terminator, _ = raw.partition(b"\0")
    if not terminator:
        raise ValueError("name must be NUL-terminated")
    return name.decode("ascii")


def encode_name(name: str) -> bytes:
    if len(name) > 15 or "\0" in name or not name.isascii():
        raise ValueError("name must be at most 15 ASCII characters with no embedded NUL")
    return name.encode("ascii").ljust(16, b"\0")


def executable_ranges(data: bytes, base_va: int, require_symbol: str = "mod_main") -> list[tuple[int, int]]:
    """Audit ELF symbols and find the executable prefix of the linker's layout."""
    if data[:7] != b"\x7fELF\x02\x01\x01" or struct.unpack_from("<HH", data, 16) != (1, 183):
        raise ValueError("expected a little-endian AArch64 ELF64 object")
    shoff, = struct.unpack_from("<Q", data, 40)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 58)
    sections = [ELF_SECTION.unpack_from(data, shoff + i * shentsize) for i in range(shnum)]

    def read_string(table_index: int, offset: int) -> bytes:
        start, size = sections[table_index][4:6]
        end = data.index(b"\0", start + offset, start + size)
        return data[start + offset:end]

    entry_sections = []
    text_sections = []
    for i, (name, kind, flags, _, _, size, _, _, _, _) in enumerate(sections):
        if size and kind != SHT_NOBITS and flags & SHF_ALLOC and flags & SHF_EXECINSTR:
            if read_string(shstrndx, name) == b".text.entry":
                entry_sections.append(i)
            else:
                text_sections.append(i)
    if len(entry_sections) != 1:
        raise ValueError("expected exactly one executable .text.entry section")

    symtab = next((sec for sec in sections if sec[1] == SHT_SYMTAB), None)
    if symtab is None:
        raise ValueError("ELF object has no symbol table")
    offset, size, strtab, _, _, entsize = symtab[4:]
    code_sections = entry_sections + text_sections
    has_entry = False
    undefined = []
    # The first ELF symbol is the mandatory unnamed SHN_UNDEF record.
    for pos in range(offset + entsize, offset + size, entsize):
        name_off, info, _, shndx, value, _ = ELF_SYMBOL.unpack_from(data, pos)
        name = read_string(strtab, name_off)
        if shndx == 0:
            undefined.append(name.decode("ascii", errors="backslashreplace") or "<unnamed>")
        if name == require_symbol.encode() and info & 0xf == STT_FUNC and shndx in code_sections:
            has_entry = value % 4 == 0 and value < sections[shndx][5]
    if undefined:
        raise ValueError("undefined ELF symbols: " + ", ".join(sorted(set(undefined))))
    if not has_entry:
        raise ValueError(f"missing {require_symbol} function in executable code")

    # The shared linker puts .text.entry and then the other executable sections
    # before any data. Use just those ranges so initialized data stays opaque.
    ranges = []
    address = base_va
    for i in code_sections:
        size, alignment = sections[i][5], sections[i][8]
        address = align_up(address, alignment)
        ranges.append((address - base_va, address - base_va + size))
        address += size
    return ranges


# Only the fixed L1 trampoline can use these ARMv8.0 instructions. Check
# offsets AND operands, including removal, and keep the module audit strict.
_L1_LOCK = {
    0x58: 0x885FFD4B,  # ldaxr w11, [x10]
    0x64: 0xD5033F5F,  # clrex
    0x6C: 0x880B7D4C,  # stxr w11, w12, [x10]
    0x94: 0x889FFD5F,  # stlr wzr, [x10]
}


def audit_instructions(payload: bytes, load_va: int, ranges: list[tuple[int, int]],
                       *, l1_entry: bool = False) -> None:
    expected = _L1_LOCK.copy() if l1_entry else {}
    if l1_entry and load_va != BASE06 + LOADER_HOLE[0]:
        raise ValueError("L1 entry outside loader hole")
    capstone_path = str(REPO / "work" / "capstone")
    if capstone_path not in sys.path:
        sys.path.insert(0, capstone_path)
    try:
        from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs, CsError
        from capstone.arm64_const import ARM64_GRP_FPARMV8, ARM64_GRP_LSE, ARM64_GRP_NEON
    except (ImportError, OSError) as exc:
        raise ValueError(f"Capstone is required for build: {exc}") from exc
    forbidden_groups = {ARM64_GRP_FPARMV8, ARM64_GRP_LSE, ARM64_GRP_NEON}
    try:
        disasm = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        disasm.detail = True
        for start, end in ranges:
            address = load_va + start
            for insn in disasm.disasm(payload[start:end], address):
                lock_word = expected.pop(insn.address - load_va, None)
                if lock_word is not None:
                    if insn.bytes != struct.pack("<I", lock_word):
                        raise ValueError(f"L1 lock instruction mismatch at 0x{insn.address:x}")
                elif (
                    insn.mnemonic.startswith(FORBIDDEN_PREFIXES)
                    or FP_VECTOR_REG.search(insn.op_str)
                    or forbidden_groups.intersection(insn.groups)
                ):
                    raise ValueError(f"forbidden instruction at 0x{insn.address:x}: {insn.mnemonic} {insn.op_str}")
                address += insn.size
            if address != load_va + end:
                raise ValueError(f"undecodable AArch64 instruction at 0x{address:x}")
        if expected:
            raise ValueError("incomplete L1 lock sequence")
    except CsError as exc:
        raise ValueError(f"Capstone audit failed: {exc}") from exc


def check_image(image: Path, offset: int, size: int) -> None:
    with image.open("rb") as stream:
        stream.seek(offset)
        region = stream.read(size)
    if len(region) != size:
        raise ValueError(f"image is too short for module range at 06+0x{offset:x}")
    if any(region):
        raise ValueError(f"image module range at 06+0x{offset:x} is not all zero")


def _compile_object(src: Path, obj: Path, *flags: str) -> None:
    subprocess.run(
        ["clang", *CLANG_FLAGS, *flags, "-c", str(src.absolute()), "-o", str(obj)],
        check=True,
    )


def _link_object(obj: Path, base_va: int) -> tuple[bytes, int, dict[str, int]]:
    # The shared linker's progress message reports the recovery SPL cave size.
    with contextlib.redirect_stdout(io.StringIO()):
        return link_aarch64_elf(obj, base_va, {})


def link_aarch64_elf_reloc(obj_path: Path) -> tuple[bytes, int, dict[str, int], list[int]]:
    """Zero-base deterministic ELF64 AArch64 linker emitting ABS64 relocation offsets.

    Requires 4 KiB-aligned runtime load_va so ADRP (pg_hi21) and :lo12: instructions
    remain invariant across any dynamic arena address.
    """
    data = obj_path.read_bytes()
    if data[:7] != b"\x7fELF\x02\x01\x01" or struct.unpack_from("<HH", data, 16) != (1, 183):
        raise ValueError("expected a little-endian AArch64 ELF64 object")

    e_shoff, = struct.unpack_from("<Q", data, 40)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    sections = []
    for i in range(e_shnum):
        sh = ELF_SECTION.unpack_from(data, e_shoff + i * e_shentsize)
        sections.append({
            "idx": i, "name_off": sh[0], "type": sh[1], "flags": sh[2],
            "addr": sh[3], "offset": sh[4], "size": sh[5],
            "link": sh[6], "info": sh[7], "align": max(1, sh[8]), "entsize": sh[9],
        })

    shstr = sections[e_shstrndx]
    shstr_bytes = data[shstr["offset"]:shstr["offset"] + shstr["size"]]

    def get_str(blob: bytes, idx: int) -> str:
        end = blob.find(b"\0", idx)
        return blob[idx:end].decode("ascii", "replace")

    for s in sections:
        s["name"] = get_str(shstr_bytes, s["name_off"])

    entry_secs, text_secs, rodata_secs, data_secs, bss_secs = [], [], [], [], []
    symtab_sec = None
    rela_secs = []
    for s in sections:
        if s["type"] == SHT_SYMTAB:
            symtab_sec = s
        elif s["type"] == SHT_RELA:
            rela_secs.append(s)
        elif (s["flags"] & SHF_ALLOC) and s["size"] > 0:
            if s["name"] == ".text.entry":
                entry_secs.append(s)
            elif s["type"] == SHT_NOBITS:
                bss_secs.append(s)
            elif s["flags"] & SHF_EXECINSTR:
                text_secs.append(s)
            elif s["flags"] & SHF_WRITE:
                data_secs.append(s)
            else:
                rodata_secs.append(s)

    if len(entry_secs) != 1:
        raise ValueError(f"expected exactly 1 .text.entry section, found {len(entry_secs)}")
    if symtab_sec is None:
        raise ValueError("ELF object has no symbol table")

    cur = 0
    sec_va: dict[int, int] = {}
    out_buf = bytearray()

    def place_progbits(sec: dict) -> None:
        nonlocal cur
        cur = align_up(cur, sec["align"])
        if cur > len(out_buf):
            out_buf.extend(b"\0" * (cur - len(out_buf)))
        sec_va[sec["idx"]] = cur
        out_buf.extend(data[sec["offset"]:sec["offset"] + sec["size"]])
        cur += sec["size"]

    for s in entry_secs + text_secs + rodata_secs + data_secs:
        place_progbits(s)

    # Pad initialized payload to 8 bytes so ABS64 tail never straddles payload end.
    init_padded = align_up(len(out_buf), 8)
    if init_padded > len(out_buf):
        out_buf.extend(b"\0" * (init_padded - len(out_buf)))
        cur = init_padded

    for s in bss_secs:
        cur = align_up(cur, s["align"])
        sec_va[s["idx"]] = cur
        cur += s["size"]
    total_size = cur

    strtab = sections[symtab_sec["link"]]
    strtab_bytes = data[strtab["offset"]:strtab["offset"] + strtab["size"]]
    nsyms = symtab_sec["size"] // symtab_sec["entsize"]
    syms = []
    sym_va_map: dict[str, int] = {}
    for i in range(nsyms):
        off = symtab_sec["offset"] + i * symtab_sec["entsize"]
        st_name, st_info, _, st_shndx, st_value, _ = ELF_SYMBOL.unpack_from(data, off)
        name = get_str(strtab_bytes, st_name)
        va = None
        if st_shndx == 0xFFF1:  # SHN_ABS
            va = st_value
        elif st_shndx in sec_va:
            va = sec_va[st_shndx] + st_value
        syms.append({"name": name, "shndx": st_shndx, "val": st_value, "va": va})
        if name and va is not None:
            sym_va_map[name] = va

    abs64_offsets: set[int] = set()
    for rsec in rela_secs:
        target_idx = rsec["info"]
        if target_idx not in sec_va:
            continue
        target_base = sec_va[target_idx]
        nrel = rsec["size"] // rsec["entsize"]
        for i in range(nrel):
            off = rsec["offset"] + i * rsec["entsize"]
            r_offset, r_info, r_addend = struct.unpack_from("<QQq", data, off)
            r_sym = r_info >> 32
            r_type = r_info & 0xFFFFFFFF
            sym = syms[r_sym]
            if sym["va"] is None:
                raise ValueError(
                    f"unresolved symbol '{sym['name']}' (r_type={r_type}) "
                    f"from {sections[target_idx]['name']}+0x{r_offset:x}"
                )
            S = sym["va"]
            A = r_addend
            P = target_base + r_offset

            if r_type == 257:  # R_AARCH64_ABS64
                if P % 8 != 0 or P + 8 > len(out_buf):
                    raise ValueError(f"unaligned or out-of-range ABS64 reloc at 0x{P:x}")
                struct.pack_into("<Q", out_buf, P, (S + A) & 0xFFFFFFFFFFFFFFFF)
                if sym["shndx"] != 0xFFF1:
                    if P in abs64_offsets:
                        raise ValueError(f"duplicate ABS64 reloc at 0x{P:x}")
                    abs64_offsets.add(P)
            elif r_type == 261:  # R_AARCH64_PREL32
                struct.pack_into("<i", out_buf, P, S + A - P)
            elif r_type == 274:  # R_AARCH64_ADR_PREL_LO21
                delta = S + A - P
                if not (-(1 << 20) <= delta < (1 << 20)):
                    raise ValueError(f"ADR_PREL_LO21 out of range: {delta}")
                insn = struct.unpack_from("<I", out_buf, P)[0]
                insn = (insn & ~((0x3 << 29) | (0x7FFFF << 5))) | ((delta & 0x3) << 29) | (((delta >> 2) & 0x7FFFF) << 5)
                struct.pack_into("<I", out_buf, P, insn)
            elif r_type == 275:  # R_AARCH64_ADR_PREL_PG_HI21 (4 KiB page invariant)
                page_delta = (((S + A) & ~0xFFF) - (P & ~0xFFF)) >> 12
                if not (-(1 << 20) <= page_delta < (1 << 20)):
                    raise ValueError(f"ADRP out of range: {page_delta}")
                insn = struct.unpack_from("<I", out_buf, P)[0]
                insn = (insn & ~((0x3 << 29) | (0x7FFFF << 5))) | ((page_delta & 0x3) << 29) | (((page_delta >> 2) & 0x7FFFF) << 5)
                struct.pack_into("<I", out_buf, P, insn)
            elif r_type in (277, 278, 284, 285, 286, 299):  # :lo12: (4 KiB page invariant)
                shift = {277: 0, 278: 0, 284: 1, 285: 2, 286: 3, 299: 4}[r_type]
                lo12 = (S + A) & 0xFFF
                if lo12 & ((1 << shift) - 1):
                    raise ValueError(f"unaligned LDST lo12=0x{lo12:x} for r_type={r_type} ({sym['name']})")
                imm12 = (lo12 >> shift) & 0xFFF
                insn = struct.unpack_from("<I", out_buf, P)[0]
                insn = (insn & ~(0xFFF << 10)) | (imm12 << 10)
                struct.pack_into("<I", out_buf, P, insn)
            elif r_type == 280:  # R_AARCH64_CONDBR19
                delta = S + A - P
                if delta & 3 or not (-(1 << 20) <= delta < (1 << 20)):
                    raise ValueError(f"CONDBR19 out of range: {delta}")
                insn = struct.unpack_from("<I", out_buf, P)[0]
                insn = (insn & ~(0x7FFFF << 5)) | (((delta >> 2) & 0x7FFFF) << 5)
                struct.pack_into("<I", out_buf, P, insn)
            elif r_type in (282, 283):  # JUMP26 / CALL26
                delta = S + A - P
                if delta & 3 or not (-(1 << 27) <= delta < (1 << 27)):
                    raise ValueError(f"B/BL out of range: {delta}")
                insn = struct.unpack_from("<I", out_buf, P)[0]
                insn = (insn & ~0x03FFFFFF) | ((delta >> 2) & 0x03FFFFFF)
                struct.pack_into("<I", out_buf, P, insn)
            else:
                raise ValueError(
                    f"unsupported AArch64 relocation r_type={r_type} for '{sym['name']}' at 0x{P:x}"
                )

    return bytes(out_buf), total_size, sym_va_map, sorted(abs64_offsets)


def compile_link(src: Path, base_va: int, require_symbol: str | None = None,
                 force_text_entry: bool = False,
                 include_dirs: tuple[Path, ...] | list[Path] = ()) -> tuple[bytes, int, dict[str, int]]:
    """Link freestanding AArch64 C with a source-defined .text.entry section."""
    with tempfile.TemporaryDirectory(prefix="build-lmod-") as tmp:
        obj = Path(tmp) / "source.o"
        l1_entry = (require_symbol == "lmod_entry" and
                    src.resolve() == REPO / "mods/sd_loader/loader.c")
        extra: list[str] = ["-Oz"] if l1_entry else []
        for inc in include_dirs:
            extra.extend(["-I", str(Path(inc).absolute())])
        if force_text_entry:
            section_header = Path(tmp) / "lmod_section.h"
            section_header.write_text('#pragma clang section text=".text.entry"\n', encoding="ascii")
            extra.extend(["-include", str(section_header)])
        _compile_object(src, obj, *extra)
        if require_symbol is not None:
            data = obj.read_bytes()
            ranges = executable_ranges(data, base_va, require_symbol)
            flat, total, symbols = _link_object(obj, base_va)
            audit_instructions(flat, base_va, ranges, l1_entry=l1_entry)
            return flat, total, symbols
        return _link_object(obj, base_va)


def build(src: Path, name: str, slot: int | None, out: Path, target_fw: int, image: Path | None,
          include_dirs: tuple[Path, ...] | list[Path] = (), reloc: bool = False,
          oneshot: bool = False) -> None:
    if target_fw != TARGET_FW:
        raise ValueError(f"unsupported target_fw 0x{target_fw:x}; expected 0x{TARGET_FW:04x}")
    raw_name = encode_name(name)
    if any(out.resolve() == path.resolve() for path in (src, image) if path is not None):
        raise ValueError("output must be distinct from the source and image")
    if oneshot and not reloc:
        raise ValueError("--oneshot requires --reloc (LMOD v2)")
    if reloc:
        if image is not None:
            raise ValueError("--image cannot be combined with --reloc")
        load_va = 0
        offset = None
    else:
        if slot is None or not 0 <= slot < len(SLOTS):
            raise ValueError(f"slot must be in 0..{len(SLOTS) - 1} unless --reloc is set")
        load_va, _, offset = SLOTS[slot]

    with tempfile.TemporaryDirectory(prefix="build-lmod-") as tmp:
        directory = Path(tmp)
        obj = directory / "mod.o"
        section_header = directory / "lmod_section.h"
        section_header.write_text('#pragma clang section text=".text.entry"\n', encoding="ascii")
        extra: list[str] = []
        for inc in include_dirs:
            extra.extend(["-I", str(Path(inc).absolute())])
        _compile_object(src, obj, *extra, "-include", str(section_header))
        ranges = executable_ranges(obj.read_bytes(), load_va)
        if reloc:
            flat, total_size, symbols, abs64_offs = link_aarch64_elf_reloc(obj)
        else:
            flat, total_size, symbols = _link_object(obj, load_va)
            abs64_offs = []

    payload = flat.ljust(align_up(len(flat), 4), b"\0")
    entry_off = symbols["mod_main"] - load_va
    if not any(start <= entry_off < end for start, end in ranges):
        raise ValueError("mod_main does not point into executable code")
    bss_size = max(0, total_size - len(payload))

    if reloc:
        reloc_blob = b"".join(struct.pack("<I", off) for off in abs64_offs)
        tail = payload + reloc_blob
        v2_flags = AUTO_RUN | FLAG_RELOC | (FLAG_ONESHOT if oneshot else 0)
        header = ModuleHeader(
            MAGIC, ABI_VER_V2, v2_flags, target_fw, MIN_API_VER,
            0, entry_off, len(payload), bss_size, zlib.crc32(tail),
            raw_name, len(abs64_offs),
        )
    else:
        tail = payload
        header = ModuleHeader(
            MAGIC, ABI_VER, AUTO_RUN, target_fw, MIN_API_VER,
            load_va, entry_off, len(payload), bss_size, zlib.crc32(tail),
            raw_name, 0,
        )

    header.validate(tail)
    if image is not None and offset is not None:
        check_image(image, offset, header.code_size + header.bss_size)
    audit_instructions(payload, load_va, ranges)

    stream = tempfile.NamedTemporaryFile(dir=out.parent, prefix=".lmod-", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(header.pack() + tail)
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"wrote {out} ({HEADER.size + len(tail)} bytes)")


def info(path: Path) -> str:
    with path.open("rb") as stream:
        raw = stream.read(HEADER.size)
        if len(raw) != HEADER.size:
            raise ValueError("truncated 64-byte LMOD header")
        header = ModuleHeader(*HEADER.unpack(raw))
        tail = stream.read(V2_MAX_CONTIG + 4 * 65536 + 1)
    slot = header.validate(tail)
    if header.abi_ver == ABI_VER_V2:
        oneshot_s = " oneshot=1" if (header.flags & FLAG_ONESHOT) else ""
        return (
            f"LMOD {decode_name(header.name)!r} ABI={header.abi_ver} fw=0x{header.target_fw:04x} "
            f"reloc=1{oneshot_s} load_va=dynamic relocs={header.reloc_count} entry_off=0x{header.entry_off:x} "
            f"code_size={header.code_size} bss_size={header.bss_size} CRC32=0x{header.crc32:08x}"
        )
    return (
        f"LMOD {decode_name(header.name)!r} ABI={header.abi_ver} fw=0x{header.target_fw:04x} "
        f"slot={slot} load_va=0x{header.load_va:x} entry_off=0x{header.entry_off:x} "
        f"code_size={header.code_size} bss_size={header.bss_size} CRC32=0x{header.crc32:08x}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build", help="compile and package a C module")
    build_parser.add_argument("--src", type=Path, required=True)
    build_parser.add_argument("--name", required=True)
    build_parser.add_argument("--slot", type=int, default=None, help="fixed slot index (LMOD v1)")
    build_parser.add_argument("--reloc", action="store_true", help="build zero-base relocatable LMOD v2")
    build_parser.add_argument("--oneshot", action="store_true", help="mark LMOD v2 as One-Shot (reclaim arena after init)")
    build_parser.add_argument("--out", type=Path, required=True)
    build_parser.add_argument("--target-fw", type=lambda value: int(value, 0), default=TARGET_FW)
    build_parser.add_argument("--image", type=Path, help="verify the load range is zero in this image")
    build_parser.add_argument("-I", "--include-dir", action="append", type=Path, default=[],
                              help="additional C header include directory")
    info_parser = commands.add_parser("info", help="validate and describe an LMOD file")
    info_parser.add_argument("file", type=Path)
    commands.add_parser("slots", help="list supported module slots")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            if not args.reloc and args.slot is None:
                parser.error("either --slot (LMOD v1) or --reloc (LMOD v2) is required")
            build(args.src, args.name, args.slot, args.out, args.target_fw,
                  args.image, args.include_dir, reloc=args.reloc, oneshot=args.oneshot)
        elif args.command == "info":
            print(info(args.file))
        else:
            print("slot  06 offset  load_va      capacity (bytes)")
            for slot, (load_va, capacity, offset) in enumerate(SLOTS):
                off_s = f"0x{offset:06x}" if offset is not None else "-       "
                print(f"{slot:4}  {off_s}   0x{load_va:09x}  {capacity}")
    except (OSError, ValueError, RuntimeError, struct.error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
