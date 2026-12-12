#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""release_manager.py —— 固件包与插件归档、校验与 Git Release 发布管理工具。

职责：
1. 检验（inspect）固件 `.BIN`（UPD 容器版本、改动分区、loader1 防砖桩型号、boot_guard）与 `.LMD`（LMOD v1/v2 头）；
2. 严禁未授权把含展开 AES-5 密钥的 `SD.DAT` 纳入发布包（默认硬拒绝）；
3. 归档（stage / register-unverified）到 `work/releases/<tag>/`（含 `CHECKSUMS.txt`、`RELEASE_NOTES.md` 与确定性 SD 插件 zip 包），
   并同步更新版本清单 `docs/releases/manifest.json` 与总览文档 `docs/RELEASES.md`；
4. 发布（publish）到自建 Gitea Releases，强制执行验证分层门控：
   - `unverified`：严禁发布，除非显式加 `--draft`（强制 `draft=true` 且 `prerelease=true`）
   - `qemu_verified`：强制 `prerelease=true`
   - `hw_verified`：允许正式 Release（`prerelease=false`）
5. 访问远端 Gitea 主机时直连绕过本机 HTTP 代理（避免 LibreSSL SSL_ERROR_SYSCALL），
   并使用分块流式 multipart 上传大体积固件附件（171 MiB+）。
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import ssl
import struct
import subprocess
import sys
import urllib.parse
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.guards import boot_guard  # noqa: E402

DEFAULT_STOCK_BIN = REPO_ROOT / "firmware" / "S5m2_V37.bin"
DEFAULT_MANIFEST_PATH = REPO_ROOT / "docs" / "releases" / "manifest.json"
DEFAULT_LEDGER_PATH = REPO_ROOT / "docs" / "RELEASES.md"
DEFAULT_WORK_RELEASES_DIR = REPO_ROOT / "work" / "releases"

VALID_STATUSES = ("unverified", "qemu_verified", "hw_verified")
VALID_CATEGORIES = ("pure-l1", "plugins", "stock-base", "fused", "rescue")

STATUS_LABELS = {
    "hw_verified": "真机已验证",
    "qemu_verified": "QEMU 已验证",
    "unverified": "未验证（暂不发布）",
}

CATEGORY_LABELS = {
    "pure-l1": "纯 L1 底包+插件",
    "plugins": "SD 卡插件更新",
    "stock-base": "纯原厂防砖底包",
    "fused": "静态融合固件",
    "rescue": "救砖/防砖试验包",
}

LOADER1_STUB_MAP = {
    boot_guard.STOCK_LOADER1_H1_V37: "stock-v37 (无防砖桩)",
    boot_guard.OPTA_LOADER1_H1_V37: "optA-v1 (80-insn)",
    boot_guard.OPTA_LOADER1_H1_V37_V2: "optA-v2 (Playback + 半按快门)",
    boot_guard.OPTA_LOADER1_H1_V37_V3_LVF: "optA-v3 (Playback + LVF)",
    boot_guard.OPTA_LOADER1_H1_V37_V4_LVF: "optA-v4 (Playback + LVF, Core-0)",
    boot_guard.OPTA_LOADER1_H1_V37_V5_LVF: "optA-v5 (Playback + LVF, SMPEN + SD-VDD)",
    boot_guard.OPTA_LOADER1_H1_V37_V6_LVF: "optA-v6 (Playback + LVF, Fail-Safe + NAND PHY)",
    boot_guard.OPTA_LOADER1_H1_V37_V7_LVF: "optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)",
}

LMOD_HDR_SIZE = 64
SDDAT_SIZE = 129024
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
CHUNK_SIZE = 1024 * 1024


class ReleaseError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Hashing & Secret Guard
# ---------------------------------------------------------------------------

def file_hashes(path: Path) -> tuple[int, str, str]:
    """Compute (size, crc32_hex, sha256_hex) streaming in 1 MiB chunks."""
    h_sha = hashlib.sha256()
    crc = 0
    total = 0
    with path.open("rb") as f:
        while True:
            buf = f.read(CHUNK_SIZE)
            if not buf:
                break
            total += len(buf)
            crc = zlib.crc32(buf, crc)
            h_sha.update(buf)
    return total, f"{crc & 0xFFFFFFFF:08x}", h_sha.hexdigest()


def check_not_secret_sddat(path: Path, allow_secret: bool = False) -> None:
    """Block SD.DAT / 129,024 B recovery stub carrying expanded AES-5 keys."""
    if allow_secret:
        return
    name_upper = path.name.upper()
    is_sddat_name = name_upper == "SD.DAT" or (
        name_upper.endswith(".DAT") and "SD" in name_upper
    )
    size = path.stat().st_size if path.exists() else -1
    if name_upper == "SD.DAT" or (is_sddat_name and size == SDDAT_SIZE):
        raise ReleaseError(
            f"安全红线拒绝：{path} 疑似含展开 AES-5 轮密钥的救砖 SD.DAT（{size} B），"
            "默认禁止归档与上传；如确属无密钥测试文件，请显式传 --allow-secret-sddat。"
        )


# ---------------------------------------------------------------------------
# Firmware & Plugin Inspection
# ---------------------------------------------------------------------------

def identify_loader1_stub(h1_hex: str) -> str:
    return LOADER1_STUB_MAP.get(h1_hex.lower(), f"unknown ({h1_hex[:16]}…)")


