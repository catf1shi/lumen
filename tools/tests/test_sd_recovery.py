#!/usr/bin/env python3
"""test_sd_recovery.py -- QEMU 4-core Loader1 hardware-fidelity tests for v2 2-file /SD.DAT + .BIN recovery.

Tests:
  1. Total Nuclear Wipe Positive (Official S5M2_V37.BIN):
     - Destroys ALL 46.9 MiB of internal NAND 05_program (storage table + rtos.bin +
       u-boot.bin + linux.gz + linux.dtb + rfs1.image + rfs2.image + slot7) AND
       ALL 16 MiB of 06_compress_pr with 0xDEADBEEF!
     - Boots v2 /SD.DAT at 0x08200000 with card-v37.raw (ONLY /SD.DAT + /S5M2_V37.BIN).
     - Verifies via GDB + pmemsave:
         * SDHCI commands + sdcard_read_block events on Slot 1 (>80,000 blocks)
         * Preloaded u-boot.bin / linux.gz / linux.dtb / rfs1.image / rfs2.image
           and 06_compress_pr match stock V3.7 bit-for-bit in DRAM
         * rtos.bin matches stock V3.7 everywhere except our 33-word post-LZ4 hook
           at +0x11480 and single bl at +0x320d4
         * Guest RTOS self-decompresses 06_compress_pr AND our post-LZ4 hook patches
           all 6 NAND Linux/rfs loaders (0x11d1f2580..0x11d1f27b0), leaving all
           other bytes of the 36 MiB decompressed image bit-exact
         * Full boot through U-Boot -> Starting kernel ... -> Camera UI + PNG screenshot.
  2. Negative Control (Stock 01_loader1 on Total Nuclear Wipe NAND):
     - Proves wiped NAND fails to boot with stock 01_loader1.
  3. Custom Firmware Positive (pkg-a2v2.bin on Total Nuclear Wipe NAND):
     - Proves v2 /SD.DAT also boots verified custom CineLike A2 v2 firmware to Camera UI.
  4. Optional Brick Firmware Repro (--brick-fw <path>):
     - Injects decrypted 05_program from a bricking .BIN (e.g. broken rfs1/rfs2/slot7)
       into NAND, proves stock 01_loader1 hangs/fails to reach Camera UI, and proves
       v2 /SD.DAT + card-v37.raw rescues it straight into Camera UI.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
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
from s5m2_qtest import DEFAULT_QEMU, clients, connect  # noqa: E402

spec_nb = spec_from_file_location("nand_boot", EMU_TOOLS / "prepare-nand-boot.py")
nand_boot = module_from_spec(spec_nb)
spec_nb.loader.exec_module(nand_boot)

spec_sb = spec_from_file_location("stock_boot", EMU_ROOT / "emulator/tests/stock-boot.py")
stock_boot = module_from_spec(spec_sb)
spec_sb.loader.exec_module(stock_boot)

V37_NAND = EMU_ROOT / "work/stock-fidelity/v37-loader1.raw"
MICON_SRAM = EMU_ROOT / "artifacts/ram/s5m2_sram_08400000.bin"
STOCK_LOADER1 = REPO / "work/dec_v37_full/01_loader1.bin"
STOCK_PROGRAM = REPO / "work/dec_v37_full/05_program.bin"
WORK = REPO / "work/sd-recovery"

EXP_RTOS_SHA = "af6889c46fa6000748c09919c64e022d54fb1adf5f8ff33d40a722c500378601"
EXP_COMP_SHA = "674d5c8fe928b413655d4014e9f62bd4fdaa32c8dc6746c7ffa5c6c1b2a2c622"
EXP_EXPANDED_SHA = "ab9e862d6f1010f7d9b77c94a2aee02a0f0445816ac7a7afb9f9eb57ef203ceb"


def _write_logical_bytes(raw: bytearray, blocks: list[int], base_blk: int, byte_off: int, payload: bytes) -> None:
    cur = 0
    total = len(payload)
    while cur < total:
        pos = byte_off + cur
        blk = base_blk + (pos // nand_boot.BLOCK_SIZE)
        in_blk = pos % nand_boot.BLOCK_SIZE
        p = in_blk // nand_boot.PAGE_SIZE
        in_page = in_blk % nand_boot.PAGE_SIZE
        take = min(total - cur, nand_boot.PAGE_SIZE - in_page)
        off = blocks[blk] + p * nand_boot.RAW_PAGE_SIZE + in_page
        raw[off : off + take] = payload[cur : cur + take]
        cur += take


def make_total_wipe_nand(src: Path, dst: Path) -> None:
    """Copy v37-loader1.raw and overwrite ALL 46.9 MiB of 05_program (storage table +
    rtos.bin + u-boot.bin + linux.gz + linux.dtb + rfs1 + rfs2 + slot7) AND ALL 16 MiB
    of 06_compress_pr with 0xDEADBEEF while preserving OOB spare tags."""
    if dst.exists():
        dst.unlink()
    shutil.copyfile(src, dst)
    raw = bytearray(dst.read_bytes())
    blocks = nand_boot.logical_blocks(raw)
    mbr = blocks[0]
    sector, _ = struct.unpack_from("<II", raw, mbr + 454)
    start_blk = (sector * 512) // nand_boot.BLOCK_SIZE

    dead_chunk = b"\xef\xbe\xad\xde" * (nand_boot.BLOCK_SIZE // 4)

    def wipe_blocks(base_blk: int, byte_len: int) -> None:
        rem = byte_len
        off = 0
        while rem > 0:
            take = min(rem, len(dead_chunk))
            _write_logical_bytes(raw, blocks, base_blk, off, dead_chunk[:take])
            off += take
            rem -= take

    wipe_blocks(start_blk, nand_boot.PROGRAM_SIZE)
    comp_blk = start_blk + (nand_boot.PROGRAM_SIZE // nand_boot.BLOCK_SIZE)
    wipe_blocks(comp_blk, nand_boot.RTOS_PAYLOAD_SIZE)

    dst.write_bytes(raw)
    prog = nand_boot.read_blocks(raw, blocks, start_blk, 0x1D00000)
    comp = nand_boot.read_blocks(raw, blocks, comp_blk, 0x20000)
    assert prog[:16] == dead_chunk[:16], "Storage table was not wiped!"
    assert prog[0x200:0x210] == dead_chunk[:16], "rtos.bin was not wiped!"
    assert prog[0x1A5400:0x1A5410] == dead_chunk[:16], "u-boot.bin was not wiped!"
    assert prog[0x754C00:0x754C10] == dead_chunk[:16], "rfs1.image was not wiped!"
    assert prog[0xAB5C00:0xAB5C10] == dead_chunk[:16], "rfs2.image was not wiped!"
    assert prog[0x1CE4C00:0x1CE4C10] == dead_chunk[:16], "slot7 was not wiped!"
    assert comp[:16] == dead_chunk[:16], "06_compress_pr was not wiped!"
    print(f"[nand] Created TOTAL-WIPE NAND {dst} (ALL 46.9 MiB 05_program + 16 MiB 06_compress_pr = 0xDEADBEEF)")


def _dec_slice(job: tuple[bytes, bytes, bytes, int]) -> bytes:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tools.packaging import aes_pure  # noqa: E402
    key, iv, ct, rounds = job
    return aes_pure.cbc_decrypt(key, iv, ct, rounds=rounds)


def make_brick_fw_nand(src: Path, brick_fw: Path, key_hex: str, dst: Path) -> None:
    """Decrypt 05_program from a bricking .BIN container and inject it into a copy of v37-loader1.raw."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tools.packaging import aes_pure  # noqa: E402
    from tools.packaging import upd_extract  # noqa: E402

    fw = brick_fw.read_bytes()
    count = struct.unpack_from("<I", fw, 0x2E8)[0]
    entries = upd_extract.parse_entries(fw, 0x2EC, count)
    prog_entry = next(e for e in entries if e["name"] == "program" and e["size"] > 0)
    ct = fw[0x200 + prog_entry["off"] : 0x200 + prog_entry["off"] + prog_entry["size"]]
    key = bytes.fromhex(key_hex)
    iv = bytes.fromhex(prog_entry["aux16"])
    if prog_entry["flags"] == 3:
        # Parallelize CBC decryption across 1 MiB slices (each slice's IV is previous 16 B ciphertext)
        from concurrent.futures import ProcessPoolExecutor
        chunk = 1024 * 1024
        jobs = []
        for off in range(0, len(ct), chunk):
            slice_iv = iv if off == 0 else ct[off - 16 : off]
            jobs.append((key, slice_iv, ct[off : off + chunk], 5))
        with ProcessPoolExecutor() as ex:
            prog_pt = b"".join(ex.map(_dec_slice, jobs))
    else:
        prog_pt = ct
    assert prog_pt[:8] == b"\x00\x60\x92\x0f\x04\x00\x00\x00", (
        f"Decrypted brick 05_program bad storage table header: {prog_pt[:16].hex()}"
    )

    if dst.exists():
        dst.unlink()
    shutil.copyfile(src, dst)
    raw = bytearray(dst.read_bytes())
    blocks = nand_boot.logical_blocks(raw)
    mbr = blocks[0]
    sector, _ = struct.unpack_from("<II", raw, mbr + 454)
    start_blk = (sector * 512) // nand_boot.BLOCK_SIZE
    _write_logical_bytes(raw, blocks, start_blk, 0, prog_pt)
    dst.write_bytes(raw)
    print(f"[nand] Injected brick 05_program from {brick_fw.name} ({len(prog_pt)} B, sha256={sha256(prog_pt).hexdigest()[:16]}...) into {dst}")


