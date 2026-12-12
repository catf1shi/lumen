#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_rfs1_acm_debug.py —— 为 S5M2 rfs1.image 注入零争抢 USB CDC-ACM 调试 Shell

借鉴外部 V5 调试底座方案，对 `rfs1.image` 做最小无侵入改造（不改原厂二进制，不改 RTOS）：
  1. 在 `/etc/init.d/usbgadget` 的 `create_function` / `del_function` / `start_device` 中
     旁路共生挂载 `acm.usb0`（加载 `u_serial.ko` + `usb_f_acm.ko`），零 UDC 争抢；
  2. 新增 `/etc/dev_debug/acm_shell.sh`（采集开机快照到 `/tmp/boot_info.log` 并在 `/tmp/ttyGS0`
     提供交互式 `/bin/sh -i` 守护循环）与 `/etc/dev_debug/ipc_probe.sh`（只读跨核观测脚本，
     通过厂商 `/usr/pvc/bin/devmem3 0x4AC000008` 只读查看共享内存描述符表）；
  3. 可选 `--hijack-pc-storage`：把机身菜单 `PC(Storage)`（`/etc/init.d/usbdevicestart` &
     `usbdevicestop`）替换为独立 `04DA:9002` 纯 CDC-ACM 调试设备（便于随时从菜单一键开关）；
  4. 非 root 环境下自动通过 `unsquashfs -lln` 提取全部 121 个 `/dev/*` 字符/块设备节点
     以及原始权限，用 `mksquashfs -pf` 100% 原样保留，并在产出后回读校验设备节点数量与尺寸上限
     （≤ `0x361000` = 3,543,040 B，可直接配合 `tools/packaging/patch_program_rfs1.py` 塞回 `05_program`）。

用法：
  python3 tools/recovery/patch_rfs1_acm_debug.py --selftest
  python3 tools/recovery/patch_rfs1_acm_debug.py --out work/acm-debug/rfs1-acm.sqsh
  python3 tools/recovery/patch_rfs1_acm_debug.py --in-rfs1 custom_rfs1.sqsh --hijack-pc-storage --out out.sqsh
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_PROGRAM = REPO / "work/dec_v37_full/05_program.bin"
RFS1_REGION = 0x361000

ACM_SHELL_SH = """#!/bin/sh
trap '' HUP
export PATH=/bin:/sbin:/usr/bin:/usr/sbin:/usr/pvc/bin
export LD_LIBRARY_PATH=/usr/pvc/lib

LOG=/tmp/boot_info.log
{
\techo "=== S5M2 DevDebug ACM Snapshot ==="
\techo "--- /tmp/usbgadget.conf ---"
\tcat /tmp/usbgadget.conf 2>&1
\techo "--- lsmod ---"
\tlsmod 2>&1
\techo "--- /sys/class/udc ---"
\tls -la /sys/class/udc 2>&1
\techo "--- /sys/class/tty ---"
\tls -la /sys/class/tty/ttyGS* 2>&1
\techo "--- usb_gadget ---"
\tfind /sys/kernel/config/usb_gadget -maxdepth 3 2>&1
\techo "--- ps ---"
\tps -ef 2>/dev/null || ps 2>&1
\techo "--- dev nodes ---"
\tls -la /dev/ttyGS* /dev/exmem /dev/icc* /dev/icsm /dev/snrtos* 2>&1
\techo "--- /proc/iomem ---"
\tcat /proc/iomem 2>&1
} > "$LOG" 2>&1

i=0
TTY_DEV=""
while [ $i -lt 20 ]; do
\tfor f in /sys/class/tty/ttyGS0/dev /sys/class/tty/ttyGS/dev; do
\t\tif [ -f "$f" ]; then
\t\t\tIFS=: read -r maj min < "$f"
\t\t\trm -f /tmp/ttyGS0
\t\t\t/bin/mknod /tmp/ttyGS0 c "$maj" "$min" 2>/dev/null
\t\t\t/bin/chmod 666 /tmp/ttyGS0 2>/dev/null
\t\t\t[ -e /tmp/ttyGS0 ] && { TTY_DEV=/tmp/ttyGS0; break 2; }
\t\tfi
\tdone
\ti=$((i + 1))
\tsleep 1
done
[ -z "$TTY_DEV" ] && [ -e /dev/ttyGS ] && TTY_DEV=/dev/ttyGS
echo "TTY_DEV=$TTY_DEV" >> "$LOG"
[ -n "$TTY_DEV" ] || exit 0

while [ -e "$TTY_DEV" ]; do
\t/bin/sh -i <"$TTY_DEV" >"$TTY_DEV" 2>&1
\tsleep 1
done
"""

