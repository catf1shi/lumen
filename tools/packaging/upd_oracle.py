#!/usr/bin/env python3
"""LUMIX UPD 分区目录检查器（跨平台，纯标准库，无需相机）。

用途：把「分区表 + h1 判据 + aux16 字段」这三件事一次打印清楚，用于：
  1) 核对某个官方包的分区计数（加密 / 明文 / 空项）
  2) 确认 h1 = 分区明文内容哈希（含全零/全 FF 空分区的一致性检查）
  3) 统计每分区 aux16 字段的非零字节分布（CBC 每分区 IV 的结构证据）

只读本地文件，不联网、不接触设备。

用法：
    python3 tools/upd_oracle.py path/to/S5___V29.bin
    python3 tools/upd_oracle.py a.bin --json out.json
    python3 tools/upd_oracle.py a.bin --targets program,rootfs1,dtb   # 只打印这几项详情

输出说明：
  - h1(ZERO)/h1(0xFF) 命中 -> 该分区的明文逻辑上是全零 / 全 FF（空分区）
  - aux 非零字节区间 -> 若恒为 [0..15] 则与「每分区 16 字节 IV」一致
"""
import argparse
import hashlib
import json
import struct
import sys

ENTRY = 92
COUNT_WINDOWS = range(0x100, 0x1000)          # count 字段的搜索范围
KNOWN_TABLE_OFFSETS = (0x2EC, 0x2DC, 0x2CC, 0x2FC)


def find_table(buf):
    """返回 (count_offset, table_offset, count)。

    布局（S5M2 V37 / DC-S5 V2.9 均实测）：
        count_offset   = 0x2E8   (u32)
        table_offset   = count_offset + 4
        每项 92 字节：name[12] addrA size addrB flags sha256[32] aux[32]
    """
    for off in COUNT_WINDOWS:
        if off + 4 > len(buf):
            break
        count = struct.unpack_from("<I", buf, off)[0]
        if not (8 <= count <= 300):
            continue
        p = off + 4
        name = buf[p:p + 12].split(b"\x00")[0]
        if len(name) < 2 or not all(32 <= c < 127 or c in (0x5F, 0x2D, 0x2E) for c in name):
            continue
        flags = struct.unpack_from("<I", buf, p + 24)[0]
        if flags > 8:
            continue
        return off, off + 4, count
    for off in KNOWN_TABLE_OFFSETS:
        p = off
        name = buf[p:p + 12].split(b"\x00")[0]
        if len(name) >= 2 and all(32 <= c < 127 or c in (0x5F, 0x2D, 0x2E) for c in name):
            return None, off, _count_entries(buf, off)
    raise SystemExit("未找到分区表：请贴一份前 4 KiB 的 hexdump 以便扩展探测")


def _count_entries(buf, table_off):
    n = 0
    while True:
        p = table_off + n * ENTRY
        if p + ENTRY > len(buf):
            break
        name = buf[p:p + 12].split(b"\x00")[0]
        if len(name) < 2 or not all(32 <= c < 127 or c in (0x5F, 0x2D, 0x2E) for c in name):
            break
        if struct.unpack_from("<I", buf, p + 24)[0] > 8:
            break
        n += 1
    return n


def parse_entries(buf, table_off, count):
    out = []
    for i in range(count):
        p = table_off + i * ENTRY
        name = buf[p:p + 12].split(b"\x00")[0].decode("ascii", "replace")
        addr_a, size, addr_b, flags = struct.unpack_from("<IIII", buf, p + 12)
        sha = buf[p + 28:p + 60]
        aux = buf[p + 60:p + 92]
        nz = [j for j, b in enumerate(aux) if b]
        out.append(dict(
            idx=i, name=name, flags=flags, off=addr_a, ram_hint=addr_b, size=size,
            h1=sha.hex(), aux16=aux[:16].hex(), aux_nonzero=nz,
            aux_nonzero_span=[nz[0], nz[-1]] if nz else None,
        ))
    return out


def annotate(buf, entries):
    """给每项补 h1 语义判定与数据区熵。"""
    import collections
    import math
    for e in entries:
        size = e["size"]
        if size and e["off"] + size <= len(buf):
            seg = buf[e["off"]:e["off"] + min(size, 65536)]
            c = collections.Counter(seg)
            L = len(seg)
            e["entropy"] = round(-sum(v / L * math.log2(v / L) for v in c.values()), 3)
            e["head"] = seg[:16].hex()
        else:
            e["entropy"] = None
            e["head"] = None
        if not size:
            e["h1_semantic"] = "empty"
            continue
        if hashlib.sha256(b"\x00" * size).digest() == bytes.fromhex(e["h1"]):
            e["h1_semantic"] = "zeros"
        elif hashlib.sha256(b"\xff" * size).digest() == bytes.fromhex(e["h1"]):
            e["h1_semantic"] = "0xFF"
        else:
            e["h1_semantic"] = "content"
    return entries


