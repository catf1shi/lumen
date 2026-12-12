"""Shared S5M2 OpenVG fmt=11 vector glyph decoder/transformer/encoder."""
from __future__ import annotations

import struct

BASE_S1_06 = 0x11D3D6000
OSD_VA_BASE = 0x200000000
VA_DATA5 = 0x11FDD6000
GBASE5 = 0x507AF0

CMD_ARITY = {
    0x00: 0, 0x02: 2, 0x03: 2, 0x04: 2, 0x05: 2,
    0x06: 1, 0x07: 1, 0x08: 1, 0x09: 1,
    0x0A: 4, 0x0B: 4, 0x0C: 6, 0x0D: 6,
}


def decode_fmt11(pb1: bytes, data: bytes, gid: int):
    ptr, _ = struct.unpack_from("<QQ", pb1, GBASE5 + gid * 16)
    doff = ptr - VA_DATA5
    fmt, w, h, _, n_layers, _, layers_va = struct.unpack_from("<HHHHIIQ", data, doff)
    assert fmt == 11 and n_layers == 1
    ld_va = struct.unpack_from("<Q", data, layers_va - VA_DATA5)[0]
    color_id, pd_va = struct.unpack_from("<QQ", data, ld_va - VA_DATA5)
    num_cmds, cmds_va, coords_va = struct.unpack_from("<QQQ", data, pd_va - VA_DATA5)
    cmds = list(data[cmds_va - VA_DATA5 : cmds_va - VA_DATA5 + num_cmds])
    n_coords = sum(CMD_ARITY[c] for c in cmds)
    coords = list(struct.unpack_from(f"<{n_coords}f", data, coords_va - VA_DATA5))
    return w, h, color_id, cmds, coords


def split_subpaths(cmds, coords):
    subs = []
    cur_c, cur_v = [], []
    ci = 0
    x = y = sx = sy = 0.0
    xs, ys = [], []
    for c in cmds:
        k = CMD_ARITY[c]
        vals = coords[ci : ci + k]
        ci += k
        cur_c.append(c)
        cur_v.extend(vals)
        if c == 0x02:
            x, y = vals
            sx, sy = x, y
            xs.append(x)
            ys.append(y)
        elif c == 0x04:
            x, y = vals
            xs.append(x)
            ys.append(y)
        elif c == 0x06:
            x = vals[0]
            xs.append(x)
        elif c == 0x08:
            y = vals[0]
            ys.append(y)
        elif c == 0x0C:
            xs.extend([vals[0], vals[2], vals[4]])
            ys.extend([vals[1], vals[3], vals[5]])
            x, y = vals[4], vals[5]
        elif c == 0x00:
            subs.append((cur_c, cur_v, (min(xs), min(ys), max(xs), max(ys))))
            cur_c, cur_v, xs, ys = [], [], [], []
            x, y = sx, sy
        else:
            raise NotImplementedError(hex(c))
    return subs


def transform_subpath(sc, sv, sx, tx, sy, ty):
    out_v = []
    ci = 0
    for c in sc:
        k = CMD_ARITY[c]
        vals = sv[ci : ci + k]
        ci += k
        if c in (0x02, 0x04):
            out_v.extend([vals[0] * sx + tx, vals[1] * sy + ty])
        elif c == 0x06:
            out_v.append(vals[0] * sx + tx)
        elif c == 0x08:
            out_v.append(vals[0] * sy + ty)
        elif c == 0x0C:
            out_v.extend([
                vals[0] * sx + tx, vals[1] * sy + ty,
                vals[2] * sx + tx, vals[3] * sy + ty,
                vals[4] * sx + tx, vals[5] * sy + ty,
            ])
    return sc, out_v


def encode_fmt11(base_off: int, w: int, h: int, color_id: int, cmds, coords):
    buf = bytearray(24)
    cmds_off = base_off + 24
    buf.extend(bytes(cmds))
    while (base_off + len(buf)) % 8 != 0:
        buf.append(0)
    coords_off = base_off + len(buf)
    buf.extend(struct.pack(f"<{len(coords)}f", *coords))
    while (base_off + len(buf)) % 8 != 0:
        buf.append(0)
    pd_off = base_off + len(buf)
    buf.extend(struct.pack("<QQQ", len(cmds), VA_DATA5 + cmds_off, VA_DATA5 + coords_off))
    ld_off = base_off + len(buf)
    buf.extend(struct.pack("<QQ", color_id, VA_DATA5 + pd_off))
    layers_off = base_off + len(buf)
    buf.extend(struct.pack("<Q", VA_DATA5 + ld_off))
    meta_off = base_off + len(buf)
    buf.extend(struct.pack("<Q", 0))
    struct.pack_into("<HHHHIIQ", buf, 0, 11, w, h, 0, 1, 0, VA_DATA5 + layers_off)
    return bytes(buf), meta_off