def inspect_upd_bin(
    pkg_path: Path,
    stock_path: Path = DEFAULT_STOCK_BIN,
    run_boot_guard: bool = True,
    real_hardware: bool = True,
    program_stock: Path | None = None,
    program_new: Path | None = None,
) -> dict[str, Any]:
    """Inspect a .BIN/.UPD firmware container against stock reference."""
    if not pkg_path.is_file():
        raise ReleaseError(f"固件包不存在：{pkg_path}")
    size, crc32_hex, sha256_hex = file_hashes(pkg_path)
    data = pkg_path.read_bytes()
    if data[:4] != b"UPD\0":
        raise ReleaseError(f"{pkg_path} 不是有效的 UPD\\0 容器")

    ver_lo = struct.unpack_from("<H", data, 0x1C)[0]
    ver_hi = struct.unpack_from("<H", data, 0x1E)[0]
    fw_ver_hex = f"0x{ver_hi:04x}"

    ne = boot_guard.entries_of(data)
    n1 = boot_guard.find_entry(ne, "loader1")
    loader1_h1 = n1["h1"]
    stub_desc = identify_loader1_stub(loader1_h1)

    changed_parts: list[str] = []
    boot_guard_status = "skipped"

    if stock_path and stock_path.is_file():
        stock_data = stock_path.read_bytes()
        se = boot_guard.entries_of(stock_data)
        for s, n in zip(se, ne):
            if s["size"] == 0 and n["size"] == 0:
                continue
            if boot_guard.payload(stock_data, s) != boot_guard.payload(data, n):
                changed_parts.append(f"{n['name']}#{n['idx']}")

        if run_boot_guard:
            prog_checked = False
            if bool(program_stock) ^ bool(program_new):
                raise ReleaseError("--program-stock 与 --program-new 必须成对给出")
            if program_stock and program_new:
                boot_guard.check_program_plaintext(
                    program_stock.read_bytes(), program_new.read_bytes()
                )
                prog_checked = True
            try:
                boot_guard.check_package(
                    stock_data,
                    data,
                    allow=None,
                    real_hardware=real_hardware,
                    program_checked=prog_checked,
                )
            except boot_guard.GuardError as exc:
                raise ReleaseError(f"boot_guard 检查失败（{pkg_path.name}）：{exc}") from exc
            boot_guard_status = "real-hardware-pass" if real_hardware else "emu-pass"
    elif run_boot_guard:
        raise ReleaseError(f"缺少官方基准包以执行 boot_guard：{stock_path}")

    return {
        "kind": "upd",
        "size": size,
        "crc32": crc32_hex,
        "sha256": sha256_hex,
        "fw_version": fw_ver_hex,
        "fw_version_pair": f"0x{ver_lo:04x}/0x{ver_hi:04x}",
        "loader1_h1": loader1_h1,
        "loader1_stub": stub_desc,
        "changed_partitions": changed_parts,
        "boot_guard": boot_guard_status,
    }


def inspect_lmod(path: Path) -> dict[str, Any]:
    """Inspect an .LMD plugin (64-byte LMOD v1/v2 header)."""
    if not path.is_file():
        raise ReleaseError(f"插件不存在：{path}")
    size, crc32_hex, sha256_hex = file_hashes(path)
    data = path.read_bytes()
    if len(data) < LMOD_HDR_SIZE or data[:4] != b"LMOD":
        raise ReleaseError(f"{path} 不是有效的 LMOD 文件（magic 错误或长度不足 64 B）")

    abi_ver, flags = struct.unpack_from("<HH", data, 0x04)
    target_fw, min_api_ver = struct.unpack_from("<II", data, 0x08)
    load_va = struct.unpack_from("<Q", data, 0x10)[0]
    entry_off, code_size, bss_size, hdr_crc32 = struct.unpack_from("<IIII", data, 0x18)
    raw_name = data[0x28:0x38].split(b"\0", 1)[0]
    mod_name = raw_name.decode("ascii", errors="replace")

    return {
        "kind": "lmod",
        "size": size,
        "crc32": crc32_hex,
        "sha256": sha256_hex,
        "mod_name": mod_name,
        "abi_ver": abi_ver,
        "flags": f"0x{flags:02x}",
        "target_fw": f"0x{target_fw:04x}",
        "min_api_ver": min_api_ver,
        "load_va": f"0x{load_va:x}",
        "entry_off": f"0x{entry_off:x}",
        "code_size": code_size,
        "bss_size": bss_size,
        "hdr_crc32": f"{hdr_crc32:08x}",
    }


def inspect_file(
    path: Path,
    stock_path: Path = DEFAULT_STOCK_BIN,
    run_boot_guard: bool = True,
    real_hardware: bool = True,
    program_stock: Path | None = None,
    program_new: Path | None = None,
    allow_secret_sddat: bool = False,
) -> dict[str, Any]:
    check_not_secret_sddat(path, allow_secret=allow_secret_sddat)
    suffix = path.suffix.lower()
    if suffix in (".bin", ".upd"):
        return inspect_upd_bin(
            path,
            stock_path=stock_path,
            run_boot_guard=run_boot_guard,
            real_hardware=real_hardware,
            program_stock=program_stock,
            program_new=program_new,
        )
    if suffix == ".lmd":
        return inspect_lmod(path)
    size, crc32_hex, sha256_hex = file_hashes(path)
    return {
        "kind": "file",
        "size": size,
        "crc32": crc32_hex,
        "sha256": sha256_hex,
    }


