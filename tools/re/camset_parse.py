#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
camset_parse.py — LUMIX DC-S5M2 相机设置备份 ``CAMSET??.DAT`` 只读解析器

来源与格式说明见 docs/15-CAMSET设置备份格式初查.md。

设计原则
--------
* **只读**：本脚本从不写入输入文件，只产生分析输出。
* **无第三方依赖**（标准库即可）；有 numpy 时自动走快路径。
* **不输出用户数据内容**：默认只导出「偏移 / 记录 ID / 记录长度」，
  payload 内容仅在 ``--dump-payload`` 时以十六进制前缀形式给出。

用法
----
    python3 tools/camset_parse.py CAMSET01.DAT                 # 段与记录统计
    python3 tools/camset_parse.py CAMSET01.DAT --json out.json # 导出记录表
    python3 tools/camset_parse.py CAMSET01.DAT --ids           # 按 ID 汇总
    python3 tools/camset_parse.py CAMSET01.DAT --gaps          # 未覆盖区
    python3 tools/camset_parse.py CAMSET01.DAT --dump-payload  # 附 payload 前缀

格式（2026-11-19 实测逆出，见 docs/15）
---------------------------------------
    0x00  "Panasonic"        16 B
    0x10  "\\0\\0DC-S5M2"     16 B  型号
    0x2c  u32 LE               ≈ 文件尾偏移
    0x30  u32 LE               对齐值（实测 0x800）
    0x34  记录流起点

    单条记录： [id : u16 LE][recsize : u16 LE][payload : recsize-4 字节]
    * 步进 = recsize（**不是** payload 长度）
    * recsize 必须 >= 4、偶数字节、不越界
    * 文件由多个「段」组成，段内 ID 大体递增；段间 ID 空间不连续
    * 空槽：id==0 且 recsize==0
    * 文件尾： FF FF 00 00 后跟 1 字节

作者：Hermes Agent　|　用途：只读格式研究
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import struct
import sys
from array import array

HEADER_LEN = 0x34
MIN_CHAIN = 8          # 认定为一个「段」所需的最少连续记录数
MAX_CHAIN = 4096       # 单段记录数上限（防御异常数据）


# ---------------------------------------------------------------- 基础读取

