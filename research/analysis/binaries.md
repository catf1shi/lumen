# 应用层二进制攻击面：执行 / 持久化路径

> 结论日期：2026-11-29　|　范围：`artifacts/rfs2/bin/*`、`artifacts/rfs1/pvc/*`、以及同目录下**未 strip 的内核模块**
> 方法：**纯静态**。没有连接相机，没有运行任何目标二进制（架构 aarch64，本机无法执行）。
> 证据分级：**【已验证】** = 指令/表/字符串直接可见且语义闭环；**【强推断】** = 由多条独立静态证据收敛；
> 【**推测**】= 需要真机或缺失文件才能确认。

> **同批并行分析**（避免重复）：`analysis/fs.md`（rootfs 全量 + 配置注入点/持久化）、
> `analysis/psm.md`（psm 格式表与 RTOS 事件）、`analysis/rtos.md`（`0x4_1EE00000` 1 MiB RTOS 窗口）。
> 本文只负责**应用层二进制的执行/持久化原语**，与它们是互补关系。

---

## 0. 速览

| # | 路径 | 原语 | 门槛 | 等级 |
|---|---|---|---|---|
| A | `/dev/icc1..6` 写 8 B 头 + 载荷 | 任意 ICC 报文发往 RTOS 三核 | **节点 0666，无需 root** | 已验证 |
| B | `libiefwcpu` `CPU_Initialize` | 经 `/dev/mem` 写 `0x400100004+n` / `0x400102003` | root | 已验证 |
| C | `/dev/exmem` + `ioctl(0x7003)` | 物理内存读写 + **D-cache 刷新** | 节点 **0644 root:root** → 需 root | 已验证 |
| D | nwa ICC 事件 `0x5009` | root 进程代写任意物理地址 8 B → flush → freeze | 需能向 nwa 的 ICC 通道注入事件 | 已验证（代码）/ 推测（注入面） |
| E | `/tmp/unix_sockstream_nwa` | 512 B 事件网关（↔ RTOS） | unix socket 权限**待真机确认** | 已验证（协议）/ 推测（权限） |
| F | dfs `dfs_th` 请求 | 512 B 帧 `{0x12000,0}`，208 B 体，起 exec 线程 | socket 权限 | 已验证（格式）/ 推测（命令语义） |
| G | ua / ua_p2 SCSI | **只有标准 opcode，无厂商自定义** | — | 已验证 |
| H | 多处 `system("/etc/init.d/...")` | 多数是常量；`%s` 来自 `/tmp` 状态文件（psm 的 41 处未追完） | 需先有本地写 `/tmp` 能力 | 已验证/部分推测 |

**一句话**：真正"能执行代码"的入口不在这 35 个程序里，而在两条**内核/驱动级旁路**：
`/dev/icc*`（0666，可与 RTOS 对话）和 `/dev/exmem`（缓存刷新 ioctl，但 0644 需 root）。
应用层的价值是：**它们已经把这两个原语包装好了**（nwa 的 `0x5009` 就是"写物理内存+刷 cache"的完整实现）。

---

## 1. 方法与工具

```bash
# 架构确认（全部 aarch64 / Linux 4.19.124）
file artifacts/rfs2/bin/ua artifacts/rfs1/pvc/dfs artifacts/rfs1/pvc/libiefwcpu.so

# 符号（-D 对 aarch64 ELF 有效）
nm -D artifacts/rfs1/pvc/libiefwcpu.so
nm -D artifacts/rfs2/bin/ua

# 反汇编（Apple 自带 objdump 支持 elf64-littleaarch64）
objdump -d --start-address=0x126c --stop-address=0x147c artifacts/rfs1/pvc/libiefwcpu.so

# 重定位 / 指针表
/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump \
    -r --section=.rela.rodata artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko
```

**关键的非预期收获**：rfs1 里带着**未 strip 的 ICC/ICSM 内核模块**：

```
artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko   30,872 B  not stripped
artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuicsmdrv.ko  15,360 B  not stripped
```

它们把"用户态库在猜什么"变成了"驱动在做什么"，所以第 2、3 节的 ICC 部分是**源码级还原**，不是猜。
（`/dev/exmem` 的驱动**不在** rootfs 里，是内核内置 —— 这是第 9 节第一个要 dump 的东西。）

---

## 2. ICC 协议（问题 1）

### 2.1 设备节点与通道拓扑【已验证】

```
artifacts/rfs1_full.listing.txt:
  char 0 0o0666 0:0 /dev/icc0    ← 控制节点（open 时分配通道号）
  char 0 0o0666 0:0 /dev/icc1 … /dev/icc15
  char 0 0o0644 0:0 /dev/icsm
  char 0 0o0640 0:3 /dev/mem
```

`CPU_Icc_Open(u16 ch)` 实际做的事（`libiefwcpu.so:0x10f0`）：

```asm
; 1) open("/dev/icc0", O_RDWR)
; 2) ioctl(fd, 0xc0085c03, &{u16 ch_in; u32 out})   ← 向驱动"登记"通道
; 3) close
; 4) ch = out & 0xffff & ~0xc000                      ← 必须 1..6
; 5) snprintf("/dev/icc%d", ch); open(fd, O_RDWR)     ← 真正的数据 fd
```

所以：**`/dev/icc0` 是控制口，`/dev/icc1..6` 才是数据口**；`ch` 的高 2 位（bit14-15）是目标 CPU 号。

### 2.2 用户态写报文的确切格式【已验证】

`CPU_Icc_Write(fd, ch, buf, len, param)`（`0x126c`）：

```asm
0x130c: x0 = &stack_buf
0x1318: strh w1, [x0]        ; +0  u16: ch（bit14-15 = CPU，bit0-13 = 通道 1..6）
0x1324: str  w3, [x0, #4]    ; +4  u32: len（0..0x80，lib 里先检查）
0x1344: memcpy(x0+8, buf, len)
0x1378: ioctl(fd, 0x5c02, &param)     ; 写之前的"参数"（见 2.3）
0x13bc: write(fd, msg, len+8)
```

> ⚠️ **+2..+3 两个字节没有被初始化**（只 `strh` 了 +0，`str` 了 +4）。栈上垃圾会进报文。
> 驱动侧只读 `ldrh [buf]` 和 `ldr [buf+4]`，所以不影响功能，但说明**这份格式不是干净的协议定义**。

**消息结构（用户态视角）**

