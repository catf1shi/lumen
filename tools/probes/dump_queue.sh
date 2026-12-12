#!/bin/bash
# 安全地址 dump 队列 —— 所有地址都已在 docs/67 里验证过可读
cd "$(dirname "$0")/../.."
LOG=research/artifacts/ram/queue.log
run(){
  echo "[$(date +%H:%M:%S)] 开始 $3 ($2 半字)" >> "$LOG"
  python3 -u tools/probes/ram_dump.py --delay 0.002 dump "$1" "$2" "$3" --resume --log "$3.log" >> "$LOG" 2>&1
  rc=$?
  echo "[$(date +%H:%M:%S)] 结束 $3 rc=$rc" >> "$LOG"
  sleep 2
}
run 0x01B80000 1048576 research/artifacts/ram/kernel_2mb.bin     # 0x4_03700000 + 2 MB  内核
run 0x0F680000  524288 research/artifacts/ram/rtos_1ed00000.bin  # 0x4_1ED00000 + 1 MB  RTOS 模块头
run 0x0F800000  131072 research/artifacts/ram/rtos_1f000000.bin  # 0x4_1F000000 + 256 KB
echo "[$(date +%H:%M:%S)] 队列全部完成" >> "$LOG"