def main():
    ap = argparse.ArgumentParser(description="LUMIX UPD 分区目录检查器")
    ap.add_argument("upd")
    ap.add_argument("--json", help="把解析结果写到此 JSON")
    ap.add_argument("--targets", help="只详细打印这些分区（逗号分隔）")
    args = ap.parse_args()

    buf = open(args.upd, "rb").read()
    count_off, table_off, count = find_table(buf)
    entries = annotate(buf, parse_entries(buf, table_off, count))

    print(f"file      : {args.upd}  ({len(buf):,} B)")
    print(f"magic     : {buf[0:4]!r}   block={struct.unpack_from('<I', buf, 4)[0] if len(buf) > 8 else '?'}")
    print(f"model_id  : {buf[0x0C:0x1C].split(chr(0).encode())[0]!r}")
    if len(buf) > 0x44:
        print(f"img_size  : {struct.unpack_from('<I', buf, 0x3C)[0]:,}   crc32={struct.unpack_from('<I', buf, 0x40)[0]:#010x}")
    print(f"table     : count@{count_off and hex(count_off)} -> {count} 项 @ {hex(table_off)}  (entry={ENTRY} B)")
    print(f"data区起点: {hex(min((e['off'] for e in entries if e['size']), default=0))}")

    enc = [e for e in entries if e["flags"] == 3]
    plain = [e for e in entries if e["flags"] == 2 and e["size"] > 0]
    empty = [e for e in entries if e["size"] == 0]
    print(f"\n计数: 加密(flags=3)={len(enc)}  明文(flags=2,size>0)={len(plain)}  空项={len(empty)}"
          f"  => 非空分区合计 {len(enc) + len(plain)}")
    print(f"  空项: {', '.join(e['name'] for e in empty) or '无'}")
    print(f"  明文: {', '.join(e['name'] for e in plain) or '无'}")

    spans = {}
    for e in enc:
        spans.setdefault(str(e["aux_nonzero_span"]), []).append(e["name"])
    print("\naux16 字段非零字节区间分布（加密分区）：")
    for span, names in spans.items():
        print(f"  {span}: {len(names)} 项  例 {', '.join(names[:3])}")
    plain_ok = all(not e["aux_nonzero"] for e in plain)
    print(f"  明文分区的 aux 是否全零: {'是' if plain_ok else '否'}")

    sem = {}
    for e in entries:
        sem.setdefault(e["h1_semantic"], []).append(e["name"])
    print("\nh1 语义分布: " + ", ".join(f"{k}={len(v)}" for k, v in sem.items()))
    zeros = sem.get("zeros", [])
    if zeros:
        print(f"  全零明文分区（h1==sha256(全0)）: {', '.join(zeros)}")

    targets = set(args.targets.split(",")) if args.targets else None
    print("\n" + f"{'idx':>3} {'name':14} {'fl':>2} {'offset':>10} {'size':>10} {'addrB':>10} "
          f"{'ent':>6} {'aux16':<32} h1[..12]")
    for e in entries:
        if targets and e["name"] not in targets:
            continue
        print(f"{e['idx']:3d} {e['name'][:14]:14} {e['flags']:2d} {hex(e['off']):>10} {e['size']:>10,} "
              f"{e['ram_hint']:#10x} {(e['entropy'] if e['entropy'] is not None else 0):>6} "
              f"{e['aux16']:<32} {e['h1'][:12]}")

    print("\n列说明：addrB（表项第 5 个 u32）在 DC-S5 上语义未定；若其值等于已知的主核镜像基址，"
          "它就是装载地址（见 docs/22 §4.2）。")
    print("提示：h1 是『明文内容哈希』。验真必须挑有结构判据的分区——"
          "rootfs1/2 应以 hsqs 开头、dtb 应以 D00DFEED 开头、program 首字应为分支指令。")
    print("      S5M2 包里没有 rootfs*/dtb 命名分区，改用 compress_pr 的压缩容器头或 program 的向量表判据。")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(dict(file=args.upd, size=len(buf), count=count,
                           table_offset=table_off, entries=entries), f,
                      ensure_ascii=False, indent=2)
        print(f"[json] -> {args.json}")


if __name__ == "__main__":
    sys.exit(main())
