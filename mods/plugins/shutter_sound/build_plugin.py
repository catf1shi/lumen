"""Build and verify the relocatable SHUTTER.LMD for the V3.7 audio path."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.packaging.build_lmod import HEADER, ModuleHeader, TARGET_FW, build


def build_shutter(out):
    if out.suffix.upper() != ".LMD":
        raise ValueError("Expected an .LMD output filename")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as directory:
        candidate = Path(directory) / out.name
        build(Path(__file__).with_name("shutter_sound.c"), "SHUTTER",
              None, candidate, TARGET_FW, None, reloc=True)
        data = candidate.read_bytes()
        ModuleHeader(*HEADER.unpack_from(data)).validate(data[HEADER.size:])
        os.replace(candidate, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "work/lmod/SHUTTER.LMD")
    build_shutter(parser.parse_args().out)
