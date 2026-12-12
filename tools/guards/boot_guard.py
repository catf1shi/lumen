#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boot_guard.py —— 「刷入后不得覆盖开机引导分区」的打包期闸门（docs/103 §5.2）

背景
----
真机上唯一不可救的砖是 **引导链被覆盖**：

  * `01_loader1`（128 KiB SPL）被换成原厂/任意内容 → 方案 A 救砖桩消失，
    RTOS 再一坏就只能拆机；
  * `05_program` 里的存储表 / U-Boot / Linux 内核 / DTB 被改写 → 机器连
    升级菜单都到不了，只能靠 loader1 桩从 SD 卡救；
  * SD 卡目录布局被改（size / 目标地址 / flags 变化）→ 安装器按新布局重排
    NAND，可能把引导区搬到别处或写穿。

本工具把这三件事变成**打包期硬失败**，而不是靠人记。它只读文件，不碰设备。

规则（与 docs/103 §5.2 一一对应）
--------------------------------
R1 目录冻结：分区数、名字、`off/size/addrB/flags` 与官方包完全相同；
             只有显式声明改动的分区允许 `h1` 变化。
R2 引导项为空：`boot/loader2/loader3/storage` 必须仍是 0 字节且不在改动名单里。
R3 program 引导头：存储表 + U-Boot + 内核 + DTB 必须与官方明文逐字节相同；
             只允许 RTOS 区 / rfs1 / rfs2 变。由 `check_program_plaintext()` 证明。
R4 loader1 白名单：改 loader1 只接受「当前官方版本对应的 optA」目录 h1；
             真机模式（`--real-hardware`）下 loader1 必须是 optA，否则掉桩。
R5 未声明即拒绝：改动名单之外的分区，密文必须逐字节等于官方包。

用法
----
    # 审计一个已打好的包（引导规则始终生效）
    python3 tools/guards/boot_guard.py --stock firmware/S5m2_V37.bin \
        --package work/build/pkg-lite50-optA.bin --real-hardware

    # 同时核对 program 明文（推荐；构建工具内部也是这么调）
    python3 tools/guards/boot_guard.py --stock firmware/S5m2_V37.bin \
        --package work/build/pkg-lite50-optA.bin --real-hardware \
        --allow loader1,program,compress_pr,postboot1_r#7,osddata#27,eep_fix \
        --program-stock work/dec_v37_full/05_program.bin \
        --program-new  work/build/lite50c/entry/05_program.bin
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

# 目录 off 是 addrA；真实载荷从 off+0x200 开始（docs/118 §三）
PAYLOAD_DELTA = 0x200

EMPTY_BOOT_PARTS = ("boot", "loader2", "loader3", "storage")
LOADER1 = ("loader1", 1)

# 当前仓库的官方基准：S5M2 V3.7。
STOCK_LOADER1_H1_V37 = (
    "f2fd6cd3d04f30e4aa55068a76197068e06d6487853df872a63fb0b65522a7ad"
)
# V3.7 的 loader1-optA（80 指令初版，docs/110 §4.1）
OPTA_LOADER1_H1_V37 = (
    "d3539255b9550f905c0e5cfc4e412c25df4dd80bb3ad9ab73e7f4638998a0d2a"
)
# V3.7 加固版 loader1-optA v2（87 指令二级上拉签名校验，docs/132 §1）
OPTA_LOADER1_H1_V37_V2 = (
    "331d79f0477562128386069cc6881a3ad84a6229a93db2bcc32fe02983a025a4"
)
# V3.7 加固版 loader1-optA v3（87 指令 Playback + LVF 同寄存器双键，docs/132）
OPTA_LOADER1_H1_V37_V3_LVF = (
    "0a62902435f74a32a7c580cb19cca88f70843cf55ae17bb8c63753dfb4c4af1c"
)
# V3.7 加固版 loader1-optA v4（107 指令 Playback + LVF：Core-0 专属 + 冷复位上拉配置 + Fail-Safe 硬件还原）
OPTA_LOADER1_H1_V37_V4_LVF = (
    "a6f01f05cbf715bf7f5c3987efa5ec11ee8b4244d4bdfe9a19b11853512ce534"
)
# V3.7 加固版 loader1-optA v5（210 指令 Playback + LVF：Core-0 + CPU 复位序言 SMPEN=1 + 0x0D1520C0 + SD 供电 + Fail-Safe）
OPTA_LOADER1_H1_V37_V5_LVF = (
    "fba4a44f2637e0cd2db3913863e071ece4a9f170e0975a328e100e8d7254505a"
)
# V3.7 加固版 loader1-optA v6（214 指令 Playback + LVF：移除 Mode 4 USB 误跳 + Fail-Safe 重开 NAND PHY 0x1BA00300）
OPTA_LOADER1_H1_V37_V6_LVF = (
    "a60d3bf92636dfbf08c3e48b3c732b45a85210fa3a5026e331449c482f53cad2"
)
# V3.7 加固版 loader1-optA v7（64 指令跳板 + 4.3 KiB 自包含裸机 C SDHCI/FAT32：零 Boot ROM 调用、零 NAND PHY/时钟触碰）
OPTA_LOADER1_H1_V37_V7_LVF = (
    "98c12d5173d481cb661128bda552a16c4d6ff450880569961fcf5cfbbbc574fd"
)
# 版本对应表：官方 loader1 h1 → 该版本允许的 optA h1 集合。
# 跨官方大版本禁止硬塞旧 optA（docs/110 红线 4）；新版必须重新生成后登记在这里。
OPTA_BY_BASE_H1 = {
    STOCK_LOADER1_H1_V37: {
        OPTA_LOADER1_H1_V37,
        OPTA_LOADER1_H1_V37_V2,
        OPTA_LOADER1_H1_V37_V3_LVF,
        OPTA_LOADER1_H1_V37_V4_LVF,
        OPTA_LOADER1_H1_V37_V5_LVF,
        OPTA_LOADER1_H1_V37_V6_LVF,
        OPTA_LOADER1_H1_V37_V7_LVF,
    },
}
OPTA_H1S = set().union(*OPTA_BY_BASE_H1.values())


