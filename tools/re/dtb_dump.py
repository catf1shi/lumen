#!/usr/bin/env python3
"""Minimal FDT (flattened device tree) dumper — no dtc needed."""
import struct, sys

def parse(path):
    d = open(path,'rb').read()
    assert struct.unpack_from('>I', d, 0)[0] == 0xd00dfeed, "not a DTB"
    totalsize, off_struct, off_strings, off_rsv, ver, lastcomp, bootcpu, size_strings, size_struct = \
        struct.unpack_from('>9I', d, 4)
    strings = d[off_strings:off_strings+size_strings]
    def s(off):
        e = strings.find(b'\x00', off)
        return strings[off:e].decode('utf-8','replace')
    i = off_struct
    path_stack = []
    out = []
    while True:
        tag, = struct.unpack_from('>I', d, i); i += 4
        if tag == 1:  # BEGIN_NODE
            e = d.index(b'\x00', i)
            name = d[i:e].decode('utf-8','replace')
            i = (e + 4) & ~3
            path_stack.append(name)
            out.append(('NODE', '/'.join(p for p in path_stack if p), None))
        elif tag == 2:  # END_NODE
            if path_stack: path_stack.pop()
        elif tag == 3:  # PROP
            ln, noff = struct.unpack_from('>II', d, i); i += 8
            val = d[i:i+ln]; i = (i + ln + 3) & ~3
            out.append(('PROP', '/'.join(p for p in path_stack if p), (s(noff), val)))
        elif tag == 4:  # NOP
            pass
        elif tag == 9:  # END
            break
        else:
            raise SystemExit(f"bad tag {tag} at {i-4:#x}")
    return out

if __name__ == '__main__':
    path = sys.argv[1]
    want = sys.argv[2] if len(sys.argv)>2 else None
    tree = parse(path)
    cur = None
    for kind, p, payload in tree:
        if kind == 'NODE':
            cur = p
            if want is None or want in p:
                print(f"\n[{p or '/'}]")
        else:
            name, val = payload
            if want is not None and want not in p: continue
            # pretty-print value
            if val and all(32 <= b < 127 or b == 0 for b in val) and len(val) > 0:
                txt = val.rstrip(b'\x00').decode('utf-8','replace')
                disp = f'"{txt}"'
                if len(disp) > 120: disp = disp[:117] + '..."'
            else:
                disp = val.hex()
                if len(disp) > 96: disp = disp[:93] + '...'
            print(f"    {name:<28} = {disp}")
