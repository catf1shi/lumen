#!/bin/bash
set -euo pipefail
root=$(git rev-parse --show-toplevel)
cd "$root"
if [ "$#" -ne 1 ]; then
  echo "Usage: $0 NEW_CARD.raw" >&2
  exit 2
fi
card=$1
mkdir -p "$(dirname "$card")"
update=firmware/S5m2_V37.bin
want=99180a1738d74d0d0062e146dd0f239f65cb5bca6b49a8d2a1a94a8018d93ffa
digest() { shasum -a 256 "$1" | cut -d' ' -f1; }
test "$(digest "$update")" = "$want"
python3 s5m2-emulator/emulator/tools/make-sd-card.py "$card"
if command -v mcopy >/dev/null && command -v mdir >/dev/null; then
  volume="$card@@4194304"
  mcopy -i "$volume" "$update" ::/S5m2_V37.bin
  mdir -i "$volume" ::/
  readback=$(mktemp)
  trap 'rm -f "$readback"' EXIT
  mcopy -o -i "$volume" ::/S5m2_V37.bin "$readback"
  test "$(digest "$readback")" = "$want"
else
  mp=$(mktemp -d)
  disk=
  trap 'if [ -n "$disk" ]; then hdiutil detach "$disk" || true; fi; rmdir "$mp" 2>/dev/null || true' EXIT
  attached=$(hdiutil attach -nomount -imagekey diskimage-class=CRawDiskImage "$card")
  disk=$(awk 'NR==1 {print $1}' <<<"$attached")
  partition=$(awk 'NR==2 {print $1}' <<<"$attached")
  test -n "$partition"
  /sbin/mount_msdos -o nobrowse "$partition" "$mp"
  cat "$update" > "$mp/S5m2_V37.bin"
  rm -f "$mp/._S5m2_V37.bin"
  diskutil unmount "$partition"
  /sbin/mount_msdos -o rdonly,nobrowse "$partition" "$mp"
  ls -la "$mp/"
  test "$(digest "$mp/S5m2_V37.bin")" = "$want"
  diskutil unmount "$partition"
  hdiutil detach "$disk"
  disk=
fi
echo "Verified root /S5m2_V37.bin; size $(wc -c <"$update") bytes; SHA-256 $want"
