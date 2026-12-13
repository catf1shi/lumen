#!/usr/bin/env python3
"""mods/verify_qemu.py -- Unified QEMU official-updater install + NAND guard + full-feature cold-boot regression runner.

Subcommands:
  install   : Flash package via official Panasonic Firmware Update menu in QEMU, then run tools/guards/nand_boot_guard.py.
  coldboot  : Cold-boot installed NAND and run ALL registered features' UI regression checks with screenshots
              (CineLike A2 in Photo + Video + Live View AND MP4 Lite 4K 59.94p + 3.8K 29.97p toggle).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util as ilu
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DUAL_SCENARIOS = ("dual-format", "dual-format-existing", "dual-format-longname")
# Appended v9 fields option_open and option_cursor (layout checked by the C host test).
OSD_OPTION_STATE_PA = 0x402C00000 + 67288


def find_emulator_dir(explicit: Path | None) -> Path:
    candidates = [p for p in (explicit, ROOT / "s5m2-emulator") if p is not None]
    for c in candidates:
        if (c / "emulator/run.sh").is_file():
            return c.resolve()
    raise SystemExit("Cannot find s5m2-emulator/emulator/run.sh; pass --emulator-dir <path>")


class UnixRSP:
    def __init__(self, path: Path | socket.socket, timeout: float = 20):
        self.s = path if isinstance(path, socket.socket) else socket.socket(socket.AF_UNIX)
        self.s.settimeout(timeout)
        if not isinstance(path, socket.socket):
            self.s.connect(str(path))
        try:
            self.s.settimeout(0.5)
            self.s.recv(4096)
        except Exception:
            pass
        self.s.settimeout(timeout)

    def cmd(self, p: str) -> str:
        c = sum(p.encode()) & 0xFF
        self.s.sendall(f"${p}#{c:02x}".encode())
        while True:
            ch = self.s.recv(1)
            if ch in (b"+", b"$"):
                break
        buf = b""
        if ch != b"$":
            while self.s.recv(1) != b"$":
                pass
        while True:
            b = self.s.recv(1)
            if b == b"#":
                self.s.recv(2)
                break
            buf += b
        self.s.sendall(b"+")
        return buf.decode("latin1")

    def write_half(self, pa: int, val: int) -> str:
        assert self.cmd("Qqemu.PhyMemMode:1") == "OK"
        return self.cmd(f"M{pa:x},2:{struct.pack('<H', val).hex()}")

    def write_u8(self, pa: int, val: int) -> str:
        assert self.cmd("Qqemu.PhyMemMode:1") == "OK"
        return self.cmd(f"M{pa:x},1:{struct.pack('<B', val).hex()}")

    def read_half(self, pa: int) -> str:
        return self.cmd(f"m{pa:x},2")

    def close(self) -> None:
        self.s.close()


def _load_emu_helpers(emu_dir: Path):
    sys.path.insert(0, str(emu_dir / "emulator/tools"))
    from camera_menu import CATEGORIES, CYAN, ITEMS, PAGES, CameraMenu, Screen
    cu = SourceFileLoader("cui", str(emu_dir / "emulator/tests/camera-ui.py")).load_module()
    return cu, CameraMenu, Screen, CATEGORIES, ITEMS, PAGES, CYAN


def _ppm_to_png(ppm: Path) -> Path:
    png = ppm.with_suffix(".png")
    subprocess.run(["sips", "-s", "format", "png", str(ppm), "--out", str(png)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return png


def _shot(cam, out: Path, name: str) -> Path:
    ppm = out / f"{name}.ppm"
    cam.command("screendump", filename=str(ppm), format="ppm")
    time.sleep(0.25)
    png = _ppm_to_png(ppm)
    print(f"  [shot] {png.name} (osd={cam.osd()[:4]})", flush=True)
    return png


def _shot_nonblank(cam, out: Path, name: str, min_nz: int = 300, attempts: int = 6) -> Path:
    png = None
    for idx in range(attempts):
        png = _shot(cam, out, name)
        ppm_raw = png.with_suffix(".ppm").read_bytes()
        hdr_end = ppm_raw.find(b"\n255\n")
        pix = ppm_raw[hdr_end + 5:] if hdr_end >= 0 else ppm_raw
        nz = sum(1 for b in pix[::12] if b > 4)
        if nz >= min_nz:
            return png
        print(f"  [shot-retry] {png.name} attempt {idx + 1}/{attempts} nz={nz} < {min_nz}", flush=True)
        time.sleep(0.4)
    return png


def _tap_wait(cam, menu, out: Path, key: str, min_wait: float = 1.0, max_wait: float = 5.0) -> bool:
    tmp_ppm = out / "_poll.ppm"
    cam.command("screendump", filename=str(tmp_ppm), format="ppm")
    before = tmp_ppm.read_bytes()
    menu.tap(key)
    time.sleep(min_wait)
    dl = time.monotonic() + max_wait
    while time.monotonic() < dl:
        cam.command("screendump", filename=str(tmp_ppm), format="ppm")
        if tmp_ppm.read_bytes() != before:
            return True
        time.sleep(0.35)
    return False


def _short_tap_wait(cam, out: Path, key: str, hold_s: float = 0.04,
                    min_wait: float = 1.0, max_wait: float = 4.0) -> bool:
    tmp_ppm = out / "_poll.ppm"
    cam.command("screendump", filename=str(tmp_ppm), format="ppm")
    before = tmp_ppm.read_bytes()
    cam.command("input-send-event", events=[{
        "type": "key", "data": {"key": {"type": "qcode", "data": key}, "down": True},
    }])
    time.sleep(hold_s)
    cam.command("input-send-event", events=[{
        "type": "key", "data": {"key": {"type": "qcode", "data": key}, "down": False},
    }])
    time.sleep(min_wait)
    dl = time.monotonic() + max_wait
    while time.monotonic() < dl:
        cam.command("screendump", filename=str(tmp_ppm), format="ppm")
        if tmp_ppm.read_bytes() != before:
            return True
        time.sleep(0.35)
    return False


def _stop_qemu(p: subprocess.Popen, cam) -> None:
    try:
        if cam is not None:
            cam.command("quit")
            time.sleep(2)
    except Exception:
        pass
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
    except Exception:
        p.terminate()
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except Exception:
            p.kill()
        p.wait()


def cmd_install(args) -> int:
    emu_dir = find_emulator_dir(args.emulator_dir)
    cu, CameraMenu, Screen, _, _, _, _ = _load_emu_helpers(emu_dir)

    out_rel = args.out_dir
    out = out_rel.resolve()
    work = out / "work"
    tmpdir = out / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    tmpdir.mkdir(parents=True, exist_ok=True)

    nand = work / "nand.raw"
    card_copy = work / "card.raw"
    shutil.copyfile(args.base_nand, nand)
    shutil.copyfile(args.card, card_copy)

    qmp_rel = out_rel / "q.sock"
    gdb_rel = out_rel / "g.sock"
    for s in (qmp_rel, gdb_rel):
        if s.exists():
            s.unlink()

    boot_args = [] if getattr(args, "host_boot", False) else ["--boot-from-nand"]
    cmd = [
        str(emu_dir / "emulator/run.sh"), "--camera-ui", "--display", "none",
        *boot_args, "--nand-raw", str(nand),
        "--sd-image", str(card_copy), "--nand-writeback",
        "--qemu-args", "-monitor", "none",
        "-qmp", f"unix:{qmp_rel},server=on,wait=off",
        "-gdb", f"unix:{gdb_rel},server=on,wait=off",
    ]
    env = dict(os.environ, S5M2_TIMEOUT="0", S5M2_LOG=str(out / "uart.log"), TMPDIR=str(tmpdir))
    # Opt-in only: the verification gate wants the base NAND to carry the *stock* RTOS
    # block.  Set --allow-custom-base-block when deliberately starting from a NAND that
    # already contains a modified compress_pr (e.g. a previous experiment's image).
    if args.allow_custom_base_block and not args.host_boot:
        env["S5M2_ALLOW_CUSTOM_BLOCK"] = "1"
    rtc_offset = os.environ.get("S5M2_RTC_OFFSET")
    if rtc_offset:
        env["S5M2_RTC_OFFSET"] = rtc_offset

    def wait_osd(cam, pred, seconds):
        dl = time.monotonic() + seconds
        while time.monotonic() < dl:
            w = cam.osd()
            if pred(w):
                return w
            time.sleep(0.5)
        return None

    cam = None
    qlog = out / "qemu.log"
    with qlog.open("wb") as log:
        p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(20)
                dl = time.monotonic() + 300
                while True:
                    if p.poll() is not None:
                        raise RuntimeError(f"QEMU exited early ({p.returncode})")
                    try:
                        sock.connect(str(qmp_rel))
                        break
                    except (FileNotFoundError, ConnectionRefusedError):
                        if time.monotonic() > dl:
                            raise
                        time.sleep(0.25)
                with sock.makefile("rwb", buffering=0) as st:
                    st.readline()
                    cam = cu.Camera(st, out, 35)
                    cam.command("qmp_capabilities")
                    # Wait until the RTOS has painted its first OSD before driving the
                    # first-run dialogs; starting earlier makes complete_first_setup
                    # mis-detect the screen and time out on "00-time-zone-prompt".
                    wait_osd(cam, lambda w: any(w), 180)
                    time.sleep(2)
                    try:
                        cu.complete_first_setup(cam, 300)
                    except Exception as e:
                        print("setup:", e, flush=True)
                    menu = CameraMenu(cam.command, out / "current.ppm")
                    menu.wait(Screen.startup, 120)
                    focus = None
                    for _ in range(4):
                        menu.tap("ret")
                        time.sleep(1.8)
                        focus = menu.wait(Screen.focus, 4)
                        if focus:
                            break
                    r = UnixRSP(gdb_rel)
                    print("policy write:", r.write_half(0x40F88801A, 1), flush=True)
                    print("policy read:", r.read_half(0x40F88801A), flush=True)
                    try:
                        r.cmd("D")
                    except Exception:
                        pass
                    time.sleep(1.0)
                    r.close()

                    if focus is None or focus[0] != "category":
                        focus = menu.change("left", Screen.focus, focus, "to cat")
                    menu.move(Screen.focus, focus, ("category", 3), "Setup")
                    menu.move(Screen.focus, ("category", 3), ("page", 6), "Others 1")
                    menu.move(Screen.focus, ("page", 6), ("item", 6), "Firmware Version")
                    for _ in range(3):
                        menu.tap("ret")
                        w = wait_osd(cam, lambda w: w[2] == 16, 5)
                        if w is not None:
                            print("version page:", w, flush=True)
                            break
                    assert w is not None, "Firmware Version page not reached"
                    time.sleep(1.5)
                    _shot(cam, out, "01-firmware-version")
                    w = None
                    for attempt in range(2):
                        menu.tap("ret")
                        w = wait_osd(cam, lambda w: w[2] == 24578, 35)
                        if w is not None:
                            break
                        print(f"retry ret on version page ({attempt+1})", flush=True)
                    assert w is not None, "No Start update dialog!"
                    _shot(cam, out, "02-start-update")
                    menu.tap("left")
                    time.sleep(0.6)
                    init_mtime = nand.stat().st_mtime
                    menu.tap("ret")
                    time.sleep(1.0)
                    t0 = time.time()
                    wrote = False
                    while time.time() - t0 < args.timeout:
                        time.sleep(3)
                        qtxt = qlog.read_text(errors="replace")
                        changed = nand.stat().st_mtime != init_mtime
                        print(f"[{time.time()-t0:6.1f}s] nand_changed={changed} poll={p.poll()}", flush=True)
                        if "power cycle after NAND update" in qtxt or changed:
                            time.sleep(5)
                            print("NAND update & power cycle detected!", flush=True)
                            wrote = True
                            break
                    assert wrote, "NAND update timeout!"
        finally:
            _stop_qemu(p, cam)

    # Post-install NAND boot guard
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.guards import nand_boot_guard as nbg

    def _emu_mod():
        emu_tools = emu_dir / "emulator/tools"
        sys.path.insert(0, str(emu_tools))
        spec = ilu.spec_from_file_location("pnb", emu_tools / "prepare-nand-boot.py")
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    nbg._nand_module = _emu_mod
    guard_args = [
        "--stock", str(args.stock),
        "--package", str(args.package),
        "--before", str(args.base_nand),
        "--after", str(nand),
    ]
    if args.real_hardware:
        guard_args.append("--real-hardware")
    return nbg.main(guard_args)


# S5 V3.7 file offsets. Compare the active branch and decoded target with the
# installed cave, then reread the displaced instruction after the Core rolls back.
PS_ISP_SITES = {
    0x8104E4: 0x39473A60, 0x80DF00: 0x39473A60, 0x80E430: 0x39473A60,
    0x984708: 0x51002822, 0x7FC0A4: 0x394022A0, 0x984060: 0x12001C21,
    0x7E13D0: 0x39402721, 0x7E4D44: 0xB94A7701,
    0x7EBEB4: 0x394026C0, 0x7FB540: 0x394026A1,
    0x4B1018: 0x71008C1F, 0x2F7210: 0x51002822,
}

def check_ps_isp(cam, out, records=None):
    base = 0x11CA36000
    def read(va, size, label):
        target = out / f"_isp_{label}.bin"
        cam.command("pmemsave", val=va + 0x300000000, size=size, filename=str(target))
        return target.read_bytes()

    caves = {}
    for off, stock in PS_ISP_SITES.items():
        va = base + off
        word, = cam.words(va + 0x300000000, 1)
        if records is None:
            assert word == stock, f"ISP rollback at {off:#x}: {word:#010x}"
            continue
        assert word >> 26 == 5, f"ISP hook at {off:#x}: {word:#010x}"
        delta = ((word & 0x3ffffff) ^ 0x2000000) - 0x2000000
        caves[off] = va + delta * 4
    if records is None:
        return

    def cave_word(site, offset):
        return cam.words(caves[site] + offset + 0x300000000, 1)[0]

    checks = {
        0x8104E4: (0x40, 0xB8607A20), 0x80DF00: (0x10, 0x38606A30),
        0x80E430: (0x5C, 0xB913E730), 0x984708: (0x2C, 0x52800002),
        0x7FC0A4: (28, 0x528001E0), 0x984060: (20, 0xF9400042),
        0x4B1018: (0x34, 0x79400620), 0x2F7210: (0x28, 0x2A1003E0),
    }
    for site in (0x7E13D0, 0x7E4D44, 0x7EBEB4, 0x7FB540):
        checks[site] = (32, PS_ISP_SITES[site])
    for site, (offset, expected) in checks.items():
        assert cave_word(site, offset) == expected, f"unexpected active ISP cave at {site:#x}+{offset:#x}"
    assert cave_word(0x984708, 0x28) == 0x52800020

    def pointer(site, offset):
        return struct.unpack("<Q", read(caves[site] + offset, 8, f"{site:x}_{offset:x}"))[0]

    cubes = pointer(0x8104E4, 0x58)
    keys = pointer(0x8104E4, 0x50)
    logs = pointer(0x80DF00, 0x28)
    blacks = pointer(0x80E430, 0x68)
    tones = pointer(0x4B1018, 0x70)
    sync = pointer(0x984060, 32)
    vlog = pointer(0x984708, 0x38)
    exp = pointer(0x2F7210, 0x30)
    assert int.from_bytes(read(sync, 8, "sync"), "little") == 0x4A0019400
    assert int.from_bytes(read(vlog, 8, "vlog"), "little") == 1 << 31
    assert read(blacks + 2 * 0x10, 2, "d2_black") == bytes(2)
    for idx, (name, va, size) in enumerate(records[2:]):
        color = 20 + idx
        a2 = name == "CINEA2.LMD"
        sid = 0x1D if a2 else 0x1F
        assert read(exp + 2 * sid, 2, f"ev{sid}") == struct.pack("<H", 256 if a2 else 555)
        assert struct.unpack("<HH", read(tones + 8 * idx, 4, f"tone{sid}")) == (1 if a2 else 2, color)
        cube, = struct.unpack("<Q", read(cubes + 8 * color, 8, f"cube{sid}"))
        assert va <= cube and cube + 0xE64C <= va + size, f"{name}: cube outside image"
        digest = hashlib.sha256(read(cube, 0xE64C, f"lut{sid}")).hexdigest()[:12]
        key, = struct.unpack("<I", read(keys + 4 * color, 4, f"key{sid}"))
        assert (key, digest) == ((0x10013, "bfc347ad8343") if a2 else (0x10014, "3d8d19f52733"))
        assert read(logs + color, 1, f"log{sid}") == bytes([int(not a2)])
        assert read(blacks + 2 * color, 2, f"black{sid}") == struct.pack("<H", 16 if a2 else 95)
        print(f"  [ISP] {name} color={color:#x} key={key:#x} cube={cube:#x} SHA256[:12]={digest}", flush=True)


def observe_ps_records(cam, out, expected_key):
    # The same ring base literal is loaded by the V3.7 producer (+0x7ED87C)
    # and consumer (+0x7ED4B8). Snapshot once so all fields share one instant.
    base, stride, count = 0x110C83000, 0x9A00, 0x109
    path = out / f"_isp_ring_{expected_key:x}.bin"
    cam.command("pmemsave", val=base + 0x300000000, size=stride * count, filename=str(path))
    data = path.read_bytes()
    assert len(data) == count * stride
    samples = []
    for slot in range(count):
        rec = slot * stride + 0x6898
        if not data[rec]:
            continue
        key, = struct.unpack_from("<I", data, rec + 0x110)
        planes = struct.unpack_from("<3Q", data, rec + 0x70)
        mode, black = struct.unpack_from("<II", data, rec + 0x14C0)
        samples.append((slot, key, *planes, mode, black, data[rec + 0x68], data[rec + 0x69]))
    with (out / f"isp-records-{expected_key:x}.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("slot", "cache_id", "plane0", "plane1", "plane2", "mode", "black", "update", "bank"))
        writer.writerows(samples)
    custom = [row for row in samples if row[1] in (0x10013, 0x10014)]
    print(f"  [ISP] producer ring valid={len(samples)} custom={len(custom)}", flush=True)
    assert any(row[1] == expected_key for row in custom), f"no ISP producer record for {expected_key:#x}"
    verified = set()
    for _, key, first, second, third, mode, black, update, bank in custom:
        assert second == first + 0x4CC4 and third == second + 0x4CC4
        assert (mode, black) == (2, 16 if key == 0x10013 else 95)
        if (key, first) not in verified:
            lut = out / f"_isp_output_lut_{key:x}_{first:x}.bin"
            cam.command("pmemsave", val=first + 0x300000000, size=0xE64C, filename=str(lut))
            digest = hashlib.sha256(lut.read_bytes()).hexdigest()[:12]
            assert digest == ("bfc347ad8343" if key == 0x10013 else "3d8d19f52733")
            print(f"  [ISP] record key={key:#x} planes={first:#x}/{second:#x}/{third:#x} "
                  f"mode={mode} black={black} hash={digest}", flush=True)
            verified.add((key, first))


def check_shutter_pcm(cam, out: Path, raw_path: Path, powered_off: bool) -> None:
    """Check the actual firmware playback storage and both chained hook sites."""
    raw = raw_path.read_bytes()
    assert 0 < len(raw) <= 65536 and len(raw) % 4 == 0, "invalid shutter fixture"
    assert any(raw), "a non-silent test clip is required for readback"
    padded = raw + bytes(-len(raw) % 2048)
    both = padded + b"".join(padded[i:i+4] * 2 for i in range(0, len(padded), 4))
    target = out / ("shutter-cleared.raw" if powered_off else "shutter-playback.raw")
    cam.command("pmemsave", val=0x415CB8700, size=len(both), filename=str(target))
    assert target.read_bytes() == (bytes(len(both)) if powered_off else both), target
    for pa, orig, branch in [(0x41CE1AC20, 0x940002B8, 0x25),
                             (0x41CE1B860, 0xA9BA53F3, 0x05)]:
        word = out / f"shutter-{pa:x}.bin"
        cam.command("pmemsave", val=pa, size=4, filename=str(word))
        insn = int.from_bytes(word.read_bytes(), "little")
        assert (insn == orig if powered_off else insn != orig and insn >> 26 == branch), hex(pa)
    print(f"  [SHUTTER] playback buffers and hook words verified, powered_off={powered_off}",
          flush=True)


class LumenProbe:
    """QMP button input, S5UI telemetry and real LCD frames. No guest writes."""

    UI = 0x402C00000
    # v11 enum ui_screen. Mount IDs are offsets in the sorted tree of
    # this SD fixture, independent of L3 load order and translated text.
    MODULES, GUARD, STATUS = 4, 5, 6
    MOUNT = 7 + 8  # UI_PLUGIN + S5M2_OSD_MAX_PAGES
    BASIC, ADVANCED, FLASH = MOUNT + 1, MOUNT + 2, MOUNT + 4
    LIMIT = 0x41CF7F9B4
    NR = 0x41DA61544

    def __init__(self, cam, menu, out):
        self.cam, self.menu, self.out = cam, menu, out
        self.rows = {0: 4, 1: 3, 2: 2, 3: 4, self.BASIC: 5, self.ADVANCED: 5,
                     self.FLASH: 5, self.MODULES: 6}
        # The full SD fixture appends DUALFMT after the original seven.
        # Keep the archived ABI v11 fixture usable as well.
        eighth = self.cam.words(0x402A40000 + 0x130 + 7*48, 3)
        if b"".join(x.to_bytes(4, "little") for x in eighth) == b"DUALFMT.LMD\0":
            self.rows[3] += 1
            self.rows[self.MODULES] += 1

        ninth = self.cam.words(0x402A40000 + 0x130 + 8*48, 3)
        if struct.pack("<3I", *ninth) == b"LUTPLUS.LMD\0":
            self.rows[1] += 1
            self.rows[self.MODULES] += 1
            self.rows[self.MOUNT + 6] = 42

    @staticmethod
    def wait_loaded(cam, loaded, disabled=0):
        # A second mount can re-enter L2 after Live View is already visible.
        # Require a quiet loader and the full ledger before sending Q.
        deadline = time.monotonic() + 60
        stable = 0
        while time.monotonic() < deadline:
            loader = cam.words(0x402900000, 9)
            counts = cam.words(0x402a4000c, 3)
            if (loader[0] == 0x5453444c and loader[2:4] == [1, 0] and
                    loader[6] == 0 and counts == [loaded + disabled, loaded, 0]):
                stable += 1
                if stable == 6:
                    return
            else:
                stable = 0
            time.sleep(0.5)
        raise AssertionError(('Core failed to settle', loader, counts))

    def state(self):
        pane, tab, row = self.cam.words(self.UI + 32, 3)
        picker, option, page, parent, dialog, accept, dark, notice = self.cam.words(OSD_OPTION_STATE_PA, 8)
        return (tab, page, row, pane, picker, option, dialog, accept, dark, notice)

    def press(self, *keys):
        for key in keys:
            # The ADC can produce a repeated direction under TCG load.
            # Correct a missed/repeated step by reading the actual focus,
            # never replay a delivered toggle or destructive confirmation.
            tab, page, row, pane, picker, opt, dialog, *_ = self.state()
            field = target = None
            if key in ("up", "down") and not dialog:
                step = 1 if key == "down" else -1
                if picker:
                    field, target = 5, opt + step
                elif not pane:
                    field, target = 0, (tab + step) % 4
                else:
                    n = self.rows[page or tab]
                    field, target = 2, (row + step) % n
                    if page == self.MOUNT + 6 and n == 42 and target == 1:
                        target += step  # LUT Plus status is read-only
            for attempt in range(4):
                # MENU/SET has a separate scan cycle from the ADC d-pad.
                # Hold it through several polls. Core only accepts its press edge.
                was_open, = self.cam.words(self.UI+16, 1)
                received, = self.cam.words(self.UI+56, 1)
                hold = 0.045 if key in ("up", "down", "left", "right") else 0.085
                _short_tap_wait(self.cam, self.out, key, hold, 0.8, 3.0)
                actual = self.state()
                if key == "tab":
                    if self.cam.words(self.UI+16, 1)[0] != was_open:
                        break
                    continue
                # A release packet alone can increment keys_intercepted.
                # Only retry BACK while the same subpage is still open.
                if key == "esc" and page and not picker and not dialog:
                    if actual[1] == page and self.cam.words(self.UI+16, 1)[0] == was_open:
                        continue
                    break
                if field is None:
                    if not dialog and self.cam.words(self.UI+56, 1)[0] == received:
                        print("    no guest key packet for", key, flush=True)
                        continue
                    break
                if actual[field] == target:
                    break
                key = "down" if actual[field] < target else "up"
            else:
                raise AssertionError((field, target, actual))
            print("    key", key, actual, flush=True)
            assert self.state()[-1] != 2, f"Lumen action failed on {key}: {self.state()}"

    def expect(self, *fields):
        actual = self.state()
        assert actual[:len(fields)] == fields, (fields, actual)

    def shot(self, name):
        assert self.cam.words(self.UI+16, 1) == [1], "Lumen closed"
        assert self.cam.words(self.UI+72, 1) == [0], "OpenVG error"
        assert self.cam.words(self.UI+864, 1) == [1], "VG not ready"
        assert self.cam.words(self.UI+65648, 1) == [0], "FDL error"
        print("  [Lumen]", name, self.state(), flush=True)
        png = _shot_nonblank(self.cam, self.out, name)
        raw = png.with_suffix(".ppm").read_bytes().split(b"\n255\n", 1)[1]
        assert len(raw) == 960*640*3
        # Include shadows, popups and diagnostic banners in the LCD check.
        assert raw[0::3] == raw[1::3] == raw[2::3], f"tinted Lumen frame: {name}"
        if not self.state()[6]:
            # Inspect both panes in addition to the neutral panel level.
            panel = raw[3*220:3*221]
            assert (max(panel) < 60 if self.state()[8] else min(panel) > 235), panel
            for left, right in ((10, 210), (235, 935)):
                lum = [raw[(y*960+x)*3+1] for y in range(70, 635, 3) for x in range(left, right, 3)]
                assert max(lum)-min(lum) > 100, f"blank pane: {name}"
        return raw

    def tab(self, target):
        # A release packet can increment keys_intercepted without the BACK
        # press reaching the camera. Check the pane before moving a category.
        for _ in range(4):
            _, page, _, pane, picker, _, dialog, *_ = self.state()
            assert not picker and not dialog, self.state()
            if not page and not pane:
                break
            self.press("esc")
        assert not self.state()[1] and not self.state()[3], self.state()
        self.press(*(["down"]*((target-self.state()[0]) % 4)))
        self.expect(target, 0)
        # SET is edge-triggered. Holding RIGHT can also enter the
        # highlighted subpage during the same ADC scan sequence.
        for _ in range(3):
            if self.state()[3]:
                break
            self.press("ret")
        self.expect(target, 0)
        assert self.state()[3] == 1

    def open_picker(self, tab, page, row, current):
        # A missed SET must never turn a choice into a toggle on the next row.
        for _ in range(3):
            self.expect(tab, page, row, 1, 0)
            assert self.state()[6] == 0
            self.press("ret")
            if self.state()[4]:
                break
        self.expect(tab, page, row, 1, 1, current)

    def assert_word(self, where, expected):
        actual, = self.cam.words(where, 1)
        assert actual == expected, f"{where:#x} = {actual:#x}, expected {expected:#x}"

    def check_mount_tables(self, owner, powered_off=False):
        """Check CATTEST's actual registration and the absence of stale pointers on shutdown."""
        # Table boundaries and slot strides are asserted in test_plugin_arch.py.
        pages, mounts, tree_count = 200, 67336, 74536
        counts = self.cam.words(self.UI + 64, 2)
        indexed, = self.cam.words(self.UI + tree_count, 1)
        if powered_off:
            assert counts == [0, 0] and indexed == 0, (counts, indexed)
            for name, start, size in (("pages_huds", pages, 640), ("mounts", mounts, 6976)):
                dest = self.out / f"_post_{name}.bin"
                self.cam.command("pmemsave", val=self.UI + start, size=size, filename=str(dest))
                assert dest.read_bytes() == bytes(size), f"stale {name} after power-off"
            print("  [Lumen tables] pages, HUDs and mounts cleared", flush=True)
            return
        slots = [self.cam.words(self.UI + pages + i*64, 2) for i in range(8)]
        sizes = [self.cam.words(self.UI + mounts + i*872, 1)[0] for i in range(8)]
        assert slots.count([owner, 1]) == 1 and sizes[slots.index([owner, 1])] == 8, (slots, sizes)
        assert counts[0] == sum(active for _, active in slots)
        assert indexed >= sum(sizes), (indexed, sizes)  # May include offline labels.
        print(f"  [Lumen tables] CATTEST owner={owner} mounts={sizes} indexed={indexed}", flush=True)

    def set_switch(self, key, where, expected):
        # The two direction keys are idempotent on a switch. Require the
        # selected row to remain unchanged and check the actual RAM site.
        original = self.state()[:5]
        for _ in range(3):
            self.press(key)
            self.expect(*original)
            if self.cam.words(where, 1)[0] == expected:
                return
        self.assert_word(where, expected)

    def exercise(self, args):
        self.press("down", "ret")
        self.expect(0, self.BASIC, 0)
        self.set_switch("left", self.NR, 0x39400023)
        self.shot("17a-basic")
        self.set_switch("right", self.NR, 0x52800023)
        self.press("esc", "down", "ret")
        self.expect(0, self.ADVANCED, 0)
        self.set_switch("right", 0x41DA61254, 0x52800002)
        self.shot("17b-advanced")
        self.set_switch("left", 0x41DA61254, 0x39400022)
        self.press("esc", "down", "left", "right")
        self.expect(0, 0, 3)
        self.assert_word(self.NR, 0x52800023)
        self.assert_word(0x41DA61254, 0x39400022)
        self.tab(1)
        if args.shutter_menu:
            self.expect(1, 0, 0)
            self.shot("17c-shoot")
            self.press("right")
            self.open_picker(1, self.FLASH, 0, 0)
            self.press("down", "ret")
            self.expect(1, self.FLASH, 0, 1, 0, 1)
            self.press("down", "left", "right", "down", "left", "right",
                       "down", "left", "right", "down")
            self.open_picker(1, self.FLASH, 4, 0)
            self.press("down", "down")
            self.expect(1, self.FLASH, 4, 1, 1, 2)
            self.shot("17d-refresh")
            self.press("ret")
            self.open_picker(1, self.FLASH, 4, 2)
            self.press("esc", "d")
            assert self.state()[6:8] == (2, 0)
            self.press("esc")
            self.shot("17e-flash")
            self.press("esc", "down")
            self.open_picker(1, 0, 1, 0)
            self.press("down")
            self.expect(1, 0, 1, 1, 1, 1)
            self.shot("17f-shutter-options")
            self.press("esc")
            self.open_picker(1, 0, 1, 0)
            self.press("down", "ret")
            check_shutter_pcm(self.cam, self.out, args.shutter_menu, False)
            self.open_picker(1, 0, 1, 1)
            self.press("down")
            self.expect(1, 0, 1, 1, 1, 2)
            self.press("ret")
            self.expect(1, 0, 1, 1, 0, 2)
            check_shutter_pcm(self.cam, self.out, args.shutter_raw, False)
            self.press("down")
        limit_row = self.rows[1] - 1
        if args.shutter_menu and limit_row == 3:
            self.press("down")
        if not args.shutter_menu:
            # A partial card may omit any of the rows before the limit.
            for _ in range(4):
                if self.state()[2] == limit_row:
                    break
                _short_tap_wait(self.cam, self.out, "down", 0.04, 0.75, 2.5)
        self.expect(1, 0, limit_row)
        self.set_switch("right", self.LIMIT, 0xD503201F)
        self.shot("17g-shoot-selected")
        self.tab(2)
        if args.shutter_menu:
            self.expect(2, 0, 0)
            self.press("right", "down")
        elif self.state()[2] == 0:
            self.press("down")
        self.expect(2, 0, 1)
        self.shot("18-light")
        assert self.state()[8] == 0
        self.press("right")
        assert self.state()[8] == 1
        self.shot("18a-dark")
        self.tab(3)
        self.shot("18b-extensions")
        self.press("ret")
        self.expect(3, self.MODULES)
        self.shot("18c-plugins")
        if args.shutter_menu:
            self.press("down", "down", "down", "down", "ret")
            self.expect(3, self.MODULES, 4)
            self.shot("18d-pending")
            self.press("d", "right")
            assert self.state()[6:8] == (4, 1)
            self.shot("18e-restart")
            self.press("esc", "ret", "d")
            assert self.state()[6] == 0
        self.press("esc", "down", "ret")
        self.expect(3, self.GUARD)
        self.shot("18f-guard")
        self.press("esc", "down", "ret")
        self.expect(3, self.STATUS)
        self.shot("18g-status")
        frames, = self.cam.words(self.UI+52, 1)
        self.press("d")
        self.assert_word(self.UI+76, 1)
        assert self.cam.words(self.UI+52, 1)[0] > frames
        if args.core_ledger_pa:
            self.assert_word(args.core_ledger_pa + 0x4A0 + 7*4, 1)
        self.shot("19-osd-diag-banner")
        self.press("d", "esc", "down", "ret", "right")
        self.assert_word(self.UI+76, 0)
        assert self.state()[6:8] == (3, 1)
        self.shot("19b-confirm")
        self.press("esc")
        self.assert_word(self.NR, 0x52800023)
        self.assert_word(self.LIMIT, 0xD503201F)
        self.shot("20-osd-system-tab")
        self.press("tab")

    def check_hud(self, name, enabled):
        raw = (self.out / (name + ".ppm")).read_bytes().split(b"\n255\n", 1)[1]
        center = (94*960+321)*3
        dot = list(raw[center:center+3])
        text_px = sum(raw[(y*960+x)*3+1] > 170 for y in range(80,108) for x in range(335,590))
        print(f"  [Burst HUD] {name} dot={dot} text_px={text_px}", flush=True)
        if enabled:
            assert dot == [237, 237, 237] and text_px > 100
            # Only the HUD belongs to Lumen. The rest is the native viewfinder.
            hud = b"".join(raw[(y*960+310)*3:(y*960+650)*3] for y in range(74,114))
            assert hud[0::3] == hud[1::3] == hud[2::3], f"tinted HUD: {name}"
        else:
            assert dot == [0, 0, 0] and not text_px

    def restored(self):
        self.check_hud("01-boot-video-liveview", True)
        self.expect(0, 0, 0, 1)
        assert self.state()[8] == 1
        self.assert_word(self.LIMIT, 0xD503201F)
        self.shot("02-boot2a-osd-restored")
        self.tab(1)
        self.shot("03-boot2a-shooting")
        self.press("ret")
        self.open_picker(1, self.FLASH, 0, 1)
        self.press("esc", "up")
        self.open_picker(1, self.FLASH, 4, 2)
        self.press("esc")
        self.shot("04-boot2a-flash")
        self.tab(2)
        self.shot("05-boot2a-display")
        self.press("tab")

    def reset_disable(self):
        """Destructive UI paths. Only use on a disposable copy of the Boot2A SD."""
        self.expect(0, 0, 0, 1)
        self.assert_word(self.NR, 0x52800023)
        self.tab(1)
        self.press("up", "right")
        self.assert_word(self.LIMIT, 0xD503201F)
        self.press("tab")
        # Turn the real QEMU mode dial. The camera event task observes the
        # mode after the change, including when the menu is closed.
        for key, mode, expect in (("a", 0x10, 0x52800023), ("v", 0x10B, 0x39400023)):
            self.menu.tap(key)
            time.sleep(3)
            self.press("tab")
            self.expect(0, 0, 0, 1)
            self.assert_word(self.UI+67324, mode)
            self.assert_word(self.NR, expect)
            self.assert_word(self.LIMIT, 0xD503201F)
            self.shot("mode-" + key)
            if key == "a":
                self.press("up", "left", "tab")
        self.press("right", "d", "right", "ret")
        assert self.state()[-1] == 1
        self.assert_word(self.NR, 0x39400023)
        self.assert_word(self.LIMIT, 0xD503201F)
        self.shot("reset-quality")
        self.tab(2)
        self.press("right", "down", "right")
        assert self.state()[8] == 1
        self.tab(1)
        self.press("down", "ret")
        self.expect(1, self.FLASH, 0)
        self.press("d", "right", "ret")
        assert self.state()[-1] == 1
        self.shot("reset-flash")
        self.tab(2)
        self.shot("hud-after-flash-reset")
        self.tab(3)
        # Reset is Core row 3 even when plugins add more subpages after it.
        self.press("down", "down", "down")
        self.expect(3, 0, 3, 1, 0)
        self.press("ret", "right", "ret")
        assert self.state()[8:] == (1, 1)
        self.assert_word(self.LIMIT, 0x1A801294)
        self.shot("reset-all")
        self.tab(1)
        self.shot("shoot-after-reset")
        self.tab(2)
        self.shot("display-after-reset")
        self.tab(3)
        self.expect(3, 0, 3, 1, 0)
        self.press("up", "up", "up")
        self.expect(3, 0, 0, 1, 0)
        self.press("ret")
        self.expect(3, self.MODULES, 0, 1, 0)
        self.press("down", "down", "down", "down", "ret")
        self.expect(3, self.MODULES, 4)
        self.shot("pending")
        self.press("d", "right")
        assert self.state()[6:8] == (4, 1)
        self.shot("restart")
        self.press("ret")
        self.assert_word(self.UI+16, 0)

    def missing_flash(self):
        self.expect(0, 0, 0, 1)
        assert self.state()[8] == 1
        self.assert_word(self.NR, 0x39400023)
        self.assert_word(self.LIMIT, 0x1A801294)
        self.tab(1)
        self.expect(1, 0, 1)
        self.shot("shoot-disabled")
        self.tab(2)
        self.expect(2, 0, 1)
        disabled = self.shot("hud-disabled")
        self.tab(3)
        # The key counter includes releases. Verify that SET actually opened
        # the list before moving to Flash Fast or changing the saved intent.
        for _ in range(3):
            self.expect(3, 0, 0, 1, 0)
            self.press("ret")
            if self.state()[1] == self.MODULES:
                break
        self.expect(3, self.MODULES, 0, 1, 0)
        self.press("down", "down", "down", "down")
        self.expect(3, self.MODULES, 4, 1, 0)
        self.shot("plugin-disabled")
        self.press("right")
        self.expect(3, self.MODULES, 4, 1, 0)
        self.shot("pending-enable")
        self.tab(2)
        self.expect(2, 0, 1)
        pending = self.shot("hud-pending")
        # The disabled HUD row must now explain that a restart is needed.
        first_row = slice(64*960*3, 256*960*3)
        assert pending[first_row] != disabled[first_row], "missing HUD restart hint"
        self.press("tab")

    def category_plugin(self):
        """Production plugins plus the standalone CATTEST.LMD fixture."""
        # A cold start may still be leaving the native menu when Q is sent.
        # The default tab/row also reads (0, 0) while Lumen is closed.
        if self.cam.words(self.UI + 16, 1) == [0]:
            self.press("tab")
        self.assert_word(self.UI + 16, 1)
        # Sorted mounts per tab: 2 test groups followed by the production
        # groups. Extensions keeps the four Core actions above the test rows.
        self.rows = {0: 7, 1: 6, 2: 5, 3: self.rows[3] + 3}
        entry = self.MOUNT + 1
        for tab, production in enumerate((4, 3, 1, 0)):
            self.rows[entry] = 8
            base = 4 if tab == 3 else 0
            if tab:
                self.tab(tab)
            self.press(*(["down"] * base))
            self.expect(tab, 0, base, 1)
            self.press("right", "down", "right", "down")
            self.expect(tab, 0, base+2, 1)
            before = self.shot(f"mount-{tab}-inline")
            self.press("ret")
            self.open_picker(tab, entry, 0, 0)
            self.press(*(["down"] * 7))
            self.expect(tab, entry, 0, 1, 1, 7)
            self.shot(f"mount-{tab}-options")
            self.press("ret", "esc")
            self.expect(tab, 0, base+2, 1, 0)
            after = self.shot(f"mount-{tab}-summary")
            assert before != after, "subpage summary did not update"
            self.press("ret", "up", "right")
            self.expect(tab, entry, 7, 1)
            self.shot(f"mount-{tab}-scrolled")
            self.press("d")
            assert self.state()[6:8] == (2, 0)
            self.shot(f"mount-{tab}-confirm")
            self.press("right", "ret")
            assert self.state()[-1] == 1
            self.press("esc")
            self.expect(tab, 0, base+2, 1)
            assert self.shot(f"mount-{tab}-reset") == before, "reset leaked into inline group"
            entry += 2 + production
        self.press("tab")
        self.assert_word(self.UI+16, 0)

    def preview(self):
        self.expect(0, 0, 0, 1)
        self.shot("02-quality")
        self.press("down", "ret")
        self.expect(0, self.BASIC)
        self.shot("03-basic")
        self.press("esc", "down", "ret")
        self.expect(0, self.ADVANCED)
        self.shot("04-advanced")
        self.tab(1)
        self.shot("05-shoot")
        self.press("ret")
        self.expect(1, self.FLASH)
        self.shot("06-flash")
        self.press("up", "ret")
        self.expect(1, self.FLASH, 4, 1, 1)
        self.shot("07-refresh")
        self.press("esc", "esc", "down", "ret")
        self.expect(1, 0, 1, 1, 1)
        self.shot("08-sounds")
        self.press("esc")
        self.tab(2)
        self.press("down")
        self.expect(2, 0, 1, 1)
        dark = self.state()[8]
        self.shot("09-display")
        self.press("left" if dark else "right")
        assert self.state()[8] == 1-dark
        self.shot("10-theme")
        self.tab(3)
        self.shot("11-extensions")
        self.press("ret")
        self.expect(3, self.MODULES)
        self.shot("12-plugins")
        self.press("esc", "down", "ret")
        self.expect(3, self.GUARD)
        self.shot("13-guard")
        self.press("esc", "down", "ret")
        self.expect(3, self.STATUS)
        self.shot("14-status")
        self.press("esc", "down", "ret")
        assert self.state()[6:8] == (3, 0)
        self.shot("15-confirm")
        self.press("esc")
        self.tab(0)
        self.shot("16-quality-alt")
        self.press("tab")
        assert self.cam.words(self.UI+16, 1) == [0]