IPC_PROBE_SH = """#!/bin/sh
# ipc_probe.sh — 跨核(Linux Core3 <-> RTOS Core0/1/2)只读观测脚本
# 仅做只读查询：确认驱动/节点存在，并用厂商自带 devmem3 只读查看 shared_commem (0x4AC000008)。

log() { echo "[$(date '+%H:%M:%S' 2>/dev/null)] $*"; }

log "=== S5M2 跨核只读状态查询 ==="
log "--- 1) IEFW 驱动与设备节点 ---"
lsmod 2>&1 | grep -iE "iefwcpu"
ls -la /dev/icc0 /dev/icsm /dev/snrtos0_0 /dev/exmem 2>&1

log "--- 2) 只读查看 shared_commem 描述符表 (0x4AC000008, /dev/exmem) ---"
if command -v devmem3 >/dev/null 2>&1; then
\tdevmem3 0x4AC000008 2>&1
elif [ -x /usr/pvc/bin/devmem3 ]; then
\t/usr/pvc/bin/devmem3 0x4AC000008 2>&1
else
\techo "devmem3 不可执行，跳过"
fi
log "=== 查询结束 ==="
"""

PC_STORAGE_START_SH = """#!/bin/sh
# PC(Storage) -> DevDebug CDC-ACM gadget (04DA:9002, bcdUSB=0x0310)
trap '' HUP
export LD_LIBRARY_PATH=/usr/pvc/lib
export PATH=/bin:/sbin:/usr/bin:/usr/sbin:/usr/pvc/bin

LOG=/tmp/usbdevicestart.log
exec > "$LOG" 2>&1
echo "=== usbdevicestart (DevDebug ACM) ==="

KVER=$(ls /lib/modules | head -n 1)
KO_PATH=/lib/modules/$KVER/kernel/drivers
CFG=/sys/kernel/config
G=$CFG/usb_gadget/g1

insmod "$KO_PATH/usb/dwc3/dwc3.ko" 2>/dev/null || true
insmod "$KO_PATH/usb/dwc3/dwc3-milbeaut.ko" hostmode=0 2>/dev/null || true
sleep 1

modprobe libcomposite 2>/dev/null || insmod "$KO_PATH/usb/gadget/libcomposite.ko" 2>/dev/null || true
grep -qs " $CFG " /proc/mounts || mount -t configfs none "$CFG"

insmod "$KO_PATH/usb/gadget/function/u_serial.ko" 2>/dev/null || true
insmod "$KO_PATH/usb/gadget/function/usb_f_acm.ko" 2>/dev/null || true

mkdir -p "$G"
echo 0x0310 > "$G/bcdUSB"
echo 0x0100 > "$G/bcdDevice"
echo 0x04DA > "$G/idVendor"
echo 0x9002 > "$G/idProduct"
echo 0x02   > "$G/bDeviceClass"
echo 0x00   > "$G/bDeviceSubClass"
echo 0x00   > "$G/bDeviceProtocol"

mkdir -p "$G/strings/0x409"
echo "Panasonic"                        > "$G/strings/0x409/manufacturer"
echo "DC-S5M2 DevDebug ACM"             > "$G/strings/0x409/product"
echo "00000000000000000000000000000001" > "$G/strings/0x409/serialnumber"

mkdir -p "$G/configs/c.1"
echo 0    > "$G/configs/c.1/MaxPower"
echo 0xC0 > "$G/configs/c.1/bmAttributes"
echo 0    > "$G/configs/c.1/MaxPowerSS"

mkdir -p "$G/functions/acm.usb0"
ln -sf "$G/functions/acm.usb0" "$G/configs/c.1/acm.usb0"

UDC=$(ls /sys/class/udc | head -n 1)
echo "binding UDC=$UDC"
[ -n "$UDC" ] && echo "$UDC" > "$G/UDC"

/bin/sh /etc/dev_debug/acm_shell.sh </dev/null >/tmp/acm_shell.log 2>&1 &
echo "=== usbdevicestart done ==="
exit 0
"""

