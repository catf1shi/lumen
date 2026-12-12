#!/usr/bin/env python3
"""a64.py -- tiny AArch64 disassembly/structure helper library for raw RAM dumps.

Design notes
------------
* We do NOT re-implement an AArch64 decoder.  We drive `llvm-objdump` (the
  Xcode one) over a minimal ELF built by `raw2elf.py`, and parse its text
  output.  LLVM's decoder is authoritative: words it cannot decode are
  printed as `<unknown>`, all-zero words as `udf #0x0`, other data words as
  floating-point / `udf` / `hint` noise.  That gives us a per-word
  "is this really an instruction" oracle for free.
* Addresses are physical addresses (the ELF is built at the dump's PA), so
  `bl`/`b`/`adrp` immediates are directly comparable with other dumps.

Public API
----------
    insns = disasm(blob, base)              -> list[Insn]
    insns = disasm_file(path, base)
    Insn: .addr .word .mn .ops .text .code(bool)
    branch_target(insn) -> int|None
    imm_operands(insn) -> list[int]
    CATEGORIES / category(mn)
"""
from __future__ import annotations

import os
import re
import struct
import subprocess
import sys
import tempfile

LLVM_OBJDUMP = os.environ.get(
    "LLVM_OBJDUMP",
    "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump",
)
RAW2ELF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw2elf.py")

LINE_RE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\S+)(.*)$")
IMM_RE = re.compile(r"#(-?0x[0-9a-f]+|-?\d+)")
TARGET_RE = re.compile(r"^(-?0x[0-9a-f]+)\b")
ANNOT_RE = re.compile(r"\s*<[^>]*>")

# ---------------------------------------------------------------------------
# instruction validity oracle
# ---------------------------------------------------------------------------

#: mnemonics that only ever appear when the "instruction" is really data
DATA_MN = {"udf", "hint"}


class Insn:
    __slots__ = ("addr", "word", "mn", "ops", "text")

    def __init__(self, addr, word, mn, ops, text):
        self.addr = addr
        self.word = word
        self.mn = mn
        self.ops = ops.strip()
        self.text = text

    @property
    def code(self) -> bool:
        """Heuristic: is this word plausibly a real instruction?

        <unknown> is never code.  `udf #0x0` is a zero word.  Floating point /
        SIMD mnemonics and stray `udf #0x1` are overwhelmingly data in these
        dumps (verified by hand on several islands), but they are counted as
        *suspicious* rather than silently dropped: see `suspect`.
        """
        if self.mn == "<unknown>":
            return False
        if self.mn == "udf":
            return False
        return True

    @property
    def suspect(self) -> bool:
        """Code-shaped word that is probably still data (fp/simd/1-op junk)."""
        return self.code and (self.mn.startswith(("f", "ld1", "ld2", "ld3", "ld4",
                                                  "st1", "st2", "st3", "st4",
                                                  "sq", "uq", "shl", "ushr", "sshr",
                                                  "xtn", "uxtl", "sxtl", "dup",
                                                  "ins", "umov", "smov", "movi",
                                                  "bic", "orr.b", "eor.b")))

    def __repr__(self):
        return f"<{self.addr:#x} {self.mn} {self.ops}>"


def _run_objdump(elf: str, start: int, stop: int) -> str:
    cmd = [LLVM_OBJDUMP, "-d", "--print-imm-hex", "--disassemble-zeroes",
           f"--start-address={start:#x}", f"--stop-address={stop:#x}", elf]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return out.stdout


