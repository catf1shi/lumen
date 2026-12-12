#!/bin/bash
# RTOS 已知模块的有界重试 dump 队列。
# 只重试 0x75 的瞬时 USB 错误；每个范围连续 5 次无进展就停止，避免死磕坏地址。
set -u
cd "$(dirname "$0")/../.."

run_range() {
  local base="$1" count="$2" out="$3"
  local prev=-1 stalls=0
  for i in $(seq 1 300); do
    python3 tools/probes/rtos_resume.py --device --chunk 4096 \
      --base "$base" --count "$count" --out "$out"
    local rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "[$(date +%H:%M:%S)] DONE $out (rc=0)"
      return 0
    fi
    local cur
    cur=$(wc -c < "$out" 2>/dev/null || echo 0)
    echo "[$(date +%H:%M:%S)] attempt $i rc=$rc size=$cur"
    if [ "$cur" -eq "$prev" ]; then
      stalls=$((stalls + 1))
    else
      stalls=0
    fi
    prev="$cur"
    if [ "$stalls" -ge 5 ]; then
      echo "[$(date +%H:%M:%S)] STALL $out (no progress 5x)"
      return 1
    fi
    sleep 2
  done
  echo "[$(date +%H:%M:%S)] GIVEUP $out (300 attempts)"
  return 1
}

run_range 0x0F800000 131072 research/artifacts/ram/rtos_1f000000.bin
run_range 0x0E580000 524288 research/artifacts/ram/rtos_1cb00000.bin
run_range 0x0F600000 524288 research/artifacts/ram/rtos_1ec00000.bin
echo "[$(date +%H:%M:%S)] QUEUE DONE"
