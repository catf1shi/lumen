#!/bin/bash
# Dump the camera's compressed Linux kernel from DRAM.
#
# Facts this relies on (see docs/84):
#   physical 0x4_00200000, length 5,625,856 bytes, gzip-compressed
#   protocol: physical = 0x4_00000000 + 2 * index  ->  index = 0x100000
#
# Usage:
#   tools/probes/dump_kernel.sh head     # ~5 seconds: verify the gzip magic
#   tools/probes/dump_kernel.sh full     # ~1.5 hours: resumable full dump + gunzip
#
# Prerequisites: camera in service mode (USB 04DA:2370), nobody else using it,
# battery fresh, and the USB link kept alive (this script polls continuously).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
OUT="${OUT:-$REPO/research/artifacts/ram/kernel_gz.bin}"
HEAD="${HEAD:-$REPO/research/artifacts/ram/kernel_gz_head.bin}"
LOG="${LOG:-$REPO/research/artifacts/ram/kernel_dump.log}"
IMAGE="${IMAGE:-$REPO/research/artifacts/ram/kernel_13.8mb.bin}"

INDEX=0x100000            # 0x4_00200000 / 2
COUNT=2812928             # 5,625,856 / 2

cd "$REPO"

case "${1:-head}" in
head)
    echo "== sanity check: first 4 KiB of the kernel region =="
    rm -f "$HEAD" "$HEAD.json"
    python3 tools/probes/ram_dump.py dump "$INDEX" 2048 "$HEAD" --log /tmp/khead.log
    python3 - "$HEAD" <<'PY'
import sys
d = open(sys.argv[1], 'rb').read()
print(f"read {len(d)} bytes")
print(f"first 16 bytes: {d[:16].hex(' ')}")
if d[:3] == b'\x1f\x8b\x08':
    print("gzip magic PRESENT -> the kernel region is where docs/84 predicts")
    print("run: tools/probes/dump_kernel.sh full")
elif d[:4] == b'\x00\x00\x00\x00':
    print("starts with zeros -- camera may not have finished booting, or the")
    print("kernel sits at a different offset. Do NOT start the full dump yet.")
else:
    print("no gzip magic; inspect the first bytes above before proceeding")
PY
    ;;

full)
    echo "== full dump: $COUNT halfwords from index 0x$(printf %X $INDEX) =="
    echo "   expected: 5,625,856 bytes -> $OUT"
    echo "   resumable; safe to interrupt and rerun with --resume"
    echo "   log: $LOG"
    python3 tools/probes/ram_dump.py --delay 0.002 dump "$INDEX" "$COUNT" "$OUT" \
        --resume --log "$LOG"
    ls -l "$OUT"
    python3 - "$OUT" "$IMAGE" <<'PY'
import gzip, io, struct, sys
src, dst = sys.argv[1], sys.argv[2]
d = open(src, 'rb').read()
print(f"dumped {len(d)} bytes")
if d[:3] != b'\x1f\x8b\x08':
    print("ERROR: not gzip; check the head dump first"); sys.exit(1)
try:
    img = gzip.GzipFile(fileobj=io.BytesIO(d)).read()
except Exception as e:
    print(f"ERROR: gunzip failed: {e}")
    print("the dump may be incomplete; rerun with --resume")
    sys.exit(1)
print(f"decompressed: {len(img)} bytes")
magic = img[56:60]
if magic == b'ARM' + bytes([0x64]):
    to, isz, flags = struct.unpack_from('<QQQ', img, 8)
    print(f"ARM64 Image header OK: text_offset=0x{to:X} "
          f"image_size=0x{isz:X} ({isz/1048576:.2f} MB) flags=0x{flags:X}")
    open(dst, 'wb').write(img)
    print(f"wrote {dst}")
    print()
    print("next:  ./s5m2-emulator/emulator/run.sh --kernel", dst,
          "--dtb work/dtb/s5m2-emulator.dtb")
else:
    print(f"no ARM64 magic at +56 (got {magic!r}); raw output kept at {src}")
    sys.exit(1)
PY
    ;;

*)
    sed -n '2,16p' "$0"
    exit 1
    ;;
esac
