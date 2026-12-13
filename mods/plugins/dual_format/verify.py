"""QEMU fixture. Only disposable copies are attached for the destructive scenario."""
from pathlib import Path
import hashlib
import json
import time
import zlib

from .media import create, describe, snapshot


def manifest(tree):
    items = {}
    for path, data in sorted(tree.items()):
        if data is None:
            items[path] = None
            continue
        item = dict(size=len(data), crc32=f'{zlib.crc32(data):08x}',
                    sha256=hashlib.sha256(data).hexdigest())
        if path in ('/LUMIX/UD_A.BIN', '/LUMIX/UD_B.BIN'):
            item.update(generation=int.from_bytes(data[8:12], 'little'),
                        body_crc32=f'{zlib.crc32(data[:-4]):08x}')
        items[path] = item
    return items


def compare(expected, actual):
    assert expected.keys() == actual.keys(), expected.keys() ^ actual.keys()
    for name, data in expected.items():
        assert actual[name] == data, name
        if data is not None:
            assert zlib.crc32(data) == zlib.crc32(actual[name]), name
    for letter in 'AB':
        data = actual[f'/LUMIX/UD_{letter}.BIN']
        assert data.startswith(b'S5KV') and len(data) >= 16
        assert zlib.crc32(data[:-4]) == int.from_bytes(data[-4:], 'little')
    print(f'[DUALFMT] {len(actual)} entries byte-identical, CRC and both KV slots OK', flush=True)