class CamSet:
    def __init__(self, path: str) -> None:
        with open(path, "rb") as fh:
            self.data = fh.read()
        self.n = len(self.data)
        if self.n < HEADER_LEN + 8:
            raise ValueError("文件过小，不是 CAMSET 备份")

    # -- 头部 ---------------------------------------------------------
    def header(self) -> dict:
        d = self.data
        vendor = d[0x00:0x10].strip(b"\x00").decode("latin1", "replace")
        model = d[0x10:0x20].strip(b"\x00").decode("latin1", "replace")
        tail_off = struct.unpack_from("<I", d, 0x2C)[0]
        align = struct.unpack_from("<I", d, 0x30)[0]
        return {
            "size": self.n,
            "vendor": vendor,
            "model": model,
            "declared_tail_offset": tail_off,
            "declared_align": align,
            "tail_offset_delta": self.n - tail_off,
        }

    # -- u16 视图 -----------------------------------------------------
    def _u16_getter(self):
        d, n = self.data, self.n
        try:
            import numpy as np  # type: ignore
            arr = np.frombuffer(d[:n - (n % 2)], dtype="<u2")
            return lambda j: int(arr[j]), n // 2
        except Exception:
            arr = array("H")
            arr.frombytes(d[:n - (n % 2)])
            if sys.byteorder == "big":
                arr.byteswap()
            return lambda j: arr[j], len(arr)

    # -- 记录链 DP ----------------------------------------------------
    def find_segments(self, min_chain: int = MIN_CHAIN) -> list[tuple[int, int, int]]:
        """返回 [(段起点字节, 记录数, 段结束字节), ...]，按起点排序。"""
        u16, m = self._u16_getter()
        n, d = self.n, self.data

        # g[j] = 从字节 2j 起能连续走多少条记录；nxt[j] = 下一条的 u16 索引
        g = array("i", bytes(4 * m))
        nxt = array("i", bytes(4 * m))
        for j in range(m - 1, -1, -1):
            if j + 1 >= m:
                continue
            rsz = u16(j + 1)
            if rsz < 4 or (rsz & 1):
                continue
            o = 2 * j
            if o + rsz > n:
                continue
            j2 = j + (rsz >> 1)
            g[j] = 1 + (g[j2] if j2 < m else 0)
            nxt[j] = j2

        # 贪心取不相交且尽量长的段
        order = sorted(range(m), key=lambda j: -g[j])
        used = bytearray(m)
        segs: list[tuple[int, int, int]] = []
        for j in order:
            length = g[j]
            if length < min_chain:
                break
            if length > MAX_CHAIN:
                length = MAX_CHAIN
            o = 2 * j
            cur, end = j, o
            steps = 0
            while cur >= 0 and steps < length:
                end = 2 * cur + u16(cur + 1)
                cur = nxt[cur]
                steps += 1
            lo, hi = o >> 1, end >> 1
            if hi <= lo or any(used[lo:hi]):
                continue
            used[lo:hi] = b"\x01" * (hi - lo)
            segs.append((o, steps, end))
        segs.sort()
        return segs

    # -- 展开记录 -----------------------------------------------------
    def records(self, segs: list[tuple[int, int, int]]) -> list[dict]:
        u16, _ = self._u16_getter()
        out: list[dict] = []
        for start, count, _end in segs:
            cur = start
            for _ in range(count):
                rid = u16(cur // 2)
                rsz = u16(cur // 2 + 1)
                out.append({"off": cur, "id": rid, "size": rsz, "seg": start})
                cur += rsz
        return out

    # -- 未覆盖区 -----------------------------------------------------
    def gaps(self, segs: list[tuple[int, int, int]], min_len: int = 64) -> list[tuple[int, int]]:
        cov = bytearray(self.n)
        for s, _c, e in segs:
            cov[s:e] = b"\x01" * (e - s)
        out, i = [], 0
        while i < self.n:
            if cov[i]:
                i += 1
                continue
            j = i
            while j < self.n and not cov[j]:
                j += 1
            if j - i >= min_len:
                out.append((i, j - i))
            i = j
        return out


# ---------------------------------------------------------------- 统计工具

def entropy(buf: bytes) -> float:
    if not buf:
        return 0.0
    cnt = collections.Counter(buf)
    n = len(buf)
    return -sum(c / n * math.log2(c / n) for c in cnt.values())


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="LUMIX CAMSET??.DAT 只读解析器")
    ap.add_argument("file")
    ap.add_argument("--json", metavar="OUT", help="导出记录表 JSON")
    ap.add_argument("--ids", action="store_true", help="按记录 ID 汇总")
    ap.add_argument("--gaps", action="store_true", help="列出未覆盖区")
    ap.add_argument("--dump-payload", action="store_true", help="记录里附 payload 前 16 字节")
    ap.add_argument("--min-chain", type=int, default=MIN_CHAIN)
    args = ap.parse_args(argv)

    cs = CamSet(args.file)
    h = cs.header()
    print("== 头部 ==")
    for k, v in h.items():
        print(f"  {k:<22} {v if isinstance(v, str) else hex(v) if isinstance(v, int) else v}")

    segs = cs.find_segments(args.min_chain)
    recs = cs.records(segs)
    covered = sum(e - s for s, _c, e in segs)
    print(f"\n== 段 ==\n  段数 {len(segs)}   记录 {len(recs)}   "
          f"覆盖 {covered} B / {cs.n} B = {covered / cs.n * 100:.1f}%")

    for s, c, e in segs:
        r = [x for x in recs if x["seg"] == s]
        ids = [x["id"] for x in r]
        ent = entropy(cs.data[s:e])
        # 熵高且 ID 跨度离谱 ⇒ 大概率是高熵数据块被误判成记录链，标注出来
        suspect = ent > 5.0 and max(ids) > 0x1000
        print(f"  @0x{s:07x}  记录 {c:>4}  到 0x{e:07x}  跨度 {e - s:>7}B  "
              f"ID 0x{min(ids):04x}-0x{max(ids):04x}  熵 {ent:.2f}"
              + ("  [疑数据块/伪记录链]" if suspect else ""))

    szs = [r["size"] for r in recs]
    print(f"\n== 记录长度 ==\n  min {min(szs)}  max {max(szs)}  "
          f"中位 {sorted(szs)[len(szs) // 2]}")
    print("  最常见:", collections.Counter(szs).most_common(8))

    if args.ids:
        print("\n== ID 汇总（出现次数 >= 2 的前 30 个）==")
        cnt = collections.Counter(r["id"] for r in recs)
        for rid, c in cnt.most_common(30):
            if c < 2:
                break
            lens = sorted({r["size"] for r in recs if r["id"] == rid})
            print(f"  id=0x{rid:04x}({rid:>5})  x{c:<3} 长度集合 {lens[:6]}")

    if args.gaps:
        print("\n== 未覆盖区 ==")
        for o, l in sorted(cs.gaps(segs), key=lambda x: -x[1])[:20]:
            print(f"  @0x{o:07x} 长 {l:>8}  熵 {entropy(cs.data[o:o + 4096]):.2f}  "
                  f"头 {cs.data[o:o + 16].hex(' ')}")

    if args.json:
        out = []
        for r in recs:
            item = {"off": r["off"], "id": r["id"], "size": r["size"], "seg": r["seg"]}
            if args.dump_payload:
                p = r["off"] + 4
                item["payload_head"] = cs.data[p:p + 16].hex()
            out.append(item)
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"header": h, "segments": [
                {"start": s, "records": c, "end": e} for s, c, e in segs
            ], "records": out}, fh, indent=1, ensure_ascii=False)
        print(f"\n已导出 {len(out)} 条记录 -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
