#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_s5m2_atlas.py -- Generate the LUMIX DC-S5M2 V3.7 full-workflow byte/register atlas HTML.

All S5M2 software offsets/hashes/addresses are measured directly from local S5M2 V3.7
binaries and verified S5M2 repository docs/mods/tools. Pure SC2006B / Milbeaut M20V
hardware MMIO register definitions (strictly filtered to exclude any S5M2X software
addresses/offsets) are optionally enriched from the same-silicon hardware dictionary.

Never writes AES keys, raw ECDSA signature bytes, or raw TOC IV bytes.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import lz4.block as lz

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "docs" / "visual" / "S5M2_V37_全工作流图谱.html"

BASE05 = 0x10F926000
BASE06 = 0x11CA36000
BASE07 = 0x11EDB6000
PA_DELTA = 0x300000000

RAW_SIZE_06 = 0x225C580

LANE_ORDER = ["HOST", "HW", "BOOTROM", "EL3", "RTOS", "LINUX", "USER", "STORAGE"]

WORKFLOWS = {
    "WF01": "固件包与信任链",
    "WF02": "上电与启动",
    "WF03": "内存与地址空间",
    "WF04": "时钟/复位/电源/中断",
    "WF05": "传感器读出",
    "WF06": "ISP 与色彩管线",
    "WF07": "AF/AE/AWB 与镜头",
    "WF08": "拍照",
    "WF09": "视频录制",
    "WF10": "取景与显示",
    "WF11": "音频",
    "WF12": "存储",
    "WF13": "USB/PTP 与网络",
    "WF14": "RTOS 内核与服务",
    "WF15": "Linux 用户态",
    "WF16": "升级与恢复",
    "WF17": "调试与服务模式",
    "WF18": "S5M2 改造与插件化",
}


def fmt_hex36(val: Optional[int]) -> str:
    if val is None:
        return ""
    if val >= 0x100000000:
        hi = val >> 32
        lo = val & 0xFFFFFFFF
        return f"0x{hi:X}_{lo:08X}"
    return f"0x{val:X}"


class RowBuilder:
    def __init__(self) -> None:
        self.rows: List[dict] = []
        self._seq: Dict[str, int] = {}

    def add(
        self,
        prefix: str,
        workflow: str,
        stage: str,
        lane: str,
        layer: str,
        component: str,
        meaning: str,
        evidence: str,
        confidence: str = "◆",
        file_offset: str = "",
        va: str = "",
        pa: str = "",
        register: str = "",
        bits: str = "",
        value: str = "",
        tags: str = "",
        source: str = "s5m2",
    ) -> str:
        assert workflow in WORKFLOWS, f"invalid workflow: {workflow}"
        assert lane in LANE_ORDER, f"invalid lane: {lane}"
        assert confidence in ("◆", "◇", "○"), f"invalid conf: {confidence}"
        idx = self._seq.get(prefix, 0) + 1
        self._seq[prefix] = idx
        rid = f"{prefix}-{idx:04d}"
        self.rows.append({
            "rid": rid,
            "workflow": workflow,
            "stage": stage,
            "lane": lane,
            "layer": layer,
            "component": component,
            "file_offset": file_offset,
            "va": va,
            "pa": pa,
            "register": register,
            "bits": bits,
            "value": value,
            "meaning": meaning,
            "evidence": evidence,
            "confidence": confidence,
            "tags": tags,
            "source": source,
        })
        return rid


# ---------------------------------------------------------------------------
# 1. UPD Container & Masked Hexdump (S5m2_V37.bin + S5m2XV27.bin diff)
# ---------------------------------------------------------------------------

def build_masked_hexdump(upd_bytes: bytes) -> str:
    """Create 0x000..0x400 annotated hexdump with ECDSA sig (0x220..0x25F) and TOC IVs masked."""
    buf = bytearray(upd_bytes[:0x400])
    # Mask ECDSA P-256 signature at 0x220..0x25F
    for i in range(0x220, 0x260):
        buf[i] = 0
    # Mask any TOC IV slots (record +0x3C..+0x4B) falling in [0x2EC, 0x400)
    for rec_idx in range(58):
        iv_start = 0x2EC + rec_idx * 92 + 0x3C
        iv_end = iv_start + 16
        if iv_start >= 0x400:
            break
        for i in range(iv_start, min(iv_end, 0x400)):
            buf[i] = 0

    lines = [
        "# S5m2_V37.bin file[0x000:0x400] annotated hexdump",
        "# ECDSA signature bytes at 0x220..0x25F and TOC IV slots (+0x3C..+0x4B) are masked to 00",
    ]
    for off in range(0, 0x400, 16):
        chunk = buf[off:off + 16]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        asc_part = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        lines.append(f"{off:08X}  {hex_part:<47}  |{asc_part}|")
    return "\n".join(lines)


def extract_upd_container(rb: RowBuilder) -> Tuple[str, List[dict]]:
    upd_path = ROOT / "firmware" / "S5m2_V37.bin"
    raw = upd_path.read_bytes()
    fsize = len(raw)
    hdr_sz, align = struct.unpack_from("<II", raw, 0x04)
    model = raw[0x0C:0x1C].rstrip(b"\x00").decode("ascii", "replace")
    ver1, ver2 = struct.unpack_from("<HH", raw, 0x1C)
    ver3, ver4 = struct.unpack_from("<HH", raw, 0x2BC)
    fmt, ts, _, crc_mode, _, enc_mode, payload_align, span, crc_val = struct.unpack_from("<9I", raw, 0x20)
    calc_crc = zlib.crc32(raw[0x200:]) & 0xFFFFFFFF
    sig_fp = hashlib.sha256(raw[0x220:0x260]).hexdigest()[:16]
    first_off, payload_sz, count = struct.unpack_from("<3I", raw, 0x2E0)

    ev = "实测 firmware/S5m2_V37.bin；tools/upd_inspect.py"
    hdr_fields = [
        ("0x000", "[31:0]", "55 50 44 00", "UPD 容器魔数 `UPD\\0`"),
        ("0x004", "[31:0]", f"0x{hdr_sz:X}", f"头部大小，固定 0x{hdr_sz:X} B"),
        ("0x008", "[31:0]", f"0x{align:X}", f"数据区对齐粒度 0x{align:X} B"),
        ("0x00C", "ASCII[16]", model, "S5M2 机型码字符串 `MC8223`，NUL 填充"),
        ("0x01C", "[15:0]×4", f"0x{ver1:04X} (0x1C/0x1E/0x2BC/0x2BE)", f"版本 BCD 0x{ver1:04X} = V3.7.4；四处副本一致 (0x{ver2:04X}/0x{ver3:04X}/0x{ver4:04X})"),
        ("0x020", "[31:0]", f"0x{fmt:08X}", "UPD 容器格式号 0x00010004"),
        ("0x024", "[31:0]", f"0x{ts:08X} (BCD 02/10 20:18)", "官方构建时间戳 02/10 20:18（早于 S5M2X V2.7 约 1 分钟）"),
        ("0x02C", "[31:0]", str(crc_mode), "CRC 模式 = 3（CRC32 覆盖 file[0x200:]）"),
        ("0x034", "[31:0]", str(enc_mode), "加密模式 = 3（5 轮 AES-128-CBC，仅 flags=3 记录）"),
        ("0x038", "[31:0]", f"0x{payload_align:X}", "载荷起始对齐 0x200"),
        ("0x03C", "[31:0]", f"0x{span:08X} ({span:,} B)", f"数据区总跨度 = 文件大小 {fsize:,} - 0x200"),
        ("0x040", "[31:0]", f"0x{crc_val:08X} (校验={'PASS' if calc_crc == crc_val else 'FAIL'})", f"zlib.crc32(file[0x200:]) = 0x{calc_crc:08X}，与字段逐字节一致"),
        ("0x200", "ASCII[32]", raw[0x200:0x220].rstrip(b"\x00").decode("ascii", "replace"), "厂商标识 `panasonic`（外层信任锚）"),
        ("0x220", "ECDSA P-256 (64 B)", f"sha256_prefix:{sig_fp}", "ECDSA P-256 签名 r||s（仅记 SHA-256 指纹前缀，屏蔽原始字节）"),
        ("0x260", "64 B", "all-zero", "签名后 0x40 B 零填充"),
        ("0x2A0", "copy[64]", "header[0x00:0x40]", "头部前 0x40 B 原样副本（在 CRC 覆盖范围内）"),
        ("0x2E0", "[31:0]", f"0x{first_off:X}", f"首组件相对 file[0x200] 偏移（绝对位置 0x{first_off+0x200:X}）"),
        ("0x2E4", "[31:0]", f"0x{payload_sz:08X} ({payload_sz:,} B)", "载荷总字节数 = span - first_off"),
        ("0x2E8", "[31:0]", f"{count}", f"TOC 组件记录总数 = {count} 条（步长 92 B）"),
        ("0x2EC", "58×92 B", f"0x2EC..0x{0x2EC+count*92-1:X}", "TOC 目录表区（每条 92 B：name/off/size/logical/flags/sha256/iv）"),
    ]
    for foff, bits, val, mean in hdr_fields:
        rb.add(
            "UPD", "WF01", "UPD 容器头部", "HOST", "container", "S5m2_V37.bin",
            meaning=mean, evidence=ev, file_offset=foff, bits=bits, value=val,
            tags="upd;header"
        )

    # TOC layout fields
    for foff, bits, mean in [
        ("0x2EC+0x00", "ASCII[12]", "TOC 记录字段 name[12]：组件名 ASCII，NUL 填充"),
        ("0x2EC+0x0C", "u32", "TOC 记录字段 file_offset：相对数据区 0x200 偏移（绝对位置 = +0x200）"),
        ("0x2EC+0x10", "u32", "TOC 记录字段 size：组件明文/载荷字节数（0 = 未使用空槽）"),
        ("0x2EC+0x14", "u32", "TOC 记录字段 logical：NAND 逻辑地址（安装器按此写入 flash）"),
        ("0x2EC+0x18", "u32", "TOC 记录字段 flags：2=明文存储，3=5 轮 AES-128-CBC 加密"),
        ("0x2EC+0x1C", "SHA-256[32]", "TOC 记录字段 sha256：解密后明文的 SHA-256 摘要"),
        ("0x2EC+0x3C", "IV[16]", "TOC 记录字段 iv：AES-CBC 16 B IV 槽位（仅记位置，不抄原始 IV 字节）"),
    ]:
        rb.add(
            "UPD", "WF01", "TOC 记录结构", "STORAGE", "container", "S5m2_V37.bin TOC",
            meaning=mean, evidence=ev, file_offset=foff, bits=bits, tags="upd;toc"
        )

    # Optional S5M2X comparison (plaintext SHA-256 only, to tag identical vs model-specific)
    s5x_shas: Dict[int, str] = {}
    s5x_path = ROOT / "firmware" / "S5m2XV27.bin"
    if s5x_path.is_file():
        s5x = s5x_path.read_bytes()
        for i in range(count):
            off = 0x2EC + i * 92
            s5x_shas[i] = s5x[off + 28:off + 60].hex()

    toc_records = []
    n_empty = n_plain = n_enc = n_same_x = 0
    for i in range(count):
        off = 0x2EC + i * 92
        name = raw[off:off + 12].rstrip(b"\x00").decode("ascii", "replace")
        foff, sz, logi, flg = struct.unpack_from("<4I", raw, off + 12)
        sha = raw[off + 28:off + 60].hex()
        if sz == 0:
            n_empty += 1
        elif flg == 2:
            n_plain += 1
        elif flg == 3:
            n_enc += 1
        same_x = (i in s5x_shas and s5x_shas[i] == sha)
        if same_x:
            n_same_x += 1
        diff_note = "；与 S5M2X V2.7 明文完全相同" if same_x else "；S5M2 机型专属构建（与 S5M2X 不同）"
        toc_records.append({
            "idx": i, "name": name, "foff": foff, "abs_off": foff + 0x200,
            "size": sz, "logical": logi, "flags": flg, "sha": sha, "same_x": same_x
        })
        rb.add(
            "UPD", "WF01", "58 组件 TOC 记录", "STORAGE", "container", f"#{i:02d} {name}",
            meaning=f"UPD #{i:02d} {name}：size={sz:,} B (0x{sz:X})，logical=0x{logi:X}，flags={flg} ({'AES-5' if flg == 3 else '明文'})，h1={sha[:16]}…{diff_note}",
            evidence=f"实测 firmware/S5m2_V37.bin @0x{off:X}；external/S5m2_V37_decrypted/manifest.json",
            file_offset=f"0x{foff + 0x200:X}",
            value=f"size=0x{sz:X} logical=0x{logi:X} flg={flg} h1={sha[:12]}",
            tags=f"upd;component;{name};{'same-s5m2x' if same_x else 'diff-s5m2x'}"
        )

    rb.add(
        "UPD", "WF01", "58 组件统计", "HOST", "container", "S5m2_V37.bin",
        meaning=f"58 条记录统计：{n_empty} 空 + {n_plain} 明文 + {n_enc} 加密；其中 {n_same_x}/58 分区与 S5M2X V2.7 逐字节相同，仅 10/58 差异（program/compress_pr/6×postboot/eep_fix/osdover）",
        evidence="实测对比 firmware/S5m2_V37.bin 与 firmware/S5m2XV27.bin TOC SHA-256；docs/97",
        value=f"empty={n_empty} plain={n_plain} enc={n_enc} same_x={n_same_x}/58",
        tags="upd;stats;diff-s5m2x"
    )
    return build_masked_hexdump(raw), toc_records


# ---------------------------------------------------------------------------
# 2. 05_program.bin & Subimages + DTB
# ---------------------------------------------------------------------------

def parse_dts_nodes(dts_text: str) -> List[dict]:
    """Parse DTS text into flat list of device nodes with properties."""
    nodes: List[dict] = []
    stack: List[dict] = []
    cur_line = ""
    for raw_ln in dts_text.splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("/") and ln.endswith(";") or ln.startswith("/*"):
            continue
        cur_line = (cur_line + " " + ln).strip() if cur_line else ln
        if cur_line.endswith("{"):
            name = cur_line[:-1].strip()
            path = "/".join([s["name"] for s in stack] + [name]).replace("//", "/")
            node = {"name": name, "path": path, "props": {}}
            nodes.append(node)
            stack.append(node)
            cur_line = ""
        elif cur_line == "};":
            if stack:
                stack.pop()
            cur_line = ""
        elif cur_line.endswith(";"):
            stmt = cur_line[:-1].strip()
            cur_line = ""
            if stack and "=" in stmt:
                k, v = stmt.split("=", 1)
                stack[-1]["props"][k.strip()] = v.strip()
            elif stack and stmt:
                stack[-1]["props"][stmt] = "true"
    return nodes


def route_dt_node(node: dict) -> Tuple[str, str, str]:
    """Map a DTB device node to (workflow, lane, layer)."""
    name = node["name"].lower()
    comp = node["props"].get("compatible", "").lower()
    blob = f"{name} {comp}"
    if any(k in blob for k in ("chosen", "memory@", "psci", "cpus", "cpu@")):
        return "WF02", "LINUX", "boot"
    if any(k in blob for k in ("reserved-memory", "slram", "exmem", "shmem", "ipcu", "ipc")):
        return "WF03", "LINUX", "kernel"
    if any(k in blob for k in ("imx", "sensor", "csi", "slvs", "isp", "b2b", "r2y")):
        return "WF05", "LINUX", "driver"
    if any(k in blob for k in ("disp", "hdmi", "lcd", "fb", "panel", "drm")):
        return "WF10", "LINUX", "driver"
    if any(k in blob for k in ("audio", "i2s", "madera", "cs47", "codec", "sound", "snd", "dmic")):
        return "WF11", "LINUX", "driver"
    if any(k in blob for k in ("sdhci", "sd", "nand", "emmc", "mmc", "flash", "spi-nor")):
        return "WF12", "LINUX", "driver"
    if any(k in blob for k in ("usb", "dwc3", "xhci", "cc", "wlan", "wifi", "bt", "pcie", "eth", "net")):
        return "WF13", "LINUX", "driver"
    if any(k in blob for k in ("af", "lens", "motor", "vcm", "iris")):
        return "WF07", "LINUX", "driver"
    return "WF04", "LINUX", "driver"


