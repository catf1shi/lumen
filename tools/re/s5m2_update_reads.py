#!/usr/bin/env python3
"""Summarize QEMU sdcard_read_block requests for a stock S5M2 update on one SDHC card."""

import argparse
import re
import struct
from bisect import bisect_right
from pathlib import Path

SHORT_NAME = b"S5M2_V37BIN"
READ = re.compile(r"\bsdcard_read_block addr (0x[0-9a-fA-F]+) size (0x[0-9a-fA-F]+)")


def read_at(file, pos, size):
    file.seek(pos)
    data = file.read(size)
    if len(data) != size:
        raise ValueError(f"short read at {pos:#x}")
    return data


def file_layout(card):
    mbr = read_at(card, 0, 512)
    start = struct.unpack_from("<I", mbr, 454)[0] * 512
    boot = read_at(card, start, 512)
    if mbr[510:] != b"\x55\xaa" or boot[82:90] != b"FAT32   ":
        raise ValueError("expected an MBR with a FAT32 first partition")
    sector, sectors_per_cluster, reserved, copies = struct.unpack_from("<HBHB", boot, 11)
    fat_sectors = struct.unpack_from("<I", boot, 36)[0]
    cluster_size = sector * sectors_per_cluster
    fat = read_at(card, start + reserved * sector, fat_sectors * sector)
    first_data = start + (reserved + copies * fat_sectors) * sector

    def clusters(cluster):
        seen = set()
        while 2 <= cluster < 0x0ffffff8:
            if cluster in seen or cluster >= len(fat) // 4:
                raise ValueError("bad FAT chain")
            seen.add(cluster)
            yield first_data + (cluster - 2) * cluster_size
            cluster = struct.unpack_from("<I", fat, cluster * 4)[0] & 0x0fffffff
        if cluster < 0x0ffffff8:
            raise ValueError("unterminated FAT chain")

    root = list(clusters(struct.unpack_from("<I", boot, 44)[0]))
    for pos in root:
        entries = read_at(card, pos, cluster_size)
        for i in range(0, len(entries), 32):
            name = entries[i:i + 11]
            if name[0] == 0:
                raise ValueError("stock update missing from root directory")
            if name != SHORT_NAME or entries[i + 11] & 0x18:
                continue
            cluster = (struct.unpack_from("<H", entries, i + 20)[0] << 16 |
                       struct.unpack_from("<H", entries, i + 26)[0])
            size = struct.unpack_from("<I", entries, i + 28)[0]
            locations = list(clusters(cluster))
            if len(locations) != (size + cluster_size - 1) // cluster_size:
                raise ValueError("file size and FAT chain disagree")
            spans = [(x, x + cluster_size, "root", j * cluster_size) for j, x in enumerate(root)]
            for j, x in enumerate(locations):
                offset = j * cluster_size
                spans.append((x, x + min(cluster_size, size - offset), "file", offset))
            return sorted(spans), size
    raise ValueError("stock update missing from root directory")


def merged_ranges(ranges):
    result = []
    for lo, hi in sorted(ranges):
        if result and lo <= result[-1][1]:
            result[-1][1] = max(hi, result[-1][1])
        else:
            result.append([lo, hi])
    return result


def summarize(card_path, trace_path):
    with card_path.open("rb") as card:
        spans, size = file_layout(card)
    starts = [span[0] for span in spans]
    ranges = {"file": set(), "root": set()}
    total = 0
    with trace_path.open(errors="replace") as log:
        for line in log:
            match = READ.search(line)
            if not match:
                continue
            total += 1
            pos, length = (int(value, 16) for value in match.groups())
            end = pos + length
            index = max(0, bisect_right(starts, pos) - 1)
            while index < len(spans) and starts[index] < end:
                lo, hi, kind, offset = spans[index]
                begin, stop = max(lo, pos), min(hi, end)
                if begin < stop:
                    ranges[kind].add((offset + begin - lo, offset + stop - lo))
                index += 1
    if not total:
        raise ValueError("no sdcard_read_block events; check that this trace was enabled")
    print("SD read requests:", total)
    for key in ("root", "file"):
        merged = merged_ranges(ranges[key])
        print(key, "unique requested bytes:", sum(hi - lo for lo, hi in merged))
        for lo, hi in merged:
            print(f"  [{lo:#x}, {hi:#x})")
    print("Update file size:", size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card", type=Path, help="matching raw SD image with its FAT cluster chain intact")
    parser.add_argument("trace", type=Path, help="QEMU text trace from a single-card run")
    args = parser.parse_args()
    try:
        summarize(args.card, args.trace)
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f"{exc}\n")
