#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rtos_manifest.py —— 生成 RTOS 分区 dump 清单（大小 + SHA-256 + 进度）。"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAM = ROOT / "research" / "artifacts" / "ram"

PARTS = [
    ("1CB_kernel", "0x4_1CB00000", 0x100000, "rtos_1cb00000.bin"),
    ("1EB_ipu", "0x4_1EB00000", 0x100000, "rtos_ipu.bin"),
    ("1EC_rsz", "0x4_1EC00000", 0x100000, "rtos_1ec00000.bin"),
    ("1ED_ff", "0x4_1ED00000", 0x100000, "rtos_1ed00000.bin"),
    ("1EE_code", "0x4_1EE00000", 0x100000, "rtos_1ee00000.bin"),
    ("1F_code", "0x4_1F000000", 0x40000, "rtos_1f000000.bin"),
    ("212_data", "0x4_21200000", 0x80000, "rtos_data.bin"),
    ("1E13A000_band3", "0x4_1E13A000", 0x2C000, "rtos_1e13a000.bin"),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    out = []
    counts = {"complete": 0, "partial": 0, "missing": 0}
    for name, pa, expected, fname in PARTS:
        p = RAM / fname
        item = {"name": name, "pa": pa, "expected_bytes": expected,
                "file": str(p.relative_to(ROOT))}
        if not p.exists():
            item["status"] = "missing"
            item["actual_bytes"] = 0
            counts["missing"] += 1
        else:
            size = p.stat().st_size
            item["actual_bytes"] = size
            item["sha256"] = sha256(p)
            item["status"] = "complete" if size == expected else "partial"
            counts[item["status"]] += 1
            j = Path(str(p) + ".json")
            if j.exists():
                try:
                    item["json"] = json.loads(j.read_text())
                except Exception:
                    pass
        out.append(item)

    manifest = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "range": "0x4_1CB00000-0x4_20E00000",
        "partitions": out,
        "summary": counts,
    }
    dst = RAM / "rtos_manifest.json"
    dst.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    for it in out:
        print(f"{it['status']:8s} {it['name']:16s} {it['pa']:>14s} "
              f"{it['actual_bytes']:>9d}/{it['expected_bytes']:<9d} "
              f"{it.get('sha256','')[:16]}")
    print(f"summary={counts} -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