def _parse(text: str):
    out = []
    for line in text.splitlines():
        m = LINE_RE.match(line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        word = int(m.group(2), 16)
        rest = m.group(3) + m.group(4)
        # objdump prints "mnemonic<TAB>operands  // comment"
        parts = rest.split(None, 1)
        mn = parts[0]
        ops = parts[1] if len(parts) > 1 else ""
        ops = ops.split("//")[0].strip()
        # objdump appends a symbolic annotation to in-section targets, e.g.
        # "bl 0x41ee58da0 <.text+0x58da0>"; strip it so operands stay numeric.
        ops = ANNOT_RE.sub("", ops).strip()
        out.append(Insn(addr, word, mn, ops, line))
    return out


_CACHE: dict[tuple[str, int, int], list[Insn]] = {}


def disasm_file(path: str, base: int, stop: int | None = None) -> list[Insn]:
    """Disassemble a raw binary at physical address `base`."""
    key = (os.path.abspath(path), base, stop or 0)
    if key in _CACHE:
        return _CACHE[key]
    blob = open(path, "rb").read()
    if stop is None:
        stop = base + len(blob)
    tmp = tempfile.NamedTemporaryFile(suffix=".elf", delete=False)
    tmp.close()
    subprocess.run([sys.executable, RAW2ELF, path, tmp.name, hex(base)],
                   check=True, capture_output=True)
    insns = _parse(_run_objdump(tmp.name, base, stop))
    os.unlink(tmp.name)
    _CACHE[key] = insns
    return insns


def disasm(blob: bytes, base: int, stop: int | None = None) -> list[Insn]:
    tmp = tempfile.NamedTemporaryFile(suffix=".bin", delete=False)
    tmp.write(blob)
    tmp.close()
    try:
        return disasm_file(tmp.name, base, stop)
    finally:
        os.unlink(tmp.name)


# ---------------------------------------------------------------------------
# operand helpers
# ---------------------------------------------------------------------------

LEGACY_TARGET_MN = {"b", "bl", "cbz", "cbnz", "tbz", "tbnz", "adr", "adrp"}


def branch_target(i: Insn) -> int | None:
    """Absolute target of a PC-relative branch / adr, if the mnemonic has one."""
    mn = i.mn
    if mn not in LEGACY_TARGET_MN and not mn.startswith("b."):
        return None
    ops = i.ops
    # b.cond 0x41ee1234  /  b 0x...  /  tbz w0, #3, 0x...  / adrp x0, 0x41ee0000
    m = TARGET_RE.search(ops.split()[-1]) if ops else None
    if not m:
        return None
    try:
        return int(m.group(1), 16)
    except ValueError:
        return None


def reg_ops(i: Insn) -> str:
    """Operands with PC-relative targets replaced by '?' (register side only)."""
    tgt = branch_target(i)
    if tgt is None:
        return i.ops
    return i.ops.replace(f"{tgt:#x}", "?")


def imm_operands(i: Insn) -> list[int]:
    return [int(m.group(1), 0) for m in IMM_RE.finditer(i.ops)]


# ---------------------------------------------------------------------------
# coarse classification (for histograms)
# ---------------------------------------------------------------------------

def category(mn: str) -> str:
    if mn == "<unknown>":
        return "unknown"
    if mn in ("udf", "hint"):
        return "data"
    if mn == "ret":
        return "ret"
    if mn == "bl":
        return "bl"
    if mn == "blr":
        return "blr"
    if mn == "b":
        return "b"
    if mn.startswith("b."):
        return "bcond"
    if mn in ("cbz", "cbnz", "tbz", "tbnz"):
        return "bcmp"
    if mn in ("br", "braa", "brab", "braaz", "brabz"):
        return "br"
    if mn in ("blr", "blraa", "blrab", "blraaz", "blrabz"):
        return "blr"
    if mn in ("adr", "adrp"):
        return "adr"
    if mn in ("ldr", "ldrb", "ldrh", "ldrsb", "ldrsh", "ldrsw", "ldur", "ldurb",
              "ldurh", "ldursb", "ldursh", "ldursw", "ldp", "ldnp", "ldxr", "ldaxr",
              "ldar", "ldarb", "ldarh", "ld1", "ld2", "ld3", "ld4"):
        return "load"
    if mn in ("str", "strb", "strh", "stur", "sturb", "sturh", "stp", "stnp",
              "stxr", "stlxr", "stlr", "stlrb", "stlrh", "st1", "st2", "st3", "st4"):
        return "store"
    if mn in ("mov", "movz", "movn", "movk", "orr", "and", "eor", "bic", "orn",
              "eon", "ands", "tst", "mvn"):
        return "logic"
    if mn in ("add", "adds", "sub", "subs", "cmp", "cmn", "neg", "negs", "adc", "sbc"):
        return "arith"
    if mn in ("lsl", "lsr", "asr", "ror", "ubfx", "sbfx", "bfi", "bfxil", "ubfiz",
              "sbfiz", "extr", "ubfm", "sbfm", "bfm", "sxtb", "sxth", "sxtw",
              "uxtb", "uxth", "ubf", "rev", "rev16", "rev32", "clz", "rbit"):
        return "bitf"
    if mn in ("mul", "madd", "msub", "mneg", "umull", "smull", "umulh", "smulh",
              "udiv", "sdiv", "smaddl", "umaddl", "smsubl", "umsubl"):
        return "muldiv"
    if mn in ("csel", "csinc", "csinv", "csneg", "cset", "csetm", "cinc", "cinv",
              "cneg", "ccmp", "ccmn"):
        return "csel"
    if mn in ("mrs", "msr", "sys", "sysl", "at", "dc", "ic", "tlbi", "dsb", "dmb",
              "isb", "wfi", "wfe", "sev", "sevl", "yield", "eret", "svc", "hvc",
              "smc", "brk", "hlt", "clrex", "esb", "sb", "ssbb", "pssbb", "csdb",
              "autiasp", "paciasp", "autibsp", "pacibsp", "xpaclri", "bti"):
        return "sys"
    if mn == "nop":
        return "nop"
    if mn.startswith(("f", "sq", "uq", "ld1", "ld2", "ld3", "ld4", "st1", "st2",
                      "st3", "st4", "dup", "ins", "umov", "smov", "movi", "xtn",
                      "uxtl", "sxtl", "shl", "ushr", "sshr", "addv", "umaxv",
                      "smaxv", "uminv", "sminv", "cnt", "not", "tbl", "tbx",
                      "zip", "uzp", "trn", "ext", "bsl", "bit", "bif", "cm", "fc",
                      "scv", "ucv", "fcvt", "scvtf")):
        return "simd"
    return "other"


# ---------------------------------------------------------------------------
# word-level helpers used by several scripts
# ---------------------------------------------------------------------------

def read_words(blob: bytes) -> list[int]:
    n = len(blob) // 4
    return list(struct.unpack_from(f"<{n}I", blob, 0))


def is_arm64_branch_family(w: int) -> bool:
    """Very cheap opcode-page test, independent of the disassembler."""
    top = w >> 24
    return top in (0x14, 0x94, 0x54, 0x34, 0x35, 0x36, 0x37, 0x17, 0xB4, 0xB5)


def is_bl(w: int) -> bool:
    return (w & 0xFC000000) == 0x94000000


def is_b(w: int) -> bool:
    return (w & 0xFC000000) == 0x14000000


def bl_target(w: int, pc: int) -> int:
    imm = w & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + imm * 4


def b_target(w: int, pc: int) -> int:
    return bl_target(w, pc)


def fmt_hist(counts: dict[str, int], total: int, n: int = 30) -> str:
    lines = []
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:n]:
        lines.append(f"  {k:<10} {v:>8}  {100.0 * v / total:6.2f}%")
    return "\n".join(lines)
