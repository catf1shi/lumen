#!/usr/bin/env bash
# 一键续读 squashfs 目录表（18,884 B ≈ 9442 个半字）
# 用法：bash tools/probes/dump_dir.sh
# 看到「请拔插 USB 线」就拔掉再插回，脚本会自动继续。
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec python3 -u tools/probes/ram_read.py --auto-wait dump 0xAFD102 9442 \
     --out research/artifacts/ram/rootfs_dir.bin --resume
