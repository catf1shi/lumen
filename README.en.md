# LUMEN — Open-Source Firmware Base, Hot-Loadable Plugins & Reverse Engineering for Panasonic LUMIX S5M2

[简体中文](README.md) | **English**

Open-source RTOS hot-loading micro-loader, L3 feature plugins, firmware decrypt/repack toolkit, QEMU emulator, and reverse-engineering research repository for Panasonic LUMIX S5M2 (V3.7).

> [!WARNING]
> Flashing modified firmware or writing to camera RAM over USB carries **real brick risk**.
> **The anti-brick and SD recovery tooling (`loader1-optA` and the SD recovery card) has NOT yet been fully verified end-to-end on real hardware — do NOT rely on it as a guaranteed safety net; proceed with extreme caution.**
> Always verify boot-chain integrity with `tools/guards/boot_guard.py` and `tools/guards/nand_boot_guard.py`, and run full cold-boot + update-path regression in the QEMU emulator (`s5m2-emulator/`) before touching a physical camera. No proprietary Panasonic firmware images or AES keys are included in this repository.

## Key Highlights

- **SD-Card Persistence, Stock Recovery on Card Removal**: Plugin states and guarded custom settings are persisted to the SD card via an A/B KV store and automatically restored to safe stock fallback values before power-off; removing the SD card (or `/LUMIX/LUMEN.LMD`) boots the camera cleanly back into stock firmware.
- **Three-Tier Hot-Loading Architecture (L1 / L2 / L3), No Repeated Flashing**: Only a minimal L1 micro-loader hook (`mods/sd_loader/`, with automatic Slot 1 → Slot 2 fallback) is flashed once to NAND; the L2 core runtime (`LUMEN.LMD`) and L3 plugins (`.LMD`) reside on the SD card, so adding, removing, or upgrading features only requires swapping files on the card.
- **Boot-Chain Guards & End-to-End QEMU Regression**: Built-in `boot_guard` packaging checks, `nand_boot_guard` post-flash NAND verification, and an automated QEMU verification pipeline (`mods/verify_qemu.py`).

## Features

- **L2 Core Runtime (`LUMEN.LMD`, Core ABI v11)**:
  - The [four-category menu](docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) supports light and dark grayscale themes. Plugins use `osd_mount()` to add inline controls or subpages.
  - Native two-column OpenVG OSD using Panasonic's built-in FDL vector fonts (integrated into "Fn Button Set" and "My Menu", with fallback hotkey and key pass-through isolation);
  - In-camera Mods manager (persists plugin toggles back to `/LUMIX/MODS/LIST.TXT`);
  - Dynamic hook engine and code-arena allocator, SMU-managed heap, A/B ping-pong KV store, and Guarded Setting lifecycle (boot restore + zero SD I/O power-off rollback).
- **L3 Hot-Loadable Plugins (`/LUMIX/MODS/*.LMD`)**:
  - **`PS_MGR.LMD`** (`mods/photo_style_mgr/`) — Single-writer Photo Style shared service (with independent Path B 3D LUT cache keys, ISP/B2B fixes, and v2 sub-plugin hot-reload) plus OpenVG glyph renderer;
  - [`CINEA2.LMD`](mods/plugins/cinelike_a2/README.md) — Adds the CineLike A2 Photo Style to S5M2 (extracts donor 3D LUT, tone curves, color records, and localized strings from local decrypted S5M2 V3.7 + S1M2E firmware);
  - [`LOGC3.LMD`](mods/plugins/arri_logc3/README.md) — **Build recipe only: source & script to extract and compile locally from your own official firmware; NO prebuilt `LOGC3.LMD` binary is provided or distributed**;
  - [`LITE60.LMD`](mods/plugins/mp4lite_4k60/README.md) — Adds MP4 (Lite) 4K 59.94p 50 Mbps recording with Guarded Setting persistence and rollback;
  - [`ISPCLEAN.LMD`](mods/plugins/isp_clean/README.md) — ISP Clean mode controllable directly from the in-camera OSD.
  - [`FLSHFST.LMD`](mods/plugins/flash_fast/README.md) adds the Flash Fast subpage and burst frame rate display.
  - [`SHUTTER.LMD`](mods/plugins/shutter_sound/README.md) adds electronic shutter sound selection to Shooting.
  - [`DUALFMT.LMD`](mods/plugins/dual_format/README.md) adds dual-card formatting under Extensions. **This erases both cards and attempts to preserve only the `LUMIX` folder on card 1.** The [v0.2.1 release notes](docs/RELEASES.md) report that the plugin passed tests in QEMU and on an S5M2.
  - [`LUTPLUS.LMD`](mods/plugins/lut_plus/README.md) adds a LUT library to the Shooting menu and reads `.cube` files directly from the SD card. The [v0.2.2 release notes](docs/RELEASES.md) report that the plugin passed tests in QEMU and on the camera.