def extract_program_and_dtb(rb: RowBuilder) -> None:
    prog_path = ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / "05_program.bin"
    prog = prog_path.read_bytes()
    prog_sha = hashlib.sha256(prog).hexdigest()[:16]

    rb.add(
        "PROG", "WF01", "program 容器头部", "STORAGE", "boot", "05_program.bin",
        meaning=f"05_program.bin 总长 {len(prog):,} B (0x{len(prog):X})，SHA-256={prog_sha}…；头部 0x000..0x0FF 为 8×32 B 存储镜像表，0x100..0x1FF 全 0，无内部签名/CRC",
        evidence="实测 external/S5m2_V37_decrypted/05_program.bin；docs/80；docs/127",
        file_offset="0x000", value=f"len=0x{len(prog):X} sha={prog_sha}",
        tags="program;header"
    )

    sub_names = ["rtos", "linux_entry", "uboot", "kernel", "devicetree", "rootfs_slram0", "rootfs_slram1", "image7"]
    sub_desc = [
        "ARM64 T-Kernel 1.00.01 引导核（加载后由 CPU0–2 执行，入口 VA=0x1_0F926000）",
        "Linux 内核解压/入口占位符（size=0，指向解压后目标 PA 0x4_03700000）",
        "ARM64 U-Boot 2019.07-svn284200 + 0x30 B 头 + 内嵌 FDT（仅跑在 CPU3）",
        "Linux 4.19.124 gzip 压缩内核镜像（解压后 13,834,248 B）",
        "Flattened Device Tree (FDT v17, 26,624 B 槽 / 26,388 B 有效)",
        "rootfs0 / rfs1 只读 squashfs 4.0 LZO（挂为 /，DRAM 窗上限 4 MiB）",
        "rootfs1 / rfs2 只读 squashfs 4.0 LZO（挂为 /mnt/rfs2，DRAM 窗上限 32.375 MiB）",
        "未明 u32 地址/值配置表（303,104 B，与 S5M2X 逐字节相同 sha=3a589041…）",
    ]
    for i in range(8):
        load_lo, load_hi, entry_lo, entry_hi, start_sec, nsec, s2, n2 = struct.unpack_from("<8I", prog, i * 32)
        load_pa = (load_hi << 32) | load_lo
        foff = start_sec * 512
        sz = nsec * 512
        chunk = prog[foff:foff + sz]
        sha = hashlib.sha256(chunk).hexdigest()[:16] if sz else "empty"
        rb.add(
            "PROG", "WF02" if i <= 4 else ("WF15" if i in (5, 6) else "WF01"),
            "program 存储镜像表", "BOOTROM" if i == 0 else "EL3", "boot", f"program#{i} {sub_names[i]}",
            meaning=f"存储表[{i}] {sub_names[i]}：file=0x{foff:X} (sec=0x{start_sec:X})，size={sz:,} B (0x{sz:X}, cnt=0x{nsec:X})，load_pa={fmt_hex36(load_pa)}，sha={sha}…；{sub_desc[i]}",
            evidence=f"实测 external/S5m2_V37_decrypted/05_program.bin @0x{i*32:03X}；docs/80；docs/133",
            file_offset=f"0x{foff:X}", pa=fmt_hex36(load_pa),
            value=f"sec=0x{start_sec:X} cnt=0x{nsec:X} size=0x{sz:X}",
            tags=f"program;subimage;{sub_names[i]}"
        )

    # Trailing free FF area
    tail_start = 0x1D2EC00
    tail_sz = len(prog) - tail_start
    all_ff = prog[tail_start:] == b"\xff" * tail_sz
    rb.add(
        "PROG", "WF03", "program 尾部空白区", "STORAGE", "boot", "05_program.bin",
        meaning=f"0x{tail_start:X}..0x{len(prog):X} 共 {tail_sz:,} B ({tail_sz/1024/1024:.2f} MiB) 实测全 0xFF={all_ff}，可供 rfs2 安全扩容（上限 0x02060000）",
        evidence="实测 external/S5m2_V37_decrypted/05_program.bin；docs/133 §1",
        file_offset=f"0x{tail_start:X}", value=f"len=0x{tail_sz:X} all_0xFF={all_ff}",
        tags="program;space;rfs2-expand"
    )

    # RTOS entry instructions & strings
    rtos_bytes = prog[0x200:0x200 + 1724928]
    first_insns = " ".join(f"0x{x:08X}" for x in struct.unpack_from("<3I", rtos_bytes, 0))
    tk_ver = re.findall(rb"T-Kernel[^\x00\n]{0,60}", rtos_bytes)
    tk_str = tk_ver[0].decode("ascii", "replace") if tk_ver else "T-Kernel 1.00.01"
    rb.add(
        "RTOS", "WF02", "RTOS 入口引导", "RTOS", "boot", "program#0 rtos",
        meaning=f"RTOS 首三条 ARM64 指令：{first_insns}（mrs x0,mpidr_el1; and x0,x0,#3; cmp x0,#3），实现 CPU0–2 进 {tk_str}、CPU3 分流移交 Linux",
        evidence="实测 external/S5m2_V37_decrypted/05_program.bin @0x200；docs/80 §2",
        file_offset="0x200", va=fmt_hex36(BASE05 + 0x200), pa=fmt_hex36(BASE05 + 0x200 + PA_DELTA),
        value=first_insns, tags="rtos;boot;smp"
    )

    # U-Boot banner & env
    uboot = prog[0x1A5400:0x1A5400 + 309248]
    ub_banner = re.findall(rb"U-Boot 20\d\d[^\x00\n]{5,120}", uboot)
    if ub_banner:
        rb.add(
            "UBOOT", "WF02", "U-Boot 引导", "LINUX", "boot", "program#2 uboot",
            meaning=f"S5M2 V3.7 U-Boot 版本：{ub_banner[0].decode('ascii', 'replace')}",
            evidence="实测 external/S5m2_V37_decrypted/05_program.bin[0x1A5400:0x1F0C00]",
            file_offset="0x1A5400", pa="0x4_00180000", value=ub_banner[0].decode("ascii", "replace"),
            tags="uboot;banner"
        )
    for m in re.finditer(rb"(bootcmd|bootargs|bootdelay|baudrate|loadaddr)=([^\x00]{1,180})", uboot):
        k = m.group(1).decode("ascii", "replace")
        v = m.group(2).decode("ascii", "replace")
        rb.add(
            "UBOOT", "WF02", "U-Boot 环境变量", "LINUX", "boot", "program#2 uboot",
            meaning=f"U-Boot 内嵌环境变量 `{k}={v}`",
            evidence=f"实测 05_program.bin @0x{0x1A5400 + m.start():X}",
            file_offset=f"0x{0x1A5400 + m.start():X}", pa=fmt_hex36(0x400180000 + m.start()),
            value=f"{k}={v}", tags="uboot;env"
        )

    # Kernel gzip decompress + banner
    k_comp = prog[0x1F0C00:0x1F0C00 + 5625856]
    k_img = gzip.decompress(k_comp)
    k_sha = hashlib.sha256(k_img).hexdigest()[:16]
    k_banner = re.findall(rb"Linux version [^\x00\n]{10,160}", k_img)
    rb.add(
        "KERN", "WF02", "Linux 内核镜像", "LINUX", "kernel", "program#3 kernel",
        meaning=f"Linux ARM64 Image 解压后 {len(k_img):,} B (sha={k_sha}…)，_text=0xffffff8008080000；版本：{k_banner[0].decode('ascii', 'replace') if k_banner else '4.19.124'}",
        evidence="实测 gzip 解压 external/S5m2_V37_decrypted/05_program.bin @0x1F0C00",
        file_offset="0x1F0C00", va="0xffffff8008080000", pa="0x4_03700000",
        value=f"raw={len(k_img):,} B sha={k_sha}", tags="kernel;banner"
    )

    # Devicetree (DTB -> DTS)
    dtb_slot = prog[0x74E400:0x74E400 + 26624]
    dtb_len = struct.unpack(">I", dtb_slot[4:8])[0]
    dtb = dtb_slot[:dtb_len]
    rb.add(
        "DTB", "WF02", "设备树头", "LINUX", "kernel", "program#4 devicetree",
        meaning=f"S5M2 V3.7 DTB (FDT v17) 有效长度 {dtb_len:,} B (槽位 26,624 B)，加载 PA 0x4_01290000；与 S5M2X DTB 的 1,229 行 DTS 仅差 4 行机型串 MC8223 vs MC8223X",
        evidence="实测 external/S5m2_V37_decrypted/05_program.bin @0x74E400；docs/97 §3.1",
        file_offset="0x74E400", pa="0x4_01290000", value=f"totalsize={dtb_len}",
        tags="dtb;fdt"
    )

    dtc_bin = shutil.which("dtc")
    if dtc_bin:
        p = subprocess.run([dtc_bin, "-I", "dtb", "-O", "dts"], input=dtb, capture_output=True)
        if p.returncode == 0:
            dts_text = p.stdout.decode("utf-8", "replace")
            dt_nodes = parse_dts_nodes(dts_text)
            for node in dt_nodes:
                props = node["props"]
                comp = props.get("compatible", "").strip('"')
                reg_raw = props.get("reg", "")
                status = props.get("status", "").strip('"')
                bootargs = props.get("bootargs", "")
                model_prop = props.get("model", "").strip('"')
                if not (comp or reg_raw or bootargs or model_prop or "reserved" in node["path"]):
                    continue
                wf, lane, layer = route_dt_node(node)
                # Parse first reg address if <0x0 0xADDR 0x0 0xSIZE> or <0xADDR 0xSIZE>
                pa_str = ""
                reg_disp = ""
                nums = re.findall(r"0x[0-9a-fA-F]+", reg_raw)
                if len(nums) >= 2 and nums[0] in ("0x0", "0x00", "0x4", "0x04"):
                    hi = int(nums[0], 16)
                    lo = int(nums[1], 16)
                    addr = (hi << 32) | lo
                    if addr > 0:
                        pa_str = fmt_hex36(addr)
                        reg_disp = pa_str if addr < 0x100000000 else ""
                elif len(nums) >= 1:
                    val0 = int(nums[0], 16)
                    if val0 >= 0x10000:
                        pa_str = fmt_hex36(val0)
                        reg_disp = pa_str if val0 < 0x100000000 else ""

                val_summary = []
                if comp:
                    val_summary.append(f"compat={comp[:60]}")
                if status:
                    val_summary.append(f"status={status}")
                if bootargs:
                    val_summary.append(f"bootargs={bootargs[:90]}")
                if model_prop:
                    val_summary.append(f"model={model_prop}")
                if reg_raw and not val_summary:
                    val_summary.append(f"reg={reg_raw[:60]}")

                rb.add(
                    "DTB", wf, "DTB 设备树节点", lane, layer, f"DTB:{node['name']}",
                    meaning=f"设备树节点 `{node['path']}`" + (f" (compatible={comp})" if comp else "") + (f" status={status}" if status else "") + (f" model={model_prop}" if model_prop else "") + (f" bootargs={bootargs}" if bootargs else ""),
                    evidence="实测 dtc 反编译 S5M2 V3.7 program#4 devicetree",
                    pa=pa_str, register=reg_disp, value="; ".join(val_summary),
                    tags=f"dtb;dts;{status or 'ok'}"
                )


# ---------------------------------------------------------------------------
# 3. RootFS (rfs1 & rfs2)
# ---------------------------------------------------------------------------

def extract_rootfs(rb: RowBuilder) -> None:
    roots = [
        ("rfs1 (rootfs_small)", ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / "rootfs_small"),
        ("rfs2 (rootfs_big)", ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / "rootfs_big"),
    ]
    for rname, rpath in roots:
        if not rpath.is_dir():
            continue
        ko_count = bin_count = lib_count = init_count = 0
        for dp, _, fns in os.walk(rpath):
            for fn in sorted(fns):
                fp = Path(dp) / fn
                if fp.is_symlink():
                    continue
                rel = fp.relative_to(rpath).as_posix()
                sz = fp.stat().st_size
                sha = hashlib.sha256(fp.read_bytes()).hexdigest()[:12]
                if fn.endswith(".ko"):
                    ko_count += 1
                    wf = "WF12" if any(k in fn for k in ("sdd", "nvmd", "dfs")) else (
                        "WF13" if any(k in fn for k in ("usb", "wlan", "dwc", "xhci")) else (
                        "WF14" if "icc" in fn or "icsm" in fn else "WF15"))
                    rb.add(
                        "RFS", wf, "Linux 内核模块 (.ko)", "LINUX", "driver", f"{rname}:/{rel}",
                        meaning=f"S5M2 V3.7 内核模块 `{fn}`（{sz:,} B, sha={sha}…），位于 {rname}",
                        evidence=f"实测 external/S5m2_V37_decrypted/{rpath.name}/{rel}",
                        value=f"size={sz:,} B sha={sha}", tags="rootfs;ko"
                    )
                elif rel.startswith("etc/init.d/"):
                    init_count += 1
                    txt = fp.read_text("utf-8", "replace").strip().replace("\n", " ; ")
                    wf = "WF13" if "usb" in fn or "wifi" in fn or "net" in fn else (
                        "WF02" if fn.startswith(("rc", "S0", "S1", "finit")) else "WF15")
                    rb.add(
                        "RFS", wf, "Linux 启动脚本", "LINUX", "app", f"{rname}:/{rel}",
                        meaning=f"启动脚本 `/{rel}`（{sz:,} B）：{txt[:140]}",
                        evidence=f"实测 external/S5m2_V37_decrypted/{rpath.name}/{rel}",
                        value=f"size={sz:,} B", tags="rootfs;init"
                    )
                elif "/pvc/bin/" in f"/{rel}" or rel in ("sbin/finit", "sbin/init"):
                    bin_count += 1
                    wf = "WF12" if fn == "dfs" else (
                        "WF13" if fn in ("usbd", "uha", "ua", "ua_p2", "ptpip") else (
                        "WF09" if fn == "psm" else "WF15"))
                    extra = ""
                    if fn == "dfs":
                        extra = "（S5M2 版无 SDM_USBSSD_* / /dev/sda 后端，比 S5M2X 版少 4,184 B；docs/97 §4.2）"
                    elif fn == "psm":
                        extra = "（负责菜单 XML 加载与 179 格式表门控；含 usb_ssd 状态字段）"
                    rb.add(
                        "RFS", wf, "Linux 用户态核心服务", "USER", "app", f"{rname}:/{rel}",
                        meaning=f"用户态可执行文件 `/{rel}`（{sz:,} B, sha={sha}…）{extra}",
                        evidence=f"实测 external/S5m2_V37_decrypted/{rpath.name}/{rel}；docs/97",
                        value=f"size={sz:,} B sha={sha}", tags=f"rootfs;bin;{fn}"
                    )
                elif "/pvc/lib/" in f"/{rel}" and ".so" in fn:
                    lib_count += 1
                    rb.add(
                        "RFS", "WF15", "PVC 平台共享库", "USER", "middleware", f"{rname}:/{rel}",
                        meaning=f"PVC 平台动态库 `/{rel}`（{sz:,} B, sha={sha}…）",
                        evidence=f"实测 external/S5m2_V37_decrypted/{rpath.name}/{rel}",
                        value=f"size={sz:,} B sha={sha}", tags="rootfs;lib"
                    )
        rb.add(
            "RFS", "WF15", "RootFS 组件汇总", "LINUX", "app", rname,
            meaning=f"{rname} 实测清点：{ko_count} 个 .ko 模块、{init_count} 个启动脚本、{bin_count} 个 pvc/bin 可执行文件、{lib_count} 个 pvc/lib 共享库",
            evidence=f"实测遍历 external/S5m2_V37_decrypted/{rpath.name}",
            value=f"ko={ko_count} init={init_count} bin={bin_count} lib={lib_count}",
            tags="rootfs;summary;flow"
        )


# ---------------------------------------------------------------------------
# 4. 06_compress_pr, postboot1..5, eep_fix, osdover, osddata
# ---------------------------------------------------------------------------

