"""Read-only V3.7 LUT audit. Compare installed NAND with the powered-off copy."""
import argparse
import hashlib
import mmap
import re
from collections import Counter
from pathlib import Path
import runpy
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]


def trace_blocks(path, old, new, reader):
    # s5m2.c s5m2_nand_trace, s5m2_nand_write. Count commands, not bytes.
    # This cannot attribute intermediary blocks absent from both snapshots.
    events = []
    pattern = re.compile(rb'NANDTRACE cmd=(0x\w+) page=(0x\w+) dma=(0x\w+)')
    seen = 0
    with path.open('rb') as log:
        for number, line in enumerate(log, 1):
            match = pattern.search(line)
            if not match:
                continue
            seen += 1
            cmd, page, dma = (int(v, 16) for v in match.groups())
            op = cmd & 0xc020ff00
            if op in (0x40202100, 0x40001000):
                kind = 'erase' if op == 0x40001000 else 'program'
                events.append((page // reader['PAGES_PER_BLOCK'], kind, number, dma))
    if not seen:
        raise ValueError('missing S5M2_NAND_TRACE records')
    print('trace records', seen, 'program/erase commands', len(events))
    for name in old:
        blocks = {v // reader['RAW_BLOCK_SIZE'] for v in old[name]+new[name]}
        hits = [e for e in events if e[0] in blocks]
        counts = Counter(e[1] for e in hits)
        print(name, 'endpoint blocks', len(blocks), 'program', counts['program'],
              'erase', counts['erase'], 'lines', (hits[0][2], hits[-1][2]) if hits else '-')
        if name in ('lut_data', 'lut2_data') and hits:
            raise AssertionError(f'{name} NAND commands: {hits[:3]}')


def audit(before, after, stock, trace=None):
    sys.path.insert(0, str(ROOT))
    from tools.guards.boot_guard import entries_of
    emu = ROOT / "s5m2-emulator/emulator/tools"
    sys.path.insert(0, str(emu))
    reader = runpy.run_path(str(emu / "prepare-nand-boot.py"))
    entries = {e["name"]: e for e in entries_of(stock.read_bytes())}
    block = reader["BLOCK_SIZE"]

    def capture(path):
        parts, positions = {}, {}
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as raw:
            blocks = reader["logical_blocks"](raw)
            program = struct.unpack_from("<I", raw, blocks[0]+454)[0]*512
            delta = entries["program"]["ram_hint"] - program
            assert delta == 0x60000 and block == 0x20000
            for name in ("lut_data", "lut2_data", "menu_save", "eep_ow_a", "eep_ow_b"):
                item = entries[name]
                # docs/98. The packed file's payload offset is not a partition address.
                start, size = item["ram_hint"] - delta, item["size"]
                assert start % block == size % block == 0
                lb = start // block
                positions[name] = [blocks[i] for i in range(lb, lb + size//block)]
                data = reader["read_blocks"](raw, blocks, lb, size)
                if name.startswith("eep_"):
                    for offset, length in ((0x7c00, 82), (0x100d9, 4), (0x100f1, 0x163)):
                        parts[f"{name}+{offset:#x}"] = data[offset:offset+length]
                else:
                    parts[name] = data
        return parts, positions

    old, pos = capture(before)
    new, post = capture(after)
    if trace:
        trace_blocks(trace, pos, post, reader)
    for name, data in old.items():
        print(name, len(data), hashlib.sha256(data).hexdigest()[:16], 'same' if new[name] == data else 'CHANGED')
    for name in pos:
        diff = [i for i, (a, b) in enumerate(zip(pos[name], post[name])) if a != b]
        if diff:
            print(name, 'remapped logical blocks within partition', diff)
    if old != new:
        raise AssertionError("Protected LUT data changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--trace", type=Path, help="QEMU log with S5M2_NAND_TRACE enabled")
    parser.add_argument("--stock", type=Path, default=ROOT/"firmware/S5m2_V37.bin")
    args = parser.parse_args()
    audit(args.before, args.after, args.stock, args.trace)
