"""Prepare a LUMIX/LUTS tree. Input directories are numbered in argument order."""
import argparse
import math
from pathlib import Path
import struct
import zlib

MAX_BANKS = 8
RECORD = struct.Struct("<III64s")
HEADER = struct.Struct("<4sIII")


def title(value):
    raw = value.encode("utf-16-le")
    if not raw or len(raw) > 62 or any(ord(c) < 32 for c in value):
        raise ValueError(f"Invalid title (1–31 UTF-16 units): {value!r}")
    return raw


def convert(path):
    """Full-range RGB, red varies fastest. Reject unsupported input domains."""
    size = None
    data = bytearray()
    name = path.stem
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        tokens = line.split("#", 1)[0].split()
        if not tokens:
            continue
        key, *args = tokens
        if key == "TITLE" and args and not data:
            name = " ".join(args).strip('"')
        elif key == "LUT_3D_SIZE" and len(args) == 1 and size is None:
            size = int(args[0])
            if size not in (9, 17, 33):
                raise ValueError(f"{path}: expected a 9, 17 or 33 grid")
        elif key in ("DOMAIN_MIN", "DOMAIN_MAX") and not data:
            if list(map(float, args)) != [float(key == "DOMAIN_MAX")] * 3:
                raise ValueError(f"{path}: unsupported DOMAIN")
        elif size and len(tokens) == 3 and len(data) < 6 * size**3:
            rgb = list(map(float, tokens))
            if any(not math.isfinite(v) or not 0 <= v <= 1 for v in rgb):
                raise ValueError(f"{path}:{number}: RGB outside [0,1]")
            data.extend(struct.pack("<3H", *(round(v * 65535) for v in rgb)))
        else:
            raise ValueError(f"{path}:{number}: unexpected directive or data")
    if not size or len(data) != 6 * size**3:
        raise ValueError(f"{path}: missing LUT samples")
    return title(name), size, data


def prepare(root, banks):
    if not 1 <= len(banks) <= MAX_BANKS:
        raise ValueError("Supply 1–8 bank directories")
    dest = root / "LUMIX" / "LUTS"
    if dest.exists():
        raise FileExistsError(f"Use an empty staging directory, already exists: {dest}")
    rows, files = bytearray(), {}
    for bank, folder in enumerate(banks, 1):
        items = sorted((p for p in folder.iterdir() if p.suffix.lower() == ".cube"),
                       key=lambda p: (p.name.casefold(), p.name))
        if not 1 <= len(items) <= 39:
            raise ValueError(f"{folder}: expected 1–39 .cube files")
        start = len(rows)
        rows.extend(RECORD.pack(len(items), 0, 0, title(folder.name)))
        for slot, path in enumerate(items, 1):
            label, grid, data = convert(path)
            files[f"B{bank:02}S{slot:02}.LUT"] = data
            rows.extend(RECORD.pack(grid, len(data), zlib.crc32(data), label))
        struct.pack_into("<I", rows, start+4, zlib.crc32(rows[start:]))
    dest.mkdir(parents=True)
    for name, data in files.items():
        (dest / name).write_bytes(data)
    index = HEADER.pack(b"LUT1", len(banks), len(rows), zlib.crc32(rows))
    (dest / "INDEX.BIN").write_bytes(index + rows)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("banks", nargs="+", type=Path)
    args = parser.parse_args()
    print(prepare(args.output, args.banks))
