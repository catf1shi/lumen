#!/usr/bin/env python3
"""Open-source repository hygiene gate.

Verifies that the Git-indexed repository (including untracked-yet-to-be-staged
code/docs, excluding `.gitignore`d local research assets) contains:
  1. ZERO plaintext firmware keys from local `research/keys/*.txt` (including
     whitespace/hyphen/colon-stripped compact hex forms);
  2. ZERO tracked files under ignored/removed areas (`work/`, `vendor/local/`,
     `third_party/`, `bridge/`, `scratch/`, `mods/flash_fast/`, `firmware/*.bin`,
     `research/keys/*.txt`, `research/artifacts/**/*.bin`, etc.).
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_TRACKED_PREFIXES = (
    "work/",
    "vendor/local/",
    "third_party/",
    "external/",
    "bridge/",
    "scratch/",
    "mods/flash_fast/",
    "analysis/",
    "artifacts/",
    "platform/",
)


def _git_repo_files() -> list[str]:
    out = subprocess.check_output(
        ["git", "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
    ).decode("utf-8")
    return sorted({line for line in out.splitlines() if line})


def _load_local_keys() -> dict[str, str]:
    keys_dir = ROOT / "research" / "keys"
    if not keys_dir.is_dir():
        return {}
    keys: dict[str, str] = {}
    for p in sorted(keys_dir.iterdir()):
        if p.is_file() and p.suffix.lower() == ".txt":
            raw = p.read_text(encoding="utf-8", errors="ignore").strip().lower()
            if re.fullmatch(r"[0-9a-f]{32}", raw):
                keys[p.name] = raw
    return keys


class OpenSourceHygieneTests(unittest.TestCase):
    def test_no_forbidden_tracked_paths(self) -> None:
        tracked = _git_repo_files()
        bad: list[str] = []
        for rel in tracked:
            if any(rel.startswith(pfx) for pfx in FORBIDDEN_TRACKED_PREFIXES):
                bad.append(rel)
            elif rel.startswith("firmware/") and rel != "firmware/README.md":
                bad.append(rel)
            elif rel.startswith("research/keys/") and rel != "research/keys/README.md":
                bad.append(rel)
            elif rel.startswith("research/artifacts/") and rel != "research/artifacts/README.md":
                bad.append(rel)
            elif rel.lower().endswith((".bin", ".upd", ".pbin", ".lxdp", ".lmd", ".key", ".pem", ".dylib", ".so", ".elf")):
                # Only small fixture/probe blobs intentionally kept in tools/probes/stage2c or similar should be checked
                if rel not in (
                    "tools/probes/stager_s5iix.bin",
                    "tools/probes/stage2c/stager_mmio.bin",
                    "tools/probes/stage2c/stager_mmio_only.bin",
                ):
                    bad.append(rel)
        self.assertEqual(bad, [], f"Forbidden tracked files in Git index: {bad[:20]}")

    def test_no_local_keys_in_tracked_files(self) -> None:
        keys = _load_local_keys()
        if not keys:
            self.skipTest("No local 32-hex keys found in research/keys/*.txt")
        tracked = _git_repo_files()
        hits: list[tuple[str, str]] = []
        for rel in tracked:
            fp = ROOT / rel
            if not fp.is_file() or fp.stat().st_size > 4_000_000:
                continue
            if fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bin", ".o", ".so", ".dylib"):
                continue
            txt = fp.read_text(encoding="utf-8", errors="ignore").lower()
            compact = re.sub(r"[\s_\-:]+", "", txt)
            for kname, kval in keys.items():
                if kval in compact:
                    hits.append((rel, kname))
        self.assertEqual(hits, [], f"Plaintext firmware key leaked in tracked files: {hits}")


if __name__ == "__main__":
    unittest.main()