PC_STORAGE_STOP_SH = """#!/bin/sh
# PC(Storage) -> DevDebug ACM clean teardown
export PATH=/bin:/sbin:/usr/bin:/usr/sbin:/usr/pvc/bin

CFG=/sys/kernel/config
G=$CFG/usb_gadget/g1

pkill -f acm_shell.sh 2>/dev/null || true
[ -w "$G/UDC" ] && echo "" > "$G/UDC" 2>/dev/null || true
rm -f "$G/configs/c.1/acm.usb0" 2>/dev/null || true
rmdir "$G/functions/acm.usb0" "$G/configs/c.1" "$G/strings/0x409" "$G" 2>/dev/null || true
rmmod usb_f_acm 2>/dev/null || true
rmmod u_serial 2>/dev/null || true
rmmod libcomposite 2>/dev/null || true
rmmod dwc3-milbeaut 2>/dev/null || true
rmmod dwc3 2>/dev/null || true
exit 0
"""

# Exact anchor patches for /etc/init.d/usbgadget
ANCHOR_CREATE = """\tln -s functions/$FunctionName.$InterfaceName/ configs/c.1/
\tif [ $BusPower -eq 1 ]; then
\t\tln -s functions/$FunctionName.$InterfaceName/ configs/c.2/
\tfi"""

REPLACE_CREATE = ANCHOR_CREATE + """

\t# DevDebug: attach CDC-ACM alongside stock function (zero UDC fighting)
\tif [ "$FunctionName" != "acm" ]; then
\t\tinsmod $modpath/kernel/drivers/usb/gadget/function/u_serial.ko 2>/dev/null
\t\tinsmod $modpath/kernel/drivers/usb/gadget/function/usb_f_acm.ko 2>/dev/null
\t\tmkdir -p functions/acm.usb0
\t\tln -s functions/acm.usb0/ configs/c.1/
\t\tif [ $BusPower -eq 1 ]; then
\t\t\tln -s functions/acm.usb0/ configs/c.2/
\t\tfi
\tfi"""

ANCHOR_DEL = """function del_function() {
\tcd $gadgetdir

\trm configs/c.1/$FunctionName.$InterfaceName"""

REPLACE_DEL = """function del_function() {
\tcd $gadgetdir

\tpkill -f acm_shell.sh 2>/dev/null
\trm -f configs/c.1/acm.usb0 configs/c.2/acm.usb0 2>/dev/null
\trmdir functions/acm.usb0 2>/dev/null
\trmmod usb_f_acm 2>/dev/null
\trm configs/c.1/$FunctionName.$InterfaceName"""

ANCHOR_START = """\tif [ $UseFFS -eq 1 ]; then
\t\tcreate_ffs $InterfaceName
\t\tinsmod $modpath/extra/$usb_mem_module_name.ko
\tfi
\t
\techo "[ OK ]" """.rstrip(" ")

