import sys, time, struct
sys.path.insert(0, "/tmp")
from svc import lib, C, DevDesc
CLS={0x08:16,0x01:1030,0x10:262,0x05:106}
h=None; ctx=C.c_void_p(); lib.libusb_init(C.byref(ctx))
lst=C.POINTER(C.c_void_p)(); n=lib.libusb_get_device_list(ctx,C.byref(lst))
for i in range(n):
    d=DevDesc(); lib.libusb_get_device_descriptor(lst[i],C.byref(d))
    if d.idVendor==0x04DA and d.idProduct==0x2370: h=lst[i]
if not h: print("不在"); sys.exit(1)
hd=C.c_void_p(); lib.libusb_open(h,C.byref(hd)); lib.libusb_set_auto_detach_kernel_driver(hd,1)
lib.libusb_claim_interface(hd,0)
def ctrl(i): return lib.libusb_control_transfer(hd,0x40,0x00,0,i,None,0,2000)
def rd(n,tmo=400):
    b=(C.c_ubyte*n)(); g=C.c_int()
    rc=lib.libusb_bulk_transfer(hd,0x81,b,n,C.byref(g),tmo)
    return rc, bytes(b[:g.value])
def wr(d,tmo=800):
    b=(C.c_ubyte*len(d)).from_buffer_copy(d); g=C.c_int()
    return lib.libusb_bulk_transfer(hd,0x01,b,len(d),C.byref(g),tmo)
def chk(f):
    f[14]=sum(f[1:14])&0xFF; f[15]=0; return bytes(f)
def f75(idx):
    f=bytearray(16); f[0]=8; f[2]=0xFF; f[3]=0x75
    f[4:8]=struct.pack("<I",idx); return chk(f)
def drain():
    for _ in range(8):
        ctrl(1); rc,rx=rd(4096,100)
        if rc!=0: break
# 基线
drain()
b=bytearray(1030); b[0],b[1],b[2],b[3]=1,0,0xFF,0x5C
b[4:8]=(0).to_bytes(4,'little'); b[8:12]=(1024).to_bytes(4,'little'); b[1028]=sum(b[1:1028])&0xFF
ctrl(0); wr(bytes(b)); time.sleep(0.02); ctrl(1); rc,k=rd(1); ctrl(1); rc,rx=rd(1030)
print("基线:", "ok" if k==b"\x01" else "FAIL")
IDX=0x01B80000
def variant(name, fn, n=200):
    t0=time.time(); ok=0
    for i in range(n):
        r=fn(IDX+i)
        if r is None: print(f"  {name:26}: 第{i}次失败"); break
        ok+=1
    dt=time.time()-t0
    if ok: print(f"  {name:26}: {ok/dt:7.0f} 次/s  {2*ok/dt:8.0f} B/s")
def A(idx):  # 当前最优
    ctrl(0)
    if wr(f75(idx))!=0: return None
    ctrl(1)
    for _ in range(30):
        rc,k=rd(1,30)
        if len(k)==1: break
    else: return None
    if k!=b"\x08": return None
    ctrl(1); rc,rx=rd(16,400)
    return rx if len(rx)==16 else None
def B(idx):  # 省掉第一次 ctrl(0)
    if wr(f75(idx))!=0: return None
    ctrl(1)
    for _ in range(30):
        rc,k=rd(1,30)
        if len(k)==1: break
    else: return None
    if k!=b"\x08": return None
    ctrl(1); rc,rx=rd(16,400)
    return rx if len(rx)==16 else None
def CC(idx):  # 省掉第二次 ctrl(1)
    ctrl(0)
    if wr(f75(idx))!=0: return None
    ctrl(1)
    for _ in range(30):
        rc,k=rd(1,30)
        if len(k)==1: break
    else: return None
    if k!=b"\x08": return None
    rc,rx=rd(16,400)
    return rx if len(rx)==16 else None
def DD(idx):  # 一次读 17 字节（类型+帧）
    ctrl(0)
    if wr(f75(idx))!=0: return None
    ctrl(1)
    for _ in range(30):
        rc,rx=rd(17,40)
        if len(rx)==17: break
    else: return None
    if rx[0]!=0x08: return None
    return rx[1:] if len(rx)==17 else None
for name,fn in (("A 标准(4传输)",A),("B 省 ctrl(0)",B),("C 省第二次 ctrl(1)",CC),("D 单次读17B",DD)):
    drain(); variant(name,fn)
