#!/bin/bash
# 第二轮有界探查：SD 驱动代码候选区，6 × 64 KB。
# 跳过 0x1E13A000（band3，已有 176 KB）。
set -u
cd "$(dirname "$0")/../.."

run_range() {
  local base="$1" count="$2" out="$3"
  local prev=-1 stalls=0
  for i in $(seq 1 30); do
    python3 tools/probes/rtos_resume.py --device --chunk 4096 \
      --base "$base" --count "$count" --out "$out"
    local rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "[$(date +%H:%M:%S)] DONE $out (rc=0)"
      return 0
    fi
    local cur
    if [ -f "$out" ]; then cur=$(wc -c < "$out"); else cur=0; fi
    echo "[$(date +%H:%M:%S)] attempt $i rc=$rc size=$cur"
    if [ "$cur" -eq "$prev" ]; then stalls=$((stalls + 1)); else stalls=0; fi
    prev="$cur"
    if [ "$stalls" -ge 5 ]; then
      echo "[$(date +%H:%M:%S)] STALL $out"
      return 1
    fi
    sleep 2
  done
  return 1
}

run_range 0x0E800000 32768 research/artifacts/ram/probe2_1d000000.bin
run_range 0x0F060000 32768 research/artifacts/ram/probe2_1e0c0000.bin
run_range 0x0F080000 32768 research/artifacts/ram/probe2_1e100000.bin
run_range 0x0F0B8000 32768 research/artifacts/ram/probe2_1e170000.bin
run_range 0x0F0E0000 32768 research/artifacts/ram/probe2_1e1c0000.bin
run_range 0x0F100000 32768 research/artifacts/ram/probe2_1e200000.bin
echo "[$(date +%H:%M:%S)] PROBE2 DONE"