```
offset  size  field
0       2     dst = (cpu << 14) | channel(1..6)
2       2     padding（未初始化）
4       4     payload_len（驱动会把它向上对齐到 8）
8       N     payload
```

`CPU_Icc_Read(fd, buf, len, param)`（`0x147c`）：`ioctl(fd,0x5c01,&param)` 然后 `read(fd, buf, len)`
—— **读没有头，纯载荷**。数据来自驱动内部的 per-fd 队列，不是共享内存。

### 2.3 内核驱动 `iefwcpuiccdrv.ko` 的 ioctl 分发【已验证】

`fops` 表在 `.rodata+0x18`，6 个有效回调（read/write/poll/ioctl/open/release），
ioctl 处理函数 `0x1944` 的完整 switch：

| cmd | 语义（从代码还原） | 驱动侧动作 |
|---|---|---|
| `0x5c01` | 设置 **read 参数** | `copy_from_user(int)` → `state+4` |
| `0x5c02` | 设置 **write 参数** | `copy_from_user(int)` → `state+8` |
| `0xc0085c03` | **我在哪个 CPU 上** | in: `u16 ch`；out: `u32 (MPIDR&3 == ch>>14)` |
| `0x5c04` / `0x5c05` | 空操作 | `return 0` |
| 其它 | `-ENOTTY(-25)` | |

`write` 路径（`0x1bcc`）关键校验：

```c
dst = *(u16*)user_buf;
cpu = dst >> 14;  ch = dst & 0x3fff;
if (ch < 1 || ch > 6) return -EINVAL;
if (cpu == (MPIDR_EL1 & 3)) return -EINVAL;   // 不能发给自己
len = *(u32*)(user_buf+4);
if (len & 7) len = (len + 7) & ~7, *(u32*)(user_buf+4) = len;  // 就地改用户缓冲区！
```

**4 个 CPU 的共享控制窗**（驱动 `Cpu_Icc_core_Write` 里硬编码）：

```
CPU0: 0x4_0010_0000 + 0x18     CPU1: 0x4_0010_2000 + 0x18
CPU2: 0x4_0010_4000 + 0x18     CPU3: 0x4_0010_6000 + 0x18
```

每核 8 KB（`0x2000`），环形队列头在 `+0x18`：`u32 len@0x18`、`u16 w@0x1e`、`u16 r@0x1c`（偏移相对窗口基址）。

### 2.4 `CPU_Initialize` 直接写物理内存【已验证】

`libiefwcpu.so:0x1d98`，两步，全部走 `/dev/mem`（`O_RDWR|O_SYNC`）：

```asm
; (a) 找"我在哪个 CPU"：循环 ch = i<<14, i=0..3, ioctl(/dev/icc0, 0xc0085c03) 直到 out==1
; (b) mmap(NULL, 24, RW, SHARED, /dev/mem, 0x400100000)
;     byte @ 0x400100004 + idx  == 2 ? 写 3
; (c) mmap(NULL, 8,  RW, SHARED, /dev/mem, 0x400102000)
;     byte @ 0x400102003       == 2 ? 写 3
```

这两个地址是**每核启动/复位标志**（4 个 CPU 各一字节 @ `0x400100004..7`，另一个在 `0x400102003`）。
`CPU_Initialize(force=1)` 会无条件写 3 —— `nwa` 在 resume 后就是这么调的（`0x40214c: mov w0,#1; bl CPU_Initialize`）。

### 2.5 ICSM：分配得到块，但 **mmap 回调可疑**【已验证 + 矛盾点】

`libiefwcpu.so` 的 ICSM 部分：

| 调用 | 值 | 结构 |
|---|---|---|
| `ioctl(/dev/icsm, 0x40085d03)` | `_IOW(']',3,8)` | `{u16 cpu; u32 size}` |
| `ioctl(/dev/icsm, 0xc0205d01)` | `_IOWR(']',1,0x20)` | 32 B block 描述符 |
| `ioctl(/dev/icsm, 0x40205d02)` | `_IOW(']',2,0x20)` | 释放 |

block 描述符（从 `CPU_Icsm_GetPhysicalAddress/GetLength` 取字段的偏移反推）：
`+0x00 u16 id`、`+0x08 u64 phys`、`+0x10 u32 len`、`+0x14 u32 mapped_len`、`+0x18 void *user_va`。

`CPU_Icsm_MemoryMap` 最后是：

```asm
mmap(NULL, align_up(len), PROT_READ|PROT_WRITE, MAP_SHARED,
     fd = /dev/icc0, offset = phys & ~0xfff)
```

**问题在这里**：`iccdrv_fops`（`.rodata+0x18`）在文件里只有 **6 个非空函数指针**，
按回调行为逐一识别为 read(`0x1d24`)、write(`0x1bcc`)、poll(`0x1b6c`，内含 `poll_wait` 内联)、
unlocked_ioctl(`0x1944`)、open(`0x16c8`)、release(`0x1810`)。**没有 mmap 槽。**
`icsm_fops` 同样只有 ioctl/open/release。

而且两个模块的**未定义符号**里都没有 `remap_pfn_range` / `io_remap_pfn_range` / `vm_insert_page`
—— 这是独立于结构体布局的第二条证据：

```bash
nm -u artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko | grep -i "remap\|insert_page"
# （无输出）
```

⇒ 按静态证据，`CPU_Icsm_MemoryMap` 应拿到 `-ENODEV`，库把它折叠成 `-4`。

> ⚠️ **矛盾点（必须真机验证）**：`nwa` 的 512 B 事件体**正是**通过 `CPU_Icsm_MemoryMap` 拿到的
> （见 2.6）。如果 mmap 真的不可用，nwa 的主循环应当每条事件都打印
> `[NWA] #### receive service err. result[-6]` 并丢弃 —— 这与"nwa 是生产主力"矛盾。
> 可能的解释：(a) 这个 BSP 的 `struct file_operations` 布局与我推断的不同（我按 4.19 的字段序，
> 但 rfs1 的 4.19.124 是厂商分支，`unlocked_ioctl` 实测落在 +0x48 而不是 +0x50）；
> (b) `cdev_init` 之前 fops 被运行时补过；(c) ICSM 路径确实坏了，nwa 靠别的分支工作。
> **结论：`CPU_Icsm_MemoryMap` 的可用性 = 未知，不要当攻击面，也不要当"已死"。**
> 验证方法：真机 `strace -e mmap,ioctl ./CpuTest 1`，看是否出现 `mmap(fd=icc0,…)=ENODEV`。