- **Firmware Container & Tooling (`tools/`)**:
  - Parallel UPD decrypt/extract (`upd_extract.py`), 5-round AES-CBC crypto (`aes_pure.py`), package builder (`build_package.py`), and LMOD v1/v2 toolchain (`build_lmod.py`);
  - Boot-chain guards (`boot_guard.py`, `nand_boot_guard.py`) and experimental anti-brick/recovery tools (`build_optA_loader1.py`, `build_sddat.py`, `make_recovery_card.py`);
  - USB service-mode dual-baseline signature unlock (`s5m2_sig_unlock.py`) and strict read-only probe (`svc_strict.py`);
  - Reverse-engineering utilities and release manager (`tools/re/`, `release_manager.py`).
- **QEMU Emulator & Documentation**:
  - `s5m2-emulator/` — Custom QEMU S5M2 machine (Cortex-A53, GICv3, framebuffer, SD, key input) used by `mods/verify_qemu.py`.
  - `docs/` — Full research documentation organized into 7 categories; see [docs/README.md](docs/README.md).

## In-Camera Usage

See the [plugin index in Chinese](mods/README.md#插件索引) for menu locations, loading order and verification status.

After flashing the Stage-1 loader and placing `/LUMIX/` on your SD card, boot the camera and open **Lumen** via either of the two native entry points (both are persisted via SD A/B KV and **never intrude into stock Main Menu categories**; removing the SD card restores stock behavior):

1. **Long-Press Fn Shortcut (Fn Button Set)**:
   - In Live View, **long-press any customizable Fn button** (or go to `Fn Button Set → Setting in REC mode`), select **`Lumen`** from the function list, and assign it to that button.
   - Press the assigned Fn button to open Lumen; press it again to close, or half-press the shutter to close and pass through S1 AF.
2. **My Menu (Non-Intrusive Entry)**:
   - Open **`My Menu (User Icon) → My Menu Setting → Add`**, where **`Lumen`** appears as an independent category entry without modifying or polluting any existing stock menu directory.
   - Once added, launch Lumen directly from **My Menu**.
3. **Navigation**:
   - Use Up/Down, dials, or the joystick to navigate, `SET` to enter a subpage or confirm, Left/Right to toggle switches or options inline, and `BACK` to step back.

## Repository Layout

- `mods/` — Stage-1 L1 base (`sd_loader/`), shared services (`photo_style_mgr/`), L3 plugins (`plugins/`), conflict-checked firmware builder (`build.py`), and QEMU verification (`verify_qemu.py`).
- `tools/` — General-purpose tools organized by `packaging/`, `guards/`, `recovery/`, `re/`, `probes/`, and `tests/`.
- `s5m2-emulator/` — S5M2 QEMU emulator submodule ([s5m2-emulator/README.md](s5m2-emulator/README.md)).
- `docs/` — Specifications, plugin architecture notes, feature logs, crypto analysis, runtime probes, emulator docs, and external references ([docs/README.md](docs/README.md)).
- `firmware/`, `research/keys/`, `work/`, `vendor/local/` — Local-only research directories ignored by `.gitignore`.

## Prerequisites & Quick Start

### Prerequisites

- Python 3.9+ with dependencies installed via:
  ```bash
  pip install -r requirements.txt
  ```
  (`capstone` is used by `tools/packaging/build_lmod.py` for AArch64 instruction auditing.)
- `clang` + `ld.lld` (LLVM toolchain targeting `aarch64-none-elf`) to build `LUMEN.LMD`, L3 `.LMD` plugins, and `loader1-optA`.
- **No external `aes5` binary required**: `upd_extract.py` and `mods/build.py` fall back automatically to the built-in pure-Python 5-round AES implementation (`tools/packaging/aes_pure.py`). For faster multi-megabyte partition encryption, you may optionally pass a native `aes5` helper via `--aes5 <path>`.
- Optional for live USB commands (`s5m2_sig_unlock.py`): `libusb`.

### 1. Decrypt Stock Firmware Locally

Place your local official UPD `.bin` under `firmware/` and keep your 32-hex AES-5 key in `.gitignore`-excluded `research/keys/` (e.g., `research/keys/KEY_DC-S5M2.txt`):

```bash
python3 tools/packaging/upd_extract.py \
  --upd firmware/S5m2_V37.bin \
  --key "$(tr -d '\r\n' < research/keys/KEY_DC-S5M2.txt)" \
  --out work/dec_v37_full \
  --jobs 6
```

To build `CINEA2.LMD` or compile `LOGC3.LMD` locally from the recipe, extract your local S1M2E firmware with its key into `work/dec_s1m2e_full` in the same way.

### 2. Build Stage-1 Firmware & SD Card `LUMEN` Plugins

```bash
# 1) Build experimental Option A loader1 stub (optional; NOT yet verified end-to-end on real hardware)
python3 tools/guards/build_optA_loader1.py \
  --input work/dec_v37_full/01_loader1.bin \
  --out work/loader1-optA.bin

# 2) Build Stage-1 firmware package verified by boot_guard
LUMIX_KEY_HEX="$(tr -d '\r\n' < research/keys/KEY_DC-S5M2.txt)" \
  python3 mods/build.py \
    --features all \
    --loader1-optA work/loader1-optA.bin \
    --real-hardware \
    --version 0x0380 \
    --out work/S5M2_LUMEN_V380.bin

# 3) Build L2 Core runtime and L3 plugins for the SD card
python3 tools/packaging/build_lmod.py build --src mods/sd_loader/core_main.c --name LUMEN --slot 4 --out work/lmod/LUMEN.LMD
python3 mods/photo_style_mgr/build_plugin.py --out work/lmod/PS_MGR.LMD
python3 mods/plugins/cinelike_a2/build_plugin.py --out work/lmod/CINEA2.LMD
python3 mods/plugins/arri_logc3/build_plugin.py --out work/lmod/LOGC3.LMD  # Build recipe only; no prebuilt artifact distributed
python3 mods/plugins/isp_clean/build_plugin.py --out work/lmod/ISPCLEAN.LMD
python3 tools/packaging/build_lmod.py build --src mods/plugins/mp4lite_4k60/lite60_plugin.c --name LITE60 --reloc --out work/lmod/LITE60.LMD
```

SD card directory layout (checked in Slot 1 first, falling back to Slot 2 if absent):

```text
/LUMIX/
├── LUMEN.LMD
└── MODS/
    ├── LIST.TXT       # One plugin filename per line (e.g. PS_MGR.LMD, LITE60.LMD, ISPCLEAN.LMD, plus optional locally built plugins)
    ├── PS_MGR.LMD
    ├── LITE60.LMD
    ├── ISPCLEAN.LMD
    └── (optional: locally built CINEA2.LMD / LOGC3.LMD)
```

### 3. Emulator & Offline Verification

```bash
# Build the S5M2 QEMU emulator
git submodule update --init -- s5m2-emulator
./s5m2-emulator/emulator/build.sh

# Run offline unit tests and open-source hygiene gate
python3 -m unittest \
  mods/test_mods.py \
  mods/sd_loader/tests/test_sd_loader.py \
  mods/sd_loader/tests/test_plugin_arch.py \
  tools/tests/test_boot_guard.py \
  tools/tests/test_opensource_hygiene.py
```

For full documentation and workflows, see [docs/README.md](docs/README.md) and [AGENTS.md](AGENTS.md).

## Acknowledgements & Referenced Open-Source Projects

This project builds upon the work and open-source contributions of the Panasonic LUMIX reverse-engineering community:

| Project | Role / Inspiration |
|---|---|
| [USER-HFC/Lumix_Tool](https://github.com/USER-HFC/Lumix_Tool) | Panasonic service-mode frame protocol, key oracle, and firmware container tooling reference |
| [flickering-star/lumix-firmware-research](https://github.com/flickering-star/lumix-firmware-research) | LUMIX firmware format analysis and 5-round AES research reference |
| [ShaoCI-Hz/lumix-fullframe-reverse](https://github.com/ShaoCI-Hz/lumix-fullframe-reverse) | Full-frame LUMIX firmware and Stage-2 stager reference |
| [Siegfried82/lumix-s1m2-research](https://github.com/Siegfried82/lumix-s1m2-research) | S1M2 / S1M2E firmware, kernel, and color pipeline research reference |
| [rileydeacon/s5-unlocker](https://github.com/rileydeacon/s5-unlocker) | DC-S5 service-mode protocol, static anchor guards, and clean restore patterns |
| [libusb/libusb](https://github.com/libusb/libusb) | Cross-platform USB transport backing the service-mode probes |
| **Luminol** ([LumiMod/Luminol](https://github.com/LumiMod/Luminol)) | Architectural inspiration for RTOS SD hot-loading, OpenVG/FDL OSD, and A/B KV persistence |
| **Lightbulb** ([LoredCast/lightbulb](https://github.com/LoredCast/lightbulb)) | Safety guards, boot-chain protection, and CI regression ideas (see [docs/128](docs/07-references/128-外部项目Lightbulb评估与可借鉴点.md)) |

Thanks as well to all contributors across the Panasonic LUMIX reverse-engineering community.
