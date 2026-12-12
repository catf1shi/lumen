#!/usr/bin/env python3
"""从 rfs2 提取文件：把 dump 出来的 LZO 压缩块解压重组。

用法：
  python3 tools/re/rfs2_extract.py psm research/artifacts/ram/rfs2_psm.bin out.bin
  python3 tools/re/rfs2_extract.py link research/artifacts/ram/rfs2_link.bin out.bin
需要：python3 -c "import lzo"（brew install lzo + pip install python-lzo）
"""
import ctypes as C, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.re.squashfs_rfs2 import load, parse_inodes, walk, ROOT_REF, BLOCK

LZO_LIB = "/opt/homebrew/lib/liblzo2.dylib"   # brew install lzo
_lib = C.CDLL(LZO_LIB)
_lib.lzo1x_decompress_safe.argtypes = [C.c_char_p, C.c_size_t, C.c_void_p,
                                       C.POINTER(C.c_size_t), C.c_void_p]
_lib.lzo1x_decompress_safe.restype = C.c_int

def lzo1x_decompress(src, out_len):
    """squashfs 用的是裸 LZO1X 流，不是 lzop 封装。
    注意：python-lzo 的 lzo.decompress() 认 lzop 头，在这里会报 invalid header。"""
    dst = (C.c_ubyte * max(out_len, 131072))()
    n = C.c_size_t(out_len)
    rc = _lib.lzo1x_decompress_safe(src, len(src), dst, C.byref(n), None)
    if rc != 0:
        raise RuntimeError(f"lzo1x_decompress_safe rc={rc}")
    return bytes(dst[:n.value])

def file_info(dump, name):
    inodes, byref, _ = parse_inodes(dump)
    root = byref.get(((ROOT_REF >> 16) & 0xFFFF, ROOT_REF & 0xFFFF))
    if not root:
        root = min((r for r in inodes.values() if r['type'] == 'dir'), key=lambda r: r['inum'])
    for e in walk(dump, byref, inodes, root):
        if e['name'].split('/')[-1] == name and e['type'] == 2:
            return e['rec']
    raise SystemExit(f"找不到 {name}")

def extract(rec, blob):
    """按 inode 的块表解压组装"""
    if rec.get('frag', 0xFFFFFFFF) != 0xFFFFFFFF:
        raise SystemExit("该文件在 fragment 里，需要 fragment 表（暂不支持）")
    out = bytearray()
    off = 0
    for i, b in enumerate(rec['blocks']):
        sz = b & 0xFFFFFF
        comp = not (b & 0x1000000)
        chunk = blob[off:off+sz]
        off += sz
        if len(chunk) < sz:
            print(f"  块{i}: 数据不足（{len(chunk)}/{sz}）", file=sys.stderr)
            break
        want = min(BLOCK, rec['size'] - len(out))
        if comp:
            data = lzo1x_decompress(chunk, want)
        else:
            data = chunk
        if len(data) != want:
            print(f"  块{i}: 解压 {len(data)} B，预期 {want} B", file=sys.stderr)
        out += data[:want]
    return bytes(out)

if __name__ == '__main__':
    name, blob_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    tables = load('research/artifacts/ram/rfs2_tables.bin')
    rec = file_info(tables, name)
    blob = load(blob_path)
    print(f"{name}: inode={rec['inum']} size={rec['size']} blocks={len(rec['blocks'])} "
          f"需压缩数据={sum(b & 0xFFFFFF for b in rec['blocks'])} B，已有 {len(blob)} B")
    data = extract(rec, blob)
    open(out_path, 'wb').write(data)
    print(f"输出 {len(data)} B → {out_path}")
    if data[:4] == b'\x7fELF':
        print("✅ ELF 有效")
    else:
        print(f"⚠ 头部: {data[:8].hex(' ')}")