### 2.6 上层消息：nwa 的 ICC 报文与 512 B 事件体【已验证】

`nwa` 自己实现了一套 `nwa_lib_*`（不是 libnetutil 导出的），三个关键函数：

```asm
; nwa_lib_open  0x402ed0
CPU_Icc_Open(0xc001)          ; 0xc001 = (CPU3 << 14) | ch1
CPU_Icsm_Open(&ctx+0x228)

; nwa_lib_send  0x403058   ← 被 0x402c00 调用
frame[0x00] = hdr->u16      ; 类型
frame[0x04] = hdr->u32
frame[0x08] = hdr->u64
CPU_Icc_Write(fd, 0x8001, frame, 32, timeout)   ; 0x8001 = (CPU2<<14)|ch1

; nwa_lib_recv  0x403000
CPU_Icc_Read(fd, tmp, 32, timeout)
out->u16 = tmp[0x00]
out->u64 = tmp[0x08]
out->u32 = tmp[0x10]
```

所以 **ICC 传输头是 32 B，不是 8 B**（8 B 头是 `libiefwcpu` 的 `CPU_Icc_Write(…, len=N)` 那一层；
nwa 传的 `len=32`）。有效字段在 `+0`、`+4`、`+8`、`+0x10`，其余是栈垃圾。

事件体（512 B）不是从 ICC 读的，而是**再映射一块 ICSM 共享内存**：

```asm
; nwa 0x403198  ← 被 0x402c50 调用
block.id   = hdr->u8;      block.phys = hdr->u64@8;   block.len = hdr->u32@4
CPU_Icsm_MemoryMap(&ctx, &block, 0x20000000)
va = CPU_Icsm_GetVirtualAddress(&ctx, &block)
memcpy(local512, va, 0x200)
```

⇒ `nwa` 的事件 = `{32 B ICC 头}` + `{ICSM 块里的 512 B 体}`。
**这就是 2.5 里那个矛盾的来源**：nwa 依赖 ICSM mmap。

`*(u32*)body` 是完整 type，`nwa` 按它分发（`0x401f2c`）：

| type | 处理 | 后果 |
|---|---|---|
| `0x5004` | `NETUTIL_SetModelConfig(msg)` | 写 `/tmp/NETUTIL_Config_ModelNumber`；随后 `system("/etc/init.d/netstart")`、`usbdevstart`、`usbhostinit` |
| `0x5005`/`0x5007` | 按 `msg+4` 分支 | 见 `0x4023b0`（未展开） |
| `0x5009` | **写物理内存 + flush + freeze** | 见 3.4，**最高价值** |
| `0x500c` | 首次：`system("modprobe pvc_eepromdrv")`；然后 `system("/etc/init.d/mediastart")` | **拉起 dfs** |
| `0x500e` | `system("echo -n mem > /sys/power/state")` | resume |
| `0x5010` | 回发状态给 RTOS | |
| `0x3029` | `NETUTIL_SetUsbTetheringType(u16,u16)` | |
| `0x302a` | `system("/etc/init.d/mfgdevstop")` | |
| `0x6033` | 广播给所有本地客户端 | |

### 2.7 谁可以发 ICC 消息【已验证】

```bash
# 节点权限
grep -nE "/dev/(icc|icsm|mem|exmem)" artifacts/rfs1_full.listing.txt
# 驱动侧通道/CPU 校验
objdump -d artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko | sed -n '/1bcc:/,/1d24:/p'
```


`/dev/icc0..15` 全是 **0666**。任何本地进程（不需要 root）都能：

```c
fd = open("/dev/icc1", O_RDWR);
// 直接 write 8B 头 + payload 给 RTOS
// 或 ioctl(0xc0085c03) 探测 CPU
```

限制只有两条：**不能发给自己所在 CPU**（驱动 `0x1c88` 返回 `-EINVAL`），
**通道号必须 1..6**。也就是说：**Linux 用户态 → RTOS 的任意消息注入是默认开放的**。
这是全项目里门槛最低的一条"跨核"通道，但它能做什么完全取决于 RTOS 侧解析器 —— 见第 9 节。

---

## 3. `/dev/exmem` 的权限模型（问题 2）

### 3.1 节点权限：**0644 root:root，不是 0666**【已验证】

```
artifacts/rfs1_full.listing.txt:86
char 0 0o0644 0:0 /dev/exmem
```

> 顺带修正 `docs/47` 的说法：那里把 `exmem` 归进"0666，任何本地进程可开"。
> **实际是 0644**：other 只有读权限，`open(O_RDWR)` 会 `EACCES`。
> `/dev/icsm` 也是 0644（不是 0666）。ICC 的 0666 是对的。

### 3.2 `devmem3` 的语义 = 标准 devmem2 改【已验证】

```bash
objdump -d --start-address=0x400a38 --stop-address=0x400b40 artifacts/rfs2/bin/devmem3
```


`devmem3:0x4009dc` 主流程：

```asm
open("/dev/exmem", O_RDWR|O_SYNC)            ; 0x1002
mmap(NULL, 0x1000, PROT_READ|PROT_WRITE, MAP_SHARED, fd, addr & ~0xfff)
ptr = map + (addr & 0xfff)
```

⇒ `mmap` 的 **offset 就是物理地址页号**。`b/h/w/d` 只是访问宽度；`d` 是 dump 模式。
写回后没有显式 flush —— 这正是 `devmem3_ioctl` 存在的原因。

### 3.3 `devmem3_ioctl` 暴露的 flush API【已验证】

`.rodata` 里有 `sync / sync_all / sync_ic / sync_dc` 四个子命令，对应：

| ioctl | 名 | 参数 |
|---|---|---|
| `0x7001` | `sync_all` | 无（`arg=NULL`） |
| `0x7002` | `sync_ic` | 无 |
| `0x7003` | `sync_dc` | `struct { void *addr; size_t size; }` |
| （另） | `sync` | `msync(addr, size, MS_SYNC\|MS_INVALIDATE)` |

`libpvc.so` 的 `pvc_exmem_cache_flush_dcache` 就是 0x7003 的包装。
**这就是 docs/54 里"改格式表缺一次 D-cache 刷新"缺的那一块** —— 原语存在，只是要 root。

### 3.4 间接调用：**nwa 的 `0x5009` 处理器**【已验证】

`nwa:0x4021b8`（type `0x5009` 分支）：

