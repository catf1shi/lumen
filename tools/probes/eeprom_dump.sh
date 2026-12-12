#!/bin/bash
cd "$(dirname "$0")/../.."
run(){ echo "[$(date +%H:%M:%S)] 开始 $3" >>research/artifacts/ram/eeprom_queue.log
  python3 -u tools/probes/ram_dump.py --delay 0.002 dump "$1" "$2" "$3" --resume --log "$3.log" >>research/artifacts/ram/eeprom_queue.log 2>&1
  echo "[$(date +%H:%M:%S)] 结束 $3 rc=$?" >>research/artifacts/ram/eeprom_queue.log; sleep 2; }
# ow @ 0x4_0F810000, 128 KB  (index = 0x07C08000)
run 0x07C08000 65536 research/artifacts/ram/eeprom_ow.bin
# adj @ 0x4_0F850000, 128 KB (index = 0x07C28000)
run 0x07C28000 65536 research/artifacts/ram/eeprom_adj.bin
# fix @ 0x4_0F870000, 128 KB (index = 0x07C38000)
run 0x07C38000 65536 research/artifacts/ram/eeprom_fix.bin
# temp @ 0x4_15D5A1B0, 8 KB (index = 0x0AEA D0D8)
run 0x0AEAD0D8 4096 research/artifacts/ram/eeprom_temp.bin
echo "[$(date +%H:%M:%S)] EEPROM 全部完成" >>research/artifacts/ram/eeprom_queue.log
