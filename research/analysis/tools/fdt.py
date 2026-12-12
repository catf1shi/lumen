"""Minimal flattened-device-tree (DTB) reader — no dtc needed.

usage: python3 work/periph/fdt.py artifacts/ram/pvc04v.dtb [path-substring]
"""
import struct, sys


def parse(path):
    d = open(path, 'rb').read()
    magic, tot, off_s, off_str, off_rsv = struct.unpack('>5I', d[:20])
    assert magic == 0xd00dfeed, hex(magic)
    p = off_s
    path = []
    nodes = []
    while True:
        tok, = struct.unpack_from('>I', d, p)
        p += 4
        if tok == 1:                                    # FDT_BEGIN_NODE
            e = d.index(b'\0', p)
            name = d[p:e].decode()
            p = (e + 4) & ~3
            path.append(name)
            nodes.append((list(path), {}))
        elif tok == 2:                                  # FDT_END_NODE
            path.pop()
        elif tok == 3:                                  # FDT_PROP
            ln, nameoff = struct.unpack_from('>II', d, p)
            p += 8
            val = d[p:p + ln]
            p = (p + ln + 3) & ~3
            e = d.index(b'\0', off_str + nameoff)
            nodes[-1][1][d[off_str + nameoff:e].decode()] = val
        elif tok == 4:                                  # FDT_NOP
            pass
        elif tok == 9:                                  # FDT_END
            break
        else:
            raise SystemExit(f"bad token {tok:#x} at {p - 4:#x}")
    return nodes


def u32s(b):
    return [struct.unpack('>I', b[i:i + 4])[0] for i in range(0, len(b) - 3, 4)]


def show(nodes, flt=None):
    for path, props in nodes:
        full = '/' + '/'.join(path[1:]) if len(path) > 1 else '/'
        if flt and flt not in full:
            continue
        if not props:
            continue
        print(full)
        for k, v in props.items():
            if k == 'reg':
                print(f"    reg           = {[hex(x) for x in u32s(v)]}")
            elif k == 'interrupts':
                print(f"    interrupts    = {u32s(v)}")
            elif k in ('compatible', 'status', 'clock-names', 'interrupt-names',
                       'label', 'model', 'device_type'):
                try:
                    print(f"    {k:13s} = {v.decode(errors='replace')!r}")
                except Exception:
                    print(f"    {k:13s} = {u32s(v)}")
            else:
                print(f"    {k:13s} = <{len(v)}B> {v[:16].hex()}"
                      f"{'...' if len(v) > 16 else ''}")
        print()


if __name__ == '__main__':
    show(parse(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None)