class GuardError(RuntimeError):
    pass


def find_entry(entries, name, idx=None):
    hits = [e for e in entries if e["name"] == name and (idx is None or e["idx"] == idx)]
    if not hits:
        raise GuardError(f"目录里没有分区 {name}" + ("" if idx is None else f"#{idx}"))
    if idx is None and len(hits) > 1:
        raise GuardError(f"分区名 {name} 不唯一（{len(hits)} 项），请用 {name}#IDX 指定")
    return hits[0]


def payload(data: bytes, e: dict) -> bytes:
    """取分区真实载荷（目录 off + 0x200 起，长度 = 目录 size）。"""
    start = e["off"] + PAYLOAD_DELTA
    return data[start:start + e["size"]]


def entries_of(data: bytes):
    _, table, count = find_table(data)
    return parse_entries(data, table, count)


# ---------------------------------------------------------------- program 布局

PROGRAM_KERNEL_ENTRY = 3          # 存储表第 3 项：gzip 内核
PROGRAM_DTB_ENTRY = 4             # 第 4 项：DTB
PROGRAM_UBOOT_ENTRY = 2           # 第 2 项：U-Boot
PROGRAM_RFS1_ENTRY = 5
PROGRAM_RFS2_ENTRY = 6


def _table_rows(pt: bytes, base: int):
    rows = []
    for i in range(8):
        addr, = struct.unpack_from("<Q", pt, base + i * 0x20)
        sec, cnt = struct.unpack_from("<II", pt, base + i * 0x20 + 0x10)
        rows.append({"i": i, "addr": addr, "sec": sec, "cnt": cnt,
                     "off": sec * 512, "size": cnt * 512})
    return rows


def _plausible_rows(pt: bytes, base: int, rows) -> bool:
    if base + 0x200 > len(pt):
        return False
    # 只校验引导区要用的三项；rfs1/rfs2 可能超出调用方读入的长度
    for i in (PROGRAM_UBOOT_ENTRY, PROGRAM_KERNEL_ENTRY, PROGRAM_DTB_ENTRY):
        if rows[i]["size"] == 0 or base + rows[i]["off"] + rows[i]["size"] > len(pt):
            return False
    k = rows[PROGRAM_KERNEL_ENTRY]
    d = rows[PROGRAM_DTB_ENTRY]
    # 内核必须是 gzip，DTB 必须是 flattened device tree
    return (pt[base + k["off"]:base + k["off"] + 2] == b"\x1f\x8b"
            and pt[base + d["off"]:base + d["off"] + 4] == b"\xd0\x0d\xfe\xed")


def detect_program_base(pt: bytes) -> int:
    """返回 program 明文的坐标基准 0 或 0x200（+0x200 导出布局，见 docs/118）。"""
    for base in (0, 0x200):
        try:
            rows = _table_rows(pt, base)
        except struct.error:
            continue
        if _plausible_rows(pt, base, rows):
            return base
    raise GuardError(
        "无法在 program 明文里定位存储表（试过 0 / 0x200 两种布局）。"
        "请确认传入的是 05_program 明文，且未把前 0x200 字节裁掉或错位。")