def cmd_coldboot(args) -> int:
    emu_dir = find_emulator_dir(args.emulator_dir)
    cu, CameraMenu, Screen, CATEGORIES, ITEMS, PAGES, CYAN = _load_emu_helpers(emu_dir)

    out_rel = args.out_dir
    out = out_rel.resolve()
    tmpdir = out / "tmp"
    out.mkdir(parents=True, exist_ok=True)
    tmpdir.mkdir(parents=True, exist_ok=True)

    nand = out / "nand-cold.raw"
    shutil.copyfile(args.nand, nand)
    card_args = ["--sd-image", str(args.card)] if args.card is not None else ["--no-card"]
    dual = None
    if args.lumen_scenario in DUAL_SCENARIOS:
        sys.path.insert(0, str(ROOT))
        from mods.plugins.dual_format.verify import DualCards
        dual = DualCards(args.card, out, emu_dir, scenario=args.lumen_scenario,
                         media=args.dual_media or "fat32-fat32")
        card_args = ["--sd-image", str(dual.a), "--sd-image2", str(dual.b)]
    wb_args = ["--nand-writeback"] if args.nand_writeback else []
    qmp_host, qmp_guest = socket.socketpair()
    inherited = [qmp_guest]
    qemu_extra = ["-monitor", "none", "-chardev", f"socket,id=verifyqmp,fd={qmp_guest.fileno()}",
                  "-mon", "chardev=verifyqmp,mode=control"]
    if dual:
        qemu_extra.extend(dual.trace_args())
    if args.test_poweroff:
        gdb_host, gdb_guest = socket.socketpair()
        inherited.append(gdb_guest)
        qemu_extra.extend(["-no-shutdown", "-chardev", f"socket,id=verifygdb,fd={gdb_guest.fileno()}",
                           "-gdb", "chardev:verifygdb"])
    cmd = [
        str(emu_dir / "emulator/run.sh"), "--camera-ui", "--display", "none",
        "--boot-from-nand", "--nand-raw", str(nand), *wb_args, *card_args,
        "--qemu-args", *qemu_extra,
    ]
    env = dict(os.environ, S5M2_ALLOW_CUSTOM_BLOCK="1", S5M2_TIMEOUT="0", S5M2_LOG=str(out / "uart.log"), TMPDIR=str(tmpdir))
    env.setdefault("S5M2_RTOS_DELAY_MS", "1500")

    def title_crop_rgb(rgb_bytes: bytes) -> bytes:
        return rgb_bytes[15 * 960 * 3 : 65 * 960 * 3]

    def title_crop(ppm_bytes: bytes) -> bytes:
        idx = ppm_bytes.find(b"\n255\n")
        assert idx != -1
        return title_crop_rgb(ppm_bytes[idx + 5 :])

    def png_to_rgb(png_bytes: bytes) -> bytes:
        import zlib as _zlib
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        pos = 8
        idat = bytearray()
        w = h = bit = ctype = 0
        while pos < len(png_bytes):
            length, kind = struct.unpack_from(">I4s", png_bytes, pos)
            chunk = png_bytes[pos + 8 : pos + 8 + length]
            pos += 12 + length
            if kind == b"IHDR":
                w, h, bit, ctype, *_ = struct.unpack(">IIBBBBB", chunk)
            elif kind == b"IDAT":
                idat.extend(chunk)
            elif kind == b"IEND":
                break
        assert bit == 8 and ctype in (2, 6), (w, h, bit, ctype)
        bpp = 3 if ctype == 2 else 4
        stride = w * bpp
        raw = _zlib.decompress(bytes(idat))
        out_rgb = bytearray()
        prev = bytes(stride)
        p_off = 0
        for _ in range(h):
            ft = raw[p_off]; p_off += 1
            row = bytearray(raw[p_off : p_off + stride]); p_off += stride
            if ft == 1:
                for i in range(bpp, stride):
                    row[i] = (row[i] + row[i - bpp]) & 0xFF
            elif ft == 2:
                for i in range(stride):
                    row[i] = (row[i] + prev[i]) & 0xFF
            elif ft == 3:
                for i in range(stride):
                    a = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
            elif ft == 4:
                for i in range(stride):
                    a = row[i - bpp] if i >= bpp else 0
                    b = prev[i]
                    c = prev[i - bpp] if i >= bpp else 0
                    pa = abs(b - c); pb = abs(a - c); pc = abs(a + b - 2 * c)
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    row[i] = (row[i] + pr) & 0xFF
            prev = bytes(row)
            if bpp == 3:
                out_rgb.extend(row)
            else:
                for i in range(0, stride, 4):
                    out_rgb.extend(row[i : i + 3])
        return bytes(out_rgb)

    # Build reference title crop from archived verified PNG if present
    ref_crop = None
    ref_png = ROOT / "docs/evidence/a2-lite4k60/photo-a2-selector.png"
    if ref_png.is_file():
        ref_crop = title_crop_rgb(png_to_rgb(ref_png.read_bytes()))
    ref_lc3_crop = None
    ref_lc3_png = ROOT / "docs/evidence/plugin-logc3/10-photo-logc3-selector.png"
    if ref_lc3_png.is_file():
        ref_lc3_crop = title_crop_rgb(png_to_rgb(ref_lc3_png.read_bytes()))

    cam = None
    qlog = out / "qemu.log"
    with qlog.open("wb") as log:
        p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True, pass_fds=tuple(sock.fileno() for sock in inherited))
        for guest in inherited:
            guest.close()
        try:
            with qmp_host as sock:
                sock.settimeout(60)
                with sock.makefile("rwb", buffering=0) as st:
                    st.readline()
                    cam = cu.Camera(st, out, 35)
                    cam.command("qmp_capabilities")
                    if args.lmod_hold_key:
                        print(f"  [LMOD] holding key '{args.lmod_hold_key}' during boot", flush=True)
                        cam.command("input-send-event", events=[{
                            "type": "key",
                            "data": {"key": {"type": "qcode", "data": args.lmod_hold_key}, "down": True},
                        }])
                    dl = time.monotonic() + 150
                    while time.monotonic() < dl:
                        w = cam.osd()
                        if w and any(x != 0 for x in w):
                            print("OSD active:", w, flush=True)
                            break
                        time.sleep(1.0)
                    time.sleep(5)
                    if args.lmod_hold_key:
                        if args.lmod_state_pa is not None:
                            import struct as _struct
                            dl_k = time.monotonic() + 30
                            while time.monotonic() < dl_k:
                                st_tmp = out / "_lmod_poll.bin"
                                cam.command("pmemsave", val=args.lmod_state_pa, size=0x40, filename=str(st_tmp))
                                w_tmp = _struct.unpack("<16I", st_tmp.read_bytes())
                                if w_tmp[0] == 0x5453444C and w_tmp[2] == 1:
                                    break
                                time.sleep(1.0)
                        cam.command("input-send-event", events=[{
                            "type": "key",
                            "data": {"key": {"type": "qcode", "data": args.lmod_hold_key}, "down": False},
                        }])
                        time.sleep(1.0)
                    menu = CameraMenu(cam.command, out / "current.ppm")
                    menu.wait(Screen.startup, 60)
                    for i in range(15):
                        st_name = menu.wait(Screen.startup, 4)
                        if st_name == "menu":
                            break
                        if st_name is None:
                            time.sleep(1.5)
                            if menu.wait(Screen.startup, 2) is None:
                                break
                            continue
                        if st_name == "clock":
                            menu.tap("wheel-up")
                            time.sleep(0.8)
                        menu.tap("ret")
                        time.sleep(1.6)

                    if args.lmod_only:
                        _shot(cam, out, "00-lmod-boot-screen")
                        if args.check_lut_boot:
                            sys.path.insert(0, str(ROOT))
                            from mods.plugins.lut_plus.verify import check_boot
                            if args.card:
                                LumenProbe.wait_loaded(cam, args.core_expect_loaded)
                            if args.check_lut_boot in ("fn", "recall", "guard", "eject"):
                                from mods.plugins.lut_plus.verify import check_native
                                check_native(cam, out, args.check_lut_boot, _short_tap_wait, _shot_nonblank)
                            else:
                                check_boot(cam, args.check_lut_boot)
                            _shot_nonblank(cam, out, "lut-boot-"+args.check_lut_boot)
                    elif args.preview_tabs or args.lumen_scenario:
                        if dual:
                            LumenProbe.wait_loaded(cam, 8 + int("/LUMIX/MODS/LUTPLUS.LMD" in dual.original))
                        elif args.core_expect_loaded and not args.core_expect_failed:
                            LumenProbe.wait_loaded(cam, args.core_expect_loaded,
                                                   int(args.lumen_scenario == "missing-flash"))
                        # Bring up the actual language-specific FDL font via the
                        # OEM menu. This card must have a saved Lumen Q binding.
                        if args.lumen_zh:
                            menu.setup_simplified_chinese()
                            _shot(cam, out, "00-native-zh")
                        for _ in range(6):
                            if cam.osd()[2] == 4097:
                                break
                            _tap_wait(cam, menu, out, "esc", 0.8, 3.0)
                        assert cam.osd()[2] == 4097
                        _shot(cam, out, "01-preview-liveview")
                        _tap_wait(cam, menu, out, "tab", 1.1, 3.5)
                        probe = LumenProbe(cam, menu, out)
                        if cam.words(probe.UI + 16, 1) == [0]:
                            probe.press("tab")
                        probe.assert_word(probe.UI + 16, 1)
                        if dual:
                            dual.exercise(probe)
                        elif args.lumen_scenario in ("lut-swap", "lut-names"):
                            sys.path.insert(0, str(ROOT))
                            from mods.plugins.lut_plus.verify import exercise
                            exercise(probe, _short_tap_wait, _shot_nonblank,
                                     swap_only=args.lumen_scenario=="lut-swap",
                                     names_only=args.lumen_scenario=="lut-names")
                        elif args.lumen_scenario == "lut-bank":
                            sys.path.insert(0, str(ROOT))
                            from mods.plugins.lut_plus.verify import exercise, check_shutdown
                            lut_before = exercise(probe, _short_tap_wait, _shot_nonblank)
                        elif args.lumen_scenario == "reset-disable":
                            probe.reset_disable()
                        elif args.lumen_scenario == "missing-flash":
                            probe.missing_flash()
                        elif args.lumen_scenario == "category-plugin":
                            probe.category_plugin()
                        else:
                            probe.preview()
                        print("STANDALONE PREVIEW PASSED!", flush=True)
                    elif args.verify_auto_restore:
                        import struct as _struct
                        print("=== Boot-Time Auto-Restore / Fallback Check ===", flush=True)
                        time.sleep(2.0)
                        for _ in range(4):
                            if cam.osd()[2] not in (4098, 4333, 4335, 4384, 501):
                                break
                            _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                        menu.tap("p")
                        time.sleep(2.5)
                        for _ in range(4):
                            if cam.osd()[2] not in (4098, 4333, 4335, 4384, 501):
                                break
                            _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                        _shot(cam, out, "00-boot-photo-liveview")
                        menu.tap("v")
                        time.sleep(2.5)
                        for _ in range(4):
                            if cam.osd()[2] == 4097:
                                break
                            _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                        assert cam.osd()[2] == 4097, f"Expected Video LiveView (4097), got {cam.osd()[:4]}"
                        _shot(cam, out, "01-boot-video-liveview")

                        cam.command("pmemsave", val=0x40F820268, size=2, filename=str(out / "_ar_eep_qid.bin"))
                        cam.command("pmemsave", val=0x416092C7C, size=2, filename=str(out / "_ar_live_qid.bin"))
                        cam.command("pmemsave", val=0x40F81F0CB, size=1, filename=str(out / "_ar_eep_ps_m.bin"))
                        cam.command("pmemsave", val=0x40F81F6B5, size=1, filename=str(out / "_ar_eep_ps_v.bin"))
                        cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_ar_live_ps.bin"))
                        ar_eep_qid = _struct.unpack("<H", (out / "_ar_eep_qid.bin").read_bytes())[0]
                        ar_live_qid = _struct.unpack("<H", (out / "_ar_live_qid.bin").read_bytes())[0]
                        ar_ps_m = (out / "_ar_eep_ps_m.bin").read_bytes()[0]
                        ar_ps_v = (out / "_ar_eep_ps_v.bin").read_bytes()[0]
                        ar_live_ps = (out / "_ar_live_ps.bin").read_bytes()[0]

                        ar_ext6 = (0, 0, 0, 0)
                        if args.core_ledger_pa is not None:
                            cam.command("pmemsave", val=args.core_ledger_pa + 0x490, size=16, filename=str(out / "_ar_ext6.bin"))
                            ar_ext6 = _struct.unpack("<4I", (out / "_ar_ext6.bin").read_bytes())

                        print(
                            f"  [AUTO-RESTORE] eep_qid={ar_eep_qid:#06x} live_qid={ar_live_qid:#06x} "
                            f"eep_ps=({ar_ps_m:#04x},{ar_ps_v:#04x}) live_ps={ar_live_ps:#04x} ext6={ar_ext6}",
                            flush=True,
                        )
                        if args.ps_order:
                            observe_ps_records(cam, out, 0x10014 if args.expect_style_id == 0x1F else 0x10013)
                        if args.expect_stock and args.no_card:
                            check_ps_isp(cam, out)
                        if args.expect_restored:
                            exp_sid = args.expect_style_id
                            assert (ar_eep_qid & 0x7FFF) == 0x01F9, f"expected restored eep_qid 0x01F9, got {ar_eep_qid:#x}"
                            assert (ar_live_qid & 0x7FFF) == 0x01F9, f"expected restored live_qid 0x01F9, got {ar_live_qid:#x}"
                            assert ar_live_ps == exp_sid, f"expected restored live_ps {exp_sid:#04x}, got {ar_live_ps:#x}"
                            assert (ar_ps_m == exp_sid or ar_ps_v == exp_sid), (
                                f"expected restored eep_ps {exp_sid:#04x}, got ({ar_ps_m:#x}, {ar_ps_v:#x})"
                            )
                            if args.core_ledger_pa is not None:
                                assert ar_ext6[1] >= 2, f"expected gset_restored >= 2, got {ar_ext6[1]}"
                        if args.expect_stock:
                            assert (ar_eep_qid & 0x7FFF) == 0x01F8, f"expected stock eep_qid 0x01F8, got {ar_eep_qid:#x}"
                            assert (ar_live_qid & 0x7FFF) == 0x01F8, f"expected stock live_qid 0x01F8, got {ar_live_qid:#x}"
                            assert ar_ps_m == 0x00 and ar_ps_v == 0x00, (
                                f"expected stock eep_ps (0x00,0x00), got ({ar_ps_m:#x},{ar_ps_v:#x})"
                            )
                            assert ar_live_ps == 0x00, f"expected stock live_ps 0x00, got {ar_live_ps:#x}"
                        if args.verify_osd_isp:
                            import struct as _struct
                            cam.command("pmemsave", val=0x40F81FB5A, size=2, filename=str(out / "_ar_eep_qfn.bin"))
                            cam.command("pmemsave", val=0x41609256E, size=2, filename=str(out / "_ar_live_qfn.bin"))
                            cam.command("pmemsave", val=0x41DA61544, size=4, filename=str(out / "_ar_isp_3dnr.bin"))
                            cam.command("pmemsave", val=0x40F82052C, size=2, filename=str(out / "_ar_eep_mm0.bin"))
                            cam.command("pmemsave", val=0x416092F40, size=2, filename=str(out / "_ar_live_mm0.bin"))
                            ar_eep_qfn = _struct.unpack("<H", (out / "_ar_eep_qfn.bin").read_bytes())[0]
                            ar_live_qfn = _struct.unpack("<H", (out / "_ar_live_qfn.bin").read_bytes())[0]
                            ar_isp_3dnr = _struct.unpack("<I", (out / "_ar_isp_3dnr.bin").read_bytes())[0]
                            ar_eep_mm0 = _struct.unpack("<H", (out / "_ar_eep_mm0.bin").read_bytes())[0]
                            ar_live_mm0 = _struct.unpack("<H", (out / "_ar_live_mm0.bin").read_bytes())[0]
                            print(
                                f"  [AUTO-RESTORE-OSD] eep_qfn={ar_eep_qfn:#06x} live_qfn={ar_live_qfn:#06x} "
                                f"isp_3dnr={ar_isp_3dnr:#010x} mm0=({ar_eep_mm0:#06x},{ar_live_mm0:#06x})",
                                flush=True,
                            )
                            if args.expect_restored:
                                assert ar_eep_qfn == 0x0130, f"expected restored eep_qfn 0x0130, got {ar_eep_qfn:#x}"
                                assert ar_live_qfn == 0x0130, f"expected restored live_qfn 0x0130, got {ar_live_qfn:#x}"
                                assert ar_isp_3dnr == 0x52800023, f"expected restored ISP 3DNR Alpha 0x52800023, got {ar_isp_3dnr:#x}"
                                assert ar_eep_mm0 == 0x039B and ar_live_mm0 == 0x039B, (
                                    f"expected restored My Menu[0]=0x039B, got ({ar_eep_mm0:#x}, {ar_live_mm0:#x})"
                                )
                                if args.verify_lumen_restore:
                                    # Check the Q press reached the guest before polling
                                    # the ledger. A dropped host tap leaves the UI closed.
                                    probe = LumenProbe(cam, menu, out)
                                    probe.assert_word(probe.UI + 16, 0)
                                    probe.press("tab")
                                else:
                                    _tap_wait(cam, menu, out, "tab", 1.2, 4.0)
                                ui_lw = (0,) * 8
                                for _ in range(10):
                                    if args.core_ledger_pa is not None:
                                        cam.command("pmemsave", val=args.core_ledger_pa + 0x4A0, size=32, filename=str(out / "_ar_uiled.bin"))
                                        ui_lw = _struct.unpack("<8I", (out / "_ar_uiled.bin").read_bytes())
                                        if ui_lw[3] == 1 and ui_lw[4] > 0:
                                            break
                                    time.sleep(0.25)
                                cam.command("pmemsave", val=0x402C00000, size=16, filename=str(out / "_ar_uistate.bin"))
                                uihdr = _struct.unpack("<4I", (out / "_ar_uistate.bin").read_bytes())
                                assert uihdr[0] == 0x49553553 and (args.core_ledger_pa is None or (ui_lw[3] == 1 and ui_lw[4] > 0)), (
                                    f"Boot2A Q did not open/render OSD: hdr={uihdr} led={ui_lw}"
                                )
                                if args.verify_lumen_restore:
                                    probe.restored()
                                else:
                                    _shot_nonblank(cam, out, "02-boot2a-osd-restored")
                            if args.expect_stock:
                                assert ar_eep_qfn == 0x0036, f"expected stock eep_qfn 0x0036, got {ar_eep_qfn:#x}"
                                assert ar_live_qfn == 0x0036, f"expected stock live_qfn 0x0036, got {ar_live_qfn:#x}"
                                assert ar_isp_3dnr == 0x39400023, f"expected stock ISP 3DNR Alpha 0x39400023, got {ar_isp_3dnr:#x}"
                                assert ar_eep_mm0 == 0xFFFF and ar_live_mm0 == 0xFFFF, (
                                    f"expected stock My Menu[0]=0xFFFF, got ({ar_eep_mm0:#x}, {ar_live_mm0:#x})"
                                )
                                _tap_wait(cam, menu, out, "tab", 1.2, 4.0)
                                assert cam.osd()[2] != 4097, f"expected stock Q.MENU to open in Boot2B, got osd={cam.osd()[:4]}"
                                _shot(cam, out, "02-boot2b-stock-qmenu")
                                if args.no_card:
                                    assert cam.words(0x41CE1AC20, 1)[0] == 0x940002B8
                                    assert cam.words(0x41CE1B860, 1)[0] == 0xA9BA53F3
                        uart_txt = (out / "uart.log").read_text(errors="replace") if (out / "uart.log").is_file() else ""
                        for bad_tok in ("Kernel panic", "Oops", "Data Abort", "Synchronous Exception"):
                            assert bad_tok not in uart_txt, f"uart.log contains {bad_tok!r}"
                        print("AUTO-RESTORE / STOCK FALLBACK CHECK PASSED!", flush=True)
                    elif args.verify_stock_mp4lite_only or args.verify_stock_no_plugins:
                        print("=== Regression Check (Stock Only / No Active Plugins) ===", flush=True)
                        menu.tap("p")
                        time.sleep(2.5)
                        focus = menu.wait(Screen.focus, 3)
                        for _ in range(5):
                            if focus is not None:
                                break
                            menu.tap("ret")
                            time.sleep(2.0)
                            focus = menu.wait(Screen.focus, 4)
                        assert focus is not None, "Could not locate Main Menu focus before Video switch"
                        if focus[0] != "category":
                            for _ in range(2):
                                focus = menu.change("left", Screen.focus, focus, "to cat")
                                if focus[0] == "category":
                                    break
                        menu.move(Screen.focus, focus, ("category", 0), "Photo cat")
                        _tap_wait(cam, menu, out, "right", 0.9, 4.0)
                        if args.verify_stock_no_plugins:
                            if cam.osd()[2] != 0x1003:
                                _tap_wait(cam, menu, out, "right", 0.9, 4.0)
                            if cam.osd()[2] != 0x1003:
                                _tap_wait(cam, menu, out, "ret", 1.2, 5.0)
                            assert ref_crop is not None, "Missing reference docs/evidence/a2-lite4k60/photo-a2-selector.png"
                            tmp_ppm = out / "_poll.ppm"
                            for step in range(20):
                                cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                                assert title_crop(tmp_ppm.read_bytes()) != ref_crop, (
                                    f"Unexpected Cinelike A2 present in stock no-plugin mode at step {step}"
                                )
                                _tap_wait(cam, menu, out, "right", 1.0, 4.0)
                            _shot(cam, out, "01-photo-stock-photostyle")
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        else:
                            _tap_wait(cam, menu, out, "right", 0.9, 4.0)
                        menu.tap("v")
                        time.sleep(2.5)
                        assert cam.osd()[2] == 4097, f"Expected Video LiveView (4097), got {cam.osd()[:4]}"
                        _shot(cam, out, "03-video-liveview-stock")
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        assert cam.osd()[2] == 4333, f"Expected Video Image Quality 1 (4333), got {cam.osd()[:4]}"
                        _shot(cam, out, "04-video-mainmenu-stock")
                        raw_m = (out / "04-video-mainmenu-stock.ppm").read_bytes()
                        scr_m = Screen(raw_m[raw_m.find(b"\n255\n") + 5 :])
                        if scr_m.highlight(237, ITEMS, CYAN) is not None:
                            _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "down", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "down", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "right", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                        _tap_wait(cam, menu, out, "up", 0.9, 3.0)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        if cam.osd()[2] == 4384:
                            _tap_wait(cam, menu, out, "left", 0.8, 3.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        tmp_ppm = out / "_poll.ppm"
                        for _ in range(6):
                            cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                            raw_p = tmp_ppm.read_bytes()
                            scr = Screen(raw_p[raw_p.find(b"\n255\n") + 5 :])
                            hi = scr.highlight(237, ITEMS, CYAN)
                            if hi == 2:
                                break
                            if hi is None:
                                time.sleep(0.5)
                                continue
                            _tap_wait(cam, menu, out, "down" if hi < 2 else "up", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        assert cam.osd()[2] == 4335, f"Expected Rec Quality OSD (4335), got {cam.osd()[:4]}"
                        _shot(cam, out, "05-mp4lite-stock-only")
                        before_ppm = (out / "05-mp4lite-stock-only.ppm").read_bytes()
                        menu.tap("down")
                        time.sleep(1.5)
                        _shot(cam, out, "06-mp4lite-stock-after-down")
                        after_ppm = (out / "06-mp4lite-stock-after-down.ppm").read_bytes()
                        assert before_ppm == after_ppm, (
                            "Stock MP4 Lite menu changed on 'down' (unexpected extra entry present!)"
                        )
                        print("STOCK MP4 LITE ONLY VERIFIED (no 4K60 without SD card)!", flush=True)
                    else:
                        # === Feature 1: CineLike A2 (Photo + Video + Live View) ===
                        print("=== Regression Check 1: CineLike A2 (Photo Mode) ===", flush=True)
                        menu.tap("p")
                        time.sleep(2.5)
                        focus = menu.wait(Screen.focus, 3)
                        for _ in range(5):
                            if focus is not None:
                                break
                            menu.tap("ret")
                            time.sleep(2.0)
                            focus = menu.wait(Screen.focus, 4)
                        assert focus is not None
                        if focus[0] != "category":
                            for _ in range(2):
                                focus = menu.change("left", Screen.focus, focus, "to cat")
                                if focus[0] == "category":
                                    break
                        menu.move(Screen.focus, focus, ("category", 0), "Photo cat")
                        _tap_wait(cam, menu, out, "right", 0.9, 4.0)
                        if cam.osd()[2] != 0x1003:
                            _tap_wait(cam, menu, out, "right", 0.9, 4.0)
                        if cam.osd()[2] != 0x1003:
                            _tap_wait(cam, menu, out, "ret", 1.2, 5.0)
                        assert ref_crop is not None, "Missing reference docs/evidence/a2-lite4k60/photo-a2-selector.png"
                        found_a2 = False
                        tmp_ppm = out / "_poll.ppm"
                        for step in range(25):
                            cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                            if title_crop(tmp_ppm.read_bytes()) == ref_crop:
                                print(f"  [PHOTO] Landed on Cinelike A2 at step {step}", flush=True)
                                found_a2 = True
                                break
                            # Use the same single-step press as the LogC3 selector.
                            _short_tap_wait(cam, out, "right", 0.04, 1.1, 4.0)
                        assert found_a2, "Did not find Cinelike A2 in Photo Mode!"
                        _shot(cam, out, "01-photo-a2-selector")
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        _shot(cam, out, "02-photo-a2-mainmenu")

                        def _snap_scr():
                            cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                            raw_p = tmp_ppm.read_bytes()
                            return Screen(raw_p[raw_p.find(b"\n255\n") + 5 :])

                        def _qmenu_rc(scr):
                            for r in range(4):
                                for c in range(3):
                                    px = scr.at(598 + c * 120, 18 + r * 120)
                                    if px[0] < 40 and px[1] > 140 and px[2] > 200:
                                        return (r, c)
                            return None

                        def _verify_qmenu_cnea2(shot_name: str, target_rc: tuple[int, int]) -> None:
                            for _ in range(4):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.2, 4.0)
                            _tap_wait(cam, menu, out, "tab", 1.8, 5.0)
                            assert cam.osd()[2] in (4444, 4445), f"Expected Q.Menu OSD (4444/4445), got {cam.osd()[:4]}"
                            t_idx = target_rc[0] * 3 + target_rc[1]
                            for _ in range(12):
                                scr_q = _snap_scr()
                                rc_q = _qmenu_rc(scr_q)
                                if rc_q == target_rc:
                                    break
                                if rc_q is None:
                                    time.sleep(0.5)
                                    continue
                                cur_idx = rc_q[0] * 3 + rc_q[1]
                                _tap_wait(cam, menu, out, "right" if cur_idx < t_idx else "left", 0.9, 4.0)
                            scr_q = _snap_scr()
                            assert _qmenu_rc(scr_q) == target_rc, f"Failed to focus Q.Menu Photo Style {target_rc}, got {_qmenu_rc(scr_q)}"
                            _shot(cam, out, shot_name)
                            x0, y0 = 590 + target_rc[1] * 120, 10 + target_rc[0] * 120
                            dark_px = sum(
                                1 for y in range(y0 + 20, y0 + 95) for x in range(x0 + 15, x0 + 100)
                                if (p := scr_q.at(x, y))[0] < 60 and p[1] < 60 and p[2] < 60
                            )
                            name_px = sum(
                                1 for y in range(435, 485) for x in range(140, 460)
                                if (p := scr_q.at(x, y))[0] > 200 and p[1] > 200 and p[2] > 200
                            )
                            strip_cyan = sum(
                                1 for y in range(545, 615) for x in range(20, 940)
                                if (p := scr_q.at(x, y))[0] < 40 and p[1] > 140 and p[2] > 200
                            )
                            print(
                                f"  [Q.MENU] {shot_name}: tile_dark={dark_px} name_px={name_px} strip_cyan={strip_cyan}",
                                flush=True,
                            )
                            assert dark_px >= 50, f"Q.Menu Photo Style tile appears blank (dark_px={dark_px})"
                            assert name_px >= 120, f"Q.Menu 'Cinelike A2' subtitle appears blank (name_px={name_px})"
                            assert strip_cyan >= 50, f"Q.Menu bottom strip CNEA2 icon missing (strip_cyan={strip_cyan})"
                            _tap_wait(cam, menu, out, "tab", 1.2, 4.0)

                        _verify_qmenu_cnea2("02b-photo-qmenu-cnea2", (0, 0))

                        # === Feature 2: MP4 Lite 4K 59.94p + Combined Live View ===
                        print("=== Regression Check 2: Video Mode A2 + MP4 Lite 4K 59.94p ===", flush=True)
                        menu.tap("v")
                        time.sleep(2.5)
                        _shot(cam, out, "03-video-a2-liveview-mp4")
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        assert cam.osd()[2] == 4333, f"Expected Video Image Quality 1 (4333), got {cam.osd()[:4]}"
                        _shot(cam, out, "04-video-mainmenu-a2")

                        def _video_page_band(scr):
                            best_k, best_cnt = None, 0
                            for k in range(8):
                                y0, y1 = 12 + k * 70, 62 + k * 70
                                cnt = 0
                                for y in range(y0, y1, 4):
                                    for x in range(136, 208, 4):
                                        r, g, b = scr.at(x, y)
                                        if b > 200 and r < 40:
                                            cnt += 1
                                if cnt > best_cnt:
                                    best_k, best_cnt = k, cnt
                            return best_k if best_cnt >= 5 else None

                        for _ in range(6):
                            scr_m = _snap_scr()
                            hi = scr_m.highlight(237, ITEMS, CYAN)
                            cat = scr_m.highlight(12, CATEGORIES, CYAN)
                            if hi is None and cat is None:
                                break
                            _tap_wait(cam, menu, out, "left" if hi is not None else "right", 1.0, 4.0)
                        for _ in range(10):
                            scr_m = _snap_scr()
                            pg = _video_page_band(scr_m)
                            print(f"  [MENU] video page band={pg} osd={cam.osd()[:4]}", flush=True)
                            if pg == 2:
                                break
                            if pg is None:
                                _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                                continue
                            _tap_wait(cam, menu, out, "down" if pg < 2 else "up", 1.0, 4.0)
                        for _ in range(4):
                            scr_m = _snap_scr()
                            if scr_m.highlight(237, ITEMS, CYAN) is not None:
                                break
                            _tap_wait(cam, menu, out, "right", 1.0, 4.0)
                        for _ in range(8):
                            scr_m = _snap_scr()
                            hi = scr_m.highlight(237, ITEMS, CYAN)
                            if hi == 0:
                                break
                            if hi is None:
                                time.sleep(0.5)
                                continue
                            _tap_wait(cam, menu, out, "up", 1.0, 4.0)
                        _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                        _tap_wait(cam, menu, out, "up", 0.9, 3.0)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        if cam.osd()[2] == 4384:
                            _tap_wait(cam, menu, out, "left", 0.8, 3.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        hi = None
                        for _ in range(10):
                            if cam.osd()[1] == 501:
                                _tap_wait(cam, menu, out, "esc", 0.8, 3.0)
                            scr = _snap_scr()
                            hi = scr.highlight(237, ITEMS, CYAN)
                            if hi is None:
                                for idx, y in enumerate(ITEMS):
                                    r, g, b = scr.at(237, y)
                                    if r < 40 and b > 60 and b > r * 3:
                                        hi = idx
                                        break
                            print(f"  [MENU] image-format hi={hi} osd={cam.osd()[:4]}", flush=True)
                            if hi == 2:
                                break
                            if hi is None:
                                _tap_wait(cam, menu, out, "up", 1.0, 4.0)
                                continue
                            _tap_wait(cam, menu, out, "down" if hi < 2 else "up", 1.0, 4.0)
                        assert hi == 2, f"Expected Image Format item hi==2, got {hi} (osd={cam.osd()[:4]})"
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        assert cam.osd()[2] == 4335, f"Expected Rec Quality OSD (4335), got {cam.osd()[:4]}"
                        _shot(cam, out, "05-mp4lite-rec-quality-38k")
                        _tap_wait(cam, menu, out, "down", 1.2, 4.0)
                        _shot(cam, out, "06-mp4lite-rec-quality-4k60")
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        _shot(cam, out, "07-video-imageformat-4k60")
                        for _ in range(4):
                            if cam.osd()[2] == 4097:
                                break
                            _tap_wait(cam, menu, out, "esc", 1.2, 4.0)
                        time.sleep(1.0)
                        _shot(cam, out, "08-liveview-cnea2-mp4lite-4k60")
                        if args.ps_order:
                            observe_ps_records(cam, out, 0x10013)
                        _verify_qmenu_cnea2("08b-video-qmenu-cnea2", (1, 0))

                        # Toggle back to stock 3.8K 29.97p (regression check for untouched 01F8)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        _tap_wait(cam, menu, out, "up", 1.2, 4.0)
                        _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                        for _ in range(4):
                            if cam.osd()[2] == 4097:
                                break
                            _tap_wait(cam, menu, out, "esc", 1.2, 4.0)
                        time.sleep(1.0)
                        _shot(cam, out, "09-liveview-cnea2-mp4lite-38k30")

                        if args.verify_logc3:
                            import struct as _struct
                            print("=== Regression Check 3: ARRI LogC3 (Photo + Video + Live View) ===", flush=True)
                            menu.tap("p")
                            time.sleep(2.5)
                            for _ in range(4):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            if cam.osd()[2] != 0x1003:
                                # Photo mode vertically centers its six categories. Sampling
                                # the top border can match the neighboring Playback highlight.
                                # Use category centers and the title from this run's Photo menu.
                                photo_frame = (out / "02-photo-a2-mainmenu.ppm").read_bytes()
                                photo_pixels = photo_frame.split(b"\n", 3)[3]
                                def heading(pixels):
                                    # Focus changes the title between white and cyan.
                                    return bytes(pixels[(y * 960 + x) * 3 + 2] > 128
                                                 for y in range(12, 47) for x in range(220, 560))
                                photo_heading = heading(photo_pixels)
                                for _ in range(40):
                                    screen = _snap_scr()
                                    category = screen.highlight(12, (125, 202, 280, 358, 435, 512))
                                    item = screen.highlight(237, ITEMS)
                                    photo_selected = screen.at(43, 118) == photo_pixels[
                                        (118*960+43)*3:(118*960+43)*3+3]
                                    on_page = photo_selected and heading(screen.pixels) == photo_heading
                                    if on_page and item == 0:
                                        break
                                    if category is not None:
                                        key = "right" if category == 0 else "up"
                                    elif not photo_selected:
                                        key = "left"
                                    elif on_page or screen.highlight(132, PAGES) == 0:
                                        key = "right" if item is None else "up"
                                    else:
                                        key = "up" if item is None else "left"
                                    _short_tap_wait(cam, out, key, 0.05, 0.4, 1.2)
                                else:
                                    raise AssertionError("Could not reach the verified Photo Style menu row")
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            assert cam.osd()[2] == 0x1003, f"Expected Photo Style selector (0x1003), got {cam.osd()[:4]}"
                            assert ref_crop is not None, "Missing reference docs/evidence/a2-lite4k60/photo-a2-selector.png"

                            if ref_lc3_crop is not None:
                                found_lc3 = False
                                for step in range(25):
                                    cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                                    if title_crop(tmp_ppm.read_bytes()) == ref_lc3_crop:
                                        print(f"  [PHOTO-LC3] Matched LogC3 ref crop at step {step}", flush=True)
                                        found_lc3 = True
                                        break
                                    _short_tap_wait(cam, out, "right", 0.04, 1.0, 4.0)
                                assert found_lc3, "Did not find ARRI LogC3 ref crop in Photo Style selector!"
                                _shot(cam, out, "10-photo-logc3-selector")
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                _shot(cam, out, "11-photo-logc3-mainmenu")
                                cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_lc3_live_p.bin"))
                                lc3_live_p = (out / "_lc3_live_p.bin").read_bytes()[0]
                            else:
                                found_a2_again = False
                                for step in range(25):
                                    cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                                    if title_crop(tmp_ppm.read_bytes()) == ref_crop:
                                        print(f"  [PHOTO-LC3] Anchored on Cinelike A2 at step {step}", flush=True)
                                        found_a2_again = True
                                        break
                                    _short_tap_wait(cam, out, "right", 0.04, 1.0, 4.0)
                                assert found_a2_again, "Did not find Cinelike A2 anchor in Check 3!"

                                cam.command("pmemsave", val=0x40F890002, size=2, filename=str(out / "_lc3_vlic.bin"))
                                vlog_lic = _struct.unpack("<H", (out / "_lc3_vlic.bin").read_bytes())[0]
                                steps_to_lc3 = 5 if vlog_lic == 1 else 4
                                print(f"  [PHOTO-LC3] vlog_lic={vlog_lic} -> stepping {steps_to_lc3} right from Cinelike A2", flush=True)

                                def _step_title_changes(direction: str, count: int) -> None:
                                    cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                                    prev_c = title_crop(tmp_ppm.read_bytes())
                                    ch = 0
                                    for _ in range(max(count * 4, 8)):
                                        if ch == count:
                                            break
                                        _short_tap_wait(cam, out, direction, 0.04, 1.0, 4.0)
                                        cam.command("screendump", filename=str(tmp_ppm), format="ppm")
                                        cur_c = title_crop(tmp_ppm.read_bytes())
                                        if cur_c != prev_c:
                                            ch += 1
                                            prev_c = cur_c
                                            print(f"  [PHOTO-LC3] {direction} step {ch}/{count}", flush=True)
                                    assert ch == count, f"Expected {count} distinct transitions ({direction}), got {ch}"

                                _step_title_changes("right", steps_to_lc3)
                                _shot(cam, out, "10-photo-logc3-selector")
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_lc3_live_p.bin"))
                                lc3_live_p = (out / "_lc3_live_p.bin").read_bytes()[0]

                                deltas = {
                                    0x0F: 4 if vlog_lic == 1 else 3,
                                    0x10: 3 if vlog_lic == 1 else 2,
                                    0x09: 2 if vlog_lic == 1 else 1,
                                    0x0A: 1,
                                    0x00: -1,
                                    0x01: -2,
                                    0x02: -3,
                                    0x12: -4,
                                }
                                for retry in range(3):
                                    if lc3_live_p == 0x1F or lc3_live_p not in deltas:
                                        break
                                    d = deltas[lc3_live_p]
                                    print(f"  [PHOTO-LC3] retry {retry + 1}: landed on {lc3_live_p:#04x}, nudging {d:+d}", flush=True)
                                    _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                    assert cam.osd()[2] == 0x1003, f"Expected Photo Style selector on retry, got {cam.osd()[:4]}"
                                    _step_title_changes("right" if d > 0 else "left", abs(d))
                                    _shot(cam, out, "10-photo-logc3-selector")
                                    _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                    cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_lc3_live_p.bin"))
                                    lc3_live_p = (out / "_lc3_live_p.bin").read_bytes()[0]
                                _shot(cam, out, "11-photo-logc3-mainmenu")

                            cam.command("pmemsave", val=0x40F81F0CB, size=1, filename=str(out / "_lc3_eep_p.bin"))
                            cam.command("pmemsave", val=0x41E8A700E, size=2, filename=str(out / "_lc3_jtab.bin"))
                            cam.command("pmemsave", val=0x41D2477E8, size=8, filename=str(out / "_lc3_clit.bin"))
                            cam.command("pmemsave", val=0x41D244430, size=4, filename=str(out / "_lc3_r2yblk.bin"))
                            lc3_eep_p = (out / "_lc3_eep_p.bin").read_bytes()[0]
                            assert lc3_live_p == 0x1F, f"Photo live_ps expected 0x1F, got {lc3_live_p:#04x}"
                            assert lc3_eep_p == 0x1F, f"Photo eep_ps expected 0x1F, got {lc3_eep_p:#04x}"
                            assert _struct.unpack("<H", (out / "_lc3_jtab.bin").read_bytes())[0] != 0xFFD8, "R2Y JTAB[0x1F] not patched"
                            assert _struct.unpack("<Q", (out / "_lc3_clit.bin").read_bytes())[0] != 0x11E729D70, "Color table ptr not repointed"
                            r2yblk_insn = _struct.unpack("<I", (out / "_lc3_r2yblk.bin").read_bytes())[0]
                            assert (r2yblk_insn & 0xFC000000) == 0x14000000 and r2yblk_insn != 0x39473A60, (
                                f"06+0x80E430 R2Y black-level hook not patched: {r2yblk_insn:#010x}"
                            )
                            _verify_qmenu_cnea2("11b-photo-qmenu-logc3", (0, 0))

                            menu.tap("v")
                            time.sleep(2.5)
                            assert cam.osd()[2] == 4097, f"Expected Video LiveView (4097) after Photo->Video, got {cam.osd()[:4]}"
                            cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_lc3_vid_ps.bin"))
                            assert (out / "_lc3_vid_ps.bin").read_bytes()[0] == 0x1F, "Video live Photo Style not 0x1F"
                            _shot(cam, out, "12-video-logc3-liveview-38k30")
                            _verify_qmenu_cnea2("12b-video-qmenu-logc3", (1, 0))

                            # Navigate Video Main Menu: capture Page 0 Image Quality (4333), then re-park cursor at Rec Quality (4335)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            for _ in range(4):
                                if cam.osd()[2] in (4333, 4334, 4335):
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                            if cam.osd()[2] == 4335:
                                _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                            for _ in range(6):
                                scr_m = _snap_scr()
                                hi = scr_m.highlight(237, ITEMS, CYAN)
                                cat = scr_m.highlight(12, CATEGORIES, CYAN)
                                if hi is None and cat is None:
                                    break
                                _tap_wait(cam, menu, out, "left" if hi is not None else "right", 1.0, 4.0)
                            for _ in range(10):
                                scr_m = _snap_scr()
                                pg = _video_page_band(scr_m)
                                if pg == 0:
                                    break
                                if pg is None:
                                    _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                                    continue
                                _tap_wait(cam, menu, out, "up", 1.0, 4.0)
                            assert cam.osd()[2] == 4333, f"Expected Video Image Quality 1 (4333) for LogC3 shot, got {cam.osd()[:4]}"
                            _shot(cam, out, "13-video-logc3-mainmenu")

                            for _ in range(10):
                                scr_m = _snap_scr()
                                pg = _video_page_band(scr_m)
                                if pg == 2:
                                    break
                                if pg is None:
                                    _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                                    continue
                                _tap_wait(cam, menu, out, "down" if pg < 2 else "up", 1.0, 4.0)
                            for _ in range(4):
                                scr_m = _snap_scr()
                                if scr_m.highlight(237, ITEMS, CYAN) is not None:
                                    break
                                _tap_wait(cam, menu, out, "right", 1.0, 4.0)
                            for _ in range(8):
                                scr_m = _snap_scr()
                                hi = scr_m.highlight(237, ITEMS, CYAN)
                                if hi == 0:
                                    break
                                if hi is None:
                                    time.sleep(0.5)
                                    continue
                                _tap_wait(cam, menu, out, "up", 1.0, 4.0)
                            _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                            _tap_wait(cam, menu, out, "up", 0.9, 3.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            if cam.osd()[2] == 4384:
                                _tap_wait(cam, menu, out, "left", 0.8, 3.0)
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            hi = None
                            for _ in range(10):
                                if cam.osd()[1] == 501:
                                    _tap_wait(cam, menu, out, "esc", 0.8, 3.0)
                                scr = _snap_scr()
                                hi = scr.highlight(237, ITEMS, CYAN)
                                if hi is None:
                                    for idx, y in enumerate(ITEMS):
                                        r, g, b = scr.at(237, y)
                                        if r < 40 and b > 60 and b > r * 3:
                                            hi = idx
                                            break
                                if hi == 2:
                                    break
                                if hi is None:
                                    _tap_wait(cam, menu, out, "up", 1.0, 4.0)
                                    continue
                                _tap_wait(cam, menu, out, "down" if hi < 2 else "up", 1.0, 4.0)
                            assert hi == 2, f"Expected Image Format item hi==2 before poweroff, got {hi}"
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            assert cam.osd()[2] == 4335, f"Expected Rec Quality OSD (4335), got {cam.osd()[:4]}"
                            for _ in range(4):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.2, 4.0)
                            assert cam.osd()[2] == 4097, f"Expected Video LiveView (4097), got {cam.osd()[:4]}"
                            time.sleep(1.0)
                            _shot(cam, out, "14-video-logc3-liveview-ready")
                            if args.ps_order:
                                observe_ps_records(cam, out, 0x10014)
                        if args.verify_osd_isp:
                            import struct as _struct
                            print("=== Regression Check 4: P1.3 Built-in OSD, Fn Button Set & P2.5.1 ISP_CLEAN ===", flush=True)

                            def _read_ui_led(tag: str):
                                cam.command("pmemsave", val=args.core_ledger_pa + 0x4A0, size=32, filename=str(out / "_ui_led.bin"))
                                lw = _struct.unpack("<8I", (out / "_ui_led.bin").read_bytes())
                                print(
                                    f"  [OSD-UI:{tag}] hooks={lw[0]} fn_inj={lw[1]} pages={lw[2]} "
                                    f"open={lw[3]} frames={lw[4]} keys={lw[5]} fn_trig={lw[6]} diag={lw[7]}",
                                    flush=True,
                                )
                                return lw

                            # 4.0 Verify ABI v8 DKLG UI telemetry & zero Viewfinder HUD draws on LiveView when closed
                            ui_lw = _read_ui_led("init")
                            assert ui_lw[0] == 1 and ui_lw[1] == 1 and ui_lw[2] >= 1, f"UI init incomplete: {ui_lw}"
                            assert ui_lw[4] == 0, f"Expected zero OSD/HUD OpenVG draws on LiveView when closed, got {ui_lw}"

                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            assert cam.osd()[2] == 4335, f"Expected Rec Quality OSD (4335) before Fn menu, got {cam.osd()[:4]}"
                            _tap_wait(cam, menu, out, "down", 1.2, 4.0)
                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            for _ in range(4):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.2, 4.0)

                            # 4.1a Long-press physical Q button in LiveView (direct 0x4011 picker), with Custom->0x4037 fallback
                            hold_opened = False
                            cam.command("input-send-event", events=[{
                                "type": "key", "data": {"key": {"type": "qcode", "data": "tab"}, "down": True},
                            }])
                            for _ in range(12):
                                time.sleep(0.25)
                                if cam.osd()[2] == 0x4011:
                                    hold_opened = True
                                    break
                            cam.command("input-send-event", events=[{
                                "type": "key", "data": {"key": {"type": "qcode", "data": "tab"}, "down": False},
                            }])
                            time.sleep(0.4)
                            if hold_opened:
                                print("  [FN-HOLD] LiveView long-press Q directly opened Fn Picker (0x4011)!", flush=True)
                            else:
                                print("  [FN-HOLD] falling back to Custom -> Fn Button Set (0x4037)", flush=True)
                                for _ in range(4):
                                    if cam.osd()[2] == 4097:
                                        break
                                    _tap_wait(cam, menu, out, "esc", 0.8, 3.0)
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                for _ in range(6):
                                    scr_m = _snap_scr()
                                    if scr_m.highlight(12, CATEGORIES, CYAN) is not None:
                                        break
                                    _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                                for _ in range(8):
                                    scr_m = _snap_scr()
                                    cat = scr_m.highlight(12, CATEGORIES, CYAN)
                                    if cat == 2:
                                        break
                                    assert cat is not None, f"Lost category highlight (osd={cam.osd()[:4]})"
                                    _tap_wait(cam, menu, out, "down" if cat < 2 else "up", 1.0, 4.0)
                                _tap_wait(cam, menu, out, "right", 1.0, 4.0)

                            def _move_to_custom_page(target_pg: int) -> None:
                                for _ in range(10):
                                    scr_p = _snap_scr()
                                    cur_pg = scr_p.highlight(132, PAGES, CYAN)
                                    if cur_pg is None:
                                        _tap_wait(cam, menu, out, "left", 0.8, 3.0)
                                        _tap_wait(cam, menu, out, "right", 0.8, 3.0)
                                        continue
                                    if cur_pg == target_pg:
                                        return
                                    _tap_wait(cam, menu, out, "down" if cur_pg < target_pg else "up", 0.8, 3.0)

                            if not hold_opened:
                                found_fn_overview = False
                                for target_pg in (2, 3, 4, 1, 0, 5):
                                    _move_to_custom_page(target_pg)
                                    _tap_wait(cam, menu, out, "right", 0.9, 3.5)
                                    scr_p = _snap_scr()
                                    cur_hi = scr_p.highlight(237, ITEMS, CYAN)
                                    custom_page_osd = cam.osd()[2]
                                    print(f"  [FN-NAV] entered Custom page={target_pg} osd={custom_page_osd} hi={cur_hi}", flush=True)
                                    if custom_page_osd == 4097 or cur_hi is None:
                                        _tap_wait(cam, menu, out, "left", 0.8, 3.0)
                                        continue

                                    item_order = (3, 0, 1, 2, 4, 5, 6, 7) if target_pg == 2 else tuple(range(8))
                                    for wanted_it in item_order:
                                        for _ in range(10):
                                            hi_now = _snap_scr().highlight(237, ITEMS, CYAN)
                                            if hi_now == wanted_it:
                                                break
                                            assert hi_now is not None, f"Lost item highlight on Custom page={target_pg}"
                                            _tap_wait(cam, menu, out, "down" if hi_now < wanted_it else "up", 0.5, 3.0)
                                        _tap_wait(cam, menu, out, "ret", 0.9, 3.5)
                                        cur_osd = cam.osd()[2]
                                        print(f"  [FN-NAV] pg={target_pg} it={wanted_it} -> osd={cur_osd:#x} ({cur_osd})", flush=True)
                                        if cur_osd == 0x4037:
                                            found_fn_overview = True
                                            break
                                        if cur_osd != custom_page_osd and cur_osd != 4097:
                                            # Handle 2-item submenu ("Setting in REC mode" / "Setting in PLAY mode")
                                            _tap_wait(cam, menu, out, "ret", 0.9, 3.5)
                                            if cam.osd()[2] == 0x4037:
                                                found_fn_overview = True
                                                break
                                        for _ in range(4):
                                            if cam.osd()[2] == custom_page_osd or cam.osd()[2] == 4097:
                                                break
                                            _tap_wait(cam, menu, out, "esc", 0.8, 3.0)
                                        assert cam.osd()[2] != 4097, f"Exited to LiveView while probing Custom page={target_pg} it={wanted_it}"
                                    if found_fn_overview:
                                        break
                                    _tap_wait(cam, menu, out, "left", 0.9, 3.5)
                                assert found_fn_overview, f"Could not reach Fn Button Set overview (0x4037), osd={cam.osd()[:4]}"

                                # Step on 0x4037 (1/3) until Row 3 ((Q) Q.MENU, left col x=16 y=310, page 0) is highlighted in CYAN
                                q_selected = False
                                def _check_q_sel(tag: str) -> bool:
                                    cam.command("pmemsave", val=0x4160917E9, size=1, filename=str(out / "_fn_ov_pg.bin"))
                                    ov_pg = (out / "_fn_ov_pg.bin").read_bytes()[0]
                                    scr_f = _snap_scr()
                                    if ov_pg == 0 and scr_f.at(16, 310) in CYAN:
                                        print(f"  [FN-SEL] Highlighted (Q) Q.MENU at {tag} (ov_pg={ov_pg})", flush=True)
                                        return True
                                    return False

                                for step in range(36):
                                    if _check_q_sel(f"down#{step}"):
                                        q_selected = True
                                        break
                                    if not _tap_wait(cam, menu, out, "down", 0.7, 3.0):
                                        break
                                if not q_selected:
                                    for _ in range(3):
                                        cam.command("pmemsave", val=0x4160917E9, size=1, filename=str(out / "_fn_ov_pg.bin"))
                                        if (out / "_fn_ov_pg.bin").read_bytes()[0] == 0:
                                            break
                                        _tap_wait(cam, menu, out, "d", 0.8, 3.0)
                                    _tap_wait(cam, menu, out, "left", 0.7, 3.0)
                                    for step in range(12):
                                        if _check_q_sel(f"up#{step}"):
                                            q_selected = True
                                            break
                                        _tap_wait(cam, menu, out, "up", 0.7, 3.0)
                                assert q_selected, "Could not select (Q) Q.MENU (Row 3, x=16 y=310) on 0x4037"
                                _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                            assert cam.osd()[2] == 0x4011, f"Expected Fn picker (0x4011), got {cam.osd()[:4]}"

                            def _read_picker_cursor():
                                cam.command("pmemsave", val=0x4160917B8, size=12, filename=str(out / "_fn_picker.bin"))
                                raw_p = (out / "_fn_picker.bin").read_bytes()
                                return raw_p[0], raw_p[1], _struct.unpack_from("<H", raw_p, 2)[0], raw_p[10]

                            def _home_to_fn_cat40():
                                pg0, row0, fn0, col0 = _read_picker_cursor()
                                for _ in range(4):
                                    if col0 == 1:
                                        break
                                    _short_tap_wait(cam, out, "left", 0.04, 0.55, 2.0)
                                    pg0, row0, fn0, col0 = _read_picker_cursor()
                                for _ in range(48):
                                    if pg0 == 40 and row0 == 65:
                                        break
                                    _short_tap_wait(cam, out, "up", 0.04, 0.55, 2.0)
                                    pg0, row0, fn0, col0 = _read_picker_cursor()
                                assert pg0 == 40 and row0 == 65, (
                                    f"Could not reach Fn picker Page 1 (cat=40 sub=65), got cat={pg0} sub={row0} col={col0}"
                                )
                                for _ in range(4):
                                    if col0 == 2:
                                        break
                                    _short_tap_wait(cam, out, "right", 0.04, 0.55, 2.0)
                                    pg0, row0, fn0, col0 = _read_picker_cursor()
                                return pg0, row0, fn0, col0

                            cur_pg, cur_row, cur_fn, cur_col = _read_picker_cursor()
                            print(f"  [FN-PICK] entry: cat={cur_pg} sub={cur_row} fn={cur_fn:#06x} col={cur_col}", flush=True)
                            if cur_fn != 0x0130:
                                cur_pg, cur_row, cur_fn, cur_col = _home_to_fn_cat40()
                                for _ in range(12):
                                    if cur_fn == 0x0130 or cur_pg != 40:
                                        break
                                    _tap_wait(cam, menu, out, "down", 0.7, 3.0)
                                    cur_pg, cur_row, cur_fn, cur_col = _read_picker_cursor()
                                if cur_fn != 0x0130:
                                    for _ in range(16):
                                        if cur_fn == 0x0130 or cur_pg == 42:
                                            break
                                        _tap_wait(cam, menu, out, "up", 0.7, 3.0)
                                        cur_pg, cur_row, cur_fn, cur_col = _read_picker_cursor()
                            print(f"  [FN-PICK] target: cat={cur_pg} sub={cur_row} fn={cur_fn:#06x} col={cur_col}", flush=True)
                            assert cur_fn == 0x0130, f"Expected Lumen OSD (0x0130) highlighted, got fn={cur_fn:#06x} (cat={cur_pg} sub={cur_row})"
                            _shot(cam, out, "15-native-fn-menu-s5m2dk-osd")
                            _tap_wait(cam, menu, out, "ret", 1.2, 4.0)

                            cam.command("pmemsave", val=0x40F81FB5A, size=2, filename=str(out / "_fn_eep_q.bin"))
                            cam.command("pmemsave", val=0x41609256E, size=2, filename=str(out / "_fn_live_q.bin"))
                            fn_eep_q = _struct.unpack("<H", (out / "_fn_eep_q.bin").read_bytes())[0]
                            fn_live_q = _struct.unpack("<H", (out / "_fn_live_q.bin").read_bytes())[0]
                            print(f"  [FN-BIND] Q slot 0x14: eep={fn_eep_q:#06x} live={fn_live_q:#06x}", flush=True)
                            assert fn_eep_q == 0x0130 and fn_live_q == 0x0130, (
                                f"Failed to bind Lumen OSD to Q: eep={fn_eep_q:#x} live={fn_live_q:#x}"
                            )

                            for _ in range(5):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 1.0, 4.0)
                            assert cam.osd()[2] == 4097, f"Expected LiveView (4097), got {cam.osd()[:4]}"

                            # 4.1b Navigate Main Menu -> My Menu (cat 5, User Icon) -> Add (0x70BC) -> Add & Launch Lumen OSD (0x039B)
                            def _read_mm_sel() -> int:
                                cam.command("pmemsave", val=0x4160917BA, size=2, filename=str(out / "_mm_sel.bin"))
                                return _struct.unpack("<H", (out / "_mm_sel.bin").read_bytes())[0]

                            def _read_mm_arr0():
                                cam.command("pmemsave", val=0x40F82052C, size=2, filename=str(out / "_mm_eep0.bin"))
                                cam.command("pmemsave", val=0x416092F40, size=2, filename=str(out / "_mm_live0.bin"))
                                return (
                                    _struct.unpack("<H", (out / "_mm_eep0.bin").read_bytes())[0],
                                    _struct.unpack("<H", (out / "_mm_live0.bin").read_bytes())[0],
                                )

                            _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                            for _ in range(6):
                                scr_m = _snap_scr()
                                if scr_m.highlight(12, CATEGORIES, CYAN) is not None:
                                    break
                                _tap_wait(cam, menu, out, "left", 1.0, 4.0)
                            for _ in range(8):
                                scr_m = _snap_scr()
                                cat = scr_m.highlight(12, CATEGORIES, CYAN)
                                if cat == 2:
                                    break
                                assert cat is not None, f"Lost category highlight seeking Custom before My Menu (osd={cam.osd()[:4]})"
                                _tap_wait(cam, menu, out, "down" if cat < 2 else "up", 1.0, 4.0)
                            # In S5M2 Main Menu left rail: 2=Custom, 3=Setup, 4=My Menu (User Icon), 5=Playback
                            _short_tap_wait(cam, out, "down", 0.04, 0.7, 3.0)
                            _short_tap_wait(cam, out, "down", 0.04, 0.7, 3.0)
                            _tap_wait(cam, menu, out, "right", 1.0, 4.0)
                            print(f"  [MM-NAV] entered My Menu osd={cam.osd()[:4]} sel={_read_mm_sel():#06x}", flush=True)

                            found_add_scr = False
                            for mm_try in range(10):
                                sel_id = _read_mm_sel()
                                print(f"  [MM-TRY] i={mm_try} osd={cam.osd()[2]:#x} sel={sel_id:#06x}", flush=True)
                                if sel_id == 0x01E5:
                                    _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                                    dl_mm = time.monotonic() + 3.0
                                    while time.monotonic() < dl_mm:
                                        if cam.osd()[2] == 0x70BC:
                                            found_add_scr = True
                                            break
                                        time.sleep(0.25)
                                    if found_add_scr:
                                        break
                                    _short_tap_wait(cam, out, "ret", 0.04, 1.2, 4.0)
                                    dl_mm = time.monotonic() + 3.0
                                    while time.monotonic() < dl_mm:
                                        if cam.osd()[2] == 0x70BC:
                                            found_add_scr = True
                                            break
                                        time.sleep(0.25)
                                    if found_add_scr:
                                        break
                                if sel_id == 0x01D5:
                                    _tap_wait(cam, menu, out, "ret", 1.0, 4.0)
                                    for _ in range(6):
                                        if _read_mm_sel() == 0x01E5:
                                            _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                                            dl_mm = time.monotonic() + 3.0
                                            while time.monotonic() < dl_mm:
                                                if cam.osd()[2] == 0x70BC:
                                                    found_add_scr = True
                                                    break
                                                time.sleep(0.25)
                                            if found_add_scr:
                                                break
                                        _tap_wait(cam, menu, out, "down", 0.6, 3.0)
                                    if found_add_scr:
                                        break
                                _tap_wait(cam, menu, out, "down", 0.7, 3.0)
                            assert found_add_scr and cam.osd()[2] == 0x70BC, (
                                f"Could not reach My Menu Add screen (0x70BC), osd={cam.osd()[:4]} sel={_read_mm_sel():#x}"
                            )
                            _shot(cam, out, "15b-mymenu-add-s5m2dk-osd")

                            # Row 0 on 0x70BC is Lumen OSD (0x039B); select & confirm dialog 0x70BD
                            _tap_wait(cam, menu, out, "ret", 1.0, 4.0)
                            eep_mm0, live_mm0 = _read_mm_arr0()
                            if eep_mm0 != 0x039B:
                                _tap_wait(cam, menu, out, "left", 0.6, 3.0)
                                _tap_wait(cam, menu, out, "ret", 1.0, 4.0)
                                eep_mm0, live_mm0 = _read_mm_arr0()
                            if eep_mm0 != 0x039B:
                                _tap_wait(cam, menu, out, "up", 0.6, 3.0)
                                _tap_wait(cam, menu, out, "ret", 1.0, 4.0)
                                eep_mm0, live_mm0 = _read_mm_arr0()
                            print(f"  [MM-ADD] slot0 eep={eep_mm0:#06x} live={live_mm0:#06x}", flush=True)
                            assert eep_mm0 == 0x039B and live_mm0 == 0x039B, (
                                f"Failed adding 0x039B to My Menu: eep={eep_mm0:#x} live={live_mm0:#x}"
                            )

                            # Navigate back to My Menu root & highlight 0x039B, then click SET to launch OSD directly
                            for _ in range(4):
                                if cam.osd()[2] != 0x70BC and cam.osd()[2] != 0x70BD and cam.osd()[2] != 0x70BB:
                                    break
                                _tap_wait(cam, menu, out, "esc", 0.9, 3.5)
                            for _ in range(10):
                                if _read_mm_sel() == 0x039B:
                                    break
                                _tap_wait(cam, menu, out, "up", 0.6, 3.0)
                            assert _read_mm_sel() == 0x039B, f"Could not focus 0x039B in My Menu: sel={_read_mm_sel():#x}"
                            _shot(cam, out, "15c-mymenu-entry-added")

                            # 4.2 Click Lumen OSD inside My Menu (User Icon) to open OSD!
                            base_frames = _read_ui_led("pre-open")[4]
                            _tap_wait(cam, menu, out, "ret", 1.2, 4.0)
                            ui_open = (0,) * 8
                            for _ in range(12):
                                ui_open = _read_ui_led("open")
                                if ui_open[3] == 1 and ui_open[4] > base_frames and ui_open[6] >= 1:
                                    break
                                time.sleep(0.25)
                            assert ui_open[3] == 1 and ui_open[4] > base_frames and ui_open[6] >= 1, (
                                f"OSD did not open/render (base_frames={base_frames}): {ui_open}"
                            )
                            def _read_disp_vote() -> int:
                                cam.command("pmemsave", val=0x415CF2883, size=1, filename=str(out / "_disp_vote.bin"))
                                return (out / "_disp_vote.bin").read_bytes()[0]

                            probe = LumenProbe(cam, menu, out)
                            probe.expect(0, 0, 0, 1)
                            probe.shot("16-osd-isp-clean-stock")
                            vote_open = _read_disp_vote()
                            print(f"  [OSD-VOTE] open={vote_open:#04x}", flush=True)
                            assert vote_open == 0xFC, f"Expected DISP disp0 slot19 vote=0xFC (GR0-only hide, GR1+Video live), got {vote_open:#x}"
                            cam.command("pmemsave", val=0x402C00000, size=80, filename=str(out / "_ui_vg.bin"))
                            cam.command("pmemsave", val=0x402C00000 + 864, size=4, filename=str(out / "_ui_vg_ready.bin"))
                            ui_vgw = _struct.unpack("<20I", (out / "_ui_vg.bin").read_bytes())
                            vg_ready = _struct.unpack("<I", (out / "_ui_vg_ready.bin").read_bytes())[0]
                            ppm16 = (out / "16-osd-isp-clean-stock.ppm").read_bytes()
                            pix16 = ppm16[ppm16.find(b"\n255\n") + 5:]
                            mid_nz = sum(
                                1
                                for y in range(100, 560, 8)
                                for x in range(20, 940, 8)
                                if pix16[(y * 960 + x) * 3 : (y * 960 + x) * 3 + 3] != b"\x00\x00\x00"
                            )
                            print(f"  [OSD-VIS] mid_nz={mid_nz} last_vg_err={ui_vgw[18]:#x} vg_ready={vg_ready}", flush=True)
                            assert mid_nz >= 500, (
                                f"16-osd-isp-clean-stock.ppm rendered blank (mid_nz={mid_nz}, "
                                f"last_vg_err={ui_vgw[18]:#x}, vg_ready={vg_ready}, ui={ui_open})"
                            )

                            # Choose Safe B1 with one commit from the preset list.
                            _tap_wait(cam, menu, out, "ret", 0.8, 3.5)
                            # Older v8 modules acted on the first SET. The v9 modal
                            # state is appended after the unchanged navigation/trace layout.
                            if cam.words(OSD_OPTION_STATE_PA, 1)[0] == 1:
                                probe.shot("16c-isp-preset-options")
                                _tap_wait(cam, menu, out, "down", 0.7, 3.5)
                                _tap_wait(cam, menu, out, "ret", 1.0, 4.0)
                            elif args.shutter_menu:
                                raise AssertionError("ISP preset did not open")
                            time.sleep(0.4)
                            for label, pa, exp in (
                                ("3DNR Alpha", 0x41DA61544, 0x52800023),
                                ("YNR",        0x41DABEEE8, 0xB92F001F),
                                ("EdgeNR",     0x41DABF030, 0x52800003),
                                ("CNR OTF",    0x41DA69C78, 0xD503201F),
                                ("Sharp IQ H", 0x41DABF634, 0x3824687F),
                            ):
                                cam.command("pmemsave", val=pa, size=4, filename=str(out / "_isp_chk.bin"))
                                got_w = _struct.unpack("<I", (out / "_isp_chk.bin").read_bytes())[0]
                                assert got_w == exp, f"{label} @ {pa:#x}: got {got_w:#010x} != {exp:#010x}"
                            probe.shot("17-osd-isp-clean-b1")

                            probe.exercise(args)
                            time.sleep(0.4)
                            ui_closed_mm = _read_ui_led("closed-mm")
                            assert ui_closed_mm[3] == 0 and ui_closed_mm[5] >= 10, f"OSD close from My Menu mismatch: {ui_closed_mm}"
                            _shot_nonblank(cam, out, "20b-mymenu-after-close")
                            for _ in range(5):
                                if cam.osd()[2] == 4097:
                                    break
                                _tap_wait(cam, menu, out, "esc", 0.9, 3.5)
                            assert cam.osd()[2] == 4097, f"Expected LiveView (4097), got {cam.osd()[:4]}"

                            q_frames0 = _read_ui_led("pre-q-open")[4]
                            _tap_wait(cam, menu, out, "tab", 1.2, 4.0)
                            ui_qopen = (0,) * 8
                            for _ in range(12):
                                ui_qopen = _read_ui_led("q-open")
                                if ui_qopen[3] == 1 and ui_qopen[4] > q_frames0:
                                    break
                                time.sleep(0.25)
                            assert ui_qopen[3] == 1 and ui_qopen[4] > q_frames0, f"Q button failed to open OSD from LiveView: {ui_qopen}"

                            probe.press("tab")
                            if args.shutter_menu:
                                time.sleep(1.5)
                                _shot_nonblank(cam, out, "20c-liveview-burst")
                                probe.check_hud("20c-liveview-burst", True)
                                probe.press("tab")
                                probe.tab(2)
                                probe.expect(2, 0, 1)
                                probe.press("up", "left", "tab")
                            time.sleep(0.5)
                            ui_closed = _read_ui_led("closed")
                            vote_closed = _read_disp_vote()
                            print(f"  [OSD-VOTE] closed={vote_closed:#04x}", flush=True)
                            assert ui_closed[3] == 0, f"OSD did not close: {ui_closed}"
                            assert vote_closed == 0xFF, f"Expected DISP disp0 slot19 vote=0xFF after close, got {vote_closed:#x}"
                            _shot_nonblank(cam, out, "21-liveview-clean-no-hud")
                            probe.check_hud("21-liveview-clean-no-hud", False)
                            if args.shutter_menu:
                                probe.press("tab")
                                probe.tab(2)
                                probe.expect(2, 0, 0)
                                probe.press("right", "tab")
                        print("ALL QEMU REGRESSION CHECKS PASSED!", flush=True)

                    # === Feature 3: sd_loader / .LMOD (state block + module sentinel) ===
                    if args.lmod_state_pa is not None:
                        import struct as _struct
                        state = out / "_lmod_state.bin"
                        sent = out / "_lmod_sentinel.bin"
                        log_bin = out / "_lmod_log.bin"
                        dl_s = time.monotonic() + 15
                        words = (0,) * 16
                        while True:
                            cam.command("pmemsave", val=args.lmod_state_pa, size=0x40,
                                        filename=str(state))
                            words = _struct.unpack("<16I", state.read_bytes())
                            if words[0] == 0x5453444C and ((words[2] == 1 and words[3] == 0) or args.lmod_allow_uninit):
                                break
                            if args.lmod_allow_uninit and time.monotonic() > dl_s - 10:
                                break
                            if time.monotonic() > dl_s:
                                break
                            time.sleep(1.0)
                        cam.command("pmemsave", val=args.lmod_state_pa + 0x30, size=0xF0,
                                    filename=str(log_bin))
                        lmod_log = log_bin.read_bytes().split(b"\0", 1)[0].decode("ascii", "replace")
                        cam.command("pmemsave", val=args.lmod_state_pa + 0x1000, size=0x40,
                                    filename=str(sent))
                        sentinel = _struct.unpack("<16I", sent.read_bytes())
                        print(f"  [LMOD] state: magic={words[0]:#010x} done={words[2]} busy={words[3]} "
                              f"calls={words[4]} attempts={words[5]} last_rc={words[6]} "
                              f"flags={words[7]:#010x} loaded={words[8]} rollback={words[9]} "
                              f"tag={words[10]:#010x} log={lmod_log!r}", flush=True)
                        print(f"  [LMOD] sentinel: {[hex(w) for w in sentinel[:8]]}", flush=True)
                        if args.lmod_allow_uninit and words[0] == 0:
                            print("  [LMOD] state uninitialized (no card / mount skipped)", flush=True)
                        else:
                            assert words[0] == 0x5453444C, "LMOD state magic missing (hook never ran)"
                            if not args.lmod_allow_uninit:
                                assert words[2] == 1, "LMOD loader did not finish"
                                assert words[3] == 0, "LMOD loader still busy"
                            assert words[6] == args.lmod_expect_rc, (
                                f"LMOD last_rc={words[6]}, expected {args.lmod_expect_rc}")
                        if args.verify_lmod_reentry:
                            probe = out / "_lmod_probe.bin"
                            cam.command("pmemsave", val=args.lmod_state_pa + 0x12C, size=4, filename=str(probe))
                            probe_rc = int.from_bytes(probe.read_bytes(), "little")
                            assert words[1] == 3 and words[8] >= 2 and probe_rc == 0, (
                                f"expected successful L1 re-entry, version={words[1]} "
                                f"loaded={words[8]} probe_rc={probe_rc}")
                        if args.lmod_expect_flags_mask:
                            assert (words[7] & args.lmod_expect_flags_mask) == args.lmod_expect_flags_val, (
                                f"LMOD flags={words[7]:#x} & {args.lmod_expect_flags_mask:#x} != {args.lmod_expect_flags_val:#x}"
                            )
                        if args.lmod_expect_tag is not None:
                            assert sentinel[0] == 0x4C4D4F44, "module did not run"
                            assert sentinel[1] == args.lmod_expect_tag, (
                                f"module tag {sentinel[1]:#010x} != {args.lmod_expect_tag:#010x}")
                        for i, exp_s in enumerate(args.lmod_expect_sent):
                            if exp_s is not None:
                                assert sentinel[i] == exp_s, (
                                    f"sentinel[{i}]={sentinel[i]:#010x} != {exp_s:#010x}"
                                )
                        for spec in args.lmod_expect_scratch_u32:
                            off_s, val_s = spec.split(":", 1)
                            off_i = int(off_s, 0)
                            val_i = int(val_s, 0)
                            scr_f = out / f"_lmod_scr_{off_i:x}.bin"
                            cam.command("pmemsave", val=args.lmod_state_pa + 0xA000 + off_i,
                                        size=4, filename=str(scr_f))
                            got_v = _struct.unpack("<I", scr_f.read_bytes())[0]
                            assert got_v == val_i, f"scratch+{off_i:#x}={got_v:#x} != {val_i:#x}"
                        print("  [LMOD] checks passed", flush=True)

                    # === Feature 4: L2 Core Ledger & A/B KV checks ===
                    core_loaded_names: set[str] = set()
                    if args.core_ledger_pa is not None:
                        import struct as _struct
                        led_bin = out / "_core_ledger.bin"
                        clog_bin = out / "_core_log.bin"
                        cam.command("pmemsave", val=args.core_ledger_pa, size=0x30, filename=str(led_bin))
                        cw = _struct.unpack("<12I", led_bin.read_bytes())
                        cam.command("pmemsave", val=args.core_ledger_pa + 0x30, size=0x100, filename=str(clog_bin))
                        clog = clog_bin.read_bytes().split(b"\0", 1)[0].decode("ascii", "replace")
                        print(
                            f"  [CORE] ledger: magic={cw[0]:#010x} ver={cw[1]} list_found={cw[2]} "
                            f"listed={cw[3]} loaded={cw[4]} failed={cw[5]} "
                            f"kv_slot={cw[6]} kv_gen={cw[7]} kv_flushes={cw[8]} kv_pruned={cw[9]} "
                            f"rb={cw[10]} backup={cw[11]} log={clog!r}",
                            flush=True,
                        )
                        assert cw[0] == 0x474C4B44, f"Bad core ledger magic {cw[0]:#010x}"
                        assert cw[2] == 1, "LIST.TXT was not found"
                        exp_failed = 0 if args.core_expect_failed is None else args.core_expect_failed
                        records = []
                        for idx in range(min(cw[3], 16)):
                            rec_bin = out / f"_core_rec{idx}.bin"
                            cam.command("pmemsave", val=args.core_ledger_pa + 0x130 + idx * 0x30,
                                        size=0x30, filename=str(rec_bin))
                            r_raw = rec_bin.read_bytes()
                            r_name = r_raw[:16].split(b"\0", 1)[0].decode("ascii", "replace")
                            r_va, r_sz, r_crc, r_rc, r_st, flags = _struct.unpack_from("<QIIiBB", r_raw, 16)
                            records.append((r_name, r_va, r_sz))
                            if args.ps_order:
                                assert r_name in {"LITE60.LMD", "PS_MGR.LMD", "CINEA2.LMD", "LOGC3.LMD"}
                                artifact = (ROOT / "work/plugin-psmgr" / r_name).read_bytes()
                                assert (r_sz, r_crc) == (struct.unpack_from("<I", artifact, 28)[0],
                                                         struct.unpack_from("<I", artifact, 36)[0])
                            r_patches = _struct.unpack_from("<I", r_raw, 40)[0]
                            print(
                                f"  [CORE] rec{idx}: name={r_name!r} va={r_va:#x} size={r_sz} "
                                f"crc={r_crc:#010x} init_rc={r_rc} status={r_st} patches={r_patches}",
                                flush=True,
                            )
                            if args.lumen_scenario == "missing-flash" and r_name == "FLSHFST.LMD":
                                # Explicitly disabled at mount. The pending re-enable
                                # must not install any live patch before reboot.
                                assert (r_st, r_rc, r_va, r_sz, r_crc, r_patches) == (7, 0, 0, 0, 0, 0)
                                assert not (flags & (1 << 2)), "Flash Fast still marked DESIRED_OFF"
                            elif exp_failed == 0:
                                assert r_st == 0 and r_rc == 0, (
                                    f"Core rec{idx} ({r_name}) failed: status={r_st} init_rc={r_rc}"
                                )
                            if r_st == 0:
                                core_loaded_names.add(r_name)
                        production = 7 + sum(n in core_loaded_names for n in ("DUALFMT.LMD", "LUTPLUS.LMD"))
                        if args.lumen_scenario == "missing-flash":
                            assert cw[3:6] == (production, production - 1, 0)
                            assert [name for name, _, _ in records].count("FLSHFST.LMD") == 1
                        if args.lumen_scenario == "category-plugin":
                            assert cw[3:6] == (production + 1, production + 1, 0)
                            assert "CATTEST.LMD" in core_loaded_names
                        if args.shutter_raw:
                            assert "SHUTTER.LMD" in core_loaded_names
                            check_shutter_pcm(cam, out, args.shutter_raw, False)
                        if args.ps_order:
                            styles = ["CINEA2.LMD", "LOGC3.LMD"]
                            if args.ps_order == "reverse":
                                styles.reverse()
                            assert [r[0] for r in records] == ["PS_MGR.LMD", "LITE60.LMD", *styles]
                            assert cw[4:6] == (4, 0)
                            assert records[2][1] + records[2][2] <= 0x102AA0000
                            assert records[3][1] == 0x102AE0000
                            check_ps_isp(cam, out, records)
                        assert cw[5] == exp_failed, f"Core reported failed_count={cw[5]} != expected {exp_failed}"
                        if args.core_expect_loaded is not None:
                            assert cw[4] == args.core_expect_loaded, (
                                f"core loaded={cw[4]} != expected {args.core_expect_loaded}"
                            )
                        if args.core_expect_kv_gen is not None:
                            assert cw[7] == args.core_expect_kv_gen, (
                                f"core kv_gen={cw[7]} != expected {args.core_expect_kv_gen}"
                            )
                        if args.core_expect_kv_slot is not None:
                            assert cw[6] == args.core_expect_kv_slot, (
                                f"core kv_slot={cw[6]} != expected {args.core_expect_kv_slot}"
                            )
                        # Inspect ABI v4/v5/v6 telemetry at ledger+0x458..+0x49C
                        ext_bin = out / "_core_ext.bin"
                        ext5_bin = out / "_core_ext5.bin"
                        ext6_bin = out / "_core_ext6.bin"
                        cam.command("pmemsave", val=args.core_ledger_pa + 0x458, size=0x20, filename=str(ext_bin))
                        cam.command("pmemsave", val=args.core_ledger_pa + 0x478, size=0x18, filename=str(ext5_bin))
                        cam.command("pmemsave", val=args.core_ledger_pa + 0x490, size=0x10, filename=str(ext6_bin))
                        ew = _struct.unpack("<8I", ext_bin.read_bytes())
                        ew5 = _struct.unpack("<6I", ext5_bin.read_bytes())
                        ew6 = _struct.unpack("<4I", ext6_bin.read_bytes())
                        print(
                            f"  [CORE] ext: pwroff_hook={ew[0]} pwroff_calls={ew[1]} "
                            f"last_mode={ew[2]} deinit_ran={ew[3]} rolled={ew[4]} "
                            f"heap_freed={ew[5]} arena_used={ew[6]} arena_blocks={ew[7]}",
                            flush=True,
                        )
                        print(
                            f"  [CORE] ext5: hook_sites={ew5[0]} hook_nodes={ew5[1]} "
                            f"cave_chunks={ew5[2]} cave_bytes={ew5[3]} "
                            f"oneshot={ew5[4]} pwroff_hooks={ew5[5]}",
                            flush=True,
                        )
                        print(
                            f"  [CORE] ext6: gset_count={ew6[0]} gset_restored={ew6[1]} "
                            f"gset_synced={ew6[2]} gset_reverted={ew6[3]}",
                            flush=True,
                        )
                        print("  [CORE] checks passed", flush=True)

                        if args.test_p12_hooks:
                            tel_bin = out / "_p12_tel.bin"
                            s5hk_bin = out / "_p12_s5hk.bin"
                            onesh_bin = out / "_p12_onesh.bin"
                            site0_bin = out / "_p12_site0.bin"
                            site1_bin = out / "_p12_site1.bin"
                            cam.command("pmemsave", val=0x402A44100, size=80, filename=str(tel_bin))
                            cam.command("pmemsave", val=0x402BE0000, size=32, filename=str(s5hk_bin))
                            cam.command("pmemsave", val=0x41CBD0C60, size=4, filename=str(onesh_bin))
                            cam.command("pmemsave", val=0x41D212970, size=4, filename=str(site0_bin))
                            cam.command("pmemsave", val=0x41D212AF8, size=4, filename=str(site1_bin))

                            tw = _struct.unpack("<14I2Q2I", tel_bin.read_bytes())
                            hkw = _struct.unpack("<8I", s5hk_bin.read_bytes())
                            onesh_mark = _struct.unpack("<I", onesh_bin.read_bytes())[0]
                            s0_insn = _struct.unpack("<I", site0_bin.read_bytes())[0]
                            s1_insn = _struct.unpack("<I", site1_bin.read_bytes())[0]

                            print(
                                f"  [P1.2] tel: magic={tw[0]:#010x} a={tw[1]} b={tw[2]} neg={tw[3]:#x} "
                                f"st={tw[4]}({tw[5]:#x}) a_in={tw[6]} b_in={tw[7]} a_bl={tw[8]} b_bl={tw[9]} "
                                f"sync={tw[11]:#x} fp_b={tw[12]} cave_ok={tw[13]} "
                                f"cave0={tw[14]:#x} cave1={tw[15]:#x}",
                                flush=True,
                            )
                            print(
                                f"  [P1.2] S5HK: magic={hkw[0]:#010x} ver={hkw[1]} sites={hkw[2]} "
                                f"nodes={hkw[3]} installs={hkw[4]} removes={hkw[5]} "
                                f"rej_unsafe={hkw[6]} rej_guard={hkw[7]} onesh={onesh_mark:#010x}",
                                flush=True,
                            )
                            assert tw[0] == 0x53544B48, f"bad HKTS magic {tw[0]:#x}"
                            assert tw[1] == 1 and tw[2] == 1, f"HOOKA/HOOKB init incomplete: {tw[1]}, {tw[2]}"
                            assert tw[3] == 0xFF, f"negative guards bitmask {tw[3]:#x} != 0xff"
                            assert tw[4] == 1 and tw[5] == 0x01231303, f"3-node selftest failed: ok={tw[4]} seq={tw[5]:#x}"
                            assert tw[6] > 0 and tw[7] > 0, f"live inline counts zero: a={tw[6]} b={tw[7]}"
                            assert tw[8] > 0 and tw[9] > 0, f"live bl counts zero: a={tw[8]} b={tw[9]}"
                            assert tw[11] == 0x1234, f"sync chain order {tw[11]:#x} != 0x1234"
                            assert tw[12] == 1 and tw[13] == 1, f"fp_b={tw[12]} cave_ok={tw[13]}"
                            assert 0x11CB2A310 <= tw[14] < 0x11DB081A0, f"unexpected cave0 VA {tw[14]:#x}"
                            assert 0x11CB2A310 <= tw[15] < 0x11DB081A0, f"unexpected cave1 VA {tw[15]:#x}"

                            p12_cave0_pa = 0x400000000 + (tw[14] - 0x100000000)
                            p12_cave1_pa = 0x400000000 + (tw[15] - 0x100000000)
                            cam.command("pmemsave", val=p12_cave0_pa, size=16, filename=str(out / "_p12_cave0_pre.bin"))
                            cam.command("pmemsave", val=p12_cave1_pa, size=16, filename=str(out / "_p12_cave1_pre.bin"))
                            c0_w = _struct.unpack("<2IQ", (out / "_p12_cave0_pre.bin").read_bytes())
                            c1_w = _struct.unpack("<2IQ", (out / "_p12_cave1_pre.bin").read_bytes())
                            assert c0_w[0] == 0x58000050 and c0_w[1] == 0xD61F0200, f"bad cave0 stub {c0_w!r}"
                            assert c1_w[0] == 0x58000050 and c1_w[1] == 0xD61F0200, f"bad cave1 stub {c1_w!r}"

                            assert hkw[0] == 0x4B483553 and hkw[1] == 1, f"bad S5HK header {hkw[:2]!r}"
                            min_sites, min_nodes = (5, 7) if not args.lmod_only else (2, 4)
                            assert hkw[2] >= min_sites and hkw[3] >= min_nodes, (
                                f"expected >={min_sites} sites / >={min_nodes} nodes, got {hkw[2]}/{hkw[3]}"
                            )
                            assert hkw[6] >= 4 and hkw[7] >= 4, f"expected negative rejections >=4, got {hkw[6:8]}"
                            assert s0_insn != 0xA9BA53F3 and s1_insn != 0x9420228A, "live sites not patched"
                            assert onesh_mark == 0x4F4E4553, f"ONESH marker mismatch: {onesh_mark:#010x}"
                            assert ew5[4] >= 1, f"expected oneshot_reclaimed >= 1, got {ew5[4]}"

                            # Verify ONESH reclaimed load_va==0 and FPBAD rejected with 0 patches
                            rec_map = {}
                            for idx in range(min(cw[3], 16)):
                                r_raw = (out / f"_core_rec{idx}.bin").read_bytes()
                                r_name = r_raw[:16].split(b"\0", 1)[0].decode("ascii", "replace")
                                r_va, _, _, r_rc, r_st = _struct.unpack_from("<QIIiB", r_raw, 16)
                                r_patches = _struct.unpack_from("<I", r_raw, 40)[0]
                                rec_map[r_name] = (r_va, r_rc, r_st, r_patches)
                            assert rec_map["ONESH.LMD"][0] == 0 and rec_map["ONESH.LMD"][2] == 0, (
                                f"ONESH not reclaimed cleanly: {rec_map.get('ONESH.LMD')!r}"
                            )
                            assert rec_map["FPBAD.LMD"][2] == 6 and rec_map["FPBAD.LMD"][3] == 0, (
                                f"FPBAD did not fail closed with 0 patches: {rec_map.get('FPBAD.LMD')!r}"
                            )
                            print("  [P1.2] checks passed", flush=True)

                    if args.heap_meta_pa is not None:
                        import struct as _struct
                        h_bin = out / "_heap_meta.bin"
                        cam.command("pmemsave", val=args.heap_meta_pa, size=0x50, filename=str(h_bin))
                        h_raw = h_bin.read_bytes()
                        (
                            h_magic, h_ver, h_blk_cnt, h_active,
                            h_allocs, h_frees, h_reused, _,
                            h_smu_id, h_pa, h_va, h_slab_sz, h_used, h_peak,
                        ) = _struct.unpack_from("<8I6Q", h_raw, 0)
                        print(
                            f"  [HEAP] magic={h_magic:#010x} ver={h_ver} smu_id={h_smu_id:#x} "
                            f"pa={h_pa:#x} va={h_va:#x} slab={h_slab_sz} used={h_used} "
                            f"peak={h_peak} active={h_active} blocks={h_blk_cnt} reused={h_reused}",
                            flush=True,
                        )
                        assert h_magic == 0x50483553, f"Bad heap magic {h_magic:#010x}"
                        if args.verify_lmod_reentry:
                            assert h_reused >= 1, "Core did not reuse its managed heap on re-entry"
                            print("  [LMOD] Phase-2 re-entry and heap reuse verified", flush=True)
                        if args.heap_expect_slab_size is not None:
                            assert h_slab_sz == args.heap_expect_slab_size, (
                                f"heap slab_size={h_slab_sz} != expected {args.heap_expect_slab_size}"
                            )
                        if args.heap_expect_used is not None:
                            assert h_used == args.heap_expect_used, (
                                f"heap used={h_used} != expected {args.heap_expect_used}"
                            )
                        if args.heap_expect_smu_zero:
                            assert h_smu_id == 0 and h_active == 0, (
                                f"expected released SMU heap, got smu_id={h_smu_id:#x} active={h_active}"
                            )
                        print("  [HEAP] checks passed", flush=True)

                    if args.test_poweroff:
                        import struct as _struct
                        assert args.core_ledger_pa is not None, "--test-poweroff requires --core-ledger-pa"
                        assert args.heap_meta_pa is not None, "--test-poweroff requires --heap-meta-pa"
                        assert args.lmod_state_pa is not None, "--test-poweroff requires --lmod-state-pa"
                        if "CATTEST.LMD" in core_loaded_names:
                            cat_owner = next(i for i, rec in enumerate(records) if rec[0] == "CATTEST.LMD")
                            LumenProbe(cam, menu, out).check_mount_tables(cat_owner)

                        # Switch back to 4K 60p (0x01F9) before shutdown if not already active
                        if not args.lmod_only and args.lumen_scenario != "lut-bank":
                            cam.command("pmemsave", val=0x416092C7C, size=2, filename=str(out / "_pre_qid_chk.bin"))
                            cur_qid = _struct.unpack("<H", (out / "_pre_qid_chk.bin").read_bytes())[0]
                            if (cur_qid & 0x7FFF) != 0x01F9:
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                assert cam.osd()[2] == 4335, f"Expected Rec Quality OSD (4335) before pre-flush test, got {cam.osd()[:4]}"
                                _tap_wait(cam, menu, out, "down", 1.2, 4.0)
                                _tap_wait(cam, menu, out, "ret", 1.5, 5.0)
                                for _ in range(4):
                                    if cam.osd()[2] == 4097:
                                        break
                                    _tap_wait(cam, menu, out, "esc", 1.2, 4.0)
                                time.sleep(1.0)

                        # Verify both power-off & pre-flush hooks are armed and active custom settings are 0x01F9 / 0x1D
                        hook_bin = out / "_pwroff_hook_pre.bin"
                        tramp_bin = out / "_pwroff_tramp_pre.bin"
                        prehook_bin = out / "_preflush_hook_pre.bin"
                        pretramp_bin = out / "_preflush_tramp_pre.bin"
                        cam.command("pmemsave", val=0x41CF3E7F0, size=4, filename=str(hook_bin))
                        cam.command("pmemsave", val=0x41CB9F0B0, size=16, filename=str(tramp_bin))
                        cam.command("pmemsave", val=0x41D023C10, size=4, filename=str(prehook_bin))
                        cam.command("pmemsave", val=0x41CB9F0C0, size=16, filename=str(pretramp_bin))
                        pre_hook = _struct.unpack("<I", hook_bin.read_bytes())[0]
                        pre_flush_hook = _struct.unpack("<I", prehook_bin.read_bytes())[0]
                        assert pre_hook != 0xA9BB53F3, f"poweroff hook not armed: {pre_hook:#x}"
                        assert any(tramp_bin.read_bytes()), "poweroff trampoline is unexpectedly zero"
                        assert pre_flush_hook != 0xF81F0FFE, f"pre-flush hook not armed: {pre_flush_hook:#x}"
                        assert any(pretramp_bin.read_bytes()), "pre-flush trampoline is unexpectedly zero"
                        if not args.lmod_only and args.lumen_scenario != "lut-bank":
                            cam.command("pmemsave", val=0x40F820268, size=2, filename=str(out / "_eep_qid_pre.bin"))
                            cam.command("pmemsave", val=0x416092C7C, size=2, filename=str(out / "_live_qid_pre.bin"))
                            cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_live_style_pre.bin"))
                            cam.command("pmemsave", val=0x40F81F0CB, size=1, filename=str(out / "_eep_psm_pre.bin"))
                            cam.command("pmemsave", val=0x40F81F6B5, size=1, filename=str(out / "_eep_psv_pre.bin"))
                            cam.command("pmemsave", val=args.core_ledger_pa + 0x490, size=16, filename=str(out / "_ext6_pre.bin"))
                            pre_eep_qid = _struct.unpack("<H", (out / "_eep_qid_pre.bin").read_bytes())[0]
                            pre_live_qid = _struct.unpack("<H", (out / "_live_qid_pre.bin").read_bytes())[0]
                            pre_style = (out / "_live_style_pre.bin").read_bytes()[0]
                            pre_psm = (out / "_eep_psm_pre.bin").read_bytes()[0]
                            pre_psv = (out / "_eep_psv_pre.bin").read_bytes()[0]
                            pre_ext6 = _struct.unpack("<4I", (out / "_ext6_pre.bin").read_bytes())
                            print(
                                f"  [PWROFF] pre-shutdown active settings: "
                                f"eep_qid={pre_eep_qid:#06x} live_qid={pre_live_qid:#06x} style={pre_style:#04x} "
                                f"eep_ps=({pre_psm:#04x},{pre_psv:#04x}) ext6={pre_ext6}",
                                flush=True,
                            )
                            exp_sid = args.expect_style_id
                            assert (pre_eep_qid & 0x7FFF) == 0x01F9, f"expected eep_qid 0x01F9 before off, got {pre_eep_qid:#x}"
                            assert (pre_live_qid & 0x7FFF) == 0x01F9, f"expected live_qid 0x01F9 before off, got {pre_live_qid:#x}"
                            assert pre_style == exp_sid, f"expected active style {exp_sid:#04x} before off, got {pre_style:#x}"
                            assert (pre_psm == exp_sid or pre_psv == exp_sid), (
                                f"expected eep_ps {exp_sid:#04x} before off, got ({pre_psm:#x}, {pre_psv:#x})"
                            )
                            assert pre_ext6[2] >= 2, f"expected runtime gset_synced >= 2 before off, got {pre_ext6}"

                        inv_pre_bin = out / "_pwrsw_inv_pre.bin"
                        cam.command("pmemsave", val=0x41E8A16A9, size=1, filename=str(inv_pre_bin))
                        assert inv_pre_bin.read_bytes() == b"\x01", (
                            f"unexpected stock gpio_inv_tbl[0x89] byte: {inv_pre_bin.read_bytes().hex()}"
                        )

                        print("  [PWROFF] triggering camera power-off by flipping gpio_inv_tbl[0x89] @ PA 0x41E8A16A9...", flush=True)
                        # The inherited GDB connection is already open when the VM starts.
                        # Pause all CPUs before issuing RSP physical-memory commands.
                        cam.command("stop")
                        r = UnixRSP(gdb_host)
                        assert r.write_u8(0x41E8A16A9, 0) == "OK"
                        try:
                            r.cmd("D")
                        except Exception:
                            pass
                        r.close()
                        if cam.command("query-status")["status"] == "paused":
                            cam.command("cont")

                        dl_off = time.monotonic() + 60.0
                        shut_ok = False
                        st_qmp = None
                        off_frame = False
                        while time.monotonic() < dl_off:
                            if args.lumen_scenario == "lut-bank" and not off_frame and time.monotonic() > dl_off-50:
                                _shot(cam, out, "lut-poweroff-wait")
                                off_frame = True
                            st_qmp = cam.command("query-status")
                            if isinstance(st_qmp, dict) and st_qmp.get("status") == "shutdown":
                                shut_ok = True
                                break
                            time.sleep(0.25)
                        if not shut_ok:
                            cam.command("pmemsave", val=0x41CF3E7F0, size=4, filename=str(out / "_diag_hook.bin"))
                            cam.command("pmemsave", val=0x402A40458, size=32, filename=str(out / "_diag_ext.bin"))
                            cam.command("pmemsave", val=0x416D240FC, size=4, filename=str(out / "_diag_poll.bin"))
                            cam.command("pmemsave", val=0x41E8A16A9, size=1, filename=str(out / "_diag_inv.bin"))
                            d_hook = _struct.unpack("<I", (out / "_diag_hook.bin").read_bytes())[0]
                            d_ext = _struct.unpack("<8I", (out / "_diag_ext.bin").read_bytes())
                            d_poll = (out / "_diag_poll.bin").read_bytes().hex()
                            d_inv = (out / "_diag_inv.bin").read_bytes().hex()
                            print(
                                f"  [PWROFF-DIAG] hook={d_hook:#010x} ext={d_ext} "
                                f"poll@416D240FC={d_poll} inv@41E8A16A9={d_inv}",
                                flush=True,
                            )
                        assert shut_ok, f"QEMU did not reach shutdown within 60s (last={st_qmp!r})"
                        print("  [PWROFF] QEMU reached shutdown cleanly; auditing post-poweroff RAM...", flush=True)

                        cam.command("pmemsave", val=0x41CF3E7F0, size=4, filename=str(out / "_pwroff_hook_post.bin"))
                        cam.command("pmemsave", val=0x41CB9F0B0, size=16, filename=str(out / "_pwroff_tramp_post.bin"))
                        cam.command("pmemsave", val=0x41D023C10, size=4, filename=str(out / "_preflush_hook_post.bin"))
                        cam.command("pmemsave", val=0x41CB9F0C0, size=16, filename=str(out / "_preflush_tramp_post.bin"))
                        post_hook = _struct.unpack("<I", (out / "_pwroff_hook_post.bin").read_bytes())[0]
                        post_tramp = (out / "_pwroff_tramp_post.bin").read_bytes()
                        post_preflush_hook = _struct.unpack("<I", (out / "_preflush_hook_post.bin").read_bytes())[0]
                        post_preflush_tramp = (out / "_preflush_tramp_post.bin").read_bytes()
                        if args.lumen_scenario == "lut-bank":
                            check_shutdown(cam, lut_before)
                        assert post_hook == 0xA9BB53F3, f"poweroff hook not restored: {post_hook:#010x}"
                        assert post_tramp == b"\x00" * 16, f"poweroff trampoline not wiped: {post_tramp.hex()}"
                        assert post_preflush_hook == 0xF81F0FFE, f"pre-flush hook not restored: {post_preflush_hook:#010x}"
                        assert post_preflush_tramp == b"\x00" * 16, f"pre-flush trampoline not wiped: {post_preflush_tramp.hex()}"

                        if not args.lmod_only and args.lumen_scenario != "lut-bank":
                            cam.command("pmemsave", val=0x40F820268, size=2, filename=str(out / "_eep_qid_post.bin"))
                            cam.command("pmemsave", val=0x416092C7C, size=2, filename=str(out / "_live_qid_post.bin"))
                            cam.command("pmemsave", val=0x41608D9F7, size=1, filename=str(out / "_live_style_post.bin"))
                            cam.command("pmemsave", val=0x40F81F0CB, size=1, filename=str(out / "_eep_psm_post.bin"))
                            cam.command("pmemsave", val=0x40F81F6B5, size=1, filename=str(out / "_eep_psv_post.bin"))
                            cam.command("pmemsave", val=args.core_ledger_pa + 0x490, size=16, filename=str(out / "_post_ext6.bin"))
                            post_eep_qid = _struct.unpack("<H", (out / "_eep_qid_post.bin").read_bytes())[0]
                            post_live_qid = _struct.unpack("<H", (out / "_live_qid_post.bin").read_bytes())[0]
                            post_style = (out / "_live_style_post.bin").read_bytes()[0]
                            post_psm = (out / "_eep_psm_post.bin").read_bytes()[0]
                            post_psv = (out / "_eep_psv_post.bin").read_bytes()[0]
                            post_ext6 = _struct.unpack("<4I", (out / "_post_ext6.bin").read_bytes())
                            print(
                                f"  [PWROFF] post-shutdown stock fallback: "
                                f"eep_qid={post_eep_qid:#06x} live_qid={post_live_qid:#06x} style={post_style:#04x} "
                                f"eep_ps=({post_psm:#04x},{post_psv:#04x}) ext6={post_ext6}",
                                flush=True,
                            )
                            assert (post_eep_qid & 0x7FFF) == 0x01F8, f"eep_qid not reverted to 0x01F8: {post_eep_qid:#x}"
                            assert (post_live_qid & 0x7FFF) == 0x01F8, f"live_qid not reverted to 0x01F8: {post_live_qid:#x}"
                            assert post_style == 0x00, f"live style not reverted to 0x00: {post_style:#x}"
                            assert post_psm == 0x00 and post_psv == 0x00, (
                                f"eep_ps not reverted to (0x00,0x00): ({post_psm:#x},{post_psv:#x})"
                            )
                            assert post_ext6[0] == 0 and post_ext6[3] >= 2, f"post ext6 unexpected: {post_ext6}"

                        # Verify 05 (LITE60), 06 (CINEA2), 07 (CINEA2), and optionally LOGC3 stock bytes are restored
                        cam.command("pmemsave", val=0x40FA00AC8, size=2, filename=str(out / "_post_05.bin"))
                        cam.command("pmemsave", val=0x41CFA1D70, size=4, filename=str(out / "_post_06.bin"))
                        cam.command("pmemsave", val=0x41EEC69E8, size=4, filename=str(out / "_post_07.bin"))
                        assert _struct.unpack("<H", (out / "_post_05.bin").read_bytes())[0] == 0x81F8, "05 slot 01F9 not restored"
                        assert _struct.unpack("<I", (out / "_post_06.bin").read_bytes())[0] == 0xA9BE53F3, "06 elig hook not restored"
                        assert _struct.unpack("<I", (out / "_post_07.bin").read_bytes())[0] == 0x7100283F, "07 HLG cmp not restored"
                        for label, pa, exp_q in (
                            ("12+0x254c18 (Q grid A)",      0x4211EAC18, 0x11F115CA0),
                            ("12+0x255290 (Q grid B)",      0x4211EB290, 0x11F115CA0),
                            ("12+0x267d78 (Q strip icon)",  0x4211FDD78, 0x11F30B140),
                            ("12+0x267d80 (Q strip title)", 0x4211FDD80, 0x11F30B9E0),
                            ("07+0x165c00 (pb12 sm)",       0x41EF1BC00, 0x1211EB410),
                            ("07+0x2732a0 (Q_TITLE64)",     0x41F0292A0, 0x11F133BB0),
                            ("07+0x1b2938 (Q_ICON64)",      0x41EF68938, 0x11F143730),
                            ("07+0x1b2940 (Q_LBL8)",        0x41EF68940, 0x11F16E130),
                        ):
                            cam.command("pmemsave", val=pa, size=8, filename=str(out / "_post_qptr.bin"))
                            got_q = _struct.unpack("<Q", (out / "_post_qptr.bin").read_bytes())[0]
                            assert got_q == exp_q, f"{label} not restored: {got_q:#x} != {exp_q:#x}"
                        if args.verify_logc3 or "LOGC3.LMD" in core_loaded_names:
                            cam.command("pmemsave", val=0x41E8A700E, size=2, filename=str(out / "_post_lc3_jtab.bin"))
                            cam.command("pmemsave", val=0x41D2477E8, size=8, filename=str(out / "_post_lc3_clit.bin"))
                            cam.command("pmemsave", val=0x416091B00, size=1, filename=str(out / "_post_lc3_show.bin"))
                            cam.command("pmemsave", val=0x41CFA1FB0, size=4, filename=str(out / "_post_lc3_s56.bin"))
                            cam.command("pmemsave", val=0x41D244430, size=4, filename=str(out / "_post_lc3_r2yblk.bin"))
                            assert _struct.unpack("<H", (out / "_post_lc3_jtab.bin").read_bytes())[0] == 0xFFD8, (
                                "LOGC3 R2Y JTAB[0x1F] not restored"
                            )
                            assert _struct.unpack("<Q", (out / "_post_lc3_clit.bin").read_bytes())[0] == 0x11E729D70, (
                                "LOGC3 color table ptr not restored"
                            )
                            assert _struct.unpack("<I", (out / "_post_lc3_s56.bin").read_bytes())[0] == 0x397C0421, (
                                "LOGC3 06+0x56BFB0 show reader not restored"
                            )
                            assert _struct.unpack("<I", (out / "_post_lc3_r2yblk.bin").read_bytes())[0] == 0x39473A60, (
                                "LOGC3 06+0x80E430 R2Y black-level hook not restored"
                            )
                            assert (out / "_post_lc3_show.bin").read_bytes() == b"\x00", (
                                f"LOGC3 g_settings[0x4F01+0x1F] not reverted to 0x00: {(out / '_post_lc3_show.bin').read_bytes().hex()}"
                            )
                        if args.verify_osd_isp:
                            for label, pa, sz, exp in (
                                ("eep Q fn",         0x40F81FB5A, 2, 0x0036),
                                ("live Q fn",        0x41609256E, 2, 0x0036),
                                ("eep MyMenu[0]",    0x40F82052C, 2, 0xFFFF),
                                ("live MyMenu[0]",   0x416092F40, 2, 0xFFFF),
                                ("ISP 6K time limit", LumenProbe.LIMIT, 4, 0x1A801294),
                                ("ISP 3DNR Alpha",   0x41DA61544, 4, 0x39400023),
                                ("ISP YNR",          0x41DABEEE8, 4, 0xB92F0003),
                                ("ISP EdgeNR",       0x41DABF030, 4, 0x39400023),
                                ("ISP CNR OTF",      0x41DA69C78, 4, 0x33000002),
                                ("ISP Sharp H",      0x41DABF634, 4, 0x38246862),
                                ("eglSwapBuffers",   0x41D537280, 4, 0xA9B853F3),
                                ("ProcessKeyEvent",  0x41CFDBA00, 4, 0xA9B253F3),
                                ("fn_exec_press",    0x41CFCFCB0, 4, 0xA9BD53F3),
                                ("mymenu_exec",      0x41CC8FE80, 4, 0xA9BF7BF3),
                                ("mymenu_loop_end1", 0x41CB56F8C, 4, 0x910140E8),
                                ("DISP vote slot 19", 0x415CF2883, 1, 0xFF),
                            ):
                                cam.command("pmemsave", val=pa, size=sz, filename=str(out / "_post_ui_chk.bin"))
                                raw_b = (out / "_post_ui_chk.bin").read_bytes()
                                got_v = raw_b[0] if sz == 1 else _struct.unpack("<H" if sz == 2 else "<I", raw_b)[0]
                                assert got_v == exp, f"{label} not restored: {got_v:#x} != {exp:#x}"
                            cam.command("pmemsave", val=0x40FA069F0, size=8, filename=str(out / "_post_fn_ptr.bin"))
                            assert _struct.unpack("<Q", (out / "_post_fn_ptr.bin").read_bytes())[0] == 0x10F9FBCD8, (
                                "Fn rec menu ptr not restored"
                            )
                            print("  [PWROFF-OSD] Fn slot, ISP_CLEAN & UI/Fn hooks 100% restored!", flush=True)

                        if args.shutter_raw:
                            check_shutter_pcm(cam, out, args.shutter_raw, True)
                        if "CATTEST.LMD" in core_loaded_names:
                            LumenProbe(cam, menu, out).check_mount_tables(cat_owner, powered_off=True)
                        has_heapts = "HEAPTS.LMD" in core_loaded_names
                        if has_heapts:
                            # Verify HEAPTS on_deinit wrote 'PREF' (+0x0C) and 'DEIN' + reason=1 (+0x00..0x08) to persist_va
                            cam.command("pmemsave", val=0x402A44000, size=16, filename=str(out / "_post_dein.bin"))
                            dein_m, dein_r, dein_runs, pref_m = _struct.unpack("<4I", (out / "_post_dein.bin").read_bytes())
                            print(
                                f"  [PWROFF] persist: magic={dein_m:#010x} reason={dein_r} "
                                f"runs={dein_runs} pref={pref_m:#010x}",
                                flush=True,
                            )
                            assert dein_m == 0x4E494544 and dein_r == 1, (
                                f"on_deinit(DEINIT_POWER_OFF) did not run cleanly: magic={dein_m:#x} reason={dein_r}"
                            )
                            assert pref_m == 0x46455250, (
                                f"on_deinit(S5M2_DEINIT_PRE_FLUSH) did not fire before shutdown: pref={pref_m:#x}"
                            )

                        # Verify post-poweroff ledger, SMU heap, and Stage-1 state
                        cam.command("pmemsave", val=args.core_ledger_pa, size=0x30, filename=str(out / "_post_led.bin"))
                        cam.command("pmemsave", val=args.core_ledger_pa + 0x458, size=0x20, filename=str(out / "_post_ext.bin"))
                        cam.command("pmemsave", val=args.heap_meta_pa, size=0x50, filename=str(out / "_post_heap.bin"))
                        cam.command("pmemsave", val=args.lmod_state_pa, size=0x130, filename=str(out / "_post_st.bin"))

                        pcw = _struct.unpack("<12I", (out / "_post_led.bin").read_bytes())
                        pew = _struct.unpack("<8I", (out / "_post_ext.bin").read_bytes())
                        ph = _struct.unpack_from("<8I6Q", (out / "_post_heap.bin").read_bytes(), 0)
                        st_raw = (out / "_post_st.bin").read_bytes()
                        st_magic, _, st_done, st_busy = _struct.unpack_from("<4I", st_raw, 0)
                        st_cfail = _struct.unpack_from("<I", st_raw, 0x120)[0]

                        print(
                            f"  [PWROFF] ledger: loaded={pcw[4]} rb={pcw[10]} backup={pcw[11]} "
                            f"hook={pew[0]} calls={pew[1]} mode={pew[2]} deinit_ran={pew[3]} "
                            f"rolled={pew[4]} heap_freed={pew[5]} arena_used={pew[6]}",
                            flush=True,
                        )
                        if args.ps_order:
                            check_ps_isp(cam, out)
                            assert pew[4] == cw[10], f"rollback {pew[4]} != installed {cw[10]}"
                        assert pcw[4] == 0 and pcw[10] == 0 and pcw[11] == 0
                        assert pew[0] == 0 and pew[1] >= 1 and pew[3] >= 1 and pew[4] > 0 and pew[6] == 0
                        if has_heapts:
                            assert pew[5] >= 1, f"expected heap_freed >= 1 with HEAPTS.LMD, got {pew[5]}"
                        assert ph[0] == 0 and ph[8] == 0 and ph[11] == 0 and ph[12] == 0, (
                            f"SMU heap not fully returned: magic={ph[0]:#x} smu_id={ph[8]:#x} slab={ph[11]} used={ph[12]}"
                        )
                        assert st_magic == 0x5453444C and st_done == 0 and st_busy == 0 and st_cfail == 0, (
                            f"Stage-1 state not reset: magic={st_magic:#x} done={st_done} busy={st_busy} cfail={st_cfail}"
                        )
                        if args.test_p12_hooks:
                            cam.command("pmemsave", val=args.core_ledger_pa + 0x478, size=0x18, filename=str(out / "_post_ext5.bin"))
                            cam.command("pmemsave", val=0x41D212970, size=4, filename=str(out / "_post_site0.bin"))
                            cam.command("pmemsave", val=0x41D212AF8, size=4, filename=str(out / "_post_site1.bin"))
                            cam.command("pmemsave", val=0x41CBD0C60, size=4, filename=str(out / "_post_onesh.bin"))
                            cam.command("pmemsave", val=0x402BE0000, size=16, filename=str(out / "_post_s5hk.bin"))
                            cam.command("pmemsave", val=0x402BF0000, size=128, filename=str(out / "_post_tramp_pool.bin"))
                            cam.command("pmemsave", val=0x402A44100, size=80, filename=str(out / "_post_tel.bin"))
                            cam.command("pmemsave", val=p12_cave0_pa, size=16, filename=str(out / "_p12_cave0_post.bin"))
                            cam.command("pmemsave", val=p12_cave1_pa, size=16, filename=str(out / "_p12_cave1_post.bin"))

                            pew5 = _struct.unpack("<6I", (out / "_post_ext5.bin").read_bytes())
                            post_s0 = _struct.unpack("<I", (out / "_post_site0.bin").read_bytes())[0]
                            post_s1 = _struct.unpack("<I", (out / "_post_site1.bin").read_bytes())[0]
                            post_onesh = _struct.unpack("<I", (out / "_post_onesh.bin").read_bytes())[0]
                            post_s5hk_magic = _struct.unpack("<I", (out / "_post_s5hk.bin").read_bytes()[:4])[0]
                            post_tel = _struct.unpack("<14I2Q2I", (out / "_post_tel.bin").read_bytes())
                            print(
                                f"  [PWROFF-P1.2] ext5={pew5} s0={post_s0:#010x} s1={post_s1:#010x} "
                                f"onesh={post_onesh:#010x} s5hk={post_s5hk_magic:#x} "
                                f"deinit=({post_tel[16]},{post_tel[17]})",
                                flush=True,
                            )
                            assert post_s0 == 0xA9BA53F3, f"gpio_read_pin not restored: {post_s0:#010x}"
                            assert post_s1 == 0x9420228A, f"gpio hw_read BL not restored: {post_s1:#010x}"
                            assert post_onesh == 0, f"ONESH marker not rolled back: {post_onesh:#010x}"
                            assert (out / "_p12_cave0_post.bin").read_bytes() == b"\x00" * 16, "cave0 stub not wiped"
                            assert (out / "_p12_cave1_post.bin").read_bytes() == b"\x00" * 16, "cave1 stub not wiped"
                            assert post_s5hk_magic == 0, f"S5HK magic not cleared: {post_s5hk_magic:#x}"
                            assert (out / "_post_tramp_pool.bin").read_bytes() == b"\x00" * 128, "Tier-2 tramp pool not wiped"
                            assert post_tel[16] >= 1 and post_tel[17] >= 1, "HOOKA/HOOKB deinit did not run"
                            assert pew5[0] == 0 and pew5[1] == 0 and pew5[2] == 0 and pew5[3] == 0 and pew5[5] >= (7 if not args.lmod_only else 4), (
                                f"post-poweroff ext5 mismatch: {pew5!r}"
                            )
                            if not args.lmod_only:
                                cam.command("pmemsave", val=0x41CF78D60, size=4, filename=str(out / "_post_rq_setter.bin"))
                                cam.command("pmemsave", val=0x41CFA85A0, size=4, filename=str(out / "_post_ps_main_setter.bin"))
                                cam.command("pmemsave", val=0x41CFA2AE0, size=4, filename=str(out / "_post_ps_setter.bin"))
                                rq_s = _struct.unpack("<I", (out / "_post_rq_setter.bin").read_bytes())[0]
                                psm_s = _struct.unpack("<I", (out / "_post_ps_main_setter.bin").read_bytes())[0]
                                ps_s = _struct.unpack("<I", (out / "_post_ps_setter.bin").read_bytes())[0]
                                assert rq_s == 0xA9BC53F3, f"set_rec_quality hook not restored: {rq_s:#010x}"
                                assert psm_s == 0xA9BC53F3, f"set_photo_style hook not restored: {psm_s:#010x}"
                                assert ps_s == 0xA9BD53F3, f"set_eep_photo_style hook not restored: {ps_s:#010x}"
                        if args.verify_osd_isp:
                            import struct as _struct
                            cam.command("pmemsave", val=0x40F81FB5A, size=2, filename=str(out / "_ar_eep_qfn.bin"))
                            cam.command("pmemsave", val=0x41609256E, size=2, filename=str(out / "_ar_live_qfn.bin"))
                            cam.command("pmemsave", val=0x41DA61544, size=4, filename=str(out / "_ar_isp_3dnr.bin"))
                            cam.command("pmemsave", val=0x40F82052C, size=2, filename=str(out / "_ar_eep_mm0.bin"))
                            cam.command("pmemsave", val=0x416092F40, size=2, filename=str(out / "_ar_live_mm0.bin"))
                            ar_eep_qfn = _struct.unpack("<H", (out / "_ar_eep_qfn.bin").read_bytes())[0]
                            ar_live_qfn = _struct.unpack("<H", (out / "_ar_live_qfn.bin").read_bytes())[0]
                            ar_isp_3dnr = _struct.unpack("<I", (out / "_ar_isp_3dnr.bin").read_bytes())[0]
                            ar_eep_mm0 = _struct.unpack("<H", (out / "_ar_eep_mm0.bin").read_bytes())[0]
                            ar_live_mm0 = _struct.unpack("<H", (out / "_ar_live_mm0.bin").read_bytes())[0]
                            print(
                                f"  [AUTO-RESTORE-OSD] eep_qfn={ar_eep_qfn:#06x} live_qfn={ar_live_qfn:#06x} "
                                f"isp_3dnr={ar_isp_3dnr:#010x} mm0=({ar_eep_mm0:#06x},{ar_live_mm0:#06x})",
                                flush=True,
                            )
                            if args.expect_restored:
                                assert ar_eep_qfn == 0x0130, f"expected restored eep_qfn 0x0130, got {ar_eep_qfn:#x}"
                                assert ar_live_qfn == 0x0130, f"expected restored live_qfn 0x0130, got {ar_live_qfn:#x}"
                                assert ar_isp_3dnr == 0x52800023, f"expected restored ISP 3DNR Alpha 0x52800023, got {ar_isp_3dnr:#x}"
                                assert ar_eep_mm0 == 0x039B and ar_live_mm0 == 0x039B, (
                                    f"expected restored My Menu[0]=0x039B, got ({ar_eep_mm0:#x}, {ar_live_mm0:#x})"
                                )
                                _tap_wait(cam, menu, out, "tab", 1.2, 4.0)
                                ui_lw = (0,) * 8
                                for _ in range(10):
                                    if args.core_ledger_pa is not None:
                                        cam.command("pmemsave", val=args.core_ledger_pa + 0x4A0, size=32, filename=str(out / "_ar_uiled.bin"))
                                        ui_lw = _struct.unpack("<8I", (out / "_ar_uiled.bin").read_bytes())
                                        if ui_lw[3] == 1 and ui_lw[4] > 0:
                                            break
                                    time.sleep(0.25)
                                cam.command("pmemsave", val=0x402C00000, size=16, filename=str(out / "_ar_uistate.bin"))
                                uihdr = _struct.unpack("<4I", (out / "_ar_uistate.bin").read_bytes())
                                assert uihdr[0] == 0x49553553 and (args.core_ledger_pa is None or (ui_lw[3] == 1 and ui_lw[4] > 0)), (
                                    f"Boot2A Q did not open/render OSD: hdr={uihdr} led={ui_lw}"
                                )
                                _shot_nonblank(cam, out, "02-boot2a-osd-restored")
                            if args.expect_stock:
                                assert ar_eep_qfn == 0x0036, f"expected stock eep_qfn 0x0036, got {ar_eep_qfn:#x}"
                                assert ar_live_qfn == 0x0036, f"expected stock live_qfn 0x0036, got {ar_live_qfn:#x}"
                                assert ar_isp_3dnr == 0x39400023, f"expected stock ISP 3DNR Alpha 0x39400023, got {ar_isp_3dnr:#x}"
                                assert ar_eep_mm0 == 0xFFFF and ar_live_mm0 == 0xFFFF, (
                                    f"expected stock My Menu[0]=0xFFFF, got ({ar_eep_mm0:#x}, {ar_live_mm0:#x})"
                                )
                                _tap_wait(cam, menu, out, "tab", 1.2, 4.0)
                                assert cam.osd()[2] != 4097, f"expected stock Q.MENU to open in Boot2B, got osd={cam.osd()[:4]}"
                                _shot(cam, out, "02-boot2b-stock-qmenu")
                                if args.no_card:
                                    assert cam.words(0x41CE1AC20, 1)[0] == 0x940002B8
                                    assert cam.words(0x41CE1B860, 1)[0] == 0xA9BA53F3
                        uart_txt = (out / "uart.log").read_text(errors="replace") if (out / "uart.log").is_file() else ""
                        for bad_tok in ("Kernel panic", "Oops", "Data Abort", "Synchronous Exception"):
                            assert bad_tok not in uart_txt, f"uart.log contains {bad_tok!r}"
                        print("  [PWROFF] full post-poweroff cleanup assertions passed!", flush=True)
        finally:
            _stop_qemu(p, cam)
            if args.test_poweroff:
                gdb_host.close()
    if dual:
        dual.verify()
    if args.ps_order or dual:
        uart = (out / "uart.log").read_text(errors="replace")
        assert uart and not any(word in uart for word in ("Kernel panic", "Oops", "Data Abort", "Synchronous Exception"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="QEMU installer & full-feature regression runner for mods/.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_inst = sub.add_parser("install", help="Install UPD via official QEMU updater and run nand_boot_guard.py")
    p_inst.add_argument("--stock", type=Path, default=ROOT / "firmware/S5m2_V37.bin")
    p_inst.add_argument("--package", type=Path, required=True)
    p_inst.add_argument("--card", type=Path, required=True)
    p_inst.add_argument("--base-nand", type=Path, required=True)
    p_inst.add_argument("--out-dir", type=Path, required=True)
    p_inst.add_argument("--emulator-dir", type=Path, default=None)
    p_inst.add_argument("--timeout", type=int, default=180)
    p_inst.add_argument("--real-hardware", action="store_true")
    p_inst.add_argument("--allow-custom-base-block", action="store_true",
                        help="start from a NAND whose compress_pr is already modified")
    p_inst.add_argument("--host-boot", action="store_true",
                        help="boot the running firmware from the host components instead of "
                             "re-extracting it from the NAND (the installer still writes the NAND)")

    p_cold = sub.add_parser("coldboot", help="Cold-boot installed NAND and verify ALL registered features")
    p_cold.add_argument("--nand", type=Path, required=True)
    p_cold.add_argument("--out-dir", type=Path, required=True)
    p_cold.add_argument("--emulator-dir", type=Path, default=None)
    media = p_cold.add_mutually_exclusive_group()
    media.add_argument("--no-card", action="store_true", help="boot with both SD slots empty (default)")
    media.add_argument("--card", type=Path, default=None, help="attach this SD image instead of --no-card")
    p_cold.add_argument("--lmod-state-pa", type=lambda s: int(s, 0), default=None,
                        help="guest PA of the sd_loader state block (0x402900000 for Tier-2 DRAM)")
    p_cold.add_argument("--verify-lmod-reentry", action="store_true",
                        help="require repeated successful L1 entry and Core heap reuse on this boot")
    p_cold.add_argument("--lmod-expect-rc", type=lambda s: int(s, 0), default=0,
                        help="expected sd_loader last_rc (0 ok, 6 crc, 7 module returned nonzero)")
    p_cold.add_argument("--lmod-expect-tag", type=lambda s: int(s, 0), default=None,
                        help="expected u32 module tag in sentinel[1]")
    p_cold.add_argument("--check-lut-boot", choices=("stock", "film", "dual", "fn", "recall", "guard", "eject"),
                        help="Check the LUT bank fixture after cold boot with --lmod-only")
    p_cold.add_argument("--lmod-only", action="store_true",
                        help="only run boot + sd_loader checks (for negative/hot-swap matrix)")
    p_cold.add_argument("--lmod-allow-uninit", action="store_true",
                        help="allow uninitialized LMOD state (e.g. --no-card)")
    p_cold.add_argument("--lmod-expect-flags-mask", type=lambda s: int(s, 0), default=0)
    p_cold.add_argument("--lmod-expect-flags-val", type=lambda s: int(s, 0), default=0)
    p_cold.add_argument("--lmod-expect-sent", nargs="*", type=lambda s: None if s == "-" else int(s, 0), default=[],
                        help="expected sentinel[0..N] u32 values (use '-' to skip)")
    p_cold.add_argument("--lmod-expect-scratch-u32", action="append", default=[],
                        help="check scratch+<off> == <val> (e.g. 0x100:0)")
    p_cold.add_argument("--lmod-hold-key", default=None,
                        help="hold this QEMU qcode key down during boot until LMOD check finishes")
    p_cold.add_argument("--core-ledger-pa", type=lambda s: int(s, 0), default=None,
                        help="guest PA of L2 Core ledger (0x402A40000)")
    p_cold.add_argument("--ps-order", choices=("forward", "reverse"), help="verify four-plugin ISP bindings and Arena spill")
    p_cold.add_argument("--shutter-menu", type=Path, metavar="FIRST_RAW",
                        help="Exercise two sound choices from Stock on a fresh card during --verify-osd-isp. "
                             "Pass the second clip via --shutter-raw.")
    p_cold.add_argument("--shutter-raw", type=Path,
                        help="verify both PCM rates and hook restoration against the SD clip")
    p_cold.add_argument("--core-expect-loaded", type=int, default=None)
    p_cold.add_argument("--core-expect-failed", type=int, default=None)
    p_cold.add_argument("--core-expect-kv-gen", type=int, default=None)
    p_cold.add_argument("--core-expect-kv-slot", type=int, default=None)
    p_cold.add_argument("--heap-meta-pa", type=lambda s: int(s, 0), default=None,
                        help="guest PA of L2 Managed Heap metadata ('S5HP', 0x402A50000)")
    p_cold.add_argument("--heap-expect-slab-size", type=int, default=None)
    p_cold.add_argument("--heap-expect-used", type=int, default=None)
    p_cold.add_argument("--heap-expect-smu-zero", action="store_true")
    p_cold.add_argument("--test-poweroff", action="store_true",
                        help="trigger camera power-off via software switch and verify full post-poweroff RAM cleanup")
    p_cold.add_argument("--test-p12-hooks", action="store_true",
                        help="verify P1.2 chained dynamic hooks, 06 cave stubs, One-Shot reclaim, and fingerprint reject")
    p_cold.add_argument("--nand-writeback", action="store_true",
                        help="persist guest NAND writes back into out_dir/nand-cold.raw")
    p_cold.add_argument("--verify-auto-restore", action="store_true",
                        help="boot straight to Live View and verify boot-time Guarded-Setting auto-restore or stock fallback")
    p_cold.add_argument("--expect-restored", action="store_true")
    p_cold.add_argument("--expect-stock", action="store_true")
    p_cold.add_argument("--verify-stock-mp4lite-only", action="store_true",
                        help="verify MP4 (Lite) Rec Quality has only the single stock 3.8K30p option")
    p_cold.add_argument("--verify-stock-no-plugins", action="store_true",
                        help="verify both Photo Style (no Cinelike A2) and MP4 Lite (only 3.8K30p) are pure stock")
    p_cold.add_argument("--verify-logc3", action="store_true",
                        help="also verify ARRI LogC3 (ID 0x1F) in Photo & Video mode after CineLike A2 + MP4 Lite checks")
    p_cold.add_argument("--verify-osd-isp", action="store_true",
                        help="Verify Lumen, native Fn, My Menu and ISP Clean across Boot 1/2A/2B")
    p_cold.add_argument("--expect-style-id", type=lambda s: int(s, 0), default=0x1D,
                        help="expected Photo Style ID (0x1D Cinelike A2 or 0x1F ARRI LogC3) for --expect-restored / --test-poweroff")
    p_cold.add_argument("--preview-tabs", action="store_true",
                        help="capture Lumen navigation with a saved Q binding on a test card")
    p_cold.add_argument("--lumen-scenario", choices=("lut-bank", "lut-swap", "lut-names", "reset-disable", "missing-flash", "category-plugin",
                                                    *DUAL_SCENARIOS),
                        help="Exercise Lumen menu scenarios. dual-format uses two private images under OUT/dual")
    p_cold.add_argument("--dual-media", choices=("fat32-fat32", "exfat-exfat", "fat32-exfat", "exfat-fat32"),
                        help="Slot 1 and Slot 2 fixture types (4 GiB FAT32 or 64 GiB exFAT)")
    p_cold.add_argument("--verify-lumen-restore", action="store_true",
                        help="Verify dark theme, Flash Fast, 6K and Burst HUD after the full menu run")
    p_cold.add_argument("--lumen-zh", action="store_true",
                        help="use the original camera menu to change to Simplified Chinese for --preview-tabs")

    args = ap.parse_args(argv)
    if (getattr(args, "lumen_scenario", None) == "dual-format-longname"
            and not (args.dual_media or "").startswith("exfat-")):
        ap.error("dual-format-longname requires an exFAT slot 1 via --dual-media")
    if getattr(args, "check_lut_boot", None) and (
            not args.lmod_only or (args.card and not args.core_expect_loaded)):
        ap.error("--check-lut-boot needs --lmod-only and a module count for card boots")
    if getattr(args, "lumen_scenario", None) in ("lut-bank", "lut-swap", "lut-names") and (
            not args.card or args.lmod_only or not args.core_expect_loaded or args.preview_tabs or args.verify_auto_restore):
        ap.error("lut-bank needs a configured card, module count and standalone menu run")
    if getattr(args, "dual_media", None) and args.lumen_scenario not in DUAL_SCENARIOS:
        ap.error("--dual-media requires a dual-format scenario")
    if getattr(args, "lumen_scenario", None) in DUAL_SCENARIOS and (
            not args.card or args.lmod_only or args.preview_tabs or args.verify_auto_restore):
        ap.error("dual-format requires a configured --card and a standalone menu run")
    if getattr(args, "verify_lmod_reentry", False) and not (
            args.card and args.lmod_state_pa and args.heap_meta_pa
            and not args.lmod_allow_uninit and args.lmod_expect_rc == 0):
        ap.error("--verify-lmod-reentry needs a card, L1 and heap telemetry, and a successful load")
    if getattr(args, "verify_lumen_restore", False) and not (
            args.verify_auto_restore and args.expect_restored and args.verify_osd_isp):
        ap.error("--verify-lumen-restore needs --verify-auto-restore --expect-restored --verify-osd-isp")
    if getattr(args, "shutter_menu", None) and not (args.verify_osd_isp and args.shutter_raw):
        ap.error("--shutter-menu needs --verify-osd-isp and --shutter-raw")
    if getattr(args, "shutter_raw", None) and not (
        args.card and args.core_ledger_pa and args.lmod_state_pa and (not args.test_poweroff or args.heap_meta_pa)
    ):
        ap.error("--shutter-raw requires a card, Core and loader telemetry, and heap telemetry for power-off checks")
    if getattr(args, "ps_order", None) and args.core_ledger_pa is None:
        args.core_ledger_pa = 0x402A40000
    if args.cmd == "install":
        return cmd_install(args)
    return cmd_coldboot(args)


if __name__ == "__main__":
    raise SystemExit(main())