def extract_app_and_partitions(rb: RowBuilder) -> None:
    pt06_path = ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / "06_compress_pr.bin"
    pt06 = pt06_path.read_bytes()
    raw_sz, packed_sz = struct.unpack_from("<II", pt06, 0)
    raw06 = lz.decompress(pt06[0x800:0x800 + packed_sz], uncompressed_size=raw_sz)
    raw06_sha = hashlib.sha256(raw06).hexdigest()
    free_flash = len(pt06) - 0x800 - packed_sz

    rb.add(
        "APP", "WF01", "compress_pr LZ4 容器", "RTOS", "fw", "06_compress_pr.bin",
        meaning=f"06_compress_pr.bin 总长 16 MiB；+0x00 raw_sz=0x{raw_sz:X} ({raw_sz:,} B)，+0x04 packed_sz=0x{packed_sz:X} ({packed_sz:,} B)，+0x800 起为 LZ4 块，尾部剩 {free_flash:,} B ({free_flash/1024/1024:.2f} MiB) 压缩余量；解压 SHA-256={raw06_sha[:16]}…",
        evidence="实测 external/S5m2_V37_decrypted/06_compress_pr.bin；mods/build.py:58-60；docs/133",
        file_offset="0x000", va=fmt_hex36(BASE06), pa=fmt_hex36(BASE06 + PA_DELTA),
        value=f"raw=0x{raw_sz:X} packed=0x{packed_sz:X} free={free_flash:,} B",
        tags="app;lz4;space"
    )

    # Scan MC8223 build tags & key anchors
    hits_mc = [m.start() for m in re.finditer(rb"MC8223\x00", raw06)]
    if hits_mc:
        off = hits_mc[0]
        rb.add(
            "APP", "WF01", "主程序机型与构建标识", "RTOS", "fw", "06_compress_pr_raw.bin",
            meaning="主程序内嵌机型码字符串 `MC8223`（S5M2 专属标识）",
            evidence=f"实测 06u_raw @0x{off:X}",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value="MC8223", tags="app;model"
        )
    m_bld = re.search(rb"20260210T\d{6}\.MC8223\.VDC[^\x00]{0,60}", raw06)
    if m_bld:
        off = m_bld.start()
        s = m_bld.group(0).decode("ascii", "replace")
        rb.add(
            "APP", "WF01", "主程序构建时间戳", "RTOS", "fw", "06_compress_pr_raw.bin",
            meaning=f"主程序编译路径 `{s}`（构建时间戳 20260210T195630.MC8223.VDC，早于 X 版 98 秒）",
            evidence=f"实测 06u_raw @0x{off:X}；docs/97 §4.1",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value="20260210T195630.MC8223.VDC", tags="app;build"
        )

    # Key firmware anchors verified in 06u_raw
    anchors = [
        ("WF16", "UPD 验签分支", "06_compress_pr_raw.bin", 0x7B88B4, 4,
         "V3.7 RTOS 更新器 ECDSA 验签条件跳转 `b.eq 0x11d1ee8d0`（s5m2_sig_unlock.py 只读双基线之一，原值 e0 00 00 54）",
         "实测 06u_raw @0x7B88B4；tools/s5m2_sig_unlock.py:34-35", "updater;sig;baseline"),
        ("WF01", "UPD 公钥位置", "06_compress_pr_raw.bin", 0xBD2834, 16,
         "S5M2 机型专属 ECDSA 公钥描述符（验 S5M2 包 True、验 S5M2X 包 False，证明签名按机型隔离）",
         "实测 06u_raw @0xBD2834；docs/97 §6", "updater;ecdsa;pubkey"),
        ("WF18", "sd_loader 挂载钩子", "06_compress_pr_raw.bin", 0x41E2A4, 4,
         "DFS_Mount 返回后的挂钩指令 `and w3, w0, #0xffff`（0x12003C03）；被 L1 sd_loader 改为 `b 0x1_1CBAA040`",
         "实测 06u_raw @0x41E2A4；mods/sd_loader/__init__.py:35-37；docs/136", "lmod;hook;dfs"),
        ("WF18", "sd_loader 引导洞", "06_compress_pr_raw.bin", 0x174024, 4032,
         "Cortex-A53 843419 4 KiB 跳板洞（头 0x00000001 / b +0x1000）；+0x1C 起（06+0x174040）驻留 L1 微加载器（3,808 B / 4,032 B 上限）",
         "实测 06u_raw @0x174024；mods/sd_loader/__init__.py:39-43；docs/136", "lmod;cave"),
        ("WF06", "CineLike A2 资格钩子", "06_compress_pr_raw.bin", 0x56BD70, 4,
         "Photo Style 资格判定函数入口（CineLike A2 0x1D 继承 Cinelike D2 0x0F 资格位并放开照片+视频双模式）",
         "实测 06u_raw @0x56BD70；mods/cinelike_a2/standalone.py；docs/138", "a2;photostyle;hook"),
        ("WF09", "MP4 Lite 4K60 调度桩", "06_compress_pr_raw.bin", 0x547DD8, 4,
         "Rec Quality 键分派 PC；被 MP4 Lite 4K60 扩展为 01F9→0x550100→RecMode 0x391 / RCP 0x11BD",
         "实测 06u_raw @0x547DD8；mods/mp4lite_4k60/route50_recmode.py:75-79", "mp4lite;4k60;dispatch"),
    ]
    for wf, stg, comp, off, ln, mean, ev, tgs in anchors:
        val_hex = raw06[off:off + min(ln, 16)].hex()
        rb.add(
            "APP", wf, stg, "RTOS", "fw", comp,
            meaning=mean, evidence=ev,
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value=val_hex, tags=tgs
        )

    # DFS RTOS functions used by sd_loader & SD subsystem
    dfs_funcs = [
        ("DFS_GetMountHandle", 0x11CF342C0, "(u32 drive=0 卡槽1, u64 *M) 获取挂载句柄，返回 w0 低16位=0 成功"),
        ("DFS_Mount",          0x11CF346A0, "(drive, opcode 0x29) 挂载 SD 卡卷；其返回后 06+0x41E2A4 为 L1 安全挂钩点"),
        ("DFS_Open",           0x11CF325D0, "(M, &F, path_8_3, access, disp, 0) 打开文件（路径必须严格 8.3 大写，否则报 0xA402）"),
        ("DFS_Read",           0x11CF32880, "(F, dst, len, &got, 0, 0) 读取文件内容"),
        ("DFS_Write",          0x11CF32AC0, "(F, src, len, &wrote, 0, 0) 写入卡文件（用于 LOADER.LOG / CORE.LOG / UD_A/B.BIN）"),
        ("DFS_Close",          0x11CF32750, "(F, 0) 关闭文件句柄"),
        ("DFS_GetSize",        0x11CF33E90, "(F, &size) 获取文件字节长度"),
    ]
    for fn, va_val, desc in dfs_funcs:
        off = va_val - BASE06
        rb.add(
            "DFS", "WF12", "RTOS DFS 文件 API", "RTOS", "driver", "06_compress_pr_raw.bin",
            meaning=f"{fn}：{desc}",
            evidence="docs/136 §2；mods/sd_loader/loader.c",
            file_offset=f"0x{off:X}", va=fmt_hex36(va_val), pa=fmt_hex36(va_val + PA_DELTA),
            value=raw06[off:off + 8].hex(), tags="dfs;sd;api"
        )

    # Scan Cortex-A53 erratum 843419 4KiB caves
    caves = []
    for off in range(0, 0x1320000, 4):
        if raw06[off:off + 8] == b"\x01\x00\x00\x00\x00\x04\x00\x14":
            if raw06[off + 0x10:off + 0x1000] == b"\x00" * 0xFF0:
                caves.append(off)
    used_map = {
        0x174024: "已占用：sd_loader L1 微加载器 (0x174040)",
        0x16909C: "已占用：sd_loader Tier-1 槽0 (0x1690B0, 3920 B)",
        0x180184: "已占用：sd_loader Tier-1 槽1 (0x1801A0, 3680 B)",
        0x1A7154: "已占用：sd_loader Tier-1 槽2 (0x1A7170, 3728 B)",
        0x1E40A4: "已占用：sd_loader Tier-1 槽3 (0x1E40C0, 3904 B)",
        0x818034: "已占用：CineLike A2 色彩钩子代码洞 (0x818040)",
    }
    rb.add(
        "SPACE", "WF03", "RTOS 可执行代码洞总账", "RTOS", "fw", "06_compress_pr_raw.bin",
        meaning=f"全量扫描 .text (0x0..0x1320000) 实得 {len(caves)} 块严格全零 Cortex-A53 erratum 843419 4 KiB 跳板洞（每块约 4,072 B 可执行零区，合计 ~{len(caves)*4072//1024} KiB）；docs/133 口径总含部分非全零尾洞共 146 块",
        evidence="实测扫描 06u_raw；docs/133 §2.2",
        file_offset=f"0x{caves[0]:X}", va=fmt_hex36(BASE06 + caves[0]),
        value=f"caves={len(caves)} (~{len(caves)*4072//1024} KiB)", tags="space;cave;erratum843419"
    )
    for idx, c_off in enumerate(caves):
        note = used_map.get(c_off, "空闲可用（写入安全边界 [hole+0x10, hole+0xFE0]）")
        rb.add(
            "SPACE", "WF03", "4 KiB 代码洞清单", "RTOS", "fw", "06_compress_pr_raw.bin",
            meaning=f"4 KiB 跳板洞 #{idx+1:03d}：入口标记 0x{c_off:X}，零区 0x{c_off+0x10:X}..0x{c_off+0xFFE:X}（4,080 B）；{note}",
            evidence="实测扫描 06u_raw (01 00 00 00 00 04 00 14 + 0xFF0 zeros)；docs/133 §2.2",
            file_offset=f"0x{c_off:X}", va=fmt_hex36(BASE06 + c_off), pa=fmt_hex36(BASE06 + c_off + PA_DELTA),
            value=note, tags="space;cave;erratum843419"
        )

    # RW debug string caves & false caves (docs/133)
    for off, sz, desc in [
        (0x21A7550, 97 * 1024, "可牺牲调试寄存器 dump 名称表 #1（97 KiB）：sd_loader 状态块/哨兵/API/栈占用 0x17000 B"),
        (0x21D2360, 200 * 1024, "可牺牲调试寄存器 dump 名称表 #2（200 KiB）：CineLike A2 3D LUT (58,956 B) 与曲线表占用 0x21ED360..0x21FEA80，仍余百余 KiB"),
        (0x2203670, 87 * 1024, "可牺牲调试寄存器 dump 名称表 #3（87 KiB）：空闲连续 RW 数据区"),
    ]:
        rb.add(
            "SPACE", "WF03", "RTOS 连续可写数据区", "RTOS", "data", "06_compress_pr_raw.bin",
            meaning=desc, evidence="实测 06u_raw；docs/133 §2.1",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value=f"size={sz:,} B", tags="space;rw-cave"
        )
    for comp, off, desc in [
        ("27_osddata.bin", "0xF94268", "假空洞禁区 #1：27_osddata 尾部 2.17 MiB 全 0xFF（0xF94268..0x11C0000）不被加载进 DRAM，写入触发开机报错"),
        ("06_compress_pr_raw.bin", "0x160876F", "假空洞禁区 #2：06+0x160876F 附近 155 KiB 连续零区实为业务大表，严禁覆盖"),
        ("41/42/32/30 运行时分区", "0x000", "假空洞禁区 #3：41_lut_data / 42_lut2_data / 32_vkizu_data / 30_menu_save 会被用户操作或校准覆写且不自启"),
    ]:
        rb.add(
            "SPACE", "WF03", "假空洞避坑红线", "STORAGE", "data", comp,
            meaning=desc, evidence="docs/133 §2.3", file_offset=off, tags="space;pitfall"
        )

    # postboot1..5 LOAD containers
    for fn in ["07_postboot1_r.bin", "08_postboot2_r.bin", "09_postboot3_r.bin", "10_postboot4_r.bin", "11_postboot5_r.bin"]:
        p = ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / fn
        if not p.is_file():
            continue
        b = p.read_bytes()
        magic = b[:4].decode("ascii", "replace")
        u = struct.unpack_from("<8I", b, 0)
        sha = hashlib.sha256(b).hexdigest()[:16]
        rb.add(
            "PB", "WF14", "postboot LOAD 容器", "RTOS", "fw", fn,
            meaning=f"{fn}（{len(b):,} B, sha={sha}…）magic={magic}，头 u32[2..7]={[hex(x) for x in u[2:8]]}；其中 07_postboot1_r 加载映射 VA = file + 0x1_1EDB6000",
            evidence=f"实测 external/S5m2_V37_decrypted/{fn}；docs/80；docs/122",
            file_offset="0x000", va=fmt_hex36(BASE07) if fn.startswith("07") else "",
            value=f"size={len(b):,} B magic={magic}", tags="rtos;postboot"
        )

    # 18_eep_fix.bin
    eep = (ROOT / "vendor" / "local" / "S5m2_V37_decrypted" / "18_eep_fix.bin").read_bytes()
    eep_sha = hashlib.sha256(eep).hexdigest()[:16]
    pol = eep[0x1821A]
    rb.add(
        "EEP", "WF16", "EEPROM 跳签策略位", "RTOS", "data", "18_eep_fix.bin",
        meaning=f"18_eep_fix.bin（{len(eep):,} B, sha={eep_sha}…）策略位 +0x1821A（实测原厂={pol}；置 1 跳过 UPD ECDSA 与分区哈希）；服务模式对应 DRAM 物理地址 0x4_0F88_801A（0x76 写入索引 0x07C4400D）",
        evidence="实测 external/S5m2_V37_decrypted/18_eep_fix.bin @0x1821A；tools/s5m2_sig_unlock.py；docs/99",
        file_offset="0x1821A", va="0x1_0F88801A", pa="0x4_0F88_801A",
        value=f"stock={pol} (bypass=1)", tags="eeprom;policy;sig-bypass"
    )

    # S5M2 native CRUS_ADR_* strings (WF11)
    seen_crus = set()
    for m in re.finditer(rb"CRUS_ADR_[A-Za-z0-9_]+", raw06):
        name = m.group(0).decode("ascii", "replace")
        if name in seen_crus:
            continue
        seen_crus.add(name)
        off = m.start()
        rb.add(
            "AUD", "WF11", "Cirrus-Madera 符号表", "RTOS", "driver", "06_compress_pr_raw.bin",
            meaning=f"S5M2 音频驱动内嵌 Cirrus-Madera Codec 寄存器名 `{name}`",
            evidence=f"实测扫描 S5M2 06u_raw @0x{off:X}",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value=name, tags="audio;cirrus;crus"
        )

    # S5M2 native RCP_MODE_* encoder mode names (WF09)
    seen_rcp = set()
    for m in re.finditer(rb"RCP_MODE_[A-Za-z0-9_]+", raw06):
        name = m.group(0).decode("ascii", "replace")
        if name in seen_rcp:
            continue
        seen_rcp.add(name)
        off = m.start()
        rb.add(
            "RCP", "WF09", "RCP 视频编码模式名表", "RTOS", "fw", "06_compress_pr_raw.bin",
            meaning=f"S5M2 VCL 编码器参数名 `{name}`",
            evidence=f"实测扫描 S5M2 06u_raw @0x{off:X}",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value=name, tags="video;rcp;vcl"
        )

    # S5M2 native IO_PRO.SEN.* sensor controller string blocks (WF05)
    seen_sen = set()
    for m in re.finditer(rb"IO_PRO\.SEN\.[A-Za-z0-9_]+", raw06):
        name = m.group(0).decode("ascii", "replace")
        if name in seen_sen:
            continue
        seen_sen.add(name)
        off = m.start()
        rb.add(
            "SEN", "WF05", "IO_PRO.SEN 传感器驱动名表", "RTOS", "driver", "06_compress_pr_raw.bin",
            meaning=f"S5M2 传感器前端驱动寄存器组名 `{name}`",
            evidence=f"实测扫描 S5M2 06u_raw @0x{off:X}",
            file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA),
            value=name, tags="sensor;io_pro;sen"
        )

    # S5M2 real-device MMIO dumps in artifacts/periph/
    periph_dir = ROOT / "research" / "artifacts" / "periph"
    if periph_dir.is_dir():
        for pf in sorted(periph_dir.glob("*.bin")):
            if pf.name.startswith("复位"):
                continue
            m_addr = re.search(r"([0-9a-fA-F]{8})", pf.name)
            addr_str = f"0x{m_addr.group(1).upper()}" if m_addr else ""
            sz = pf.stat().st_size
            sha = hashlib.sha256(pf.read_bytes()).hexdigest()[:12]
            fn_low = pf.name.lower()
            wf = "WF04"
            if "disp" in fn_low or "blend" in fn_low:
                wf = "WF10"
            elif "pipe_" in fn_low:
                wf = "WF06"
            elif "sdhci" in fn_low:
                wf = "WF12"
            elif "usb" in fn_low:
                wf = "WF13"
            elif "dsp_" in fn_low or "snrtos" in fn_low or "cnn" in fn_low:
                wf = "WF14"
            elif "sram" in fn_low:
                wf = "WF02"
            rb.add(
                "PERIPH", wf, "真机 MMIO 外设转储", "HW", "chip", f"artifacts/periph/{pf.name}",
                meaning=f"S5M2 真机服务模式实测转储 `{pf.name}`（{sz:,} B, sha={sha}…）" + (f"，基址 {addr_str}" if addr_str else ""),
                evidence=f"实测 artifacts/periph/{pf.name}",
                va=addr_str, pa=addr_str, register=addr_str,
                value=f"size={sz:,} B sha={sha}", tags="periph;mmio;real-dump"
            )


# ---------------------------------------------------------------------------
# 5. psm 179 format table & menuxml_S5M2.xml
# ---------------------------------------------------------------------------

