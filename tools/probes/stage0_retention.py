#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stage0_retention.py —— 单机 DRAM「真断电是否清零」演练（Step 0，只写 padding）
================================================================================

目的
----
在**唯一一台** S5M2 上，用**零风险**的方式回答：

  1. 服务模式用 0x76 写进 DRAM 的值，在「拔 USB + 拔电池 + 等 60 s」之后
     是不是真的消失？
  2. 如果消失、相机又正常启动 → 拔电池就是回原厂，后面才可以做 Step 1。
     如果没消失 → 立即停手，风险模型要重写。

为什么只写 rfs1/rfs2 的 padding
--------------------------------
  * 0x76 的窗口是 0x4_00000000–0x5_FFFFFFFF，只到 DRAM；碰不到 flash/EEPROM。
  * rfs1 镜像 3,541,669 B（0x360C25），slram 区 4 MB；0x4_01620000 在
    bytes_used 之后约 128 KB，squashfs 永远不会读它。
  * rfs2 镜像 19,063,281 B（0x122E4F1），slram 区 32.5 MB；0x4_03600000
    在 bytes_used 之后约 12 MB，同样不会被读。
  * 这两个点即使被启动流程清零/重载，也只影响 padding，不影响挂载或启动。
  * **不用 0x4_E0000000**：2026-11-29 实测它是 0x8000，不是 docs/39 留下的
    0xA5A5——说明它会被启动流程改写，不是稳定空闲区。

Step 0 的操作顺序（单机必读）
-----------------------------
  0) 进服务模式：按住 [Playback]+[AF-ON] → 拨 ON → 插 USB → 见 04da:2370
  1) python3 tools/probes/stage0_retention.py baseline
       —— 只读：记录两个 padding 原值 + rfs1/rfs2 超级块指纹
  2) python3 tools/probes/stage0_retention.py write --i-understand
       —— 写 0xBEEF 到两个 padding，并回读
  3) 拔 USB → 拔电池 → 等 60 s（可按几下电源键放电）
     → 装电池 → 按住 [Playback]+[AF-ON] 开机 → 插 USB
  4) python3 tools/probes/stage0_retention.py verify
       —— 两个都回原值 = 断电确实清掉/重载，相机正常 → 可恢复 ✅
          两个都还是 0xBEEF = 这块 padding 不被启动流程改写 → 相机仍正常，
          但要用另一个点重测“DRAM 是否真易失”；先 restore
  5) python3 tools/probes/stage0_retention.py restore
       —— 把两个 padding 写回原值（即使 verify 已回原值，也会跳过写入）

判定
----
  verify: both == original  → ✅ 断电清空/重载；相机正常启动即可恢复
          both == 0xBEEF     → ⚠️ padding 未被改写；不要做镜像写，先 restore
          mixed              → ❓ 分析；先 restore
          读不到             → 拔电池 5–10 s 重进服务模式

注意
----
  * 服务模式要插 USB；只拔电池不拔 USB，相机可能继续由 USB 供电。
  * 本工具不做自举重启；OUT-timeout 时请拔电池，不要连发命令。
  * 不要用 0x76 写 0x4_084004B0 一带（服务固件 live 表）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ram_dump import Service  # noqa: E402

# ── 白名单：只允许这两个 padding ─────────────────────────────────────────
PADS = [
    {
        "name": "rfs1_padding",
        "phys": 0x4_01620000,
        "index": 0x00B10000,
        "note": "rfs1 bytes_used 之后约 128 KB；slram 区内、squashfs 不读",
    },
    {
        "name": "rfs2_padding",
        "phys": 0x4_03600000,
        "index": 0x01B00000,
        "note": "rfs2 bytes_used 之后约 12 MB；slram 区内、squashfs 不读",
    },
]
WRITE_WHITELIST = {p["index"] for p in PADS}

# 只读指纹：超级块前 16 字节（magic/inodes/mkfs_time）
RFS1_SB = {"name": "rfs1_superblock", "index": 0x00950000}
RFS2_SB = {"name": "rfs2_superblock", "index": 0x00B50000}

MAGIC = 0xBEEF
STATE = os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "work", "stage0_retention.json"))


