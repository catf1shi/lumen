#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for tools/packaging/release_manager.py."""
from __future__ import annotations

import io
import json
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.packaging import release_manager as rm  # noqa: E402


def make_synthetic_lmod(name: str = "TESTMOD", abi_ver: int = 2, flags: int = 0x5) -> bytes:
    code = b"\x00\x00\x80\xd2\xc0\x03\x5f\xd6"  # mov x0, #0; ret
    hdr = bytearray(64)
    hdr[0:4] = b"LMOD"
    struct.pack_into("<HH", hdr, 0x04, abi_ver, flags)
    struct.pack_into("<II", hdr, 0x08, 0x0374, 5)
    struct.pack_into("<Q", hdr, 0x10, 0x0)
    struct.pack_into("<IIII", hdr, 0x18, 0, len(code), 16, zlib.crc32(code) & 0xFFFFFFFF)
    raw_name = name.encode("ascii")[:15]
    hdr[0x28:0x28 + len(raw_name)] = raw_name
    return bytes(hdr) + code


class _FakeResponse:
    def __init__(self, status: int, body_obj):
        self.status = status
        self._raw = (
            body_obj.encode("utf-8")
            if isinstance(body_obj, str)
            else json.dumps(body_obj).encode("utf-8")
        )

    def read(self) -> bytes:
        return self._raw


class _FakeHTTPSConnection:
    """In-memory fake HTTPSConnection capturing HTTP requests for GiteaReleaseClient."""

    def __init__(self, routes):
        self.routes = routes
        self.requests: list[dict] = []
        self._current: dict | None = None

    def putrequest(self, method: str, path: str):
        self._current = {"method": method, "path": path, "headers": {}, "body": bytearray()}

    def putheader(self, k: str, v: str):
        assert self._current is not None
        self._current["headers"][k] = v

    def endheaders(self):
        pass

    def send(self, data: bytes):
        assert self._current is not None
        self._current["body"].extend(data)

    def request(self, method: str, path: str, body=None, headers=None):
        self._current = {
            "method": method,
            "path": path,
            "headers": dict(headers or {}),
            "body": bytearray(body or b""),
        }

    def getresponse(self):
        assert self._current is not None
        req = self._current
        self.requests.append(req)
        self._current = None
        return self.routes(req)

    def close(self):
        pass