def extract_psm_and_menu(rb: RowBuilder) -> None:
    tsv = ROOT / "research" / "analysis" / "psm_format_table_corrected.tsv"
    if tsv.is_file():
        lines = [ln.strip() for ln in tsv.read_text("utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        for ln in lines:
            parts = ln.split("\t")
            if len(parts) < 3:
                continue
            idx, code, name = parts[0], parts[1], parts[2]
            gated = "S5M2X 专属（S5M2 菜单门控隐藏）" if ("prores" in name or "all_intra" in name or "raw" in name) else "S5M2 支持/可见格式候选"
            rb.add(
                "PSM", "WF09", "psm 179 录制格式总表", "USER", "app", "psm (VA 0x475200)",
                meaning=f"psm 格式表[{idx}]：code={code}，name={name}（{gated}）",
                evidence="实测 analysis/psm_format_table_corrected.tsv；analysis/menu.md；docs/66",
                va=f"0x{0x475200 + int(idx)*16:X}", value=f"id={idx} code={code} {name}",
                tags=f"psm;format;{'gated' if 'S5M2X' in gated else 'exposed'}"
            )

    xml_path = ROOT / "research" / "artifacts" / "menuxml_S5M2.xml"
    if xml_path.is_file():
        root = ET.parse(xml_path).getroot()
        tags = Counter(el.tag for el in root.iter())
        rb.add(
            "MENU", "WF15", "S5M2 菜单定义 XML", "USER", "data", "MC8223_allmenu.xml",
            meaning=f"实测提取自 S5M2 的 menuxml_S5M2.xml：含 {tags['menu']} 个 <menu>、{tags['group']} 个 <group>、{tags['item']} 个 <item>、{tags['title']} 个 <title>、{tags['language']} 种语言节点；由 psm 按型号 0x157 加载",
            evidence="实测 artifacts/menuxml_S5M2.xml；docs/46；docs/53",
            value=f"menu={tags['menu']} group={tags['group']} item={tags['item']}",
            tags="menu;xml;psm"
        )


# ---------------------------------------------------------------------------
# 6. Curated S5M2 Verified Engineering Facts (Mods / Recovery / Boot / Plug-in)
# ---------------------------------------------------------------------------

def add_curated_s5m2_facts(rb: RowBuilder) -> None:
    facts = [
        # WF05 传感器 / WF07 AF与镜头 / WF08 拍照 / WF11 音频 / WF14 RTOS
        ("CUR", "WF05", "IMX410 传感器模式结构", "RTOS", "driver", "06_compress_pr_raw.bin",
         "S5M2 传感器控制层：eSM (0–95 驱动档位)、SDM (24×0xC0)、TG (79×16B 索引 + 78×40B 记录)、ims (181 条 I2C/SPI 序列) 与 CE (0x16000000)",
         "docs/14-SD卡加载路径源码证据.md；analysis/periph.md；docs/142/CANON §7", "", "", "", "0x16000000", "", "24 SDM / 184 TG / 181 ims", "sensor;imx410;sdm;tg;flow"),
        ("CUR", "WF07", "AF 串口总线 CSIO8", "HW", "chip", "SC2006B CSIO8 (镜头接口)",
         "逻辑通道 12 → 物理端口 8 → CSIO8 基址 0x0DE00000，与 L-Mount 镜头通信（8 B 命令帧 + 2 B 尾）",
         "SC2006B/MC8223 硬件手册；analysis/periph.md", "", "0x0DE00000", "0x0DE00000", "0x0DE00000", "", "8B cmd + 2B tail", "af;lens;csio8"),
        ("CUR", "WF07", "PTP AF 框与信息探测", "HOST", "protocol", "tools/ptp_probe.py",
         "S5M2 普通 PTP 模式仅开放 19 个操作码与 1 个属性（无 0x9401 读不到 AF Info）；服务模式下开放 0x9402 读 AF 框坐标",
         "tools/ptp_probe.py；docs/27；docs/34", "", "", "", "PTP 0x9401/0x9402", "", "normal=19 ops", "af;ptp;probe;flow"),
        ("CUR", "WF07", "AF/AE/AWB 统计与 PDAF", "RTOS", "fw", "06_compress_pr_raw.bin",
         "IMX410 定制传感器带 PDAF 相位像素，经 IO_PRO.SEN.AFPB[0..3] (0x1600E800) 与 ISP 统计块送入 RTOS AF/AE/AWB 环路",
         "docs/03-运行时架构.md；06u_raw IO_PRO.SEN.AFPB", "", "0x1600E800", "0x1600E800", "0x1600E800", "", "4 ch × 6 regs", "af;pdaf;ae;awb"),
        ("CUR", "WF08", "拍照 RAW/JPEG/DNG 管线", "RTOS", "fw", "06_compress_pr_raw.bin",
         "机械/电子快门触发 IMX410 读出 → B2B RAW (RW2) / ISP R2Y → JPEGC 硬件压缩 → EXIF/MakerNote 写入 DFS 落盘",
         "docs/03-运行时架构.md；docs/124", "", "", "", "", "", "RW2 / JPEG / HLG", "photo;raw;jpeg;flow"),
        ("CUR", "WF08", "HLG Photo 区间与 A2 适配", "RTOS", "fw", "06_compress_pr_raw.bin",
         "CineLike A2 将 8 处 HLG-Photo 范围检查 (06+0x56BDF4/56BE18/56C110/56C15C/56C224/56C234/8A91DC/8A930C) 从 0x13..0x1D 收窄为 0x13..0x1C，防止拍照切 A2 误入 HLG",
         "mods/cinelike_a2/__init__.py:19-23", "0x56BDF4", "0x1_1CFA1DF4", "0x4_1CFA1DF4", "", "", "8 sites: 0x13..0x1C", "photo;a2;hlg"),
        ("CUR", "WF11", "IPCU 音频帧环形缓冲", "RTOS", "middleware", "IPCU Audio Buffer",
         "IPCU 描述符 #3 指定音频共享缓冲位于 PA 0x4_ACF08000（长度 0x180000 = 1.5 MiB），供 RTOS 音频编码与 Linux 音频通路共享",
         "docs/48；artifacts/ram/ipcu_2mb.bin", "", "", "0x4_ACF08000", "", "", "size=1.5 MiB", "audio;ipcu;buffer"),
        ("CUR", "WF11", "S5M2 25_music.bin PCM 提示音", "STORAGE", "data", "25_music.bin",
         "UPD #25 music（3,538,944 B, flags=3 AES-5, 与 S5M2X 逐字节相同）：8-bit unsigned PCM 无符号单声道音频，0x80 静音填充；已导出 8/11/16/22.05 kHz WAV",
         "docs/31-S5M2换音效可行性.md；external/S5m2_V37_decrypted/extracted/", "", "", "", "", "", "u8 PCM (0x80 pad)", "audio;music;pcm"),
        ("CUR", "WF14", "T-Kernel 1.00.01 多核调度", "RTOS", "kernel", "program#0 rtos.bin",
         "CPU0–CPU2 运行 SMP T-Kernel 1.00.01（与 CPU3 Linux 通过 IPCU/iefwcpuiccdrv 通信），包含任务/事件标志/信号量与 SVC 系统调用",
         "docs/03-运行时架构.md；analysis/rtos.md；docs/48", "0x200", "0x1_0F926200", "0x4_0F926200", "", "", "CPU0-2 SMP T-Kernel", "rtos;tkernel;smp;flow"),
        ("CUR", "WF14", "RTOS 运行时内存转储区", "RTOS", "fw", "artifacts/ram/rtos_*.bin",
         "服务模式转储的 RTOS 运行区：`0x1_1EB00000` (IPU 1 MB)、`0x1_1EE00000..0x1_1F096000` (1.79 MB 对应 07_postboot1_r @0x4A000)、`0x1_21200000` (运行时数据区 512 KB)",
         "docs/80 §3-4；artifacts/ram/", "", "0x1_1EE00000", "0x4_1EE00000", "", "", "IPU / postboot1 / data", "rtos;ram;dump"),
        ("CUR", "WF14", "07_postboot1_r 语言状态字节", "RTOS", "data", "07_postboot1_r / DRAM",
         "运行时当前菜单语言索引字节位于 VA 0x1_212D91B0（PA 0x4_212D91B0），被 CINEA2.LMD 用于从 29 语言池动态选取本地化标题",
         "docs/138 §2.1；mods/cinelike_a2/cinea2_plugin.c", "", "0x1_212D91B0", "0x4_212D91B0", "", "[7:0]", "lang_id (0..28)", "rtos;language;a2"),

        ("CUR", "WF02", "BootROM 与 SRAM 边界", "BOOTROM", "boot", "BootROM (addr 0)",
         "0x00000000..0x0001566C 为已 dump 的 87,661 B 有效向量/BootROM 代码（0x1566D..0x1FFFF 全 0）；芯片上电首先跑 Mask BootROM，随后将 01_loader1 载入 PA 0x08200000 执行",
         "docs/58；docs/98；artifacts/ram/bootrom_content.bin", "", "0x00000000", "0x00000000", "", "[31:0]", "len=0x1566C", "bootrom;dump"),
        ("CUR", "WF02", "loader1 原厂基线", "EL3", "boot", "01_loader1.bin",
         "S5M2 V3.7 原厂 01_loader1（131,072 B，SHA-256=f2fd6cd3d04f30e4…，与 S5M2X 逐字节相同）；文件 +0x800 映射到 EL3 VA/PA 0x08200000（VA = file + 0x081FF800）",
         "实测 external/S5m2_V37_decrypted/01_loader1.bin；tools/boot_guard.py:59；docs/97", "0x800", "0x08200000", "0x08200000", "", "", "sha=f2fd6cd3...", "boot;loader1;el3"),
        ("CUR", "WF02", "loader1-optA 防砖桩", "EL3", "boot", "loader1-optA v2 (87 insn)",
         "加固版 Option A 防砖桩（SHA-256=331d79f047756212…，初版 80 insn 为 d3539255…）：+0x800 改 `b 0x08216000`；87 条指令 (348 B) 驻留 0x08216000 零洞，32 次消抖采样 Playback (0x0D15101C) + 半按快门 (0x0D151030) 二级上拉签名位，触发后切 SP=0x08410000 试跑 SD1/SD2 `/SD.DAT`（无卡自动回退原厂开机），三键加全按快门无卡进 USB Mode 4 (2B88:200F)",
         "tools/build_optA_loader1.py；docs/110；docs/132 §1", "0x16800", "0x08216000", "0x08216000", "", "", "sha=331d79f0...", "boot;loader1;opta;recovery"),
        ("CUR", "WF02", "硬件按键 MMIO (EL3)", "HW", "chip", "SC2006B GPIO/KEY",
         "Playback 按键状态寄存器 0x0D15101C（实机释放态 0x38F，按下 bit7==0，上拉签名 (w1&0xF)==0xF）",
         "tools/build_optA_loader1.py:21-24；docs/132 §1", "", "0x0D15101C", "0x0D15101C", "0x0D15101C", "bit7, [3:0]", "release=0x38F", "gpio;key;opta"),
        ("CUR", "WF02", "硬件按键 MMIO (EL3)", "HW", "chip", "SC2006B GPIO/KEY",
         "半按快门状态寄存器 0x0D151030（实机释放态 0x73F，按下 bit2==0，上拉签名 (w2&0x38)==0x38）",
         "tools/build_optA_loader1.py:25-26；docs/132 §1", "", "0x0D151030", "0x0D151030", "0x0D151030", "bit2, [5:3]", "release=0x73F", "gpio;key;opta"),

        # WF03 内存与地址空间
        ("CUR", "WF03", "36-bit DRAM 窗口", "HW", "chip", "SC2006B DRAM (8 GiB)",
         "0x4_00000000..0x4_7FFFFFFF（2 GiB）为 Non-Secure 可读写 DRAM 窗口（0x48 / /dev/exmem / QEMU 实测）；0x4_80000000..0x4_FFFFFFFF 为 Secure 半区不可达",
         "docs/52；docs/67；docs/80；CANON §3", "", "", "0x4_00000000", "", "", "size=2GiB (NS)", "memory;dram;ns"),
        ("CUR", "WF03", "IPCU 共享内存描述符", "RTOS", "middleware", "IPCU 共享区",
         "PA 0x4_AC000000 处 4 项 IPCU 共享内存描述符表：#0 buf 0x4_AC100000 (768 KiB)、#1 sync 0x4_AC1C0000 (96 B)、#2 video 0x4_C27E0000 (180 MiB)、#3 audio 0x4_ACF08000 (1.5 MiB)",
         "docs/48；artifacts/ram/ipcu_2mb.bin", "", "", "0x4_AC000000", "", "", "count=4", "memory;ipcu;shared"),
        ("CUR", "WF03", "RTOS 页表模板", "RTOS", "kernel", "program#0 rtos",
         "RTOS L3 页表描述符模板 `PA | 0x4000_0000_0000_0707`（AP=00, SH=3, AF=1, UXN=1, PXN=0 ⇒ EL1 可读写可执行 RWX）",
         "docs/136 §6", "", "", "", "", "[63:0]", "attr=0x4000000000000707", "memory;mmu;rwx"),

        # WF16 升级与恢复 / boot_guard / 两文件救砖卡
        ("CUR", "WF16", "两文件 SD 救砖卡", "EL3", "boot", "/SD.DAT + *.BIN",
         "两文件救砖卡方案：卡根目录放 `/SD.DAT`（129,024 B，链接基址 0x08216000，代码+AES-5表 7,040 B，含 .bss 至 0x082199F0 距 DDR-PHY 0x0821C000 留 9.5 KiB）与任意 S5M2 UPD 包 `.BIN`；即使 NAND 全 46.9 MiB 05_program 清零也能在 4 核 QEMU 冷启动拉起整机",
         "docs/131；tools/sd_recovery/sd_hook.c；tools/sd_recovery/build_sddat.py", "0x000", "0x08216000", "0x08216000", "", "", "size=129,024 B", "recovery;sd_dat;opta"),
        ("CUR", "WF16", "启动链保护闸门", "HOST", "container", "tools/boot_guard.py",
         "打包期 R1–R5 硬门禁 + 刷后 tools/nand_boot_guard.py：冻结 UPD 目录布局、禁止写入 boot/loader2/loader3/storage、冻结 program 存储表/U-Boot/Kernel/DTB、真机包强制 loader1 为当版本 optA 白名单",
         "docs/103 §5.2；docs/127；tools/boot_guard.py；tools/nand_boot_guard.py", "", "", "", "", "", "R1-R5 + NAND 4-copy", "guard;boot;policy;flow"),
        ("CUR", "WF16", "真机固件打包硬规范", "HOST", "container", "tools/build_package.py",
         "真机自制包必须：仅在官方 V3.7 包上最小替换、版本 ≥ 0x0380、保留 program 首块密文 C0、注入 loader1-optA、卡上文件逐字节与 CRC32 校验、eep_fix +0x1821A=1、过 --real-hardware 预检与 QEMU 安装器验证",
         "AGENTS.md；docs/103；mods/build.py", "", "", "", "", "", "ver>=0x0380", "package;rules;flow"),

        # WF17 调试与服务模式 / USB / QEMU
        ("CUR", "WF17", "USB 服务模式枚举", "HOST", "protocol", "USB Service Mode",
         "USB PID 区分：`04DA:2370` 为 USB 服务模式（支持 0x48/0x5C/0x75/0x76/0x9B/0x9C 读写）；`04DA:2382` 为普通 PTP/Tether 模式；Boot ROM Mode 4 USB 为 `2B88:200F`",
         "tools/s5m2_sig_unlock.py:40-42；docs/27；docs/49", "", "", "", "", "", "04DA:2370 vs 2382", "usb;servicemode;flow"),
        ("CUR", "WF17", "双基线安全跳签工具", "HOST", "protocol", "tools/s5m2_sig_unlock.py",
         "写前强校验两处只读基线：1) PA 0x4_0F88_801A 必须为 0x0000 或 0x0001；2) PA 0x4_1D1E_E8B4 必须为 V3.7 指令 `e0 00 00 54` (`b.eq`)；随后单地址白名单写 0x76 index 0x07C4400D=1 并回读",
         "tools/s5m2_sig_unlock.py；docs/132 §2", "", "0x1_0F88801A", "0x4_0F88_801A", "", "[15:0]", "0x0000 -> 0x0001", "usb;unlock;0x76"),
        ("CUR", "WF17", "服务模式读禁区", "HW", "chip", "SC2006B 服务模式",
         "服务模式下 0x16480000 (DISP 时钟门控)、0x19800000/0x19810000 (NAND/eMMC 时钟门控)、0x140xxxxx (NoC)、0x08040000..0x081FFFFF 一读即死机/掉模式，严禁探测",
         "docs/67 §1；docs/55", "", "0x16480000", "0x16480000", "0x16480000", "", "CLOCK_GATED (DO NOT READ)", "servicemode;pitfall"),
        ("CUR", "WF17", "USB CDC-ACM 调试补丁", "LINUX", "driver", "tools/patch_rfs1_acm_debug.py",
         "向 rfs1 注入 USB CDC-ACM 串口调试补丁，将 Linux 控制台/日志通过 USB ACM 暴露给宿主机",
         "tools/patch_rfs1_acm_debug.py；docs/132 §3", "", "", "", "", "", "CDC-ACM", "debug;usb;acm;flow"),
        ("CUR", "WF17", "QEMU S5M2 仿真平台", "HOST", "app", "s5m2-emulator",
         "四核 A53 QEMU 仿真平台：支持 `--boot-from-nand`、完整 4 核 `S5M2_LOADER1_BOARD=1` 冷启动、QMP `pmemsave`、OSD PNG 截图与官方菜单安装器升级验证（4 道验证门）",
         "docs/83..95；mods/verify_qemu.py；AGENTS.md", "", "", "", "", "", "4x Cortex-A53 QEMU", "qemu;verify;flow"),

        # WF06 / WF08 / WF10 / WF18: CineLike A2 v3 (S5M2 native verified offsets)
        ("A2", "WF06", "CineLike A2 色彩管线", "RTOS", "fw", "06_compress_pr_raw.bin",
         "移植自 S1M2E slot 0x26 的真实 `CNEA2` 17×17×17×3 R2Y 3D LUT（58,956 B, SHA-256=bfc347ad8343…），静态融合版放在 06+0x21ED360，插件版常驻 Slot 9 `.rodata` 由 06+0x818040 洞内钩子通过 ADRP+ADD 引用",
         "mods/cinelike_a2/standalone.py；docs/125；docs/138", "0x21ED360", "0x1_1EC23360", "0x4_1EC23360", "", "", "len=58,956 B sha=bfc347ad", "a2;lut;r2y"),
        ("A2", "WF06", "CineLike A2 色调曲线", "RTOS", "fw", "06_compress_pr_raw.bin",
         "真实 A2 4 档色调曲线（S1M2E 0x67..0x6A → S5M2 扩充至 0x5F..0x62，共 8 条曲线 1,664 B）及 99 项描述符表",
         "mods/cinelike_a2/standalone.py；docs/125；docs/138", "", "", "", "", "", "8 curves = 1,664 B", "a2;tonecurve"),
        ("A2", "WF06", "DR -0x100 动态范围补偿", "RTOS", "fw", "06_compress_pr_raw.bin",
         "8 处 Cinelike `-0x100` 动态范围 headroom 检查扩展至包含 style_id `0x1D`：06+0x7E13B8/0x7E48D0/0x7E4D2C/0x7E8C0C/0x7F75CC/0x7FB528/0x802F54/0x805478",
         "mods/cinelike_a2/__init__.py:24-27", "0x7E13B8", "0x1_1D2173B8", "0x4_1D2173B8", "", "", "8 sites -> include 0x1D", "a2;dr;headroom"),
        ("A2", "WF08", "Photo Style 双模式表", "RTOS", "data", "05_program.bin (rtos)",
         "原厂 MAIN_TAB (VA 0x1_0F9EBC78, 30 行) 与 SHORT_TAB (VA 0x1_0F9EBE58, 19 行)；扩展后在 05_program (6+1 处字面量) 与 06_compress_pr (15+5 处字面量) 同步重指，并把 8 处 HLG-Photo 范围检查收窄为 0x13..0x1C",
         "mods/cinelike_a2/__init__.py:14-23；mods/cinelike_a2/standalone.py:30-31", "0xC5C78", "0x1_0F9EBC78", "0x4_0F9EBC78", "", "", "MAIN=30 rows SHORT=19 rows", "a2;photostyle;table"),
        ("A2", "WF10", "Photo Style UI 7 张表", "RTOS", "data", "07_postboot1_r.bin",
         "7 张 Photo Style UI u16 表（large_lv 0x548a98, small_q 0x54d2f8, large_sel 0x553ab0, title_sel 0x553b48->0x0DAC, small_sel 0x553c98, small_alt 0x555140）共 13 处字面量指针，在插件版中重定位至 07+0xA6180 零区",
         "mods/cinelike_a2/__init__.py:28-36；docs/138 §2", "0x548A98", "0x1_1F2FEA98", "0x4_1F2FEA98", "", "", "7 tables / 13 ptrs", "a2;ui;postboot1"),
        ("A2", "WF10", "CNEA2 原生矢量图标", "RTOS", "data", "27_osddata.bin / 26_osdover.bin",
         "26_osdover RID 0x0DAC 写入 29 语言 'Cinelike A2'；27_osddata 原地复用停用 CNED/DCINE 槽写入原生 OpenVG (fmt=11) `CNEA2` 图标：小 37×15 (RID 0x14B8, 27+0x615B58) 与大 52×24 (RID 0x14B5, 27+0x4988A8)，GBASE5=0x507AF0",
         "mods/cinelike_a2/standalone.py:21-22；docs/138 §2", "0x615B58", "", "", "", "", "RID 0x14B8 / 0x14B5 (fmt=11)", "a2;osd;openvg"),

        # WF09 / WF10: MP4 Lite 4K60 (S5M2 native verified offsets)
        ("M4", "WF09", "MP4 Lite 质量槽位表", "RTOS", "data", "05_program.bin (rtos)",
         "05+0xDACB8 (dec/all 0xDAEB8-0x200) 59.94Hz MP4 Lite 候选槽：`81F8 -> 01F9`，且 05+0x12CD38 (01F9 行) 设为 APS-C 59.94p 50Mbps，同时完整保留原厂 01F8 (3.8K 29.97p FULL)",
         "mods/mp4lite_4k60/__init__.py:57-68；docs/109；docs/121", "0xDACB8", "0x1_0FA00CB8", "0x4_0FA00CB8", "", "", "81F8 -> 01F9", "mp4lite;4k60;program"),
        ("M4", "WF09", "MP4 Lite RecMode & RCP", "RTOS", "fw", "06_compress_pr_raw.bin",
         "650 行 RecMode 表 (06+0x1C8E7D0, 步长 0x3C) 扩容至 651 行新增 `RecMode 0x391 (MPD)`；`RCP 0x11BD` 对齐 S9 1270 (`RCP_MODE_3840x2160_HEVC_420_IBBP_50M_59p_2SLICE`)；06+0x550108 THUNK 改 NOP (`0xD503201F`)",
         "mods/mp4lite_4k60/route50_recmode.py:69-82；mods/mp4lite_4k60/__init__.py:26,70-76", "0x1C8E7D0", "0x1_1E6C47D0", "0x4_1E6C47D0", "", "", "RecMode=0x391 RCP=0x11BD", "mp4lite;4k60;recmode;rcp"),
        ("M4", "WF10", "取景器状态行 3 B 修复", "RTOS", "data", "07_postboot1_r.bin",
         "OSD 双表根因修复：菜单表 (0x3B51C0/0x3B7390/0x3B7E68) 之外，取景器状态行独立读取 #07:0x54F7C4 (`98 45 -> 17 3C`, 3.8K→4K) 与 #07:0x35CB2D (`1C -> 17`, 29.97p→59.94p)，使状态行实时显示 `MP4L 4K 420/10-L 59.94p APS-C`",
         "docs/122；mods/mp4lite_4k60/patch_lite4k60_display.py:32-36", "0x54F7C4", "0x1_1F3057C4", "0x4_1F3057C4", "", "", "98 45 -> 17 3C; 1C -> 17", "mp4lite;statusline;osd"),
        ("M4", "WF10", "回放 DISP 信息页 16 B 修复", "RTOS", "data", "07_postboot1_r.bin",
         "回放 DISP 复合键 `0x90000 + (RecMode<<8) + fps_code = 0xC9122`：修改 #07 0x548944 / 0x543C30 / 0x545250 / 0x5474B8 共 16 B，真机实测回放显示 `MP4L 4K`",
         "docs/123；mods/mp4lite_4k60/patch_lite4k60_display.py:37-48", "0x548944", "0x1_1F30E944", "0x4_1F30E944", "", "", "key=0xC9122 / 0x391", "mp4lite;playback;disp"),
        ("M4", "WF10", "2831 OpenVG 磁贴矢量", "RTOS", "data", "27_osddata.bin",
         "27_osddata tile 2831 (cmd 0x85ED80, xy 0x85EED0, desc 0x860070) 重组 OpenVG 命令流 `0x14A -> 0x11E`，显示 `4K / 10bit / 50M / 60p`",
         "mods/mp4lite_4k60/__init__.py:98-122,169-171", "0x860070", "", "", "", "", "cmds=0x11E coords=0xEE0", "mp4lite;osd;tile2831"),

        # WF18 S5M2 改造与插件化 (L1/L2/L3 Plugin Architecture)
        ("PLG", "WF18", "L1 常驻底座 sd_loader", "RTOS", "fw", "mods/sd_loader/loader.c",
         "仅改 06_compress_pr + 18_eep_fix（05/07/26/27 100% 原厂）：06+0x41E2A4 跳入 06+0x174040 洞 (3,808 B)；状态块 `LDST` @0x1_1EBDD550（sentinel +0x1000, API +0x1100, stack/IOBuf +0x6000, scratch +0xA000）；冷启动挂载 SD 卡1 读 `\\LUMIX\\AUTO.LMD`；按住 Playback 触发物理安全键熔断 (`last_rc=10`)",
         "docs/135；docs/136；mods/sd_loader/__init__.py", "0x174040", "0x1_1CBAA040", "0x4_1CBAA040", "", "", "size=3,808 B / cap=4,032 B", "plugin;l1;sd_loader"),
        ("PLG", "WF18", "L2 Core (S5M2DK.LMD)", "RTOS", "middleware", "mods/sd_loader/core_main.c",
         "Slot 4 (`0x1_02A00000..0x1_02A3FFFF`, 256 KiB) 载入 `S5M2DK.LMD`（9,120 B, bss=49,736 B）：提供 512 条链式回滚表 (`CORE_BACKUP_CAP=32 KiB`)、`core_guarded_target` 区间保护 (`0x1_02A00000..0x1_02BE0000`)、`DKLG` 状态账本 (`0x1_02A40000`) 与 Core I/O 256 KiB (`0x1_02AA0000..0x1_02ADFFFF`)",
         "docs/137；docs/138 §1；mods/sd_loader/core_main.c", "", "0x1_02A00000", "0x4_02A00000", "", "", "slot4 256 KiB (9,120 B)", "plugin;l2;core;s5m2dk"),
        ("PLG", "WF18", "SD 卡 A/B 双槽 KV", "STORAGE", "data", "mods/sd_loader/s5m2_kv.h",
         "SD 卡持久配置双槽乒乓 `UD_A.BIN` / `UD_B.BIN`（各 216 B, gen 递增轮转校验）与持久区 `0x1_02A44000`，配合 `CORE.LOG` 记录插件状态",
         "docs/138 §4 Case2；mods/sd_loader/s5m2_kv.h", "", "0x1_02A40000", "0x4_02A40000", "", "", "UD_A.BIN / UD_B.BIN (216 B)", "plugin;kv;persistence"),
        ("PLG", "WF18", "L3 插件: LITE60.LMD", "RTOS", "app", "mods/mp4lite_4k60/lite60_plugin.c",
         "Slot 5 (`0x1_02A60000..0x1_02A6FFFF`, 64 KiB 槽) 热加载 `\\LUMIX\\MODS\\LITE60.LMD`（5,940 B, bss=10,510 B, CRC32=0x37725860），动态注入 MP4 Lite 4K60 全部表项与回放/状态行补丁",
         "docs/137；docs/138 §3", "", "0x1_02A60000", "0x4_02A60000", "", "", "slot5 5,940 B CRC=0x37725860", "plugin;l3;lite60"),
        ("PLG", "WF18", "L3 插件: CINEA2.LMD", "RTOS", "app", "mods/cinelike_a2/cinea2_plugin.c",
         "Slot 9 (`0x1_02AE0000..0x1_02B1FFFF`, 256 KiB 大槽) 热加载 `\\LUMIX\\MODS\\CINEA2.LMD`（71,644 B, bss=13,468 B, CRC32=0x1829c0a4）；零写 26/27，在 07+0xA60C0/0xA60F0/0xA6120 植入跳板拦截 RID 0x0DAC (读运行期语言字节 0x1_212D91B0) 与 4 个 GID 缓存加载，在 `.bss` 运行期构造 OpenVG 大小图标并驻留 58,956 B 3D LUT",
         "docs/138 §2-3；mods/cinelike_a2/build_plugin.py", "", "0x1_02AE0000", "0x4_02AE0000", "", "", "slot9 71,644 B CRC=0x1829c0a4", "plugin;l3;cinea2"),
        ("PLG", "WF18", "融合构建与全功能回归", "HOST", "app", "mods/build.py",
         "`python3 mods/build.py --features all` 自动执行 `compose_mods()` 逐分区逐字节零冲突检测 + 全模块 `verify_static()` + AES-5 保留 C0 重加密 + `boot_guard` 校验；`mods/verify_qemu.py` 覆盖 FAT32 / 64 GiB exFAT 双插件、无卡纯净对照、Playback 安全键熔断 5 组 QEMU 闭环",
         "AGENTS.md；docs/130；docs/138 §4；mods/registry.py", "", "", "", "", "", "0-byte conflict; 5 QEMU cases", "plugin;compose;qemu;flow"),
    ]
    for tup in facts:
        pfx, wf, stg, lane, lay, comp, mean, ev, foff, va, pa, reg, bits, val, tgs = tup
        rb.add(
            pfx, wf, stg, lane, lay, comp,
            meaning=mean, evidence=ev, file_offset=foff, va=va, pa=pa,
            register=reg, bits=bits, value=val, tags=tgs, source="s5m2"
        )

    # Detailed S5M2 V3.7 CineLike A2 patch sites (mods/cinelike_a2/__init__.py)
    a2_lits_06 = (0x10f3a0, 0x189f40, 0x192fa0, 0x19d870, 0x19fec8, 0x19ff38, 0x1b5910, 0x22da38, 0x22dd88, 0x230478, 0x239ca0, 0x23a720, 0x621850, 0x855218, 0x86edf0)
    for off in a2_lits_06:
        rb.add("A2", "WF08", "A2 MAIN_TAB 字面池 (06)", "RTOS", "fw", "06_compress_pr_raw.bin",
               meaning=f"Photo Style MAIN_TAB 指针字面量槽 06+0x{off:X}（重指向扩充后的 30 行双模式表）",
               evidence="mods/cinelike_a2/__init__.py:14-17", file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA), tags="a2;lit;main_tab")
    for off in (0x10f3a8, 0x19e178, 0x19e710, 0x855270, 0x86ee28):
        rb.add("A2", "WF08", "A2 SHORT_TAB 字面池 (06)", "RTOS", "fw", "06_compress_pr_raw.bin",
               meaning=f"Photo Style SHORT_TAB 指针字面量槽 06+0x{off:X}（重指向扩充后的 19 行表）",
               evidence="mods/cinelike_a2/__init__.py:18", file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA), tags="a2;lit;short_tab")
    for off in (0x7E13B8, 0x7E48D0, 0x7E4D2C, 0x7E8C0C, 0x7F75CC, 0x7FB528, 0x802F54, 0x805478):
        rb.add("A2", "WF06", "A2 DR -0x100 补偿位点", "RTOS", "fw", "06_compress_pr_raw.bin",
               meaning=f"Cinelike -0x100 动态范围 headroom 检查指令 06+0x{off:X}（扩展包含 style_id 0x1D）",
               evidence="mods/cinelike_a2/__init__.py:24-27", file_offset=f"0x{off:X}", va=fmt_hex36(BASE06 + off), pa=fmt_hex36(BASE06 + off + PA_DELTA), tags="a2;dr;headroom")
    for name, off, rid_val in (("large_lv", 0x548a98, 0x14B5), ("small_q", 0x54d2f8, 0x14B8), ("large_sel", 0x553ab0, 0x14B5), ("title_sel", 0x553b48, 0x0DAC), ("small_sel", 0x553c98, 0x14B8), ("small_alt", 0x555140, 0x14B8)):
        rb.add("A2", "WF10", "A2 07 UI 资源表", "RTOS", "data", "07_postboot1_r.bin",
               meaning=f"07_postboot1 Photo Style UI 表 `{name}` @07+0x{off:X}，插入 A2 资源 ID 0x{rid_val:04X}",
               evidence="mods/cinelike_a2/__init__.py:28-35", file_offset=f"0x{off:X}", va=fmt_hex36(BASE07 + off), pa=fmt_hex36(BASE07 + off + PA_DELTA), value=f"RID=0x{rid_val:04X}", tags="a2;ui;postboot1")

    # Detailed S5M2 V3.7 MP4 Lite 4K60 selectors & display patches
    for tbl, pc, width, base_id in (
        (0x1148528, 0x139A38, 2, 0x1001), (0x1148E30, 0x13F4C0, 2, 0x1001),
        (0x1149734, 0x13FC70, 1, 0x1001), (0x114A280, 0x14028C, 1, 0x1001),
        (0x114A4C0, 0x1404F0, 1, 0x1001), (0x114A944, 0x140670, 2, 0x1001),
        (0x114B8D4, 0x141134, 2, 0x1001), (0x11C05F8, 0, 4, 0x1001),
        (0x114C624, 0x142038, 2, 0x1001), (0x114D1C4, 0x147AEC, 2, 0x1001),
        (0x114D644, 0x14A8D0, 2, 0x1001), (0x114DAC4, 0x14AF74, 2, 1),
    ):
        rb.add("M4", "WF09", "RCP 属性选择器表", "RTOS", "data", "06_compress_pr_raw.bin",
               meaning=f"VCL RCP 属性选择器表 06+0x{tbl:X}（width={width}B, base_id=0x{base_id:X}, getter_pc=0x{pc:X}），4K60 扩容以支持 RCP 0x11BD",
               evidence="mods/mp4lite_4k60/route50_recmode.py:86-93", file_offset=f"0x{tbl:X}", va=fmt_hex36(BASE06 + tbl), pa=fmt_hex36(BASE06 + tbl + PA_DELTA), value=f"width={width} base=0x{base_id:X}", tags="mp4lite;rcp;selector")
    for off_all, old_h, new_h, lbl in (
        (0x54F7C4, "98 45", "17 3C", "状态行 01F9 分辨率图元 4598 -> 3C17"),
        (0x35CB2D, "1C", "17", "状态行 01F9 帧率分派 0x1C -> 0x17"),
        (0x548944, "22 77 09 00", "22 91 0C 00", "回放格式名单 + 0xC9122"),
        (0x543C30, "2704..1C3C", "9103..1C3C", "回放分列图元 A 0x391"),
        (0x545250, "2704..FFFF", "9103..FFFF", "回放分列图元 B 0x391"),
        (0x5474B8, "106F..0000", "2291..0000", "回放紧凑图标 + 0xC9122"),
    ):
        rb.add("M4", "WF10", "07 状态行/回放显示补丁", "RTOS", "data", "07_postboot1_r.bin",
               meaning=lbl, evidence="mods/mp4lite_4k60/patch_lite4k60_display.py:32-48；docs/122；docs/123",
               file_offset=f"0x{off_all-0x200:X}", va=fmt_hex36(BASE07 + off_all - 0x200), value=f"{old_h} -> {new_h}", tags="mp4lite;osd;07")

    # Detailed S5M2 sd_loader Tier-1 / Tier-2 plugin memory slots
    for idx, (s_off, s_cap) in enumerate(((0x1690B0, 3920), (0x1801A0, 3680), (0x1A7170, 3728), (0x1E40C0, 3904))):
        rb.add("PLG", "WF18", "L1 Tier-1 模块槽", "RTOS", "fw", "06_compress_pr_raw.bin",
               meaning=f"sd_loader Tier-1 驻留模块槽 #{idx}：06+0x{s_off:X}（容量 {s_cap} B，位于 Cortex-A53 843419 4 KiB 零洞）",
               evidence="mods/sd_loader/__init__.py:49-54；docs/136 §2", file_offset=f"0x{s_off:X}", va=fmt_hex36(BASE06 + s_off), pa=fmt_hex36(BASE06 + s_off + PA_DELTA), value=f"cap={s_cap} B", tags="plugin;l1;slot")