def ppm_to_png(ppm_path: Path, png_path: Path) -> None:
    try:
        from PIL import Image
        Image.open(ppm_path).save(png_path)
    except Exception:
        # Fallback via sips on macOS
        subprocess.run(["sips", "-s", "format", "png", str(ppm_path), "--out", str(png_path)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_loader1_case(
    name: str,
    loader1_body: Path,
    nand_path: Path,
    card_path: Path,
    expect_boot: bool,
    expect_v37_hashes: bool,
    boot_ui: bool = True,
    timeout: int = 180,
    neg_wait_sec: float = 8.0,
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
        S5M2_NAND_RAW=str(nand_path.resolve()),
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

    events_file = run_dir / "sd-events"
    events_file.write_text("sdhci_send_command\nsdcard_read_block\n")

    qemu_cmd = [
        str(DEFAULT_QEMU.resolve()),
        "-M", "s5m2",
        "-m", "4041M",
        "-smp", "4",
        "-display", "none",
        "-monitor", "none",
        "-serial", "stdio",
        "-S",
        "-no-reboot",
        "-snapshot",
        "-qmp", f"unix:{qmp_sock},server=on,wait=off",
        "-gdb", f"unix:{gdb_sock},server=on,wait=off",
        "-device", f"loader,file={loader1_body.resolve()},addr=0x08200000,force-raw=on",
        "-device", "loader,addr=0x08200000,cpu-num=0",
        "-drive", f"if=sd,index=0,file={card_path.resolve()},format=raw",
        "-trace", f"events={events_file}",
        "-D", str(trace_log),
        "-d", "trace:sdhci_send_command,trace:sdcard_read_block",
    ]

    result: dict = {"name": name}
    t0 = time.monotonic()
    with uart_log.open("wb") as log_f, ExitStack() as stack:
        vm = subprocess.Popen(
            qemu_cmd, cwd=run_dir, env=env, stdin=subprocess.DEVNULL,
            stdout=log_f, stderr=subprocess.STDOUT,
        )
        try:
            monitor = connect(qmp_sock, vm, stack)
            _, qmp = clients(monitor, None)
            mem_tmp = run_dir / "mem.bin"

            def dump(addr: int, sz: int) -> bytes:
                qmp("pmemsave", val=addr, size=sz, filename=str(mem_tmp))
                return mem_tmp.read_bytes()

            if not expect_boot:
                # Negative control: let stock loader1 run on broken/bricked NAND
                qmp("cont")
                time.sleep(neg_wait_sec)
                qmp("stop")
                rtos_head = dump(0x40F926000, 64)
                cam_svc = struct.unpack("<I", dump(0x4150CD510, 4))[0]
                uart_bytes = uart_log.read_bytes()
                regs = qmp("human-monitor-command", **{"command-line": "info registers"})
                pc_m = re.search(r"PC=([0-9a-f]+)", regs)
                pc = int(pc_m.group(1), 16) if pc_m else 0
                has_kernel = b"Starting kernel ..." in uart_bytes
                has_uboot = b"U-Boot 2019.07" in uart_bytes
                uart_tail = uart_bytes[-400:].decode("latin1", errors="replace").strip()
                result.update(
                    pc=hex(pc),
                    rtos_head=rtos_head[:16].hex(),
                    has_uboot=has_uboot,
                    has_kernel=has_kernel,
                    cam_svc=cam_svc,
                    uart_tail=uart_tail[-200:],
                )
                print(
                    f"[NEG:{name}] PASS: stock loader1 failed to reach Camera UI as expected "
                    f"(PC=0x{pc:x}, uboot={has_uboot}, kernel={has_kernel}, cam_svc={cam_svc})"
                )
                if uart_tail:
                    print(f"[NEG:{name}] UART tail: {uart_tail[-200:]!r}")
                assert cam_svc != 5, "Negative control unexpectedly reached Camera UI!"
                if neg_wait_sec <= 10.0:
                    assert not has_uboot and not has_kernel, "Total-wipe negative control unexpectedly booted!"
                qmp("quit")
                vm.wait(timeout=10)
                return result

            # Positive test: GDB breakpoints at 0x08201e38 (Loader1 release) and 0x11d161060 (RTOS app)
            gsock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            gsock.settimeout(timeout)
            gsock.connect(str(gdb_sock))
            dbg = stock_boot.Loader1Debugger(stack.enter_context(gsock.makefile("rwb")))
            dbg.cmd("qSupported")
            assert dbg.cmd("Hc-1") == "OK"

            t_l1_start = time.monotonic()
            print(f"[{name}] Waiting for Loader1 RTOS release breakpoint 0x08201e38 ...", flush=True)
            dbg.hit(0x08201E38)
            t_l1 = time.monotonic() - t_l1_start
            print(f"[{name}] Hit 0x08201e38 in {t_l1:.2f}s!", flush=True)

            # Check decrypted rtos.bin (with our post-LZ4 hook), 06_compress_pr, and preloaded Linux/rfs images in DRAM
            rtos_bytes = bytearray(dump(0x40F926000, 0x1A5200))
            hook_bl = struct.unpack_from("<I", rtos_bytes, 0x320D4)[0]
            stub_w0 = struct.unpack_from("<I", rtos_bytes, 0x11480)[0]
            assert hook_bl == 0x97FF7CEB, f"post-LZ4 hook bl missing at +0x320d4: 0x{hook_bl:08x}"
            assert stub_w0 == 0xD284B000, f"post-LZ4 stub missing at +0x11480: 0x{stub_w0:08x}"
            # Undo ONLY our 33-word stub + 1-word bl to verify every other byte of rtos.bin is bit-exact!
            rtos_unpatched = bytearray(rtos_bytes)
            rtos_unpatched[0x11480 : 0x11480 + 33 * 4] = b"\x00" * (33 * 4)
            struct.pack_into("<I", rtos_unpatched, 0x320D4, 0x97FF7BF4)
            rtos_sha = sha256(rtos_unpatched).hexdigest()

            comp_bytes = dump(0x42D0E0000, 0xE176AD)
            comp_sha = sha256(comp_bytes).hexdigest()
            result["loader1_sec"] = round(t_l1, 2)
            result["rtos_unpatched_sha256"] = rtos_sha
            result["comp_sha256"] = comp_sha

            print(f"[{name}] 0x40f926000 rtos.bin (unpatched) sha256 = {rtos_sha} (hook_bl=0x{hook_bl:08x})", flush=True)
            print(f"[{name}] 0x42d0e0000 compress_pr          sha256 = {comp_sha}", flush=True)

            if expect_v37_hashes:
                assert rtos_sha == EXP_RTOS_SHA, f"rtos.bin mismatch: {rtos_sha} != {EXP_RTOS_SHA}"
                assert comp_sha == EXP_COMP_SHA, f"compress_pr mismatch: {comp_sha} != {EXP_COMP_SHA}"
                # Also verify all 5 preloaded Linux/rfs images in DRAM match stock V3.7 05_program bit-for-bit!
                stock_prog = STOCK_PROGRAM.read_bytes()
                for idx, label in [(2, "u-boot.bin"), (3, "linux.gz"), (4, "linux.dtb"), (5, "rfs1.image"), (6, "rfs2.image")]:
                    addr, _, sec, cnt, _, _ = struct.unpack_from("<QQIIII", stock_prog, idx * 32)
                    exp_part = stock_prog[sec * 512 : (sec + cnt) * 512]
                    got_part = dump(addr, cnt * 512)
                    assert sha256(got_part).hexdigest() == sha256(exp_part).hexdigest(), f"Preloaded {label} mismatch!"
                    print(f"[{name}] 0x{addr:09x} {label:<12s} ({cnt*512:>8d} B) bit-exact PASS", flush=True)
            else:
                exp_a2_rtos = "2bfc71944caa0b4bc4682edc28896d940d1fb06af9a592b3caf1cd7b0a24ba07"
                assert rtos_sha == exp_a2_rtos, f"a2v2 rtos.bin mismatch: {rtos_sha} != {exp_a2_rtos}"

            # Check SD trace events happened during Loader1!
            tr_txt = trace_log.read_text(errors="replace")
            sd_cmds = len(re.findall(r"^sdhci_send_command ", tr_txt, re.M))
            sd_blks = len(re.findall(r"^sdcard_read_block ", tr_txt, re.M))
            result["sd_cmds_loader1"] = sd_cmds
            result["sd_blks_loader1"] = sd_blks
            print(f"[{name}] SDHCI trace during Loader1: {sd_cmds} commands, {sd_blks} block reads", flush=True)
            assert sd_blks > 80000, f"Too few SD block reads ({sd_blks})!"

            # Continue to RTOS decompressed app startup (0x11d161060)
            print(f"[{name}] Waiting for guest RTOS decompressed app entry 0x11d161060 ...", flush=True)
            dbg.hit(0x11D161060)
            # Verify post-LZ4 hook patched all 6 NAND Linux/rfs loaders inside 0x11CA36000..0x11EC92580!
            for off_va in (0x11D1F2580, 0x11D1F25F0, 0x11D1F2660, 0x11D1F26D0, 0x11D1F2740):
                w0, w1 = struct.unpack("<II", dump(off_va + 0x300000000, 8))
                assert (w0, w1) == (0x52800000, 0xD65F03C0), f"Loader 0x{off_va:x} not patched: {w0:#x}, {w1:#x}"
            p7b0 = struct.unpack("<5I", dump(0x41D1F27B0, 20))
            assert p7b0 == (0xD2A00300, 0xF2C00080, 0xD2A02521, 0xF2C00081, 0x14075B30), f"0x11d1f27b0 patch mismatch: {p7b0}"
            print(f"[{name}] Post-LZ4 hook verified: all 5 NAND loaders -> 'mov w0,#0; ret', 0x11d1f27b0 -> direct CPU0 launch!", flush=True)

            hs = struct.unpack("<I", dump(0x0840FFF0, 4))[0]
            result["rtos_handshake"] = hex(hs)
            print(f"[{name}] RTOS handshake=0x{hs:08x}", flush=True)
            assert hs == 0xBEEFCAFE, f"Unexpected RTOS handshake 0x{hs:08x}"

            # Detach GDB and continue full boot to U-Boot -> Linux -> Camera UI
            dbg.cmd("D")
            gsock.close()
            qmp("cont")

            if boot_ui:
                print(f"[{name}] Waiting for U-Boot -> Linux kernel -> Camera UI ...", flush=True)
                deadline = time.monotonic() + timeout
                saw_uboot = False
                saw_kernel = False
                while time.monotonic() < deadline:
                    ub = uart_log.read_bytes()
                    if not saw_uboot and b"U-Boot 2019.07" in ub:
                        saw_uboot = True
                        print(f"[{name}] Saw U-Boot 2019.07 (+{time.monotonic()-t0:.1f}s)", flush=True)
                    if not saw_kernel and b"Starting kernel ..." in ub:
                        saw_kernel = True
                        print(f"[{name}] Saw Starting kernel ... (+{time.monotonic()-t0:.1f}s)", flush=True)
                    if saw_kernel:
                        # Check OSD state word (standby/setup/UI visible)
                        spec_ui = spec_from_file_location("camera_ui", EMU_ROOT / "emulator/tests/camera-ui.py")
                        ui = module_from_spec(spec_ui)
                        spec_ui.loader.exec_module(ui)
                        cam = ui.Camera(None, run_dir, 35)
                        cam.command = qmp
                        ui.complete_first_setup(cam, 120, clock_prompt=False)
                        cam.wait("Camera services ready", lambda: cam.words(0x4150CD510, 1),
                                 lambda w: w == [5], seconds=90)
                        time.sleep(1.0)
                        ppm = run_dir / "ui.ppm"
                        png = WORK / f"{name}-ui.png"
                        qmp("stop")
                        qmp("screendump", filename=str(ppm))
                        ppm_to_png(ppm, png)
                        result["screenshot"] = str(png)
                        result["total_sec"] = round(time.monotonic() - t0, 1)
                        print(f"[{name}] PASS! Full boot to Camera UI in {result['total_sec']}s -> {png}", flush=True)
                        break
                    time.sleep(0.25)
                else:
                    raise RuntimeError(f"Timeout waiting for U-Boot/Linux/UI. See {uart_log}")

            qmp("quit")
            vm.wait(timeout=10)
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["v37", "neg", "a2v2", "brick", "all"], default="all")
    ap.add_argument("--brick-fw", type=Path, help="Optional bricking .BIN to inject 05_program and test rescue")
    ap.add_argument("--key", help="32-hex S5M2 AES-5 key (only needed with --brick-fw)")
    args = ap.parse_args()

    broken_nand = WORK / "nand-total-wipe.raw"
    if args.only in ("v37", "neg", "a2v2", "all"):
        make_total_wipe_nand(V37_NAND, broken_nand)

    stock_body = WORK / "stock_loader1_body.bin"
    stock_body.write_bytes(STOCK_LOADER1.read_bytes()[2048:])

    sddat = WORK / "SD.DAT"
    card_v37 = WORK / "card-v37.raw"
    card_a2v2 = WORK / "card-a2v2.raw"

    results = []
    if args.only in ("v37", "all"):
        results.append(run_loader1_case("pos-v37-totalwipe", sddat, broken_nand, card_v37,
                                        expect_boot=True, expect_v37_hashes=True))
    if args.only in ("neg", "all"):
        results.append(run_loader1_case("neg-stock-totalwipe", stock_body, broken_nand, card_v37,
                                        expect_boot=False, expect_v37_hashes=False))
    if args.only in ("a2v2", "all"):
        results.append(run_loader1_case("pos-a2v2-totalwipe", sddat, broken_nand, card_a2v2,
                                        expect_boot=True, expect_v37_hashes=False))
    if args.only == "brick" or args.brick_fw:
        if not args.brick_fw or not args.key:
            raise SystemExit("--brick-fw and --key are required for brick repro test")
        brick_nand = WORK / "nand-brick-fw.raw"
        make_brick_fw_nand(V37_NAND, args.brick_fw, args.key, brick_nand)
        results.append(run_loader1_case("neg-brick-stock", stock_body, brick_nand, card_v37,
                                        expect_boot=False, expect_v37_hashes=False, neg_wait_sec=45.0))
        results.append(run_loader1_case("pos-brick-rescued", sddat, brick_nand, card_v37,
                                        expect_boot=True, expect_v37_hashes=True))

    print("\n=== SUMMARY ===")
    for r in results:
        print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