def program_boot_regions(pt: bytes) -> dict:
    """从存储表解析出 4 个 **不可改** 的引导区（坐标为传入明文的坐标）。"""
    base = detect_program_base(pt)
    rows = _table_rows(pt, base)
    regions = [
        ("存储表", base, 0x200),
        ("U-Boot", base + rows[PROGRAM_UBOOT_ENTRY]["off"], rows[PROGRAM_UBOOT_ENTRY]["size"]),
        ("Linux 内核", base + rows[PROGRAM_KERNEL_ENTRY]["off"], rows[PROGRAM_KERNEL_ENTRY]["size"]),
        ("DTB", base + rows[PROGRAM_DTB_ENTRY]["off"], rows[PROGRAM_DTB_ENTRY]["size"]),
    ]
    prev_end = 0
    for name, off, size in regions:
        if size <= 0:
            raise GuardError(f"program 引导区 {name} 解析为 0 字节")
        if off < prev_end:
            raise GuardError(f"program 引导区 {name} 与上一区重叠（存储表异常）")
        prev_end = off + size
    return {
        "base": base,
        "regions": regions,
        "rfs1": (base + rows[PROGRAM_RFS1_ENTRY]["off"], rows[PROGRAM_RFS1_ENTRY]["size"]),
        "rfs2": (base + rows[PROGRAM_RFS2_ENTRY]["off"], rows[PROGRAM_RFS2_ENTRY]["size"]),
        "rtos": (base + 0x200, rows[0]["off"] + rows[0]["size"] - 0x200),
    }


def diff_spans(a: bytes, b: bytes, limit: int = 8):
    """返回前若干段差异 [start, end)（只用于报错定位）。"""
    spans = []
    n = min(len(a), len(b))
    i = 0
    while i < n and len(spans) < limit:
        if a[i] != b[i]:
            j = i
            while j < n and a[j] != b[j]:
                j += 1
            spans.append((i, j))
            i = j
        else:
            i += 1
    return spans


def check_program_plaintext(stock_pt: bytes, new_pt: bytes) -> dict:
    """R3：program 的引导头（存储表/U-Boot/内核/DTB）必须逐字节未变。"""
    if len(stock_pt) != len(new_pt):
        raise GuardError(f"program 明文长度不同：{len(stock_pt):,} != {len(new_pt):,}")
    s = program_boot_regions(stock_pt)
    try:
        n = program_boot_regions(new_pt)
    except GuardError as exc:
        raise GuardError(f"新 program 明文结构不合法：{exc}") from exc
    if s["base"] != n["base"]:
        raise GuardError("新旧 program 明文用了不同坐标布局，无法比较")
    if [r[1:] for r in s["regions"]] != [r[1:] for r in n["regions"]]:
        raise GuardError("新 program 的存储表把引导区挪了位置（相当于重排引导链）")

    problems = []
    for (name, off, size), (_, noff, _) in zip(s["regions"], n["regions"]):
        a = stock_pt[off:off + size]
        b = new_pt[noff:noff + size]
        if a != b:
            spans = diff_spans(a, b)
            problems.append(f"{name} 区被改动：偏移 {off:#x}+{size:#x}，"
                            f"差异 {len(spans)}+ 段，首段 {spans[0][0]:#x}")
    if problems:
        raise GuardError("program 引导头被覆盖（会破开不了机/救不了砖）：\n  - "
                         + "\n  - ".join(problems))

    for label, (off, size) in (("rfs1", s["rfs1"]), ("rfs2", s["rfs2"])):
        magic = new_pt[off:off + 4]
        if magic != b"hsqs":
            raise GuardError(f"新 program 的 {label} 起点 {off:#x} 不是 squashfs（读到 {magic!r}）")
    rfs1_off = s["rfs1"][0]
    return {"base": s["base"], "regions": s["regions"], "rfs1_off": rfs1_off,
            "uboot_off": s["regions"][1][1], "kernel_off": s["regions"][2][1],
            "dtb_off": s["regions"][3][1]}


# ---------------------------------------------------------------- 包级检查

def _key(e):
    return (e["name"], e["idx"])


def resolve_allow(entries, specs) -> set:
    """把 ['loader1', 'postboot1_r#7'] 解析成 {(name, idx)}。"""
    out = set()
    flat = []
    for spec in specs:
        flat.extend(p for p in spec.split(",") if p.strip())
    for spec in flat:
        spec = spec.strip()
        if not spec:
            continue
        if "#" in spec:
            name, idx_s = spec.split("#", 1)
            out.add((name, int(idx_s, 0)))
        else:
            hits = [e for e in entries if e["name"] == spec and e["size"] > 0]
            if not hits:
                raise GuardError(f"--allow 里的分区 {spec} 在目录中不存在")
            if len(hits) > 1:
                raise GuardError(
                    f"分区名 {spec} 在目录里出现 {len(hits)} 次，"
                    f"请写成 {spec}#IDX（如 {spec}#7）")
            out.add((spec, hits[0]["idx"]))
    return out