class DualCards:
    # Translation evidence complements (but does not count) the two guest
    # callbacks. Keep instruction traces local to the test run.
    pcs = (0x11cf83db0, 0x11cf34a30, 0x11cf346a0, 0x11cf33ae0, 0x11cf33620,
           0x11cf325d0, 0x11cf32880, 0x11cf32a40, 0x11cf32750)

    def trace_args(self):
        return ['-D', str(self.trace), '-d', 'in_asm',
                '-dfilter', ','.join(f'{pc:#x}+4' for pc in self.pcs)]

    def __init__(self, source: Path, out: Path, emulator: Path, scenario="dual-format", media="fat32-fat32"):
        if not __debug__:
            raise RuntimeError('Dual-format verification requires Python assertions')
        if not source.is_file():
            raise ValueError('Expected a regular FAT32 or exFAT image')
        folder = out / 'dual'
        folder.mkdir()  # refuse to reuse any previous experiment
        self.trace = folder / 'dfs.trace'
        self.a, self.b = folder / 'one.raw', folder / 'two.raw'
        # workflow.h INVENTORY / COPY. Both must stop before either submission.
        self.refusal = {'dual-format-existing': 4, 'dual-format-longname': 3}.get(scenario)
        self.kinds = media.split('-')
        self.original = snapshot(source)[1]
        extra = {'/LUMIX/EXTRA': None, '/LUMIX/EXTRA/EMPTY': None,
                 '/LUMIX/EXTRA/BLANK': b'', '/LUMIX/EXTRA/CHUNKS.DAT': bytes(range(256))*257}
        if 'exfat' in self.kinds:
            extra['/LUMIX/EXTRA/CROSS.DAT'] = bytes(range(256))*1025 + b'!'
        if scenario == 'dual-format-longname':
            extra['/LUMIX/EXTRA/TOOLONGNAME.DAT'] = b'keep on slot 1'
        if self.original.keys() & extra.keys():
            raise ValueError('test fixture requires an unused /LUMIX/EXTRA')
        self.original.update(extra)
        self.other = {'/LUMIX': None, '/LUMIX/KEEP.TXT': b'two.raw'} if scenario == 'dual-format-existing' else {}
        for card, kind, tree in zip((self.a, self.b), self.kinds, (self.original, self.other)):
            create(card, kind, emulator, {**tree, '/ERASE.ME': card.name.encode()})
            roots, actual = snapshot(card)
            assert 'ERASE.ME' in roots and actual == tree, card
        compare(self.original, snapshot(self.a)[1])
        self.report = {'input': manifest(self.original)}
        self.record('before')
        self.backup_seen = False

    def record(self, stage):
        volumes = [describe(card) for card in (self.a, self.b)]
        print('[DUALFMT]', stage, volumes, flush=True)
        self.report[stage] = volumes
        (self.a.parent / 'report.json').write_text(json.dumps(self.report, indent=2) + '\n')
        assert [v['fs'] for v in volumes] == self.kinds, volumes
        for volume in volumes:
            ex = volume['fs'] == 'exfat'
            assert volume['size'] == (64 if ex else 4) << 30
            assert volume['cluster'] == (131072 if ex else 32768)
            if stage == 'after' and not self.refusal:
                assert volume['label'] == 'LUMIX' and 'DCIM/' in volume['root'], volume
                if ex:
                    assert volume['upcase'] == 5836, volume

    def exercise(self, probe):
        cam = probe.cam
        ledger = 0x402A40000
        counts = cam.words(ledger + 12, 3)
        extra = int('/LUMIX/MODS/LUTPLUS.LMD' in self.original)
        assert counts == [8+extra, 8+extra, 0], (counts, cam.words(0x402900000, 12))
        rec = ledger + 0x130 + 7 * 48
        assert b''.join(w.to_bytes(4, 'little') for w in cam.words(rec, 3)) == b'DUALFMT.LMD\0'
        block = self.original['/LUMIX/MODS/DUALFMT.LMD'][64:]
        assert block.count(b'DFM1') == 1
        diag = 0x400000000 + cam.words(rec+16, 1)[0] + block.index(b'DFM1')
        before = cam.words(diag, 17)
        assert before[:2] == [0x314d4644, 0]
        assert probe.rows[3] == 5
        probe.tab(3)
        probe.press('up')
        probe.expect(3, 0, 4, 1)
        probe.shot('dual-entry')
        probe.press('ret')
        page = probe.MOUNT + 8 + extra
        probe.expect(3, page, 0, 1)
        probe.shot('dual-warning')
        baseline = snapshot(self.a)[1]
        # Normal cold boot writes the Core log and synchronizes guarded settings.
        # Freeze ALL files, including these three, before testing Cancel.
        assert self.original.keys() == baseline.keys()
        for name in self.original:
            if name not in ('/LUMIX/CORE.LOG', '/LUMIX/UD_A.BIN', '/LUMIX/UD_B.BIN'):
                assert self.original[name] == baseline[name], name
        probe.open_picker(3, page, 0, 0)
        probe.press('ret')
        probe.expect(3, page, 0, 1, 0)
        assert cam.words(diag, 17) == before
        probe.open_picker(3, page, 0, 0)
        probe.press('down')
        probe.expect(3, page, 0, 1, 1, 1)
        probe.shot('dual-confirm')
        roots, self.expected = snapshot(self.a)
        assert 'ERASE.ME' in roots and 'ERASE.ME' in snapshot(self.b)[0]
        compare(baseline, self.expected)
        self.report['confirmed'] = manifest(self.expected)
        probe.menu.tap('ret')  # never replay the destructive press
        deadline = time.monotonic() + 150
        last = 0
        while time.monotonic() < deadline:
            state = cam.words(diag, 17)
            phase = state[1]
            if self.refusal:
                assert state[5:8] == [0, 0, 0] and state[8:12] == before[8:12], state
                if phase == 9:
                    assert state[2] == self.refusal and state[3] == 0, state
                    self.report['status'] = state
                    time.sleep(1)
                    probe.shot('dual-stopped')
                    return
            if phase != last:
                print('[DUALFMT]', state, flush=True)
                assert phase < 9 and phase > last, state
                last = phase
            if phase in (4, 5, 6) and not self.backup_seen:
                root, backup = snapshot(self.b)
                assert 'ERASE.ME' in root
                compare(self.expected, backup)
                self.report['backup'] = manifest(backup)
                self.backup_seen = True
                probe.shot('dual-backup')
            if phase == 8:
                assert state[2] == 0 and state[5:8] == [2, 2, 2] and self.backup_seen
                assert state[8:12] == [n+1 for n in before[8:12]]
                self.report['status'] = state
                time.sleep(4)  # allow camera-created PRIVATE files to settle
                probe.shot('dual-complete')
                return
            time.sleep(0.1)
        raise AssertionError(('Dual format timed out', state))

    def verify(self):
        first, tree = snapshot(self.a)
        second, empty = snapshot(self.b)
        self.report['final'] = manifest(tree)
        trace = self.trace.read_text()
        translated = [hex(pc) for pc in self.pcs if f'{pc:#x}:' in trace]
        self.report['translated'] = translated
        self.record('after')
        print('[DUALFMT] translated', translated, flush=True)
        if self.refusal:
            assert all(hex(pc) not in translated for pc in self.pcs[:2])
            assert [v['label'] for v in self.report['before']] == [v['label'] for v in self.report['after']]
            assert 'ERASE.ME' in first & second
            assert empty == self.other
            compare(self.expected, tree)
            print('[DUALFMT] Stopped with error', self.refusal, 'zero submissions, both markers intact')
            return
        assert len(translated) == len(self.pcs), translated
        assert 'ERASE.ME' not in first | second and 'LUMIX' not in second and not empty
        compare(self.expected, tree)
        print('[DUALFMT] Both markers gone, card 2 has no LUMIX, full round trip passed', flush=True)