def _fmt(v):
    return "None" if v is None else f"0x{v:04X}"


def _open():
    try:
        return Service(delay=0.002)
    except SystemExit as e:
        print(f"\n[设备] {e}")
        print("       1) 相机按住 [Playback]+[AF-ON] 开机；2) USB 已插；")
        print("       3) `system_profiler SPUSBDataType | grep 04da` 能看到 2370。")
        print("       macOS 若报权限错误，用 `sudo python3 tools/probes/stage0_retention.py ...`。")
        return None


def _read_pads(svc):
    out = {}
    for p in PADS:
        v, err = svc.read_half(p["index"])
        if err:
            return None, f'{p["name"]}: {err}'
        out[p["name"]] = v
        time.sleep(0.002)
    return out, None


def _read_sb(svc, base):
    vals = []
    for i in range(8):
        v, err = svc.read_half(base["index"] + i)
        if err:
            return None, err
        vals.append(v)
        time.sleep(0.002)
    return vals, None


def _sb_summary(vals):
    if not vals:
        return "读不到"
    b = b"".join(int(v).to_bytes(2, "little") for v in vals)
    magic = "hsqs" if b[0:4] == b"hsqs" else b[0:4].hex()
    return (f"magic={magic} inodes={int.from_bytes(b[4:8],'little')} "
            f"mkfs_time=0x{int.from_bytes(b[8:12],'little'):08X}")


def cmd_baseline(args):
    svc = _open()
    if not svc:
        return 2
    try:
        svc.drain()
        pads, err = _read_pads(svc)
        if err:
            print(f"[基线] 读失败：{err}")
            return 3
        for p in PADS:
            print(f"[基线] {p['name']:<13} 0x{p['phys']:X} = {_fmt(pads[p['name']])}")
        s1, e1 = _read_sb(svc, RFS1_SB)
        s2, e2 = _read_sb(svc, RFS2_SB)
        print(f"[基线] rfs1 超级块：{e1 or _sb_summary(s1)}")
        print(f"[基线] rfs2 超级块：{e2 or _sb_summary(s2)}")
        if e1 or e2:
            print("[基线] ⚠️ 超级块读失败；先不要写。")
            return 3
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as f:
            json.dump({
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "pads": {p["name"]: {"phys": p["phys"], "index": p["index"],
                                     "original": pads[p["name"]]} for p in PADS},
                "magic": MAGIC,
                "rfs1_sb": s1, "rfs2_sb": s2,
            }, f, indent=2)
        print(f"[基线] 原值已存档：{STATE}")
        print("[基线] 下一步：write --i-understand（写两个 padding，不碰超级块）")
        return 0
    finally:
        svc.close()


def cmd_write(args):
    if not args.i_understand:
        print("拒绝写入：这是唯一一台相机。确认风险后加 --i-understand。")
        return 1
    if not os.path.exists(STATE):
        print(f"没有 {STATE}：先跑 baseline。")
        return 1
    st = json.load(open(STATE))
    svc = _open()
    if not svc:
        return 2
    try:
        svc.drain()
        for p in PADS:
            idx = p["index"]
            if idx not in WRITE_WHITELIST:
                print("内部错误：地址不在白名单")
                return 1
            cur, err = svc.read_half(idx)
            if err:
                print(f"[写前] {p['name']} 读失败：{err}（拔电池 5–10 s）")
                return 3
            orig = st["pads"][p["name"]]["original"]
            print(f"[写前] {p['name']:<13} = {_fmt(cur)}（存档原值 {_fmt(orig)}）")
            if cur != orig:
                print("[写前] ⚠️ 当前值与基线不同：相机可能已重启/地址被改写。")
                print("       停止；先 baseline 重新存档。")
                return 4
        for p in PADS:
            ok, werr = svc.write_half(p["index"], MAGIC)
            if not ok:
                print(f"[写] {p['name']} 失败：{werr}")
                return 5
            time.sleep(0.01)
            back, rerr = svc.read_half(p["index"])
            if rerr or back != MAGIC:
                print(f"[写] {p['name']} 回读不符：{_fmt(back)} {rerr or ''}")
                print("       恢复：python3 tools/probes/stage0_retention.py restore")
                return 6
            print(f"[写] ✅ {p['name']:<13} = {_fmt(back)}（已回读）")
        print()
        print("现在做真正的断电：")
        print("  1) 拔 USB")
        print("  2) 拔电池")
        print("  3) 等 60 s（可以按几下电源键放电）")
        print("  4) 装电池，按住 [Playback]+[AF-ON] 开机")
        print("  5) 插 USB，跑：python3 tools/probes/stage0_retention.py verify")
        return 0
    finally:
        svc.close()