def check_package(stock: bytes, new: bytes, allow=(), real_hardware=False,
                  program_checked=False, extra_loader1_h1=None) -> dict:
    """包级硬检查。返回 {'errors','warnings','changed'}；有问题时抛 GuardError。

    allow: 允许改动的分区 key 集合；None 表示审计模式（不检查"未声明改动"）。
    program_checked: 调用方已用 check_program_plaintext 证明 program 引导头未变。
    """
    report = {"errors": [], "warnings": [], "changed": [], "loader1": None}
    se, ne = entries_of(stock), entries_of(new)

    # ---- R1 目录冻结
    if len(se) != len(ne):
        raise GuardError(f"分区数变化：{len(se)} → {len(ne)}（安装器会按新布局重排 NAND）")
    for s, n in zip(se, ne):
        if s["name"] != n["name"] or s["idx"] != n["idx"]:
            raise GuardError(f"目录第 {s['idx']} 项身份变化：{s['name']} → {n['name']}")
        for field, label in (("off", "off/addrA"), ("size", "size"),
                             ("ram_hint", "addrB"), ("flags", "flags")):
            if s[field] != n[field]:
                raise GuardError(
                    f"{s['name']}#{s['idx']} 目录 {label} 变化："
                    f"{s[field]:#x} → {n[field]:#x}（会改变安装器的写入位置/长度）")
        if s["h1"] != n["h1"] and allow is not None and _key(s) not in allow:
            raise GuardError(
                f"{s['name']}#{s['idx']} 的目录 h1 被改，但该分区不在改动名单里")

    # ---- R2 引导项必须保持为空
    for name in EMPTY_BOOT_PARTS:
        s = find_entry(se, name)
        n = find_entry(ne, name)
        if n["size"] != 0:
            raise GuardError(f"{name} 目录 size 从 {s['size']} 变成 {n['size']}："
                             "官方包该分区为空，加内容会覆盖真实引导区")
        if allow is not None and _key(s) in allow:
            raise GuardError(f"{name} 是引导分区，不允许列入改动名单")

    # ---- R5 未声明改动
    for s, n in zip(se, ne):
        if s["size"] == 0:
            continue
        key = _key(s)
        differs = payload(stock, s) != payload(new, n)
        if differs:
            report["changed"].append(key)
        if differs and allow is not None and key not in allow:
            raise GuardError(
                f"{s['name']}#{s['idx']} 被改写但不在改动名单里"
                "（每个改动分区都必须显式声明）")

    # ---- R3 program 引导头
    prog_idx = find_entry(se, "program")["idx"]
    prog_key = ("program", prog_idx)
    if prog_key in report["changed"] and not program_checked:
        raise GuardError(
            "program 被改，但没有提供明文校验。请同时传入官方/新 program 明文调用 "
            "check_program_plaintext()，或给 build_package.py 加 "
            "--program-plaintext STOCK=NEW；否则无法证明 U-Boot/内核/DTB 未被覆盖。")

    # ---- R4 loader1 / 救砖桩
    s1 = find_entry(se, "loader1")
    n1 = find_entry(ne, "loader1")
    if n1["size"] != 0x20000:
        raise GuardError(f"loader1 大小异常：{n1['size']}（应为 131072）")
    base_h1 = s1["h1"]
    new_h1 = n1["h1"]
    payload_differs = payload(stock, s1) != payload(new, n1)
    if new_h1 != base_h1 and not payload_differs:
        raise GuardError("loader1 的目录 h1 改了但载荷没变（清单与内容不一致）")
    if new_h1 == base_h1 and payload_differs:
        raise GuardError("loader1 载荷变了但目录 h1 没跟着换（安装器会写错分区身份）")

    if base_h1 in OPTA_H1S:
        report["loader1"] = {"kind": "already-opta", "h1": new_h1}
    elif new_h1 == base_h1:
        if real_hardware:
            raise GuardError(
                "真机包里的 loader1 仍是官方原版：刷一次就把方案 A 防砖桩覆盖掉（掉桩）。"
                "请用 mods/build.py --loader1-optA <含 optA 的整包> --real-hardware 重新打包。")
        report["warnings"].append("loader1 为官方原版：仅模拟器可用；上真机会掉桩。")
        report["loader1"] = {"kind": "stock", "h1": new_h1}
    else:
        expected = OPTA_BY_BASE_H1.get(base_h1)
        allowed = set(OPTA_H1S)
        if extra_loader1_h1:
            allowed.add(extra_loader1_h1.lower())
        if new_h1 not in allowed:
            raise GuardError(
                f"loader1 目录 h1 {new_h1[:16]}… 不在白名单。\n"
                "  改 loader1 只允许注入与本版本官方 loader1 对应的 optA 桩。")
        if expected is not None and new_h1 not in expected:
            exp_list = ", ".join(f"{h[:16]}…" for h in sorted(expected))
            raise GuardError(
                "loader1 的 optA 与本版本不匹配（跨版本硬塞会破坏防砖流程）。\n"
                f"  官方 loader1 h1={base_h1[:16]}… 只接受 optA h1∈{{{exp_list}}}")
        if expected is None:
            report["warnings"].append(
                f"官方 loader1 h1={base_h1[:16]}… 未登记 optA 对应关系，"
                f"按显式传入的 h1={new_h1[:16]}… 放行——请确认已在本版本冷启动通过。")
        if real_hardware and new_h1 not in OPTA_H1S:
            raise GuardError("真机模式只接受已登记的 optA h1")
        report["loader1"] = {"kind": "opta", "h1": new_h1}

    if real_hardware and report["loader1"] and report["loader1"]["kind"] == "stock":
        raise GuardError("真机模式不允许官方 loader1")

    return report


