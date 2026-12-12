#!/usr/bin/env python3
"""libinv.py -- inventory / extract / scan every shared object in rfs1 + rfs2.

Why this exists
---------------
`tools/rfs{1,2}_image.py` can `list` and `cat` single files, but a survey of
~280 `.so` files needs three things it does not give:

1. **Regular-file filtering.**  `SquashFsImage.size` for a symlink is the
   *length of the link target*, not the file size.  rfs1's `/usr/lib` alone has
   153 `.so` *entries* of which only 65 are real ELF files -- the rest are
   symlinks into `/mnt/rfs2/...`.  Taking the image listing at face value
   invents dozens of 36-byte "libraries".  `artifacts/rfs{1,2}_tree.lst`
   (produced by `tools/rfs_audit.py`) has the mode column, so it is the
   authority for "is this a regular file".

2. **Case-collision safety on macOS.**  APFS is case-insensitive by default,
   so rfs2's `/usr/lib/xtables/libxt_mark.so` and `libxt_MARK.so` (both real
   regular files) cannot coexist on disk.  `extract` detects the collision and
   reports it instead of silently overwriting; use `--out` on a case-sensitive
   volume (or a disk image) if you need all of them.

3. **Bulk symbol/string triage.**  `exports` / `scan-kw` / `scan-dev` answer
   "which library exports X" and "which library opens /dev/Y" across the whole
   set without hand-running `nm`/`strings` 280 times.

Data source
-----------
    artifacts/ram/rfs1.image     3,541,669 B   squashfs, LZO
    artifacts/ram/rfs2.image    19,063,281 B   squashfs, LZO
    artifacts/rfs1_tree.lst     mode/uid/gid/size/path/symlink-target
    artifacts/rfs2_tree.lst

Requires the *system* python3 (`PySquashfsImage` + python-lzo live there), same
as `tools/rfs1_image.py`.

Usage
-----
    python3 analysis/tools/libinv.py list                # table: fs size path
    python3 analysis/tools/libinv.py list --vendor       # only vendor-built libs
    python3 analysis/tools/libinv.py extract --out /tmp/libinv
    python3 analysis/tools/libinv.py exports --grep 'CPU_|pvc_|DFSLib'
    python3 analysis/tools/libinv.py scan-dev            # /dev/* references
    python3 analysis/tools/libinv.py scan-kw             # codec/format keywords

`extract` writes `<out>/<fs>/<path>` plus `<out>/inventory.tsv`, which the othe
subcommands read back (so they are cheap to re-run).

Vendor classification
---------------------
Two independent signals agree, and both are cheap to check:

* path is under `/usr/pvc/lib`  (Panasonic's own tree);
* the ELF carries `GCC: (GNU) 7.3.0` in `.comment`, the vendor's Linaro
  toolchain -- none of the Debian/Buildroot-shipped libraries do.

The 4 AOSP/BlueZ blobs in rfs2 `/usr/lib` (`libbluetoothdefault`,
`libaudioa2dpdefault`, `libbt-vendor`, `libhardware`) match the second signal
only: they are third-party code built by the vendor toolchain.  They are
reported as `vendor-3rd` so they are not confused with Panasonic-authored code.

Caveats
-------
* ELF parsing here is deliberately minimal (ELF64-LE only) -- it reads section
  headers, translates vaddr<->file offset, and walks `.dynamic`.  It does not
  read symbols; `nm -D` does that, and `nm -D` handles aarch64 ELF fine.
* Apple's `objdump`/`nm` are llvm; `readelf` does not exist on macOS.  Use
  `objdump -p` (`DT_NEEDED`) and `objdump -h` (`section headers`) instead.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import struct
import subprocess
import sys

TREES = {"rfs1": "artifacts/rfs1_tree.lst", "rfs2": "artifacts/rfs2_tree.lst"}
TOOLS = {"rfs1": "tools/rfs1_image.py", "rfs2": "tools/rfs2_image.py"}

VENDOR_PREFIX = "/usr/pvc/lib"
VENDOR_3RD = {
    "/usr/lib/libbluetoothdefault.so.0.0.0",
    "/usr/lib/libaudioa2dpdefault.so.0.0.0",
    "/usr/lib/libbt-vendor.so.0.0.0",
    "/usr/lib/libhardware.so.0.0.0",
}
KW = re.compile(
    r"codec|hevc|h26[45]|encoder|decoder|bitrate|framerate|"
    r"\bisp\b|\braw\b|jpeg|mjpeg|yuv|nv12|\bgop\b|profile|"
    r"icc|icsm|exmem|pvc_|capabilit|issupport|supported|checkformat|"
    r"getformat|setformat", re.I)
DEV = re.compile(r"/dev/[A-Za-z0-9_]+")


# --------------------------------------------------------------------------- #
# image access
# --------------------------------------------------------------------------- #
def _load(mod_name: str, path: str):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# a real library name ends in ".so" or ".so.<something>"; this rejects
# "/lib/modules/4.19.124/modules.softdep", whose name merely *contains* ".so"
SO_NAME = re.compile(r"\.so($|\.)")


def regular_sos(tree: str) -> dict[str, int]:
    """{path: size} for every *regular* (non-symlink, non-dir) `.so` entry."""
    out: dict[str, int] = {}
    with open(tree, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.startswith("-"):      # '-' = regular file, 'd' dir, 'l' symlink
                continue
            f = line.split()
            # mode, "uid:gid", size, path  ->  size is f[2], path is f[3]
            if len(f) < 4 or not SO_NAME.search(f[-1]):
                continue
            try:
                out[f[-1]] = int(f[2])
            except ValueError:
                pass
    return out


def image_files(fs: str) -> dict[str, object]:
    """{path: SquashFsFile} for every non-dir entry that looks like a `.so`."""
    mod = _load(fs, TOOLS[fs])
    img = mod.open_image()
    return {f.path: f for f in img if not f.is_dir and ".so" in f.path}


# --------------------------------------------------------------------------- #
# minimal ELF64
# --------------------------------------------------------------------------- #
class ELF:
    """ELF64-LE reader: sections, vaddr<->offset, .dynamic, .comment."""

    def __init__(self, path: str):
        self.path = path
        d = open(path, "rb").read()
        if d[:4] != b"\x7fELF" or d[4] != 2 or d[5] != 1:
            raise ValueError(f"{path}: not ELF64-LE")
        self.data = d
        (self.e_type, self.e_machine, _ver, self.e_entry, self.e_phoff, self.e_shoff,
         _flags, _ehsize, self.e_phentsize, self.e_phnum, self.e_shentsize,
         self.e_shnum, self.e_shstrndx) = struct.unpack_from("<HHIQQQIHHHHHH", d, 16)
        if not self.e_shoff or not self.e_shnum:
            self.sections = []
            return
        raw = []
        for i in range(self.e_shnum):
            raw.append(struct.unpack_from("<IIQQQQIIQQ", d,
                                          self.e_shoff + i * self.e_shentsize))
        shstr_off = raw[self.e_shstrndx][4]
        self.sections = []
        for (name_off, typ, flags, addr, off, size, link, info, align, entsize) in raw:
            end = d.index(b"\0", shstr_off + name_off)
            name = d[shstr_off + name_off:end].decode("latin-1")
            self.sections.append(dict(name=name, type=typ, flags=flags, addr=addr,
                                      offset=off, size=size, link=link, info=info,
                                      align=align, entsize=entsize))
        self.by_name = {s["name"]: s for s in self.sections}

    def sec(self, name: str):
        return self.by_name.get(name)

    def _covers(self, s, v, key):
        return s["type"] != 8 and s["size"] and s[key] <= v < s[key] + s["size"]

    def v2o(self, v: int):
        for s in self.sections:
            if self._covers(s, v, "addr"):
                return s["offset"] + (v - s["addr"])
        return None

    def o2v(self, o: int):
        for s in self.sections:
            if self._covers(s, o, "offset"):
                return s["addr"] + (o - s["offset"])
        return None

    def _dynamic_pairs(self):
        s = self.sec(".dynamic")
        if not s:
            return []
        return [struct.unpack_from("<qQ", self.data, s["offset"] + i * 16)
                for i in range(s["size"] // 16)]

    def dynstr(self) -> bytes:
        s = self.sec(".dynstr")
        return self.data[s["offset"]:s["offset"] + s["size"]] if s else b""

    def needed(self) -> list[tuple[str, str]]:
        """[(NEEDED|SONAME|RPATH|RUNPATH, string)] in link order."""
        tags = {1: "NEEDED", 14: "SONAME", 15: "RPATH", 29: "RUNPATH"}
        strs = self.dynstr()
        out = []
        for tag, val in self._dynamic_pairs():
            if tag in tags and val < len(strs):
                end = strs.find(b"\0", val)
                out.append((tags[tag], strs[val:end].decode("latin-1")))
        return out

    def comment(self) -> str:
        s = self.sec(".comment")
        if not s:
            return ""
        blob = self.data[s["offset"]:s["offset"] + s["size"]]
        return " ".join(re.findall(rb"[ -~]{4,}", blob)[0:3][0].decode("latin-1")
                        .split()) if blob else ""

    def cstr(self, v: int, maxlen: int = 200) -> str:
        o = self.v2o(v)
        if o is None:
            return ""
        end = self.data.find(b"\0", o, o + maxlen)
        return self.data[o:end if end >= 0 else o + maxlen].decode("latin-1")


# --------------------------------------------------------------------------- #
# classification
# --------------------------------------------------------------------------- #
def classify(fs: str, path: str, elf: ELF | None) -> str:
    if path.startswith(VENDOR_PREFIX):
        return "vendor"
    if path in VENDOR_3RD:
        return "vendor-3rd"
    if elf is not None and "GNU) 7.3.0" in elf.comment():
        return "vendor-3rd"
    return "generic"


def nm_syms(path: str, undefined: bool = False) -> list[str]:
    cmd = ["nm", "-D"] + (["-u"] if undefined else ["--defined-only"]) + [path]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             errors="replace").stdout
    except FileNotFoundError:
        sys.exit("nm not found")
    syms = []
    for line in out.splitlines():
        f = line.split()
        if not f:
            continue
        name = f[-1]
        if name.startswith("_") or name in ("U",):
            continue
        if undefined and f[0] != "U":
            continue
        syms.append(name.split("@")[0])
    return sorted(set(syms))


# --------------------------------------------------------------------------- #
# subcommands
# --------------------------------------------------------------------------- #
def rows_from_images() -> list[dict]:
    rows = []
    for fs in ("rfs1", "rfs2"):
        want = regular_sos(TREES[fs])
        have = image_files(fs)
        for path, size in want.items():
            f = have.get(path)
            if f is None:
                continue
            try:
                data = f.read_bytes()
            except Exception:
                continue
            rows.append({"fs": fs, "path": path, "size": len(data), "blob": data})
    return rows


def cmd_list(args) -> int:
    rows = rows_from_images()
    table = []
    for r in rows:
        elf = None
        try:
            tmp = "/tmp/libinv-probe.so"
            open(tmp, "wb").write(r["blob"])
            elf = ELF(tmp)
        except Exception:
            pass
        kind = classify(r["fs"], r["path"], elf)
        if args.vendor and not kind.startswith("vendor"):
            continue
        table.append((r["fs"], r["size"], r["path"], kind))
    table.sort(key=lambda t: (t[3], -t[1]))
    for fs, size, path, kind in table:
        print(f"{fs}\t{size:>9}\t{kind:9s}\t{path}")
    print(f"\n{len(table)} regular .so", file=sys.stderr)
    return 0


def cmd_extract(args) -> int:
    out = args.out
    os.makedirs(out, exist_ok=True)
    rows = rows_from_images()
    manifest, collisions = [], []
    seen_real = {}
    for r in rows:
        dest = os.path.join(out, r["fs"], r["path"].lstrip("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and os.path.getsize(dest) != r["size"]:
            collisions.append(r["path"])          # case-insensitive volume
        open(dest, "wb").write(r["blob"])
        seen_real.setdefault(r["path"].lower(), []).append(r["path"])
        manifest.append((r["fs"], r["size"], r["path"], dest))
    with open(os.path.join(out, "inventory.tsv"), "w") as fh:
        fh.write("fs\tsize\tpath\tfile\n")
        for m in manifest:
            fh.write("\t".join(map(str, m)) + "\n")
    print(f"extracted {len(manifest)} regular .so -> {out}", file=sys.stderr)
    if collisions:
        print("WARNING: {0} case-collisions overwritten (case-insensitive FS):"
              .format(len(collisions)), file=sys.stderr)
        for c in collisions:
            print("   ", c, file=sys.stderr)
    return 0


def _iter_inventory(out: str):
    tsv = os.path.join(out, "inventory.tsv")
    if not os.path.exists(tsv):
        sys.exit(f"{tsv} missing; run `libinv.py extract --out {out}` first")
    for line in open(tsv).read().splitlines()[1:]:
        fs, size, path, disk = line.split("\t")
        yield fs, int(size), path, disk


def cmd_exports(args) -> int:
    pat = re.compile(args.grep) if args.grep else None
    for fs, size, path, disk in _iter_inventory(args.out):
        try:
            ELF(disk)
        except Exception:
            continue
        syms = nm_syms(disk)
        if pat:
            syms = [s for s in syms if pat.search(s)]
        if not syms:
            continue
        print(f"### {fs}{path}  ({size} B, {len(syms)} matching exports)")
        for s in syms:
            print(f"    {s}")
    return 0


def cmd_scan_dev(args) -> int:
    for fs, size, path, disk in _iter_inventory(args.out):
        try:
            ELF(disk)
        except Exception:
            continue
        blob = open(disk, "rb").read()
        hits = sorted({m.group().decode() for m in
                       re.finditer(rb"/dev/[A-Za-z0-9_]+", blob)})
        hits = [h for h in hits if h in {
            "/dev/icc", "/dev/icc0", "/dev/icsm", "/dev/exmem", "/dev/mem",
            "/dev/pvc_eeprom", "/dev/usb_mem", "/dev/g_ms", "/dev/scullp0"}]
        if hits or args.all:
            print(f"{fs}{path}\t{' '.join(hits) if hits else '-'}")
    return 0


def cmd_scan_kw(args) -> int:
    for fs, size, path, disk in _iter_inventory(args.out):
        try:
            ELF(disk)
        except Exception:
            continue
        hits = sorted({s for s in nm_syms(disk) if KW.search(s)})
        uhits = sorted({s for s in nm_syms(disk, undefined=True) if KW.search(s)})
        if hits or uhits:
            print(f"### {fs}{path}  ({size} B)")
            if hits:
                print("  D:", ", ".join(hits[:40]))
            if uhits:
                print("  U:", ", ".join(uhits[:40]))
    return 0


def cmd_dyn(args) -> int:
    for fs, size, path, disk in _iter_inventory(args.out):
        try:
            e = ELF(disk)
        except Exception:
            continue
        deps = [f"{k}={v}" for k, v in e.needed()]
        if deps:
            print(f"{fs}{path}: {'; '.join(deps)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="rfs1/rfs2 shared-object inventory")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list")
    p.add_argument("--vendor", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("extract")
    p.add_argument("--out", default="/tmp/libinv")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("exports")
    p.add_argument("--out", default="/tmp/libinv")
    p.add_argument("--grep", default=None)
    p.set_defaults(func=cmd_exports)

    p = sub.add_parser("scan-dev")
    p.add_argument("--out", default="/tmp/libinv")
    p.add_argument("--all", action="store_true")
    p.set_defaults(func=cmd_scan_dev)

    p = sub.add_parser("scan-kw")
    p.add_argument("--out", default="/tmp/libinv")
    p.set_defaults(func=cmd_scan_kw)

    p = sub.add_parser("dyn")
    p.add_argument("--out", default="/tmp/libinv")
    p.set_defaults(func=cmd_dyn)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
