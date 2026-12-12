#!/bin/bash
# 第三轮：1EE 热调用目标，2 × 64 KB。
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

run_range 0x0E9D9D10 32768 research/artifacts/ram/probe3_1d3b3a20.bin
run_range 0x0F7A5AA8 32768 research/artifacts/ram/probe3_1ef4b550.bin
echo "[$(date +%H:%M:%S)] PROBE3 DONE"