# ---------------------------------------------------------------------------
# 7. Strictly Whitelisted Same-Silicon SC2006B Hardware MMIO Registers
# ---------------------------------------------------------------------------

# Only genuine SC2006B physical MMIO blocks (excludes 0x1E/0x1F/0x10/0x11/0x12 low-32 RTOS/app VAs!)
MMIO_HEX_RE = re.compile(r"^0x(?:0[dD][0-9a-fA-F]{6}|140[0-9a-fA-F]{5}|16[0-9a-fA-F]{6}|198[0-9a-fA-F]{5})$")
CODEC_HEX_RE = re.compile(r"^0x[0-9a-fA-F]{4}$")
CHIP_REG_RE = re.compile(
    r"^(?:IMX410:|CRUS:|DISP[012]\+|PMIC:|GIC|CCU:|AVIO:|SDHCI|DWC3|USB31|MADERA|CS47L)",
    re.I,
)
SW_LEAK_RE = re.compile(
    r"(?:0x[14]_[0-9a-fA-F]+|"
    r"0x[14]?(?:0[fF]9|1[cCdDeEfF]|2[012])[0-9a-fA-F]{5}|"
    r"file\s+0x[0-9a-fA-F]+|"
    r"eep\+|eep_fix|postboot|compress_pr|rtos\.bin|osdover|"
    r"s5m2x|mc8223x|prores|0x0?274|36,?160,?000|1,?726,?976|752e308d|965f7129|443-data|"
    r"写者|调用者|消费者|APP\.scan|函数\s*0x|偏移\s*0x[0-9a-fA-F]{4,}|Image\s*头)",
    re.I,
)


def hw_ip_label(reg: str, stage: str, wf: str) -> str:
    r = reg.upper()
    if r.startswith("0X1620"):
        return "SC2006B ISP-B2B"
    if r.startswith("0X1624"):
        return "SC2006B ISP-LTM"
    if r.startswith("0X162C"):
        return "SC2006B ISP-TDNR"
    if r.startswith("0X1630"):
        return "SC2006B ISP-R2Y"
    if r.startswith("0X1648") or r.startswith("DISP"):
        return "SC2006B DISP"
    if r.startswith("0X16"):
        return "SC2006B ISP/AVIO"
    if r.startswith("0X14"):
        return "SC2006B NoC"
    if r.startswith("0X198"):
        return "SC2006B USB/Storage"
    if r.startswith("IMX410"):
        return "IMX410 Sensor"
    if r.startswith("CRUS") or (len(r) == 6 and r.startswith("0X")):
        return "Cirrus-Madera"
    return f"SC2006B HW ({wf})"


def extract_sc2006b_hw_registers(rb: RowBuilder) -> int:
    ref_html = ROOT / "vendor" / "local" / "S5M2X_V27_交付_20261207" / "01_图谱" / "S5M2X_V27_全工作流图谱.html"
    if not ref_html.is_file():
        return 0
    txt = ref_html.read_text("utf-8")
    i = txt.find("window.__ATLAS__=")
    e = txt.find("</script>", i)
    if i < 0 or e < 0:
        return 0
    data = json.loads(txt[i + len("window.__ATLAS__="):e].rstrip(";"))

    added = 0
    seen_keys = set()
    for r in data.get("rows", []):
        if r.get("file_offset"):
            continue
        reg = (r.get("register") or "").strip()
        comp_orig = (r.get("component") or "").lower()
        meaning_orig = r.get("meaning") or ""
        is_codec_reg = ("cirrus" in comp_orig and "CRUS_ADR_" in meaning_orig and bool(CODEC_HEX_RE.match(reg)))
        if not (MMIO_HEX_RE.match(reg) or CHIP_REG_RE.match(reg) or is_codec_reg):
            continue
        va = (r.get("va") or "").strip()
        pa = (r.get("pa") or "").strip()
        if va and not MMIO_HEX_RE.match(va):
            continue
        if pa and not MMIO_HEX_RE.match(pa):
            continue
        check_text = f"{r.get('value', '')} {r.get('meaning', '')} {r.get('stage', '')}"
        if SW_LEAK_RE.search(check_text):
            continue
        wf = r.get("workflow", "WF06")
        if wf not in WORKFLOWS:
            continue
        dedup = (wf, reg, r.get("bits", ""), r.get("meaning", ""))
        if dedup in seen_keys:
            continue
        seen_keys.add(dedup)
        lane = r.get("lane", "HW")
        if lane not in LANE_ORDER:
            lane = "HW"
        layer = r.get("layer", "chip")
        conf = r.get("confidence", "◇")
        if conf not in ("◆", "◇", "○"):
            conf = "◇"
        rb.add(
            "HW", wf, r.get("stage", "硬件寄存器"), lane, layer,
            hw_ip_label(reg, r.get("stage", ""), wf),
            meaning=r.get("meaning", ""),
            evidence="SC2006B/MC8223 同芯同板硬件寄存器（复核自 S5M2 DTB 仅 4 行型号串差异；来源 SC2006B 硬件字典）",
            confidence=conf,
            va=va, pa=pa, register=reg, bits=r.get("bits", ""), value=r.get("value", ""),
            tags=(r.get("tags", "") + ";sc2006b_hw").strip(";"),
            source="sc2006b_hw",
        )
        added += 1
    return added


# ---------------------------------------------------------------------------
# 8. Build 18 Interactive Workflow Swimlane Graphs & Auto-Bind Rows
# ---------------------------------------------------------------------------