class ReleaseManagerTests(unittest.TestCase):
    def test_parse_remote_url(self):
        self.assertEqual(
            rm.parse_remote_url("https://git.example.com:8443/org/lumix-firmware-research.git"),
            ("git.example.com", 8443, "org", "lumix-firmware-research"),
        )
        self.assertEqual(
            rm.parse_remote_url("https://git.example.com/org/repo"),
            ("git.example.com", 443, "org", "repo"),
        )
        with self.assertRaises(rm.ReleaseError):
            rm.parse_remote_url("git@github.com:org/repo.git")

    def test_secret_sddat_guard(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "SD.DAT"
            p.write_bytes(b"\x00" * 129024)
            with self.assertRaises(rm.ReleaseError):
                rm.check_not_secret_sddat(p, allow_secret=False)
            # Explicit override allowed
            rm.check_not_secret_sddat(p, allow_secret=True)

            p2 = Path(td) / "SD_RECOVERY.dat"
            p2.write_bytes(b"\x00" * 129024)
            with self.assertRaises(rm.ReleaseError):
                rm.check_not_secret_sddat(p2, allow_secret=False)

    def test_inspect_lmod(self):
        real_lmd = REPO_ROOT / "work" / "releases" / "v3.80-plugins-p13-r3" / "LUMEN.LMD"
        if real_lmd.is_file():
            info = rm.inspect_lmod(real_lmd)
            self.assertEqual(info["kind"], "lmod")
            self.assertGreater(info["size"], 64)
            self.assertEqual(info["target_fw"], "0x0374")
        with tempfile.TemporaryDirectory() as td:
            syn = Path(td) / "SYN.LMD"
            syn.write_bytes(make_synthetic_lmod("SYNMOD", abi_ver=2, flags=0x0D))
            info = rm.inspect_lmod(syn)
            self.assertEqual(info["mod_name"], "SYNMOD")
            self.assertEqual(info["abi_ver"], 2)
            self.assertEqual(info["flags"], "0x0d")
            self.assertEqual(info["load_va"], "0x0")

    def test_inspect_upd_bin_if_stock_available(self):
        stock = REPO_ROOT / "firmware" / "S5m2_V37.bin"
        if not stock.is_file():
            self.skipTest("firmware/S5m2_V37.bin not present locally")
        info = rm.inspect_upd_bin(stock, stock_path=stock, run_boot_guard=False)
        self.assertEqual(info["kind"], "upd")
        self.assertEqual(info["fw_version"], "0x0374")
        self.assertEqual(info["loader1_h1"], rm.boot_guard.STOCK_LOADER1_H1_V37)
        self.assertIn("stock-v37", info["loader1_stub"])
        self.assertEqual(info["changed_partitions"], [])

    def test_stage_and_deterministic_zip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mod_a = root / "CINEA2.LMD"
            mod_b = root / "LITE60.LMD"
            lst = root / "LIST.TXT"
            mod_a.write_bytes(make_synthetic_lmod("CINEA2", abi_ver=1, flags=0x03))
            mod_b.write_bytes(make_synthetic_lmod("LITE60", abi_ver=2, flags=0x05))
            lst.write_text("CINEA2.LMD\nLITE60.LMD\n", encoding="utf-8")

            manifest = root / "manifest.json"
            ledger = root / "RELEASES.md"
            work_dir = root / "work_releases"

            rc = rm.main([
                "--manifest", str(manifest),
                "--ledger", str(ledger),
                "stage",
                "--tag", "v3.80-test-rc1",
                "--title", "Test Release",
                "--status", "qemu_verified",
                "--category", "plugins",
                "--commit", "deadbeef",
                "--summary", "Unit test summary",
                "--work-dir", str(work_dir),
                "--asset", str(mod_a),
                "--asset", str(mod_b),
                "--asset", str(lst),
                "--sd-bundle", "LUMIX-test.zip",
                "--sd-file", f"{mod_a}:LUMIX/MODS/CINEA2.LMD",
                "--sd-file", f"{mod_b}:LUMIX/MODS/LITE60.LMD",
                "--sd-file", f"{lst}:LUMIX/MODS/LIST.TXT",
            ])
            self.assertEqual(rc, 0)
            stage_dir = work_dir / "v3.80-test-rc1"
            self.assertTrue((stage_dir / "CHECKSUMS.txt").is_file())
            self.assertTrue((stage_dir / "RELEASE_NOTES.md").is_file())
            zip_path = stage_dir / "LUMIX-test.zip"
            self.assertTrue(zip_path.is_file())
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                self.assertEqual(
                    names,
                    ["LUMIX/MODS/CINEA2.LMD", "LUMIX/MODS/LIST.TXT", "LUMIX/MODS/LITE60.LMD"],
                )
                for zi in zf.infolist():
                    self.assertEqual(zi.date_time, rm.FIXED_ZIP_TIME)
            self.assertIn("v3.80-test-rc1", ledger.read_text(encoding="utf-8"))
            data = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(data["releases"][0]["tag"], "v3.80-test-rc1")

    def test_verification_gate_flags(self):
        with self.assertRaises(rm.ReleaseError):
            rm.resolve_publish_flags("unverified", draft=False)
        self.assertEqual(rm.resolve_publish_flags("unverified", draft=True), (True, True))
        self.assertEqual(rm.resolve_publish_flags("qemu_verified", draft=False), (False, True))
        self.assertEqual(rm.resolve_publish_flags("hw_verified", draft=False), (False, False))
        self.assertEqual(
            rm.resolve_publish_flags("hw_verified", draft=False, force_prerelease=True),
            (False, True),
        )

    def test_mocked_gitea_publish_and_idempotency(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mod_a = root / "LUMEN.LMD"
            mod_a.write_bytes(make_synthetic_lmod("LUMEN", abi_ver=1, flags=0x03))
            manifest = root / "manifest.json"
            ledger = root / "RELEASES.md"
            work_dir = root / "work_releases"

            rm.main([
                "--manifest", str(manifest),
                "--ledger", str(ledger),
                "stage",
                "--tag", "v3.80-mock-r1",
                "--title", "Mock Release",
                "--status", "hw_verified",
                "--category", "plugins",
                "--commit", "1b779eb",
                "--work-dir", str(work_dir),
                "--asset", str(mod_a),
            ])

            created_release = {
                "id": 42,
                "tag_name": "v3.80-mock-r1",
                "html_url": "https://git.example.com:8443/org/lumix-firmware-research/releases/tag/v3.80-mock-r1",
                "assets": [],
            }
            uploaded_sizes = {
                "LUMEN.LMD": mod_a.stat().st_size,
                "CHECKSUMS.txt": (work_dir / "v3.80-mock-r1" / "CHECKSUMS.txt").stat().st_size,
            }
            fake_conns: list[_FakeHTTPSConnection] = []
            state = {"created": False, "uploaded": []}

            def router(req):
                m, p = req["method"], req["path"]
                if m == "GET" and p.endswith("/releases/tags/v3.80-mock-r1"):
                    if not state["created"]:
                        return _FakeResponse(404, {"message": "Not Found"})
                    return _FakeResponse(200, {
                        **created_release,
                        "assets": [
                            {"id": 100 + i, "name": n, "size": uploaded_sizes[n]}
                            for i, n in enumerate(state["uploaded"])
                        ],
                    })
                if m == "POST" and p.endswith("/releases"):
                    body = json.loads(req["body"].decode("utf-8"))
                    self.assertFalse(body["draft"])
                    self.assertFalse(body["prerelease"])
                    self.assertEqual(body["target_commitish"], "1b779eb")
                    state["created"] = True
                    return _FakeResponse(201, created_release)
                if m == "PATCH" and p.endswith("/releases/42"):
                    return _FakeResponse(200, {
                        **created_release,
                        "assets": [
                            {"id": 100 + i, "name": n, "size": uploaded_sizes[n]}
                            for i, n in enumerate(state["uploaded"])
                        ],
                    })
                if m == "POST" and "/releases/42/assets?name=" in p:
                    name = p.split("name=", 1)[1]
                    cl = int(req["headers"]["Content-Length"])
                    self.assertEqual(cl, len(req["body"]))
                    self.assertIn(b'name="attachment"', bytes(req["body"]))
                    state["uploaded"].append(name)
                    return _FakeResponse(201, {"id": 999, "name": name, "size": uploaded_sizes[name]})
                raise AssertionError(f"Unexpected request: {m} {p}")

            def fake_connect(self, timeout=600):
                c = _FakeHTTPSConnection(router)
                fake_conns.append(c)
                return c

            with (
                mock.patch.object(rm, "get_remote_url", return_value="https://git.example.com:8443/org/lumix-firmware-research.git"),
                mock.patch.object(rm, "get_gitea_token", return_value="dummy-token"),
                mock.patch.object(rm.GiteaReleaseClient, "_connect", fake_connect),
            ):
                rc = rm.main([
                    "--manifest", str(manifest),
                    "--ledger", str(ledger),
                    "publish",
                    "--tag", "v3.80-mock-r1",
                ])
                self.assertEqual(rc, 0)
                self.assertEqual(sorted(state["uploaded"]), ["CHECKSUMS.txt", "LUMEN.LMD"])

                # Second publish must skip unchanged assets cleanly
                before_uploads = len(state["uploaded"])
                rc2 = rm.main([
                    "--manifest", str(manifest),
                    "--ledger", str(ledger),
                    "publish",
                    "--tag", "v3.80-mock-r1",
                ])
                self.assertEqual(rc2, 0)
                self.assertEqual(len(state["uploaded"]), before_uploads)


if __name__ == "__main__":
    unittest.main()
