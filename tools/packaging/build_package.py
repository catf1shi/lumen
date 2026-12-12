#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_package.py —— 在官方 UPD 包基础上做最小改动并重算外层校验（docs/102 M1/M3）

只做三件事，且都可验证：
  1) 改四处版本字段（外层 +0x1C/+0x1E、内层 +0x2BC/+0x2BE），四处必须一致；
  2) 可选：就地替换某个分区的数据（长度必须一致，或由调用方保证布局不变）；
  3) 重算外层 CRC32（覆盖 file[0x200:]）写回 +0x40。

写出前还会过**引导链闸门**（tools/guards/boot_guard.py，docs/01-specs/103-可刷入固件包制作与验证规范.md §5.2）：
目录布局冻结、boot/loader2/loader3/storage 保持为空、loader1 只认 optA、
program 的存储表/U-Boot/内核/DTB 逐字节不变。任何一条不满足 → 不写出。

签名（+0x220，覆盖 0x2A0..0x17C4）**不重算**——本工具假定目标机已处于
policy=1（ECDSA 与分区 SHA-256 同时跳过，见 docs/99 §9.5）。

用法
----
    python3 tools/packaging/build_package.py --stock firmware/S5m2_V37.bin \
        --out work/build/pkg-0375.bin --version 0x0375

    # 就地替换分区数据（长度必须与目录里的 size 一致）
    python3 tools/packaging/build_package.py --stock ... --out ... \
        --replace program=work/build/program.bin \
        --program-plaintext work/dec/all/05_program.bin=work/build/05_program.bin

    # 真机包（loader1 必须是 optA）
    python3 tools/packaging/build_package.py --stock ... --out ... --real-hardware \
        --replace loader1=work/build/01_loader1.enc

    # 只体检，不写
    python3 tools/packaging/build_package.py --stock firmware/S5m2_V37.bin --check
