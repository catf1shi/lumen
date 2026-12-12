#!/usr/bin/env python3
"""Wrap a raw binary blob in a minimal ELF64 AArch64 executable image.

Why: llvm-objdump (and every other objdump) refuses to disassemble a bare
binary; GNU binutils has `-b binary -m aarch64`, Apple's llvm-objdump does
not.  Emitting a 3-header ELF is enough to make `llvm-objdump -d` produce
address-accurate disassembly of a RAM dump.

Usage:
    python3 analysis/tools/raw2elf.py <in.bin> <out.elf> <vaddr-hex>

    # then, e.g.
    llvm-objdump -d --no-show-raw-insn \
        --start-address=0x41EE00000 --stop-address=0x41EE00200 out.elf

The file offset 0 of <in.bin> maps to virtual/physical address <vaddr>.
We deliberately keep the section's sh_addr == vaddr so that immediates
(b/bl targets, adrp pages) print in real PA space and can be diffed
directly against other dumps.
"""
import struct
import sys

ELF_HDR_SIZE = 64
PHDR_SIZE = 56
SHDR_SIZE = 64

EHDR = struct.Struct("<4sBBBBB7xHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")
SHDR = struct.Struct("<IIQQQQIIQQ")


def build(blob: bytes, vaddr: int) -> bytes:
    # layout: [ehdr][phdr][shdr .text][shdr .shstrtab][shdr null]  ... data
    n_ph = 1
    data_off = 0x1000
    shstr = b"\x00.text\x00.shstrtab\x00"
    shstr_off = data_off + len(blob)
    shstr_off = (shstr_off + 7) & ~7
    shoff = ELF_HDR_SIZE + PHDR_SIZE  # section headers right after phdrs

    ehdr = EHDR.pack(
        b"\x7fELF",
        2,  # ELFCLASS64
        1,  # ELFDATA2LSB
        1,  # EV_CURRENT
        0,  # ELFOSABI_NONE
        0,  # ABIVERSION
        2,  # ET_EXEC
        183,  # EM_AARCH64
        1,  # EV_CURRENT
        vaddr,  # e_entry
        ELF_HDR_SIZE,  # e_phoff
        shoff,  # e_shoff
        0,  # e_flags
        ELF_HDR_SIZE,
        PHDR_SIZE,
        n_ph,
        SHDR_SIZE,
        3,  # e_shnum: null, .text, .shstrtab
        2,  # e_shstrndx
    )

    phdr = PHDR.pack(
        1,  # PT_LOAD
        5,  # PF_R|PF_X
        data_off,  # p_offset
        vaddr,  # p_vaddr
        vaddr,  # p_paddr
        len(blob),  # p_filesz
        len(blob),  # p_memsz
        0x1000,  # p_align
    )

    sh_null = SHDR.pack(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    sh_text = SHDR.pack(
        1,  # sh_name -> ".text"
        1,  # SHT_PROGBITS
        6,  # SHF_ALLOC|SHF_EXECINSTR
        vaddr,
        data_off,
        len(blob),
        0,
        0,
        4,
        0,
    )
    sh_shstr = SHDR.pack(
        7,  # sh_name -> ".shstrtab"
        3,  # SHT_STRTAB
        0,
        0,
        shstr_off,
        len(shstr),
        0,
        0,
        1,
        0,
    )

    out = bytearray()
    out += ehdr + phdr + sh_null + sh_text + sh_shstr
    out += b"\x00" * (data_off - len(out))
    out += blob
    out += b"\x00" * (shstr_off - len(out))
    out += shstr
    return bytes(out)


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst, vaddr = argv[1], argv[2], int(argv[3], 0)
    with open(src, "rb") as f:
        blob = f.read()
    if vaddr & 3:
        print("warning: vaddr not 4-byte aligned", file=sys.stderr)
    with open(dst, "wb") as f:
        f.write(build(blob, vaddr))
    print(f"{dst}: {len(blob)} bytes @ 0x{vaddr:x}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
