#!/bin/bash
# 主队列（1F/1CB/1EC）完成后的 follow-up：
#   1) 补满 1ED（已知全 FF，仅为“所有分区”完整性）
#   2) 对 66 MB 做 1KB/64KB 覆盖采样，找非零/非 FF 的候选区
# 只读 0x75，无写设备；有界重试。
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
      echo "[$(date +%H:%M:%S)] STALL $out"
      return 1
    fi
    sleep 2
  done
  return 1
}

# 1ED：0x4_1ED00000，index 0x0F680000，1 MB
run_range 0x0F680000 524288 research/artifacts/ram/rtos_1ed00000.bin

# 66 MB 覆盖采样；每次失败后从 JSON 续跑
for i in $(seq 1 100); do
  python3 tools/probes/rtos_sample.py --device \
    --base 0x0E580000 --span 0x4300000 \
    --out research/artifacts/ram/rtos_sample.json
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "[$(date +%H:%M:%S)] SAMPLE DONE"
    break
  fi
  echo "[$(date +%H:%M:%S)] sample attempt $i rc=$rc"
  sleep 3
done
echo "[$(date +%H:%M:%S)] FOLLOWUP DONE"