"""
from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.guards import boot_guard  # noqa: E402
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

VERSION_FIELDS = (0x1C, 0x1E, 0x2BC, 0x2BE)
CRC_FIELD = 0x40
CRC_START = 0x200


class BuildError(RuntimeError):
    pass


def load(path: Path) -> bytes:
    data = path.read_bytes()
    if data[:4] != b"UPD\0":
        raise BuildError(f"不是 UPD 包: {data[:4]!r}")
    return data


def check(data: bytes, label: str = "") -> dict:
    _, table_off, count = find_table(data)
    entries = parse_entries(data, table_off, count)
    versions = {off: struct.unpack_from("<H", data, off)[0] for off in VERSION_FIELDS}
    crc_stored = struct.unpack_from("<I", data, CRC_FIELD)[0]
    crc_calc = zlib.crc32(data[CRC_START:]) & 0xFFFFFFFF
    info = {
        "label": label,
        "size": len(data),
        "count": count,
        "versions": versions,
        "versions_consistent": len(set(versions.values())) == 1,
        "crc_stored": crc_stored,
        "crc_calc": crc_calc,
        "crc_ok": crc_stored == crc_calc,
        "entries": entries,
    }
    return info


def print_check(info: dict) -> None:
    print(f"[{info['label'] or 'check'}] size={info['size']:,} 目录={info['count']} 项")
    print("  版本字段:", {hex(k): hex(v) for k, v in info["versions"].items()},
          "一致" if info["versions_consistent"] else "★不一致")
    print(f"  CRC32: 存={info['crc_stored']:#010x} 算={info['crc_calc']:#010x} "
          f"{'OK' if info['crc_ok'] else '★不符'}")


def set_version(data: bytearray, version: int) -> None:
    for off in VERSION_FIELDS:
        struct.pack_into("<H", data, off, version & 0xFFFF)


def replace_payload(data: bytearray, entries, name: str, blob: bytes, blob_path: str = "") -> tuple:
    if "#" in name:
        base, idx_s = name.split("#", 1)
        idx = int(idx_s, 0)
        match = [x for x in entries if x["name"] == base and x["idx"] == idx]
        if not match:
            raise BuildError(f"目录里没有 {base} (idx {idx})")
    else:
        match = [x for x in entries if x["name"] == name and x["size"] > 0]
        if not match:
            raise BuildError(f"目录里没有分区 {name}")
        if len(match) > 1:
            raise BuildError(f"分区名 {name} 出现 {len(match)} 次，请用 NAME#IDX=FILE 指定")
    e = match[0]
    if len(blob) != e["size"]:
        raise BuildError(f"{name}: 新数据 {len(blob):,} B != 目录 size {e['size']:,} B"
                         "（布局会变，本工具拒绝）")
    start = e["off"] + boot_guard.PAYLOAD_DELTA
    data[start:start + e["size"]] = blob
    print(f"  已替换 {name}: {e['size']:,} B @ {start:#x}（dir.off={e['off']:#x}, flags={e['flags']}）")
    h1_file = Path(blob_path).with_suffix(".h1")
    if h1_file.exists():
        h1 = h1_file.read_text().strip()
        if len(h1) == 64:
            rec = 0x2EC + e["idx"] * 92
            data[rec + 28:rec + 60] = bytes.fromhex(h1)
            print(f"    目录 h1 已更新为 {h1[:16]}…")
    return (e["name"], e["idx"])


def rebuild_crc(data: bytearray) -> int:
    crc = zlib.crc32(data[CRC_START:]) & 0xFFFFFFFF
    struct.pack_into("<I", data, CRC_FIELD, crc)
    return crc


# 目录 off 为相对数据区偏移，真实载荷从 off+0x200 起（共 128 KiB）；
# 在该真实载荷（18_eep_fix.bin）内部，策略半字偏移即为 +0x1801A（升级器读 +0x1801A）。
# 已对 S5M2_V380_optA_eep1.bin 实测核对：仅明文 +0x1801A 由 0x0000 改为 0x0001。
POLICY_IN_FIX = 0x1801A


def set_eep_fix_policy(data: bytearray, entries, key: bytes, value: int) -> None:
    """把 18_eep_fix 分区真实载荷（off+0x200..+size）内 +0x1801A 的半字改成 value，并更新目录 h1。

    该分区是 flags=3（加密）：按 off+0x200 取完整 128 KiB 密文解密 → 改 +0x1801A 半字 →
    用同一 IV 重新加密写回 [off+0x200..off+0x200+size]，并更新目录 h1（docs/102/103）。
    """
    import hashlib
    import aes_pure

    match = [e for e in entries if e["name"] == "eep_fix" and e["size"] > 0]
    if not match:
        raise BuildError("目录里没有 eep_fix 分区")
    e = match[0]
    start = e["off"] + boot_guard.PAYLOAD_DELTA
    size = e["size"]
    iv = bytes.fromhex(e["aux16"])
    ct = bytes(data[start:start + size])
    if e["flags"] == 3:
        pt = bytearray(aes_pure.cbc_decrypt(key, iv, ct, 5))
    else:
        pt = bytearray(ct)
    old = int.from_bytes(pt[POLICY_IN_FIX:POLICY_IN_FIX + 2], "little")
    pt[POLICY_IN_FIX:POLICY_IN_FIX + 2] = (value & 0xFFFF).to_bytes(2, "little")
    new_ct = bytes(aes_pure.cbc_encrypt(key, iv, bytes(pt), 5)) if e["flags"] == 3 else bytes(pt)
    if len(new_ct) != size:
        raise BuildError(f"eep_fix 重加密长度不符 {len(new_ct)} != {size}")
    data[start:start + size] = new_ct
    h1 = hashlib.sha256(bytes(pt)).hexdigest()
    rec = 0x2EC + e["idx"] * 92
    data[rec + 28:rec + 60] = bytes.fromhex(h1)
    # 反向解密核验
    back = aes_pure.cbc_decrypt(key, iv, bytes(data[start:start + size]), 5) if e["flags"] == 3 else bytes(data[start:start + size])
    if back != bytes(pt):
        raise BuildError("eep_fix 加密往返校验失败")
    if int.from_bytes(back[POLICY_IN_FIX:POLICY_IN_FIX + 2], "little") != (value & 0xFFFF):
        raise BuildError("eep_fix 策略半字回读不符")
    print(f"  eep_fix(payload@+{start:#x})+0x{POLICY_IN_FIX:X}: {old:#06x} → {value:#06x}（已重加密+更新 h1+往返核验）")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="UPD 包最小改动 + 重算外层校验（docs/102）")
    ap.add_argument("--stock", type=Path, help="原始 UPD 包")
    ap.add_argument("--out", type=Path, help="输出包")
    ap.add_argument("--version", type=lambda s: int(s, 0), help="四处版本字段的新值，如 0x0375")
    ap.add_argument("--replace", action="append", default=[],
                    metavar="NAME=FILE", help="就地替换分区数据（长度必须一致）")
    ap.add_argument("--eep-fix-policy", type=lambda s: int(s, 0), metavar="0|1",
                    help="把 18_eep_fix 分区 +0x1801A 改成该值（需同时给 --key）")
    ap.add_argument("--key", help="载荷密钥 hex（--eep-fix-policy 需要）")
    ap.add_argument("--real-hardware", action="store_true",
                    help="按真机红线过闸门：loader1 必须是 optA（否则掉桩）")
    ap.add_argument("--program-plaintext", action="append", default=[], metavar="STOCK=NEW",
                    help="改动 program 时必须给：官方/新 05_program 明文，用于证明 "
                         "存储表/U-Boot/内核/DTB 未被覆盖（docs/103 §5.2）")
    ap.add_argument("--allow-loader1-h1", metavar="HEX",
                    help="跨版本时显式登记新的 optA 目录 h1（白名单之外的逃生口）")
    ap.add_argument("--skip-boot-guard", action="store_true",
                    help="★危险：跳过引导链闸门，仅限离线实验包")
    ap.add_argument("--check", action="store_true", help="只体检 --stock")
    args = ap.parse_args(argv)

    if not args.stock:
        ap.error("需要 --stock")
    data = load(args.stock)

    if args.check:
        print_check(check(data, "stock"))
        return 0

    if not args.out:
        ap.error("需要 --out")

    before = check(data, "stock")
    print_check(before)

    buf = bytearray(data)
    if args.version is not None:
        set_version(buf, args.version)
        print(f"  版本 → {args.version:#06x}（四处）")

    if args.eep_fix_policy is not None:
        if not args.key:
            ap.error("--eep-fix-policy 需要 --key")
        set_eep_fix_policy(buf, before["entries"], bytes.fromhex(args.key), args.eep_fix_policy)

    replaced_keys: set = set()
    for spec in args.replace:
        if "=" not in spec:
            raise SystemExit(f"--replace 格式应为 NAME=FILE: {spec}")
        name, path = spec.split("=", 1)
        replaced_keys.add(replace_payload(buf, before["entries"], name,
                                          Path(path).read_bytes(), path))
    if args.eep_fix_policy is not None:
        eep = next(e for e in before["entries"] if e["name"] == "eep_fix" and e["size"] > 0)
        replaced_keys.add(("eep_fix", eep["idx"]))

    # ---- 引导链闸门（docs/103 §5.2）：不通过就不写出任何文件
    program_checked = False
    if args.skip_boot_guard:
        print("⚠ 已跳过引导链闸门（--skip-boot-guard）——这份包不能上真机")
    else:
        if args.program_plaintext:
            if len(args.program_plaintext) != 1:
                raise BuildError("--program-plaintext 只接受一对 STOCK=NEW")
            spec = args.program_plaintext[0]
            if "=" not in spec:
                raise BuildError("--program-plaintext 格式应为 STOCK=NEW")
            stock_pt, new_pt = spec.split("=", 1)
            info = boot_guard.check_program_plaintext(Path(stock_pt).read_bytes(),
                                                      Path(new_pt).read_bytes())
            program_checked = True
            print(f"  program 引导头未动：U-Boot {info['uboot_off']:#x} / "
                  f"内核 {info['kernel_off']:#x} / DTB {info['dtb_off']:#x}")
        try:
            report = boot_guard.check_package(
                data, bytes(buf), allow=replaced_keys,
                real_hardware=args.real_hardware,
                program_checked=program_checked,
                extra_loader1_h1=args.allow_loader1_h1)
        except boot_guard.GuardError as exc:
            raise BuildError(f"引导闸门拒绝：{exc}") from exc
        for w in report["warnings"]:
            print(f"  ⚠ {w}")
        print(f"  引导闸门通过：改动 {len(report['changed'])} 个分区，"
              f"loader1={report['loader1']['kind'] if report['loader1'] else '?'}")

    crc = rebuild_crc(buf)
    print(f"  CRC32 → {crc:#010x}")

    after = check(bytes(buf), "new")
    print_check(after)
    if not after["crc_ok"]:
        raise BuildError("新包 CRC 自检失败")
    if not after["versions_consistent"]:
        raise BuildError("四处版本不一致")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(buf)
    print(f"写出 {args.out}  {len(buf):,} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
