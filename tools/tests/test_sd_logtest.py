#!/usr/bin/env python3
"""test_sd_logtest.py -- QEMU hardware-fidelity tests for:
  1. loader1-optA-v7-lvf (Playback + LVF, zero Boot ROM calls) 10-case button & SMP matrix
  2. loader1-optA-v7-lvf normal 4-core cold boot to Camera UI (poisoned Boot ROM)
  3. FULL END-TO-END v7 SD boot: v7 -> SD_LOGTEST.DAT -> /SDTEST.LOG + Camera UI (poisoned Boot ROM)
  4. FULL END-TO-END v7 SD boot second-boot idempotency (in-place overwrite, zero leaked clusters)
  5. FULL END-TO-END v7 NO-CARD Fail-Safe 4-core cold boot to Camera UI (poisoned Boot ROM)
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import math
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[2]
EMU_ROOT = REPO / "s5m2-emulator"
EMU_TOOLS = EMU_ROOT / "emulator/tools"
sys.path.insert(0, str(EMU_TOOLS))
sys.path.insert(0, str(EMU_ROOT / "emulator/tests"))
sys.path.insert(0, str(REPO / "tools/recovery"))

from s5m2_qtest import DEFAULT_QEMU, clients, connect  # noqa: E402

spec_sb = spec_from_file_location("stock_boot", EMU_ROOT / "emulator/tests/stock-boot.py")
stock_boot = module_from_spec(spec_sb)
spec_sb.loader.exec_module(stock_boot)

spec_mr = spec_from_file_location("make_recovery_card", REPO / "tools/recovery/make_recovery_card.py")
make_card = module_from_spec(spec_mr)
spec_mr.loader.exec_module(make_card)

V37_NAND = EMU_ROOT / "work/stock-fidelity/v37-loader1.raw"
MICON_SRAM = EMU_ROOT / "artifacts/ram/s5m2_sram_08400000.bin"
OPTA_LVF_BODY = REPO / "work/optA/loader1-optA-v7-lvf-body.bin"
REAL_BOOTROM = REPO / "research/artifacts/ram/spl_08000000_128k.bin"
SD_LOGTEST = REPO / "work/sd-recovery/SD_LOGTEST.DAT"
WORK = REPO / "work/sd-recovery"
OPTA_WORK = REPO / "work/optA"

LOG_RE = re.compile(
    r"^SD\.DAT LOGTEST OK \| SLOT=1 G18=[0-9A-F]{8} G1C=[0-9A-F]{8} G30=[0-9A-F]{8} G38=[0-9A-F]{8}\r\n$"
)


def ppm_to_png(ppm_path: Path, png_path: Path) -> None:
    try:
        from PIL import Image
        Image.open(ppm_path).save(png_path)
    except Exception:
        subprocess.run(["sips", "-s", "format", "png", str(ppm_path), "--out", str(png_path)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make_single_file_fat32_card(sd_dat_path: Path, out_path: Path) -> None:
    """Create a 4 GiB Panasonic-geometry MBR+FAT32 card containing ONLY /SD.DAT."""
    sd_dat = sd_dat_path.read_bytes()
    sd_83 = make_card.format_83("SD.DAT")

    fat_secs = 1
    for _ in range(8):
        data_secs = make_card.PART_SECTORS - make_card.RESERVED_SECS - make_card.NUM_FATS * fat_secs
        nclus = data_secs // make_card.SPC
        fat_secs = math.ceil((nclus + 2) * 4 / make_card.SECTOR_SIZE)
    data_secs = make_card.PART_SECTORS - make_card.RESERVED_SECS - make_card.NUM_FATS * fat_secs
    nclus = data_secs // make_card.SPC

    clus_bytes = make_card.SPC * make_card.SECTOR_SIZE
    sd_nclus = max(1, math.ceil(len(sd_dat) / clus_bytes))
    root_clus = 2
    sd_clus = 3
    end_clus = sd_clus + sd_nclus

    mbr = bytearray(512)
    struct.pack_into("<BBBBBBBBII", mbr, 446, 0x00, 0xFE, 0xFF, 0xFF, 0x0B, 0xFE, 0xFF, 0xFF,
                     make_card.PART_START_LBA, make_card.PART_SECTORS)
    mbr[510:512] = b"\x55\xaa"

    vbr = bytearray(512)
    vbr[0:3] = b"\xEB\x58\x90"
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<H", vbr, 11, 512)
    vbr[13] = make_card.SPC
    struct.pack_into("<H", vbr, 14, make_card.RESERVED_SECS)
    vbr[16] = make_card.NUM_FATS
    vbr[21] = 0xF8
    struct.pack_into("<H", vbr, 24, 63)
    struct.pack_into("<H", vbr, 26, 255)
    struct.pack_into("<I", vbr, 28, make_card.PART_START_LBA)
    struct.pack_into("<I", vbr, 32, make_card.PART_SECTORS)
    struct.pack_into("<I", vbr, 36, fat_secs)
    struct.pack_into("<I", vbr, 44, root_clus)
    struct.pack_into("<H", vbr, 48, 1)
    struct.pack_into("<H", vbr, 50, 6)
    vbr[64] = 0x80
    vbr[66] = 0x29
    struct.pack_into("<I", vbr, 67, 0x55AA2026)
    vbr[71:82] = b"LUMIX_TEST "
    vbr[82:90] = b"FAT32   "
    vbr[510:512] = b"\x55\xaa"

    fsi = bytearray(512)
    struct.pack_into("<I", fsi, 0, 0x41615252)
    struct.pack_into("<I", fsi, 484, 0x61417272)
    struct.pack_into("<I", fsi, 488, nclus - (end_clus - 2))
    struct.pack_into("<I", fsi, 492, end_clus)
    fsi[510:512] = b"\x55\xaa"

    sec2 = bytearray(512)
    sec2[510:512] = b"\x55\xaa"

    fat = bytearray(fat_secs * 512)
    struct.pack_into("<I", fat, 0, 0x0FFFFFF8)
    struct.pack_into("<I", fat, 4, 0x0FFFFFFF)
    struct.pack_into("<I", fat, root_clus * 4, 0x0FFFFFFF)
    for c in range(sd_clus, sd_clus + sd_nclus):
        nxt = (c + 1) if (c + 1 < sd_clus + sd_nclus) else 0x0FFFFFFF
        struct.pack_into("<I", fat, c * 4, nxt)

    root_dir = bytearray(clus_bytes)
    vol = bytearray(32)
    vol[0:11] = b"LUMIX_TEST "
    vol[11] = 0x08
    root_dir[0:32] = vol
    root_dir[32:64] = make_card.make_dir_entry(sd_83, sd_clus, len(sd_dat))

    fat1_lba = make_card.PART_START_LBA + make_card.RESERVED_SECS
    fat2_lba = fat1_lba + fat_secs
    data_lba = fat1_lba + make_card.NUM_FATS * fat_secs

    def clus_off(c: int) -> int:
        return (data_lba + (c - 2) * make_card.SPC) * 512

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.truncate(make_card.TOTAL_SIZE)
        f.seek(0); f.write(mbr)
        f.seek(make_card.PART_START_LBA * 512); f.write(vbr)
        f.seek((make_card.PART_START_LBA + 1) * 512); f.write(fsi)
        f.seek((make_card.PART_START_LBA + 2) * 512); f.write(sec2)
        f.seek((make_card.PART_START_LBA + 6) * 512); f.write(vbr)
        f.seek((make_card.PART_START_LBA + 7) * 512); f.write(fsi)
        f.seek((make_card.PART_START_LBA + 8) * 512); f.write(sec2)
        f.seek(fat1_lba * 512); f.write(fat)
        f.seek(fat2_lba * 512); f.write(fat)
        f.seek(clus_off(root_clus)); f.write(root_dir)
        f.seek(clus_off(sd_clus)); f.write(sd_dat)
    print(f"[card] Created single-file FAT32 card {out_path} (/SD.DAT = {len(sd_dat)} B)")


def audit_fat32_card(card_path: Path, expected_sddat: bytes) -> tuple[str, int, int, int]:
    """Independently audit FAT32 structure, FAT1==FAT2, /SD.DAT, FSInfo, and /SDTEST.LOG."""
    with open(card_path, "rb") as f:
        f.seek(0)
        mbr = f.read(512)
        assert mbr[510:512] == b"\x55\xaa"
        part_lba = struct.unpack_from("<I", mbr, 454)[0]
        assert part_lba > 0

        f.seek(part_lba * 512)
        vbr = f.read(512)
        assert vbr[510:512] == b"\x55\xaa"
        assert vbr[82:87] == b"FAT32"
        bps = struct.unpack_from("<H", vbr, 11)[0]
        spc = vbr[13]
        res = struct.unpack_from("<H", vbr, 14)[0]
        nfats = vbr[16]
        fatsz = struct.unpack_from("<I", vbr, 36)[0]
        root_clus = struct.unpack_from("<I", vbr, 44)[0]
        assert bps == 512 and nfats == 2

        fat1_lba = part_lba + res
        fat2_lba = fat1_lba + fatsz
        data_lba = fat1_lba + nfats * fatsz

        f.seek(fat1_lba * 512)
        fat1 = f.read(fatsz * 512)
        f.seek(fat2_lba * 512)
        fat2 = f.read(fatsz * 512)
        assert fat1 == fat2, "FAT1 and FAT2 diverged!"

        f.seek((part_lba + 1) * 512)
        fsi = f.read(512)
        assert struct.unpack_from("<I", fsi, 0)[0] == 0x41615252
        assert struct.unpack_from("<I", fsi, 484)[0] == 0x61417272
        free_cnt, next_free = struct.unpack_from("<II", fsi, 488)

        def read_chain(first_c: int, size: int) -> tuple[bytes, list[int]]:
            chain = []
            out = bytearray()
            c = first_c
            while 2 <= c < 0x0FFFFFF8:
                chain.append(c)
                f.seek((data_lba + (c - 2) * spc) * 512)
                out.extend(f.read(spc * 512))
                nxt = struct.unpack_from("<I", fat1, c * 4)[0] & 0x0FFFFFFF
                if nxt >= 0x0FFFFFF8:
                    break
                c = nxt
                assert len(chain) < 1024, "Cluster loop detected!"
            return bytes(out[:size]), chain

        # Read root directory
        f.seek((data_lba + (root_clus - 2) * spc) * 512)
        rdir = f.read(spc * 512)
        files = {}
        for i in range(0, len(rdir), 32):
            e = rdir[i : i + 32]
            if e[0] == 0x00:
                break
            if e[0] == 0xE5 or (e[11] & 0x0F) == 0x0F or (e[11] & 0x18):
                continue
            fc = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
            fsz = struct.unpack_from("<I", e, 28)[0]
            files[e[0:11]] = (fc, fsz)

        assert b"SD      DAT" in files, "Missing /SD.DAT"
        assert b"SDTEST  LOG" in files, "Missing /SDTEST.LOG"

        sd_fc, sd_sz = files[b"SD      DAT"]
        sd_got, _ = read_chain(sd_fc, sd_sz)
        assert sd_got == expected_sddat, "/SD.DAT corrupted!"

        log_fc, log_sz = files[b"SDTEST  LOG"]
        log_got, log_chain = read_chain(log_fc, log_sz)
        assert len(log_chain) == 1, f"Expected 1-cluster log, got {log_chain}"
        text = log_got.decode("ascii")
        assert LOG_RE.match(text), f"Unexpected /SDTEST.LOG content: {text!r}"

        # Count allocated clusters in FAT1 (Panasonic RTOS also creates DCIM/PRIVATE on UI boot)
        allocated = [
            c for c in range(2, len(fat1) // 4)
            if (struct.unpack_from("<I", fat1, c * 4)[0] & 0x0FFFFFFF) != 0
        ]
        assert len(allocated) >= 6, f"Expected >=6 allocated clusters, got {len(allocated)}: {allocated}"
        return text, log_fc, next_free, len(allocated)


def build_poisoned_bootrom(path: Path, *, smp_vec: bool = False) -> None:
    """Build 256 KiB poisoned Boot ROM filled with `udf #0` to catch any Mask Boot ROM call."""
    rom = bytearray(256 * 1024)
    if smp_vec:
        # Secondary-core RVBAR=0 reset vector -> 0x08200000 for SMP Core-1 matrix case
        for i, insn in enumerate((0x58000040, 0xD61F0000, 0x08200000, 0x00000000)):
            struct.pack_into("<I", rom, i * 4, insn)
    path.write_bytes(rom)


def write_play_lvf_trampoline(dbg, g1c: int = 0x001, g30: int = 0x73F) -> None:
    """Write Core-0 pre-boot SRAM trampoline at 0x0840F800 setting GPIO keys then branching to 0x08200000."""
    tramp_va = 0x0840F800
    b_to_entry = 0x14000000 | (((0x08200000 - (tramp_va + 8 * 4)) >> 2) & 0x03FFFFFF)
    tramp = struct.pack(
        "<9I",
        0xD2800001 | (0x101C << 5),    # movz x1, #0x101c
        0xF2A00001 | (0x0D15 << 5),    # movk x1, #0x0d15, lsl #16
        0x52800000 | (g1c << 5),       # movz w0, #g1c
        0xB9000020,                    # str w0, [x1]
        0x52800000 | (g30 << 5),       # movz w0, #g30
        0xB9001420,                    # str w0, [x1, #0x14]
        0xAA1F03E0,                    # mov x0, xzr
        0xAA1F03E1,                    # mov x1, xzr
        b_to_entry,                    # b 0x08200000
    )
    assert dbg.cmd(f"M0840f800,{len(tramp):x}:{tramp.hex()}") == "OK"


def run_button_matrix() -> None:
    print("\n=== Test 1: loader1-optA-v7-lvf 10-case button & SMP matrix (poisoned Boot ROM) ===")
    run_dir = OPTA_WORK / "matrix-verify"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    bootrom = run_dir / "bootrom-poison.bin"
    bootrom_smp = run_dir / "bootrom-poison-smp.bin"
    build_poisoned_bootrom(bootrom, smp_vec=False)
    build_poisoned_bootrom(bootrom_smp, smp_vec=True)

    cases = [
        ("release",            0x38F, 0x73F, False, 1),
        ("release_cold",       0x089, 0x73F, False, 1),
        ("playback_only",      0x30F, 0x73F, False, 1),
        ("lvf_only",           0x387, 0x73F, False, 1),
        ("bus_zero",           0x000, 0x73F, False, 1),
        ("pullup_glitch_b0",   0x306, 0x73F, False, 1),
        ("play_lvf_cold_nocd", 0x001, 0x73F, True,  1),
        ("play_lvf_rt_nocd",   0x307, 0x73F, True,  1),
        ("play_lvf_shutter0",  0x001, 0x739, True,  1),
        ("smp_core1_held",     0x307, 0x73F, False, 2),
    ]

    for cname, g1c, g30, expect_stage2, smp_cpus in cases:
        cdir = run_dir / cname
        cdir.mkdir()
        qmp_sock = cdir / "q.sock"
        gdb_sock = cdir / "g.sock"
        uart_log = cdir / "uart.log"

        env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
        env.update(
            S5M2_LOADER1_BOARD="1",
            S5M2_BOOTROM=str((bootrom_smp if smp_cpus > 1 else bootrom).resolve()),
        )
        if smp_cpus > 1:
            env["S5M2_LOADER1_CONTROL"] = "1"
        cmd = [
            str(DEFAULT_QEMU.resolve()),
            "-M", "s5m2", "-m", "256M", "-smp", str(smp_cpus),
            "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-S", "-no-reboot",
            "-qmp", f"unix:{qmp_sock},server=on,wait=off",
            "-gdb", f"unix:{gdb_sock},server=on,wait=off",
            "-device", f"loader,file={OPTA_LVF_BODY.resolve()},addr=0x08200000,force-raw=on",
            "-device", "loader,addr=0x0840f800,cpu-num=0",
        ]
        with uart_log.open("wb") as lf, ExitStack() as stack:
            vm = subprocess.Popen(cmd, cwd=cdir, env=env, stdin=subprocess.DEVNULL,
                                  stdout=lf, stderr=subprocess.STDOUT)
            try:
                monitor = connect(qmp_sock, vm, stack)
                _, qmp = clients(monitor, None)
                gsock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
                gsock.settimeout(30)
                gsock.connect(str(gdb_sock))
                dbg = stock_boot.Loader1Debugger(stack.enter_context(gsock.makefile("rwb")))
                dbg.cmd("qSupported")
                assert dbg.cmd("Hc-1") == "OK"

                if smp_cpus > 1:
                    sec_vec = struct.pack("<4I", 0x58000040, 0xD61F0000, 0x08200000, 0x00000000)
                    assert dbg.cmd(f"M08400000,{len(sec_vec):x}:{sec_vec.hex()}") == "OK"
                    tramp = struct.pack(
                        "<12I",
                        0xD2800001 | (0x101C << 5),    # movz x1, #0x101c
                        0xF2A00001 | (0x0D15 << 5),    # movk x1, #0x0d15, lsl #16
                        0x52800000 | (g1c << 5),       # movz w0, #g1c
                        0xB9000020,                    # str w0, [x1]
                        0x52800000 | (g30 << 5),       # movz w0, #g30
                        0xB9001420,                    # str w0, [x1, #0x14]
                        0xD2800001 | (0x4244 << 5),    # movz x1, #0x4244
                        0xF2A00001 | (0x0D15 << 5),    # movk x1, #0x0d15, lsl #16
                        0x52800040,                    # movz w0, #2 (BIT(1) = Core 1)
                        0xB9000020,                    # str w0, [x1]
                        0xD5033F9F,                    # dsb sy
                        0x14000000,                    # b .
                    )
                    assert dbg.cmd(f"M0840f800,{len(tramp):x}:{tramp.hex()}") == "OK"
                else:
                    assert dbg.cmd("M08400000,10:" + "00" * 16) == "OK"
                    write_play_lvf_trampoline(dbg, g1c=g1c, g30=g30)

                assert dbg.cmd("Z0,08200004,4") == "OK"

                stop_reply = dbg.cmd("c")
                assert stop_reply.startswith("T05"), f"{cname}: unexpected stop {stop_reply}"

                if smp_cpus > 1:
                    all_regs = qmp("human-monitor-command", **{"command-line": "info registers -a"})
                    m_cpu1 = re.split(r"CPU#1\b", all_regs, maxsplit=1)
                    regs_txt = m_cpu1[1] if len(m_cpu1) > 1 else all_regs
                else:
                    regs_txt = qmp("human-monitor-command", **{"command-line": "info registers"})
                pc_m = re.search(r"PC=([0-9a-f]+)", regs_txt)
                pc = int(pc_m.group(1), 16) if pc_m else 0

                assert pc == 0x08200004, f"{cname}: expected PC=0x08200004, got 0x{pc:x}"
                for rname in ("X00", "X01", "X02", "X03", "X04"):
                    rm = re.search(rf"{rname}=([0-9a-f]+)", regs_txt)
                    assert rm and int(rm.group(1), 16) == 0, f"{cname}: {rname} not zeroed!"

                if smp_cpus == 1:
                    mem_tmp = cdir / "sram.bin"
                    qmp("pmemsave", val=0x08400000, size=16, filename=str(mem_tmp))
                    sram0 = mem_tmp.read_bytes()
                    if expect_stage2:
                        assert sram0[:4] != b"\x00\x00\x00\x00", f"{cname}: Stage-2 was NOT copied to 0x08400000!"
                    else:
                        assert sram0 == b"\x00" * 16, f"{cname}: 0x08400000 was modified unexpectedly!"

                print(
                    f"  [PASS] {cname:18s} smp={smp_cpus} G1C=0x{g1c:03x} G30=0x{g30:03x} "
                    f"-> PC=0x{pc:08x}, stage2={expect_stage2}"
                )
                qmp("quit")
                vm.wait(timeout=10)
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    vm.wait(timeout=5)


def boot_to_ui(
    name: str,
    loader1_body: Path,
    card_path: Path | None,
    out_png: Path | None,
    *,
    snapshot: bool = True,
    trace_sd: bool = False,
    wait_ui: bool = True,
    first_setup: bool = True,
    timeout: int = 180,
    hold_play_lvf: bool = False,
    poison_bootrom: bool = True,
    verify_nocard_stage2: bool = False,
) -> dict:
    run_dir = WORK / f"run-{name}"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    qmp_sock = run_dir / "q.sock"
    gdb_sock = run_dir / "g.sock"
    uart_log = run_dir / "uart.log"
    trace_log = run_dir / "sd.trace"
    micon_prof = run_dir / "micon.bin"
    micon_prof.write_bytes(stock_boot.loader1_micon_body(MICON_SRAM))

    env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
    env.update(
        TMPDIR=str(run_dir),
        S5M2_LOADER1_BOARD="1",
        S5M2_NAND_RAW=str(V37_NAND.resolve()),
        S5M2_NAND_CMD="1",
        S5M2_LOADER1_CONTROL="1",
        S5M2_LOADER1_DDR="1",
        S5M2_DISP="1",
        S5M2_GPU_VG="gc355",
        S5M2_I2C="1",
        S5M2_KEYS="1",
        S5M2_BIS_SPI="1",
        S5M2_SENSOR_SYNC="1",
        S5M2_MICON="1",
        S5M2_LOADER1_MICON=str(micon_prof),
        S5M2_LOADER1_MICON_STATUS="010000",
    )
    if poison_bootrom:
        brom = run_dir / "bootrom-poison.bin"
        build_poisoned_bootrom(brom, smp_vec=False)
        env["S5M2_BOOTROM"] = str(brom.resolve())

    cmd = [
        str(DEFAULT_QEMU.resolve()),
        "-M", "s5m2", "-m", "4041M", "-smp", "4",
        "-display", "none", "-monitor", "none", "-serial", "stdio",
        "-S", "-no-reboot",
    ]
    if snapshot:
        cmd.append("-snapshot")
    entry_addr = "0x08216080" if hold_play_lvf else "0x08200000"
    cmd += [
        "-qmp", f"unix:{qmp_sock},server=on,wait=off",
        "-device", f"loader,file={loader1_body.resolve()},addr=0x08200000,force-raw=on",
        "-device", f"loader,addr={entry_addr},cpu-num=0",
    ]
    if verify_nocard_stage2:
        cmd += ["-gdb", f"unix:{gdb_sock},server=on,wait=off"]
    if card_path is not None:
        cmd += ["-drive", f"if=sd,index=0,file={card_path.resolve()},format=raw"]
    if trace_sd:
        ev = run_dir / "sd-events"
        ev.write_text("sdhci_send_command\nsdcard_read_block\nsdcard_write_block\n")
        cmd += ["-trace", f"events={ev}", "-D", str(trace_log),
                "-d", "trace:sdhci_send_command,trace:sdcard_read_block,trace:sdcard_write_block"]

    result = {"name": name}
    t0 = time.monotonic()
    with uart_log.open("wb") as lf, ExitStack() as stack:
        vm = subprocess.Popen(cmd, cwd=run_dir, env=env, stdin=subprocess.DEVNULL,
                              stdout=lf, stderr=subprocess.STDOUT)
        try:
            monitor = connect(qmp_sock, vm, stack)
            _, qmp = clients(monitor, None)
            if verify_nocard_stage2:
                gsock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
                gsock.settimeout(30)
                gsock.connect(str(gdb_sock))
                dbg = stock_boot.Loader1Debugger(stack.enter_context(gsock.makefile("rwb")))
                dbg.cmd("qSupported")
                assert dbg.cmd("Hc-1") == "OK"

                assert dbg.cmd("Z0,08400000,4") == "OK"
                stop1 = dbg.cmd("c")
                assert stop1.startswith("T05"), f"{name}: unexpected stop1 {stop1}"
                regs1 = qmp("human-monitor-command", **{"command-line": "info registers"})
                pc1 = int(re.search(r"PC=([0-9a-f]+)", regs1).group(1), 16)
                assert pc1 == 0x08400000, f"{name}: expected PC=0x08400000, got 0x{pc1:x}"
                assert dbg.cmd("z0,08400000,4") == "OK"

                assert dbg.cmd("Z0,08200004,4") == "OK"
                stop2 = dbg.cmd("c")
                assert stop2.startswith("T05"), f"{name}: unexpected stop2 {stop2}"
                regs2 = qmp("human-monitor-command", **{"command-line": "info registers"})
                pc2 = int(re.search(r"PC=([0-9a-f]+)", regs2).group(1), 16)
                assert pc2 == 0x08200004, f"{name}: expected PC=0x08200004, got 0x{pc2:x}"
                assert dbg.cmd("z0,08200004,4") == "OK"

                assert dbg.cmd("D") == "OK"
                gsock.close()
                print(f"  [GDB] {name}: Stage-2 entered (0x08400000) -> Fail-Safe returned (0x08200004)", flush=True)
            qmp("cont")

            deadline = time.monotonic() + timeout
            saw_uboot = False
            saw_kernel = False
            while time.monotonic() < deadline:
                ub = uart_log.read_bytes()
                if not saw_uboot and b"U-Boot 2019.07" in ub:
                    saw_uboot = True
                    result["uboot_sec"] = round(time.monotonic() - t0, 2)
                    print(f"[{name}] Saw U-Boot 2019.07 (+{result['uboot_sec']}s)", flush=True)
                    if not wait_ui:
                        break
                if not saw_kernel and b"Starting kernel ..." in ub:
                    saw_kernel = True
                    result["kernel_sec"] = round(time.monotonic() - t0, 2)
                    print(f"[{name}] Saw Starting kernel ... (+{result['kernel_sec']}s)", flush=True)
                    if wait_ui:
                        spec_ui = spec_from_file_location("camera_ui", EMU_ROOT / "emulator/tests/camera-ui.py")
                        ui = module_from_spec(spec_ui)
                        spec_ui.loader.exec_module(ui)
                        cam = ui.Camera(None, run_dir, 35)
                        cam.command = qmp
                        if first_setup:
                            ui.complete_first_setup(cam, 120, clock_prompt=False)
                        cam.wait("Camera services ready", lambda: cam.words(0x4150CD510, 1),
                                 lambda w: w == [5], seconds=90)
                        time.sleep(1.0)
                        if out_png is not None:
                            ppm = run_dir / "ui.ppm"
                            qmp("stop")
                            qmp("screendump", filename=str(ppm))
                            ppm_to_png(ppm, out_png)
                            result["screenshot"] = str(out_png)
                        result["total_sec"] = round(time.monotonic() - t0, 2)
                        break
                time.sleep(0.2)
            else:
                raise RuntimeError(f"Timeout waiting for boot in {name}. See {uart_log}")

            if trace_sd:
                tr_txt = trace_log.read_text(errors="replace")
                result["sd_cmds"] = len(re.findall(r"^sdhci_send_command ", tr_txt, re.M))
                result["sd_cmd41_40ff"] = len(
                    re.findall(r"^sdhci_send_command CMD41 ARG\[0x40ff8000\]", tr_txt, re.M)
                )
                result["sd_reads"] = len(re.findall(r"^sdcard_read_block ", tr_txt, re.M))
                result["sd_writes"] = len(re.findall(r"^sdcard_write_block ", tr_txt, re.M))

            qmp("quit")
            vm.wait(timeout=15)
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
    return result


def run_v7_nocard_failsafe_ui() -> None:
    print("\n=== Test 5: loader1-optA-v7-lvf NO-CARD Fail-Safe 4-core cold boot to Camera UI (poisoned Boot ROM) ===")
    r5 = boot_to_ui(
        "optA-v7-nocd-ui",
        OPTA_LVF_BODY,
        None,
        OPTA_WORK / "optA-v7-nocd-failsafe-ui.png",
        snapshot=True,
        wait_ui=True,
        hold_play_lvf=True,
        poison_bootrom=True,
        verify_nocard_stage2=True,
    )
    print(f"  [PASS] optA-v7-lvf no-card Fail-Safe UI: {r5}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["matrix", "optA-ui", "logtest", "nocard-ui", "all"], default="all")
    args = ap.parse_args()

    if args.only in ("matrix", "all"):
        run_button_matrix()

    if args.only in ("optA-ui", "all"):
        print("\n=== Test 2: loader1-optA-v7-lvf normal 4-core cold boot to Camera UI (poisoned Boot ROM) ===")
        r2 = boot_to_ui(
            "optA-v7-lvf-ui",
            OPTA_LVF_BODY,
            WORK / "card-v37.raw" if (WORK / "card-v37.raw").exists() else None,
            OPTA_WORK / "optA-v7-lvf-ui.png",
            snapshot=True,
            wait_ui=True,
            hold_play_lvf=False,
            poison_bootrom=True,
        )
        print(f"  [PASS] optA-v7-lvf cold boot UI: {r2}")

    if args.only in ("logtest", "all"):
        print("\n=== Test 3: FULL E2E v7 SD boot -> SD_LOGTEST.DAT -> /SDTEST.LOG + Camera UI (poisoned Boot ROM) ===")
        card_base = WORK / "card-logtest.raw"
        card_run1 = WORK / "card-logtest-run1.raw"
        card_run2 = WORK / "card-logtest-run2.raw"
        make_single_file_fat32_card(SD_LOGTEST, card_base)
        shutil.copyfile(card_base, card_run1)

        r3 = boot_to_ui(
            "v7-logtest-run1",
            OPTA_LVF_BODY,
            card_run1,
            WORK / "v7-e2e-logtest-ui.png",
            snapshot=False,
            trace_sd=True,
            wait_ui=True,
            hold_play_lvf=True,
            poison_bootrom=True,
        )
        print(f"  [QEMU] {r3}")
        assert r3["sd_cmd41_40ff"] >= 2, (
            f"Expected >=2 ACMD41 ARG[0x40ff8000] (v7 Stage-2 + SD_LOGTEST), got {r3['sd_cmd41_40ff']}"
        )
        assert r3["sd_writes"] >= 1, f"Expected CMD24 sdcard_write_block events, got {r3['sd_writes']}"

        sd_bytes = SD_LOGTEST.read_bytes()
        log1, clus1, next_free1, alloc1 = audit_fat32_card(card_run1, sd_bytes)
        print(f"  [PASS] FAT32 audit run1: clus={clus1}, alloc={alloc1}, next_free={next_free1}, log={log1.strip()!r}")

        print("\n=== Test 4: FULL E2E v7 SD boot second-boot idempotency (poisoned Boot ROM) ===")
        shutil.copyfile(card_run1, card_run2)
        r4 = boot_to_ui(
            "v7-logtest-run2",
            OPTA_LVF_BODY,
            card_run2,
            None,
            snapshot=False,
            trace_sd=True,
            wait_ui=False,
            hold_play_lvf=True,
            poison_bootrom=True,
        )
        print(f"  [QEMU] {r4}")
        assert r4["sd_cmd41_40ff"] >= 2, (
            f"Expected >=2 ACMD41 ARG[0x40ff8000] on run2, got {r4['sd_cmd41_40ff']}"
        )
        assert r4["sd_writes"] >= 1, f"Expected CMD24 sdcard_write_block on run2, got {r4['sd_writes']}"
        log2, clus2, next_free2, alloc2 = audit_fat32_card(card_run2, sd_bytes)
        assert clus2 == clus1, f"Cluster leaked or changed on 2nd boot: {clus1} -> {clus2}"
        assert alloc2 == alloc1, f"Allocated cluster count changed on 2nd boot: {alloc1} -> {alloc2}"
        print(f"  [PASS] FAT32 audit run2: clus={clus2} (unchanged), alloc={alloc2} (unchanged), next_free={next_free2}, log={log2.strip()!r}")

    if args.only in ("nocard-ui", "all"):
        run_v7_nocard_failsafe_ui()

    print("\nALL TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
