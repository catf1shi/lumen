#!/bin/bash
# 有界探查：从采样图挑 5 个 64 KB 未知代码区做小 dump。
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

# 5 个 64 KB 探针（base = low32/2）
run_range 0x0E600000 32768 research/artifacts/ram/probe_1cc00000.bin
run_range 0x0E620000 32768 research/artifacts/ram/probe_1cc40000.bin
run_range 0x0E650000 32768 research/artifacts/ram/probe_1cca0000.bin
run_range 0x0E660000 32768 research/artifacts/ram/probe_1ccc0000.bin
run_range 0x0E800000 32768 research/artifacts/ram/probe_1d000000.bin
echo "[$(date +%H:%M:%S)] PROBE DONE"