```c
fd = open("/dev/exmem", O_RDWR);
p  = mmap(NULL, 4, RW, MAP_SHARED, fd, *(u64*)(msg+0x10) & ~0xfff);
*(u64*)(p + (*(u64*)(msg+0x10) & 0xfff)) = 0x0000000011111111ULL;  // 注意是 str x1 = 8 B
ioctl(fd, 0x7003, &(struct){ .addr = p + off, .size = 4 });   // 刷 D-cache
munmap(p, 4); close(fd);
system("echo freeze > /sys/power/state");
```

这是**整个固件里唯一一处"root 进程替调用者做任意物理地址写 + cache flush"的现成代码**。
它把第 3.2/3.3 的两个原语串成了一条完整链：

```
任意 64 位物理地址（消息 +0x10）
   → 8 字节写 0x0000000011111111（`str x1`）
   → D-cache flush（0x7003）
   → 系统 freeze（副作用，可用来确认命中）
```

**缺口只有一个**：这条消息来自 RTOS（nwa 从 ICC fd 读），不是网络。
要想利用，需要：(a) 在 RTOS 侧伪造一条 `0x5009`，或 (b) 找到能让 nwa 从本地 socket 收事件的路径。
`0x5009` 的地址字段没有做任何范围检查（`0x4021d4` 直接取 `msg+0x10`）—— 这点是**已验证**的。

### 3.5 结论

| 问题 | 答案 |
|---|---|
| devmem3 需要什么权限 | `open("/dev/exmem", O_RDWR)` → **root**（0644） |
| 有没有别的服务间接调用 | **有**：nwa 的 `0x5009`（root，任意物理地址 8 B 写 + 4 B flush） |
| 有没有不需要 root 的路径 | `/dev/icc*` 0666，但只能发 ICC 报文，不能直接读写内存 |

---

## 4. dfs 的 socket 协议（问题 3）

### 4.1 三个 socket 与内部线程【已验证的调用 + 强推断的角色】

```bash
strings -a -t x artifacts/rfs1/pvc/dfs | grep -E "unix_sockstream|dfs_"
objdump -d artifacts/rfs1/pvc/dfs | sed -n '/41e6e8:/,/41e7c8:/p'   # dfs_th 收帧
objdump -d artifacts/rfs1/pvc/dfs | sed -n '/41ffd8:/,/420100:/p'  # dfs_exec_thread
```


```
/tmp/unix_sockstream_dfs_th     ← dfs 里有 connect(0x41e558) 也有 listen(0x40a258→0x4224f0, backlog=24)
/tmp/unix_sockstream_dfslib     ← dfs 里有 connect(0x401968)
/tmp/unix_sockstream_nwa        ← dfs 里有 connect（收 nwa 事件）
```

> 同一个进程里既有 `connect` 也有 `listen`，说明**哪个进程是 server 不能只看字符串**。
> `0x40a258` 的 `mov w1,#0x18; b 0x4224f0` 是"起监听"，路径由调用者传入 x0；
> `0x41e558` / `0x401968` 是"连出去"。**socket 归属需要真机 `ss -x` 才能确认**（见第 10 节 #3）。

字符串里的函数名（assert 用的 `__func__`）直接给出了结构：

```
dfs_thread_request      dfs_receive_msg_nwa     dfs_receive_msg_lib
dfs_receive_msg_thread  dfs_callback_common_ope dfs_exec_thread
```

`dfs_exec_thread`（`0x41ffd8`）的行为很明确：
`connect("/tmp/unix_sockstream_dfs_th")` → 发 216 B 请求 → 收应答 → 再发 216 B 结果。
（也就是说：**dfs 自己会连自己的 dfs_th 口**，这是一个内部线程派发环。）

### 4.2 帧格式【已验证（结构）/ 推测（字段语义）】

`dfs:0x41e6e8`（dfs_th 的 recv 处理）：

```c
recv(fd, buf, 0x200, 0);           // 固定 512 B
if (*(u32*)(buf+4) != 0)  -> "[DFS] <error> ..."  // 子命令必须 0
if (*(u32*)(buf+0) != 0x12000) -> "Unknown type event received."
// 通过后：
memcpy(ctx+8, buf+0x30, 0xd0);    // 208 B 请求体
pthread_create(..., dfs_exec_thread, ctx);
```

请求头（512 B 内）：

```
+0x00  u32  cmd = 0x12000
+0x04  u32  sub = 0
+0x30  208 B  请求体（第一个 u32 是真正的操作码，dfs_exec_thread 里叫 ctx->cmd）
```

`dfs_exec_thread` 再把它包成 216 B（`0xd8`）：

```
+0x00  u32  cmd（来自请求体）
+0x08  u32  5        ← 固定子命令
+0x18  u64  pthread_self()
其余 0
```

**我没有还原出 208 B 体里的完整命令表** —— dfs 477 KB，命令分发是间接跳转，且缺 `libDFSLib.so`（见 4.5）。
但从字符串能确认它至少覆盖：GPIO（`/sys/class/gpio/gpio%d/value`、`export`）、
EEPROM（`pvc_eeprom_read/write`）、SD（`/dev/sdd0`、`/dev/sdd1`）、
`sdd` 模块调试参数（`modprobe sdd debug_log_addr=%lld debug_log_size=%d`）、电源/复位。

### 4.3 权限：谁能连【推测】

dfs 用 `socket(AF_UNIX, SOCK_STREAM, 0)` + `bind`，**没有 `chmod`**（`nm -D dfs` 里没有 `chmod/umask/fchmod`）。
`/etc/init.d/mediastart` 里 `./dfs&` 由 nwa 的 `system()` 拉起，继承 nwa 的 umask。

* umask 022 → socket 0755 → **非 root 进程 connect 会被 `EACCES`**
* umask 0 → 0777 → 任何进程可连

`/tmp` 是 tmpfs 默认 1777，但 socket 本身的权限由 bind 时的 umask 决定。
**这条需要真机 `ls -l /tmp/unix_sockstream_*` 才能定论**（见第 9 节）。

### 4.4 谁在用 DFSLib【已验证】

`ua` / `ua_p2` 的 `NEEDED` 里有 `libDFSLib.so`，导入：

```
DFSLib_Init / DFSLib_Exit / DFSLib_DeviceOpen / DFSLib_DeviceClose
DFSLib_DeviceGetGeoInfo / DFSLib_DeviceSectorRead / DFSLib_DeviceSectorWrite
```

