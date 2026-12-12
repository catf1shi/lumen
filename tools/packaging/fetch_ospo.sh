#!/usr/bin/env bash
# fetch_ospo.sh —— 下载 DC-S5M2(Ver2) 的官方 GPL 源码包（全部）
# 用法：bash tools/fetch_ospo.sh [目标目录]
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$REPO/firmware/ospo}"
BASE="https://ospo.panasonic.com/oss/source/dsc/DC-S5M2_Ver2"
PAGE="https://ospo.panasonic.com/oss/dsc/DC-S5M2%28Ver2%29.html"
mkdir -p "$OUT"

UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"

echo "== 拉取发布页以取得完整清单 =="
LIST="$(mktemp)"
curl -sSL -m 60 -A "$UA" "$PAGE" | grep -oE "$BASE/[^\"']+" | sort -u > "$LIST"
N=$(wc -l < "$LIST" | tr -d ' ')
echo "共 $N 个包"

ok=0; skip=0; fail=0
while read -r url; do
  [ -z "$url" ] && continue
  f="$OUT/$(basename "$url")"
  if [ -s "$f" ]; then skip=$(( ${skip:-0} + 1 )); continue; fi
  if curl -sSL -m 900 -A "$UA" -C - "$url" -o "$f"; then
    printf "  ✓ %-42s %s\n" "$(basename "$url")" "$(du -h "$f" | cut -f1)"
    ok=$(( ${ok:-0} + 1 ))
  else
    printf "  ✗ %s\n" "$(basename "$url")"
    fail=$(( ${fail:-0} + 1 ))
  fi
done < "$LIST"
rm -f "$LIST"
echo "完成：新增 $ok，已存在 $skip，失败 $fail"