REPLACE_START = """\tif [ $UseFFS -eq 1 ]; then
\t\tcreate_ffs $InterfaceName
\t\tinsmod $modpath/extra/$usb_mem_module_name.ko
\tfi
\t
\ttrap "" HUP; /bin/sh /etc/dev_debug/acm_shell.sh </dev/null >/tmp/acm_shell.log 2>&1 &
\techo "[ OK ]" """.rstrip(" ")


def perm_str_to_octal(perm: str) -> str:
    """Convert ls -l 9-char permission string (e.g. 'rw-rw-rw-' or 'rwsr-xr-x') to octal."""
    assert len(perm) == 9, f"bad perm: {perm}"
    mode = 0
    for shift, triad in ((6, perm[0:3]), (3, perm[3:6]), (0, perm[6:9])):
        if triad[0] == "r":
            mode |= 4 << shift
        if triad[1] == "w":
            mode |= 2 << shift
        if triad[2] in ("x", "s", "t"):
            mode |= 1 << shift
    if perm[2] in ("s", "S"):
        mode |= 0o4000
    if perm[5] in ("s", "S"):
        mode |= 0o2000
    if perm[8] in ("t", "T"):
        mode |= 0o1000
    return f"{mode:04o}"


def parse_device_nodes(sqsh_path: Path) -> list[tuple[str, str, str, int, int, int, int]]:
    """Parse all character/block device nodes from `unsquashfs -lln`."""
    out = subprocess.check_output(["unsquashfs", "-lln", str(sqsh_path)], text=True)
    nodes = []
    # Example: crw-rw-rw- 0/0                   5,  1 1970-01-01 08:00 squashfs-root/dev/console
    pat = re.compile(r"^([cb])([rwxstST-]{9})\s+(\d+)/(\d+)\s+(\d+),\s*(\d+)\s+\S+\s+\S+\s+squashfs-root(/.*)$")
    for line in out.splitlines():
        m = pat.match(line)
        if m:
            kind, perm, uid, gid, maj, mn, path = m.groups()
            nodes.append((path, kind, perm_str_to_octal(perm), int(uid), int(gid), int(maj), int(mn)))
    return sorted(nodes)


def patch_usbgadget_text(text: str) -> str:
    if "acm_shell.sh" in text and "functions/acm.usb0" in text:
        return text  # 幂等：已打过补丁
    for label, anc, rep in (
        ("create_function", ANCHOR_CREATE, REPLACE_CREATE),
        ("del_function", ANCHOR_DEL, REPLACE_DEL),
        ("start_device", ANCHOR_START, REPLACE_START),
    ):
        cnt = text.count(anc)
        if cnt != 1:
            raise RuntimeError(f"/etc/init.d/usbgadget 锚点 '{label}' 出现 {cnt} 次（预期 1 次），拒绝盲改！")
        text = text.replace(anc, rep, 1)
    return text


def carve_stock_rfs1(program_path: Path, out_path: Path) -> None:
    prog = program_path.read_bytes()
    _, _, sec, cnt = struct.unpack_from("<QQII", prog, 5 * 32)
    raw = prog[sec * 512 : (sec + cnt) * 512]
    if raw[:4] != b"hsqs":
        raise RuntimeError(f"{program_path} slot5 不是有效 squashfs (magic={raw[:4]!r})")
    out_path.write_bytes(raw)


def parse_nonroot_meta(sqsh_path: Path) -> list[tuple[str, str, int, int]]:
    """Parse non-0/0 regular files and directories from `unsquashfs -lln` so -pseudo-override preserves them."""
    out = subprocess.check_output(["unsquashfs", "-lln", str(sqsh_path)], text=True)
    res = []
    pat = re.compile(r"^([-d])([rwxstST-]{9})\s+(\d+)/(\d+)\s+\d+\s+\S+\s+\S+\s+squashfs-root(/.*)$")
    for line in out.splitlines():
        m = pat.match(line)
        if m:
            _, perm, uid, gid, path = m.groups()
            u, g = int(uid), int(gid)
            if u != 0 or g != 0:
                res.append((path, perm_str_to_octal(perm), u, g))
    return sorted(res)