⇒ **USB Mass Storage 的每一个读写扇区，最终都变成一次 DFSLib → dfs 的 RPC**，
dfs 再落到 `/dev/sdd0`（SD 卡归 RTOS，见已知事实）。
这是"USB 主机 → 相机 SD 卡"的完整数据通路，也是一条**持久化写**通道（写文件到 SD），
但**不是代码执行**（SD 不是启动介质，且 boot 链在 flash）。

### 4.5 缺口

`libDFSLib.so` 在 rfs1 里是**指向 `/mnt/rfs2/usr/pvc/lib/libDFSLib.so` 的软链**，
当前 artifacts 里只有 rfs2 的 `bin/`，没有这个 .so。
它是唯一能给出"请求体 208 B 完整命令表"的东西 —— 见第 9 节。

---

## 5. ua / ua_p2 的命令面（问题 4）

### 5.1 CBW 解析【已验证】

```bash
objdump -d --start-address=0x405280 --stop-address=0x405470 artifacts/rfs2/bin/ua_p2
```


`ua_p2:0x405280`（`x19` 指向一个 16 B 的 USB 头 + 标准 31 B CBW）：

```c
if (*(u32*)(cbw+0x08) > 0x1f)          reject;   // 外层长度字段（USB 头）
if (*(u32*)(cbw+0x10) != 0x43425355)   reject;   // "USBC" dCBWSignature
lun   = *(u8*)(cbw+0x1d);  if (lun  & 0xf0)  reject;  // bCBWLUN，只允许 0..15
cblen = *(u8*)(cbw+0x1e);  if (cblen&0xe0 || cblen>0x10) reject;  // bCBWCBLength ≤ 16
flags = *(s8*)(cbw+0x1c);                        // bmCBWFlags：0x00=OUT，0x80=IN 走另一支
tag   = *(u32*)(cbw+0x14);                       // dCBWTag
dlen  = *(u32*)(cbw+0x18);                       // dCBWDataTransferLength
cb    = cbw + 0x1f;                              // CB[0..15]
```

CBW 布局 = 标准 USB BOT，只是整体在 `+0x10`（前面 16 B 是 USB 驱动的事件头）。
CDB 从 `+0x1f` 开始，最长 16 B。

### 5.2 分发表【已验证】

`ua`：表在 `0x406140`，28 项 × 16 B；`ua_p2`：表在 `0x40a028`，同样 28 项。
每项 `{u8 opcode; u8 cdb_len; u8 access; u8 p2_flag; u32 pad; u64 handler}`。
分发器（`ua:0x401904` / `ua_p2:0x401ce8`）线性查表，**找不到就落到最后一项 `0xff`**。

两个版本的 opcode 集合**完全相同**：

| opcode | 命令 | access | ua_p2 p2_flag | ua_p2 handler |
|---|---|---|---|---|
| 0x00 | TEST UNIT READY | 01 | 1 | `0x404c70` |
| 0x03 | REQUEST SENSE | 02 | 0 | `0x404d18` |
| 0x04 | FORMAT UNIT | 01 | 0 | `0x405ab8`（打印 Illegal） |
| 0x08 | READ(6) | 02 | 1 | `0x403090` |
| 0x0a | WRITE(6) | 03 | 1 | `0x403260` |
| 0x12 | INQUIRY | 02 | 0 | `0x404e08` |
| 0x15 | MODE SELECT(6) | 03 | 0 | `0x4059c0`（不支持） |
| 0x1a | MODE SENSE(6) | 02 | 1 | `0x404f90` |
| 0x1b | START STOP UNIT | 01 | 0 | `0x4057e0` |
| 0x1d | SEND DIAGNOSTIC | 01 | 0 | `0x405af8` |
| 0x1e | PREVENT ALLOW | 01 | 1 | `0x405748` |
| 0x23 | READ FORMAT CAPACITIES | 02 | 1 | `0x4053d0` |
| 0x25 | READ CAPACITY(10) | 02 | 1 | `0x405200` |
| 0x28 | READ(10) | 02 | 1 | `0x403090` |
| 0x2a | WRITE(10) | 03 | 1 | `0x403260` |
| 0x2b | SEEK(10) | 01 | 0 | `0x4044c8` |
| 0x2e | WRITE AND VERIFY | 01 | 0 | `0x4044c8` |
| 0x2f | VERIFY(10) | 01 | 1 | `0x405540` |
| 0x35 | SYNCHRONIZE CACHE | 01 | 1 | `0x405a08` |
| 0x55 | MODE SELECT(10) | 03 | 0 | `0x4059c0` |
| 0x5a | MODE SENSE(10) | 02 | 1 | `0x404f90` |
| 0xa0 | REPORT LUNS | 02 | 0 | `0x405b48` |
| 0xa3 | REPORT SUPPORTED OPCODES | 02 | 0 | `0x405c80` |
| 0xa8 | READ(12) | 02 | 1 | `0x403090` |
| 0xaa | WRITE(12) | 03 | 1 | `0x403260` |
| 0x8a | READ(16) | 01 | 0 | `0x4044c8` |
| 0x9e | SERVICE ACTION IN(16) | 02 | 1 | `0x405200` |
| 0xff | **兜底** | 01 | 0 | `0x4044c8` |

**结论：没有厂商自定义 opcode。** 唯一的"自定义"槽位 `0xff` 落到 `ua_SCSICmdOther`，
它只做两件事：`puts("ua_SCSICmdOther: Unknown command.")` 和把 CB[0..11] 按 4 字节一行打日志
（`ua:0x4044c8`，格式串 `"    0x%02x, 0x%02x, 0x%02x, 0x%02x"`），然后返回错误。

### 5.3 `ua_p2` 的 P2 差异不在 SCSI opcode 上【已验证】

`ua_p2` 多出来的是**内部命令描述表**（`0x40a1e8` 15 项、`0x40a2d8` 18 项），
形如 `{u16 id; u8 a; u8 b; u32 arg; ...}`，值是 ATA 命令码：

```
0x04 0x20   READ SECTOR(S)        0x03 0x11
0x0c 0x0411 0x07 0x3a 0x0f 0x3a     0x09 0x74
```

以及 `ua_DrvModule_*`：`CmdErase`、`CmdDataInterfaceCondition`、`SetLockInfo`、
`SetEncData`、`SetLegacyPass`（密码）。这些是 P2 卡（ExpressP2/MicroP2）的**介质管理**，
入口不是 SCSI CDB，而是 `ua_apl_message_recv`（SysV 消息队列）/ 内部状态机。

