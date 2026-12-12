"""V3.7 firmware contracts, binary audit and host execution of the actual plugin."""
from pathlib import Path
import ast
import hashlib
import json
import platform
import re
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
CORE = ROOT / "mods/sd_loader"
SOURCE = HERE / "flash_fast_plugin.c"
IMAGE = ROOT / "work/dec_v37_full/06_compress_pr_raw.bin"
BASE = 0x11CA36000
sys.path.insert(0, str(ROOT))
from tools.packaging.build_lmod import HEADER, ModuleHeader
from mods.plugins.flash_fast.build_plugin import build_flash_fast


# Install order from the Round 5 and Line 2 firmware contracts.
TIMING_AND_DISPLAY_SITES = (
    0x11D344C34, 0x11D33E8EC, 0x11D3B9308, 0x11D3B9374, 0x11D1FCE44, 0x11D1FCE6C,
    0x11D2613F4, 0x11D261410, 0x11D261710, 0x11D255C5C,
    0x11D255DB4, 0x11D26D8BC, 0x11D35A88C, 0x11CF10008, 0x11D26C25C, 0x11D26C260,
    0x11D255DC8, 0x11D255CB8, 0x11D255CD8, 0x11D2578C0, 0x11D257500, 0x11D2D4BD4,
)


class FirmwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = IMAGE.read_bytes()
        sys.path.insert(0, str(ROOT / "work/capstone"))
        from capstone import CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN, Cs

        cls.decoder = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
        cls.decoder.detail = True

    def word(self, va):
        return struct.unpack_from("<I", self.image, va - BASE)[0]

    def test_all_fingerprints_and_image(self):
        self.assertEqual(hashlib.sha256(self.image).hexdigest(),
                         "ab9e862d6f1010f7d9b77c94a2aee02a0f0445816ac7a7afb9f9eb57ef203ceb")
        pairs = re.findall(r"FP\(\s*(0x\w+),\s*(0x\w+)\)", SOURCE.read_text())
        self.assertEqual(len(pairs), 142)
        self.assertEqual(tuple(int(a, 16) for a, _ in pairs[:22]), TIMING_AND_DISPLAY_SITES)
        for va, word in pairs:
            self.assertEqual(self.word(int(va, 16)), int(word, 16), va)

    def test_display_globals(self):
        pointers = {
            0x11CF92CA8: 0x115E47C18, 0x11CF8EBA8: 0x115E47C18,
            0x11CB2F328: 0x1150C85D0, 0x11CB2D8D8: 0x1150C85D0,
            0x11D3607F0: 0x1172B9820, 0x11D255A28: 0x1172B9820,
            0x11D2606A8: 0x10FA5DF18, 0x11D25FF78: 0x10FA5DF18,
            0x11D2576F8: 0x116E5A4A0, 0x11D257728: 0x116E5A4A0, 0x11D2577E8: 0x116E5A4A0,
            0x11CE3DD58: 0x10FA48988, 0x11CE3E9F0: 0x115CF5E60, 0x11CE3E9F8: 0x115CF5E58,
            0x11DA50710: 0x117D02A98, 0x11DA53990: 0x117D02DEC, 0x11CE3E450: 0x11E6C3DB0,
            0x11CF19450: 0x115D299CC, 0x11D3634D8: 0x1172BB2F2,
            0x11D255D70: 0x1172B65E0, 0x11CF1B970: 0x115D299E8,
            0x11D1FD4E0: 0x10FA5A670, 0x11D257918: 0x1172B9820,
            0x11D255D78: 0x10F870000, 0x11D255D80: 0x116E51023, 0x11D255D88: 0x116E51024,
            0x11D26A388: 0x116E5FB11, 0x11D26A390: 0x10F870000, 0x11D26A398: 0x116E5FB10,
            0x11D2573C0: 0x10FA5D7E0, 0x11D257688: 0x10FA5D7E0, 0x11D257AE8: 0x10FA5D7E0,
            0x11D2575B0: 0x116E5A4A0, 0x11D2575B8: 0x116E5A4A8, 0x11D2575C0: 0x116E5A4B0,
            0x11D2575C8: 0x116E5A494, 0x11D2575D0: 0x116E5A458,
            0x11D256C50: 0x11EAB2E90,
            0x11D259590: 0x11EAB3100, 0x11EAB3100: 0x10FA5DA30,
            0x11EAB3108: 0x10FA5DA78, 0x11EAB3188: 0x10FA5D9E8,
        }
        for address, expected in pointers.items():
            with self.subTest(va=hex(address)):
                self.assertEqual(struct.unpack_from("<Q", self.image, address - BASE)[0], expected)
        # The PR's per-key table points into the separately mapped resident RTOS.
        # Verify the transition callback used by the replay for both stocks and high.
        with (ROOT / "s5m2-emulator/artifacts/ram/rtos.bin").open("rb") as resident:
            for key in (0, 1, 17):
                desc = pointers[0x11EAB3100 + 8 * key]
                resident.seek(desc + 0x10 - 0x10F926000)
                self.assertEqual(struct.unpack("<Q", resident.read(8))[0], 0x11D259050, key)

    def test_lcd_rate_contract(self):
        # The diagnostic formatter labels the VFmt +0x18 load as LcdRate.
        self.assertEqual(self.word(0x11CE3E420), 0xb9401a61)
        self.assertTrue(self.image.startswith(b"VFmt (LcdRate:%d)", 0x11E6C3DB0 - BASE))
        # AVIO_ChangeVFmt receives lcdevf in word 0. For LCD (0), TST
        # branches to the rate check, which reports and clears a requested 1.
        self.assertEqual(struct.unpack_from("<6I", self.image, 0x11CE3B1EC - BASE),
                         (0xb9400263, 0x7100087f, 0x54000a60, 0x721e787f, 0xb9401a60, 0x54000a60))
        self.assertEqual(self.word(0x11CE3B34C), 0x7100041f)
        self.assertEqual(self.word(0x11CE3B350), 0x54fff5a1)
        self.assertEqual(self.word(0x11CE3B370), 0xb9001a7f)
        # No synthetic truth table in the native driver. Check the call sites
        # that feed its stock AVIO, context, and key-12 implementations.
        for va, target in ((0x11D255CB8, 0x11CF19440), (0x11D255CD8, 0x11CE3F1A0),
                           (0x11D255DC8, 0x11D2605B0), (0x11CE3F1D4, 0x11CE3DD10),
                           (0x11CE3F1F8, 0x11CE3E190), (0x11CE3E194, 0x11DA53920)):
            self.assertEqual(self.word(va), 0x94000000 | (((target - va) // 4) & 0x3ffffff))
        self.assertEqual(self.word(0x11D255CDC), 0x7100281f)
        self.assertEqual(self.word(0x11D255CE0), 0x54fffd61)

    def test_branch_xrefs(self):
        expected = {
            0x11D3502A0: [0x11D33E8EC],
            0x11D3502D0: [0x11D3B9308, 0x11D3B9374],
            0x11CDF99B0: [0x11D1FCE44,0x11D1FCE6C,0x11D2613E8,0x11D26BFE0],
            0x11D1FCE20: [0x11D1FCED0,0x11D26DADC],
            0x11D255C20: [0x11D255D94,0x11D257580,0x11D257834,0x11D257864],
            0x11D2578C0: [0x11CD331D8,0x11CD34148,0x11CD341C4,0x11CD34210,
                          0x11CD4ABAC,0x11D255C5C,0x11D264A68,0x11D26A2E0],
            0x11D257830: [0x11CF10008, 0x11CF10C64, 0x11D26C254, 0x11D26C260, 0x11D35A884],
            0x11D257860: [0x11D26D66C],
            0x11D26A2D0: [0x11D257590, 0x11D257844, 0x11D257874, 0x11D26A3A4],
            0x11D255D90: [0x11D260C2C],
            0x11D26A3A0: [0x11D260EB8],
            0x11D257500: [0x11D25761C, 0x11D26D748, 0x11D26D794, 0x11D379498],
            0x11CF0FFF0: [0x11CF127A4, 0x11CF127B0, 0x11CF127BC, 0x11CF13DDC,
                          0x11CF13DEC, 0x11CF13DF8, 0x11CF13E00, 0x11CF13E0C,
                          0x11CF13E18, 0x11D257550, 0x11D35C168],
            0x11D2573D0: [0x11D258160, 0x11D258350],
            0x11D257370: [0x11D257658, 0x11D25769C, 0x11D25818C, 0x11D2583B0, 0x11D258D28],
        }
        # Re-scan the full V3.7 display index, including the long setter
        # and descriptor caller lists, without duplicating the table.
        index = (HERE / "LINE2.md").read_text().split("## Direct branch index")[1]
        rows = index.split("### S5M2 V3.7")[1].split("### S1R2 V1.6")[0]
        for row in rows.splitlines():
            addresses = [int(a, 16) for a in re.findall(r"`0x([0-9a-fA-F]+)`", row)]
            if addresses:
                target, *callers = addresses
                if target in expected:
                    self.assertEqual(expected[target], callers)
                expected[target] = callers
        for target in (0x11D26C240, 0x11D26D650, 0x11D256B60, 0x11D2589B0, 0x11D257630):
            self.assertIn(target, expected)
        # Also reject entry into the middle of either straight-line mailbox routine.
        for start, end in ((0x11D3502A0, 0x11D3502B8), (0x11D3502D0, 0x11D350308)):
            for va in range(start + 4, end + 4, 4):
                expected[va] = []
        found = {k: [] for k in expected}
        for offset,(insn,) in enumerate(struct.iter_unpack("<I",self.image)):
            if insn >> 26 in (5,37):
                target = BASE + 4*(offset + ((insn & 0x3ffffff) ^ 0x2000000) - 0x2000000)
                if target in found:
                    found[target].append(BASE + 4*offset)
        self.assertEqual(found, expected)
        for t in list(expected)[:2]:
            self.assertNotIn(struct.pack("<Q",t), self.image)

    def test_no_conditional_branches_into_mailbox_entries(self):
        for start, end in ((0x11D3502A0, 0x11D3502B8), (0x11D3502D0, 0x11D350308)):
            for bits in (14, 19):
                limit = 4 << (bits - 1)
                for va in range(start - limit + 4, end + limit + 4, 4):
                    word = self.word(va)
                    if bits == 14:
                        matches = word & 0x7e000000 == 0x36000000  # TBZ/TBNZ
                    else:
                        matches = (word & 0xff000010 == 0x54000000 or  # B.cond
                                   word & 0x7e000000 == 0x34000000)   # CBZ/CBNZ
                    if matches:
                        imm = (word >> 5) & ((1 << bits) - 1)
                        if imm & (1 << (bits - 1)):
                            imm -= 1 << bits
                        self.assertFalse(start <= va + 4 * imm <= end, hex(va))

    def test_existing_plugin_sites(self):
        targets = TIMING_AND_DISPLAY_SITES
        self.assertEqual(len(targets), 22)
        self.assertEqual(len(set(targets)), len(targets))
        for folder in ("sd_loader", "photo_style_mgr", "plugins/mp4lite_4k60",
                       "plugins/cinelike_a2", "plugins/arri_logc3", "plugins/isp_clean",
                       "plugins/shutter_sound"):
            files = [p for p in (ROOT / "mods" / folder).rglob("*")
                     if p.suffix in {".c", ".h", ".py", ".S", ".s"}]
            self.assertTrue(files, folder)
            for p in files:
                for token in re.findall(r"\b0[xX]([\da-fA-F]+)", p.read_text()):
                    value = int(token, 16)
                    for address in (value, BASE + value):
                        self.assertFalse(any(abs(address - site) < 4 for site in targets), str(p))

    def test_no_diagnostic_dependencies(self):
        source = SOURCE.read_text()
        for token in ("heap_alloc", "heap_free", "file_write", "trace_display",
                      "observe_gap", "cpu_ring", "GAP_A", "GAP_B", "struct ring", "dump_csv"):
            self.assertNotIn(token, source)

    def test_relocatable_build(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work)/"FLSHFST.LMD"
            build_flash_fast(out)
            raw = out.read_bytes()
            header = ModuleHeader(*HEADER.unpack_from(raw))
            header.validate(raw[HEADER.size:])
            self.assertEqual((header.abi_ver,header.flags,header.load_va,header.target_fw),(2,5,0,0x374))
            self.assertGreater(header.reloc_count,0)
            self.assertEqual(len(raw), HEADER.size + header.code_size + 4 * header.reloc_count)
            for site in TIMING_AND_DISPLAY_SITES:
                self.assertIn(struct.pack("<QII", site, self.word(site), 0xffffffff), raw)
            for label in ("Flash Fast", "STOCK", "SAFE", "17 ms", "14 ms", "FastLane",
                          "S1-A Sync", "Burst", "Display Refresh Boost", "取景升频",
                          "LCD -> 120", "LCD+EVF -> 120", "屏升120", "屏+EVF升120",
                          "Burst HUD", "连拍帧率显示", "BURST --.- fps", "连拍 --.- 张/秒"):
                self.assertIn(label.encode("utf-16le"), raw)
            for label in ("Gap A/B", "Blackbox", "Trace", "Dump", ".CSV", "Clear Ring",
                          "Measured Speed", "Flash Status", "EXP ", "10 ms"):
                for encoding in ("ascii", "utf-16le"):
                    self.assertNotIn(label.encode(encoding), raw)
            self.assertLess(header.code_size + header.bss_size, 65536)

    def decode(self, start, end):
        raw = self.image[start - BASE:end - BASE]
        code = {i.address: i for i in self.decoder.disasm(raw, start)}
        self.assertEqual(len(code) * 4, end - start, hex(start))
        return code

    def test_timing_and_display_ip0_boundaries(self):
        # The existing 22 sites are 19 ABI calls, two function entries and
        # one inline CSEL. Check its whole live span through the next BL.
        for va in TIMING_AND_DISPLAY_SITES:
            insn = self.decode(va, va+4)[va]
            if va == 0x11D2D4BD4:
                span = self.decode(0x11D2D4BC0, 0x11D2D4BE4)
                self.assertEqual(insn.mnemonic, "csel")
                self.assertEqual(span[0x11D2D4BE0].mnemonic, "bl")
            else:
                span = {va: insn}
                if insn.mnemonic != "bl":
                    self.assertEqual(insn.mnemonic, "stp")
                    self.assertIn("[sp, #-", insn.op_str)
            for part in span.values():
                read, written = part.regs_access()
                self.assertFalse({"x16", "w16"} & {part.reg_name(r) for r in read + written})


HOST = r"""

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define FLASH_HOST
#include "flash_fast_plugin.c"
#include "s5m2_hook.h"

struct cell {
    u64 address, value;
};
static struct cell ram[512];
static u32 cells, io, errors, hooks, removed, bad_fp, fail_hook, kv, have, flush_fail, keys;
static int transparent_site = -1;
static u64 reported_va;
static u32 reported_stock, reported_live;
static u32 orig_hdl, orig_dec, orig_ready, orig_key, ops[32], nops;
static u32 page_regs, deinit_regs, hud_regs, hud_fail, counter_reads;
static u64 clock_ticks;
static u64 counter(void) {
    counter_reads++;
    return clock_ticks;
}
static void prefix(void) {
    assert(AT(u8, 0x1172B4390ULL) & 4);
    ops[nops++] = 1;
}
static void arm(void) { ops[nops++] = 2; }
static void exposure(void *ctx, u32 mode) {
    assert(!ctx && mode == 2);
    ops[nops++] = 3;
}
static void commit(void) { ops[nops++] = 4; }
static read_fn physical_key, composed_key, stock_low;
static u32 irq_mask[CPUS];
static u32 irq_save(void) {
    u32 token = irq_mask[cpu()];
    irq_mask[cpu()] = 1;
    return token;
}
static void irq_restore(u32 token) {
    assert(irq_mask[cpu()] && token <= 1);
    irq_mask[cpu()] = token;
}
static void *host_function(u64 va) {
    if (va == 0x11CA3698CULL) return irq_save;
    if (va == 0x11CA365DCULL) return irq_restore;
    if (va == 0x11D2578C0ULL) return physical_key;
    if (va == 0x11D257830ULL) return composed_key;
    if (va == 0x11D26A2D0ULL) return stock_low;
    switch (va) {
    case 0x11D34F6D0ULL:
        return prefix;
    case 0x11D34E750ULL:
        return arm;
    case 0x11CD26A90ULL:
        return exposure;
    case 0x11D363050ULL:
        return commit;
    }
    abort();
}
static u32 decoded[12], vfmt[16], alternate_fmt[16], alternate;
static u64 cur;
static u8 settings[0x18850], raw_ctl[0x500], outer_ram[0x30], gate_byte, ctl[0x1000];
static u32 outer_state;
static u16 warm_count = 13;
static u32 qword[22];
static void *host_address(u64 va) {
    if (va == DISPLAY_POLICY) return settings + 0x1884a;
    if (va == CURRENT_DESC) return &cur;
    if (va == AVIO_ALTERNATE) return &alternate;
    if (va >= AVIO_FORMAT && va < AVIO_FORMAT + sizeof(vfmt))
        return (u8 *)vfmt + (va - AVIO_FORMAT);
    if (va == RESET_OUTPUT) return decoded;
    if (va == DISPLAY_ROUTE) return raw_ctl + 0x103;
    if (va == HIGH_BLOCK) return &gate_byte;
    if (va == HIGH_EXCEPTION_CTL) return ctl + 0xcd3;
    if (va == OUTER_STATE) return &outer_state;
    if (va == Q17) return qword + 17;
    if (va == INHIBIT12) return outer_ram + 0x20;
    for (u32 i = 0; i < cells; i++)
        if (ram[i].address == va)
            return &ram[i].value;
    assert(cells < 512);
    ram[cells].address = va;
    return &ram[cells++].value;
}
static u32 orig_class(const u8 *s) {
    assert(s);
    return orig_hdl;
}
static u32 decide(void) { return orig_dec; }
static u32 ready(void) { return orig_ready; }
static u32 key(void) { return orig_key; }
static void stock_mail(void) {
    AT(u8, MAILBOX) = 1;
    AT(u8, NOTIFY) = 1;
}
static void fast(void) { ops[nops++] = 5; }
static void slow(void) { ops[nops++] = 6; }
static void *originals[SITE_COUNT] = {
    [CLASSIFY] = orig_class, [MAIL1] = stock_mail, [MAIL2] = stock_mail, [MAIL3] = stock_mail,
    [STEP1] = decide, [STEP3] = decide, [REL_FAST] = fast, [REL_SLOW] = slow,
    [STATE8] = ready, [LV_INPUT] = raw_key, [RAW_KEY] = key, [P4] = p4_selector,
};
static void *const expected_handlers[] = {
    classify, mail1, mail2, mail3, step1, step3, rel_fast, rel_slow, state8,
    lv_input, queue_edge, queue_refresh, queue_worker, reset_sample, frame_fields,
    frame_key, high_inhibit, high_veto, high_rate, raw_key, reset_mode, p4_selector,
};
_Static_assert(SITE_COUNT == 22 && SITE_COUNT == COUNT(expected_handlers), "functional hooks");
static int fingerprints(u32 comp, const struct s5m2_insn_fp *f, u32 n) {
    assert(comp == S5M2_COMP_06_COMPRESS_PR && f == sites && n == COUNT(sites));
    if (bad_fp)
        return -103;
    for (u32 i = 0; i < n; i++)
        if ((int)i != transparent_site && AT(u32, f[i].va) != f[i].expected_insn)
            return -(int)(100 + i);
    return 0;
}
static int hook(u64 va, void *handler, u32 *handle, void **down) {
    assert(hooks < SITE_COUNT);
    assert(handle == &handles[hooks] && down == (hooks == P4 ? &p4_replay : &next[hooks]));
    assert(va == sites[hooks].va && handler == expected_handlers[hooks]);
    if (fail_hook == hooks + 1)
        return -9;
    *handle = hooks + 1;
    *down = originals[hooks++];
    return 0;
}
static int hook_inline(u64 va, void *handler, u32 *handle, void **down) {
    assert(hooks >= RAW_KEY);
    assert(s5m2_a64_insn_is_relocatable(AT(u32, va)));
    return hook(va, handler, handle, down);
}
static int hook_bl(u64 va, void *handler, u32 *handle, void **down) {
    assert(hooks < RAW_KEY && AT(u32, va) >> 26 == 37);
    return hook(va, handler, handle, down);
}
static int unhook(u32 h) {
    assert(!active && !config && h == hooks - removed);
    removed++;
    return 0;
}
static int reg_deinit(s5m2_deinit_fn f) {
    assert(f == on_deinit);
    deinit_regs++;
    return 0;
}
static int reg_page(const struct s5m2_osd_page_desc *p) {
    page_regs++;
    assert(p->get_count() == 6);
    return 0;
}
static int reg_hud(const struct s5m2_osd_hud_desc *p) {
    assert(p->format_hud == hud);
    hud_regs++;
    return hud_fail ? -3 : 0;
}
static void err(const u16 *title, u64 va, u32 expect, u32 actual, int rc) {
    assert(title && rc);
    reported_va = va;
    reported_stock = expect;
    reported_live = actual;
    errors++;
}
static int get(const char *k, u32 *v) {
    io++;
    assert(!strcmp(k, "config"));
    *v = kv;
    return have ? 0 : -1;
}
static int put(const char *ns, const char *k, u32 v) {
    io++;
    assert(!strcmp(ns, "FLSHFST.LMD") && !strcmp(k, "config"));
    kv = v;
    have = 1;
    return 0;
}
static int flush(void) {
    io++;
    return flush_fail ? -4 : 0;
}
static u32 gpio(void) { return keys; }
static struct s5m2_core_api core = {.magic = S5M2_CORE_API_MAGIC,
                                    .api_ver = 8,
                                    .fw_ver = LMOD_TARGET_FW,
                                    .owner_slot = 4,
                                    .verify_fingerprints = fingerprints,
                                    .hook_inline = hook_inline,
                                    .hook_bl = hook_bl,
                                    .hook_remove = unhook,
                                    .register_deinit = reg_deinit,
                                    .osd_register_page = reg_page,
                                    .osd_register_hud = reg_hud,
                                    .osd_report_error = err,
                                    .kv_get_u32 = get,
                                    .kv_set_u32_ns = put,
                                    .kv_flush = flush,
                                    .get_gpio_keys = gpio};
static void descriptor(u8 cat, u8 sub, u8 b, u8 h) {
    _Alignas(8) u8 s[128] = {0}, ptr[32] = {0};
    s[0x56] = 1;
    s[0x70] = AT(u8, CAT) = cat;
    s[0x71] = AT(u8, SUB) = sub;
    ptr[17] = AT(u8, B17) = b;
    const u8 *p = ptr;
    memcpy(s + 0x68, &p, sizeof(p));
    orig_hdl = h;
    assert(classify(s) == h);
}
static void fresh(void) {
    for (u32 i = 0; i < COUNT(sites); i++)
        AT(u32, sites[i].va) = sites[i].expected_insn;
}
static void init(void) {
    if (!physical_key) physical_key = key;
    fresh();
    assert(mod_main(&core) == 0 && installed == SITE_COUNT);
}
static int same_text(const u16 *a, const u16 *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static void rollback(void) {
    fresh();
    core.osd_register_hud = NULL;
    assert(mod_main(&core) < 0 && !hooks && !io);
    core.osd_register_hud = reg_hud;
    bad_fp = 1;
    assert(mod_main(&core) < 0 && errors == 1 && !hooks && !io);
    bad_fp = 0;
    for (u32 i = 0; i < SITE_COUNT; i++) {
        transparent_site = i;
        AT(u32, sites[i].va) ^= 1;
        assert(mod_main(&core) == S5M2_HOOK_ERR_UNSAFE && !hooks && !installed);
        assert(reported_va == sites[i].va && reported_stock == sites[i].expected_insn);
        assert(reported_live == (reported_stock ^ 1));
        transparent_site = -1;
        fresh();
        fail_hook = i + 1;
        assert(mod_main(&core) == -9 && hooks == i && removed == i);
        assert(!installed && !active && !api && !p4_replay && !io);
        hooks = removed = fail_hook = 0;
    }
    assert(!hud_regs);
    hud_fail = 1;
    assert(mod_main(&core) == -3 && hud_regs == 1);
    assert(hooks == 22 && removed == hooks && !installed && !active && !api && !p4_replay && !io);
    for (u32 i = 0; i < SITE_COUNT; ++i)
        assert(!handles[i] && !next[i]);
}
static void lifecycle(void) {
    init();
    assert(!config && !active_count() && page_regs == 1 && deinit_regs == 1 && hud_regs == 1);
    assert(!action(PRESET, S5M2_OSD_ACT_QUICK) && config == SAFE && kv == SAFE);
    descriptor(1, 3, 0x75, 12);
    assert(p4_operand(9000, 1) == 14000 && p4_operand(16000, 1) == 16000);
    assert(p4_operand(9000, 0) == 17000);
    assert(!action(CURTAIN, 1) && p4_operand(9000, 1) == 17000);
    assert(!action(CURTAIN, 1) && config == SAFE);
    flush_fail = 1;
    assert(action(BOOST, 1) < 0 && kv == SAFE && config == SAFE);
    flush_fail = 0;
    assert(!action(BOOST, 1) && config == 0x8d);
    u32 calls = io;
    assert(!mod_main(&core) && hooks == SITE_COUNT && page_regs == 2 && deinit_regs == 2 && hud_regs == 2);
    on_deinit(2);
    on_deinit(1);
    assert(io == calls && removed == SITE_COUNT && !config && !active);
    assert(action(BOOST, 1) < 0 && io == calls);
    hooks = removed = 0;
    init();
    assert(config == 0x8d && active_count() == 4);
    assert(!action(PRESET, S5M2_OSD_ACT_RESET) && !config && !kv);
}
static void saved_settings(void) {
    const u32 cases[][2] = {
        {0xed, 0xcd}, {0xf6d, 0x14d}, {0xe60, 0x40}, {0xe20, 0}, {0x96, 0x84},
        {0x1000, 0}, {0xffffffff, 0}, {3, 0}, {24, 0}, {BOOST_MASK, 0},
    };
    have = 1;
    for (u32 i = 0; i < COUNT(cases); ++i) {
        hooks = removed = 0;
        kv = cases[i][0];
        u32 calls = io;
        init();
        assert(config == cases[i][1]);
        on_deinit(1);
        assert(io == calls + 1);
    }
}
static void menu(void) {
    core.api_ver = 9;
    init();
    const u16 *names[] = {u"Flash Fast", u"Curtain Floor", u"FastLane", u"S1-A Sync",
                          u"Display Refresh Boost", u"Burst HUD"};
    const u16 *labels[][3] = {{u"STOCK",u"SAFE"}, {u"17 ms",u"14 ms"}, {u"OFF",u"ON"},
                              {u"OFF",u"Burst"}, {u"OFF",u"LCD -> 120",u"LCD+EVF -> 120"}, {u"OFF",u"ON"}};
    const u32 values[][3] = {{0,13}, {0,1}, {0,4}, {0,8}, {0,128,256}, {0,64}};
    struct s5m2_osd_item_view v = {0};
    assert(row_count() == COUNT(names) && get_item(6,&v) < 0 && get_item(0,NULL) < 0);
    assert(action(6,1) < 0 && action(0,0) < 0);
    for (u32 row = 0; row < row_count(); ++row) {
        u32 count = row == BOOST ? 3 : 2;
        for (u32 n = 0; n < count; ++n) {
            v = (struct s5m2_osd_item_view){0};
            assert(!get_item(row,&v) && same_text(v.name_u16,names[row]));
            assert(!v.is_warn && v.is_on == !!n && same_text(v.val_u16,labels[row][n]));
            assert(config == values[row][n] && kv == config);
            if (row == FASTLANE || row == BURST_HUD)
                assert(v.val_kind == S5M2_OSD_VAL_TOGGLE && !v.options);
            else {
                assert(v.val_kind == S5M2_OSD_VAL_PRESET && v.option_count == count);
                assert(v.current_option == n && same_text(v.options[n],labels[row][n]));
            }
            u32 before = io;
            assert(!action(row,S5M2_OSD_ACT_SELECT+n) && io == before);
            assert(action(row,S5M2_OSD_ACT_SELECT+count) < 0 && io == before);
            assert(!action(row,S5M2_OSD_ACT_TOGGLE));
        }
        assert(!config);
    }
    assert(!action(BOOST,S5M2_OSD_ACT_SELECT+2) && config == 256);
    assert(!action(PRESET,S5M2_OSD_ACT_SELECT+1) && config == 269);
    assert(!action(SYNC,S5M2_OSD_ACT_SELECT) && config == 261);
    assert(!get_item(PRESET,&v) && same_text(v.val_u16,u"CUSTOM") && v.current_option == 2);
    assert(!action(PRESET,S5M2_OSD_ACT_SELECT) && config == 256);
    assert(!action(BOOST,S5M2_OSD_ACT_RESET) && !config);
}
static void hud_persistence(void) {
    init();
    flush_fail = 1;
    assert(action(BURST_HUD, S5M2_OSD_ACT_TOGGLE) == -4 && !kv && !config);
    flush_fail = 0;
    assert(!action(BURST_HUD, S5M2_OSD_ACT_TOGGLE) && kv == 0x40 && active_count() == 1);
    assert(same_text(preset(config), u"STOCK"));
    assert(!action(BOOST, S5M2_OSD_ACT_SELECT + 2));
    assert(!action(PRESET, S5M2_OSD_ACT_QUICK) && kv == 0x14d && active_count() == 5);
    assert(same_text(preset(config), u"SAFE"));
    u32 calls = io;
    assert(hooks == SITE_COUNT && !removed);
    on_deinit(S5M2_DEINIT_PRE_FLUSH);
    assert(io == calls && removed == SITE_COUNT && !config);
    hooks = removed = 0;
    init();
    assert(config == 0x14d && hud_regs == 2);
    assert(!action(PRESET, S5M2_OSD_ACT_QUICK) && kv == 0x140);
    assert(!action(PRESET, S5M2_OSD_ACT_RESET_PAGE) && kv == HUD_ON && config == HUD_ON);
    assert(!action(BURST_HUD, S5M2_OSD_ACT_RESET) && !kv && !config);
}
static void speed_meter(void) {
    u16 buf[64];
    u32 dot = 0, color = 0;
    init();
    assert(!hud(buf, 64, &dot, &color));
    assert(p4_operand(9000, 1) == 17000 && !counter_reads);
    assert(!action(BURST_HUD, S5M2_OSD_ACT_TOGGLE));
    u32 calls = io;
    clock_ticks = 24000000;
    assert(p4_operand(9000, 1) == 17000);
    assert(hud(buf, 64, &dot, &color) > 0 && same_text(buf, u"BURST --.- fps"));
    assert(dot == 0xedededfeu && color == 0xf6f6f6ffu);
    clock_ticks += 160000 * 24;
    assert(p4_operand(9000, 0) == 17000);
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"6.3 fps | 160ms"));
    clock_ticks += 150000 * 24;
    p4_operand(9000, 1);
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"6.5 fps | 150ms"));
    AT(u32, 0x1211786F0ULL) = 2;
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"6.5 张/秒 | 150ms"));
    assert(hud(buf, 4, NULL, NULL) == 3 && same_text(buf, u"6.5"));
    assert(!hud(buf, 0, NULL, NULL) && !hud(buf, 1, NULL, NULL) && !buf[0]);
    clock_ticks += 1200000 * 24 + 1;
    p4_operand(9000, 1);
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"连拍 --.- 张/秒"));
    clock_ticks += 137360 * 24;
    p4_operand(9000, 1);
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"7.3 张/秒 | 137ms"));
    assert(counter_reads == 5 && io == calls);
    assert(!action(BURST_HUD, S5M2_OSD_ACT_TOGGLE) && !hud(buf, 64, NULL, NULL));
    assert(!action(BURST_HUD, S5M2_OSD_ACT_TOGGLE));
    assert(hud(buf, 64, NULL, NULL) > 0 && same_text(buf, u"连拍 --.- 张/秒"));
    clock_ticks += 150000 * 24;
    p4_operand(9000, 1);
    assert(!hud_intervals);
    on_deinit(S5M2_DEINIT_PRE_FLUSH);
    assert(!last_shot && !hud_intervals && !hud(buf, 64, NULL, NULL));
}
static void classification(void) {
    init();
    descriptor(0x7f, 0, 0, 10);
    assert(eligible(current_identity()));
    descriptor(1, 5, 0, 12);
    assert(eligible(current_identity()));
    AT(u8, B17) = 8;
    assert(!eligible(current_identity()));
    descriptor(1, 3, 8, 14);
    assert(!eligible(current_identity()));
    descriptor(1, 0, 0, 11);
    assert(!eligible(current_identity()));
    descriptor(1, 6, 0, 13);
    assert(!eligible(current_identity()));
    descriptor(0x80, 3, 0, 10);
    assert(!eligible(current_identity()));
    _Alignas(8) u8 s[128] = {0};
    s[0x71] = 3;
    orig_hdl = 1;
    classify(s);
    assert(!eligible(current_identity()));
    s[0x56] = 1;
    s[0x70] = 1;
    orig_hdl = 12;
    classify(s);
    assert(!eligible(current_identity()));
}
static void sync_tests(void) {
    init();
    config = SAFE;
    keys = LMOD_KEY_FULL_SHUTTER;
    descriptor(1, 3, 0, 12);
    AT(u32, SYNC_DONE) = 2u;
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 1 && AT(u8, NOTIFY) == 1);
    for (u32 i = MAIL1; i <= MAIL3; i++) {
        AT(u8, MAILBOX) = 2;
        AT(u8, NOTIFY) = 0;
        continuation = current_identity();
        mailbox(i);
        assert(AT(u8, MAILBOX) == 2 && AT(u8, NOTIFY) == 1);
    }
    assert(nops == 0);
    AT(u32, SYNC_DONE) = 1u;
    AT(u8, MAILBOX) = 2;
    continuation = current_identity();
    mail2();
    assert(AT(u8, MAILBOX) == 1 && nops == 1);
    AT(u32, SYNC_DONE) = 2u;
    continuation = 0;
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 1);
    config = SYNC_BURST;
    continuation = current_identity();
    keys = LMOD_KEY_HALF_SHUTTER;
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 1);
    keys = LMOD_KEY_FULL_SHUTTER;
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 2);
    AT(u8, MAILBOX) = 3;
    mail1();
    assert(AT(u8, MAILBOX) == 1);
    descriptor(1, 5, 0, 12);
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 1);
    descriptor(1, 0, 0, 11);
    descriptor(1, 5, 0, 12);
    AT(u8, MAILBOX) = 2;
    mail1();
    assert(AT(u8, MAILBOX) == 1);
    for (u32 mode = 2; mode <= 3; mode++) {
        AT(u32, PLAY) = mode;
        AT(u8, MAILBOX) = 2;
        AT(u8, NOTIFY) = 0;
        mail3();
        assert(AT(u8, MAILBOX) == 1 && AT(u8, NOTIFY) == 1);
    }
    assert(nops == 3);
    AT(u32, PLAY) = 0;
    AT(u32, SYNC_DONE) = 0;
    descriptor(0x7f, 0, 0, 10);
    AT(u8, MAILBOX) = 2;
    mail2();
    assert(AT(u8, MAILBOX) == 1 && nops == 4);
    AT(u8, MAILBOX) = 2;
    continuation = current_identity();
    mail2();
    assert(AT(u8, MAILBOX) == 2 && nops == 4);
}
static void burst_switches(void) {
    init();
    descriptor(1, 3, 0x75, 12);
    keys = LMOD_KEY_FULL_SHUTTER;
    orig_dec = AT(u8, DEC) = 1;
    AT(u32, SYNC_DONE) = 2;
    AT(u32, OUTER_STATE) = 8;
    for (u32 mask = 0; mask < 8; ++mask) {
        assert(!action(PRESET, S5M2_OSD_ACT_RESET));
        if (mask & 1) assert(!action(CURTAIN, S5M2_OSD_ACT_TOGGLE));
        if (mask & 2) assert(!action(FASTLANE, S5M2_OSD_ACT_TOGGLE));
        if (mask & 4) assert(!action(SYNC, S5M2_OSD_ACT_TOGGLE));
        assert(!handshake && !continuation);
        u32 calls = io;
        nops = 0;
        AT(u8, MAILBOX) = 2;
        mail1();
        assert(AT(u8, MAILBOX) == 1);
        AT(u8, MAILBOX) = 2;
        assert(step1() == 1 && !nops);
        assert(step3() == ((mask & 2) ? 0 : 1));
        assert(nops == ((mask & 2) ? 3 : 0));
        AT(u8, EXIT_FLAG) = 1;
        assert(!state8() && AT(u8, EXIT_FLAG) == !(mask & 2));
        mail1();
        assert(AT(u8, MAILBOX) == ((mask & 4) ? 2 : 1));
        assert(p4_operand(12500, 1) == ((mask & 1) ? 14000 : 17000));
        rel_slow();
        AT(u8, MAILBOX) = 2;
        mail1();
        assert(AT(u8, MAILBOX) == 1 && io == calls);
    }
}
static void timing(void) {
    init();
    config = SAFE;
    orig_dec = 1;
    keys = LMOD_KEY_FULL_SHUTTER;
    AT(u8, DEC) = 1;
    AT(u8, MAILBOX) = 2;
    descriptor(1, 3, 0, 12);
    assert(step1() == 1 && nops == 0);
    assert(step3() == 1 && nops == 0);
    AT(u32, 0x10FA5DF18ULL) = 8;
    AT(u8, EXIT_FLAG) = 1;
    assert(!state8() && AT(u8, EXIT_FLAG));  /* ready byte without an observed request */
    config = FAST;  /* track the handshake with S1-A off */
    mail1();
    assert(AT(u8, MAILBOX) == 1 && !state8() && AT(u8, EXIT_FLAG));
    AT(u8, MAILBOX) = 2;
    assert(!step3() && nops == 3 && ops[0] == 2 && ops[1] == 3 && ops[2] == 4);
    AT(u32, REQUEST) = 1;
    assert(step1() == 1);
    AT(u32, REQUEST) = 0;
    AT(u32, STAGE) = 1;
    assert(step1() == 1);
    AT(u32, STAGE) = 0;
    AT(u8, 0x115CA5DE8ULL) = 1;  /* real hardware keeps LATCH=1 across Shot 1..N bursts */
    assert(!step1() && nops == 6);
    AT(u8, 0x115CA5DE8ULL) = 0;
    AT(u8, DEC) = 0;
    assert(step1() == 1);
    AT(u8, DEC) = 1;
    AT(u32, PLAY) = 2;
    assert(step1() == 1);
    AT(u32, PLAY) = 0;
    assert(step1() == 1);
    rel_fast();
    assert(!continuation && ops[nops - 1] == 5);
    assert(step1() == 1);
    rel_slow();
    assert(!continuation && ops[nops - 1] == 6);
    assert(step3() == 1);
    assert(continuation != 0);
    keys = 0;
    (void)raw_key();
    assert(!continuation);
    keys = LMOD_KEY_FULL_SHUTTER;
    assert(step3() == 1);
    AT(u32, PLAY) = 2;
    (void)raw_key();
    assert(!continuation);
    AT(u32, PLAY) = 0;
    assert(step3() == 1);
    keys = 0;
    assert(step3() == 1 && !continuation);
    AT(u32, 0x10FA5DF18ULL) = 8;
    AT(u8, EXIT_FLAG) = 1;
    orig_ready = 1;
    assert(state8() == 1 && AT(u8, EXIT_FLAG));
    orig_ready = 0;
    assert(!state8() && !AT(u8, EXIT_FLAG));
    descriptor(1, 0, 0, 11);
    AT(u8, EXIT_FLAG) = 1;
    assert(!state8() && AT(u8, EXIT_FLAG));
}
static void lcd_cross_cpu(void) {
    init();
    config = SAFE | (BOOST_LCD << BOOST_SHIFT);
    keys = LMOD_KEY_HALF_SHUTTER;
    AT(u32, INNER_PHASE) = 3;
    descriptor(1, 3, 8, 14);
    host_cpu = 1;
    descriptor(1, 3, 0x75, 12);
    u64 jinbei = current_identity();
    assert(jinbei && eligible(jinbei));
    host_cpu = 0;
    for (u32 route = 0; route < 256; ++route) {
        AT(u8, DISPLAY_ROUTE) = route;
        assert(!raw_key() && lv_input() == (route == 2 ? 0 : LV_HIGH));
    }
    AT(u8, DISPLAY_ROUTE) = 0;
    descriptor(1, 3, 0x75, 12);
    assert(current_identity() == jinbei);
    host_cpu = 2;
    _Alignas(8) u8 invalid[128] = {0};
    classify(invalid); /* invalidates even with matching live CAT/SUB/B17 */
    host_cpu = 0;
    assert(!current_identity() && !lv_input());
    host_cpu = 3;
    descriptor(1, 3, 0x75, 12);
    host_cpu = 0;
    assert(current_identity() != jinbei && lv_input() == LV_HIGH);
    AT(u8, B17) = 8;
    assert(!lv_input());
    descriptor(0x7f, 0, 0, 10);
    mail1();
    AT(u8, MAILBOX) = 2;
    assert(lv_input() == LV_HIGH);
    host_cpu = 1;
    classify(invalid);
    host_cpu = 2;
    descriptor(0x7f, 0, 0, 10);
    assert(!lv_input()); /* cannot reuse the old ready generation */
    on_deinit(1);
}
static void display_requests(void) {
    struct s5m2_osd_item_view view;
    u16 buf[64];
    init();
    keys = LMOD_KEY_FULL_SHUTTER;
    AT(u8, DISPLAY_ROUTE) = 1;
    AT(u32, INNER_PHASE) = 0x2003;
    descriptor(1, 3, 0x75, 12);
    assert(!lv_input());
    assert(!action(0, 1) && config == SAFE && !lv_input());
    assert(!action(0, 1) && config == 0);
    assert(!action(4, 1) && active_count() == 1 && kv == (1u << 7));
    assert(!get_item(4, &view) && view.is_on && same_text(view.val_u16, u"LCD -> 120"));
    AT(u32, 0x1211786F0ULL) = 2;
    assert(!get_item(4, &view) && same_text(view.val_u16, u"屏升120"));
    AT(u32, 0x1211786F0ULL) = 0;
    assert(pill_text(buf, 64) && same_text(buf, u"FLSH STOCK | LCD"));
    assert(!raw_key() && lv_input() == LV_HIGH);
    keys = 0; AT(u32, Q17) = 1; /* release while the old queue value is still visible */
    assert(!lv_input());
    AT(u32, Q17) = 0;
    assert(!lv_input());
    keys = LMOD_KEY_FULL_SHUTTER;
    AT(u8, DISPLAY_ROUTE) = 2;
    orig_key = 1;
    assert(lv_input() == 1 && !action(4, 1) && lv_input() == LV_HIGH);
    assert(!get_item(4, &view) && same_text(view.val_u16, u"LCD+EVF -> 120"));
    AT(u32, 0x1211786F0ULL) = 2;
    assert(!get_item(4, &view) && same_text(view.val_u16, u"屏+EVF升120"));
    orig_key = LV_HIGH;  /* already high in stock */
    keys = 0;
    assert(lv_input() == LV_HIGH);
    orig_key = 1;
    assert(lv_input() == 1);
    keys = LMOD_KEY_HALF_SHUTTER;
    assert(lv_input() == LV_HIGH);
    keys |= LMOD_KEY_FULL_SHUTTER;
    for (u32 phase = 0x2001; phase <= 0x2004; phase++) {
        AT(u32, INNER_PHASE) = phase;
        assert(lv_input() == LV_HIGH);
    }
    AT(u32, INNER_PHASE) = 3; /* standby with S2 still asserted */
    assert(lv_input() == LV_HIGH);
    AT(u32, INNER_PHASE) = 0xffffffff;
    assert(lv_input() == LV_HIGH);
    AT(u32, INNER_PHASE) = 0x1001;
    assert(lv_input() == LV_HIGH);
    for (u32 mode = 2; mode <= 3; mode++) {
        AT(u32, PLAY) = mode;
        assert(lv_input() == 1);
    }
    AT(u32, PLAY) = 0;
    keys |= LMOD_KEY_PLAYBACK;
    assert(lv_input() == 1);
    keys = LMOD_KEY_FULL_SHUTTER;
    AT(u8, B98) = 1;
    assert(lv_input() == 1);
    AT(u8, B98) = 0;
    for (u32 route = 0; route <= 3; route++) {
        AT(u8, DISPLAY_ROUTE) = route;
        assert(lv_input() == (route == 2 ? LV_HIGH : 1));
    }
    AT(u8, DISPLAY_ROUTE) = 2;
    descriptor(1, 3, 8, 14);
    assert(lv_input() == 1);
    descriptor(0x7f, 0, 0, 10);
    assert(lv_input() == 1);
    mail1();
    assert(lv_input() == 1);
    AT(u8, MAILBOX) = 2;
    assert(lv_input() == LV_HIGH);
    u32 saved_io = io;
    on_deinit(2);
    assert(io == saved_io && !installed && !handshake && !current_identity());
    assert(removed == SITE_COUNT && !api);
    hooks = removed = 0;
    init();
    assert(boost_mode(config) == BOOST_BOTH && (kv & BOOST_MASK) == (2u << 7));
    assert(!action(4, 1) && !config && !active_count()); /* both -> off */
    assert(!action(4, 1) && !action(0, S5M2_OSD_ACT_QUICK) && config == 0x8d);
    assert(!action(0, S5M2_OSD_ACT_QUICK) && config == 0x80);
    on_deinit(2);
    hooks = removed = 0;
    kv = SAFE | BOOST_MASK; /* reserved tier */
    init();
    assert(!config);
}
int main(int argc, char **argv) {
    assert(argc == 2);
    assert(s5m2_a64_insn_is_relocatable(sites[RAW_KEY].expected_insn));
    assert(s5m2_a64_insn_is_relocatable(sites[P4].expected_insn));
    assert(s5m2_a64_insn_is_relocatable(sites[RESET_MODE].expected_insn));
    if (!strcmp(argv[1], "lifecycle"))
        lifecycle();
    else if (!strcmp(argv[1], "classification"))
        classification();
    else if (!strcmp(argv[1], "sync"))
        sync_tests();
    else if (!strcmp(argv[1], "burst_switches"))
        burst_switches();
    else if (!strcmp(argv[1], "timing"))
        timing();
    else if (!strcmp(argv[1], "rollback"))
        rollback();
    else if (!strcmp(argv[1], "menu"))
        menu();
    else if (!strcmp(argv[1], "saved_settings"))
        saved_settings();
    else if (!strcmp(argv[1], "hud_persistence"))
        hud_persistence();
    else if (!strcmp(argv[1], "speed_meter"))
        speed_meter();
    else if (!strcmp(argv[1], "lcd_cross_cpu"))
        lcd_cross_cpu();
    else if (!strcmp(argv[1], "display_requests"))
        display_requests();
    else
        abort();
    return 0;
}
"""


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        c = Path(cls.tmp.name)/"host.c"
        cls.exe = c.with_suffix("")
        c.write_text(HOST)
        flags = ["clang", "-std=gnu11", "-O2", "-I", str(HERE), "-I", str(CORE)]
        subprocess.run([*flags, str(c), "-o", str(cls.exe)], check=True)

    def run_case(self, name):
        subprocess.run([self.exe, name], check=True)

    def test_lifecycle(self):
        self.run_case("lifecycle")

    def test_classifier(self):
        self.run_case("classification")

    def test_handshake(self):
        self.run_case("sync")

    def test_all_timing_combinations(self):
        self.run_case("burst_switches")

    def test_burst_and_state8(self):
        self.run_case("timing")

    def test_all_hook_failures_roll_back(self):
        self.run_case("rollback")

    def test_menu_and_selections(self):
        self.run_case("menu")

    def test_saved_settings(self):
        self.run_case("saved_settings")

    def test_hud_persistence(self):
        self.run_case("hud_persistence")

    def test_burst_fps_hud(self):
        self.run_case("speed_meter")

    def test_lcd_cross_cpu(self):
        self.run_case("lcd_cross_cpu")

    def test_camera_row4_and_presets(self):
        self.run_case("display_requests")

    @unittest.skipUnless(platform.machine().lower() in {"arm64", "aarch64"},
                         "requires native AArch64 execution")
    def test_stock_display_pipeline(self):
        # Execute the V3.7 instructions, including W19 surviving the call
        # between the periodic decision and its Q write. Rebind literal pages
        # to fixture RAM and external BL/B targets to typed host functions.
        blocks = {
            0x11CE3F1A0: (0x11CE3F378, "avio_class"),
            0x11CE3DD10: (0x11CE3DD58, "read_vfmt"),
            0x11CE3E9D0: (0x11CE3E9F0, "vfmt_source"),
            0x11CE3E190: (0x11CE3E1BC, "rate_override"),
            0x11DA53920: (0x11DA53984, "read_status"),
            0x11DA50700: (0x11DA5070C, "status_ptr"),
            0x11D363480: (0x11D3634D8, "capability"),
            0x11D366400: (0x11D36642C, "cap_state"),
            0x11CF19440: (0x11CF19450, "read_gate"),
            0x11CF1B960: (0x11CF1B96C, "read_context"),
            0x11D26AFD0: (0x11D26B004, "context_type"),
            0x11D26B0A0: (0x11D26B0B4, "excluded_context"),
            0x11D26B010: (0x11D26B098, "qualified_context"),
            0x11D25FF60: (0x11D25FF78, "state4"),
            0x11D2577C0: (0x11D2577E8, "base_mode"),
            0x11D257700: (0x11D257728, "mode6_11"),
            0x11D2576D0: (0x11D2576F8, "is_mode"),
            0x11D2578C0: (0x11D257914, "stock_raw"),
            0x11D375750: (0x11D375760, "raw_cc"),
            0x11D35F060: (0x11D35F078, "is_5_6"),
            0x11D256B60: (0x11D256C40, "priority"),
            0x11D259050: (0x11D259058, "accept_mode"),
            0x11D2573D0: (0x11D2574E0, "apply"),
            0x11D257690: (0x11D2576C4, "set_unconditional"),
            0x11D26A240: (0x11D26A2C0, "qualify_latch"),
            0x11D26C240: (0x11D26C470, "consume_pair"),
            0x11D26D650: (0x11D26D924, "refresh"),
            0x11CF0FFF0: (0x11CF1009C, "decode"),
            0x11D259580: (0x11D259590, "lookup"),
            0x11D255C20: (0x11D255D70, "high"),
            0x11D255D90: (0x11D255DDC, "tick"),
            0x11D2605B0: (0x11D2606A4, "stock_gate"),
            0x11CF10C40: (0x11CF10C80, "cache_mode"),
            0x11D2589B0: (0x11D2589D4, "map_key"),
            0x11D25B6F0: (0x11D25B7E8, "build_token"),
            0x11D25A3D0: (0x11D25AE48, "select_family"),
            0x11D257800: (0x11D257810, "key_6_11"),
            0x11D257810: (0x11D257820, "key_10_11"),
            0x11D25DC30: (0x11D25DC68, "special_family"),
            0x11D25AE70: (0x11D25AF10, "find_token"),
            0x11D25D4E0: (0x11D25D6F4, "table_lookup"),
            0x11D25B2C0: (0x11D25B2CC, "unpack_key"),
            0x11D25B130: (0x11D25B190, "unpack_token"),
            0x11D25AFC0: (0x11D25B010, "get_class"),
            0x11D25AF70: (0x11D25AFC0, "get_mode"),
            0x11D25AF10: (0x11D25AF68, "get_rate"),
            0x11D25B010: (0x11D25B068, "get_profile"),
            0x11D25B070: (0x11D25B124, "profile_flag"),
            0x11D257370: (0x11D2573BC, "raise_q"),
            0x11D257500: (0x11D2575B0, "stock_reset"),
            0x11D257630: (0x11D257688, "set_q"),
            0x11D257830: (0x11D257858, "c1"),
            0x11D257860: (0x11D2578AC, "c2"),
            0x11D257AD0: (0x11D257AE8, "has_q"),
            0x11D26A2D0: (0x11D26A388, "low"),
            0x11D26A3A0: (0x11D26A3E4, "low_tick"),
            0x11D2ED630: (0x11D2ED638, "tick_result"),
            0x11D6041D0: (0x11D6041D4, "ret_only"),
        }
        symbols = {va: name for va, (_, name) in blocks.items()}
        symbols.update({
            0x11D35CF80: "zero", 0x11CE2BEF0: "identity", 0x11CA37044: "memcpy",
            0x11CA376F4: "zero", 0x11CA36C0C: "zero", 0x11CA37A3C: "zero",
            0x11CA36F54: "zero", 0x11CA36C2C: "zero", 0x11D3B3A40: "stock_assert",
            0x11D3761B0: "zero", 0x11D25EB90: "second_fields",
            0x11CF1BA20: "zero", 0x11D339680: "zero", 0x11D26E790: "zero",
            0x11D26E720: "zero", 0x11CF13450: "zero", 0x11CF1DAA0: "zero",
            0x11D257760: "zero", 0x11D257790: "zero", 0x11D257730: "zero",
            0x11CF16620: "refresh_gate", 0x11CF16640: "zero", 0x11CF16660: "zero",
            0x11D25E810: "zero", 0x11CF13DD0: "zero",
            0x11D269740: "zero", 0x11D2622F0: "zero", 0x11D2622A0: "zero",
            0x11D35DE10: "zero", 0x11D2605B0: "fw_inhibit",
            0x11CA3698C: "lock_mode", 0x11CA365DC: "unlock_mode", 0x11CE2B700: "end_reset",
            0x11CF0FBC0: "map_fields",
            # Fixture photo context. Reject unexpected special family branches.
            0x11D25B2F0: "clear_context", 0x11D25B660: "zero", 0x11D25B550: "zero",
            0x11D25B520: "zero", 0x11D259A40: "zero", 0x11D25C610: "zero",
            0x11D25DC70: "zero", 0x11D25DE80: "zero", 0x11D25DFA0: "zero",
            **{va: "abort" for va in (
                0x11D25E070, 0x11D25E0C0, 0x11D25DA20, 0x11D2595A0, 0x11D25D8F0,
                0x11D262440, 0x11D25DAE0, 0x11D25D810, 0x11D25D7A0, 0x11D25D7D0)},
        })
        image = IMAGE.read_bytes()
        hooks = {0x11D255CB8: "fw_veto", 0x11D255CD8: "fw_rate",
                 0x11D255C5C: "fw_input", 0x11D255DB4: "fw_edge", 0x11CF10008: "fw_sample",
                 0x11D26C25C: "fw_fields", 0x11D26C260: "fw_second", 0x11D26D8BC: "fw_refresh"}
        # These two entry hooks also apply to other BL callers in the replay.
        symbols.update({0x11D2578C0: "fw_raw", 0x11D257500: "fw_reset"})
        darwin = sys.platform == "darwin"
        prefix = "_" if darwin else ""
        asm = [".text", ".p2align 2"]
        for start, (end, name) in blocks.items():
            asm.extend([f".globl {prefix}{name}", f"{prefix}{name}:"])
            for va in range(start, end, 4):
                word, = struct.unpack_from("<I", image, va - BASE)
                if word & 0x9f000000 == 0x90000000:  # ADRP
                    self.assertEqual(word & 0x60ffffe0, 0, hex(va))
                    page = f"{prefix}page_{va >> 12:x}" + ("@PAGE" if darwin else "")
                    asm.append(f"adrp x{word & 31}, {page}")
                elif word >> 26 in (5, 37):
                    target = va + 4 * (((word & 0x3ffffff) ^ 0x2000000) - 0x2000000)
                    if start <= target < end:
                        asm.append(f".long {word:#x}")
                    else:
                        fn = hooks[va] if va in hooks else symbols[target]
                        asm.append(f"{'bl' if word >> 26 == 37 else 'b'} {prefix}{fn}")
                else:
                    asm.append(f".long {word:#x}")
        # Reproduce Core's x16 tail transfer so the real veneer samples live
        # W19/W20/W21. Switch to the stock target on removal or for A/B replay.
        page = f"{prefix}veto_entry"
        asm += [f"{prefix}fw_veto:", f"adrp x16, {page}@PAGE" if darwin else f"adrp x16, {page}",
                f"ldr x16, [x16, {page}@PAGEOFF]" if darwin else f"ldr x16, [x16, :lo12:{page}]",
                "br x16"]
        driver = r"""
extern u32 avio_class(u32), read_gate(void);
read_fn veto_entry;
static u32 legacy, status_pair[2], status_fallback;
_Alignas(4096) void *page_11ce3d[512], *page_11ce3e[512], *page_11da50[512], *page_11da53[512];
extern u32 high(void), low(void), c1(void), c2(void);
extern u32 tick(void), stock_gate(u32);
static u32 cache[5], context[4];
_Alignas(4096) void *page_11cf1b[512];
_Alignas(4096) void *page_11d25a[512], *page_11d25b[512], *page_11d25d[512];
static const struct { u32 key, kind, mode, rate; const char *profile; } photo_modes[] = {
    PHOTO_ROWS
};
static const struct { const void *rows; u32 count; } photo_table = {photo_modes, COUNT(photo_modes)};
static int matches(u32 key) {
    return decoded[7] == (key == LV_HIGH ? 2 : key) && decoded[8] == (key == LV_HIGH ? 120 : 60);
}
_Alignas(4096) void *page_11d260[512];
extern void low_tick(void), consume_pair(u32), refresh(void);
extern u32 stock_reset(u32), stock_raw(void), set_q(u32, u32), set_unconditional(u32, u32);
extern u32 priority(void), apply(u32), accept_mode(void);
extern u32 fw_raw(void);
static u32 call_count, last_enable, release_in_refresh, expected_at_lock;
extern void *lookup(u32);
_Alignas(4096) void *page_11ce3f[512];
_Alignas(4096) void *page_11cf10[512];
_Alignas(4096) void *page_11cf19[512];
_Alignas(4096) void *page_11d256[512];
_Alignas(4096) void *page_11d25f[512];
_Alignas(4096) void *page_11d26c[512];
_Alignas(4096) void *page_11d26d[512];
_Alignas(4096) void *page_11d363[512];
_Alignas(4096) void *page_11d366[512];
_Alignas(4096) void *page_11d375[512];
_Alignas(4096) void *page_11d259[512];
_Alignas(4096) void *page_11d255[512];
_Alignas(4096) void *page_11d257[512];
_Alignas(4096) void *page_11d26a[512];
static u8 latch, suppress, clear_a, clear_b;
static u32 cur_state, cancel_at_gate, cancel_at_lock, locked, cancel_at_sample,
    cancel_at_fields;
static u64 pending, mirror;
struct mode {
    u64 payload;
    u32 key, pad;
    void *accept;
};
static struct mode modes[22];
static u32 map_table[44], first_key, second_key, engine_state = 2;
static u32 order[22] = {PRIORITY_TABLE};
static void *mode_ptrs[22];
u32 zero(void) {
    return 0;
}
u32 one(void) {
    return 1;
}
u32 identity(u32 x) {
    return x;
}
void stock_assert(u32 ok) {
    assert(ok);
}
static int hooked(u32 site) {
    return hooks - removed > site;
}
u32 refresh_gate(void) {
    if (release_in_refresh)
        keys = 0;
    return 1;
}
u32 fw_raw(void) {
    return hooked(RAW_KEY) ? raw_key() : stock_raw();
}
u32 fw_rate(u32 output) {
    return !legacy && hooked(HIGH_RATE) ? high_rate(output) : avio_class(output);
}
u32 fw_input(void) {
    return hooked(LV_INPUT) ? lv_input() : stock_raw();
}
u32 fw_edge(u32 k, u32 en) {
    return hooked(QUEUE_EDGE) ? queue_edge(k, en) : set_q(k, en);
}
u32 fw_reset(u32 k) {
    return hooked(RESET_MODE) ? reset_mode(k) : stock_reset(k);
}
u32 fw_refresh(u32 k, u32 en) {
    return hooked(QUEUE_REFRESH) ? queue_refresh(k, en) : set_unconditional(k, en);
}
u32 observed_edge(u32 k, u32 en) {
    assert(k == 17);
    call_count++;
    last_enable = en;
    return set_q(k, en);
}
u32 fw_sample(void *out) {
    if (cancel_at_sample)
        keys = 0;
    return hooked(RESET_SAMPLE) ? reset_sample(out) : c1();
}
void first_fields(u32 k, void *out) {
    assert(locked);
    first_key = k;
    memset(out, 0, 0xd0);
    if (cancel_at_fields)
        keys = 0;
}
void fw_fields(u32 k, void *out) {
    if (hooked(FRAME_FIELDS))
        frame_fields(k, out);
    else
        first_fields(k, out);
}
u32 fw_second(void) {
    return hooked(FRAME_KEY) ? frame_key() : c1();
}
void second_fields(u32 k, void *out) {
    assert(locked);
    second_key = k;
    *(u64 *)out = 0;
}
u32 fw_inhibit(u32 k) {
    return hooked(HIGH_INHIBIT) ? high_inhibit(k) : stock_gate(k);
}
u32 gate12(u32 k) {
    assert(k == 12);
    switch (cancel_at_gate) {
    case 1:
        keys = 0;
        break;
    case 2:
        keys |= LMOD_KEY_PLAYBACK;
        break;
    case 3:
        AT(u32, PLAY) = 2;
        break;
    case 4:
        AT(u32, PLAY) = 3;
        break;
    case 5:
        AT(u8, B98) = 1;
        break;
    case 6:
        descriptor(1, 3, 8, 14);
        break;
    case 7:
        active = 0;
        break;
    case 8:
        config &= ~BOOST_MASK;
        break;
    }
    return stock_gate(k);
}
void clear_context(void *out) {
    memset(out, 0, 16);
}
void map_fields(u32 k, u32 flag, u32 *first, u32 *second) {
    assert(locked && k < 22 && flag == 1 && first == &decoded[2] && second == &decoded[3]);
}
u32 lock_mode(void) {
    assert(!locked);
    if (expected_at_lock) {
        assert(cur == (u64)lookup(expected_at_lock - 1) && mirror == cur && !pending);
    }
    if (cancel_at_lock)
        keys = 0;
    locked = 1;
    return irq_save();
}
void unlock_mode(u32 tok) {
    assert(locked);
    irq_restore(tok);
    locked = 0;
}
void end_reset(u32 arg) {
    assert(!arg && !locked);
}
#define PTR(page, off, val) (page[(off) / 8] = (void *)(val))
static void bind_pages(void) {
    for (u32 i = 0; i < COUNT(mode_ptrs); i++) {
        mode_ptrs[i] = &modes[i];
        modes[i].key = i;
        modes[i].accept = accept_mode;
    }
    cur = (u64)mode_ptrs[0];
    PTR(page_11ce3d, 0xd58, vfmt);
    PTR(page_11ce3e, 0x9f8, &alternate);
    PTR(page_11ce3e, 0x9f0, alternate_fmt);
    PTR(page_11da50, 0x710, status_pair);
    PTR(page_11da53, 0x990, &status_fallback);
    PTR(page_11d256, 0xc40, &cur);
    PTR(page_11d256, 0xc48, qword);
    PTR(page_11d256, 0xc50, order);
    PTR(page_11d257, 0x4e0, qword);
    PTR(page_11d257, 0x4e8, &cur);
    PTR(page_11d257, 0x4f0, &pending);
    PTR(page_11d257, 0x4f8, &mirror);
    PTR(page_11d257, 0x7e8, &cur);
    PTR(page_11d257, 0x728, &cur);
    PTR(page_11d257, 0x6f8, &cur);
    PTR(page_11d257, 0x918, raw_ctl);
    PTR(page_11d375, 0x760, raw_ctl);
    PTR(page_11d25a, 0xe48, settings);
    PTR(page_11d25d, 0x760, &photo_table);
    PTR(page_11cf10, 0xc80, cache);
    PTR(page_11d260, 0x6a8, outer_ram);
    PTR(page_11cf1b, 0x970, context);
    PTR(page_11cf19, 0x450, &gate_byte);
    PTR(page_11d363, 0x4d8, &warm_count);
    PTR(page_11d366, 0x430, &engine_state);
    PTR(page_11d25f, 0xf78, &outer_state);
    PTR(page_11d257, 0x6c8, qword);
    PTR(page_11d26c, 0x470, settings);
    PTR(page_11d259, 0x590, mode_ptrs);
    PTR(page_11cf10, 0xa0, map_table);
    PTR(page_11cf10, 0xa8, map_table);
    PTR(page_11d255, 0xd70, ctl);
    PTR(page_11d255, 0xd78, settings);
    PTR(page_11d255, 0xd80, host_address(B98));
    PTR(page_11d255, 0xd88, host_address(PLAY));
    PTR(page_11d257, 0x3c0, qword);
    PTR(page_11d257, 0x688, qword);
    PTR(page_11d257, 0x8b0, qword);
    PTR(page_11d257, 0xae8, qword);
    PTR(page_11d257, 0x5b0, &cur);
    PTR(page_11d257, 0x5b8, &pending);
    PTR(page_11d257, 0x5c0, &mirror);
    PTR(page_11d257, 0x5c8, &cur_state);
    PTR(page_11d257, 0x5d0, &decoded);
    PTR(page_11d257, 0x5d8, &clear_a);
    PTR(page_11d257, 0x5e0, &clear_b);
    PTR(page_11d26a, 0x2c0, raw_ctl);
    PTR(page_11d26a, 0x388, &latch);
    PTR(page_11d26a, 0x390, settings);
    PTR(page_11d26a, 0x398, &suppress);
    settings[0x1884a] = 0x22;
    settings[0x1884b] = 0x22;
}
static void apply_frame(u32 expected, u32 native_low) {
    u32 result = tick();
    low_tick();
    fw_reset(c2());
    assert(decoded[6] == 3 && matches(expected) && cur == (u64)lookup(expected) && mirror == cur &&
           !pending);
    assert(result == (expected == LV_HIGH) && qword[LV_HIGH] == result);
    assert(qword[1] == native_low);
}
static void replay_lcd(void) {
    /* Actual route-1 VFmt words from QEMU. Compare identical S1 inputs
     * with the previous two BL targets and with the new handlers. */
    vfmt[1] = vfmt[14] = 4;
    config = SAFE | (BOOST_LCD << BOOST_SHIFT);
    AT(u8, DISPLAY_ROUTE) = raw_ctl[0x263] = 1;
    outer_state = AT(u32, INNER_PHASE) = 3;
    keys = LMOD_KEY_HALF_SHUTTER;
    legacy = 1;
    veto_entry = read_gate;
    assert(avio_class(0) == 6 && lv_input() == 17 && !tick() && !qword[17]);
    vfmt[6] = 1;
    assert(avio_class(0) == 10 && high());
    vfmt[6] = 0;
    legacy = 0;
    veto_entry = high_veto;
    assert(tick() == 1 && qword[17] == 1 && avio_class(0) == 6);
    assert(c1() == 17 && c2() == 17);
    refresh();
    assert(matches(17) && current_key() == 17);
    assert(high());
    keys = 0;
    apply_frame(0, 0);
    keys = LMOD_KEY_HALF_SHUTTER;
    status_pair[1] = 1;
    assert(avio_class(0) == 5 && !high());
    status_pair[1] = 0;
    status_fallback = 2;
    assert(avio_class(0) == 9 && !high());
    status_fallback = 0;
    alternate = 1;
    assert(avio_class(0) == 6 && !high());
    alternate = 0;
    vfmt[3] = 3;
    vfmt[5] = 2;
    assert(avio_class(0) == 6 && !high()); /* same class, external output */
    vfmt[3] = vfmt[5] = 0;
    vfmt[0] = 1;
    assert(!high());
    vfmt[0] = 0;
    cur = (u64)lookup(18);
    assert(!high());
    cur = 0;
    assert(!high());
    cur = (u64)lookup(0);
    /* Captured S2 flags, both possible outcomes of the context exception.
     * A first eligible full press can enter with Q empty. */
    keys = LMOD_KEY_FULL_SHUTTER;
    gate_byte = ctl[0xcd3] = AT(u8, INHIBIT12) = 1;
    outer_state = 9;
    context[0] = 0x500;
    assert(high());
    context[0] = 0;
    assert(!high());
    AT(u32, INNER_PHASE) = 0x2003;
    assert(tick() && qword[17] == 1);
    assert(gate_byte && stock_gate(12) && avio_class(0) == 6);
    u32 n = call_count;
    tick();
    assert(call_count == n && qword[17] == 1); /* inhibit preserves pending */
    queue_worker(c1(), 1);
    assert(qword[17] == 2 && priority() == 17);
    assert(apply(priority()) && qword[17] == 1);
    refresh();
    assert(matches(17) && current_key() == 17);
    const u32 phases[][2] = {{3,0x2004}, {3,0x1001}, {8,0x1001}, {9,0x2003}};
    for (u32 i = 0; i < COUNT(phases); ++i) {
        outer_state = phases[i][0];
        AT(u32, INNER_PHASE) = phases[i][1];
        tick();
        assert(high() && qword[17] == 1 && matches(17));
    }
    /* Release inside the positive-only inhibit while a request is pending. */
    cancel_at_gate = 1;
    tick();
    assert(!keys && !qword[17] && !last_enable);
    cancel_at_gate = 0;
    keys = LMOD_KEY_HALF_SHUTTER;
    assert(high());
    keys = 0;
    apply_frame(0, 0);
    keys = LMOD_KEY_FULL_SHUTTER;
    for (u32 i = 0; i < 2; ++i) {
        config = i ? SAFE : 0;
        assert(!high() && !tick() && !qword[17] && high_inhibit(12));
    }
    config = SAFE | (BOOST_LCD << BOOST_SHIFT);
    for (u32 play = 2; play <= 3; ++play) {
        AT(u32, PLAY) = play;
        assert(!high() && high_inhibit(12));
    }
    AT(u32, PLAY) = 0;
    AT(u8, B98) = 1;
    assert(!high() && high_inhibit(12));
    AT(u8, B98) = 0;
    outer_state = 4;
    assert(!high() && high_inhibit(12));
    outer_state = 3;
    keys |= LMOD_KEY_PLAYBACK;
    assert(!high() && high_inhibit(12));
    keys = LMOD_KEY_FULL_SHUTTER;
    outer_state = 9;
    assert(high());
    descriptor(1, 3, 8, 14);
    assert(!high() && high_inhibit(12));
    descriptor(1, 3, 0x75, 12);
    assert(tick() && qword[17] == 1);
    keys = 0;
    assert(!tick() && !qword[17]);
    gate_byte = ctl[0xcd3] = AT(u8, INHIBIT12) = raw_ctl[0x263] = 0;
}
int main(void) {
    originals[HIGH_INHIBIT] = gate12;
    originals[HIGH_VETO] = read_gate;
    originals[HIGH_RATE] = avio_class;
    veto_entry = high_veto;
    originals[RAW_KEY] = stock_raw;
    physical_key = fw_raw;
    composed_key = c1;
    stock_low = low;
    originals[RESET_SAMPLE] = c1;
    originals[RESET_MODE] = stock_reset;
    originals[QUEUE_EDGE] = observed_edge;
    originals[QUEUE_REFRESH] = originals[QUEUE_WORKER] = set_unconditional;
    originals[FRAME_FIELDS] = first_fields;
    originals[FRAME_KEY] = c1;
    init();
    bind_pages();
    descriptor(1, 3, 0x75, 12);
    assert(!action(4, 1) && !action(4, 1));
    u32 both = config;
    replay_lcd();
    vfmt[6] = 1;
    raw_ctl[0xcc] = 5;
    raw_ctl[0x4fb] = 1;
    for (u32 route = 0; route <= 2; route++) {
        u32 raw = route == 2;
        config = route == 2 ? both : SAFE | (BOOST_LCD << BOOST_SHIFT);
        AT(u8, DISPLAY_ROUTE) = route;
        latch = 0;
        cur = (u64)lookup(raw);
        keys = 0;
        AT(u32, INNER_PHASE) = 3;
        apply_frame(raw, raw);
        host_cpu = 1;
        descriptor(1, 3, 0x75, 12);
        host_cpu = 0;
        keys = LMOD_KEY_HALF_SHUTTER;
        assert(stock_raw() == raw && c1() == 17 && c2() == 17);
        AT(u8, INHIBIT12) = 1;
        u32 calls = call_count;
        tick();
        assert(call_count == calls && !qword[17]);
        AT(u8, INHIBIT12) = 0;
        assert(tick() == 1 && qword[17] == 1);
        refresh();
        assert(cur == (u64)lookup(17) && matches(17) && cache[0] == 2 && cache[1] == 2);
        keys |= LMOD_KEY_FULL_SHUTTER;
        apply_frame(17, raw);
        keys = LMOD_KEY_HALF_SHUTTER;
        apply_frame(17, raw);
        keys = 0;
        AT(u8, INHIBIT12) = 1; /* false high still reaches the disabling setter */
        apply_frame(raw, raw);
        AT(u8, INHIBIT12) = 0;
        keys = LMOD_KEY_FULL_SHUTTER; /* S2 without a sampled S1 */
        assert(high());
        vfmt[6] = 0;
        assert(high() == (route == 1));
        vfmt[6] = 1;
        outer_state = 4;
        assert(!high());
        outer_state = 9;
        gate_byte = 1;
        assert(!tick() && !qword[17]); /* req=17, actual high=0 */
        ctl[0xcd3] = 1;
        context[0] = 0x201;
        assert(!high());
        context[0] = 0x500;
        assert(high());
        ctl[0xcd3] = gate_byte = 0;
        context[0] = 0;
        cur = (u64)lookup(18);
        assert(!high());
        cur = (u64)lookup(raw);
        warm_count = 11;
        assert(!high() && warm_count == 12);
        assert(high() && warm_count == 13);
        /* Actual selector, table order, transition callback, and pending publication. */
        tick();
        low_tick();
        assert(qword[17] == 1 && qword[1] == raw && priority() == 17);
        tick();
        assert(qword[17] == 1); /* repeated edge calls do not promote */
        queue_worker(17, 1);
        assert(qword[17] == 2 && priority() == 17);
        qword[1] = 2;
        assert(priority() == 17);
        qword[1] = raw;
        assert(apply(priority()) == 1 && qword[17] == 1 && pending == (u64)lookup(17) &&
               mirror == pending);
        refresh();
        assert(cur == (u64)lookup(17) && matches(17) && !pending && !qword[1]);
        low_tick();
        assert(qword[1] == raw);
        for (u32 phase = 0x2001; phase <= 0x2004; phase++) {
            AT(u32, INNER_PHASE) = phase;
            apply_frame(17, raw);
        }
        keys = 0;
        apply_frame(raw, raw);
        if (route == 2) {
            suppress = 1;
            fw_reset(17);
            assert(cur == (u64)lookup(0) && matches(0));
            suppress = 0;
        } else {
            latch = 1;
            raw_ctl[0x224] = 1;
            fw_reset(17);
            /* Unlike raw_key, the stock low latch requires route 1. */
            u32 latched = route == 1;
            assert(cur == (u64)lookup(latched) && matches(latched));
            raw_ctl[0x224] = 0;
            latch = 0;
        }
        keys = LMOD_KEY_FULL_SHUTTER;
        release_in_refresh = 1;
        for (u32 initial = 0; initial <= 2; ++initial) {
            keys = LMOD_KEY_FULL_SHUTTER;
            qword[17] = initial;
            refresh();
            assert(!keys && !qword[17] && cur == (u64)lookup(raw) && matches(raw));
            assert(cache[0] == raw && cache[1] == raw);
        }
        release_in_refresh = 0;
        for (u32 reason = 1; reason <= 8; reason++) {
            for (u32 initial = 0; initial <= 2; initial++) {
                qword[17] = initial;
                keys = LMOD_KEY_FULL_SHUTTER;
                AT(u32, INNER_PHASE) = 0x2003;
                descriptor(1, 3, 0x75, 12);
                AT(u32, PLAY) = 0;
                AT(u8, B98) = 0;
                cancel_at_gate = reason;
                u32 before = call_count;
                assert(tick() == 1); /* W19 still returns the original high decision */
                assert(call_count == before + 1 && last_enable == 0 && qword[17] == 0);
                assert(lv_input() == raw);
                expected_at_lock = raw + 1;
                fw_reset(17);
                assert(cur == (u64)lookup(raw) && matches(raw) && mirror == cur);
                expected_at_lock = 0;
                cancel_at_gate = 0;
                keys = 0;
                active = 1;
                config = both;
                apply_frame(raw, raw);
            }
        }
        AT(u32, PLAY) = 0;
        AT(u8, B98) = 0;
        descriptor(1, 3, 0x75, 12);
        for (u32 sentinel = 0; sentinel <= 1; sentinel++) {
            for (u32 at_lock = 0; at_lock <= 1; at_lock++) {
                keys = LMOD_KEY_FULL_SHUTTER;
                AT(u32, INNER_PHASE) = 0x2003;
                cancel_at_lock = at_lock;
                cancel_at_sample = !at_lock;
                expected_at_lock = 18;
                fw_reset(sentinel ? 0x16 : c2());
                expected_at_lock = 0;
                assert(!keys && !locked && !irq_mask[host_cpu] && !reset_pin[host_cpu] && cur == (u64)lookup(17));
                assert(!pending && cur == mirror && decoded[6] == 3 && matches(17));
                cancel_at_lock = cancel_at_sample = 0;
                apply_frame(raw, raw);
            }
        }
        keys = LMOD_KEY_FULL_SHUTTER;
        cancel_at_fields = 1;
        consume_pair(2);
        assert(!keys && !locked && first_key == 17 && second_key == 17);
        cancel_at_fields = 0;
        consume_pair(2);
        assert(first_key == raw && second_key == raw);
        /* A pin belongs to this core and the reset output only. */
        reset_pin[0] = 18;
        host_cpu = 1;
        assert(reset_sample(decoded) == raw);
        host_cpu = 0;
        assert(reset_sample(map_table) == raw);
        reset_pin[0] = 0;
        settings[0x1884b] = 0x10;
        tick();
        assert(qword[17] == 1);
        fw_reset(17);
        assert(matches(17));
        settings[0x1884b] = 0x22;
        apply_frame(raw, raw);
    }
    raw_ctl[0x263] = 1;
    keys = 0;
    latch = 0;
    assert(!low());
    latch = 1;
    assert(!low());
    assert(high() && validate_high() == 17);
    tick();
    assert(qword[17] == 1);
    settings[0x1884b] = 0;
    assert(!high());
    settings[0x1884b] = 0x22;
    raw_ctl[0x263] = 0;
    keys = LMOD_KEY_FULL_SHUTTER;
    apply_frame(17, 1);
    u32 before = io;
    on_deinit(1);
    veto_entry = read_gate;
    assert(io == before && removed == SITE_COUNT && qword[17] == 1 && matches(17));
    apply_frame(1, 1); /* dispatch to original instructions with S2 still held */
    assert(io == before);
    /* Repeat teardown with a real LCD-class request and burst inhibition. */
    hooks = removed = 0;
    init();
    veto_entry = high_veto;
    descriptor(1, 3, 0x75, 12);
    config = SAFE | (BOOST_LCD << BOOST_SHIFT);
    AT(u8, DISPLAY_ROUTE) = 1;
    vfmt[6] = 0;
    outer_state = 9;
    AT(u32, INNER_PHASE) = 0x2003;
    gate_byte = ctl[0xcd3] = AT(u8, INHIBIT12) = 1;
    apply_frame(17, 0);
    before = io;
    on_deinit(1);
    veto_entry = read_gate;
    assert(io == before && removed == SITE_COUNT);
    assert(qword[17] == 1 && matches(17));
    apply_frame(0, 0);
    assert(io == before);
}
"""
        # Rebind only profile pointers, preserving the PR's 24-byte rows
        # and their profile flags. Key 17 maps to mode 2, rate 120.
        table_va, = struct.unpack_from("<Q", image, 0x11D25D760 - BASE)
        start, count = struct.unpack_from("<QI", image, table_va - BASE)
        self.assertEqual((table_va, start, count), (0x11EAB4FD8, 0x11EAB50F8, 14))
        rows = []
        for i in range(count):
            key, kind, mode, rate, profile = struct.unpack_from("<4IQ", image, start - BASE + i * 24)
            flags = image[profile - BASE:profile - BASE + 0x22]
            self.assertEqual(len(flags), 0x22)
            data = "".join(f"\\x{v:02x}" for v in flags)
            rows.append(f'{{{key}, {kind}, {mode}, {rate}, "{data}"}}')
        driver = driver.replace("PHOTO_ROWS", ",\n".join(rows))
        table = struct.unpack_from("<22I", image, 0x11EAB2E90 - BASE)
        self.assertEqual((table.index(17), table.index(1)), (18, 20))
        driver = driver.replace("PRIORITY_TABLE", ", ".join(map(str, table)))
        path = Path(self.tmp.name)
        c = path / "display.c"
        s = path / "display.S"
        exe = path / "stock-display"
        s.write_text("\n".join(asm) + "\n")
        c.write_text(HOST.replace("int main(int argc", "int host_main(int argc") + driver)
        subprocess.run(["clang", "-std=gnu11", "-O2", "-I", str(HERE), "-I",
                        str(CORE), str(c), str(s), "-o", str(exe)], check=True)
        subprocess.run([exe], check=True)

    @unittest.skipUnless(platform.machine().lower() in {"arm64", "aarch64"},
                         "requires native AArch64 execution")
    def test_p4_native_replay(self):
        # Execute the actual naked handler between the stock comparison and
        # stock CSEL. Only symbol spelling/page relocations differ on Darwin.
        source = SOURCE.read_text().split("static void p4_selector(void) {", 1)[1]
        assembly = source.split("__asm__ volatile(", 1)[1].split(");", 1)[0]
        assembly = ast.literal_eval(assembly.replace("\n", ""))
        darwin = sys.platform == "darwin"
        symbol = "_" if darwin else ""
        if darwin:
            assembly = assembly.replace("bl p4_operand", "bl _p4_operand")
            assembly = assembly.replace("adrp x16,p4_replay", "adrp x16,_p4_replay@PAGE")
            assembly = assembly.replace(":lo12:p4_replay", "_p4_replay@PAGEOFF")
        image = IMAGE.read_bytes()
        words = struct.unpack_from("<5I", image, 0x11D2D4BC4 - BASE)
        compare = "\n".join(f".long {w:#x}" for w in words[:4])
        native = f"""
            .text
            .p2align 2
            {symbol}test_p4:
            stp x19, x30, [sp,#-16]!
            mov w19, w0
            mov w0, w1
            {compare}
            {assembly}
            {symbol}test_replay:
            .long {words[4]:#x}
            mov w0, w19
            ldp x19, x30, [sp],#16
            ret
        """
        driver = r"""
        extern u32 test_p4(u32, u32);
        extern void test_replay(void);
        int main(void) {
            init();
            p4_replay = test_replay;
            const u32 floors[] = {17000, 14000};
            const u32 times[] = {0, 9999, 10000, 13500, 13999, 14000, 16999, 17000, 32000};
            for (u32 mode = 0; mode < 2; mode++) {
                descriptor(1, mode ? 3 : 0, 0, mode ? 12 : 11);
                for (u32 variant = 0; variant < 4; variant++) {
                    u32 level = variant & 1;
                    config = (level ? SAFE : 0) | (variant & 2 ? HUD_ON : 0);
                    for (u32 j = 0; j < COUNT(times); j++) {
                        u32 t = times[j], minimum = mode ? floors[level] : 17000;
                        assert(test_p4(t, 0) == t);
                        assert(test_p4(t, 1) == (t < minimum ? minimum : t));
                    }
                }
            }
            /* Replay the five 24 MHz shot timestamps behind the Jinbei SAFE
             * measurements in doc 149 through the native selector and CSEL. */
            const u64 ticks[] = {7515061524ULL, 7518397946ULL, 7521695408ULL,
                                 7524991578ULL, 7528288164ULL};
            u16 buf[64];
            reset_speed();
            for (u32 i = 0; i < COUNT(ticks); ++i) {
                clock_ticks = ticks[i];
                assert(test_p4(9000, 1) == 14000);
                assert(hud(buf, 64, NULL, NULL) > 0);
                if (!i) assert(same_text(buf, u"BURST --.- fps"));
            }
            assert(same_text(buf, u"7.3 fps | 137ms"));
            return 0;
        }
        """
        c = Path(self.tmp.name) / "native.c"
        c.write_text(HOST.replace("int main(int argc", "int host_main(int argc") +
                     "\n__asm__(" + json.dumps(native) + ");\n" + driver)
        exe = c.with_suffix("")
        subprocess.run(["clang", "-std=gnu11", "-O2", "-I", str(HERE), "-I",
                        str(CORE), str(c), "-o", str(exe)], check=True)
        subprocess.run([exe], check=True)
