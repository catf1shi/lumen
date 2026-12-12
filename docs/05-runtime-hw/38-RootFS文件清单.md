# 38 · S5M2 rootfs 文件清单（从 RAM 直接读出）

> 建立日期：2026-11-28　|　证据等级：**A**（真机 RAM dump + squashfs 解析）
> 前置：docs/37（内存地图）、platform/socionext-pvc04v/
> 后续：**docs/47** 用完整镜像（3,541,669 B）复核了本文清单，修正 4 处（`lreg` 含义、`/usr/pvc` 路径、
> i2c/nanddump 等工具其实在 rfs2、982 inode 与 983 项的差额 = 硬链接），并补出完整启动链。

---

## 一、怎么拿到的

1. 由官方 DTS 的 bootargs 得知 `slram0 = 0x4_012A_0000`（4 MB，rootfs 明文）；
2. 服务模式 `0x75` 读 `idx 0x00950000` → `0x7368`（`"hs"`）→ 确认 squashfs；
3. 读超级块（96 B）→ 得到表区偏移：
   - inode 表 `0x3508F3`、目录表 `0x35A205`、fragment 表 `0x35EBC9`、lookup 表 `0x360A83`
4. 读目录表 18,884 B（`idx 0xAFD102` 起 9442 个半字）；
5. `tools/squashfs_dir.py` 解析 → **983 项**。

产物：
- `artifacts/ram/rootfs_dir.bin`（目录表原始 dump）
- `artifacts/ram/rootfs_listing.txt`（983 项清单）

## 二、超级块

```
magic hsqs | inodes 982 | block 128 KiB | bytes_used 3,541,669
squashfs 4.0 | compression 3 (LZO) | no_ids 4
inode 表 0x3508F3 | 目录表 0x35A205 | fragment 表 0x35EBC9 | lookup 表 0x360A83
```

**metadata block 未压缩**（头 `0xA000` = bit15 置位 + 长度 8192），所以目录表可直接读明文。

## 三、值得注意的条目

### 3.1 相机自带的内存/硬件工具

| 路径 | 说明 |
|---|---|
| `devmem2`、`devmem3`、`devmem3_ioctl` | **物理内存读写工具**（busybox/自研）|
| `/dev/exmem` | 外部内存设备节点（`pvc` buffer 驱动）|
| `mtd_debug`、`nanddump`、`flashcp`、`flash_erase`、`ubiformat` | NAND 直写工具 |
| `i2cdump`、`i2cset`、`i2cdetect` | I²C 直读直写 |
| `strace`、`ltrace`（`strace-log-merge`）| 调试工具 |

⇒ **只要能在相机上执行一条命令，就有完整的内存/NAND 读写能力**。

### 3.2 相机主程序

| 路径 | 推测 |
|---|---|
| `/sbin/ptpip` | PTP/IP 守护进程（PTP 服务端）|
| `/sbin/usbd` | USB 守护进程 |
| `/sbin/ua`、`/sbin/ua_p2`、`/sbin/uha` | 用户态应用（主控制程序）|
| `/sbin/psm`、`/sbin/picm`、`/sbin/nwa`、`/sbin/nws`、`/sbin/link` | 电源/图像/网络管理 |
| `/sbin/dfs`、`/sbin/lvdp`、`/sbin/dlna`、`/sbin/frameio` | 文件系统/视频/媒体 |
| `/usr/local/pvc/` | 松下私有程序目录 |
| `/www/cam.fcgi` | Web 控制接口（lighttpd）|

### 3.3 配置与菜单

| 路径 | 说明 |
|---|---|
| `/etc/menuxml/MC8223X_allmenu.xml` | **菜单定义全表** |
| `/etc/menuxml/MC8223_allmenu.xml` | 同族机型菜单 |
| `/etc/init.d/`（`rcS`、`S02-mount`、`usbgadget`、`mediastart`…）| 启动脚本 |
| `/etc/rtsp/rtsp_uri_audio`、`rtsp_uri_video` | RTSP 串流 |
| `/etc/hostapd.conf`、`wpa_supplicant.conf` | Wi-Fi |

### 3.4 内核模块（`/lib/modules/4.19.124/`）

```
pvc_eepromdrv.ko  nvmd.ko  usb_mem.ko  sdd.ko
pvc_dfs_lock.ko   pvc_pci_power.ko   iefwcpuiccdrv.ko  iefwcpuicsmdrv.ko
```

### 3.5 设备节点里暴露的硬件

`hdmac0–31`（DMA）、`icc0–15`（ICC）、`snrtos0/1/2_0..7`（**三核 RTOS 通信**）、
`xdmac0–7`、`ttyGS`（USB gadget 串口）、`usb_mem0`、`uhadev`、`pvc_eeprom`、`pvc_gpio`。

## 四、限制与后续

| 项 | 状态 |
|---|---|
| 目录表 | ✅ 已完整读出（983 项）|
| inode 表（37.9 KB）| ⏳ 未读（需要它才能定位文件数据块）|
| 文件内容 | ⏳ 需 inode 表 + LZO 解压（`compression=3`）|
| 读取预算 | 每次 USB 拔插约 500–900 次读（1–2 KB）|

## 五、复现

```bash
# 目录表（自动等待拔插续读）
bash tools/dump_dir.sh
# 解析
python3 tools/squashfs_dir.py artifacts/ram/rootfs_dir.bin --offset 1 \
        --out artifacts/ram/rootfs_listing.txt
```