`ua_p2` 里还有一条值得记的字符串：**`/sbin/reboot`** —— 某个错误分支会直接重启相机。
（`ua` 里没有。）

---

## 6. `exec` / `system` / `popen` 全表（问题 5）

### 6.1 清单【已验证的"存在性"，provenance 逐条标注】

```bash
for f in artifacts/rfs2/bin/* artifacts/rfs1/pvc/*; do
  nm -D "$f" 2>/dev/null | grep -oE "U (system|popen|execl|execv|execve|fork)" \
    | sort -u | sed "s|^|$(basename $f): |"
done
```

| 二进制 | API | 命令串 | 参数来源 | 判定 |
|---|---|---|---|---|
| nwa | system | `/etc/init.d/{netstart,usbdevstart,usbhostinit,usbhostterm,mfgdevstop,mediastart}`、`modprobe pvc_eepromdrv`、`echo freeze/mem > /sys/power/state` | **常量** | 安全 |
| nwa | popen | `pgrep \\b%s\\b` | 调用点全是常量：`"usbd"`, `"uha"`, `"bt"`, `"btproperty"` | 安全 |
| nwa | system | `/etc/init.d/wifidonglestop %s` | **`NETUTIL_GetWifiDongle()` 读 `/tmp/NETUTIL_WifiDongle_Is_Connected`（64 B）** | ⚠️ 见 6.2 |
| nwa | system | `NETUTIL_GetString_mfgdevstart()` = `"/etc/init.d/mfgdevstart"` | 常量 | 安全 |
| libnetutil | system | `/etc/init.d/netdevstart %s %s %s %s %d %d` | `NETUTIL_GetEtherDevName/GetIpAddr/...`（读 `/tmp/NETUTIL_Config_*`） | ⚠️ 见 6.2 |
| libnetutil | system | `echo %08lX,%08lX > %s` | 路径参数（MAC 文件） | ⚠️ 见 6.2 |
| psm | system/popen（**41 处**） | `ifconfig %s %s`、`ifconfig %s %s netmask %s`、`ifconfig %s 0.0.0.0`、`echo >%s`、`echo "" > %s`、`rm -f /tmp/devid`、`pkill -f dhcpd` | **未追完**（疑似 IP/接口/设备名，来自设置或 `/tmp`） | ⚠️ 见 6.2 |
| usbd | system | `/etc/init.d/usb{device,gadget,host}{start,stop}`、`pkill usbdevicestart`、`echo "" > %s` | 基本常量 | 基本安全 |
| uha | system/fork | `/etc/init.d/usbhost{start,stop}` | 常量 | 安全 |
| link | system/popen/execl | `/etc/init.d/wifidonglestart %s`、`ifconfig eth0 ...`、`wait_supp_*` | `%s` = dongle 名（同上） | ⚠️ 见 6.2 |
| dfs | system | `modprobe sdd debug_log_addr=%lld debug_log_size=%d` | **整数全局变量**（`0x486330/0x486338`） | 无法注入命令 |
| myftm | system/popen | `cp /firmware/image/bdwlan30.bin /persist/...` | 常量 | 安全 |
| nws | system | `modprobe -r dhd/...`、`pkill nwa` | 常量 | 安全 |
| bt | system | `pkill btproperty` | 常量 | 安全 |
| frameio | system | `cp .../frameio_root_certs.cer ...` | 常量 | 安全 |
| ipdiagDup | system | `/etc/init.d/arp_to_default_gateway` | 常量 | 安全 |
| CpuTest | system | `vmstat;free` | 常量（压力测试循环里每 544 次调一次） | 安全 |

### 6.2 三个真正值得跟的点

**(1) nwa / link：`/etc/init.d/wifidonglestop %s`**

```asm
; nwa:0x402b18
bl NETUTIL_GetWifiDongle        ; 读 /tmp/NETUTIL_WifiDongle_Is_Connected 前 64 B
sprintf(buf, "/etc/init.d/wifidonglestop %s", name)
system(buf)
```

`/tmp` 是 1777 tmpfs。**任何本地进程都能改这个文件** → 下一次 USB Wi-Fi dongle 状态变化时，
root 的 nwa 会执行 `sh -c "/etc/init.d/wifidonglestop <我们写的内容>"`。
`name` 没有做字符过滤（`sprintf` 直接拼）。
**但**：这是"本地任意进程 → root"的提权/持久化，不是网络直入；且需要触发 dongle 状态机。
等级：【已验证的代码路径】+【推测的触发条件】。

**(2) libnetutil：`/etc/init.d/netdevstart %s %s %s %s %d %d`**

4 个 `%s` 来自 `NETUTIL_GetEtherDevName/GetIpAddr/GetNetMask/GetBroadCastAddr`，
这些又读 `/tmp/NETUTIL_Config_*`（`/tmp` 可写）。如果 HTTP/RTOS 设置 IP 的路径
不做字符校验，就能注入。**这一步没跟完**（需要 psm 的设置入口 + libnetutil 的 setter），
等级：【推测】，优先级中。

**(3) psm：`echo >%s` / `echo "" > %s`**

如果 `%s` 是 `/tmp/devid` 之类常量，无害；如果是可配置路径，就是 root 任意文件截断。
**没跟完**，等级：【推测】。

### 6.3 结论

* 所有**从网络/USB 报文直接拼命令**的地方：**没有找到**。
* 所有 `system()` 的实参：**要么是常量，要么来自 `/tmp` 下的状态/配置文件**。
* **相机上没有权限边界**：`/etc/passwd` 只有 `root` 有可用 shell，`lighttpd.conf` 的
  `server.username/groupname` 是注释掉的（不降权），`psm`/`ptpip`/`usbd`/`nwa`/`dfs` 全由 init 以 root 拉起。
  ⇒ "本地任意进程写 `/tmp`" 实际等于"已经是 root"，所以 6.2 的三条更像
  **持久化/横向**（改配置、留后门、重启后仍生效），而不是提权。
* 因此 `exec` 面不是"第一个入口"，而是**拿到任意本地执行之后的放大器**。
* `ua_p2` 的 `/sbin/reboot` 是唯一的"破坏性"常量命令。

---

## 7. CpuTest / CpuTestIF（问题 6）

### 7.1 用法【已验证】

```bash
objdump -d --start-address=0x4043a0 --stop-address=0x404488 artifacts/rfs2/bin/CpuTest
strings -a artifacts/rfs2/bin/CpuTest | grep -E "PROCID|ERROR:Process"
```


