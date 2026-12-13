"""Q-bound English V3.7 fixture, Film/Amber and Studio/Azure at slot 1."""
import struct
import time

TITLE = 0x41609E6B4
DENSITY = 0x41608E868


def snapshot(cam):
    return (cam.words(TITLE-8, 39*0x308//4), cam.words(0x40F817C00, 21),
            cam.words(0x40F8200D8, 2), cam.words(0x40F820104, 4))


def check_shutdown(cam, before):
    after = snapshot(cam)
    assert before == after, [i for i in range(len(before)) if before[i] != after[i]]
    print('[LUT] Stock titles and sampled OW fields restored', flush=True)


def exercise(probe, tap, shot, swap_only=False, names_only=False):
    cam, out = probe.cam, probe.out
    page = probe.MOUNT + 6
    before = snapshot(cam)
    bridge = struct.pack('<3I', *cam.words(0x402A40000+0x130+9*48, 3)).startswith(b'LUTKEY.LMD\0')

    def layers():
        on, pair = cam.words(0x41608E7A4, 2)
        return on >> 16, pair & 65535

    def focus(target):
        for _ in range(6):
            row = cam.words(0x4160917BC, 1)[0] & 65535
            if row == target and cam.osd()[2] == 4100:
                return
            order = [0x14, 0x16, 0x15, 0x17]
            if cam.osd()[2] == 4099:
                native('up')
            elif row in order:
                native('up' if order.index(row) > order.index(target) else 'down')
            else:
                native('down')
        raise AssertionError(('LUT focus', row, target))
    rec = 0x402A40000 + 0x130 + 8*48
    addr = 0x400000000 + cam.words(rec+16, 1)[0]
    size = cam.words(rec+24, 1)[0]
    assert 0 < size <= 0x10000
    words = (size + 3)//4
    module = struct.pack(f'<{words}I', *cam.words(addr, words))
    diag = addr + module.index(b'PLUSLUT1')

    def native(*keys):
        for key in keys:
            tap(cam, out, key, 0.05 if key in ('up','down','right','left') else 0.09, 1, 3)

    def enter():
        probe.tab(1)
        if probe.state()[2] == 0:
            probe.press('down', 'down')
        probe.expect(1, 0, 2, 1)
        probe.shot('lut-shoot')
        for _ in range(4):
            if probe.state()[1]:
                break
            probe.expect(1, 0, 2, 1)
            probe.press('ret')
        probe.expect(1, page, 0, 1)

    def density():
        return cam.words(DENSITY, 1)[0] >> 16 & 255

    def select(old, new, name, opacity):
        probe.open_picker(1, page, 0, old)
        if old == 0:
            probe.shot('lut-picker-'+name)
        probe.press(*(['down' if old < new else 'up']*abs(new-old)))
        for _ in range(4):
            if not probe.state()[4]:
                break
            probe.expect(1, page, 0, 1, 1, new)
            probe.press('ret')
        probe.expect(1, page, 0, 1, 0)
        probe.shot('lut-'+name)
        title = struct.pack('<16I', *cam.words(TITLE, 16)).decode('utf-16-le').split('\0')[0]
        print('[LUT]', name, title, density(), cam.words(diag, 8), flush=True)
        if new:
            assert title == ('Amber' if new == 1 else 'Azure')
            assert density() == opacity
        else:
            assert snapshot(cam)[0] == before[0]

    enter()
    if names_only:
        print('[LUT] stock headers', [hex(before[0][j*194+1]) for j in range(5)])
        probe.shot('names-stock')
        probe.press('up')
        probe.expect(1, page, 41, 1)
        probe.shot('names-set39')
        probe.press('down')
        select(0, 1, 'names-list1', 100)
        first = snapshot(cam)
        probe.press('down', 'down', 'down', 'down', 'down', 'down')
        probe.expect(1, page, 7, 1)
        probe.shot('names-scroll')
        probe.press('ret', 'right')
        probe.expect(1, page, 7, 1, 0)
        assert snapshot(cam) == first
        probe.press(*(['up'] * 6))
        select(1, 2, 'names-list2', 100)
        select(2, 0, 'names-restored', None)
        assert snapshot(cam) == before
        probe.press('tab')
        return
    if swap_only:
        def verify_rt(expected):
            rt = cam.words(0x41608E830, 1)[0] & 65535
            print('[LUT] Bank RT selection', hex(rt), flush=True)
            assert rt == (expected << 8 | 1)
        verify_rt(4)
        select(1, 2, 'rt-studio', 100)
        verify_rt(2)
        select(2, 1, 'rt-film', 90)
        verify_rt(4)
        assert snapshot(cam)[1:] == before[1:]
        probe.press('tab')
        return
    select(0, 1, 'film', 100)
    probe.press('tab')
    from camera_menu import Screen, ITEMS
    native('v')
    time.sleep(2)
    native('ret', 'left', 'left', 'up', 'up', 'right', 'right')
    for _ in range(18):
        ppm = out / 'lut-focus.ppm'
        cam.command('screendump', filename=str(ppm), format='ppm')
        scr = Screen(ppm.read_bytes().split(b'\n255\n', 1)[1])
        row = scr.highlight(237, ITEMS)
        cat = scr.highlight(12, (85, 165, 242, 320, 398, 475))
        if cat is not None:
            key = 'right' if cat == 1 else 'up'
        elif cam.osd()[2] != 4333:
            key = 'left' if row is not None else 'up'
        elif row == 1:
            break
        else:
            key = 'right' if row is None else 'down' if not row else 'up'
        native(key)
    shot(cam, out, 'lut-video-menu')
    native('ret')
    assert cam.osd()[2] == 4099
    for i in range(12):
        if 0x24 <= cam.words(0x41608D9EC, 1)[0] & 255 <= 0x27:
            break
        native('left' if cam.words(0x41608D9EC, 1)[0] & 255 == 0 else 'right')
    else:
        raise AssertionError('MY PHOTO STYLE unreachable')
    native('up', 'up', 'up')
    focus(0x14)
    shot(cam, out, 'lut-amber')
    assert cam.osd()[2] == 4100
    if bridge:
        # Only the missing LUT Select button is translated. Scroll and SET
        # use QEMU's standard MICON input and the OEM selector handles IDs.
        native('left')
        assert cam.osd()[2] == 0x408b
        native('right')
        shot(cam, out, 'lut-rose-preview')
        assert layers()[1] & 255 == 3
        native('d')
        shot(cam, out, 'lut-native-list')
        assert cam.osd()[2] == 0x4089
        native('ret')
        focus(0x14)
        shot(cam, out, 'lut-one-rose')
    focus(0x16)
    native('left')
    shot(cam, out, 'lut-opacity')
    assert 0 < density() < 100, density()
    saved = density()
    if bridge:
        focus(0x15)
        native('left')
        assert cam.osd()[2] == 0x408b
        native('right', 'right', 'ret')
        focus(0x15)
        shot(cam, out, 'lut-two-amber')
        assert layers() == (0x101, 0x203), layers()
        focus(0x17)
        native('left')
        shot(cam, out, 'lut-two-opacity')
        assert cam.words(DENSITY, 1)[0] >> 24 == 90
    native('ret', 'esc')
    assert cam.osd()[2] == 4097
    probe.press('tab')
    enter()
    select(1, 2, 'studio', 100)
    studio = cam.words(diag, 8)
    if bridge:
        assert layers() == (1, 0x2902), layers()
    select(2, 1, 'film-recalled', saved)
    film = cam.words(diag, 8)
    assert studio[3:6] == [2, 1, 17]
    if bridge:
        assert film[3:6] in ([1, 1, 17], [1, 2, 9])
        assert layers() == (0x101, 0x203), layers()
        assert cam.words(DENSITY, 1)[0] >> 24 == 90
    else:
        assert film[3:6] == [1, 1, 17]
    assert film[2] > studio[2] and film[6] != studio[6] and film[7]
    select(1, 0, 'stock', None)
    select(0, 1, 'film-again', saved)
    probe.press('tab')
    time.sleep(1)
    assert before[1:] == snapshot(cam)[1:]
    return before


def check_boot(cam, expected):
    name = struct.pack('<16I', *cam.words(TITLE, 16)).decode('utf-16-le').split('\0')[0]
    density = cam.words(DENSITY, 1)[0] >> 16 & 255
    print('[LUT] boot', name, density, flush=True)
    if expected == 'stock':
        assert name == 'Sample LUT1'
    else:
        assert name == 'Amber' and density == 90
        if expected == 'dual':
            on, pair = cam.words(0x41608E7A4, 2)
            densities = cam.words(DENSITY, 1)[0] >> 16
            print('[LUT] boot layers', hex(on >> 16), hex(pair & 65535), hex(densities))
            assert (on >> 16, pair & 65535, densities) == (0x101, 0x203, 0x5a5a)


def check_native(cam, out, expected, tap, shot):
    """Native REC Q fixture. No simulated assignment, style or LUT writes."""
    def key(k):
        tap(cam, out, k, 0.05 if k in ('right', 'down') else 0.09, 1, 3)

    def state(label, screen, selected=None):
        cursor = cam.words(0x4160917B8, 1)[0] >> 16
        live = cam.words(0x41608E830, 1)[0] & 65535
        ow = cam.words(0x40F8200D8, 2)
        print('[LUT]', label, 'osd', hex(cam.osd()[2]), 'cursor', cursor,
              'live', hex(live), 'OW', ow, flush=True)
        shot(cam, out, 'lut-'+label)
        assert cam.osd()[2] == screen
        if selected is not None:
            assert cursor == selected
        return live

    for _ in range(6):
        if cam.osd()[2] == 4097:
            break
        key('esc')
    assert cam.osd()[2] == 4097
    assert cam.words(0x41609256C, 1)[0] >> 16 == 0x133
    before = snapshot(cam)
    if expected == 'eject':
        assert before[0][2] == int.from_bytes('Am'.encode('utf-16le'), 'little')
        assert any(d['device'] == 'sd0' and d.get('inserted') for d in cam.command('query-block'))
        cam.command('eject', device='sd0', force=True)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if cam.words(TITLE, 1)[0] == int.from_bytes('Sa'.encode('utf-16le'), 'little'):
                break
            time.sleep(.1)
        after = snapshot(cam)
        assert after[0][2] == int.from_bytes('Sa'.encode('utf-16le'), 'little')
        assert before[1:] == after[1:]
        assert not any(d['device'] == 'sd0' and d.get('inserted') for d in cam.command('query-block'))
        print('[LUT] SD ejected, stock titles before any further input', flush=True)
        key('tab')
        if cam.osd()[2] == 0x7110:
            key('ret')
        state('ejected', 0x408B, 2)
        return
    key('tab')
    if expected == 'guard':
        assert before[2][0] >> 16 & 255 == 41
        state('user-choice', 0x408B, 41)
        key('d')
        state('user-library', 0x4089)
        assert snapshot(cam) == before
        return
    start = 2 if expected == 'fn' else 4
    assert state('fn-entry', 0x408B, start) == (start << 8 | 1)
    if expected == 'fn':
        key('right')
        state('rose-preview', 0x408B, 3)
        key('ret')
        assert state('rose-set', 4097) == 0x301
        key('tab')
        assert state('rose-recalled', 0x408B, 3) == 0x301
        key('d')
        state('fn-list', 0x4089, 3)
        key('down')
        state('copper-preview', 0x4089, 4)
        key('ret')
        assert state('copper-set', 4097) == 0x401
    else:
        key('ret')
    assert snapshot(cam)[1:] == before[1:]
