#!/usr/bin/env bash
# dump_loop.sh —— 自动重启的 dump 循环（macOS 上 libusb 上下文无法重建，
# 所以每次中断都换一个新进程；效果等同于手动重跑脚本）。
#
# 用法：bash tools/probes/dump_loop.sh <起始索引> <半字数> <输出文件>
# 例：  bash tools/probes/dump_loop.sh 0xAF8479 19600 research/artifacts/ram/rootfs_inode.bin
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
START="${1:?起始索引}"; COUNT="${2:?半字数}"; OUT="${3:?输出文件}"
for i in $(seq 1 200); do
  python3 -u tools/probes/ram_read.py dump "$START" "$COUNT" --out "$OUT" --resume
  rc=$?
  if [ $rc -eq 0 ]; then
    echo "== 完成 =="
    exit 0
  fi
  echo "-- 第 ${i} 次中断（rc=${rc}），请拔插 USB 线；3 秒后自动重启脚本 --"
  sleep 3
done
echo "== 放弃：中断次数过多 =="
exit 1