# ---------------------------------------------------------------------------
# Deterministic ZIP & Checksums
# ---------------------------------------------------------------------------

def build_deterministic_zip(out_zip: Path, items: list[tuple[Path, str]]) -> Path:
    """Create a reproducible ZIP archive with fixed timestamps and sorted paths."""
    seen_arc: set[str] = set()
    normalized: list[tuple[Path, str]] = []
    for src, rel in items:
        if not src.is_file():
            raise ReleaseError(f"SD 打包源文件不存在：{src}")
        check_not_secret_sddat(src, allow_secret=False)
        arc = rel.replace("\\", "/").lstrip("/")
        if not arc or arc.endswith("/") or any(p == ".DS_Store" for p in arc.split("/")):
            raise ReleaseError(f"非法的 ZIP 内路径：{rel}")
        if arc in seen_arc:
            raise ReleaseError(f"ZIP 内路径重复：{arc}")
        seen_arc.add(arc)
        normalized.append((src, arc))

    normalized.sort(key=lambda x: x[1])
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arc in normalized:
            zi = zipfile.ZipInfo(filename=arc, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, src.read_bytes())
    return out_zip


def write_checksums_file(stage_dir: Path, staged_files: list[Path], header_comment: str) -> Path:
    lines = [f"# {header_comment}"]
    for p in staged_files:
        size, crc32_hex, sha256_hex = file_hashes(p)
        lines.append(f"{p.name:<34} size={size:>10}  crc32={crc32_hex}  sha256={sha256_hex}")
    out = stage_dir / "CHECKSUMS.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Manifest & RELEASES.md Ledger
# ---------------------------------------------------------------------------

