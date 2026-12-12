# 50 · rfs1 深挖：PVC 平台库、设备服务、以及「cache safe」的确切实现

> 建立日期：2026-11-29　|　证据等级：**A**（符号表直接读出）
> 来源：`artifacts/ram/rfs1.image` → `artifacts/rfs1/pvc/`

---

## 一、为什么之前漏了这些文件

`/usr/pvc/bin` 里绝大多数条目是**指向 rfs2 的符号链接**（28–40 字节，长度 = 目标路径）。
只有 6 个是 rfs1 里的真文件，之前只看了 bin 下的可执行文件，漏掉了 lib 目录：

| 文件 | 大小 | 是什么 |
|---|---|---|
| `/usr/pvc/bin/dfs` | 477,648 B | 设备服务守护进程（rfs1 最大程序）|
| `/usr/pvc/bin/nwa` | 18,912 B | 网络代理 |
| `/usr/pvc/lib/libnetutil.so` | 35,096 B | 网络工具库 |
| `/usr/pvc/lib/libiefwcpu.so` | 14,216 B | ⭐ Linux↔RTOS IPC 用户态库 |
| `/usr/pvc/lib/libpvc.so` | 10,168 B | ⭐ 平台抽象层（含**缓存刷新**）|
| `/usr/pvc/lib/libpvc_eeprom.so` | 10,024 B | EEPROM 读写库 |

## 二、`libiefwcpu.so` —— Linux↔RTOS 通信的用户态 API

导出符号（完整）：

```
CPU_Initialize
CPU_Icc_Open  / CPU_Icc_Close  / CPU_Icc_Read  / CPU_Icc_Write      ← 消息通道
CPU_Icsm_Open / CPU_Icsm_Close                                       ← 共享内存
CPU_Icsm_MemoryMap / CPU_Icsm_MemoryUnmap
CPU_Icsm_GetBlock / CPU_Icsm_FreeBlock
CPU_Icsm_GetLength / CPU_Icsm_GetPhysicalAddress / CPU_Icsm_GetVirtualAddress
```

用到的设备节点：

```
/dev/icc0      ICC 消息通道
/dev/icc       ICC 控制
/dev/icsm      共享内存
/dev/mem       物理内存
```

驱动名 `iefwcpuiccdrv` / `iefwcpuicsmdrv`（见 `/usr/pvc/bin/ICC_Test_Config.sh`）与库名
`libiefwcpu` 完全对应 ⇒ **ICC = Inter-Core Communication，ICSM = 共享内存**。

**使用该库的程序**：

| 程序 | 引用数 | 性质 |
|---|---|---|
| `CpuTest` | 29 | ICC 自检工具（配套 `CpuTest1/2.Key`、`/dev/gcdrv`）|
| `CpuTestIF` | 16 | ICC 接口变体 |
| `nwa` | 12 | 网络代理 ← 业务路径 |
| `uha` | 4 | — |
| `usbd` | 4 | USB 守护进程 |

## 三、⭐ `libpvc.so` —— 「cache safe」的确切实现

导出符号：

```
pvc_exmem_cache_flush_dcache      40 B   ← 显式刷新 D-cache
pvc_mem_open                      24 B
pvc_mem_open_no_sync              16 B   ← 不刷缓存的打开方式
pvc_mmap                          56 B
pvc_munmap
pvc_memcpy_from_be / to_be
pvc_convaddr_be2nw / nw2be
pvc_escape_xml
PVC_NetEvt_sendFilter / recvFilter
pvc_alib_initialized
```

库内字符串含 **`/dev/exmem`**。

### 这意味着什么

厂方自己的平台库把「映射物理内存」拆成两种模式：

- `pvc_mem_open()` —— 带同步（写完要刷缓存）
- `pvc_mem_open_no_sync()` —— 不同步（快，但 CPU 可能读到旧数据）

并提供 `pvc_exmem_cache_flush_dcache()` 作为**必须显式调用**的收尾动作。

⇒ **「写入 DRAM 后必须刷 CPU D-cache，否则 CPU 看不见」在本平台上是被厂方代码明确承认的事实。**

