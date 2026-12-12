#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QA & compliance tests for docs/visual/S5M2_V37_全工作流图谱.html and tools/re/build_s5m2_atlas.py."""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ATLAS_HTML = ROOT / "docs" / "visual" / "S5M2_V37_全工作流图谱.html"
UPD_PATH = ROOT / "firmware" / "S5m2_V37.bin"
KEY_PATH = ROOT / "research" / "keys" / "KEY_DC-S5M2.txt"


def load_atlas() -> tuple[str, dict, str]:
    html = ATLAS_HTML.read_text("utf-8")
    marker = "window.__ATLAS__="
    i = html.find(marker)
    e = html.find("</script>", i)
    assert i > 0 and e > i, "Missing window.__ATLAS__ payload"
    data = json.loads(html[i + len(marker):e].rstrip(";"))
    return html, data, html[e:]


class TestS5M2Atlas(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html, cls.data, cls.tail = load_atlas()
        cls.rows_by_rid = {r["rid"]: r for r in cls.data["rows"]}

    def test_schema_and_counts(self) -> None:
        d = self.data
        self.assertEqual(d["model"], "MC8223")
        self.assertEqual(d["version"], "0x0374")
        self.assertEqual(len(d["workflows"]), 18)
        self.assertEqual(
            d["laneOrder"],
            ["HOST", "HW", "BOOTROM", "EL3", "RTOS", "LINUX", "USER", "STORAGE"],
        )
        rows = d["rows"]
        self.assertGreater(len(rows), 5000)
        self.assertEqual(len(self.rows_by_rid), len(rows), "Duplicate rid detected")

        req_keys = {
            "rid", "workflow", "stage", "lane", "layer", "component",
            "file_offset", "va", "pa", "register", "bits", "value",
            "meaning", "evidence", "confidence", "tags", "source",
        }
        for r in rows:
            self.assertTrue(req_keys.issubset(r.keys()), f"Missing keys in {r.get('rid')}")
            self.assertIn(r["workflow"], d["workflows"])
            self.assertIn(r["lane"], d["laneOrder"])
            self.assertIn(r["confidence"], ("◆", "◇", "○"))
            self.assertIn(r["source"], ("s5m2", "sc2006b_hw"))
            self.assertTrue(r["meaning"].strip(), f"Empty meaning in {r['rid']}")
            self.assertTrue(r["evidence"].strip(), f"Empty evidence in {r['rid']}")

        # Verify ≥ 50% ◆ direct evidence
        direct = sum(1 for r in rows if r["confidence"] == "◆")
        self.assertGreaterEqual(direct / len(rows), 0.5)

    def test_graphs_integrity(self) -> None:
        graphs = self.data["graphs"]
        self.assertEqual(set(graphs.keys()), set(self.data["workflows"].keys()))
        for wf, g in graphs.items():
            nodes = g["nodes"]
            self.assertGreaterEqual(len(nodes), 6, f"{wf} has fewer than 6 nodes")
            node_ids = {n["id"] for n in nodes}
            self.assertEqual(len(node_ids), len(nodes), f"Duplicate node id in {wf}")
            for n in nodes:
                self.assertIn(n["lane"], g["lanes"], f"Node {n['id']} lane not in graph lanes")
                self.assertGreater(len(n["rows"]), 0, f"Node {n['id']} has empty rows")
                for rid in n["rows"]:
                    self.assertIn(rid, self.rows_by_rid, f"Missing rid {rid} in {wf}/{n['id']}")
            for e in g["edges"]:
                self.assertIn(e["from"], node_ids, f"Dangling edge from {e['from']}")
                self.assertIn(e["to"], node_ids, f"Dangling edge to {e['to']}")

    def test_s5m2_binary_ground_truth(self) -> None:
        if not UPD_PATH.is_file():
            self.skipTest("firmware/S5m2_V37.bin not present")
        raw = UPD_PATH.read_bytes()
        crc_hdr = struct.unpack_from("<I", raw, 0x40)[0]
        crc_calc = zlib.crc32(raw[0x200:]) & 0xFFFFFFFF
        self.assertEqual(crc_hdr, crc_calc)
        self.assertEqual(crc_hdr, 0xCF3ED44A)
        self.assertIn("0xCF3ED44A", self.html)
        self.assertIn("MC8223", self.html)
        self.assertIn("0x0374", self.html)
        # Ensure all 58 TOC components appear
        for i in range(58):
            name = raw[0x2EC + i * 92:0x2EC + i * 92 + 12].rstrip(b"\x00").decode("ascii", "replace")
            if name:
                self.assertIn(name, self.html)

    def test_zero_s5m2x_software_offset_leaks(self) -> None:
        bad_hw_re = re.compile(
            r"(?:0x[14]_[0-9a-fA-F]+|S5m2XV27|MC8223X|0x0?274|36,?160,?000|"
            r"1,?726,?976|752e308d|965f7129|443-data|file\s+0x|postboot|compress_pr|eep_fix)",
            re.I,
        )
        for r in self.data["rows"]:
            if r["source"] == "sc2006b_hw":
                self.assertEqual(r["file_offset"], "", f"HW row {r['rid']} must not have file_offset")
                blob = " ".join([r["stage"], r["component"], r["va"], r["pa"], r["register"], r["value"], r["meaning"]])
                self.assertIsNone(bad_hw_re.search(blob), f"Leak in HW row {r['rid']}: {blob[:120]}")
            else:
                if "diff-s5m2x" not in r["tags"] and "S5M2X" not in r["meaning"]:
                    blob = " ".join([r["component"], r["value"], r["meaning"], r["evidence"]])
                    self.assertNotIn("S5m2XV27", blob, f"Unexpected S5m2XV27 in {r['rid']}")
                    self.assertNotIn("MC8223X", blob, f"Unexpected MC8223X in {r['rid']}")

    def test_zero_key_sig_iv_leaks(self) -> None:
        if KEY_PATH.is_file():
            for ln in KEY_PATH.read_text("utf-8", errors="ignore").splitlines():
                for m in re.findall(r"[0-9a-fA-F]{24,}", ln):
                    self.assertNotIn(m.lower(), self.html.lower(), "AES key hex leaked in HTML")
        if UPD_PATH.is_file():
            raw = UPD_PATH.read_bytes()
            sig_bytes = raw[0x220:0x260]
            sig_spaced = " ".join(f"{b:02X}" for b in sig_bytes[:16])
            self.assertNotIn(sig_spaced, self.html, "Raw ECDSA signature bytes leaked in hexdump")
            self.assertNotIn(sig_bytes.hex(), self.html.lower(), "Raw ECDSA signature hex leaked")
            for i in range(58):
                iv = raw[0x2EC + i * 92 + 0x3C:0x2EC + i * 92 + 0x4C]
                if any(iv):
                    iv_spaced = " ".join(f"{b:02X}" for b in iv[:8])
                    self.assertNotIn(iv_spaced, self.html, f"Raw TOC#{i} IV leaked in hexdump")
                    self.assertNotIn(iv.hex(), self.html.lower(), f"Raw TOC#{i} IV hex leaked")

    def test_js_syntax_and_smoke_render(self) -> None:
        jsc = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"
        node = shutil.which("node")
        js = self.tail.split("<script>", 1)[1].rsplit("</script>", 1)[0]
        if Path(jsc).is_file():
            # Smoke-test all views (OVERVIEW, TABLE, STRUCT, WF01..WF18) in JavaScriptCore
            atlas_json = json.dumps(self.data, ensure_ascii=False).replace("</", "<\\/")
            harness = (
                "var _mk = function(){ return {innerHTML:'',value:'',classList:{add:function(){},remove:function(){}},focus:function(){},setSelectionRange:function(){}}; };\n"
                "var _els = {nav:_mk(), main:_mk(), detail:_mk()};\n"
                "var document = {\n"
                "  getElementById: function(id){ return _els[id] || (_els[id]=_mk()); },\n"
                "  querySelectorAll: function(){ return []; }\n"
                "};\n"
                "var location = {hash:''};\n"
                "var history = {replaceState:function(){}};\n"
                "var window = {__ATLAS__: " + atlas_json + ", addEventListener:function(){}};\n"
                + js + "\n"
                "initNav();\n"
                "['OVERVIEW','TABLE','STRUCT'].concat(Object.keys(WF)).forEach(function(id){\n"
                "  go(id);\n"
                "  if(!_els.main.innerHTML || _els.main.innerHTML.length < 20) throw new Error('Empty render for '+id);\n"
                "});\n"
                "filt.src='s5m2'; filt.q='CINEA2'; renderTable(_els.main);\n"
                "if(_els.main.innerHTML.indexOf('CINEA2') < 0) throw new Error('Filter search failed');\n"
                "print('JSC_RENDER_OK:' + Object.keys(WF).length);\n"
            )
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                tf.write(harness)
                p = tf.name
            try:
                res = subprocess.run([jsc, p], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"JSC render failed: {res.stdout} {res.stderr}")
                self.assertIn("JSC_RENDER_OK:18", res.stdout)
            finally:
                Path(p).unlink(missing_ok=True)
        elif node:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                tf.write(js)
                p = tf.name
            try:
                res = subprocess.run([node, "--check", p], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"JS syntax error: {res.stderr}")
            finally:
                Path(p).unlink(missing_ok=True)
        else:
            self.skipTest("Neither jsc nor node installed")


if __name__ == "__main__":
    unittest.main()