`CpuTest:0x4043a0`（main）：

```c
int main(int argc, char **argv) {
    g_procid = 1;
    if (argc == 2) {
        g_procid = strtol(argv[1], NULL, 10);
        if (g_procid == 0 || g_procid > 4) {
            puts("ERROR:Process ID=1 - 4");
            exit(1);
        }
    }
    init(g_procid);        // 0x40131c
    setup(&ctx);           // 0x40153c
    test_loop(&ctx);       // 0x404304  ← 主压力测试
    cleanup(&ctx);         // 0x4015c0
}
```

* **只有一个参数**：进程号 1–4（`strtol` 十进制），缺省 1。
* 主循环里每 1000 次迭代执行一次 `system("vmstat;free")`，然后 `usleep(rand()%16960)`。
* 同时测 ICC（`CPU_Icc_Write/Read`）和 ICSM（`CPU_Icsm_GetBlock/MemoryMap/...`）。

### 7.2 能不能发任意消息：**不能**【已验证】

`CpuTest:0x401ab8` 的发送函数：

```c
CPU_Icc_Write(ch, buf_id, payload, len, flag);
// payload 来自只读数组 0x415390 + buf_id*128，buf_id 必须 0..5
// 数组里是固定的测试报文模板："PROCID=%d dstid=0x%04x SEQNO=%8d ERR-COUNT=%d"
```

载荷是**预置模板**，长度和内容都不受命令行控制；`buf_id` 也只接受 0–5。
它是一台**压力测试机**，不是通用 ICC 工具。

`CpuTestIF`（10 KB）是同一套的"接口自检"版本（16 处 ICC 引用、无 `system`），
也没有通用报文入口。

> 顺带：`CpuTest` 依赖 `/dev/gcdrv`（`mknod c 241 1`）和 `CpuTest1.Key`/`CpuTest2.Key`
> 两个 `ftok` 文件，是 `ICC_Test_Config.sh` 准备出来的测试环境，**产线/维修模式**才用。

---

## 8. 攻击面排序（按"离代码执行的距离"）

| 排名 | 面 | 为什么 | 下一步 |
|---|---|---|---|
| 1 | **ICC 报文 → RTOS 解析器** | `/dev/icc*` 0666，无需 root；RTOS 侧 4 个 CPU 都在收 | 需要 RTOS 固件（第 9 节 #1） |
| 2 | **nwa `0x5009` 物理写 + flush** | 现成的"任意物理地址 8 B 写 + D-cache 刷新" | 需要能伪造一条 RTOS 事件 |
| 3 | **`/dev/exmem`（root）** | 物理内存读写 + 0x7001/2/3 刷 cache | 需要 root；先找本地提权 |
| 4 | **dfs RPC（DFSLib）** | 持有 GPIO/EEPROM/SD/电源 | 需要 `libDFSLib.so` |
| 5 | **`/tmp` 配置 → `system()`** | root 命令注入 | 需要先有本地写 `/tmp` |
| 6 | ua/ua_p2 SCSI | 只有标准命令，写入落 SD | 低 |

**"能在相机上执行代码"**：本次静态分析**没有**找到一条从外部输入直达 `system()`/函数指针的链路。
最接近的是 #1 和 #2：它们都能改物理内存 / 跨核发消息，但都缺"最后一步"的外部触发。

---

## 9. 还需要 dump 什么

> 按"解锁下一层分析"的性价比排序。地址均为**物理地址**。

### #1 RTOS 固件与 ICC 接收端 —— 最高优先

`analysis/rtos.md` 已经证明 `0x4_1EE00000` 的 1 MiB 是 **ARM64 应用/中间件层**（92 % 合法指令、
无向量表、无字符串、**无 ICC 相关串**）。所以 ICC 的**接收/解析**更可能在别处。

已知内存地图（docs/37，已实测）：DRAM 基址 `0x4_0000_0000`，Linux 内存节点从 `0x4_0370_0000` 开始
（160 MB）；slram0/1（两份 squashfs）在 `0x4_012A_0000` / `0x4_016A_0000`，
**都在 Linux 内存节点之下**。所以 `0x4_0000_0000 – 0x4_0370_0000` 这 **55 MB**
是 Linux 管不到、最可能放 RTOS/bootloader 的区域。

| 项 | 地址 | 长度 | 理由 |
|---|---|---|---|
| **RTOS 低区** | `0x4_0000_0000` | `0x0370_0000`（55 MB） | 唯一一块"Linux 内存节点之外、又在 DRAM 内"的区域；`0x5004/0x5009/0x500c` 的**解析器**最可能在这里。分两次读（0–28 MB、28–55 MB）即可 |
| ICC 共享控制窗 | `0x4_0010_0000` | `0x8000`（4 × 8 KB） | 驱动硬编码的 4 个环（`+0x18` 是环头）。dump 下来可直接看到 `w/r` 指针、队列长度、真实在飞的消息 —— 这是**验证第 2 节格式**的最快方法 |
| 环形缓冲本体 | `0x4_0010_0018`（每核 +0x18 起） | 每核 ~8 KB | 与上一条重叠；单独 dump 便于逐条解析 8 B 头 |
| IPCU buf | `0x4_AC100000` | `0xC0000` | docs/48 已确认的 768 KB 消息环；docs 已有 2 MB `ipcu_2mb.bin`，可先复用 |
| RTOS 高区（若低区无命中） | `0x4_0528_0000` 以上 | 到 4 GB | Linux 内存节点只到 `0x4_0528_0000`；再往上是 RTOS 的视频/音频/其他核可能的落点 |

**找解析器的捷径**：不要盲扫。用已知常量在 dump 里搜——

```bash
# 512 B 事件的 type（小端）
python3 - <<'EOF'
import struct
for t in (0x5004,0x5005,0x5007,0x5009,0x500c,0x500e,0x5010,0x3029,0x302a,0x6033):
    print(hex(t), struct.pack('<I', t).hex())
EOF
# 然后在每个 dump 里: grep -abo $'\x04\x50\x00\x00' 或 python bytes.find
```

命中 `0x5009` 常量（`04 50 00 00` / 附近还有 `0x5004`）的函数就是分发器；
再顺着它的 `ldr/ldrb` 偏移就能还原 RTOS 侧的 512 B 结构体 —— 那是和 2.6 节对表的最快路径。

### #2 内核镜像（解出 `/dev/exmem` 驱动）