def cmd_verify(args):
    if not os.path.exists(STATE):
        print(f"没有 {STATE}：先跑 baseline。")
        return 1
    st = json.load(open(STATE))
    svc = _open()
    if not svc:
        return 2
    try:
        svc.drain()
        pads, err = _read_pads(svc)
        if err:
            print(f"[verify] 读失败：{err}")
            print("         拔电池 5–10 s，重进服务模式，再 verify。")
            return 3
        for p in PADS:
            orig = st["pads"][p["name"]]["original"]
            print(f"[verify] {p['name']:<13} = {_fmt(pads[p['name']])} "
                  f"（写入 {_fmt(MAGIC)}，原值 {_fmt(orig)}）")
        s1, e1 = _read_sb(svc, RFS1_SB)
        s2, e2 = _read_sb(svc, RFS2_SB)
        print(f"[verify] rfs1 超级块：{e1 or _sb_summary(s1)}")
        print(f"[verify] rfs2 超级块：{e2 or _sb_summary(s2)}")
        print()
        vals = [pads[p["name"]] for p in PADS]
        origs = [st["pads"][p["name"]]["original"] for p in PADS]
        if all(v == o for v, o in zip(vals, origs)):
            print("✅ 结论：两个 padding 都回到原值。")
            print("   真断电之后写入没有保留；相机能重进服务模式，说明启动链正常。")
            print("   安全结论：拔电池 = 回原厂；可以做 Step 1（或先只读实验）。")
            return 0
        if all(v == MAGIC for v in vals):
            print("⚠️ 结论：两个 padding 都还是 0xBEEF。")
            print("   这块 padding 不被启动流程改写（不代表整个 DRAM 都保留）。")
            print("   相机仍正常，但**不要**做任何镜像写；先 restore，再换点重测。")
            return 10
        print("❓ 结论：两个点结果不一致或读到第三个值。")
        print("   先 restore，再分析；不要继续写。")
        return 11
    finally:
        svc.close()


def cmd_restore(args):
    if not os.path.exists(STATE):
        print(f"没有 {STATE}：无法知道原值，拒绝写。")
        return 1
    st = json.load(open(STATE))
    svc = _open()
    if not svc:
        return 2
    try:
        svc.drain()
        for p in PADS:
            orig = st["pads"][p["name"]]["original"]
            cur, err = svc.read_half(p["index"])
            if err:
                print(f"[restore] {p['name']} 读失败：{err}（拔电池后再试）")
                return 3
            if cur == orig:
                print(f"[restore] {p['name']:<13} 已是原值 {_fmt(cur)}，跳过")
                continue
            ok, werr = svc.write_half(p["index"], orig)
            if not ok:
                print(f"[restore] {p['name']} 写失败：{werr}")
                return 4
            time.sleep(0.01)
            back, _ = svc.read_half(p["index"])
            if back != orig:
                print(f"[restore] {p['name']} 回读 {_fmt(back)} != 原值")
                return 5
            print(f"[restore] ✅ {p['name']:<13} 已还原为 {_fmt(back)}")
        return 0
    finally:
        svc.close()


def main():
    ap = argparse.ArgumentParser(description="单机 DRAM 真断电演练（只写两个 padding）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("baseline", help="只读：记录 padding 原值 + 超级块指纹").set_defaults(func=cmd_baseline)
    w = sub.add_parser("write", help="写 0xBEEF 到两个 padding（需 --i-understand）")
    w.add_argument("--i-understand", action="store_true")
    w.set_defaults(func=cmd_write)
    sub.add_parser("verify", help="断电重启后回读并判定").set_defaults(func=cmd_verify)
    sub.add_parser("restore", help="把 padding 写回原值").set_defaults(func=cmd_restore)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
