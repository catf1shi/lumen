#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rtos_resume.py —— 严格、可恢复的 0x75 半字 dump（RTOS / DRAM）
================================================================================

背景
----
RTOS 世界在 36 位物理空间（`0x4_1Exxxxxx`），`0x5C` 的 1 KiB 块读只接受 32 位
地址，读不到这块；`0x75` 是唯一已证实的 36 位读原语，但每半字一次 USB
往返，约 1 KB/s。66 MB 全量不现实，只能按模块续读。

本工具只做 **0x75 半字读**，复用 `svc_strict.py` 的严格语义：
- 每次读前实际 `sleep(delay)`（默认 2 ms）；
- 应答必须 16 B / `08 00 FF 36` / 校验和 / 终止符全对；
- 任何一次失败立即停止，不重试、不自动重启、不写设备。

可恢复
------
输出文件存在时，按 `len(file)//2` 个半字续读；每 `--chunk` 个半字
flush+fsync，并写 `<out>.json`：

    {"start": <base>, "done": <halfwords>, "count": <halfwords>}

地址换算
--------
    PA = 0x4_00000000 + 2 * base
    base = (PA - 0x4_00000000) // 2

常用目标（均为半字索引）：

    0x4_1F000000  base=0x0F800000  count=131072   (256 KB, 1F 段)
    0x4_1EC00000  base=0x0F600000  count=524288   (1 MB, IS/RSZ)
    0x4_1CB00000  base=0x0E580000  count=524288   (1 MB, 内核)
    0x4_1EB00000  base=0x0F580000  count=524288   (1 MB, IPU, 已有样本)

注意：`0x4_1ED00000` 按 docs/74 是**全 0xFF**，不要续读。

用法
----
    python3 tools/probes/rtos_resume.py --device \
        --base 0x0F800000 --count 131072 \
        --out research/artifacts/ram/rtos_1f000000.bin

    # 只跑 30 秒做冒烟，之后可续
    python3 tools/probes/rtos_resume.py --device --max-seconds 30 ...

离线测试
--------
    python3 tools/test_rtos_resume.py -v
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svc_strict import StrictError, StrictReader, RealLink  # noqa: E402


def _write_progress(path: Path, base: int, done: int, count: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps({"start": base, "done": done, "count": count},
                   separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _print_flush(*args, **kwargs) -> None:
    print(*args, **kwargs, flush=True)


def resume_dump(
    reader,
    base: int,
    count: int,
    out_path,
    chunk: int = 64,
    progress_path=None,
    log: Callable[..., None] = _print_flush,
    max_seconds: Optional[float] = None,
) -> int:
    """从 out_path 现有长度续读；返回已完成的半字数。

    reader 只需实现 `read_half(index) -> int`。任何异常都会先 flush/写进度再抛出。
    """
    if count < 0:
        raise ValueError("count < 0")
    if chunk <= 0:
        raise ValueError("chunk <= 0")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    progress = Path(progress_path) if progress_path else Path(str(out) + ".json")

    done = 0
    if out.exists():
        size = out.stat().st_size
        if size % 2:
            raise ValueError(f"{out} 长度 {size} 不是偶数，不能按半字续读")
        done = size // 2
        if done > count:
            raise ValueError(f"{out} 已有 {done} 半字 > count {count}")

    if done == count:
        _write_progress(progress, base, done, count)
        log(f"已完成：{done}/{count} 半字，无需续读")
        return done

    t0 = time.time()
    i = done
    with out.open("ab") as f:
        try:
            while i < count:
                v = reader.read_half((base + i) & 0xFFFFFFFF)
                f.write(struct.pack("<H", v))
                i += 1
                if i % chunk == 0 or i == count:
                    f.flush()
                    os.fsync(f.fileno())
                    _write_progress(progress, base, i, count)
                    elapsed = max(time.time() - t0, 1e-9)
                    rate = (i - done) * 2.0 / elapsed / 1024.0
                    log(f"  {i * 2 / 1024:9.1f} KB / {count * 2 / 1024:.1f} KB"
                        f"  {100.0 * i / count:5.1f}%  {rate:6.1f} KB/s")
                if max_seconds is not None and time.time() - t0 >= max_seconds:
                    log(f"max_seconds 到达，停在 {i}/{count}")
                    break
        finally:
            f.flush()
            os.fsync(f.fileno())
            _write_progress(progress, base, i, count)
    return i


def _parse_int(s: str) -> int:
    return int(s, 0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="严格可恢复 0x75 半字 dump（RTOS/DRAM）；无写命令、无重试")
    ap.add_argument("--device", action="store_true",
                    help="显式允许打开真实设备（服务模式 04DA:2370）")
    ap.add_argument("--delay", type=float, default=0.002,
                    help="每次读前实际等待（秒）")
    ap.add_argument("--base", type=_parse_int, required=True,
                    help="半字索引；PA = 0x4_00000000 + 2*base")
    ap.add_argument("--count", type=_parse_int, required=True,
                    help="总半字数（2 B/半字；支持 0x 前缀）")
    ap.add_argument("--out", required=True, help="输出文件（存在则续读）")
    ap.add_argument("--chunk", type=int, default=64,
                    help="每多少个半字 flush+写进度（默认 64）")
    ap.add_argument("--max-seconds", type=float, default=None,
                    help="可选：最多跑多少秒，便于冒烟/分段")
    a = ap.parse_args(argv)

    if not a.device:
        print("拒绝打开设备：本工具要求显式 --device；离线测试："
              "python3 tools/test_rtos_resume.py -v", file=sys.stderr)
        return 2

    link = RealLink()
    try:
        link.drain()
        reader = StrictReader(link, delay=a.delay)
        try:
            done = resume_dump(
                reader, a.base, a.count, a.out,
                chunk=a.chunk, max_seconds=a.max_seconds,
            )
        except StrictError as e:
            print(f"StrictError（已停止，不重试）：{e}", file=sys.stderr)
            return 1
        return 0 if done == a.count else 3
    finally:
        try:
            link.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
