#!/bin/bash
# 全量 36 位 RTOS dump：0x4_1CB00000–0x4_20E00000（67 MB）。
# 0x75 约 0.4 KB/s，预计 40–50 小时；严格只读、可恢复、有界重试。
set -u
cd "$(dirname "$0")/../.."
LOG=research/artifacts/ram/rtos_full.log
exec > >(tee -a "$LOG") 2>&1

BASE=0x0E580000          # (0x4_1CB00000 - 0x4_00000000)/2
COUNT=0x2180000          # 0x4300000 / 2，67 MB
OUT=research/artifacts/ram/rtos_full.bin

prev=-1
stalls=0
for i in $(seq 1 1000); do
  python3 tools/probes/rtos_resume.py --device --chunk 65536 \
    --base "$BASE" --count "$COUNT" --out "$OUT"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "[$(date +%H:%M:%S)] FULL DONE $OUT"
    exit 0
  fi
  if [ -f "$OUT" ]; then cur=$(wc -c < "$OUT"); else cur=0; fi
  echo "[$(date +%H:%M:%S)] attempt $i rc=$rc size=$cur"
  if [ "$cur" -eq "$prev" ]; then
    stalls=$((stalls + 1))
  else
    stalls=0
  fi
  prev="$cur"
  if [ "$stalls" -ge 10 ]; then
    echo "[$(date +%H:%M:%S)] STALL $OUT（连续 10 次无进展；请拔插 USB 后重跑）"
    exit 1
  fi
  sleep 3
done
echo "[$(date +%H:%M:%S)] GIVEUP $OUT"
exit 1