def squashfs_rdev(major: int, minor: int) -> int:
    return ((major & 0xFFF) << 8) | (minor & 0xFF) | ((minor & ~0xFF) << 12)


def fixup_high_major_devs(sqsh_path: Path, fixups: list[tuple[str, str, int, int, int, int]]) -> None:
    """Patch uncompressed SquashFS inode table rdev for devices with major >= 256
    (works around macOS 8-bit makedev major truncation)."""
    if not fixups:
        return
    data = bytearray(sqsh_path.read_bytes())
    assert data[:4] == b"hsqs"
    inode_tbl_start, dir_tbl_start = struct.unpack_from("<QQ", data, 0x40)
    # Map uncompressed inode metadata blocks
    blocks: list[tuple[int, int]] = []  # (file_off, block_len)
    pos = inode_tbl_start
    while pos < dir_tbl_start:
        hdr = struct.unpack_from("<H", data, pos)[0]
        if not (hdr & 0x8000):
            raise RuntimeError("Inode table is compressed; expected -noI for macOS high-major fixup")
        blen = hdr & 0x7FFF
        blocks.append((pos + 2, blen))
        pos += 2 + blen

    # Flatten inode stream with file-offset map so structs spanning 8 KiB block boundary also work
    stream = bytearray()
    off_map: list[int] = []
    for foff, blen in blocks:
        stream.extend(data[foff : foff + blen])
        off_map.extend(range(foff, foff + blen))

    for path, kind, mode_int, sent_rdev, true_maj, true_min in fixups:
        itype = 5 if kind == "c" else 4   # SquashFS 4.0: 4=BLKDEV, 5=CHRDEV
        true_rdev = squashfs_rdev(true_maj, true_min)
        hits = []
        # Walk or match exact (inode_type:u16, mode:u16, ..., nlink:u32=1, rdev:u32=sent_rdev)
        # squashfs_dev_inode_header: <HHHHII II (24 bytes): type(0), mode(2), uid(4), gid(6), mtime(8), ino(12), nlink(16), rdev(20)
        for i in range(0, len(stream) - 24):
            t, m = struct.unpack_from("<HH", stream, i)
            if t == itype and m == mode_int:
                nlink, rdev = struct.unpack_from("<II", stream, i + 16)
                if nlink == 1 and rdev == sent_rdev:
                    hits.append(i + 20)
        if len(hits) != 1:
            raise RuntimeError(f"高主设备号回填失败 ({path} {true_maj},{true_min}): 匹配到 {len(hits)} 处（预期 1 处）")
        rdev_pos = hits[0]
        packed = struct.pack("<I", true_rdev)
        for k in range(4):
            data[off_map[rdev_pos + k]] = packed[k]

    sqsh_path.write_bytes(data)


