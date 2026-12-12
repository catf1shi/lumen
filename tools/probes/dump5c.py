#!/usr/bin/env python3
"""用 0x5C 块读命令 dump 32 位地址空间（每块 1 KiB，实测约 537 KB/s）"""
import sys, struct, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ram_read as R

def main():
    if len(sys.argv) < 4:
        print("用法: dump5c.py <起始地址> <长度> <输出文件>"); return 1
    start = int(sys.argv[1], 0); length = int(sys.argv[2], 0); out_path = sys.argv[3]
    R.READ_DELAY = 0.002
    s = R.Svc(); s.drain()
    def ck(f): return sum(f[1:-2]) & 0xFF
    def blk(addr):
        f = bytearray(1030); f[0] = 1; f[2] = 0xFF; f[3] = 0x5C
        struct.pack_into('<I', f, 4, addr); struct.pack_into('<I', f, 8, addr + 1024)
        f[1028] = ck(f); f[1029] = 0
        s._ctrl(0); s._wr(bytes(f)); s._ctrl(1)
        rc, k = s._rd(1, 300)
        if len(k) != 1: return None
        s._ctrl(1); rx = s._rd(1030, 1500)[1]
        return rx[4:1028] if len(rx) == 1030 else None
    buf = bytearray(); t0 = time.time(); n = length // 1024
    for i in range(n):
        d = blk(start + i * 1024)
        if d is None:
            print(f"失败 @+0x{i*1024:x}（已存 {len(buf)} B）"); break
        buf += d
        if (i + 1) % 64 == 0 or i == n - 1:
            el = time.time() - t0
            print(f"  {len(buf)/1024:8.0f} KB / {length/1024:.0f} KB  {100*len(buf)/length:5.1f}%  {len(buf)/el/1024:6.0f} KB/s", flush=True)
    open(out_path, 'wb').write(bytes(buf))
    print(f"完成：{len(buf)} B → {out_path}")
    s._close_handle()
    return 0

if __name__ == '__main__':
    sys.exit(main())
