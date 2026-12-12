#!/usr/bin/env python3
"""build_sddat.py -- Compile, link, self-test, and package /SD.DAT for S5M2 V3.7.

Produces a 129,024-byte standalone Stage-1 SPL (/SD.DAT) that hooks 01_loader1's
nand_read (0x08205E08) so ch==0 reads 05_program and 06_compress_pr directly from
any official or custom S5M2 UPD (.BIN/.UPD) file in the FAT32 root directory,
decrypting 5-round AES-128-CBC on the fly.

Security rule (AGENTS.md):
  The 16-byte AES-128 key is NEVER hardcoded in source files. Pass it via --key.
  The generated SD.DAT embeds the expanded round keys and MUST NOT be published.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging import aes_pure  # noqa: E402

CAVE_VA = 0x08216000
CAVE_LIMIT = 0x0821C000   # DDR-PHY firmware starts at 0x0821C000
HOOK_VA = 0x08205E08
LOADER1_BASE_VA = 0x08200000
LOADER1_HDR_LEN = 0x800   # 2 KiB container header in 01_loader1.bin
ORIG_INSN = 0xA9BC53F3    # stp x19, x20, [sp, #-0x40]!


def build_aes5_eq_tables(key: bytes) -> tuple[bytes, bytes, bytes]:
    """Build Equivalent Inverse Cipher tables for 5-round AES-128:
      - g_aes_rk[6][4] (96 B): rk[0], InvMixColumns(rk[1..4]), rk[5], each word LE uint32 of BE bytes
      - g_td0[256] (1024 B): Td0 table for InvSubBytes+InvMixColumns
      - g_inv_sbox[256] (256 B): InvSBox
    """
    cipher = aes_pure.AES(key, rounds=5)
    rk_words = []
    for r in range(6):
        rk = list(cipher.rk[r])
        if 1 <= r <= 4:
            aes_pure.AES._inv_mix_columns(rk)
        rk_b = bytes(rk)
        for c in range(4):
            w_be = int.from_bytes(rk_b[4 * c : 4 * c + 4], "big")
            rk_words.append(w_be)
    rk_bytes = struct.pack("<24I", *rk_words)

    m9, m11, m13, m14 = aes_pure.MUL[9], aes_pure.MUL[11], aes_pure.MUL[13], aes_pure.MUL[14]
    td0_words = []
    for x in range(256):
        s = aes_pure.INV_SBOX[x]
        w = (m14[s] << 24) | (m9[s] << 16) | (m13[s] << 8) | m11[s]
        td0_words.append(w)
    td0_bytes = struct.pack("<256I", *td0_words)
    isb_bytes = bytes(aes_pure.INV_SBOX)
    return rk_bytes, td0_bytes, isb_bytes


def run_host_aes_selftest(src_c: Path, work_dir: Path, rk_b: bytes, td0_b: bytes, isb_b: bytes) -> None:
    """Compile sd_hook.c with -DHOST_TEST and verify bit-exact AES-5-CBC decryption
    against real S5m2_V37.bin ciphertext & decrypted 05_program / 06_compress_pr."""
    upd_path = REPO / "firmware/S5m2_V37.bin"
    prog_ref = REPO / "work/dec_v37_full/05_program.bin"
    comp_ref = REPO / "work/dec_v37_full/06_compress_pr.bin"
    if not (upd_path.exists() and prog_ref.exists() and comp_ref.exists()):
        print("[selftest] skipped (reference files missing)")
        return

    harness_c = work_dir / "host_aes_harness.c"
    harness_c.write_text(
        """#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

uint32_t g_aes_rk[6][4];
uint32_t g_td0[256];
uint8_t  g_inv_sbox[256];

void aes5_cbc_decrypt_inplace(uint8_t *buf, uint32_t nblocks, const uint8_t iv_in[16]);

