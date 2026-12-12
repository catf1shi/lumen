"""Exercise the linked AArch64 trampoline with deterministic DFS responses.

Install unicorn>=2 to run these tests. Only DFS and the test module's entry
are stubbed. State initialization, locking, the stack and CRC use the real L1.
"""
import shutil
import struct
import unittest
import zlib

import mods.sd_loader as sl
from tools.packaging import build_lmod as lmod

try:
    import unicorn as uc
    from unicorn import arm64_const as reg
except ImportError:
    uc = None

CORE = lmod.SLOTS[4][0]
SP = 0x20010000
GM, OPEN, SIZE, READ, CLOSE = 0x11CF342C0, 0x11CF325D0, 0x11CF33E90, 0x11CF32880, 0x11CF32750
PLAYBACK = 0x0D15101C
PAYLOAD = bytes(range(256)) * 65  # crosses the 16 KiB L1 I/O boundary


def module(payload=PAYLOAD, entry=0, flags=1):
    return lmod.HEADER.pack(b"LMOD", 1, flags, lmod.TARGET_FW, 1, CORE, entry,
                            len(payload), 64, zlib.crc32(payload), b"LUMEN", 0) + payload


@unittest.skipUnless(uc and shutil.which("clang"), "requires unicorn>=2 and clang")
class MountExecutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader = sl.SdLoaderMod().build_loader()

    def setUp(self):
        self.cpu = cpu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
        for base, size in ((sl.LOADER_VA & ~4095, 4096), (sl.STATE_VA, sl.STATE_SIZE),
                           (CORE, 0xE0000), (SP - 0x10000, 0x20000),
                           (OPEN & ~4095, 0x3000), (PLAYBACK & ~4095, 4096)):
            cpu.mem_map(base, size)
        cpu.mem_write(sl.LOADER_VA, self.loader)
        cpu.mem_write(sl.STATE_VA, b"\xa5" * 0x130)  # unknown cold RAM
        self.file = module()
        self.media = {0}
        self.fail_at = self.read_error_at = None
        self.entries = self.entry_rc = self.opens = self.closes = 0
        for fn in (GM, OPEN, SIZE, READ, CLOSE, CORE):
            cpu.hook_add(uc.UC_HOOK_CODE, self.stub, begin=fn, end=fn)

    def state(self, offset):
        return int.from_bytes(self.cpu.mem_read(sl.STATE_VA + offset, 4), "little")

    def stub(self, cpu, address, size, data):
        self.assertNotEqual(self.state(12), 0)
        a, b, n, got = [cpu.reg_read(reg.UC_ARM64_REG_X0 + i) for i in range(4)]
        rc = 0
        if address == GM:
            if a in self.media:
                cpu.mem_write(b, struct.pack("<Q", a + 1))
            else:
                rc = 1
        elif address == OPEN:
            if self.file is None:
                rc = 1
            else:
                self.opens += 1
                self.pos = 0
                cpu.mem_write(b, struct.pack("<Q", 42))
        elif address == SIZE:
            cpu.mem_write(b, struct.pack("<Q", len(self.file)))
        elif address == READ:
            if self.pos == self.read_error_at:
                rc = 1  # a full byte count must not mask a DFS error
            if self.entries:
                self.assertTrue(sl.STACK_TOP_VA <= b < b + n <= sl.STATE_VA + 0xA000)
            if self.fail_at == self.pos:
                n //= 2
            chunk = self.file[self.pos:self.pos + n]
            cpu.mem_write(b, chunk)
            cpu.mem_write(got, struct.pack("<I", len(chunk)))
            self.pos += len(chunk)
        elif address == CLOSE:
            self.closes += 1
        elif address == CORE:
            self.entries += 1
            rc = self.entry_rc
        cpu.reg_write(reg.UC_ARM64_REG_X0, rc)
        cpu.reg_write(reg.UC_ARM64_REG_PC, cpu.reg_read(reg.UC_ARM64_REG_LR))

    def mount(self, drive=0, sp=SP, until=sl.RESUME_VA):
        self.cpu.mem_write(sp + 0x4C, struct.pack("<I", drive))
        self.cpu.mem_write(sp + 0x118, b"\x34\x12")
        self.cpu.reg_write(reg.UC_ARM64_REG_SP, sp)
        self.run_to(sl.LOADER_VA, until)
        if until == sl.RESUME_VA:
            self.assertEqual(self.cpu.reg_read(reg.UC_ARM64_REG_SP), sp)
            self.assertEqual(self.cpu.reg_read(reg.UC_ARM64_REG_X1), 0x1234)
            self.assertEqual(self.opens, self.closes)

    def run_to(self, start, end):
        self.cpu.emu_start(start, end, count=3000000)
        self.assertEqual(self.cpu.reg_read(reg.UC_ARM64_REG_PC), end)

    def test_contention_before_init_during_call_and_through_sp_restore(self):
        # Pause the owner, interleave a caller with a different RTOS stack,
        # then resume the owner. Both same-slot recursion and slot 2 must skip.
        writes = []

        def observe(cpu, access, address, size, value, user_data):
            writes.append((address, size, value, cpu.reg_read(reg.UC_ARM64_REG_SP)))

        lock = sl.STATE_VA + 12
        self.cpu.hook_add(uc.UC_HOOK_MEM_WRITE, observe, begin=lock, end=lock + 3)
        self.mount(until=sl.LOADER_VA + 0x74)
        for off, end in ((0x74, 0x88), (0x88, 0x8C), (0x8C, 0x94), (0x94, None)):
            self.assertNotEqual(self.state(12), 0)
            owner = self.cpu.context_save()
            before = self.cpu.mem_read(sl.STATE_VA, sl.STATE_SIZE)
            for drive in (0, 1):
                self.mount(drive, SP + 0x1000)
                self.assertEqual(self.cpu.mem_read(sl.STATE_VA, sl.STATE_SIZE), before)
            self.cpu.context_restore(owner)
            self.run_to(sl.LOADER_VA + off, sl.LOADER_VA + end if end else sl.RESUME_VA)
        self.assertEqual(self.cpu.reg_read(reg.UC_ARM64_REG_SP), SP)
        self.assertEqual((self.entries, self.state(12), self.state(16)), (1, 0, 1))
        self.assertEqual(writes, [(lock, 4, 0x5453444C, SP - 0xB0), (lock, 4, 0, SP - 0xB0)])

    def test_rejected_media_preserves_resident_then_valid_phase2(self):
        self.mount()
        # Mutable .data and BSS must survive even the successful re-entry.
        self.cpu.mem_write(CORE + len(PAYLOAD) - 4, b"live" * 17)
        before = self.cpu.mem_read(CORE, len(PAYLOAD) + 64)
        self.media.clear()
        self.mount()
        self.assertEqual(self.state(0x12C), 1)
        self.media.add(0)
        for file, fail_at, reason in (
            (None, None, 2), (b"bad", None, 4), (module(), 0, 4),
            (module(), 64 + 16384, 4), (b"BAD!" + module()[4:], None, 5),
            (module()[:-1] + b"!", None, 6), (module(entry=4), None, 8),
            (module(payload=PAYLOAD[::-1]), None, 8), (module(flags=0), None, 8),
        ):
            with self.subTest(reason=reason, fail_at=fail_at):
                self.file, self.fail_at = file, fail_at
                self.mount()
                self.assertEqual(self.state(0x12C), reason)
                self.assertEqual((self.state(8), self.state(12), self.state(24)), (1, 0, 0))
                self.assertEqual((self.entries, self.state(32), self.state(0x120)), (1, 1, 0))
                self.assertEqual(self.cpu.mem_read(CORE, len(before)), before)
        self.file = module()
        self.mount()
        self.assertEqual((self.entries, self.state(32), self.state(0x12C)), (2, 2, 0))
        self.assertEqual(self.cpu.mem_read(CORE, len(before)), before)

    def test_full_count_with_read_error_does_not_run_or_latch(self):
        self.mount()
        self.read_error_at = 64
        self.mount()
        self.assertEqual((self.entries, self.state(0x12C), self.state(24)), (1, 4, 0))
        self.read_error_at = None
        self.mount()
        self.assertEqual(self.entries, 2)

    def test_slot_filter_and_cold_retry(self):
        self.mount(2)
        self.assertEqual(self.state(0), 0xA5A5A5A5)
        self.media = {1}
        self.file = None
        self.mount()
        self.assertEqual((self.state(8), self.state(24)), (0, 2))
        self.file = module()
        self.mount(1)
        self.assertEqual(self.state(0x128), 1)
        self.mount(0)
        self.assertEqual(self.opens, 1)
        self.mount(1)
        self.assertEqual(self.entries, 2)

    def test_cold_crc_error_latches(self):
        self.file = module()[:-1] + b"!"
        self.mount()
        self.file = module()
        self.mount()
        self.assertEqual((self.entries, self.state(24), self.opens), (0, 6, 1))

    def test_module_failure_latches(self):
        self.entry_rc = 1
        self.mount()
        self.mount()
        self.assertEqual((self.entries, self.state(24), self.state(0x120)), (1, 7, 1))

    def test_playback_latches(self):
        self.cpu.mem_write(PLAYBACK, b"\x01")
        self.mount()
        self.cpu.mem_write(PLAYBACK, b"\0")
        self.mount()
        self.assertEqual((self.opens, self.state(24), self.state(12)), (0, 10, 0))

    def test_lost_reservation_rechecks_owner(self):
        self.mount(until=sl.LOADER_VA + 0x6C)
        # Another task wins after our LDAXR. STXR must fail and the retry
        # must see the tag without using or releasing the winner's stack.
        self.cpu.mem_write(sl.STATE_VA + 12, struct.pack("<I", 0x5453444C))
        before = self.cpu.mem_read(sl.STATE_VA, sl.STATE_SIZE)
        self.run_to(sl.LOADER_VA + 0x6C, sl.RESUME_VA)
        self.assertEqual(self.cpu.mem_read(sl.STATE_VA, sl.STATE_SIZE), before)
        self.assertEqual(self.cpu.reg_read(reg.UC_ARM64_REG_SP), SP)

    def test_bootguard_latches(self):
        self.media.clear()
        self.mount()
        self.cpu.mem_write(sl.STATE_VA + 0x120, struct.pack("<I", 2))
        self.media.add(0)
        self.mount()
        self.mount()
        self.assertEqual((self.opens, self.state(24), self.state(12)), (0, 11, 0))

    def test_live_core_list_failure_returns_before_reset(self):
        # Run the actual Core with a resident host API and runtime. The
        # first file read fails. No subsequent call may touch ledger or KV.
        self.mount()
        flat, total, symbols = lmod.compile_link(
            sl.LOADER_SRC.with_name("core_main.c"), CORE,
            require_symbol="mod_main", force_text_entry=True)
        cpu = self.cpu
        cpu.mem_write(CORE, flat.ljust(total, b"\0"))
        api = sl.STATE_VA + 0x1100
        cpu.mem_write(symbols["s_host_api"], struct.pack("<Q", api))
        cpu.mem_write(0x102A55000, b"S5CR")
        cpu.mem_write(0x102A40000, b"DKLG")
        cpu.mem_write(sl.STATE_VA + 12, struct.pack("<I", 0x5453444C))
        self.media.clear()
        before = cpu.mem_read(CORE, 0x60000)
        cpu.reg_write(reg.UC_ARM64_REG_X0, api)
        cpu.reg_write(reg.UC_ARM64_REG_LR, sl.RESUME_VA)
        self.run_to(symbols["mod_main"], sl.RESUME_VA)
        self.assertEqual(cpu.reg_read(reg.UC_ARM64_REG_X0), 0)
        self.assertEqual(cpu.mem_read(CORE, 0x60000), before)