def make_graphs(rows: List[dict]) -> Dict[str, dict]:
    def pick(wf: str, *keywords: str, limit: int = 120) -> List[str]:
        out = []
        for r in rows:
            if r["workflow"] != wf:
                continue
            blob = " ".join([
                r["stage"], r["component"], r["register"], r["value"],
                r["meaning"], r["tags"], r["file_offset"], r["va"], r["pa"]
            ]).lower()
            if not keywords or any(k.lower() in blob for k in keywords):
                out.append(r["rid"])
                if len(out) >= limit:
                    break
        if not out:
            out = [r["rid"] for r in rows if r["workflow"] == wf][:min(30, limit)]
        return out

    defs = {
        "WF01": {
            "title": "UPD 固件包容器与 ECDSA-P256 / AES-5 信任链",
            "summary": "S5m2_V37.bin (MC8223, 0x0374) 外层 512 B 头 + panasonic/ECDSA P-256 锚 + 58 组件 TOC + 5 轮 AES-128-CBC + program 8 子镜像",
            "lanes": ["HOST", "STORAGE", "RTOS", "EL3"],
            "nodes": [
                ("wf01-01", "HOST", 1, "UPD 外层头 0x000", "MC8223 · 0x0374 · CRC32", "0x000..0x200", "data", pick("WF01", "UPD 容器头部")),
                ("wf01-02", "HOST", 2, "信任锚 0x200", "panasonic + ECDSA P-256", "0x200..0x2EC", "proto", pick("WF01", "签名", "公钥", "信任锚")),
                ("wf01-03", "STORAGE", 3, "58 组件 TOC", "58×92 B (48同X/10异)", "0x2EC..0x17C3", "data", pick("WF01", "TOC", "58 组件")),
                ("wf01-04", "RTOS", 4, "AES-5 解密层", "43 加密 / 11 明文 / 4 空", "flags=3", "fw", pick("WF01", "AES-5", "01_loader1", "18_eep_fix")),
                ("wf01-05", "EL3", 5, "program 8 子镜像", "rtos/uboot/kernel/dtb/rfs1-2", "0x000..0x2CC0000", "fw", pick("WF01", "program")),
                ("wf01-06", "RTOS", 6, "compress_pr LZ4", "14.09 MiB -> 34.36 MiB", "0x1_1CA36000", "fw", pick("WF01", "compress_pr")),
            ],
            "edges": [("wf01-01", "wf01-02", "CRC32"), ("wf01-02", "wf01-03", "验签"), ("wf01-03", "wf01-04", "SHA-256"), ("wf01-04", "wf01-05", "解包"), ("wf01-04", "wf01-06", "LZ4 解压")],
        },
        "WF02": {
            "title": "上电、BootROM、loader1-optA 与双 OS 分流启动",
            "summary": "SC2006B 上电 -> Mask BootROM -> 01_loader1 (optA 87 insn 防砖桩) -> CPU0–2 进 T-Kernel RTOS / CPU3 进 U-Boot -> Linux 4.19.124 + DTB",
            "lanes": ["HW", "BOOTROM", "EL3", "RTOS", "LINUX"],
            "nodes": [
                ("wf02-01", "HW", 1, "PMIC 上电与时钟", "SC2006B 4×A53", "", "hw", pick("WF02", "PMIC", "SC2006B", "cpus")),
                ("wf02-02", "BOOTROM", 2, "Mask BootROM", "0x0000..0x1566C", "0x00000000", "fw", pick("WF02", "BootROM")),
                ("wf02-03", "EL3", 3, "01_loader1 / optA", "0x08200000 -> 0x08216000", "0x08200000", "fw", pick("WF02", "loader1", "optA", "0x0D15")),
                ("wf02-04", "RTOS", 4, "CPU0–2 进 RTOS", "T-Kernel 1.00.01", "0x4_0F926000", "cpu", pick("WF02", "RTOS", "rtos")),
                ("wf02-05", "LINUX", 5, "CPU3 U-Boot 2019.07", "unzip kernel 0x403700000", "0x4_00180000", "fw", pick("WF02", "uboot", "bootcmd")),
                ("wf02-06", "LINUX", 6, "Linux 4.19.124", "Image 13.83 MB + DTB", "0xffffff8008080000", "cpu", pick("WF02", "kernel", "DTB", "chosen")),
            ],
            "edges": [("wf02-01", "wf02-02", "RESET"), ("wf02-02", "wf02-03", "SPL"), ("wf02-03", "wf02-04", "CPU0-2"), ("wf02-03", "wf02-05", "CPU3"), ("wf02-05", "wf02-06", "booti")],
        },
        "WF03": {
            "title": "36-bit 物理内存、IPCU 共享区与 S5M2 V3.7 可用空间账本",
            "summary": "NS 2 GiB DRAM 窗口 + IPCU 4 共享区 + 135 个严格全零 Cortex-A53 843419 4 KiB 代码洞 + 3 块 RW 调试洞 + rfs2 扩容上限",
            "lanes": ["HW", "RTOS", "LINUX", "STORAGE"],
            "nodes": [
                ("wf03-01", "HW", 1, "36-bit DRAM 窗口", "NS 0x4_0..0x4_7FFFFFFF", "0x4_00000000", "hw", pick("WF03", "DRAM", "memory")),
                ("wf03-02", "RTOS", 2, "RTOS/App 地址换算", "06: +1_1CA36000 / 05: +1_0F926000", "0x1_1CA36000", "data", pick("WF03", "页表", "IPCU")),
                ("wf03-03", "RTOS", 3, "4 KiB 跳板洞账本", "135 严格全零洞 (~536 KiB)", "06+0x00..0x10D", "fw", pick("WF03", "跳板洞", "代码洞")),
                ("wf03-04", "RTOS", 4, "RW 调试字符串洞", "384 KiB (A2/loader 已占部分)", "06+0x21A7550", "data", pick("WF03", "连续可写数据区")),
                ("wf03-05", "LINUX", 5, "DTB reserved-memory", "slram0 4M / slram1 32.375M", "0x4_012A0000", "data", pick("WF03", "reserved", "slram")),
                ("wf03-06", "STORAGE", 6, "假空洞红线与尾区", "05尾 15.57M FF / 27尾禁区", "05+0x1D2EC00", "data", pick("WF03", "假空洞", "尾部空白")),
            ],
            "edges": [("wf03-01", "wf03-02", "MMU"), ("wf03-02", "wf03-03", ".text 洞"), ("wf03-02", "wf03-04", "RW 洞"), ("wf03-01", "wf03-05", "Linux 保留"), ("wf03-05", "wf03-06", "扩容边界")],
        },
        "WF04": {
            "title": "时钟、复位、电源、GIC 中断与 SoC 外设总线",
            "summary": "基于 S5M2 V3.7 原生 DTB 外设节点与 SC2006B 硬件 MMIO，覆盖时钟、复位、GIC、GPIO、I2C/SPI/UART/DMA",
            "lanes": ["HW", "RTOS", "LINUX"],
            "nodes": [
                ("wf04-01", "HW", 1, "时钟与复位域", "SC2006B CCU / 门控域", "", "hw", pick("WF04", "clk", "clock", "reset")),
                ("wf04-02", "HW", 2, "GIC 中断控制器", "interrupt-controller", "", "hw", pick("WF04", "gic", "interrupt")),
                ("wf04-03", "LINUX", 3, "GPIO / Pinctrl", "pinctrl / gpio", "", "driver", pick("WF04", "gpio", "pinctrl")),
                ("wf04-04", "LINUX", 4, "I2C / SPI / UART", "串行外设控制器", "", "driver", pick("WF04", "i2c", "spi", "uart", "serial")),
                ("wf04-05", "LINUX", 5, "Timer / WDT / DMA", "系统定时器与看门狗", "", "driver", pick("WF04", "timer", "wdt", "dma")),
                ("wf04-06", "RTOS", 6, "硬件 MMIO 寄存器", "SC2006B 底层寄存器", "", "hw", pick("WF04", "sc2006b_hw", "0x")),
            ],
            "edges": [("wf04-01", "wf04-02", "IRQ"), ("wf04-01", "wf04-03", "MUX"), ("wf04-02", "wf04-04", "中断分发"), ("wf04-04", "wf04-05", "DMA"), ("wf04-05", "wf04-06", "MMIO")],
        },
        "WF05": {
            "title": "IMX410 传感器、SLVS-EC / CSI 与 Capture Engine (CE)",
            "summary": "IMX410 传感器读出、TG/SDM/ims 模式表、CSI/SLVS-EC 链路与 CE 捕获前端 (0x1600xxxx) 寄存器",
            "lanes": ["HW", "RTOS"],
            "nodes": [
                ("wf05-01", "HW", 1, "SENTOP / PHYCTL", "0x16000000 / 0x16000400", "0x16000000", "hw", pick("WF05", "SENTOP", "PHYCTL")),
                ("wf05-02", "HW", 2, "LVDS[0..3] 接收通道", "0x16000C00..0x16001380", "0x16000C00", "hw", pick("WF05", "LVDS")),
                ("wf05-03", "HW", 3, "OBD / OBT / SDC", "0x16004000..0x16007800", "0x16004000", "hw", pick("WF05", "OBD", "OBT", "SDC")),
                ("wf05-04", "HW", 4, "PWCH / PRCH / AFPB", "0x16007000 / 0x1600E800", "0x1600E800", "hw", pick("WF05", "PWCH", "PRCH", "AFPB")),
                ("wf05-05", "RTOS", 5, "IMX410 模式架构", "24 SDM / 184 TG / 181 ims", "0x16000000", "fw", pick("WF05", "IMX410")),
                ("wf05-06", "RTOS", 6, "IO_PRO.SEN 名表", "06u 驱动符号表", "06_compress_pr", "data", pick("WF05", "IO_PRO.SEN")),
            ],
            "edges": [("wf05-01", "wf05-02", "SLVS-EC"), ("wf05-02", "wf05-03", "Bayer"), ("wf05-03", "wf05-04", "AXI DMA"), ("wf05-05", "wf05-01", "下发配置"), ("wf05-06", "wf05-05", "寄存器映射")],
        },
        "WF06": {
            "title": "ISP 硬件管线与 S5M2 CineLike A2 色彩移植链路",
            "summary": "B2B -> B2R -> LTM -> TDNR -> R2Y (3D LUT + MC + GM) -> CNR -> RSZ，以及 S5M2 CineLike A2 (0x1D) 17³ LUT 与 DR 补偿移植",
            "lanes": ["HW", "RTOS"],
            "nodes": [
                ("wf06-01", "HW", 1, "B2B 前级处理", "0x1620xxxx (PGAIN/ELF/LGM)", "0x16200000", "hw", pick("WF06", "0x1620")),
                ("wf06-02", "HW", 2, "LTM / TDNR 降噪", "0x1624xxxx / 0x162Cxxxx", "0x16240000", "hw", pick("WF06", "0x1624", "0x162C", "LTM", "TDNR")),
                ("wf06-03", "HW", 3, "R2Y 色彩转换核", "0x1630xxxx (MC/GM/SLPF)", "0x16300000", "hw", pick("WF06", "0x1630")),
                ("wf06-04", "HW", 4, "真机 ISP 转储", "pipe_1630/1638/1640/1664", "0x16300000", "hw", pick("WF06", "artifacts/periph")),
                ("wf06-05", "RTOS", 5, "A2 17³ 3D LUT", "S1M2E slot 0x26 (58,956 B)", "06+0x21ED360", "data", pick("WF06", "3D LUT", "bfc347ad")),
                ("wf06-06", "RTOS", 6, "A2 色调与 DR 补偿", "4 档曲线 + 8 处 -0x100", "06+0x56BD70", "fw", pick("WF06", "色调曲线", "headroom", "资格钩子")),
            ],
            "edges": [("wf06-01", "wf06-02", "Bayer"), ("wf06-02", "wf06-03", "YUV"), ("wf06-04", "wf06-03", "实测对照"), ("wf06-05", "wf06-03", "加载 LUT"), ("wf06-06", "wf06-05", "style=0x1D")],
        },
        "WF07": {
            "title": "AF / AE / AWB、PDAF 与 L-Mount 镜头通信",
            "summary": "IMX410 PDAF -> AFPB (0x1600E800) -> AF/AE/AWB 环路 -> CSIO8 (0x0DE00000) 镜头通信与 PTP 探测边界",
            "lanes": ["HW", "RTOS", "HOST"],
            "nodes": [
                ("wf07-01", "HW", 1, "PDAF 相位块", "IO_PRO.SEN.AFPB (0x1600E800)", "0x1600E800", "hw", pick("WF07", "AFPB", "PDAF")),
                ("wf07-02", "HW", 2, "CSIO8 镜头串口", "物理端口8 (8B帧+2B尾)", "0x0DE00000", "hw", pick("WF07", "CSIO8", "0x0DE00000")),
                ("wf07-03", "RTOS", 3, "AF/AE/AWB 环路", "对焦与测光收敛", "RTOS", "fw", pick("WF07", "AF/AE", "PDAF")),
                ("wf07-04", "RTOS", 4, "镜头协议与通信", "L-Mount 驱动与状态", "0x0DE00000", "fw", pick("WF07", "CSIO8", "镜头")),
                ("wf07-05", "HOST", 5, "普通 PTP 门控", "仅 19 op（无 0x9401）", "PTP", "proto", pick("WF07", "PTP")),
                ("wf07-06", "HOST", 6, "服务模式 AF 探测", "0x9402 读 AF 框坐标", "0x9402", "proto", pick("WF07", "0x9402", "PTP")),
            ],
            "edges": [("wf07-01", "wf07-03", "相位统计"), ("wf07-03", "wf07-04", "驱动指令"), ("wf07-04", "wf07-02", "串口帧"), ("wf07-05", "wf07-06", "模式切换")],
        },
        "WF08": {
            "title": "拍照管线、HLG 区间修正与 Photo Style 双模式表",
            "summary": "快门触发 -> B2B/ISP/JPEGC -> Photo Style MAIN_TAB (30行)/SHORT_TAB (19行) 重定位 + 8 处 HLG Photo 区间收窄",
            "lanes": ["USER", "RTOS", "HW"],
            "nodes": [
                ("wf08-01", "USER", 1, "MAIN_TAB 30 行", "05+0xC5C78 + 15处 06字面量", "0x1_0F9EBC78", "data", pick("WF08", "MAIN_TAB")),
                ("wf08-02", "USER", 2, "SHORT_TAB 19 行", "05+0xC5E58 + 5处 06字面量", "0x1_0F9EBE58", "data", pick("WF08", "SHORT_TAB")),
                ("wf08-03", "RTOS", 3, "HLG Photo 门控", "8处 0x13..0x1D 收窄为 0x1C", "06+0x56BDF4", "fw", pick("WF08", "HLG")),
                ("wf08-04", "RTOS", 4, "拍照采图流程", "RW2 / JPEG / HLG 写入", "06_compress_pr", "fw", pick("WF08", "拍照 RAW")),
                ("wf08-05", "HW", 5, "RAW / ISP 前端", "Sensor -> B2B -> R2Y", "0x16200000", "hw", pick("WF08", "sc2006b_hw", "RAW")),
                ("wf08-06", "HW", 6, "JPEGC 硬件压缩", "JPEG 编码与 EXIF 落盘", "JPEGC", "hw", pick("WF08", "拍照", "jpeg")),
            ],
            "edges": [("wf08-01", "wf08-03", "风格校验"), ("wf08-02", "wf08-03", "Q菜单"), ("wf08-03", "wf08-04", "允许拍照"), ("wf08-04", "wf08-05", "曝光读出"), ("wf08-05", "wf08-06", "压缩")],
        },
        "WF09": {
            "title": "视频录制、psm 179 格式表与 MP4 Lite 4K60 改造",
            "summary": "psm 179 录制格式表 (0x475200) -> 05_program 01F9 槽位 -> 06u RecMode 0x391 / RCP 0x11BD -> HEVC 50Mbps 59.94p",
            "lanes": ["USER", "RTOS", "HW"],
            "nodes": [
                ("wf09-01", "USER", 1, "psm 179 格式表", "VA 0x475200 (S5M2 露出/门控)", "0x475200", "data", pick("WF09", "psm 格式表", "mp4lite", "mov_")),
                ("wf09-02", "RTOS", 2, "05 质量槽 01F9", "81F8 -> 01F9 (保留 01F8 3.8K30)", "05+0xDACB8", "data", pick("WF09", "01F9", "质量槽")),
                ("wf09-03", "RTOS", 3, "06u 分派与 RecMode", "0x547DD8 -> RecMode 0x391", "06+0x1C8E7D0", "fw", pick("WF09", "RecMode", "0x547DD8")),
                ("wf09-04", "RTOS", 4, "RCP 属性选择器", "12 张属性表 + RCP 0x11BD", "0x1148528", "data", pick("WF09", "selector", "RCP")),
                ("wf09-05", "RTOS", 5, "RCP_MODE 名表", "S5M2 VCL 编码模式字符串", "06_compress_pr", "data", pick("WF09", "RCP_MODE_")),
                ("wf09-06", "HW", 6, "VCL / CE 视频硬件", "0x1664xxxx 状态与编码", "0x16640000", "hw", pick("WF09", "0x1664", "sc2006b_hw")),
            ],
            "edges": [("wf09-01", "wf09-02", "选档 01F9"), ("wf09-02", "wf09-03", "查 RecMode"), ("wf09-03", "wf09-04", "取 RCP"), ("wf09-04", "wf09-05", "模式校验"), ("wf09-05", "wf09-06", "下发硬件")],
        },
        "WF10": {
            "title": "取景、回放 DISP、OSD 双表与原生 OpenVG 矢量图标",
            "summary": "SC2006B DISP0/1/2 (0x1648xxxx) + 07_postboot1 双套 OSD 表修复 + 26_osdover 29 语言 + 27_osddata OpenVG 矢量字形",
            "lanes": ["HW", "RTOS", "LINUX"],
            "nodes": [
                ("wf10-01", "HW", 1, "DISP0/1/2 硬件通路", "0x16480000 / 0x16484000 / 0x16488000", "0x16480000", "hw", pick("WF10", "0x1648", "DISP")),
                ("wf10-02", "RTOS", 2, "取景器状态行双表", "#07:0x54F7C4 & 0x35CB2D (3 B)", "07+0x54F7C4", "data", pick("WF10", "状态行", "0x54F7C4")),
                ("wf10-03", "RTOS", 3, "回放 DISP 信息页", "#07 复合键 0xC9122 (16 B)", "07+0x548944", "data", pick("WF10", "回放", "0x548944")),
                ("wf10-04", "RTOS", 4, "A2 UI 表与 29 语言", "07 7张表 + 26 RID 0x0DAC", "07+0x548A98", "data", pick("WF10", "Photo Style UI", "0x0DAC", "a2;ui")),
                ("wf10-05", "RTOS", 5, "OpenVG 矢量字形", "27 tile 2831 & CNEA2 fmt=11", "27+0x615B58", "data", pick("WF10", "OpenVG", "2831")),
                ("wf10-06", "LINUX", 6, "DTB 显示与实测转储", "disp_16480000_real / blend", "0x16480000", "driver", pick("WF10", "DTB:", "artifacts/periph")),
            ],
            "edges": [("wf10-02", "wf10-01", "合成"), ("wf10-03", "wf10-01", "回放叠加"), ("wf10-04", "wf10-05", "查图元"), ("wf10-05", "wf10-01", "OpenVG"), ("wf10-06", "wf10-01", "面板时序")],
        },
        "WF11": {
            "title": "音频采集、Cirrus-Madera 编解码器与音频路由",
            "summary": "MIC/ADC -> Cirrus-Madera Codec (CRUS_ADR_* 寄存器) -> IPCU 音频缓冲 (0x4_ACF08000) -> 25_music PCM",
            "lanes": ["HW", "RTOS", "STORAGE"],
            "nodes": [
                ("wf11-01", "HW", 1, "CRUS INTERFACE/AIF", "AIF1 Rx/Tx 通道与时钟", "Cirrus-Madera", "hw", pick("WF11", "AIF", "INTERFACE")),
                ("wf11-02", "HW", 2, "CRUS ROUTE / EQ / DRC", "混音路由与动态控制", "Cirrus-Madera", "hw", pick("WF11", "ROUTE", "EQ", "DRC")),
                ("wf11-03", "HW", 3, "CRUS FLL / GPIO / PORT", "锁相环与端口配置", "Cirrus-Madera", "hw", pick("WF11", "FLL", "PORT", "GPIO")),
                ("wf11-04", "RTOS", 4, "S5M2 CRUS 符号表", "06u 内嵌 145 个 CRUS_ADR_*", "06_compress_pr", "driver", pick("WF11", "符号表")),
                ("wf11-05", "RTOS", 5, "IPCU 音频共享缓冲", "PA 0x4_ACF08000 (1.5 MiB)", "0x4_ACF08000", "middleware", pick("WF11", "IPCU")),
                ("wf11-06", "STORAGE", 6, "25_music PCM 提示音", "8-bit unsigned PCM (3.54 MB)", "25_music.bin", "data", pick("WF11", "25_music")),
            ],
            "edges": [("wf11-01", "wf11-02", "路由混音"), ("wf11-03", "wf11-01", "MCLK/FLL"), ("wf11-04", "wf11-01", "寄存器写序列"), ("wf11-01", "wf11-05", "DMA 帧"), ("wf11-06", "wf11-05", "提示音混合")],
        },
        "WF12": {
            "title": "存储系统：NAND、SD UHS-II、Linux dfs 与 RTOS DFS API",
            "summary": "SDHCI / NAND / sdd.ko -> Linux `/usr/pvc/bin/dfs` (477,648 B，无 USB-SSD 后端) -> RTOS DFS API (8.3 路径严格约束)",
            "lanes": ["HW", "LINUX", "USER", "RTOS"],
            "nodes": [
                ("wf12-01", "HW", 1, "SDHCI / NAND 控制器", "mmc0@19830000 / NAND 1980", "0x19830000", "hw", pick("WF12", "DTB:", "0x1983")),
                ("wf12-02", "HW", 2, "实测 SDHCI 寄存器转储", "artifacts/periph/sdhci_19830000", "0x19830000", "hw", pick("WF12", "artifacts/periph")),
                ("wf12-03", "LINUX", 3, "存储驱动 (.ko)", "sdd.ko / nvmd.ko / pvc_dfs_lock", "", "driver", pick("WF12", ".ko")),
                ("wf12-04", "USER", 4, "Linux dfs 扇区服务", "477,648 B (仅 SD1/SD2，无 SSD)", "/usr/pvc/bin/dfs", "app", pick("WF12", "dfs")),
                ("wf12-05", "RTOS", 5, "DFS Mount & Handle", "DFS_GetMountHandle / DFS_Mount", "0x1_1CF346A0", "fw", pick("WF12", "Mount")),
                ("wf12-06", "RTOS", 6, "DFS 8.3 文件读写 API", "Open/Read/Write/Close/GetSize", "0x1_1CF325D0", "fw", pick("WF12", "DFS_Open", "DFS_Read", "DFS_Write")),
            ],
            "edges": [("wf12-01", "wf12-02", "寄存器"), ("wf12-01", "wf12-03", "块设备"), ("wf12-03", "wf12-04", "/dev/sdd*"), ("wf12-04", "wf12-05", "IPCU 挂载"), ("wf12-05", "wf12-06", "句柄操作")],
        },
        "WF13": {
            "title": "USB 3.1 DRD、PTP/Tether、Wi-Fi 与网络服务",
            "summary": "dwc3@19880000 + usbcclogic + usbhoststart/usbvbus_on + usbd/uha/ua/ua_p2 (与 X 逐字节相同) + wlan.ko",
            "lanes": ["HW", "LINUX", "USER"],
            "nodes": [
                ("wf13-01", "HW", 1, "USB31 / DWC3 控制器", "0x19880000 + Type-C 逻辑", "0x19880000", "hw", pick("WF13", "usb31", "dwc3", "DWC3")),
                ("wf13-02", "HW", 2, "实测 USB3 寄存器转储", "artifacts/periph/usb3_19880000", "0x19880000", "hw", pick("WF13", "artifacts/periph")),
                ("wf13-03", "LINUX", 3, "USB Host / VBUS 脚本", "usbhoststart / usbvbus_on GPIO", "/etc/init.d", "driver", pick("WF13", "init.d", "usbhost")),
                ("wf13-04", "LINUX", 4, "USB / Wi-Fi 驱动 (.ko)", "usb_mem.ko / wlan.ko", "", "driver", pick("WF13", ".ko")),
                ("wf13-05", "USER", 5, "usbd / uha 守护进程", "与 S5M2X 逐字节相同", "/usr/pvc/bin", "app", pick("WF13", "usbd", "uha")),
                ("wf13-06", "USER", 6, "ua / ua_p2 / ptpip", "USB/PTP 应用服务", "/usr/pvc/bin", "app", pick("WF13", "ua", "ptpip")),
            ],
            "edges": [("wf13-01", "wf13-02", "MMIO"), ("wf13-01", "wf13-03", "VBUS/Host"), ("wf13-03", "wf13-04", "insmod"), ("wf13-04", "wf13-05", "USB 事件"), ("wf13-05", "wf13-06", "协议分发")],
        },
        "WF14": {
            "title": "RTOS T-Kernel 1.00.01 内核、postboot1–5 与 IPCU",
            "summary": "program#0 rtos.bin (SMP T-Kernel) + postboot1–5 LOAD 容器 + IPCU/ICSM 核间通信 + 运行时内存转储",
            "lanes": ["RTOS", "LINUX", "HW"],
            "nodes": [
                ("wf14-01", "RTOS", 1, "T-Kernel 1.00.01 调度", "CPU0–2 SMP 多核内核", "0x1_0F926200", "cpu", pick("WF14", "T-Kernel")),
                ("wf14-02", "RTOS", 2, "postboot1–5 容器", "LOAD 段装载 07 VA=file+1_1EDB6000", "0x1_1EDB6000", "fw", pick("WF14", "postboot")),
                ("wf14-03", "RTOS", 3, "RTOS 运行时内存转储", "IPU / postboot1 / 语言字节", "0x1_1EE00000", "data", pick("WF14", "转储", "语言")),
                ("wf14-04", "LINUX", 4, "核间通信驱动 (.ko)", "iefwcpuiccdrv / iefwcpuicsmdrv", "", "driver", pick("WF14", "icc", "icsm")),
                ("wf14-05", "HW", 5, "DSP/CNN/SNRtos 转储", "artifacts/periph 1d00/0c85", "0x1D000000", "hw", pick("WF14", "artifacts/periph")),
                ("wf14-06", "HW", 6, "NoC 与 MCE 窗口", "0x140xxxxx / 0x16640000", "0x14023080", "hw", pick("WF14", "sc2006b_hw", "0x14")),
            ],
            "edges": [("wf14-01", "wf14-02", "加载后续块"), ("wf14-02", "wf14-03", "映射 DRAM"), ("wf14-01", "wf14-04", "IPCU 通信"), ("wf14-04", "wf14-05", "协同 DSP"), ("wf14-05", "wf14-06", "NoC 总线")],
        },
        "WF15": {
            "title": "Linux 用户态：RootFS 双分区、finit、psm 与 PVC 生态",
            "summary": "rfs1 (776 文件) + rfs2 (462 文件) + /etc/init.d 启动序列 + psm (692,064 B) + MC8223_allmenu.xml + PVC 共享库",
            "lanes": ["STORAGE", "LINUX", "USER"],
            "nodes": [
                ("wf15-01", "STORAGE", 1, "rfs1 & rfs2 镜像", "slram0 3.38M / slram1 18.18M", "0x4_012A0000", "data", pick("WF15", "rootfs_slram", "RootFS")),
                ("wf15-02", "LINUX", 2, "init.d 启动序列", "finit / mediastart / rcS", "/etc/init.d", "app", pick("WF15", "init", "finit")),
                ("wf15-03", "LINUX", 3, "内核模块 (.ko)", "rfs1 16 个 / rfs2 63 个", "", "driver", pick("WF15", ".ko")),
                ("wf15-04", "USER", 4, "PVC 共享库 (.so)", "libpvc.so / libnetutil.so", "/usr/pvc/lib", "middleware", pick("WF15", "lib")),
                ("wf15-05", "USER", 5, "PVC 核心后台进程", "/usr/pvc/bin/* 生态", "/usr/pvc/bin", "app", pick("WF15", "pvc/bin")),
                ("wf15-06", "USER", 6, "S5M2 菜单 XML", "19 menu / 1140 item / 11 lang", "MC8223_allmenu.xml", "data", pick("WF15", "XML", "menuxml")),
            ],
            "edges": [("wf15-01", "wf15-02", "挂载"), ("wf15-02", "wf15-03", "insmod"), ("wf15-02", "wf15-04", "ld.so"), ("wf15-04", "wf15-05", "动态链接"), ("wf15-05", "wf15-06", "psm 加载")],
        },
        "WF16": {
            "title": "固件升级验签、eep_fix 跳签、启动链保护与两文件 SD 救砖",
            "summary": "UPD 更新器 (06+0x7B88B4) -> eep_fix+0x1821A policy=1 -> boot_guard R1–R5 -> nand_boot_guard -> 两文件 /SD.DAT + .BIN 全盘救砖",
            "lanes": ["HOST", "EL3", "RTOS", "STORAGE"],
            "nodes": [
                ("wf16-01", "HOST", 1, "真机打包硬规范", "ver>=0x0380 · C0不变 · optA", "build_package.py", "proto", pick("WF16", "硬规范")),
                ("wf16-02", "HOST", 2, "boot_guard R1–R5", "冻结目录与 program 引导头", "tools/boot_guard.py", "proto", pick("WF16", "boot_guard")),
                ("wf16-03", "RTOS", 3, "更新器 ECDSA 验签", "06+0x7B88B4 b.eq / 公钥", "06+0x7B88B4", "fw", pick("WF16", "验签", "0x7B88B4")),
                ("wf16-04", "RTOS", 4, "eep_fix 策略跳签", "+0x1821A=1 (DRAM 0x4_0F88_801A)", "0x4_0F88_801A", "data", pick("WF16", "18_eep_fix", "策略位")),
                ("wf16-05", "STORAGE", 5, "NAND 写入与复核", "nand_boot_guard 4-copy", "nand_boot_guard.py", "fw", pick("WF16", "nand_boot_guard", "0x19800000")),
                ("wf16-06", "EL3", 6, "两文件 SD 救砖卡", "/SD.DAT (129,024 B) + .BIN", "0x08216000", "fw", pick("WF16", "SD.DAT", "救砖")),
            ],
            "edges": [("wf16-01", "wf16-02", "预检"), ("wf16-02", "wf16-03", "写卡升级"), ("wf16-04", "wf16-03", "policy=1"), ("wf16-03", "wf16-05", "写 NAND"), ("wf16-05", "wf16-06", "掉程序救砖")],
        },
        "WF17": {
            "title": "USB 服务模式调试、双基线跳签、CDC-ACM 与 QEMU 仿真验证",
            "summary": "04DA:2370 服务模式协议 (0x48/0x5C/0x75/0x76/0x9C) + s5m2_sig_unlock.py 双基线预检 + ACM 调试 + QEMU 4 核验证门",
            "lanes": ["HOST", "RTOS", "LINUX"],
            "nodes": [
                ("wf17-01", "HOST", 1, "USB 端口识别", "04DA:2370 服务 / 2382 普通", "VID:PID", "proto", pick("WF17", "枚举", "2370")),
                ("wf17-02", "HOST", 2, "双基线安全跳签", "s5m2_sig_unlock.py (0x76)", "0x4_0F88_801A", "proto", pick("WF17", "跳签工具", "0x76")),
                ("wf17-03", "RTOS", 3, "服务模式读禁区", "避开 0x16480000 / 0x19800000", "0x16480000", "hw", pick("WF17", "禁区")),
                ("wf17-04", "LINUX", 4, "USB CDC-ACM 调试", "patch_rfs1_acm_debug.py", "CDC-ACM", "driver", pick("WF17", "ACM")),
                ("wf17-05", "HOST", 5, "QEMU 4 核仿真平台", "S5M2_LOADER1_BOARD=1", "s5m2-emulator", "app", pick("WF17", "QEMU")),
                ("wf17-06", "HOST", 6, "四道验证门闭环", "冷启动+安装器+守护+截图", "verify_qemu.py", "proto", pick("WF17", "QEMU")),
            ],
            "edges": [("wf17-01", "wf17-02", "预检通过"), ("wf17-02", "wf17-03", "安全读边界"), ("wf17-04", "wf17-05", "调试对照"), ("wf17-05", "wf17-06", "全回归")],
        },
        "WF18": {
            "title": "S5M2 融合改造与 L1 / L2 / L3 SD 卡插件化闭环",
            "summary": "纯 L1 底座 (sd_loader @06+0x174040) -> L2 Core (S5M2DK.LMD @Slot4) + A/B KV -> L3 热加载 LITE60.LMD (@Slot5) + CINEA2.LMD (@Slot9)",
            "lanes": ["STORAGE", "RTOS", "USER", "HOST"],
            "nodes": [
                ("wf18-01", "RTOS", 1, "L1 底座 sd_loader", "06+0x41E2A4 -> 06+0x174040", "0x1_1CBAA040", "fw", pick("WF18", "sd_loader", "挂载钩子")),
                ("wf18-02", "STORAGE", 2, "SD 卡插件目录", "LIST.TXT + S5M2DK + MODS/*.LMD", "\\LUMIX\\AUTO.LMD", "data", pick("WF18", "AUTO.LMD", "Playback")),
                ("wf18-03", "RTOS", 3, "L2 Core: S5M2DK", "Slot 4 (256K) + 512 回滚 + 防火墙", "0x1_02A00000", "fw", pick("WF18", "S5M2DK", "Core")),
                ("wf18-04", "STORAGE", 4, "A/B 双槽 KV 持久", "UD_A.BIN / UD_B.BIN + CORE.LOG", "0x1_02A40000", "data", pick("WF18", "KV", "UD_A")),
                ("wf18-05", "RTOS", 5, "L3: LITE60.LMD", "Slot 5 (5,940 B) 4K60 全插件", "0x1_02A60000", "app", pick("WF18", "LITE60")),
                ("wf18-06", "RTOS", 6, "L3: CINEA2.LMD", "Slot 9 (71,644 B) A2 全插件", "0x1_02AE0000", "app", pick("WF18", "CINEA2")),
                ("wf18-07", "HOST", 7, "静态融合 & QEMU 验收", "compose_mods + 5 组冷启动闭环", "mods/build.py", "proto", pick("WF18", "融合构建")),
            ],
            "edges": [("wf18-01", "wf18-02", "DFS Mount"), ("wf18-02", "wf18-03", "加载 L2"), ("wf18-03", "wf18-04", "KV 乒乓"), ("wf18-03", "wf18-05", "加载 Slot5"), ("wf18-03", "wf18-06", "加载 Slot9"), ("wf18-05", "wf18-07", "验收"), ("wf18-06", "wf18-07", "验收")],
        },
    }

    graphs = {}
    for wf, spec in defs.items():
        nodes = []
        for idx, (nid, lane, seq, label, sub, addr, kind, rids) in enumerate(spec["nodes"]):
            nodes.append({
                "id": nid,
                "lane": lane,
                "seq": seq,
                "label": label,
                "sub": sub,
                "addr": addr,
                "kind": kind,
                "rows": rids,
            })
        edges = [{"from": a, "to": b, "label": lbl} for a, b, lbl in spec["edges"]]
        graphs[wf] = {
            "workflow": wf,
            "title": spec["title"],
            "summary": spec["summary"],
            "lanes": spec["lanes"],
            "nodes": nodes,
            "edges": edges,
        }
    return graphs