### 对我们三次失败的重新解释

之前的三次格式表改写（`.rodata` 名字、整槽替换、格式码）结果都是
**写入成功、回读一致、行为不变**。当时的结论是「psm 把表复制进堆了」。

用这一节的证据看，更简单也更可能的解释是：

```
0x76 经服务固件写入 → 落到 DRAM        ✅
0x75 回读          → 也读 DRAM，新值   ✅
psm 读取           → 走 CPU D-cache，旧值  ❌
```

我们**没有任何手段去刷相机 CPU 的缓存**，所以从 USB 侧做的写永远"生效但看不见"。

## 四、`dfs` —— 已在运行的设备服务守护进程

由 `/etc/init.d/mediastart` 启动（`modprobe pvc_dfs_lock; ./dfs &`），
而 `mediastart` 由 **`nwa`** 调用（`nwa` 是 `/etc/init.d/S10-ifup` 启动的）。

它访问的资源：

```
/dev/exmem                     ← 物理内存
/dev/sdd0  /dev/sdd1           ← 块设备（Linux 侧唯一的磁盘设备引用）
/sys/class/gpio/export
/sys/class/gpio/gpio%d/value   ← GPIO 控制
pvc_eeprom_read / write        ← EEPROM 读写
```

通信端点：

```
/tmp/unix_sockstream_dfs_th      线程间请求
/tmp/unix_sockstream_dfslib
/tmp/unix_sockstream_nwa         与网络代理
```

内部函数名：`dfs_thread_request`、`dfs_receive_msg_nwa`、`dfs_receive_msg_lib`、
`dfs_receive_msg_thread`、`dfs_callback_common_ope`、`dfs_create_portnum_detect_detail_info`。

⇒ `dfs` 是一个**同时握有物理内存、GPIO、EEPROM、块设备**的常驻服务，
并且有明确的请求-回调消息机制。

## 五、`/dev/sdd0` 的意义

rfs1 全镜像里**没有任何 `mmcblk` 引用**（docs/47），但 `dfs` 用 `/dev/sdd0`、`/dev/sdd1`。

`/dev/sdd*` 是 SCSI 磁盘命名，不是 MMC 命名。结合「SDHCI 控制器在 DTB 里存在但 Linux
用户态不用」这一事实，最合理的解释是：

**RTOS 独占 SD 控制器，并以块设备形式（SCSI/USB-storage 风格）把卡暴露给 Linux**，
Linux 侧看到的是 `/dev/sdd`，不是 `/dev/mmcblk0`。

这样既能解释 `mmcblk` 零引用，也能解释 `dfs` 为什么直接操作块设备。

（待验证：`/dev/sdd0` 的容量与相机实际卡容量是否一致。）

## 六、给后续研究的三条新路径

| 路径 | 依据 | 需要什么 |
|---|---|---|
| **N1** | 让 `dfs` 替我们做「写内存 + 刷缓存」 | 能向 `/tmp/unix_sockstream_dfs_th` 发请求 |
| **N2** | 让 `nwa` 把命令转给 RTOS 的 ICC 通道 | 能调 `CPU_Icc_Write` |
| **N3** | 用 `libpvc_eeprom` 的写路径做持久化 | 能让某个进程调用 `pvc_eeprom_write` |

三条都卡在同一件事上：**需要一个能在相机上执行代码的入口**。

## 七、与那份「成功者建议」的对照

| 建议 | 现在的结果 |
|---|---|
| "no need to decrypt anything" | ✅ 完全正确 |
| "you can get higher read speeds" | ✅ 180 → 1,100 B/s |
| **"make sure to achieve cache safe writing first"** | ✅ **机制已找到**：`pvc_exmem_cache_flush_dcache`；我们缺的正是这个调用 |
| "everything data intensive through sd card" | ⏳ 未验证；`/dev/sdd*` 是关键 |
| "getting sd card io to work is fairly straightforward" | ❌ 与证据不符：Linux 侧零 mmcblk，卡由 RTOS 以块设备形式暴露 |
