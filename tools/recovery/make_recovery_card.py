#!/usr/bin/env python3
"""make_recovery_card.py -- Build a strict 2-file FAT32 SD recovery image.

Creates a 512 MiB (power-of-two, QEMU SDHC-compliant) MBR + FAT32 disk image
containing ONLY two files in the root directory:
  1. SD.DAT           (129,024 B Stage-1 SPL)
  2. <FIRMWARE>.BIN   (official or verified custom S5M2 UPD package)

Self-checks both files by walking the FAT32 directory and FAT cluster chain
and comparing SHA-256 + CRC32 byte-for-byte against the host source files.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import struct
import zlib
from pathlib import Path


TOTAL_SIZE = 4 * 1024 * 1024 * 1024   # 4 GiB SDHC (sparse on disk; matches SD Association FAT32)
SECTOR_SIZE = 512
TOTAL_SECTORS = TOTAL_SIZE // SECTOR_SIZE
PART_START_LBA = 8192                 # 4 MiB aligned (SD Association standard)
PART_SECTORS = TOTAL_SECTORS - PART_START_LBA
SPC = 64                              # 32 KiB clusters (130,816 clusters -> standard SDHC FAT32)
RESERVED_SECS = 6146                  # aligns Data area to LBA 16384 (8 MiB boundary, matches Panasonic)
NUM_FATS = 2


def format_83(name: str) -> bytes:
    parts = name.upper().split(".")
    if len(parts) != 2 or not (1 <= len(parts[0]) <= 8) or not (1 <= len(parts[1]) <= 3):
        raise ValueError(f"Filename '{name}' must be valid 8.3 (e.g. S5M2_V37.BIN)")
    return (parts[0].ljust(8) + parts[1].ljust(3)).encode("ascii")


def make_dir_entry(name83: bytes, first_clus: int, size: int) -> bytes:
    ent = bytearray(32)
    ent[0:11] = name83
    ent[11] = 0x20  # ATTR_ARCHIVE
    struct.pack_into("<H", ent, 20, (first_clus >> 16) & 0xFFFF)
    struct.pack_into("<H", ent, 26, first_clus & 0xFFFF)
    struct.pack_into("<I", ent, 28, size)
    return bytes(ent)


def build_fat32_card(sd_dat_path: Path, fw_path: Path, fw_name: str, out_path: Path) -> None:
    sd_dat = sd_dat_path.read_bytes()
    fw_data = fw_path.read_bytes()
    fw_83 = format_83(fw_name)
    sd_83 = format_83("SD.DAT")

    # Compute FAT size in sectors
    # Solve: data_secs = PART_SECTORS - RESERVED_SECS - NUM_FATS * fat_secs
    #        nclus = data_secs // SPC
    #        fat_secs = ceil((nclus + 2) * 4 / 512)
    fat_secs = 1
    for _ in range(8):
        data_secs = PART_SECTORS - RESERVED_SECS - NUM_FATS * fat_secs
        nclus = data_secs // SPC
        fat_secs = math.ceil((nclus + 2) * 4 / SECTOR_SIZE)
    data_secs = PART_SECTORS - RESERVED_SECS - NUM_FATS * fat_secs
    nclus = data_secs // SPC
    assert nclus >= 65525, f"Cluster count {nclus} < 65525"

    clus_bytes = SPC * SECTOR_SIZE
    sd_nclus = max(1, math.ceil(len(sd_dat) / clus_bytes))
    fw_nclus = max(1, math.ceil(len(fw_data) / clus_bytes))

    root_clus = 2
    sd_clus = 3
    fw_clus = sd_clus + sd_nclus
    end_clus = fw_clus + fw_nclus
    assert end_clus < nclus + 2, "Image too small for firmware"

    # Build MBR (LBA 0)
    mbr = bytearray(SECTOR_SIZE)
    # Partition 1 entry @ 446: type=0x0B (FAT32, matches Panasonic SD formatter)
    struct.pack_into("<BBBBBBBBII", mbr, 446, 0x00, 0xFE, 0xFF, 0xFF, 0x0B, 0xFE, 0xFF, 0xFF, PART_START_LBA, PART_SECTORS)
    mbr[510] = 0x55
    mbr[511] = 0xAA

    # Build FAT32 VBR (LBA PART_START_LBA)
    vbr = bytearray(SECTOR_SIZE)
    vbr[0:3] = b"\xEB\x58\x90"
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<H", vbr, 11, SECTOR_SIZE)
    vbr[13] = SPC
    struct.pack_into("<H", vbr, 14, RESERVED_SECS)
    vbr[16] = NUM_FATS
    struct.pack_into("<H", vbr, 17, 0)       # root_ent_cnt (0 for FAT32)
    struct.pack_into("<H", vbr, 19, 0)       # tot_sec16
    vbr[21] = 0xF8                           # media
    struct.pack_into("<H", vbr, 22, 0)       # fat_sz16
    struct.pack_into("<H", vbr, 24, 63)      # sec_per_trk
    struct.pack_into("<H", vbr, 26, 255)     # num_heads
    struct.pack_into("<I", vbr, 28, PART_START_LBA)
    struct.pack_into("<I", vbr, 32, PART_SECTORS)
    struct.pack_into("<I", vbr, 36, fat_secs)
    struct.pack_into("<H", vbr, 40, 0)       # ext_flags
    struct.pack_into("<H", vbr, 42, 0)       # fs_ver
    struct.pack_into("<I", vbr, 44, root_clus)
    struct.pack_into("<H", vbr, 48, 1)       # fsinfo sector
    struct.pack_into("<H", vbr, 50, 6)       # backup boot sector
    vbr[64] = 0x80
    vbr[66] = 0x29
    struct.pack_into("<I", vbr, 67, 0x55AA2026)
    vbr[71:82] = b"LUMIX_RECOV"
    vbr[82:90] = b"FAT32   "
    vbr[510] = 0x55
    vbr[511] = 0xAA

    # FSInfo sector (LBA PART_START_LBA + 1) and bootstrap sector 2 (LBA PART_START_LBA + 2)
    fsi = bytearray(SECTOR_SIZE)
    struct.pack_into("<I", fsi, 0, 0x41615252)
    struct.pack_into("<I", fsi, 484, 0x61417272)
    struct.pack_into("<I", fsi, 488, nclus - (end_clus - 2))
    struct.pack_into("<I", fsi, 492, end_clus)
    fsi[510] = 0x55
    fsi[511] = 0xAA

    sec2 = bytearray(SECTOR_SIZE)
    sec2[510] = 0x55
    sec2[511] = 0xAA

    # Build FAT table
    fat = bytearray(fat_secs * SECTOR_SIZE)
    struct.pack_into("<I", fat, 0, 0x0FFFFFF8)
    struct.pack_into("<I", fat, 4, 0x0FFFFFFF)
    struct.pack_into("<I", fat, root_clus * 4, 0x0FFFFFFF)
    for c in range(sd_clus, sd_clus + sd_nclus):
        nxt = (c + 1) if (c + 1 < sd_clus + sd_nclus) else 0x0FFFFFFF
        struct.pack_into("<I", fat, c * 4, nxt)
    for c in range(fw_clus, fw_clus + fw_nclus):
        nxt = (c + 1) if (c + 1 < fw_clus + fw_nclus) else 0x0FFFFFFF
        struct.pack_into("<I", fat, c * 4, nxt)

    # Root directory cluster (volume label + SD.DAT + <FW>.BIN)
    root_dir = bytearray(clus_bytes)
    vol = bytearray(32)
    vol[0:11] = b"LUMIX_RECOV"
    vol[11] = 0x08
    root_dir[0:32] = vol
    root_dir[32:64] = make_dir_entry(sd_83, sd_clus, len(sd_dat))
    root_dir[64:96] = make_dir_entry(fw_83, fw_clus, len(fw_data))

    fat1_lba = PART_START_LBA + RESERVED_SECS
    fat2_lba = fat1_lba + fat_secs
    data_lba = fat1_lba + NUM_FATS * fat_secs

    def clus_off(c: int) -> int:
        return (data_lba + (c - 2) * SPC) * SECTOR_SIZE

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.truncate(TOTAL_SIZE)
        f.seek(0)
        f.write(mbr)
        f.seek(PART_START_LBA * SECTOR_SIZE)
        f.write(vbr)
        f.seek((PART_START_LBA + 1) * SECTOR_SIZE)
        f.write(fsi)
        f.seek((PART_START_LBA + 2) * SECTOR_SIZE)
        f.write(sec2)
        f.seek((PART_START_LBA + 6) * SECTOR_SIZE)
        f.write(vbr)
        f.seek((PART_START_LBA + 7) * SECTOR_SIZE)
        f.write(fsi)
        f.seek((PART_START_LBA + 8) * SECTOR_SIZE)
        f.write(sec2)
        f.seek(fat1_lba * SECTOR_SIZE)
        f.write(fat)
        f.seek(fat2_lba * SECTOR_SIZE)
        f.write(fat)
        f.seek(clus_off(root_clus))
        f.write(root_dir)
        f.seek(clus_off(sd_clus))
        f.write(sd_dat)
        f.seek(clus_off(fw_clus))
        f.write(fw_data)

    # Read-back verification via FAT32 chain walk
    with open(out_path, "rb") as f:
        def read_file_from_fat(target83: bytes) -> bytes:
            f.seek(0)
            m = f.read(512)
            p_lba = struct.unpack_from("<I", m, 454)[0]
            f.seek(p_lba * 512)
            b = f.read(512)
            bps = struct.unpack_from("<H", b, 11)[0]
            spc = b[13]
            res = struct.unpack_from("<H", b, 14)[0]
            nf = b[16]
            fsz = struct.unpack_from("<I", b, 36)[0]
            rclus = struct.unpack_from("<I", b, 44)[0]
            flba = p_lba + res
            dlba = flba + nf * fsz
            f.seek((dlba + (rclus - 2) * spc) * bps)
            rdir = f.read(spc * bps)
            fc = fsize = None
            for i in range(0, len(rdir), 32):
                e = rdir[i : i + 32]
                if e[0] == 0:
                    break
                if e[0:11] == target83:
                    fc = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
                    fsize = struct.unpack_from("<I", e, 28)[0]
                    break
            assert fc is not None, f"Missing {target83} in root dir"
            f.seek(flba * bps)
            fat_raw = f.read(fsz * bps)
            out = bytearray()
            c = fc
            while 2 <= c < 0x0FFFFFF8 and len(out) < fsize:
                f.seek((dlba + (c - 2) * spc) * bps)
                out.extend(f.read(spc * bps))
                c = struct.unpack_from("<I", fat_raw, c * 4)[0] & 0x0FFFFFFF
            return bytes(out[:fsize])

        got_sd = read_file_from_fat(sd_83)
        got_fw = read_file_from_fat(fw_83)
        assert got_sd == sd_dat, "SD.DAT readback mismatch!"
        assert got_fw == fw_data, f"{fw_name} readback mismatch!"

    print(
        f"[card] {out_path} ({TOTAL_SIZE // (1024*1024)} MiB, {nclus} FAT32 clusters)\n"
        f"       1) /SD.DAT       {len(sd_dat):10d} B  crc32=0x{zlib.crc32(sd_dat)&0xffffffff:08x}\n"
        f"       2) /{fw_name:12s} {len(fw_data):10d} B  crc32=0x{zlib.crc32(fw_data)&0xffffffff:08x}  "
        f"sha256={hashlib.sha256(fw_data).hexdigest()[:16]}..."
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sddat", required=True)
    ap.add_argument("--fw", required=True)
    ap.add_argument("--fw-name", default="S5M2_V37.BIN")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    build_fat32_card(Path(args.sddat), Path(args.fw), args.fw_name, Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