Linux 内存节点 = `0x4_0370_0000` + `0xA000000`（160 MB，docs/37 实测）。
内核 Image 通常落在该节点起点附近（u-boot 直接 `booti`，或先解压到 `+0x80000`）。

| 项 | 地址 | 长度 | 理由 |
|---|---|---|---|
| 内核映像（先找头） | `0x4_0370_0000` 起 | 先 2 MB 找 `ARM64` 魔数 / `Linux version` 字符串 | 找到 `_text` 后才能定位 `exmem` 驱动的 `mmap`/`ioctl` |
| 内核映像（若不在起点） | `0x4_0400_0000` / `0x4_0500_0000` | 各 2 MB 试探 | u-boot 常见的 `kernel_addr_r` |
| 完整内核（定位后） | `_text` | ~8–16 MB | `/dev/exmem` 是**内核内置**，rootfs 里没有 .ko。它的 `mmap`/`ioctl` 是否校验地址范围、是否检查 `CAP_SYS_RAWIO`，决定了 0644 是不是唯一门槛 |
| `usb_mem.ko` 已拿到 | — | 7,328 B | 已可分析；它是服务模式 `0x5c/0x9c` 的另一半 |

### #3 `libDFSLib.so`（不是物理 dump，是从 rfs2 镜像里取文件）

```
/mnt/rfs2/usr/pvc/lib/libDFSLib.so      ← rfs1 里是软链，实体在 rfs2
```

理由：它是 dfs 的**客户端协议定义**。有了它，208 B 请求体的完整命令表、
参数校验、以及 `DFSLib_DeviceSectorWrite` 的边界检查全部可读。
提取方式：`tools/rfs2_extract.py`（squashfs + LZO），不需要相机。

### #4 ICSM 实际分配的块

| 项 | 地址 | 长度 | 理由 |
|---|---|---|---|
| ICSM block 描述符数组 | 由 `/dev/icsm` 驱动维护，地址未知 | 32 B × N | `CPU_Icsm_GetBlock` 返回的 `{phys,len}` 是"合法物理内存"的白名单；知道它就能判断哪些地址可以被 `0x5009` 写而不崩 |

### #5 已确认但优先级低的

| 项 | 地址 | 长度 | 理由 |
|---|---|---|---|
| `/dev/mem` 是否受 `CONFIG_STRICT_DEVMEM` 限制 | — | — | `CPU_Initialize` 已经在写 `0x400100004`，说明至少这段是放行的；但 `devmem3` 用 exmem 不用 mem，暗示 mem 有额外限制 |
| 摄像头/媒体 RTOS 堆 | — | — | 若 #1 找到解析器再回来 |

---

## 10. 未解问题（按"卡住的原因"分类）

| # | 问题 | 卡在哪 | 怎么解 |
|---|---|---|---|
| 1 | `CPU_Icsm_MemoryMap` 到底能不能用（2.5 的矛盾） | 静态证据（无 mmap 槽、无 `remap_pfn_range`）与 nwa 的生产用途冲突 | 真机 `strace -e mmap,ioctl /usr/pvc/bin/CpuTest 1`，看 `mmap(/dev/icc0,…)` 是否 `ENODEV` |
| 2 | dfs 208 B 请求体的命令表 | 缺 `libDFSLib.so` | 从 `artifacts/ram/rfs2.image` 用 `tools/rfs2_extract.py` 提取 |
| 3 | `/tmp/unix_sockstream_nwa` 的权限 + 本地客户端能否注入 `0x5009` | 需要真机 `ls -l` + 客户端协议 | 真机 `ls -l /tmp/unix_sockstream_*`；抓 `psm`/`link` 的 connect 报文 |
| 4 | RTOS 收到 `0x5004/0x5009` 后怎么解析 | 缺 RTOS 固件 | 第 9 节 #1 |
| 5 | `/dev/exmem` 的 `mmap` 是否限制地址范围 | 驱动是内核内置 | 第 9 节 #2 |
| 6 | psm 41 处 `system()` 的 `%s` 来源 | 代码量大，未逐条回溯 | 从 `ifconfig %s %s`（`0x46d4a0` 附近）反向找 setter |
| 7 | ua_p2 的 P2 命令表（`0x40a1e8`/`0x40a2d8`）由谁触发 | `ua_apl_message_recv` 的 SysV 队列 | 找 `msgsnd` 的生产者（psm？） |

> 其中 **#1 和 #3 只要一台真机就能闭环**，不需要 dump。建议优先做这两条：
> 它们决定第 2/3 节的结论是"可用原语"还是"死代码"。

---

## 附：本文用到的可复现命令

```bash
# ICC：库侧
objdump -d --start-address=0x10f0 --stop-address=0x14c0 artifacts/rfs1/pvc/libiefwcpu.so
objdump -d --start-address=0x1698 --stop-address=0x1f04 artifacts/rfs1/pvc/libiefwcpu.so
objdump -s -j .rodata artifacts/rfs1/pvc/libiefwcpu.so

# ICC：驱动侧（决定性证据）
objdump -d artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko
/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump \
  -r --section=.rela.rodata artifacts/rfs1_full/lib/modules/4.19.124/extra/iefwcpuiccdrv.ko
objdump -d --start-address=0x1944 --stop-address=0x1b6c /tmp/iccdrv.dis   # ioctl 分发

# exmem
objdump -d --start-address=0x4009dc --stop-address=0x4010d4 artifacts/rfs2/bin/devmem3
objdump -d artifacts/rfs2/bin/devmem3_ioctl | grep -B3 "ioctl@plt"
grep -n "/dev/exmem" artifacts/rfs1_full.listing.txt

# nwa 的 0x5009
objdump -d artifacts/rfs1/pvc/nwa | sed -n '/4021b8:/,/4022b0:/p'

# dfs
strings -a artifacts/rfs1/pvc/dfs | grep -E "dfs_|unix_sock"
objdump -d artifacts/rfs1/pvc/dfs | sed -n '/41e6e8:/,/41e7c8:/p'

# ua / ua_p2 分发表
xxd -s 0x6140 -l 0x1c0 artifacts/rfs2/bin/ua
xxd -s 0xa028 -l 0x1c0 artifacts/rfs2/bin/ua_p2

# 命令执行面
for f in artifacts/rfs2/bin/* artifacts/rfs1/pvc/*; do
  nm -D "$f" 2>/dev/null | grep -q "U system" && echo "$f"
done
```