int main(int argc, char **argv) {
    if (argc != 5) return 2;
    FILE *ft = fopen(argv[1], "rb");
    if (!ft) return 3;
    if (fread(g_aes_rk, 1, sizeof(g_aes_rk), ft) != sizeof(g_aes_rk)) return 4;
    if (fread(g_td0, 1, sizeof(g_td0), ft) != sizeof(g_td0)) return 5;
    if (fread(g_inv_sbox, 1, sizeof(g_inv_sbox), ft) != sizeof(g_inv_sbox)) return 6;
    fclose(ft);

    uint8_t iv[16];
    FILE *fi = fopen(argv[2], "rb");
    if (!fi || fread(iv, 1, 16, fi) != 16) return 7;
    fclose(fi);

    FILE *fc = fopen(argv[3], "rb");
    if (!fc) return 8;
    fseek(fc, 0, SEEK_END);
    long sz = ftell(fc);
    fseek(fc, 0, SEEK_SET);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf || (long)fread(buf, 1, (size_t)sz, fc) != sz) return 9;
    fclose(fc);

    aes5_cbc_decrypt_inplace(buf, (uint32_t)(sz / 16), iv);

    FILE *fo = fopen(argv[4], "wb");
    if (!fo || (long)fwrite(buf, 1, (size_t)sz, fo) != sz) return 10;
    fclose(fo);
    free(buf);
    return 0;
}
"""
    )

    bin_path = work_dir / "host_aes_test"
    subprocess.run(
        ["clang", "-O2", "-DHOST_TEST", str(src_c), str(harness_c), "-o", str(bin_path)],
        check=True,
    )

    tables_file = work_dir / ".tmp_tables.bin"
    iv_file = work_dir / ".tmp_iv.bin"
    ct_file = work_dir / ".tmp_ct.bin"
    pt_file = work_dir / ".tmp_pt.bin"
    try:
        tables_file.write_bytes(rk_b + td0_b + isb_b)
        with open(upd_path, "rb") as f:
            hdr = f.read(8192)
            cnt = struct.unpack_from("<I", hdr, 0x2E8)[0]
            entries = {}
            for i in range(cnt):
                rec = hdr[0x2EC + i * 92 : 0x2EC + (i + 1) * 92]
                nm = rec[:12].split(b"\0", 1)[0].decode("ascii", "replace")
                off, sz, _, flags = struct.unpack_from("<4I", rec, 12)
                if nm in ("program", "compress_pr") and sz > 0:
                    entries[nm] = (off, sz, flags, rec[60:76])

            tests = [
                # (name, ref_path, start_sector, num_sectors)
                ("program", prog_ref, 0, 4),        # sector 0 (aux16 IV)
                ("program", prog_ref, 1, 0x0D29),   # full rtos.bin (random-access IV from sec 0)
                ("compress_pr", comp_ref, 0, 4),    # header (aux16 IV)
                ("compress_pr", comp_ref, 4, 512),  # LZ4 start (random-access IV from sec 3)
            ]
            for nm, rpath, start_sec, nsec in tests:
                off, _, _, aux_iv = entries[nm]
                base = off + 0x200
                if start_sec == 0:
                    iv = aux_iv
                else:
                    f.seek(base + (start_sec - 1) * 512 + 496)
                    iv = f.read(16)
                f.seek(base + start_sec * 512)
                ct = f.read(nsec * 512)
                iv_file.write_bytes(iv)
                ct_file.write_bytes(ct)
                subprocess.run(
                    [str(bin_path), str(tables_file), str(iv_file), str(ct_file), str(pt_file)],
                    check=True,
                )
                got = pt_file.read_bytes()
                with open(rpath, "rb") as rf:
                    rf.seek(start_sec * 512)
                    exp = rf.read(nsec * 512)
                if got != exp:
                    raise RuntimeError(
                        f"HOST AES-5 mismatch on {nm} sec={start_sec} n={nsec}!\n"
                        f"  got[:32]={got[:32].hex()}\n  exp[:32]={exp[:32].hex()}"
                    )
                print(
                    f"[selftest] PASS {nm:11s} sec=0x{start_sec:04x} n=0x{nsec:04x} "
                    f"({len(got):7d} B) sha256={hashlib.sha256(got).hexdigest()[:16]}..."
                )
    finally:
        for p in (tables_file, iv_file, ct_file, pt_file, harness_c, bin_path):
            if p.exists():
                p.unlink()


def align_up(v: int, a: int) -> int:
    if a <= 1:
        return v
    return (v + a - 1) & ~(a - 1)


def link_aarch64_elf(obj_path: Path, base_va: int, ext_blobs: dict[str, tuple[bytes, int]]) -> tuple[bytes, int, dict[str, int]]:
    """Minimal deterministic ELF64 AArch64 static linker placing .text.entry at base_va.
    Returns (flat_init_bytes, total_mem_size_including_bss, symbol_va_map).
    """
    data = obj_path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise RuntimeError("Not a 64-bit little-endian ELF object")
    e_machine = struct.unpack_from("<H", data, 18)[0]
    if e_machine != 183:  # EM_AARCH64
        raise RuntimeError(f"Expected EM_AARCH64 (183), got {e_machine}")

    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)

    sections = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh = struct.unpack_from("<IIQQQQIIQQ", data, off)
        sections.append(
            {
                "idx": i,
                "name_off": sh[0],
                "type": sh[1],
                "flags": sh[2],
                "addr": sh[3],
                "offset": sh[4],
                "size": sh[5],
                "link": sh[6],
                "info": sh[7],
                "align": max(1, sh[8]),
                "entsize": sh[9],
            }
        )

    shstr = sections[e_shstrndx]
    shstr_bytes = data[shstr["offset"] : shstr["offset"] + shstr["size"]]

    def get_str(blob: bytes, idx: int) -> str:
        end = blob.find(b"\0", idx)
        return blob[idx:end].decode("utf-8", "replace")

    for s in sections:
        s["name"] = get_str(shstr_bytes, s["name_off"])

    # Partition allocatable sections (SHF_ALLOC = 0x2)
    SHT_PROGBITS = 1
    SHT_SYMTAB = 2
    SHT_RELA = 4
    SHT_NOBITS = 8
    SHF_ALLOC = 0x2
    SHF_EXECINSTR = 0x4
    SHF_WRITE = 0x1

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
        raise RuntimeError(f"Expected exactly 1 .text.entry section, found {len(entry_secs)}")

    # Assign virtual addresses
    cur = base_va
    sec_va: dict[int, int] = {}
    out_buf = bytearray()

    def place_progbits(sec: dict) -> None:
        nonlocal cur
        cur = align_up(cur, sec["align"])
        pad = (cur - base_va) - len(out_buf)
        if pad > 0:
            out_buf.extend(b"\x00" * pad)
        sec_va[sec["idx"]] = cur
        raw = data[sec["offset"] : sec["offset"] + sec["size"]]
        out_buf.extend(raw)
        cur += sec["size"]

    for s in entry_secs + text_secs + rodata_secs:
        place_progbits(s)

    # Place synthesized external blobs (g_aes_rk, g_td0, g_inv_sbox) in rodata area
    ext_va: dict[str, int] = {}
    for sym_name, (blob, alignment) in ext_blobs.items():
        cur = align_up(cur, alignment)
        pad = (cur - base_va) - len(out_buf)
        if pad > 0:
            out_buf.extend(b"\x00" * pad)
        ext_va[sym_name] = cur
        out_buf.extend(blob)
        cur += len(blob)

    for s in data_secs:
        place_progbits(s)

    init_end = cur
    for s in bss_secs:
        cur = align_up(cur, s["align"])
        sec_va[s["idx"]] = cur
        cur += s["size"]
    total_end = cur

    # Parse symbol table
    if symtab_sec is None:
        raise RuntimeError("No SHT_SYMTAB found")
    strtab = sections[symtab_sec["link"]]
    strtab_bytes = data[strtab["offset"] : strtab["offset"] + strtab["size"]]
    nsyms = symtab_sec["size"] // symtab_sec["entsize"]
    syms = []
    sym_va_map: dict[str, int] = dict(ext_va)
    for i in range(nsyms):
        off = symtab_sec["offset"] + i * symtab_sec["entsize"]
        st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", data, off)
        name = get_str(strtab_bytes, st_name)
        va = None
        if st_shndx == 0:
            if name in ext_va:
                va = ext_va[name]
        elif st_shndx == 0xFFF1:  # SHN_ABS
            va = st_value
        elif st_shndx in sec_va:
            va = sec_va[st_shndx] + st_value
        syms.append({"name": name, "shndx": st_shndx, "val": st_value, "va": va})
        if name and va is not None:
            sym_va_map[name] = va

    # Apply RELA relocations
    for rsec in rela_secs:
        target_idx = rsec["info"]
        if target_idx not in sec_va:
            # Skip non-allocated sections like .eh_frame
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
                raise RuntimeError(
                    f"Unresolved symbol '{sym['name']}' (idx={r_sym}, r_type={r_type}) "
                    f"referenced from {sections[target_idx]['name']}+0x{r_offset:x}"
                )
            S = sym["va"]
            A = r_addend
            P = target_base + r_offset
            buf_off = P - base_va

            if r_type == 257:  # R_AARCH64_ABS64
                struct.pack_into("<Q", out_buf, buf_off, (S + A) & 0xFFFFFFFFFFFFFFFF)
            elif r_type == 261:  # R_AARCH64_PREL32
                struct.pack_into("<i", out_buf, buf_off, (S + A - P))
            elif r_type == 274:  # R_AARCH64_ADR_PREL_LO21
                delta = S + A - P
                if not (-(1 << 20) <= delta < (1 << 20)):
                    raise RuntimeError(f"ADR_PREL_LO21 out of range: {delta}")
                insn = struct.unpack_from("<I", out_buf, buf_off)[0]
                immlo = delta & 0x3
                immhi = (delta >> 2) & 0x7FFFF
                insn = (insn & ~((0x3 << 29) | (0x7FFFF << 5))) | (immlo << 29) | (immhi << 5)
                struct.pack_into("<I", out_buf, buf_off, insn)
            elif r_type == 275:  # R_AARCH64_ADR_PREL_PG_HI21
                page_delta = (((S + A) & ~0xFFF) - (P & ~0xFFF)) >> 12
                if not (-(1 << 20) <= page_delta < (1 << 20)):
                    raise RuntimeError(f"ADRP out of range: {page_delta}")
                insn = struct.unpack_from("<I", out_buf, buf_off)[0]
                immlo = page_delta & 0x3
                immhi = (page_delta >> 2) & 0x7FFFF
                insn = (insn & ~((0x3 << 29) | (0x7FFFF << 5))) | (immlo << 29) | (immhi << 5)
                struct.pack_into("<I", out_buf, buf_off, insn)
            elif r_type in (277, 278, 284, 285, 286, 299):
                shift = {277: 0, 278: 0, 284: 1, 285: 2, 286: 3, 299: 4}[r_type]
                lo12 = (S + A) & 0xFFF
                if lo12 & ((1 << shift) - 1):
                    raise RuntimeError(f"Unaligned LDST lo12=0x{lo12:x} for r_type={r_type} ({sym['name']})")
                imm12 = (lo12 >> shift) & 0xFFF
                insn = struct.unpack_from("<I", out_buf, buf_off)[0]
                insn = (insn & ~(0xFFF << 10)) | (imm12 << 10)
                struct.pack_into("<I", out_buf, buf_off, insn)
            elif r_type in (282, 283):  # JUMP26 / CALL26
                delta = S + A - P
                if delta & 3 or not (-(1 << 27) <= delta < (1 << 27)):
                    raise RuntimeError(f"B/BL out of range: {delta}")
                insn = struct.unpack_from("<I", out_buf, buf_off)[0]
                insn = (insn & ~0x03FFFFFF) | ((delta >> 2) & 0x03FFFFFF)
                struct.pack_into("<I", out_buf, buf_off, insn)
            else:
                raise RuntimeError(
                    f"Unsupported AArch64 relocation r_type={r_type} for {sym['name']} at 0x{P:x}"
                )

    print(
        f"[link] base=0x{base_va:08x} init_end=0x{init_end:08x} ({init_end - base_va} B) "
        f"bss_end=0x{total_end:08x} (total {total_end - base_va} B / {CAVE_LIMIT - base_va} B cave)"
    )
    return bytes(out_buf), total_end - base_va, sym_va_map


def main() -> int:
    ap = argparse.ArgumentParser(description="Build 2-file recovery /SD.DAT for S5M2 V3.7")
    ap.add_argument("--key", required=True, help="32-hex-char S5M2 AES-128 key (from docs/79)")
    ap.add_argument("--src", default=str(Path(__file__).resolve().parent / "sd_hook.c"))
    ap.add_argument("--loader1", default=str(REPO / "work/dec_v37_full/01_loader1.bin"))
    ap.add_argument("--out", default=str(REPO / "work/sd-recovery/SD.DAT"))
    ap.add_argument("--skip-selftest", action="store_true")
    args = ap.parse_args()

    key = bytes.fromhex(args.key.strip())
    if len(key) != 16:
        raise ValueError("AES-128 key must be 16 bytes (32 hex chars)")

    src_c = Path(args.src)
    work_dir = Path(args.out).resolve().parent
    work_dir.mkdir(parents=True, exist_ok=True)

    rk_b, td0_b, isb_b = build_aes5_eq_tables(key)
    print(f"[aes5] tables ready: rk={len(rk_b)} B, td0={len(td0_b)} B, isb={len(isb_b)} B")

    if not args.skip_selftest:
        run_host_aes_selftest(src_c, work_dir, rk_b, td0_b, isb_b)

    # Cross-compile sd_hook.c -> AArch64 ELF object
    obj_path = work_dir / "sd_hook.o"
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
        "-c", str(src_c),
        "-o", str(obj_path),
    ]
    print("[cc] " + " ".join(cmd))
    subprocess.run(cmd, check=True)

    ext_blobs = {
        "g_aes_rk": (rk_b, 16),
        "g_td0": (td0_b, 16),
        "g_inv_sbox": (isb_b, 16),
    }
    flat, total_sz, syms = link_aarch64_elf(obj_path, CAVE_VA, ext_blobs)

    if syms.get("_sd_hook_entry") != CAVE_VA:
        raise RuntimeError(f"_sd_hook_entry at 0x{syms.get('_sd_hook_entry', 0):x}, expected 0x{CAVE_VA:x}")
    if CAVE_VA + total_sz > CAVE_LIMIT:
        raise RuntimeError(
            f"Payload + BSS exceeds 24 KiB cave: 0x{CAVE_VA + total_sz:x} > 0x{CAVE_LIMIT:x}"
        )

    for nm in ("_sd_hook_entry", "sd_nand_read", "g_aes_rk", "g_td0", "g_inv_sbox"):
        print(f"[sym]  {nm:16s} = 0x{syms[nm]:08x}")

    # Patch 01_loader1.bin
    l1_raw = bytearray(Path(args.loader1).read_bytes())
    if len(l1_raw) != 0x20000:
        raise RuntimeError(f"Expected 01_loader1.bin size 0x20000, got 0x{len(l1_raw):x}")

    hook_off = LOADER1_HDR_LEN + (HOOK_VA - LOADER1_BASE_VA)
    orig = struct.unpack_from("<I", l1_raw, hook_off)[0]
    if orig != ORIG_INSN:
        raise RuntimeError(f"Unexpected instruction at 0x{HOOK_VA:x}: 0x{orig:08x} != 0x{ORIG_INSN:08x}")

    branch_delta = CAVE_VA - HOOK_VA
    branch_insn = 0x14000000 | ((branch_delta >> 2) & 0x03FFFFFF)
    struct.pack_into("<I", l1_raw, hook_off, branch_insn)

    cave_off = LOADER1_HDR_LEN + (CAVE_VA - LOADER1_BASE_VA)
    cave_end = LOADER1_HDR_LEN + (CAVE_LIMIT - LOADER1_BASE_VA)
    if any(b != 0 for b in l1_raw[cave_off:cave_end]):
        raise RuntimeError("01_loader1 zero cave 0x08216000..0x0821BFFF is not all zero!")
    l1_raw[cave_off : cave_off + len(flat)] = flat

    sd_dat = bytes(l1_raw[LOADER1_HDR_LEN:])
    assert len(sd_dat) == 129024
    out_path = Path(args.out)
    out_path.write_bytes(sd_dat)
    print(
        f"[out]  {out_path} ({len(sd_dat)} B) sha256={hashlib.sha256(sd_dat).hexdigest()}"
    )

    # Optional capstone disassembly check
    try:
        from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        print("[disasm] Hook site 0x08205E08:")
        for insn in md.disasm(sd_dat[HOOK_VA - LOADER1_BASE_VA : HOOK_VA - LOADER1_BASE_VA + 12], HOOK_VA):
            print(f"  0x{insn.address:08x}: {insn.mnemonic:8s} {insn.op_str}")
        print("[disasm] Entry trampoline 0x08216000:")
        for insn in md.disasm(flat[:64], CAVE_VA):
            print(f"  0x{insn.address:08x}: {insn.mnemonic:8s} {insn.op_str}")
    except ImportError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