def load_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict[str, Any]:
    if not path.is_file():
        return {"schema_version": 1, "releases": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if "releases" not in data or not isinstance(data["releases"], list):
        raise ReleaseError(f"清单格式损坏：{path}")
    return data


def save_manifest(manifest: dict[str, Any], path: Path = DEFAULT_MANIFEST_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def upsert_release_entry(manifest: dict[str, Any], entry: dict[str, Any]) -> None:
    releases = manifest["releases"]
    for idx, cur in enumerate(releases):
        if cur.get("tag") == entry["tag"]:
            releases[idx] = entry
            return
    releases.append(entry)


def _format_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MiB ({size:,} B)"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB ({size:,} B)"
    return f"{size} B"


def _infer_release_meta(entry: dict[str, Any]) -> tuple[str, str]:
    """Return (fw_version_display, stub_display) from assets."""
    fw_vers: list[str] = []
    stubs: list[str] = []
    for a in entry.get("assets", []):
        meta = a.get("meta", {})
        if meta.get("kind") == "upd":
            if meta.get("fw_version"):
                fw_vers.append(meta["fw_version"])
            if meta.get("loader1_stub"):
                stubs.append(meta["loader1_stub"])
    fw_str = ", ".join(dict.fromkeys(fw_vers)) if fw_vers else "SD 卡热加载（无需重刷 NAND）"
    stub_str = ", ".join(dict.fromkeys(stubs)) if stubs else "沿用机身纯 L1 底包"
    return fw_str, stub_str


def render_release_notes_md(entry: dict[str, Any]) -> str:
    """Render concise Markdown body for a Gitea Release & local RELEASE_NOTES.md."""
    fw_str, stub_str = _infer_release_meta(entry)
    lines = [
        f"## {entry.get('title') or entry['tag']}",
        "",
        f"- **发布状态**: `{entry['status']}`（{STATUS_LABELS.get(entry['status'], entry['status'])}）",
        f"- **产物类别**: `{entry['category']}`（{CATEGORY_LABELS.get(entry['category'], entry['category'])}）",
        f"- **固件版本**: {fw_str}",
        f"- **防砖桩 / 热键**: {stub_str}",
    ]
    if entry.get("base_nand_tag"):
        lines.append(f"- **依赖底包版本**: `{entry['base_nand_tag']}`")
    if entry.get("commit"):
        lines.append(f"- **对应代码提交**: `{entry['commit']}`")
    if entry.get("summary"):
        lines.extend(["", "### 说明", "", entry["summary"].strip()])
    if entry.get("extra_notes"):
        lines.extend(["", entry["extra_notes"].strip()])

    lines.extend([
        "",
        "### 文件校验清单",
        "",
        "| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |",
        "|---|---|---|---|---|",
    ])
    for a in entry.get("assets", []):
        meta = a.get("meta", {})
        info_parts: list[str] = []
        if meta.get("kind") == "upd":
            info_parts.append(f"ver={meta.get('fw_version')}")
            info_parts.append(f"stub={meta.get('loader1_stub')}")
            if meta.get("changed_partitions"):
                info_parts.append("changed=" + ",".join(meta["changed_partitions"]))
            if meta.get("boot_guard"):
                info_parts.append(f"guard={meta['boot_guard']}")
        elif meta.get("kind") == "lmod":
            info_parts.append(
                f"ABI v{meta.get('abi_ver')} flags={meta.get('flags')} "
                f"va={meta.get('load_va')} name=`{meta.get('mod_name')}`"
            )
        elif a.get("name", "").endswith(".zip"):
            info_parts.append("SD 卡 /LUMIX 一键解压包")
        lines.append(
            f"| `{a['name']}` | {_format_size(a['size'])} | `{a['crc32']}` | "
            f"`{a['sha256'][:16]}…` | {'; '.join(info_parts) or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def generate_ledger_md(manifest: dict[str, Any], out_path: Path = DEFAULT_LEDGER_PATH) -> None:
    releases = manifest.get("releases", [])
    published_or_verified = [r for r in releases if r.get("status") != "unverified"]
    unverified = [r for r in releases if r.get("status") == "unverified"]

    lines = [
        "# 固件与插件发布台账（RELEASES）",
        "",
        "> 本文件由 `python3 tools/packaging/release_manager.py` 根据 [docs/releases/manifest.json](releases/manifest.json) 自动生成。",
        "> 严禁将 `*.bin` 等大体积固件二进制直接提交进 Git；所有已验证成品均作为自建 Git 仓库 Release 附件分发，含密钥的 `SD.DAT` 严禁上传。",
        "",
        "## 一、已验证与发布版本总览",
        "",
        "| Tag | 状态 | 类别 | 固件版本 | 防砖桩与热键 | 附件数 | Git Release |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in published_or_verified:
        fw_str, stub_str = _infer_release_meta(r)
        st = STATUS_LABELS.get(r["status"], r["status"])
        cat = CATEGORY_LABELS.get(r["category"], r["category"])
        url = r.get("release_url")
        link = f"[Release]({url})" if url else "仅本地已归档（未推送）"
        lines.append(
            f"| `{r['tag']}` | {st} | {cat} | {fw_str} | {stub_str} | "
            f"{len(r.get('assets', []))} | {link} |"
        )
    if not published_or_verified:
        lines.append("| - | - | - | - | - | 0 | - |")

    lines.extend(["", "## 二、各版本详情与校验信息"])
    for r in published_or_verified:
        lines.extend(["", f"### `{r['tag']}` — {r.get('title', '')}"])
        if r.get("release_url"):
            lines.append(f"- **Git Release**: {r['release_url']}")
        if r.get("published_at"):
            lines.append(f"- **发布时间 (UTC)**: {r['published_at']}")
        if r.get("stage_dir"):
            lines.append(f"- **本地归档目录**: `{r['stage_dir']}`")
        lines.append("")
        # Reuse detail bullets & table from render_release_notes_md (skipping its first H2 line)
        notes_lines = render_release_notes_md(r).splitlines()[2:]
        lines.extend(notes_lines)

    lines.extend([
        "",
        "## 三、未验证 / 暂不发布构建（仅本地登记）",
        "",
        "> 以下构建尚未完成全部冷启动或实机/模拟器全链路验证，**禁止推送为正式 Release**（如确需远端暂存只能 `--draft`）。",
        "",
    ])
    if not unverified:
        lines.append("当前无未验证登记项。")
    else:
        for r in unverified:
            lines.append(f"### `{r['tag']}` — {r.get('title', '')}")
            lines.append(f"- **状态**: `{r['status']}`（{STATUS_LABELS['unverified']}）")
            lines.append(f"- **未发布原因**: {r.get('unverified_reason') or r.get('summary') or '尚在验证中'}")
            lines.append("")
            lines.append("| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |")
            lines.append("|---|---|---|---|---|---|---|")
            for a in r.get("assets", []):
                meta = a.get("meta", {})
                lines.append(
                    f"| `{a.get('source_path', a['name'])}` | {_format_size(a['size'])} | "
                    f"{meta.get('fw_version', '-')} | {meta.get('loader1_stub', '-')} | "
                    f"{', '.join(meta.get('changed_partitions', [])) or '-'} | "
                    f"`{a['crc32']}` | `{a['sha256'][:16]}…` |"
                )
            lines.append("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Gitea API Client (Direct HTTPS, Proxy-Bypassed, Streaming Multipart)
# ---------------------------------------------------------------------------

def parse_remote_url(remote_url: str) -> tuple[str, int, str, str]:
    """Parse HTTPS remote URL into (host, port, owner, repo)."""
    u = urllib.parse.urlparse(remote_url.strip())
    if u.scheme != "https" or not u.hostname:
        raise ReleaseError(f"当前仅支持 HTTPS Git 仓库地址：{remote_url}")
    host = u.hostname
    port = u.port or 443
    parts = [p for p in u.path.strip("/").split("/") if p]
    if len(parts) < 2:
        raise ReleaseError(f"无法从远程 URL 解析 owner/repo：{remote_url}")
    owner = parts[-2]
    repo = parts[-1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    return host, port, owner, repo


def get_remote_url(remote_name: str = "origin", repo_root: Path = REPO_ROOT) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_root), "remote", "get-url", remote_name],
        text=True, capture_output=True, check=False,
    )
    if res.returncode != 0:
        raise ReleaseError(f"获取 git remote `{remote_name}` 失败：{res.stderr.strip()}")
    return res.stdout.strip()


def get_gitea_token(host: str, port: int) -> str:
    env_tok = os.environ.get("GITEA_TOKEN", "").strip()
    if env_tok:
        return env_tok
    host_spec = f"{host}:{port}" if port != 443 else host
    proc = subprocess.run(
        ["git", "credential", "fill"],
        input=f"protocol=https\nhost={host_spec}\n\n",
        text=True, capture_output=True, check=False,
    )
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            if line.startswith("password="):
                pw = line.split("=", 1)[1].strip()
                if pw:
                    return pw
    raise ReleaseError(
        f"未能获取 {host_spec} 的访问令牌：请设置环境变量 GITEA_TOKEN 或配置 git credential。"
    )


class GiteaReleaseClient:
    """Minimal Gitea/Forgejo Releases REST API client using direct HTTPS (no proxy)."""

    def __init__(self, host: str, port: int, owner: str, repo: str, token: str):
        self.host = host
        self.port = port
        self.owner = owner
        self.repo = repo
        self.token = token
        self.base_url = f"https://{host}:{port}" if port != 443 else f"https://{host}"
        self.api_prefix = f"/api/v1/repos/{owner}/{repo}"
        self._ssl_ctx = ssl.create_default_context()

    def _connect(self, timeout: int = 600) -> http.client.HTTPSConnection:
        return http.client.HTTPSConnection(
            self.host, self.port, timeout=timeout, context=self._ssl_ctx
        )

    def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        conn = self._connect(timeout=60)
        headers = {
            "Authorization": f"token {self.token}",
            "Accept": "application/json",
            "User-Agent": "lumix-release-manager/1.0",
        }
        body: bytes | None = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
            return resp.status, data
        finally:
            conn.close()

    def list_releases(self) -> list[dict[str, Any]]:
        status, data = self._request_json("GET", f"{self.api_prefix}/releases?limit=50")
        if status != 200 or not isinstance(data, list):
            raise ReleaseError(f"查询远端 Release 列表失败：HTTP {status} {data}")
        return data

    def get_release_by_tag(self, tag: str) -> dict[str, Any] | None:
        q_tag = urllib.parse.quote(tag, safe="")
        status, data = self._request_json("GET", f"{self.api_prefix}/releases/tags/{q_tag}")
        if status == 404:
            return None
        if status != 200 or not isinstance(data, dict):
            raise ReleaseError(f"查询 Release `{tag}` 失败：HTTP {status} {data}")
        return data

    def upsert_release(
        self,
        tag: str,
        target_commitish: str,
        name: str,
        body: str,
        draft: bool,
        prerelease: bool,
    ) -> dict[str, Any]:
        existing = self.get_release_by_tag(tag)
        payload = {
            "tag_name": tag,
            "target_commitish": target_commitish,
            "name": name,
            "body": body,
            "draft": draft,
            "prerelease": prerelease,
        }
        if existing is None:
            status, data = self._request_json("POST", f"{self.api_prefix}/releases", payload)
            if status not in (200, 201) or not isinstance(data, dict):
                raise ReleaseError(f"创建 Release `{tag}` 失败：HTTP {status} {data}")
            return data

        rel_id = existing["id"]
        patch_payload = {
            "tag_name": tag,
            "target_commitish": target_commitish,
            "name": name,
            "body": body,
            "draft": draft,
            "prerelease": prerelease,
        }
        status, data = self._request_json(
            "PATCH", f"{self.api_prefix}/releases/{rel_id}", patch_payload
        )
        if status != 200 or not isinstance(data, dict):
            raise ReleaseError(f"更新 Release `{tag}` 失败：HTTP {status} {data}")
        if not data.get("assets") and existing.get("assets"):
            data["assets"] = existing["assets"]
        return data

    def delete_asset(self, release_id: int, asset_id: int) -> None:
        status, data = self._request_json(
            "DELETE", f"{self.api_prefix}/releases/{release_id}/assets/{asset_id}"
        )
        if status not in (200, 204):
            raise ReleaseError(f"删除旧附件 {asset_id} 失败：HTTP {status} {data}")

    def upload_asset_streaming(self, release_id: int, file_path: Path, asset_name: str) -> dict[str, Any]:
        """Stream multipart/form-data attachment with exact Content-Length."""
        file_size = file_path.stat().st_size
        boundary = f"----LumixReleaseBoundary{os.getpid()}7f9a3c"
        safe_filename = asset_name.replace('"', "_")
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="attachment"; filename="{safe_filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        content_length = len(head) + file_size + len(tail)

        q_name = urllib.parse.quote(asset_name, safe="")
        path = f"{self.api_prefix}/releases/{release_id}/assets?name={q_name}"

        conn = self._connect(timeout=600)
        try:
            conn.putrequest("POST", path)
            conn.putheader("Authorization", f"token {self.token}")
            conn.putheader("Accept", "application/json")
            conn.putheader("User-Agent", "lumix-release-manager/1.0")
            conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            conn.putheader("Content-Length", str(content_length))
            conn.endheaders()

            conn.send(head)
            with file_path.open("rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    conn.send(chunk)
            conn.send(tail)

            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
            except Exception:
                data = raw
            if resp.status not in (200, 201) or not isinstance(data, dict):
                raise ReleaseError(
                    f"上传附件 `{asset_name}` ({file_size} B) 失败：HTTP {resp.status} {data}"
                )
            remote_size = data.get("size")
            if remote_size != file_size:
                raise ReleaseError(
                    f"上传附件 `{asset_name}` 大小校验失败：本地 {file_size} B != 远端 {remote_size} B"
                )
            return data
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Verification Gate & Publish Logic
# ---------------------------------------------------------------------------

def resolve_publish_flags(
    status: str,
    draft: bool = False,
    force_prerelease: bool = False,
) -> tuple[bool, bool]:
    """Enforce status-based Release gating: return (effective_draft, effective_prerelease)."""
    if status not in VALID_STATUSES:
        raise ReleaseError(f"未知状态 `{status}`，必须是 {VALID_STATUSES}")
    if status == "unverified":
        if not draft:
            raise ReleaseError(
                "验证门控拒绝：未验证版本（status=unverified）严禁推送为正式或预发布 Release；"
                "如需仅保存草稿，请显式加 --draft。"
            )
        return True, True
    if status == "qemu_verified":
        return bool(draft), True
    # hw_verified
    return bool(draft), bool(force_prerelease)


def _git_head_sha(repo_root: Path = REPO_ROOT) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        text=True, capture_output=True, check=False,
    )
    if res.returncode == 0:
        return res.stdout.strip()
    return "main"


def _parse_mapping_arg(spec: str) -> tuple[Path, str]:
    if ":" in spec:
        src_s, dst_s = spec.split(":", 1)
        src = Path(src_s)
        if not src.is_absolute():
            src = REPO_ROOT / src
        return src, dst_s
    src = Path(spec)
    if not src.is_absolute():
        src = REPO_ROOT / src
    return src, src.name


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_inspect(args: argparse.Namespace) -> int:
    stock = Path(args.stock)
    if not stock.is_absolute():
        stock = REPO_ROOT / stock
    prog_s = Path(args.program_stock) if args.program_stock else None
    prog_n = Path(args.program_new) if args.program_new else None
    results = []
    for raw_p in args.files:
        p = Path(raw_p)
        if not p.is_absolute():
            p = REPO_ROOT / p
        info = inspect_file(
            p,
            stock_path=stock,
            run_boot_guard=not args.no_boot_guard,
            real_hardware=not args.allow_emulator_only,
            program_stock=prog_s,
            program_new=prog_n,
            allow_secret_sddat=args.allow_secret_sddat,
        )
        info["file"] = str(p)
        results.append(info)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def cmd_stage(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    ledger_path = Path(args.ledger)
    work_dir = Path(args.work_dir)
    stock = Path(args.stock)
    if not stock.is_absolute():
        stock = REPO_ROOT / stock
    prog_s = Path(args.program_stock) if args.program_stock else None
    prog_n = Path(args.program_new) if args.program_new else None

    if not args.asset and not args.sd_bundle:
        raise ReleaseError("至少需要提供 --asset 或 --sd-bundle")

    stage_dir = work_dir / args.tag
    stage_dir.mkdir(parents=True, exist_ok=True)

    staged_files: list[Path] = []
    asset_records: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for spec in args.asset:
        src, dest_name = _parse_mapping_arg(spec)
        if not src.is_file():
            raise ReleaseError(f"源文件不存在：{src}")
        if dest_name in seen_names:
            raise ReleaseError(f"目标文件名重复：{dest_name}")
        seen_names.add(dest_name)

        meta = inspect_file(
            src,
            stock_path=stock,
            run_boot_guard=not args.no_boot_guard,
            real_hardware=not args.allow_emulator_only,
            program_stock=prog_s,
            program_new=prog_n,
            allow_secret_sddat=args.allow_secret_sddat,
        )
        dst = stage_dir / dest_name
        shutil.copy2(src, dst)
        staged_files.append(dst)
        try:
            rel_src = str(src.resolve().relative_to(REPO_ROOT.resolve()))
        except ValueError:
            rel_src = str(src)
        asset_records.append({
            "name": dest_name,
            "source_path": rel_src,
            "size": meta["size"],
            "crc32": meta["crc32"],
            "sha256": meta["sha256"],
            "meta": meta,
        })

    if args.sd_bundle:
        if not args.sd_file:
            raise ReleaseError("使用 --sd-bundle 时必须至少指定一个 --sd-file SRC:REL_PATH")
        sd_items = [_parse_mapping_arg(spec) for spec in args.sd_file]
        zip_path = stage_dir / args.sd_bundle
        if zip_path.name in seen_names:
            raise ReleaseError(f"ZIP 名字与附件冲突：{zip_path.name}")
        build_deterministic_zip(zip_path, sd_items)
        z_size, z_crc, z_sha = file_hashes(zip_path)
        staged_files.append(zip_path)
        seen_names.add(zip_path.name)
        asset_records.append({
            "name": zip_path.name,
            "source_path": f"bundle:{args.tag}/{zip_path.name}",
            "size": z_size,
            "crc32": z_crc,
            "sha256": z_sha,
            "meta": {
                "kind": "zip",
                "entries": [rel for _, rel in sorted(sd_items, key=lambda x: x[1])],
            },
        })

    extra_notes = ""
    if args.notes_file:
        extra_notes = Path(args.notes_file).read_text(encoding="utf-8")

    # Preserve release_url/published_at if re-staging an existing tag
    manifest = load_manifest(manifest_path)
    prev = next((r for r in manifest["releases"] if r.get("tag") == args.tag), {})

    commit_sha = args.commit or _git_head_sha()
    entry: dict[str, Any] = {
        "tag": args.tag,
        "title": args.title,
        "status": args.status,
        "category": args.category,
        "commit": commit_sha,
        "base_nand_tag": args.base_nand_tag or None,
        "summary": args.summary or "",
        "extra_notes": extra_notes,
        "stage_dir": str(stage_dir.relative_to(REPO_ROOT))
        if stage_dir.is_relative_to(REPO_ROOT) else str(stage_dir),
        "staged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release_url": prev.get("release_url"),
        "published_at": prev.get("published_at"),
        "assets": asset_records,
    }

    chk_path = write_checksums_file(
        stage_dir, staged_files, f"{args.tag} ({args.status}) - {args.title}"
    )
    notes_path = stage_dir / "RELEASE_NOTES.md"
    notes_path.write_text(render_release_notes_md(entry), encoding="utf-8")

    upsert_release_entry(manifest, entry)
    save_manifest(manifest, manifest_path)
    generate_ledger_md(manifest, ledger_path)

    print(f"[stage] tag={args.tag} status={args.status} assets={len(staged_files)} + CHECKSUMS.txt")
    print(f"[stage] dir={stage_dir}")
    print(f"[stage] checksums={chk_path}")
    return 0


def cmd_register_unverified(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    ledger_path = Path(args.ledger)
    stock = Path(args.stock)
    if not stock.is_absolute():
        stock = REPO_ROOT / stock

    asset_records: list[dict[str, Any]] = []
    for raw_p in args.asset:
        src = Path(raw_p)
        if not src.is_absolute():
            src = REPO_ROOT / src
        meta = inspect_file(
            src,
            stock_path=stock,
            run_boot_guard=False,
            real_hardware=False,
            allow_secret_sddat=args.allow_secret_sddat,
        )
        try:
            rel_src = str(src.resolve().relative_to(REPO_ROOT.resolve()))
        except ValueError:
            rel_src = str(src)
        asset_records.append({
            "name": src.name,
            "source_path": rel_src,
            "size": meta["size"],
            "crc32": meta["crc32"],
            "sha256": meta["sha256"],
            "meta": meta,
        })

    manifest = load_manifest(manifest_path)
    entry = {
        "tag": args.tag,
        "title": args.title,
        "status": "unverified",
        "category": args.category,
        "commit": args.commit or _git_head_sha(),
        "base_nand_tag": None,
        "summary": args.reason,
        "unverified_reason": args.reason,
        "stage_dir": None,
        "staged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release_url": None,
        "published_at": None,
        "assets": asset_records,
    }
    upsert_release_entry(manifest, entry)
    save_manifest(manifest, manifest_path)
    generate_ledger_md(manifest, ledger_path)
    print(f"[register-unverified] tag={args.tag} assets={len(asset_records)} -> {manifest_path}")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    ledger_path = Path(args.ledger)
    manifest = load_manifest(manifest_path)

    entry = next((r for r in manifest["releases"] if r.get("tag") == args.tag), None)
    if entry is None:
        raise ReleaseError(f"manifest 中未找到 tag `{args.tag}`，请先运行 stage。")

    eff_draft, eff_prerelease = resolve_publish_flags(
        entry["status"],
        draft=args.draft,
        force_prerelease=args.force_prerelease,
    )

    stage_dir_raw = entry.get("stage_dir")
    if not stage_dir_raw:
        raise ReleaseError(f"`{args.tag}` 没有归档目录（unverified 登记项不可直接上传）。")
    stage_dir = Path(stage_dir_raw)
    if not stage_dir.is_absolute():
        stage_dir = REPO_ROOT / stage_dir
    if not stage_dir.is_dir():
        raise ReleaseError(f"归档目录不存在：{stage_dir}")

    upload_files: list[Path] = []
    for p in sorted(stage_dir.iterdir()):
        if not p.is_file() or p.name in ("RELEASE_NOTES.md", ".DS_Store"):
            continue
        check_not_secret_sddat(p, allow_secret=False)
        upload_files.append(p)
    if not upload_files:
        raise ReleaseError(f"归档目录为空：{stage_dir}")

    target_commit = args.target_commitish or entry.get("commit") or _git_head_sha()
    notes_file = stage_dir / "RELEASE_NOTES.md"
    body = (
        notes_file.read_text(encoding="utf-8")
        if notes_file.is_file()
        else render_release_notes_md(entry)
    )

    remote_url = get_remote_url(args.remote)
    host, port, owner, repo = parse_remote_url(remote_url)

    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "remote": f"{host}:{port}/{owner}/{repo}",
                    "tag": args.tag,
                    "target_commitish": target_commit,
                    "draft": eff_draft,
                    "prerelease": eff_prerelease,
                    "files": [p.name for p in upload_files],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    token = get_gitea_token(host, port)
    client = GiteaReleaseClient(host, port, owner, repo, token)

    rel = client.upsert_release(
        tag=args.tag,
        target_commitish=target_commit,
        name=entry.get("title") or args.tag,
        body=body,
        draft=eff_draft,
        prerelease=eff_prerelease,
    )
    rel_id = rel["id"]
    existing_assets = {a["name"]: a for a in (rel.get("assets") or [])}

    for p in upload_files:
        fsize = p.stat().st_size
        cur = existing_assets.get(p.name)
        if cur is not None:
            if cur.get("size") == fsize and not args.replace_assets:
                print(f"[publish] skip unchanged asset: {p.name} ({fsize} B)")
                continue
            print(f"[publish] replacing existing asset: {p.name} (id={cur['id']})")
            client.delete_asset(rel_id, cur["id"])
        print(f"[publish] uploading {p.name} ({fsize:,} B)...")
        client.upload_asset_streaming(rel_id, p, p.name)
        print(f"[publish] uploaded OK: {p.name}")

    html_url = rel.get("html_url") or (
        f"{client.base_url}/{owner}/{repo}/releases/tag/{urllib.parse.quote(args.tag, safe='')}"
    )
    entry["release_url"] = html_url
    entry["published_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry["published_prerelease"] = eff_prerelease
    entry["published_draft"] = eff_draft
    save_manifest(manifest, manifest_path)
    generate_ledger_md(manifest, ledger_path)
    print(f"[publish] done -> {html_url} (draft={eff_draft}, prerelease={eff_prerelease})")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    print("=== Local Manifest ===")
    for r in manifest.get("releases", []):
        url = r.get("release_url") or "-"
        print(
            f"  {r['tag']:<32} status={r['status']:<14} cat={r['category']:<10} "
            f"assets={len(r.get('assets', []))}  url={url}"
        )

    if args.remote:
        remote_url = get_remote_url(args.remote_name)
        host, port, owner, repo = parse_remote_url(remote_url)
        token = get_gitea_token(host, port)
        client = GiteaReleaseClient(host, port, owner, repo, token)
        remote_rels = client.list_releases()
        print(f"=== Remote Gitea Releases ({host}:{port}/{owner}/{repo}) ===")
        for rel in remote_rels:
            assets_desc = ", ".join(
                f"{a['name']}({a['size']}B)" for a in (rel.get("assets") or [])
            )
            print(
                f"  {rel.get('tag_name'):<32} draft={rel.get('draft')} "
                f"pre={rel.get('prerelease')} target={rel.get('target_commitish')} "
                f"assets=[{assets_desc}]"
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="LUMIX S5M2 固件与插件归档、校验与 Git Release 发布工具"
    )
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST_PATH), help="manifest.json 路径")
    ap.add_argument("--ledger", default=str(DEFAULT_LEDGER_PATH), help="RELEASES.md 路径")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="检查 .BIN / .LMD 校验与防砖桩元数据")
    p_ins.add_argument("files", nargs="+", help="待检查文件列表")
    p_ins.add_argument("--stock", default=str(DEFAULT_STOCK_BIN))
    p_ins.add_argument("--no-boot-guard", action="store_true")
    p_ins.add_argument("--allow-emulator-only", action="store_true")
    p_ins.add_argument("--allow-secret-sddat", action="store_true")
    p_ins.add_argument("--program-stock")
    p_ins.add_argument("--program-new")
    p_ins.set_defaults(func=cmd_inspect)

    p_stg = sub.add_parser("stage", help="校验并归档固件/插件到本地 staging 与台账")
    p_stg.add_argument("--tag", required=True)
    p_stg.add_argument("--title", required=True)
    p_stg.add_argument("--status", required=True, choices=VALID_STATUSES)
    p_stg.add_argument("--category", required=True, choices=VALID_CATEGORIES)
    p_stg.add_argument("--commit", default="")
    p_stg.add_argument("--summary", default="")
    p_stg.add_argument("--notes-file")
    p_stg.add_argument("--base-nand-tag", default="")
    p_stg.add_argument("--stock", default=str(DEFAULT_STOCK_BIN))
    p_stg.add_argument("--work-dir", default=str(DEFAULT_WORK_RELEASES_DIR))
    p_stg.add_argument("--asset", action="append", default=[], metavar="SRC[:DEST_NAME]")
    p_stg.add_argument("--sd-bundle", help="打包一个 SD 卡 /LUMIX 目录树 zip 附件")
    p_stg.add_argument("--sd-file", action="append", default=[], metavar="SRC:REL_PATH_IN_ZIP")
    p_stg.add_argument("--no-boot-guard", action="store_true")
    p_stg.add_argument("--allow-emulator-only", action="store_true")
    p_stg.add_argument("--allow-secret-sddat", action="store_true")
    p_stg.add_argument("--program-stock")
    p_stg.add_argument("--program-new")
    p_stg.set_defaults(func=cmd_stage)

    p_unv = sub.add_parser("register-unverified", help="仅在台账登记未验证的本地构建（不可推送）")
    p_unv.add_argument("--tag", required=True)
    p_unv.add_argument("--title", required=True)
    p_unv.add_argument("--category", required=True, choices=VALID_CATEGORIES)
    p_unv.add_argument("--reason", required=True)
    p_unv.add_argument("--commit", default="")
    p_unv.add_argument("--stock", default=str(DEFAULT_STOCK_BIN))
    p_unv.add_argument("--asset", action="append", required=True, metavar="SRC")
    p_unv.add_argument("--allow-secret-sddat", action="store_true")
    p_unv.set_defaults(func=cmd_register_unverified)

    p_pub = sub.add_parser("publish", help="推送已归档版本到 Gitea Release（强制验证门控）")
    p_pub.add_argument("--tag", required=True)
    p_pub.add_argument("--remote", default="origin")
    p_pub.add_argument("--target-commitish", default="")
    p_pub.add_argument("--draft", action="store_true")
    p_pub.add_argument("--force-prerelease", action="store_true")
    p_pub.add_argument("--replace-assets", action="store_true")
    p_pub.add_argument("--dry-run", action="store_true")
    p_pub.set_defaults(func=cmd_publish)

    p_ls = sub.add_parser("list", help="列出本地台账与（可选）远端 Gitea Releases")
    p_ls.add_argument("--remote", action="store_true")
    p_ls.add_argument("--remote-name", default="origin")
    p_ls.set_defaults(func=cmd_list)

    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except ReleaseError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
