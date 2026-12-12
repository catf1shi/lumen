#!/usr/bin/env python3
"""解析 S5M2 录制质量表（PTP 0x9408[0x06000010] 响应里的子标签 0x0600001A）。

S5M2 实测：子标签 0x0600001A = 690 B = 6 B 头（count u16 / stride u16 / cur u16，实测 38 / 18 / 0x01FF）+ 38 × 18 B。
字段布局（本仓库 2026-11-22 从 38 条实测记录反推，尚未逐字段确证）：

    [0:2]  quality_id
    [2:4]  frame_rate × 100（2398=23.98, 2997=29.97, 4795=47.95, 5994=59.94, 11988=119.88）
    [4:6]  常量 0x8000
    [6:8]  分辨率码（实测取值 0/2/3/4/8/0x19/0x1A；3 疑为 4K 16:9，0x1A 疑为 5.9K/3.8K）
    [8:10] 模式标志（0x0110 / 0x1110）
    [10:12] 码率 Mbps（实测 100/150/200）
    [12:18] 其余标志（0/1）

用途：判断目标档位（4K 59.94p @ 50 Mbps）是否在表里 —— 这是"能否只靠改参数解锁"的前置判据。

用法：
    python3 tools/quality_table.py /tmp/quality_s5m2.bin
    python3 tools/quality_table.py cap.bin --want-fps 59.94 --want-mbps 50
"""
from __future__ import annotations

import argparse
import struct
import sys

TAG = b"\x1a\x00\x00\x06"          # 0x0600001A 小端


def find_table(d: bytes):
    for i in range(len(d) - 8):
        if d[i:i + 4] == TAG:
            ln = struct.unpack_from("<I", d, i + 4)[0]
            if 8 <= ln <= len(d) - i:
                return i + 8, ln
    return None, None


def parse(d: bytes):
    off, ln = find_table(d)
    if off is None:
        raise SystemExit("没找到子标签 0x0600001A")
    count, stride, cur = struct.unpack_from("<HHH", d, off)   # 实测：count/stride/cur 均为 u16
    recs = d[off + 6:off + ln]
    rows = []
    for i in range(count):
        r = recs[i * stride:(i + 1) * stride]
        if len(r) < 18:
            break
        qid, fps, f46, res, flags, mbps = struct.unpack_from("<6H", r, 0)
        rest = r[12:18]
        rows.append(dict(idx=i, qid=qid, fps=fps / 100.0, res=res,
                         flags=flags, mbps=mbps, rest=rest.hex()))
    return dict(count=count, stride=stride, cur=cur, rows=rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--want-fps", type=float)
    ap.add_argument("--want-mbps", type=int)
    a = ap.parse_args()
    t = parse(open(a.file, "rb").read())
    print(f"质量表：count={t['count']} stride={t['stride']} current_qid={t['cur']:#06x}")
    print(f"{'#':>3} {'qid':>6} {'fps':>7} {'res':>5} {'flags':>7} {'Mbps':>5}  rest")
    for r in t["rows"]:
        print(f"{r['idx']:3d} {r['qid']:6d} {r['fps']:7.2f} {r['res']:5d} "
              f"{r['flags']:#07x} {r['mbps']:5d}  {r['rest']}")
    mbps = sorted({r["mbps"] for r in t["rows"]})
    print(f"\n码率集合: {mbps}")
    if a.want_fps and a.want_mbps:
        hits = [r for r in t["rows"] if abs(r["fps"] - a.want_fps) < 0.05 and r["mbps"] == a.want_mbps]
        print(f"\n目标 {a.want_fps:g}p @ {a.want_mbps} Mbps：" +
              (f"命中 {len(hits)} 条 → {[(h['qid'], h['res']) for h in hits]}" if hits
               else "**不存在**（假设 B：表里没有这条记录）"))


if __name__ == "__main__":
    main()
