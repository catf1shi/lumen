#!/bin/bash
cd "$(dirname "$0")/../.."
while pgrep -f "eeprom_dump.sh|ram_dump.py" >/dev/null; do sleep 10; done
echo "[$(date +%H:%M:%S)] 开始 dump SRAM 0x08000000 + 4 MB" >> research/artifacts/ram/sram_queue.log
python3 -u tools/probes/dump5c.py 0x08000000 0x400000 research/artifacts/ram/sram_4mb.bin >> research/artifacts/ram/sram_queue.log 2>&1
echo "[$(date +%H:%M:%S)] SRAM 完成" >> research/artifacts/ram/sram_queue.log
