#!/usr/bin/env python3
"""解析 rfs2（/mnt/rfs2，即 /usr/pvc 所在）的 squashfs 4.0 表。
输入：research/artifacts/ram/rfs2_tables.bin（从物理 0x028C5684 = slram1+0x1225684 起 35,692 B）
"""
import struct, sys

DUMP_BASE = 0x1225684
INODE_TABLE = 0x1225685
DIR_TABLE = 0x1229F47
ROOT_REF = 0x4004089C
INODE_COUNT = 544
BLOCK = 131072
TYPES = {1:'dir',2:'file',3:'symlink',4:'blk',5:'chr',6:'fifo',7:'sock',
         8:'dir',9:'file',10:'symlink',11:'blk',12:'chr',13:'fifo',14:'sock'}

def load(p):
    return open(p,'rb').read()

def blocks_from(dump, fs_off):
    i = fs_off - DUMP_BASE
    if i < 0: raise SystemExit("偏移不在 dump 内")
    raw = dump[i:]; out=[]; p=0
    while p+2 <= len(raw):
        h = struct.unpack_from('<H', raw, p)[0]
        n = h & 0x7FFF
        d = raw[p+2:p+2+n]
        if len(d) < n: break
        out.append((p, d)); p += 2+n
    return out

class Stream:
    def __init__(self, blocks): self.b=blocks; self.map={o:i for i,(o,_) in enumerate(blocks)}
    def read(self, ref, n):
        blk = (ref>>16)&0xFFFF; off = ref & 0xFFFF
        i = self.map.get(blk)
        if i is None: return b''
        out = self.b[i][1][off:]
        j = i+1
        while len(out) < n and j < len(self.b):
            out += self.b[j][1]; j += 1
        return out[:n]

def parse_inodes(dump):
    blocks = blocks_from(dump, INODE_TABLE)
    cat = b''.join(d for _, d in blocks)
    starts = []; pos = 0
    for blk_off, d in blocks:
        starts.append((pos, blk_off)); pos += len(d)
    def ref_of(pos):
        for i in range(len(starts)-1, -1, -1):
            base, blk_off = starts[i]
            if pos >= base:
                return (blk_off, pos - base)
        return (0, 0)
    inodes={}; byref={}; n=0; pos=0
    while n < INODE_COUNT and pos+16 <= len(cat):
        t, mode, uid, guid, mtime, inum = struct.unpack_from('<HHHHII', cat, pos)
        if t not in TYPES: raise SystemExit(f"pos={pos} 未知 inode 类型 {t}")
        blk_off, off_in = ref_of(pos)
        r = dict(type=TYPES[t], mode=mode, inum=inum, blk=blk_off, off=off_in)
        if t == 1:
            sb, nl, fs, o, par = struct.unpack_from('<IIHHI', cat, pos+16)
            r.update(start=sb, doff=o, size=fs); pos += 32
        elif t == 2:
            sb, fr, fo, fs = struct.unpack_from('<IIII', cat, pos+16)
            nb = fs//BLOCK if fr != 0xFFFFFFFF else (fs+BLOCK-1)//BLOCK
            r.update(start=sb, frag=fr, frag_off=fo, size=fs,
                     blocks=list(struct.unpack_from('<%dI'%nb, cat, pos+32)) if nb else [])
            pos += 32 + 4*nb
        elif t == 3:
            nl, ts = struct.unpack_from('<II', cat, pos+16)
            r.update(target=cat[pos+24:pos+24+ts].decode('utf-8','replace'), size=ts); pos += 24+ts
        elif t in (4,5,6,7):
            nl, rdev = struct.unpack_from('<II', cat, pos+16); r.update(rdev=rdev); pos += 24
        elif t == 8:
            nl, fs, sb, par, ic, o, xa = struct.unpack_from('<IIIIHHI', cat, pos+16)
            r.update(start=sb, doff=o, size=fs); pos += 40
        elif t == 9:
            sb, fr, fo, fs, nl, xa = struct.unpack_from('<IIIIII', cat, pos+16)
            nb = fs//BLOCK if fr != 0xFFFFFFFF else (fs+BLOCK-1)//BLOCK
            r.update(start=sb, frag=fr, frag_off=fo, size=fs,
                     blocks=list(struct.unpack_from('<%dI'%nb, cat, pos+40)) if nb else [])
            pos += 40 + 4*nb
        elif t == 10:
            nl, ts = struct.unpack_from('<II', cat, pos+16)
            r.update(target=cat[pos+24:pos+24+ts].decode('utf-8','replace'), size=ts); pos += 24+ts
        else:
            pos += 16
        inodes[inum]=r; byref[(blk_off, off_in)] = r; n+=1
    return inodes, byref, blocks

def walk(dump, byref, inodes, root, prefix='', out=None, depth=0):
    if out is None: out=[]
    if depth > 24: return out
    dblocks = blocks_from(dump, DIR_TABLE)
    st = Stream(dblocks)
    pos = (root['start']<<16) | root['doff']
    left = root['size'] - 3
    while left > 0:
        hdr = st.read(pos, 12)
        if len(hdr) < 12: break
        count, sblk, base_inum = struct.unpack('<III', hdr)
        count += 1
        left -= 12
        p = ((pos>>16)<<16) | ((pos & 0xFFFF) + 12)
        for _ in range(count):
            e = st.read(p, 8)
            if len(e) < 8: break
            eoff, idelta, etype, nsz = struct.unpack('<HhHH', e)
            name = st.read(p+8, nsz+1).decode('utf-8','replace')
            p = ((p>>16)<<16) | ((p & 0xFFFF) + 8 + nsz + 1)
            left -= 8 + nsz + 1
            child = byref.get((sblk, eoff))
            full = (prefix + '/' + name) if prefix else name
            out.append(dict(name=full, type=etype, rec=child))
            if child and child['type'] == 'dir':
                walk(dump, byref, inodes, child, full, out, depth+1)
        pos = p
    return out

if __name__ == '__main__':
    dump = load(sys.argv[1] if len(sys.argv) > 1 else 'research/artifacts/ram/rfs2_tables.bin')
    inodes, byref, _ = parse_inodes(dump)
    print(f"inode: {len(inodes)} 项")
    from collections import Counter
    print("类型:", dict(Counter(r['type'] for r in inodes.values())))
    root = byref.get(((ROOT_REF>>16)&0xFFFF, ROOT_REF & 0xFFFF))
    if not root:
        cand=[r for r in inodes.values() if r['type']=='dir']
        root=min(cand, key=lambda r: r['inum']) if cand else None
    print("root:", root and (root['type'], root['inum'], hex(root['start']), root['doff'], root['size']))
    ents = walk(dump, byref, inodes, root)
    with open('research/artifacts/ram/rfs2_listing.txt','w') as f:
        for e in ents:
            r=e['rec']; sz=r.get('size') if r else None
            t=TYPES.get(e['type'], f'?{e["type"]}')
            f.write(f"{t:8} {str(sz if sz is not None else ''):>9} {e['name']}" + (f" -> {r['target']}" if r and r.get('target') else "") + "\n")
    print(f"目录项 {len(ents)} → research/artifacts/ram/rfs2_listing.txt")
    for e in ents[:50]:
        r=e['rec']
        print(f"  {TYPES.get(e['type'],e['type']):8} {str(r.get('size','') if r else ''):>9} {e['name']}")
