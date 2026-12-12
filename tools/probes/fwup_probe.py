import sys, time, struct
sys.path.insert(0, "/tmp")
from svc import lib, C, DevDesc
RC={0x2001:"OK",0x2002:"GeneralError",0x2003:"SessionNotOpen",0x2005:"NotSupported",0x2006:"InvalidParameter",0x201D:"InvalidParam"}
ctx=C.c_void_p(); lib.libusb_init(C.byref(ctx))
lst=C.POINTER(C.c_void_p)(); n=lib.libusb_get_device_list(ctx,C.byref(lst))
dev=None
for i in range(n):
    d=DevDesc(); lib.libusb_get_device_descriptor(lst[i],C.byref(d))
    if d.idVendor==0x04DA: dev=lst[i]; PID=d.idProduct
if not dev: print("不在"); sys.exit(1)
hd=C.c_void_p(); lib.libusb_open(dev,C.byref(hd)); lib.libusb_set_auto_detach_kernel_driver(hd,1)
lib.libusb_claim_interface(hd,0)
def rd(ep,n,tmo=700):
    b=(C.c_ubyte*n)(); g=C.c_int()
    rc=lib.libusb_bulk_transfer(hd,ep,b,n,C.byref(g),tmo)
    return rc, bytes(b[:g.value])
def wr(d,tmo=2000):
    b=(C.c_ubyte*len(d)).from_buffer_copy(d); g=C.c_int()
    return lib.libusb_bulk_transfer(hd,0x01,b,len(d),C.byref(g),tmo)
TID=[1]
def rdcont(tmo=700):
    rc,rx=rd(0x81,65536,tmo)
    if rc!=0 or len(rx)<12: return None
    ln,typ=struct.unpack_from("<IH",rx,0)
    return (typ, rx[12:ln] if ln<=len(rx) else rx[12:], struct.unpack_from("<H",rx,6)[0])
def cmd(code,params=(),label="",data=None):
    tid=TID[0]; TID[0]+=1
    p=struct.pack("<IHHI",12+4*len(params),1,code,tid)+b"".join(struct.pack("<I",x&0xFFFFFFFF) for x in params)
    if wr(p)!=0: print(f"  {label:40}: OUT失败"); return None
    if data is not None: wr(struct.pack("<IHHI",12+len(data),2,code,tid)+data)
    c=rdcont(600); got=None
    if c and c[0]==2: got=c[1]; c=rdcont(1000)
    if not c: print(f"  {label:40}: 无响应"); return None
    print(f"  {label:40}: {c[2]:#06x} {RC.get(c[2],''):14}")
    return c[2]
SIZE=179207168; SETUP=0x00090013
cmd(0x1003); TID[0]=1
cmd(0x1002,(1,),label="OpenSession")
cmd(0x9102,(0x00010001,),label="LuxOpenSession",data=b"")
print("\n== 正确参数顺序（无数据阶段）==")
for params,desc in (((SETUP,SIZE),"setup,size"),((SETUP,SIZE,0),"setup,size,0")):
    r=cmd(0x9406,params,label=desc)
    time.sleep(0.3)
    rc,ev=rd(0x82,64,300)
    if rc==0 and ev: print(f"      事件: {ev.hex()}")
    if r==0x2001:
        print("      ✅✅ 相机接受 FWUP 请求！")
        break
