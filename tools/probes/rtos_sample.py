#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rtos_sample.py —— RTOS 36 位空间覆盖采样（严格 0x75）
================================================================================

用途
----
RTOS 代码在 `0x4_1CB00000–0x4_20E00000`（约 66 MB），0x75 只有 ~0.4–1.1 KB/s；
全量要 17–47 小时。先按 **1 KB / 64 KB** 采样（默认），找出非全零/非全 FF 的
区域，再只对这些区域做完整 dump。

严格语义（复用 svc_strict.py）
------------------------------
- 只发 0x75；每次读前实际 sleep；
- 16 B 应答必须 `08 00 FF 36` + 校验和 + 终止符；
- 任何失败立即停止；不重试、不写设备。

可恢复
------
每个采样点写 `<out>.json`；重跑时按 `len(points)` 跳过已完成的点。

用法
----
    python3 tools/probes/rtos_sample.py --device \
        --base 0x0E580000 --span 0x4300000 \
        --out research/artifacts/ram/rtos_sample.json

    # 只跑 16 个点冒烟
    python3 tools/probes/rtos_sample.py --device --max-points 16 ...

离线测试
--------
    python3 tools/test_rtos_sample.py -v
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svc_strict import StrictError, StrictReader, RealLink  # noqa: E402

_STR = re.compile(rb"[ -~]{6,}")


def classify_sample(data: bytes) -> dict:
    """对 1 KB 样本做零/FF/代码/字符串分类。"""
    if not data:
        return {"len": 0}
    all_zero = all(b == 0 for b in data)
    all_ff = all(b == 0xFF for b in data)
    pro = 0
    bl = 0
    for i in range(0, len(data) - 3, 4):
        w = struct.unpack_from("<I", data, i)[0]
        if (w & 0xFFC07FFF) == 0xA9807BFD or (w & 0xFF8003FF) == 0xD10003FF:
            pro += 1
        if (w >> 26) in (0x25, 0x26):
            bl += 1
    strings = [m.group().decode("ascii", "replace") for m in _STR.finditer(data)]
    return {
        "len": len(data),
        "all_zero": all_zero,
        "all_ff": all_ff,
        "nonzero": sum(1 for b in data if b not in (0, 0xFF)),
        "uniq": len(set(data)),
        "prologues": pro,
        "bl": bl,
        "strings": strings[:5],
        "first16": data[:16].hex(),
    }


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def sample_scan(
    reader,
    base: int,
    span: int,
    out_path,
    step: int = 0x10000,
    sample: int = 0x400,
    log: Callable[..., None] = print,
    max_points: Optional[int] = None,
) -> dict:
    """从 base（半字索引）开始，每 step 字节采 sample 字节；返回/续写结果 JSON。"""
    if step <= 0 or sample <= 0 or sample > step:
        raise ValueError("需要 0 < sample <= step")
    if sample % 2:
        raise ValueError("sample 必须是偶数")
    out = Path(out_path)
    total = (span + step - 1) // step
    result = {
        "base": base, "span": span, "step": step, "sample": sample,
        "points": [],
    }
    if out.exists():
        try:
            loaded = json.loads(out.read_text(encoding="utf-8"))
            if (loaded.get("base") == base and loaded.get("step") == step
                    and loaded.get("sample") == sample):
                result = loaded
        except Exception:
            pass
    done = len(result["points"])
    if done >= total:
        log(f"已完成：{done}/{total} 点")
        return result

    t0 = time.time()
    n_half = sample // 2
    for idx in range(done, total):
        off = idx * step
        buf = bytearray()
        for i in range(n_half):
            v = reader.read_half((base + off // 2 + i) & 0xFFFFFFFF)
            buf += struct.pack("<H", v)
        st = classify_sample(bytes(buf))
        st["off"] = off
        result["points"].append(st)
        _write_json(out, result)
        if max_points is not None and len(result["points"]) >= max_points:
            log(f"max_points 到达：{len(result['points'])}/{total}")
            break
        if (idx + 1) % 8 == 0 or idx + 1 == total:
            el = max(time.time() - t0, 1e-9)
            rate = (idx + 1 - done) * sample / el / 1024
            log(f"  {idx + 1}/{total} 点  {rate:6.1f} KB/s  "
                f"last off=0x{off:X} zero={st['all_zero']} ff={st['all_ff']} "
                f"pro={st['prologues']} bl={st['bl']}")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="RTOS 36 位空间覆盖采样（严格 0x75；只读、无重试）")
    ap.add_argument("--device", action="store_true",
                    help="显式允许打开真实设备（服务模式 04DA:2370）")
    ap.add_argument("--delay", type=float, default=0.002)
    ap.add_argument("--base", type=lambda s: int(s, 0), default=0x0E580000,
                    help="起始半字索引；0x0E580000 = 0x4_1CB00000")
    ap.add_argument("--span", type=lambda s: int(s, 0), default=0x4300000,
                    help="总字节跨度；默认 0x4_20E00000-0x4_1CB00000")
    ap.add_argument("--step", type=lambda s: int(s, 0), default=0x10000,
                    help="采样间隔（字节，默认 64 KB）")
    ap.add_argument("--sample", type=lambda s: int(s, 0), default=0x400,
                    help="每点采样字节（默认 1 KB，必须偶数）")
    ap.add_argument("--out", default="research/artifacts/ram/rtos_sample.json")
    ap.add_argument("--max-points", type=int, default=None)
    a = ap.parse_args(argv)

    if not a.device:
        print("拒绝打开设备：本工具要求显式 --device；离线测试："
              "python3 tools/test_rtos_sample.py -v", file=sys.stderr)
        return 2

    link = RealLink()
    try:
        link.drain()
        reader = StrictReader(link, delay=a.delay)
        try:
            result = sample_scan(
                reader, a.base, a.span, a.out,
                step=a.step, sample=a.sample, max_points=a.max_points,
            )
        except StrictError as e:
            print(f"StrictError（已停止，不重试）：{e}", file=sys.stderr)
            return 1
        total = (a.span + a.step - 1) // a.step
        return 0 if len(result["points"]) >= total else 3
    finally:
        try:
            link.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