# ---------------------------------------------------------------- CLI

def _read_program(path: Path) -> bytes:
    data = path.read_bytes()
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="开机引导分区保护闸门（docs/103 §5.2）")
    ap.add_argument("--stock", type=Path, required=True, help="官方 UPD 包")
    ap.add_argument("--package", type=Path, required=True, help="待检查的 UPD 包")
    ap.add_argument("--allow", action="append", default=[], metavar="NAME[#IDX]",
                    help="显式声明允许改动的分区；不给则只审计引导规则")
    ap.add_argument("--real-hardware", action="store_true", help="按真机红线检查（loader1 必须 optA）")
    ap.add_argument("--program-stock", type=Path, help="官方 05_program 明文")
    ap.add_argument("--program-new", type=Path, help="新 05_program 明文")
    ap.add_argument("--allow-loader1-h1", help="新版 optA 的目录 h1（跨版本时显式登记）")
    ap.add_argument("--json", type=Path, help="把结果写到 JSON")
    args = ap.parse_args(argv)

    stock = args.stock.read_bytes()
    new = args.package.read_bytes()
    if stock[:4] != b"UPD\0" or new[:4] != b"UPD\0":
        raise SystemExit("不是 UPD 包")

    try:
        se = entries_of(stock)
        allow = resolve_allow(se, args.allow) if args.allow else None
        prog_checked = False
        info = None
        if bool(args.program_stock) ^ bool(args.program_new):
            raise SystemExit("--program-stock 与 --program-new 必须成对给出")
        if args.program_stock:
            info = check_program_plaintext(_read_program(args.program_stock),
                                           _read_program(args.program_new))
            prog_checked = True
        report = check_package(stock, new, allow=allow,
                               real_hardware=args.real_hardware,
                               program_checked=prog_checked,
                               extra_loader1_h1=args.allow_loader1_h1)
    except GuardError as exc:
        print(f"✗ 引导闸门拒绝：{exc}")
        return 1

    print(f"包：{args.package}  {len(new):,} B")
    print("改动分区：", ", ".join(f"{n}#{i}" for n, i in report["changed"]) or "（无）")
    l1 = report["loader1"]
    if l1:
        label = {"stock": "官方原版（仅模拟器）", "opta": "optA 防砖桩",
                 "already-opta": "已是 optA"}[l1["kind"]]
        print(f"loader1：{label}  h1={l1['h1'][:16]}…")
    if info:
        print(f"program 引导头：存储表/U-Boot({info['uboot_off']:#x})/"
              f"内核({info['kernel_off']:#x})/DTB({info['dtb_off']:#x}) 与官方逐字节相同")
    for w in report["warnings"]:
        print(f"⚠ {w}")
    print("✓ 引导链未被覆盖" + ("；符合真机红线" if args.real_hardware else ""))

    if args.json:
        import json
        args.json.write_text(json.dumps(
            {"changed": report["changed"], "loader1": report["loader1"],
             "warnings": report["warnings"], "program": info},
            ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GuardError as exc:
        sys.exit(f"✗ {exc}")