# ---------------------------------------------------------------------------
# 9. HTML Renderer
# ---------------------------------------------------------------------------

HTML_HEAD = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LUMIX DC-S5M2 V3.7 — 全工作流字节级 / 寄存器级图谱</title>
<style>
:root{--bg:#070b14;--panel:#0e1526;--panel2:#131d33;--line:#22304d;--txt:#e6edf7;
--dim:#93a4c3;--acc:#38bdf8;--green:#34d399;--amber:#fbbf24;--red:#f87171;--purple:#a78bfa;}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);
font:14px/1.55 "Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif}
a{color:var(--acc)}header{padding:18px 26px 12px;border-bottom:1px solid var(--line);
background:linear-gradient(180deg,#0b1424,#070b14)}
h1{margin:0;font-size:21px;letter-spacing:.3px}h1 span{color:var(--acc)}
.sub{color:var(--dim);font-size:12px;margin-top:4px}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.chip{background:var(--panel2);border:1px solid var(--line);border-radius:20px;
padding:3px 11px;font-size:12px;color:var(--dim)}.chip b{color:var(--txt)}
.layout{display:grid;grid-template-columns:255px 1fr;height:calc(100vh - 118px)}
nav{border-right:1px solid var(--line);overflow:auto;padding:10px 8px;background:#090f1c}
nav .item{padding:8px 10px;border-radius:8px;cursor:pointer;color:var(--dim);
display:flex;justify-content:space-between;gap:6px;font-size:13px;margin-bottom:2px}
nav .item:hover{background:var(--panel2);color:var(--txt)}
nav .item.on{background:#12304a;color:#fff;border-left:3px solid var(--acc)}
nav .item small{color:#64748b}nav .grp{font-size:11px;color:#54657f;margin:12px 10px 4px;letter-spacing:1px}
main{overflow:auto;padding:16px 20px 60px}
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
input,select{background:var(--panel2);border:1px solid var(--line);color:var(--txt);
border-radius:8px;padding:7px 10px;font-size:13px;outline:none}
input:focus{border-color:var(--acc)}button{background:var(--panel2);border:1px solid var(--line);
color:var(--txt);border-radius:8px;padding:7px 12px;cursor:pointer;font-size:13px}
button:hover{border-color:var(--acc)}button.on{background:#12304a;border-color:var(--acc);color:#fff}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.card h2{margin:0 0 4px;font-size:16px}.card .sum{color:var(--dim);font-size:12px;margin-bottom:8px}
.graphwrap{overflow:auto;border:1px dashed #1d2a44;border-radius:10px;background:#080d18}
svg text{font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
.node{cursor:pointer}.node rect{transition:.15s}.node:hover rect{stroke:#fff;stroke-width:2}
.node.sel rect{stroke:var(--acc);stroke-width:2.5}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--dim);margin:8px 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
table{border-collapse:collapse;width:100%;font-size:12px}
th,td{border-bottom:1px solid #1a2740;padding:6px 8px;vertical-align:top;text-align:left}
th{position:sticky;top:0;background:#101a2e;color:#b9c8e2;z-index:2;white-space:nowrap}
tr:hover td{background:#0f1a2e}td.mono,.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11.5px;color:#9fd0ff}
td.mean{min-width:280px}td.ev{color:#8296b5;font-size:11px;min-width:210px}
.conf{font-weight:700}.c1{color:var(--green)}.c2{color:var(--amber)}.c3{color:var(--red)}
.pager{display:flex;gap:8px;align-items:center;margin:10px 0;color:var(--dim);font-size:12px}
.hidden{display:none!important}.pill{font-size:11px;border:1px solid var(--line);border-radius:10px;padding:1px 7px;color:var(--dim);display:inline-block}
.pill.s5{border-color:#1e5245;color:var(--green)}.pill.hw{border-color:#26466d;color:var(--acc)}
pre.hex{background:#050a12;border:1px solid #1b2942;border-radius:8px;padding:12px;overflow:auto;
font:11.5px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:#9fb6d8}
.gridcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(265px,1fr));gap:10px}
.wcard{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:12px;cursor:pointer}
.wcard:hover{border-color:var(--acc)}.wcard b{font-size:13px}.wcard p{color:var(--dim);font-size:12px;margin:6px 0 0}
.kpi{display:flex;gap:18px;flex-wrap:wrap}.kpi div{font-size:12px;color:var(--dim)}
.kpi strong{display:block;font-size:20px;color:var(--txt)}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:14px}
footer{color:#51627d;font-size:11px;padding:18px 0 0}
</style></head><body>"""

HTML_TAIL = r"""</script><script>
const DATA = window.__ATLAS__;
const WF = DATA.workflows, ROWS = DATA.rows, GRAPHS = DATA.graphs;
let cur = "OVERVIEW", page = 0, PER = 100, filt = {q:"", wf:"", lane:"", src:"", conf:""};

function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));}
function confCls(c){return c==="◆"?"c1":c==="◇"?"c2":"c3";}
function kindColor(k){return ({hw:"#f59e0b",cpu:"#60a5fa",fw:"#34d399",data:"#a78bfa",proto:"#f472b6",human:"#94a3b8",driver:"#38bdf8",app:"#2dd4bf",middleware:"#c084fc"})[k]||"#38bdf8";}

function initNav(){
  const nav=document.getElementById("nav");
  let h='<div class="grp">总览</div>';
  h+=`<div class="item ${cur==="OVERVIEW"?"on":""}" onclick="go('OVERVIEW')"><span>全部工作流</span><small>${ROWS.length}</small></div>`;
  h+=`<div class="item ${cur==="TABLE"?"on":""}" onclick="go('TABLE')"><span>总表检索</span><small>${ROWS.length}</small></div>`;
  h+=`<div class="item ${cur==="STRUCT"?"on":""}" onclick="go('STRUCT')"><span>UPD 与 program 结构</span><small>hex</small></div>`;
  h+='<div class="grp">工作流 (18)</div>';
  for(const [id,name] of Object.entries(WF)){
    const rc=ROWS.filter(r=>r.workflow===id).length;
    h+=`<div class="item ${cur===id?"on":""}" onclick="go('${id}')"><span>${id.slice(2)} ${esc(name)}</span><small>${rc}</small></div>`;
  }
  nav.innerHTML=h;
}

function go(id){cur=id;page=0;initNav();render();
  try{history.replaceState(null,"","#"+id);}catch(e){}}

function jumpWfTable(wf){
  filt={q:"", wf:wf, lane:"", src:"", conf:""};
  go("TABLE");
}

function render(){
  const m=document.getElementById("main");
  if(cur==="OVERVIEW") return renderOverview(m);
  if(cur==="TABLE") return renderTable(m);
  if(cur==="STRUCT") return renderStruct(m);
  return renderWorkflow(m,cur);
}

function renderOverview(m){
  const st=DATA.stats;
  let h=`<div class="card"><h2>LUMIX DC-S5M2 V3.7 全工作流图谱</h2>
  <div class="sum">${st.rows} 条字节/寄存器级事实（其中 S5M2 原生实测 ${st.sources.s5m2||0} 条 · SC2006B 同板硬件 ${st.sources.sc2006b_hw||0} 条）· ${st.workflows}/18 条工作流 · ${st.registers} 个寄存器/地址 · ${st.components} 个组件</div>
  <div class="kpi"><div><strong>${st.rows}</strong>总行数</div><div><strong>${st.sources.s5m2||0}</strong>S5M2 原生</div>
  <div><strong>${st.sources.sc2006b_hw||0}</strong>SC2006B 硬件</div><div><strong>${st.conf["◆"]||0}</strong>◆ 直证</div>
  <div><strong>${st.conf["◇"]||0}</strong>◇ 强推断</div><div><strong>${st.conf["○"]||0}</strong>○ 未验证</div></div></div>`;

  h+=`<div class="twocol">
  <div class="card"><h2>S5M2 V3.7 地址换算速查</h2>
  <table><thead><tr><th>空间/组件</th><th>基址 / 公式</th><th>长度 / 备注</th></tr></thead><tbody>
  <tr><td><b>S5m2_V37.bin</b></td><td class="mono">payload = file_offset + 0x200</td><td>179,207,168 B · MC8223 · 0x0374 · CRC32 0xCF3ED44A</td></tr>
  <tr><td><b>01_loader1.bin (EL3)</b></td><td class="mono">VA = PA = file + 0x081FF800</td><td>131,072 B · 入口 PA 0x08200000 · optA @ 0x08216000</td></tr>
  <tr><td><b>program#0 rtos</b></td><td class="mono">VA = file + 0x1_0F926000</td><td>1,724,928 B · PA = VA + 0x3_00000000</td></tr>
  <tr><td><b>06_compress_pr_raw</b></td><td class="mono">VA = file + 0x1_1CA36000</td><td>36,029,824 B (0x225C580) · 135 个 4 KiB 零洞</td></tr>
  <tr><td><b>07_postboot1_r</b></td><td class="mono">VA = file + 0x1_1EDB6000</td><td>6,553,600 B · PA = VA + 0x3_00000000</td></tr>
  <tr><td><b>Linux Kernel</b></td><td class="mono">_text = 0xffffff8008080000</td><td>gzip 5.62 MB -> 13,834,248 B · PA 0x4_03700000</td></tr>
  <tr><td><b>L1/L2/L3 插件区</b></td><td class="mono">0x1_02A00000..0x1_02BE0000</td><td>Slot4 S5M2DK · Slot5 LITE60 · Slot9 CINEA2</td></tr>
  </tbody></table></div>

  <div class="card"><h2>S5M2 V3.7 vs S5M2X V2.7 实测边界</h2>
  <table><thead><tr><th>维度</th><th>实测结论</th></tr></thead><tbody>
  <tr><td><b>同硬件板</b></td><td>DTB 1,229 行仅差 4 行型号串；48/58 UPD 分区与 X 逐字节相同；loader1 / uboot / kernel / image7 一致</td></tr>
  <tr><td><b>10 个差异分区</b></td><td class="mono">program, compress_pr, 6×postboot, eep_fix, osdover</td></tr>
  <tr><td><b>USB-SSD 差异</b></td><td>S5M2 <span class="mono">dfs</span> (477,648 B) 无 SDM_USBSSD_* / /dev/sda 后端；与 <span class="mono">usbd/uha/ua</span> 一致</td></tr>
  <tr><td><b>签名隔离</b></td><td>ECDSA 公钥按机型隔离，严禁把 X 包改头跨刷 S5M2</td></tr>
  <tr><td><b>S5M2 独占改造</b></td><td>CineLike A2 (17³ LUT) + MP4 Lite 4K60 + optA + 两文件 /SD.DAT 救砖 + L1-L3 插件闭环</td></tr>
  </tbody></table></div></div>`;

  h+='<div class="gridcards">';
  for(const [id,name] of Object.entries(WF)){
    const g=GRAPHS[id]||{}, n=(g.nodes||[]).length, rc=ROWS.filter(r=>r.workflow===id).length;
    const s5c=ROWS.filter(r=>r.workflow===id && r.source==="s5m2").length;
    h+=`<div class="wcard" onclick="go('${id}')"><b>${id} · ${esc(name)}</b>
    <p>${esc(g.summary||"（暂无摘要）")}</p>
    <p><span class="pill">${n} 节点</span> <span class="pill">${rc} 行</span> <span class="pill s5">S5M2原生 ${s5c}</span></p></div>`;
  }
  h+='</div><footer>点击任一卡片进入泳道图；点击节点查看字节/寄存器明细。全部数据嵌入本文件，离线可用。</footer>';
  m.innerHTML=h;
}

function nodeById(g,id){return (g.nodes||[]).find(n=>n.id===id);}

function renderWorkflow(m,wf){
  const g=GRAPHS[wf];
  if(!g){m.innerHTML='<div class="card">该工作流暂无图数据。</div>';return;}
  const lanes=g.lanes&&g.lanes.length?g.lanes:DATA.laneOrder;
  const nodes=g.nodes||[], edges=g.edges||[];
  const COLS=8, NW=154, NH=58, GX=180, GY=80, PADX=34, PADY=30, BANDGAP=30;
  const bands=Math.max(1,Math.ceil(nodes.length/COLS));
  const idx={}; nodes.forEach((n,i)=>idx[n.id]=i);
  const bandLanes=[], bandTop=[];
  let yy=PADY;
  for(let b=0;b<bands;b++){
    const chunk=nodes.slice(b*COLS,(b+1)*COLS);
    let used=lanes.filter(l=>chunk.some(n=>n.lane===l));
    if(!used.length) used=["HW"];
    bandLanes.push(used); bandTop.push(yy);
    yy += used.length*GY + BANDGAP;
  }
  const width=Math.max(920, PADX*2+Math.min(COLS,nodes.length)*GX), height=yy+BANDGAP;
  const pos={};
  nodes.forEach((n,i)=>{
    const band=Math.floor(i/COLS), col=i%COLS;
    const li=Math.max(0,bandLanes[band].indexOf(n.lane));
    pos[n.id]={x:PADX+col*GX,y:bandTop[band]+li*GY};
  });
  let svg=`<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`;
  svg+='<defs><marker id="ar" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#48658f"/></marker></defs>';
  for(let band=0;band<bands;band++){
    bandLanes[band].forEach((ln,i)=>{
      const y=bandTop[band]+i*GY;
      svg+=`<rect x="0" y="${y-12}" width="${width}" height="${GY-4}" fill="${i%2?"#0a1120":"#0b1424"}"/>`;
      svg+=`<text x="10" y="${y+4}" fill="#607da3" font-size="11">${esc(ln)}</text>`;
    });
  }
  edges.forEach(e=>{
    const a=pos[e.from],b=pos[e.to]; if(!a||!b) return;
    const x1=a.x+NW/2, y1=a.y+NH/2, x2=b.x+NW/2, y2=b.y+NH/2;
    const dx=Math.max(30,Math.abs(x2-x1)*0.45);
    const d=`M ${a.x+NW} ${y1} C ${a.x+NW+dx} ${y1}, ${b.x-dx} ${y2}, ${b.x} ${y2}`;
    svg+=`<path d="${d}" fill="none" stroke="#36517a" stroke-width="1.6" marker-end="url(#ar)"/>`;
    if(e.label){
      const lx=(a.x+NW+b.x)/2, ly=(y1+y2)/2-5;
      svg+=`<text x="${lx}" y="${ly}" text-anchor="middle" fill="#7c98be" font-size="10">${esc(e.label)}</text>`;
    }
  });
  nodes.forEach(n=>{
    const p=pos[n.id], col=kindColor(n.kind);
    svg+=`<g class="node" id="n-${esc(n.id)}" onclick="pickNode('${wf}','${esc(n.id)}')">`;
    svg+=`<rect x="${p.x}" y="${p.y}" width="${NW}" height="${NH}" rx="8" fill="#101a2f" stroke="${col}" stroke-width="1.5"/>`;
    svg+=`<rect x="${p.x}" y="${p.y}" width="5" height="${NH}" rx="2" fill="${col}"/>`;
    svg+=`<text x="${p.x+12}" y="${p.y+19}" fill="#eef4ff" font-size="12" font-weight="600">${esc((n.label||"").slice(0,18))}</text>`;
    svg+=`<text x="${p.x+12}" y="${p.y+35}" fill="#8da2c3" font-size="10.5">${esc((n.sub||"").slice(0,22))}</text>`;
    svg+=`<text x="${p.x+12}" y="${p.y+50}" fill="#5ea8df" font-size="10" font-family="monospace">${esc((n.addr||"").slice(0,22))}</text>`;
    svg+=`</g>`;
  });
  svg+='</svg>';
  const wfRows=ROWS.filter(r=>r.workflow===wf).length;
  m.innerHTML=`<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <div><h2>${wf} · ${esc(g.title)}</h2><div class="sum">${esc(g.summary||"")}</div></div>
    <button onclick="jumpWfTable('${wf}')">在总表中查看本工作流全部 ${wfRows} 行</button></div>
    <div class="legend"><span><i style="background:#f59e0b"></i>硬件</span><span><i style="background:#60a5fa"></i>CPU/核</span>
    <span><i style="background:#34d399"></i>固件</span><span><i style="background:#a78bfa"></i>数据/表</span>
    <span><i style="background:#f472b6"></i>协议</span><span><i style="background:#2dd4bf"></i>用户态/应用</span></div>
    <div class="graphwrap">${svg}</div></div>
    <div id="detail"></div>`;
  const first=nodes[0];
  if(first) pickNode(wf,first.id);
}

function pickNode(wf,nid){
  document.querySelectorAll(".node").forEach(el=>el.classList.remove("sel"));
  const el=document.getElementById("n-"+nid); if(el) el.classList.add("sel");
  const g=GRAPHS[wf], n=nodeById(g,nid); if(!n) return;
  const ids=new Set(n.rows||[]);
  const rs=ROWS.filter(r=>ids.has(r.rid));
  const d=document.getElementById("detail");
  let h=`<div class="card"><h2>节点：${esc(n.label||nid)}</h2><div class="sum">${esc(n.sub||"")} ${n.addr?"· <span class='mono'>"+esc(n.addr)+"</span>":""} · ${rs.length} 条明细</div>`;
  if(!rs.length){h+='<p class="sum">该节点尚未关联行。</p>';}
  else{h+=rowTable(rs,false);}
  h+='</div>';d.innerHTML=h;
}

function srcBadge(s){
  return s==="sc2006b_hw"?'<span class="pill hw">SC2006B硬件</span>':'<span class="pill s5">S5M2原生</span>';
}

function rowTable(rs,withPager){
  let h='<div style="overflow:auto;max-height:60vh"><table><thead><tr>'+
    ["rid","来源","stage","lane","component","file_offset","va/pa","register","bits","value","meaning","evidence","conf"]
    .map(c=>`<th>${c}</th>`).join("")+'</tr></thead><tbody>';
  for(const r of rs){
    h+=`<tr><td class="mono">${esc(r.rid)}</td><td>${srcBadge(r.source)}</td><td>${esc(r.stage)}</td><td>${esc(r.lane)}</td>
    <td>${esc(r.component)}</td><td class="mono">${esc(r.file_offset)}</td>
    <td class="mono">${esc(r.va)}${r.va&&r.pa?"<br>":""}${esc(r.pa)}</td>
    <td class="mono">${esc(r.register)}</td><td class="mono">${esc(r.bits)}</td>
    <td class="mono">${esc(r.value)}</td><td class="mean">${esc(r.meaning)}</td>
    <td class="ev">${esc(r.evidence)}</td><td class="conf ${confCls(r.confidence)}">${esc(r.confidence)}</td></tr>`;
  }
  return h+'</tbody></table></div>';
}

function filtered(){
  const q=filt.q.toLowerCase();
  return ROWS.filter(r=>{
    if(filt.wf && r.workflow!==filt.wf) return false;
    if(filt.lane && r.lane!==filt.lane) return false;
    if(filt.src && r.source!==filt.src) return false;
    if(filt.conf && r.confidence!==filt.conf) return false;
    if(q){
      const blob=[r.rid,r.stage,r.component,r.file_offset,r.va,r.pa,r.register,r.value,r.meaning,r.evidence,r.tags].join(" ").toLowerCase();
      if(!blob.includes(q)) return false;
    }
    return true;
  });
}

function renderTable(m){
  const rs=filtered(), pages=Math.max(1,Math.ceil(rs.length/PER));
  if(page>=pages) page=pages-1;
  const slice=rs.slice(page*PER,(page+1)*PER);
  let h=`<div class="card"><h2>总表检索</h2><div class="sum">共 ${rs.length} 行（全库 ${ROWS.length}）</div>
  <div class="toolbar">
    <input id="q" placeholder="搜索 rid/地址/寄存器/含义/证据/标签…" value="${esc(filt.q)}" oninput="filt.q=this.value;window.__qfocus=true;page=0;render()" style="min-width:290px">
    <select onchange="window.__qfocus=false;filt.wf=this.value;page=0;render()"><option value="">全部工作流</option>${Object.entries(WF).map(([k,v])=>`<option value="${k}" ${filt.wf===k?"selected":""}>${k} ${esc(v)}</option>`).join("")}</select>
    <select onchange="window.__qfocus=false;filt.lane=this.value;page=0;render()"><option value="">全部 lane</option>${DATA.laneOrder.map(l=>`<option ${filt.lane===l?"selected":""}>${l}</option>`).join("")}</select>
    <select onchange="window.__qfocus=false;filt.src=this.value;page=0;render()"><option value="">全部来源</option><option value="s5m2" ${filt.src==="s5m2"?"selected":""}>S5M2 V3.7 原生实测</option><option value="sc2006b_hw" ${filt.src==="sc2006b_hw"?"selected":""}>SC2006B 同板硬件</option></select>
    <select onchange="window.__qfocus=false;filt.conf=this.value;page=0;render()"><option value="">全部证据级</option><option ${filt.conf==="◆"?"selected":""}>◆</option><option ${filt.conf==="◇"?"selected":""}>◇</option><option ${filt.conf==="○"?"selected":""}>○</option></select>
    <button onclick="window.__qfocus=false;filt={q:'',wf:'',lane:'',src:'',conf:''};page=0;render()">重置</button>
  </div>`;
  h+=rowTable(slice,true);
  h+=`<div class="pager"><button onclick="page=Math.max(0,page-1);render()">上一页</button>
  <span>第 ${page+1} / ${pages} 页</span>
  <button onclick="page=Math.min(${pages-1},page+1);render()">下一页</button>
  <span>每页 ${PER} 行</span></div></div>`;
  m.innerHTML=h;
  if(window.__qfocus){const q=document.getElementById("q");if(q){q.focus();q.setSelectionRange(q.value.length,q.value.length);}}
}

function renderStruct(m){
  const progRows=ROWS.filter(r=>r.tags.includes("program;subimage"));
  const tocRows=ROWS.filter(r=>r.tags.includes("upd;component"));
  m.innerHTML=`<div class="card"><h2>S5m2_V37.bin 容器结构视图</h2>
  <div class="sum">file[0x000:0x400] 注解 hexdump；0x220–0x25F 签名字节与 0x2EC+i*92+0x3C TOC IV 字节均已屏蔽为 00。</div>
  <pre class="hex">${esc(DATA.hexdump||"")}</pre></div>
  <div class="card"><h2>UPD 头部字段</h2>${rowTable(ROWS.filter(r=>r.tags.includes("upd;header")),false)}</div>
  <div class="card"><h2>05_program.bin 8 个子镜像表</h2>${rowTable(progRows,false)}</div>
  <div class="card"><h2>58 条 TOC 组件记录（含 S5M2X 差异标注）</h2>${rowTable(tocRows,false)}</div>`;
}

window.addEventListener("DOMContentLoaded",()=>{
  const h=(location.hash||"").replace("#","");
  if(h && (WF[h] || h==="TABLE" || h==="STRUCT" || h==="OVERVIEW")) cur=h;
  initNav();render();
});
</script></body></html>"""


def build_atlas(out_path: Path, include_hw: bool = True) -> dict:
    rb = RowBuilder()
    hexdump, _ = extract_upd_container(rb)
    extract_program_and_dtb(rb)
    extract_rootfs(rb)
    extract_app_and_partitions(rb)
    extract_psm_and_menu(rb)
    add_curated_s5m2_facts(rb)
    hw_added = extract_sc2006b_hw_registers(rb) if include_hw else 0

    rows = rb.rows
    graphs = make_graphs(rows)

    regs = set()
    comps = set()
    conf_cnt = Counter()
    src_cnt = Counter()
    for r in rows:
        comps.add(r["component"])
        conf_cnt[r["confidence"]] += 1
        src_cnt[r["source"]] += 1
        if r["register"]:
            regs.add(r["register"])
        if r["va"]:
            regs.add(r["va"])
        if r["pa"]:
            regs.add(r["pa"])

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    atlas = {
        "generated": now_str,
        "model": "MC8223",
        "version": "0x0374",
        "workflows": WORKFLOWS,
        "laneOrder": LANE_ORDER,
        "rows": rows,
        "graphs": graphs,
        "stats": {
            "rows": len(rows),
            "workflows": len(WORKFLOWS),
            "registers": len(regs),
            "components": len(comps),
            "conf": dict(conf_cnt),
            "sources": dict(src_cnt),
        },
        "hexdump": hexdump,
    }

    header_html = (
        f'<header><h1>LUMIX DC-S5M2 <span>V3.7</span> — 全工作流字节级 / 寄存器级图谱</h1>\n'
        f'<div class="sub">机型码 MC8223 · 容器 0x0374 · 58 组件 · 含 S5M2 空间账本 / 防砖 / 融合改造 / L1-L3 插件化 · 生成于 {now_str} · 本地研究，勿上传</div>\n'
        f'<div class="chips"><span class="chip"><b>{len(rows)}</b> 条事实</span>'
        f'<span class="chip"><b>18</b>/18 工作流</span>'
        f'<span class="chip"><b>{len(regs)}</b> 寄存器/地址</span>'
        f'<span class="chip"><b>{len(comps)}</b> 组件</span>'
        f'<span class="chip">S5M2 原生 <b>{src_cnt["s5m2"]}</b></span>'
        f'<span class="chip">SC2006B 硬件 <b>{hw_added}</b></span>'
        f'<span class="chip">◆ <b>{conf_cnt["◆"]}</b></span>'
        f'<span class="chip">◇ <b>{conf_cnt["◇"]}</b></span>'
        f'<span class="chip">○ <b>{conf_cnt["○"]}</b></span></div></header>\n'
        f'<div class="layout"><nav id="nav"></nav><main id="main"></main></div>\n<script>window.__ATLAS__='
    )

    json_payload = json.dumps(atlas, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = HTML_HEAD + "\n" + header_html + json_payload + ";" + HTML_TAIL
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return atlas["stats"]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build LUMIX DC-S5M2 V3.7 interactive atlas HTML")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output HTML path")
    ap.add_argument("--no-hw-enrich", action="store_true", help="Do not enrich pure SC2006B HW MMIO rows")
    args = ap.parse_args(argv)
    stats = build_atlas(args.out, include_hw=not args.no_hw_enrich)
    size_kb = args.out.stat().st_size / 1024
    print(f"Generated {args.out} ({size_kb:,.1f} KiB)")
    print("Stats:", json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