def patch_rfs1(in_rfs1: Path, out_rfs1: Path, *, hijack_pc_storage: bool = False) -> dict:
    orig_devs = parse_device_nodes(in_rfs1)
    orig_nonroot = parse_nonroot_meta(in_rfs1)
    if len(orig_devs) < 50:
        raise RuntimeError(f"源 rfs1 仅解析到 {len(orig_devs)} 个设备节点（预期 ~121），中止！")

    out_rfs1.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(out_rfs1.parent)) as td_str:
        td = Path(td_str)
        root = td / "root"
        # 非 root 无法 mknod /dev/*，用 -pf 伪文件补齐，此处忽略设备节点权限错误
        subprocess.run(
            ["unsquashfs", "-q", "-d", str(root), str(in_rfs1)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        usbgadget = root / "etc/init.d/usbgadget"
        if not usbgadget.exists():
            raise RuntimeError("解包后缺少 /etc/init.d/usbgadget")

        patched_ug = patch_usbgadget_text(usbgadget.read_text(encoding="utf-8", errors="surrogateescape"))
        usbgadget.write_text(patched_ug, encoding="utf-8", errors="surrogateescape")
        usbgadget.chmod(0o755)

        # 语法校验 usbgadget (bash) 与新建脚本 (sh)
        subprocess.run(["bash", "-n", str(usbgadget)], check=True)

        dev_debug = root / "etc/dev_debug"
        dev_debug.mkdir(parents=True, exist_ok=True)
        acm_sh = dev_debug / "acm_shell.sh"
        ipc_sh = dev_debug / "ipc_probe.sh"
        acm_sh.write_text(ACM_SHELL_SH, encoding="utf-8")
        ipc_sh.write_text(IPC_PROBE_SH, encoding="utf-8")
        acm_sh.chmod(0o755)
        ipc_sh.chmod(0o755)
        subprocess.run(["sh", "-n", str(acm_sh)], check=True)
        subprocess.run(["sh", "-n", str(ipc_sh)], check=True)

        if hijack_pc_storage:
            ustart = root / "etc/init.d/usbdevicestart"
            ustop = root / "etc/init.d/usbdevicestop"
            ustart.write_text(PC_STORAGE_START_SH, encoding="utf-8")
            ustop.write_text(PC_STORAGE_STOP_SH, encoding="utf-8")
            ustart.chmod(0o755)
            ustop.chmod(0o755)
            subprocess.run(["sh", "-n", str(ustart)], check=True)
            subprocess.run(["sh", "-n", str(ustop)], check=True)

        # 生成 mksquashfs -pf 伪文件，100% 恢复所有 /dev/* 设备节点及非 0/0 属主权限
        # 对 major >= 256 的设备（如 /dev/pvc_eeprom 260,0），用未占用的安全哨兵 major 打包后再原地回填真 rdev
        used_majors = {maj for _, _, _, _, _, maj, _ in orig_devs}
        sent_major = next(m for m in range(250, 199, -1) if m not in used_majors)
        high_fixups: list[tuple[str, str, int, int, int, int]] = []
        pf = td / "devices.pf"
        pf_lines = []
        for path, kind, oct_mode, uid, gid, maj, mn in orig_devs:
            if maj >= 256:
                sent_min = len(high_fixups) + 1
                high_fixups.append((path, kind, int(oct_mode, 8), squashfs_rdev(sent_major, sent_min), maj, mn))
                pf_lines.append(f"{path} {kind} {oct_mode} {uid} {gid} {sent_major} {sent_min}")
            else:
                pf_lines.append(f"{path} {kind} {oct_mode} {uid} {gid} {maj} {mn}")
        pf_lines += [f"{path} m {oct_mode} {uid} {gid}"
                     for path, oct_mode, uid, gid in orig_nonroot]
        pf.write_text("\n".join(pf_lines) + "\n", encoding="utf-8")

        if out_rfs1.exists():
            out_rfs1.unlink()
        subprocess.run(
            [
                "mksquashfs", str(root), str(out_rfs1),
                "-comp", "lzo",
                "-Xalgorithm", "lzo1x_999",
                "-Xcompression-level", "9",
                "-b", "131072",
                "-noI",
                "-noId",
                "-nopad",
                "-all-root",
                "-pseudo-override",
                "-no-xattrs",
                "-pf", str(pf),
                "-noappend",
                "-no-progress",
                "-quiet",
            ],
            check=True,
        )
        fixup_high_major_devs(out_rfs1, high_fixups)

    # 产出严格回读核验
    out_size = out_rfs1.stat().st_size
    if out_size > RFS1_REGION:
        raise RuntimeError(f"新 rfs1 尺寸 {out_size:,} B 超出区域上限 {RFS1_REGION:,} B！")

    new_devs = parse_device_nodes(out_rfs1)
    if new_devs != orig_devs:
        raise RuntimeError(f"设备节点校验失败：原 {len(orig_devs)} 个，新 {len(new_devs)} 个，内容不一致！")

    ug_back = subprocess.check_output(["unsquashfs", "-cat", str(out_rfs1), "etc/init.d/usbgadget"], text=True)
    assert "functions/acm.usb0" in ug_back and "/etc/dev_debug/acm_shell.sh" in ug_back
    acm_back = subprocess.check_output(["unsquashfs", "-cat", str(out_rfs1), "etc/dev_debug/acm_shell.sh"], text=True)
    assert "/tmp/ttyGS0" in acm_back

    return {
        "out": str(out_rfs1),
        "size": out_size,
        "headroom": RFS1_REGION - out_size,
        "device_nodes": len(new_devs),
        "hijack_pc_storage": hijack_pc_storage,
    }


def selftest() -> int:
    if not DEFAULT_PROGRAM.exists():
        print(f"⚠️  未找到 {DEFAULT_PROGRAM}，仅校验脚本模板语法")
        with tempfile.TemporaryDirectory() as td:
            for nm, body in (
                ("acm_shell.sh", ACM_SHELL_SH),
                ("ipc_probe.sh", IPC_PROBE_SH),
                ("usbdevicestart", PC_STORAGE_START_SH),
                ("usbdevicestop", PC_STORAGE_STOP_SH),
            ):
                p = Path(td) / nm
                p.write_text(body, encoding="utf-8")
                subprocess.run(["sh", "-n", str(p)], check=True)
        print("✅ 模板语法校验通过")
        return 0

    with tempfile.TemporaryDirectory(dir=str(REPO / "work")) as td_str:
        td = Path(td_str)
        stk = td / "rfs1_stk.sqsh"
        carve_stock_rfs1(DEFAULT_PROGRAM, stk)
        out1 = td / "rfs1_acm.sqsh"
        r1 = patch_rfs1(stk, out1, hijack_pc_storage=False)
        out2 = td / "rfs1_acm_pc.sqsh"
        r2 = patch_rfs1(out1, out2, hijack_pc_storage=True)  # 同时验证幂等性！
        print(f"✅ selftest 通过（含 121 设备节点完整保留 + 幂等重打补丁 + 语法校验）:")
        print(f"   模式1（仅 usbgadget 共生 acm.usb0）: {r1['size']:,} B (余量 {r1['headroom']:,} B), dev={r1['device_nodes']}")
        print(f"   模式2（+ PC(Storage) 劫持 04DA:9002）: {r2['size']:,} B (余量 {r2['headroom']:,} B), dev={r2['device_nodes']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="为 S5M2 rfs1.image 注入零争抢 USB CDC-ACM 调试 Shell")
    ap.add_argument("--in-rfs1", type=Path, help="输入 rfs1 squashfs（默认自动从 05_program.bin 切出）")
    ap.add_argument("--program", type=Path, default=DEFAULT_PROGRAM, help="未指定 --in-rfs1 时的 05_program.bin")
    ap.add_argument("--out", type=Path, default=REPO / "work/acm-debug/rfs1-acm.sqsh", help="输出新 rfs1 镜像")
    ap.add_argument("--hijack-pc-storage", action="store_true", help="同时将 PC(Storage) 替换为 04DA:9002 纯 ACM 调试设备")
    ap.add_argument("--selftest", action="store_true", help="运行完整自检（含设备节点校验与幂等性）")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if args.in_rfs1:
        res = patch_rfs1(args.in_rfs1, args.out, hijack_pc_storage=args.hijack_pc_storage)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(args.out.parent)) as td_str:
            stk = Path(td_str) / "rfs1_stk.sqsh"
            carve_stock_rfs1(args.program, stk)
            res = patch_rfs1(stk, args.out, hijack_pc_storage=args.hijack_pc_storage)

    print(
        f"[rfs1-acm] wrote {res['out']} ({res['size']:,} B / {RFS1_REGION:,} B, "
        f"余量 {res['headroom']:,} B, 保留 {res['device_nodes']} 个 /dev/* 设备节点, "
        f"hijack_pc_storage={res['hijack_pc_storage']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
