# 两个 rootfs 的共享库全量分析：编解码 / 格式 / RTOS 通信

> 结论日期：2026-11-29　|　对象：`artifacts/ram/rfs1.image`（3,541,669 B）、`artifacts/ram/rfs2.image`（19,063,281 B）
> 方法：**纯离线静态**。squashfs 解析 + `nm -D` + `objdump` + 直接字节解析；没有连接相机。
> 证据分级：**【已验证】** = 指令/字节直接可见且语义闭环；**【强推断】** = 多条独立静态证据收敛；
> **【推测】** = 需要真机 dump 才能确认。
>
> 与既有文档的关系：本文**补上了 `binaries.md` §4.5 自己标出的缺口**（"`libDFSLib.so` 是唯一能给出
> 请求体 208 B 完整命令表的东西"）；对 `binaries.md` §4.2 有一处**修正**（见 §4.5）；
> 改正了"rfs1 `/usr/lib` 167 个库"的口径（那 167 是**目录项**，其中 159 个是软链，
> 真正的 ELF 只有 **3** 个，见 §1.2）。

---

## 〇、一页速览

| # | 问题 | 答案 | 等级 |
|---|---|---|---|
| 1 | 两个镜像里有多少个 `.so` | **281 个普通文件**（rfs1 64 + rfs2 217），22.8 MB；另有 204 个符号链接，不计 | 已验证 |
| 2 | 哪些是厂商自己的 | **9 个**在 `/usr/pvc/lib`（Panasonic 自研，共 246 KB）+ **4 个** AOSP/BlueZ 但用厂商工具链编译 | 已验证 |
| 3 | **有没有 H.265 编码器的用户态库** | **没有。一个都没有。** 全库/全二进制 x265/x264/libavcodec/ffmpeg 指纹 **0 命中**；无 `/dev/video*`、无 V4L2、无编码器驱动模块 | 已验证（强否定） |
| 4 | 那编码在哪 | **在 RTOS**。Linux 侧只有"参数"：`psm` 里 JPEG 一块（5 字段）+ H.264/H.265 各一块 **16 字段的参数结构体**（§8），经 `/tmp/unix_sockstream_psm_lvdp` 交给 `lvdp` | 已验证（字段）/ 强推断（去向） |
| 5 | `libDFSLib.so` 还有什么能力 | **7 个 `DFSLib_*` + 7 个 `com_socket_*`**；把 **208 B 固定帧** 用 **5 个操作码 0x53–0x57** 送进 `/tmp/unix_sockstream_dfslib`；**它是 client，`dfs` 是 server** | 已验证（§4） |
| 6 | 除 `libiefwcpu` 还有谁碰 `/dev/icc*`、`/dev/icsm` | **没有**。ICC/ICSM 只有 `libiefwcpu.so` 一个入口；`/dev/exmem` 只有 `libpvc.so` + `libpvc_eeprom.so` | 已验证 |
| 7 | `psm` 依赖什么 | **11 个 `DT_NEEDED` + `RPATH=/usr/pvc/lib`**；**没有 `libiefwcpu`** ⇒ psm 不直接和 RTOS 说话 | 已验证（§6） |
| 8 | 有没有 `GetCapability`/`IsSupported`/`CheckFormat` | **没有**。厂商库 0 个这类导出。格式能力是 `psm` 里的**静态表 + 型号码跳转**，不是一个 API | 已验证（§7） |
| 9 | 谁启动这些进程 | `net` **fork+execl** `{picm, link, lvdp, linuxutil, frameio}`；`nwa`/`dfs`/`usbd`/`net` 由 `/etc/init.d/*` 拉起；**`psm` 的父进程没找到** | 已验证（前两项）/ 缺口 |

**一句话**：这套 rootfs 里**没有任何多媒体编解码实现**——它是一套"控制面"：`psm` 存格式/参数，
`nwa` 收发 RTOS 事件，`lvdp`/`frameio`/`picm` 通过 `/dev/exmem` 直接读写 RTOS 的共享内存，
`ua`/`ua_p2` 通过 `libDFSLib` 把 USB 扇区请求转发给 `dfs`。**像素不在 Linux 这边。**

---

## 一、方法与可复现基线

### 1.1 新增工具 `analysis/tools/libinv.py`

`tools/rfs{1,2}_image.py` 只能 `list` / `cat` 单个文件；普查 281 个 `.so` 需要三件它不给的事，
因此新增一个自包含工具（与 `analysis/tools/` 其余脚本同风格，只用系统 python3）：

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research

python3 analysis/tools/libinv.py list                 # 281 行：fs / size / vendor|generic / path
python3 analysis/tools/libinv.py list --vendor        # 只要厂商库（13 个）
python3 analysis/tools/libinv.py extract --out /tmp/libinv
python3 analysis/tools/libinv.py exports --out /tmp/libinv --grep '^(CPU_|pvc_|DFSLib_)'
python3 analysis/tools/libinv.py scan-dev             # 谁碰 /dev/icc|icsm|exmem|mem
python3 analysis/tools/libinv.py scan-kw              # codec/format 关键字
python3 analysis/tools/libinv.py dyn                  # 全量 DT_NEEDED/SONAME/RPATH
```

`extract` 落盘 `<out>/<fs>/<path>` + `<out>/inventory.tsv`，后四个子命令都从它读，便宜可重跑。
本文所有路径都按 extract 后的形式写，例如 `/tmp/libinv/rfs1/usr/pvc/lib/libiefwcpu.so`。

### 1.2 坑一：符号链接的 `size` 是**目标路径长度**

`squashfs inode` 对 symlink 报的 `size` 不是文件大小。直接取镜像 listing 会凭空造出一堆
36–47 字节的"库"：

```console
$ python3 tools/rfs1_image.py list | grep -c '\.so'          # 269  ← 目录项（含软链）
$ grep -cE '^-' artifacts/rfs1_tree.lst | head -1           # 239  ← 全部普通文件
$ grep -E '^-' artifacts/rfs1_tree.lst | grep -c '\.so'     # 65   ← 含 1 个假阳性，见下
$ grep -c '^l' artifacts/rfs1_tree.lst                      # 204  ← 软链总数
$ python3 tools/rfs2_image.py list | grep -c '\.so'          # 217  ← rfs2 全是普通文件
```

`/usr/lib` 单独看更刺眼：

```console
$ grep -E '^-(.*) /usr/lib/.*\.so' artifacts/rfs1_tree.lst | wc -l   # 3
$ grep -E '^l(.*) /usr/lib/.*\.so' artifacts/rfs1_tree.lst | wc -l   # 159
$ grep -E '^-(.*) /usr/lib/.*\.so' artifacts/rfs2_tree.lst | wc -l   # 200
```

> 任务描述里的"rfs1 `/usr/lib` 167 个库"与这里 3+159=162 差 5，是 `grep` 口径差异
> （`libc.so` 这类链接脚本、`libxt_*.so` 的大小写、是否有尾随空格）。
> **不影响结论**：rfs1 `/usr/lib` 里真正的 ELF **只有 3 个**（`libkmod`、`libprocps`、链接脚本 `libc.so`）。

原因在 `artifacts/rfs1_tree.lst` 里一目了然——**rfs1 的绝大多数库是指向 rfs2 的软链**：

```
lrwxrwxrwx     0:0            28  /lib/libanl-2.27.so -> /mnt/rfs2/lib/libanl-2.27.so
lrwxrwxrwx     0:0            34  /usr/pvc/lib/libDFSLib.so -> /mnt/rfs2/usr/pvc/lib/libDFSLib.so
```

> 这就是为什么 `libiefwcpu/libnetutil/libpvc/libpvc_eeprom` 只在 rfs1 是真文件，而
> `libDFSLib/libnfs/libipsearch/libparson/libpcurl` 只在 rfs2 是真文件——**它们是同一个 `/usr/pvc/lib`**，
> 被两次 squashfs 分层。`LD_LIBRARY_PATH=/usr/pvc/lib` + `netstart` 里
> `mount -t squashfs -r /dev/mtdblock1 /mnt/rfs2` 就是这个分层的来源（【已验证】，见 `/etc/init.d/netstart`）。

**结论**：`rfs1` + `rfs2` 合计 **281 个真库**（22.8 MB），不是 167+200=367。
> 另有 1 个假阳性要剔掉：`/lib/modules/4.19.124/modules.**so**ftdep` —— 名字里含 `.so` 但不是库。
> `libinv.py` 用 `\.so($|\.)` 过滤掉了它（所以 65 → 64）。

### 1.3 坑二：macOS 大小写不敏感，xtables 有 9 对碰撞

rfs2 `/usr/lib/xtables/` 里 `libxt_mark.so` 与 `libxt_MARK.so`（`libxt_set`/`libxt_SET`、
`libxt_tos`/`libxt_TOS` …）都是**独立的普通文件**。APFS 默认大小写不敏感，落盘会互相覆盖。
`libinv.py extract` 会显式报这 9 个碰撞；分析它们（iptables match 扩展）对本任务无价值，
本文的结论**不依赖**这 9 个文件。

### 1.4 坑三：macOS 没有 `readelf`

```console
$ command -v readelf greadelf llvm-readelf      # 全部不存在
$ objdump --version | head -1                   # Apple LLVM 17.0.0（llvm 工具，支持 elf64-littleaarch64）
$ nm -D artifacts/rfs1/pvc/libiefwcpu.so | head -3   # llvm-nm 对 aarch64 ELF 工作正常
```

所以：`DT_NEEDED` 用 `objdump -p | grep NEEDED`，段表用 `objdump -h`，符号用 `nm -D`。
需要 VA↔文件偏移换算时用 `libinv.ELF`（30 行手写解析，只支持 ELF64-LE）。

---

## 二、库清单表

### 2.1 分布

| 目录 | rfs1 | rfs2 | 说明 |
|---|---:|---:|---|
| `/lib`（glibc 家族） | 18 | 12 | libc / libpthread / libm / ld / libresolv … |
| `/lib/security`（PAM 模块） | 39 | 0 | 与相机功能无关（`login` 用） |
| `/usr/lib`（通用 OSS） | 3 | 47 | openssl / curl / xml2 / nl / dns / fuse … |
| `/usr/lib/xtables` | 0 | 112 | iptables match 扩展，噪音 |
| `/usr/lib/lighttpd` | 0 | 28 | Web 服务器模块 |
| `/usr/lib/ssl/engines` | 0 | 12 | OpenSSL engine（`libchil`/`libcswift`… 全是不用的） |
| `/usr/lib/tc` | 0 | 1 | 流量整形 |
| **`/usr/pvc/lib`** | **4** | **5** | **厂商自研，本任务的重点** |
| 合计 | **64** | **217** | **281** |

### 2.2 厂商库全表（9 个，`/usr/pvc/lib`，共 246,200 B）

`GCC: (GNU) 7.3.0`（Linaro）+ Panasonic 路径，两个独立指纹互相印证。

| 路径 | 大小 | 命名导出 | 关键导出符号（全部列） | 用途 |
|---|---:|---:|---|---|
| `/usr/pvc/lib/libipsearch.so` | 80,800 | 90 | `Ips_*`、`EncryptNTLMv2`、`EncryptLMv2`、`Asn1PackLen`、`Asn1SetTag`、`send_smb2_negotiate`、`smb2_session_setup`、`smb2_tree_connect`、`smb2_create` | **SMB2 客户端**（网络设备发现 / 找 Windows 共享） |
| `/usr/pvc/lib/libnfs.so` | 40,560 | 80 | `NFS_init/mount/open/read/write/stat/readdir/seek64/statfs/rename/mkdir/rmdir/chmod/close` | **NFS v3 客户端**（存到 NAS） |
| `/usr/pvc/lib/libparson.so` | 35,064 | 103 | `json_parse_string`、`json_object_get_*`、`json_object_dotget_object`、`json_value_free` | JSON（parson，MIT，**厂商重新编译过**） |
| `/usr/pvc/lib/libnetutil.so` | 35,096 | 66 | `NETUTIL_GetConfigModelNumber`、`NETUTIL_GetConfigModelInfo`、`NETUTIL_GetConfigVideoSystem`、`NETUTIL_GetConfigMediaKind`、`NETUTIL_SetModelConfig`、`NETUTIL_GetLvClientType`、`NETUTIL_GetRtspPort`、`NETUTIL_GetInitStreamType`、`NETUTIL_UpdateNvRam`、`NETUTIL_WiFiDrvLoad`、`NETUTIL_SetTimeZone` | **配置管理**（读 `/tmp/NETUTIL_Config_*`）。**`GetConfigVideoSystem` / `GetLvClientType` / `GetInitStreamType` 是"格式相关"的唯一库级入口** |
| `/usr/pvc/lib/libiefwcpu.so` | 14,216 | 17 | `CPU_Initialize`、`CPU_Icc_{Open,Close,Read,Write}`、`CPU_Icc_{Read,write}_lock`、`CPU_Icsm_{Open,Close,GetBlock,FreeBlock,MemoryMap,MemoryUnmap,GetPhysicalAddress,GetVirtualAddress,GetLength}`、`icsm_block_lock` | **唯一 ICC/ICSM 库**（§5） |
| `/usr/pvc/lib/libpvc.so` | 10,168 | 14 | `pvc_mem_open`、`pvc_mem_open_no_sync`、`pvc_mmap`、`pvc_munmap`、**`pvc_exmem_cache_flush_dcache`**、`pvc_memcpy_to_be`、`pvc_memcpy_from_be`、`pvc_convaddr_be2nw`、`pvc_convaddr_nw2be`、`pvc_escape_xml`、`PVC_EvtFilter`、`PVC_NetEvt_{recv,send}Filter`、`pvc_alib_initialized` | **`/dev/exmem` 唯一封装**（§5.2） |
| `/usr/pvc/lib/libDFSLib.so` | 10,144 | 14 | `DFSLib_{Init,Exit,DeviceOpen,DeviceClose,DeviceSectorRead,DeviceSectorWrite,DeviceGetGeoInfo}` + `com_socket_{create,bind,listen,connect,accept,mk_server,mk_client}` | **DFS RPC 客户端**（§4，本文重点） |
| `/usr/pvc/lib/libpcurl.so` | 10,128 | 16 | `pcurl_{init,term,open,close,send,abort}`、`pcurl_set_{header,post_contents,put_contents,verify}`、`pcurl_ws_{connect,send_text,recv,close}` | libcurl 的 C++ 包装 + **WebSocket** |
| `/usr/pvc/lib/libpvc_eeprom.so` | 10,024 | 4 | `pvc_eeprom_{init,exit,read,write}` | EEPROM（走 `/dev/pvc_eeprom` + `/dev/exmem`） |

**注意这 9 个库的定位**：全部是 **I/O / 配置 / 协议**，没有一个碰像素。
最大的 `libipsearch`（80 KB）是 SMB2，第二大的 `libnfs` 是 NFS。

### 2.3 厂商工具链编译的第三方库（4 个，不是 Panasonic 写的）

| 路径 | 大小 | 内容 | 为什么列出来 |
|---|---:|---|---|
| `/usr/lib/libbluetoothdefault.so.0.0.0` | 2,412,920 | BlueZ/Android BT stack：`A2D_*`（aptX/SBC/AAC 编解码）、`AVCT_*`、`AVDT_*`、`AVRC_*`、`BTM_*` | 全镜像**最大**的库（2.3 MB），名字里带 encoder/decoder，**极易被误判为"编解码库"**——它编的是**音频**（aptX/SBC/AAC），与 H.26x 无关 |
| `/usr/lib/libbt-vendor.so.0.0.0` | 80,648 | Broadcom/Qualcomm BT HCI vendor transport | 同上 |
| `/usr/lib/libaudioa2dpdefault.so.0.0.0` | 39,440 | AOSP `libhardware` 音频 HAL（hash_map / allocator） | 同上 |
| `/usr/lib/libhardware.so.0.0.0` | 10,080 | AOSP `hw_get_module` | `btapp` 的依赖 |

判定依据：`objdump -p` 显示 SONAME `libbluetoothdefault.so.0` 等 AOSP 命名 + `GCC 7.3.0` 字符串
（Debian/Buildroot 那批库没有这个字符串）。

### 2.4 通用库（其余 268 个）——与本任务无关，但列出关键几个

| 路径 | 大小 | 关键导出 | 被谁用 |
|---|---:|---|---|
| `/usr/lib/libcurl.so.4.8.0` | 423,640 | `curl_easy_*`、`curl_mime_encoder` | `psm` / `picm` / `frameio` |
| `/usr/lib/libexpat.so.1.6.7` | 194,696 | `XML_ParserCreate` 等 | `psm`（解析 `menuxml`） |
| `/usr/lib/libxml2.so.2.9.7` | 1,423,384 | `xmlParse*` | lighttpd / dlna |
| `/usr/lib/libssl.so.1.0.2` + `libcrypto.so.1.0.2` | 375,560 + 1,749,616 | `SSL_*` / `EVP_*` | `ptpip`（PTP over IP）、`lvdp`、`picm`、`dlna` |
| `/usr/lib/libfcgi.so.0.0.0` + `libfcgi++.so.0.0.0` | 39,560 + 1,307,408 | `FCGI_Accept` | lighttpd → `cam.fcgi` |
| `/lib/libc-2.27.so`、`libpthread`、`libm`、`ld-2.27.so` | 1,316,888 / 97,720 / 690,136 / 124,560 | glibc 全套 | 所有进程 |

其余：`libdns/libisc/libisccfg/libirs/libomapi/libdhcpctl`（ISC BIND/DHCP 套件）、
`libnl-*`（netlink）、`libfuse`、`libusb-1.0`、`libimobiledevice`/`libplist`/`libusbmuxd`、
`libpng16`、`libbz2`、`libpcre*`、`libstdc++`、`libsmartcols`/`libfdisk`/`libmount`/`libblkid`（util-linux）、
`libpam*`（39 个 PAM 模块）。**全部与编解码无关。**

### 2.5 名字里带关键字的库——**全是噪音**

任务要求找 `pvc/panasonic/codec/video/media/h26/avc/hevc/isp/raw`。实际命中：

```bash
python3 analysis/tools/libinv.py list | grep -iE 'pvc|panasonic|codec|video|media|h26|avc|hevc|isp|raw'
```

| 命中 | 真相 |
|---|---|
| `/usr/pvc/lib/*`（9 个） | 真正的厂商库，但**没有一个是编解码**（见 2.2） |
| `libbluetoothdefault`（`A2D_*encoder*`、`AVRC_IsValidAvcType`） | **音频** aptX/SBC/AAC + AVRCP 的 `avc`（Audio/Video Control 协议，不是 H.264 AVC） |
| `libaudioa2dpdefault` | AOSP 音频 HAL |
| `libpng16`（`png_set_iCCP`） | ICC **色彩配置**，不是 ICC 消息通道 |
| `libpcrecpp` / `libfcgi++` / `libstdc++`（`__codecvt_utf8`） | C++ `codecvt` locale 转换 |
| `libdns`（`dns_rpz_decode_cname`）、`libisc`（`*_decodestring`） | DNS/Base32 |
| `libimobiledevice`（`debugserver_encode_string`） | iOS 调试协议 |
| `libffi`（`ffi_raw_call`）、`libnl`（`bitrate`） | 假阳性 |

**没有任何"媒体/视频/编解码"命名的库。**

---

## 三、结论一：**Linux 侧不存在任何视频编解码实现**

这是本次普查最硬的一个**否定结论**，用四条独立证据闭环。

### 3.1 证据 A：编码器实现指纹 0 命中

x265/x264/ffmpeg/libavcodec 一定会在 `.rodata` 留下可辨识字符串（库名、版本、`x265_encoder_open`、
"CTU size"、"quadtree" 之类）。全 281 个库 + 96 个 ELF 二进制逐个扫：

```bash
python3 analysis/tools/libinv.py extract --out /tmp/libinv
# 库
find /tmp/libinv -name '*.so*' -type f | while read f; do
  strings -a "$f" | grep -aoiE 'x265|x264|libde265|vvenc|openh264|libavcodec|avcodec|quadtree|slice.?header' \
    | sort -u | sed "s|^|$f: |"
done
# 二进制：先把 /usr/pvc/bin/* 与 /sbin/*、/usr/sbin/* 的 ELF 导出来（本文用 work/libinv/allbin/）
# 复现方式见 §5 的 scan-dev 段落；或直接：
#   for p in /usr/pvc/bin/*; do python3 tools/rfs2_image.py cat $p --out /tmp/b/$(basename $p); done
find work/libinv/allbin -type f | while read f; do
  strings -a "$f" | grep -aoiE 'x265|x264|libde265|vvenc|openh264|libavcodec|avcodec' | sort -u | sed "s|^|$f: |"
done
```

结果：**两行空输出**。（`ctu` 这个小写子串在几十个库里命中，全是 `ctU`/`CtU` 之类的
base64/locale 表噪声，不在上表列出的模式里。）

### 3.2 证据 B：全库导出符号里没有编码器 API

```bash
python3 analysis/tools/libinv.py exports --out /tmp/libinv \
  --grep '(encoder|Encoder|hevc|HEVC|h26[45]|H26[45]|bitrate|Bitrate|framerate|Framerate|gop)'
```

`--grep` 是大小写敏感的 python 正则（`libinv.py` 边有 `KW` 常量，`scan-kw` 用的是 `re.I` 版本）。

去掉 `codecvt` 噪声后，唯一命中的是 `libbluetoothdefault` 的 **`A2D_aptx_encoder_init` /
`A2D_aptx_hd_encoder_init`**——**aptX 音频编码器**，且仅此一家。

### 3.3 证据 C：没有设备节点、没有驱动

```bash
# 全库 + 全二进制扫 /dev/video*、V4L2、ISP、CSI、DMA
for f in $(find /tmp/libinv work/libinv/allbin -type f); do
  strings -a "$f" | grep -aoE '/dev/(video[0-9]*|v4l[a-z-]*|isp[0-9]*|mipi[0-9]*|csi[0-9]*|media[0-9]*)'
done | sort -u
# → 空
```

`/lib/modules/4.19.124/extra/` 的模块清单也印证：

```
iefw_cpu_gctestdrv.ko   iefwcpuiccdrv.ko  iefwcpuicsmdrv.ko  nvmd.ko
pvc_dfs_lock.ko  pvc_eepromdrv.ko  pvc_pci_power.ko  pvc_pci_power_wifi.ko
sdd.ko  usb_mem.ko  wlan.ko  xhdmac_drv_linux.ko
```

**没有 `v4l2`、没有 `venc`、没有 `dwc3-video`、没有 ISP 驱动。** 只有 ICC/ICSM（核间通信）、
SD（`sdd.ko`，459 KB）、EEPROM、WiFi、USB gadget mem。

### 3.4 证据 D：关键字只出现在"参数名"和"文件容器名"里

`strings -a /usr/pvc/bin/psm | grep -i 'h26\|hevc\|codec\|bitrate'` 命中的是
`----- set_h264[ch:%d] -----`、`mp4hevc_30p_72mbps_4k_10bit`、`PsmCmd_Rtp_CreateQosVideoStartInfoH265`
这类**配置项/调试打印/描述串**（§8）。

### 3.5 那编码到底在谁那边

三条线索指向 RTOS（Socionext Milbeaut M20V 的 ICC 三核）：

1. `psm` 的格式表（`analysis/psm.md`：`0x475200`，179 × `{u64 码, u64 名字指针}`）
   **名称不发出去**，发的是 `(NetType, index)` 两个整数 —— 名字只是给 `strcmp` 用的标签；
2. 全 rootfs **没有任何一帧像素的产出者**：`frameio` 只是把 `/dev/exmem` 里的帧拷出来写成文件
   （`pvc_memcpy_from_be` + `fopen/fwrite`），`picm` 有 ` [o] resize : %d ` 但那是**缩略图元数据**，
   `dlna` 只拼 `DLNA.ORG_PN=JPEG_{TN,SM,MED,LRG}` 的 **MIME 描述**（内容是 SD 卡上**已有**的 JPEG/MP4）；
3. `analysis/rtos.md` §5.1/§5.2 在 RTOS 窗口里命中了 `3840×2160` 的几何钳制和一个
   `码 → 分辨率` 解码函数 —— 分辨率归 RTOS 管。

**【强推断】** H.264/H.265 编码器跑在 ICC/RTOS 核上；Linux 只负责
(a) 把用户选的格式翻成整数码，(b) 把码和码率/帧率塞进 ICC/ICSM 消息，(c) 从共享内存取回码流。
**这条推断的反面同样成立且更有用：想在 Linux 侧"改码率/改分辨率"，没有库可以 hook，
只能改 `psm` 的表或改发给 RTOS 的那两个整数。** 这与 `analysis/psm.md` 的结论一致。

---

## 四、`libDFSLib.so`：完整导出 + 协议还原

`/usr/pvc/lib/libDFSLib.so` 10,144 B，`ELF 64-bit LSB shared object, ARM aarch64, stripped`，
`GCC 7.3.0`，`DT_NEEDED: libpthread.so.0, libc.so.6`（**没有别的依赖，没有 dlopen**）。

### 4.1 完整导出符号表（14 个，**这就是全部**）

```console
$ nm -D --defined-only /tmp/libinv/rfs2/usr/pvc/lib/libDFSLib.so
0000000000001320 T DFSLib_DeviceClose
0000000000001588 T DFSLib_DeviceGetGeoInfo
0000000000001258 T DFSLib_DeviceOpen
00000000000013e8 T DFSLib_DeviceSectorRead
00000000000014b8 T DFSLib_DeviceSectorWrite
0000000000001218 T DFSLib_Exit
00000000000011b0 T DFSLib_Init
00000000000120f8 B __bss_end__
00000000000120bc B __bss_start
00000000000120bc B __bss_start__
00000000000120f8 B __end__
00000000000120f8 B _bss_end__
00000000000120bc D _edata
00000000000120f8 B _end
0000000000001674 T _fini
0000000000000c48 T _init
0000000000000f70 T com_socket_accept
0000000000000ec8 T com_socket_bind
0000000000000f20 T com_socket_connect
0000000000000eb8 T com_socket_create
0000000000000f18 T com_socket_listen
0000000000001020 T com_socket_mk_client
0000000000000f80 T com_socket_mk_server
```

**关键：除了 7 个 `DFSLib_*`，它还导出了 7 个通用 `com_socket_*`。**
`com_socket_mk_server`/`mk_client`/`bind`/`listen`/`accept` 是完整的 AF_UNIX 服务端+客户端脚手架，
**任何链接了 `libDFSLib` 的进程都白拿一套 socket 工具**（`ua`/`ua_p2` 就是这样）。

`DFSLib_DeviceGetGeoInfo` 也值得单独点出：它返回 **2×u64 = 16 B 的几何信息**
（扇区数 / 扇区大小），即**"这个设备有多大"可以被任意调用方问出来**。

### 4.2 它是 client，`dfs` 是 server

`DFSLib_Init`（`0x11b0`）反汇编（`objdump -d --no-show-raw-insn`）：

```asm
11b4: adrp x0, 0x1000
11b8: add  x0, x0, #0x730        ; = 0x1730 = "/tmp/unix_sockstream_dfslib"
11c8: bl   0xca0 <com_socket_mk_client@plt>
11cc: str  w0, [x19, #0xb8]      ; 全局 fd（0x120b8）
11d0: tbnz w0, #0x1f, 0x11f8     ; <0 -> perror("[DFSLib:ERR] com_socket_mk_client"), ret 0xffff
11d8: adrp x0, 0x12000
11dc: add  x0, x0, #0xc8          ; = 0x120c8，全局 mutex
11e0: bl   0xd10 <pthread_mutex_init@plt>
```

没有 `bind`/`listen` 路径。**`libDFSLib` 主动 `connect("/tmp/unix_sockstream_dfslib")`**，
`com_socket_mk_client` 内部是 `connect` 失败就 `usleep(3000)` 重试的死循环。

> 这一条与 `binaries.md` §4.1 记的 "`/tmp/unix_sockstream_dfslib` ← `dfs` 里有 `connect(0x401968)`"
> 不冲突：`dfs` 里那个 `connect` 是它**做客户端**去连 `/tmp/unix_sockstream_dfs_th` 用的；
> 作为 `_dfslib` 这一端，`dfs` 必须是 `listen` 侧。**【已验证】**（本库这边 `bind`/`listen` 完全缺席）。

### 4.3 传输层：**固定 208 B 请求 + 固定 208 B 应答，一把 mutex 串行化**

内部静态函数 `send_recv`（`0x1080`）：

```asm
1080: stp  x29, x30, [sp, #-0x30]!
108c: adrp x20, 0x12000
1094: add  x20, x20, #0xc8          ; = 0x120c8，全局 mutex
1098: adrp x21, 0x12000
10a4: mov  x0, x20
10a8: bl   0xdc0 <pthread_mutex_lock@plt>
10ac: ldr  w0, [x21, #0xb8]         ; 全局 fd
10b0: mov  x2, #0xd0                ; = 208
10b4: mov  x1, x22                  ; 请求缓冲
10b8: bl   0xd40 <write@plt>
10bc: cmp  x0, #0xd0
10c0: b.eq 0x10f0                   ; 长度不对 -> perror("[DFSLib:ERR] send_recv (write error)")
...
10f0: ; 清零应答缓冲，然后
      read(fd, resp, 208)
      ; 回读到的 func code 在 resp+0xdc，与请求不符 -> "send_recv (type error)"
```

所以协议是**同步、单连接、长度恒为 208**。`strings` 里的三条错误串正好对应三个失败面：

```
[DFSLib:ERR] send_recv (write error)
[DFSLib:ERR] send_recv (read error)
[DFSLib:ERR] send_recv (type error)      ← 应答里的操作码回显不匹配
```

### 4.4 208 B 帧结构（**补上 `binaries.md` §4.5 的缺口**）

`DFSLib_DeviceOpen`（`0x1258`）/ `DeviceSectorRead`（`0x13e8`）/ `DeviceSectorWrite`（`0x14b8`）
三个函数的栈帧完全相同（`stp x29,x30,[sp,#-0x1b0]!`，缓冲基址 = `x29+0x10`），
`DFSLib_DeviceGetGeoInfo`（`0x1588`）帧大 16 B，缓冲基址 = `x29+0x20`（多存了 `x19`），
**结构体布局完全一致**，只是内部偏移在反汇编里表现为 `x29+0x10+off` vs `x29+0x20+off`。

| 偏移 | 类型 | 含义 | 证据 |
|---:|---|---|---|
| `+0x00` | u32 | **固定 = 1**（协议版本 / 消息类型） | `mov w1,#1; str w1,[x29,#0x10]` |
| `+0x04` | — | 0（`stp xzr` 覆盖） | |
| `+0x10` | u32 | **操作码**（见 4.5） | `str w4,[x29,#0x20]`，`w4` 来自 `mov w4,#0x5?` |
| `+0x18` | u32 | 设备句柄（调用方 arg0） | `str w0,[x29,#0x28]` |
| `+0x20` | u64 | **数据缓冲地址**（Read/Write 的 arg1） | `str x6,[x29,#0x30]` |
| `+0x28` | u32 | 起始扇区号（arg2） | `stp w2,w3,[x29,#0x38]` |
| `+0x2c` | u32 | 扇区数（arg3） | 同上 |
| `+0xc0` | u64 | **指向本帧自身的指针** | `str x3,[x29,#0xd0]` |
| `+0xc4` | u64 | 0 | `stur xzr,[x29,#0xd4]` |
| `+0xcc` | u32 | 0 | `str wzr,[x29,#0xdc]` |
| **合计** | | **`0xd0` = 208 B** | `mov x2,#0xd0` 的 `write` |

**应答**（`read` 回同一块缓冲）：`+0xdc` = **操作码回显**（`ldr w1,[x29,#0xec]` 然后
`cmp w1, #0x55`）；`DeviceGetGeoInfo` 额外在 `+0xe0` 返回 **16 B 几何信息**
（`ldp x2,x3,[x29,#0x100]; stp x2,x3,[x19]`）。

> ✅ **这一帧是完整初始化的**（与 `CPU_Icc_Write` 的 `+2..+3` 未初始化**不同**）：
> `stp xzr, xzr, [x4, #k]`（`x4 = base+0x04`，`k = 0,0x10,0x20,0x30,…,0xb0`）恰好覆盖
> `+0x04..+0xc3` 连续区间，加上 `stur xzr,[x29,#0xd4]`（`+0xc4..+0xcb`）与
> `str wzr,[x29,#0xdc]`（`+0xcc..+0xcf`），**208 字节里没有一字节是栈垃圾**。
> 这一点比 `libiefwcpu` 干净——`dfs` 拿到的帧是可复现的。

### 4.5 操作码表（5 个，全新）

| 操作码 | 函数 | `+0x20` | `+0x28/+0x2c` | 应答 |
|---:|---|---|---|---|
| `0x53` | `DFSLib_DeviceOpen` | — | — | `+0xdc` 回显 |
| `0x54` | `DFSLib_DeviceClose` | — | — | `+0xdc` 回显 |
| `0x55` | `DFSLib_DeviceSectorRead` | 缓冲区地址 | 扇区 / 扇区数 | `+0xdc` 回显 |
| `0x56` | `DFSLib_DeviceSectorWrite` | 缓冲区地址 | 扇区 / 扇区数 | `+0xdc` 回显 |
| `0x57` | `DFSLib_DeviceGetGeoInfo` | 出参指针 | — | `+0xdc` 回显 + `+0xe0` 16 B 几何 |

`0x53` 的证据：`0x127c: mov w4,#0x53` → `0x12c4: str w4,[x29,#0x20]` → `0x12dc: cmp w1,#0x53`。
其余同构。

#### 对 `binaries.md` §4.2 的一处修正

`binaries.md` 写："`+0x30` 208 B 请求体（**第一个 u32 是真正的操作码**，`dfs_exec_thread` 里叫 `ctx->cmd`）"，
并把它标为**推测**。本文的反汇编给出更精确的答案：

* 请求体 `+0x00` 恒为 **`1`**（类型/版本），**不是操作码**；
* 操作码在请求体 **`+0x10`**。

即 `ctx->cmd` 应该是 `*(u32*)(body + 0x10)`，而不是 `*(u32*)body`。这一条**仍然只是静态证据**
（`dfs` 侧的分发没展开），建议用真机 `strace -e write -x dfs` 抓一次 208 B 帧做最终确认。

### 4.6 能力评估：`libDFSLib` 到底给了什么

| 能力 | 谁能用 | 危害面 |
|---|---|---|
| 打开/关闭一个 dfs 后端设备 | `ua`、`ua_p2`，以及**任何 `LD_LIBRARY_PATH=/usr/pvc/lib` 的进程** | 句柄语义未明（第 0 个设备大概是 SD） |
| **按扇区读写** | 同上 | 这是**绕过 VFS 的块级读写**：不经过文件权限、不经过挂载、不受只读挂载保护 |
| 问几何（扇区数/字节/扇区） | 同上 | 泄露存储布局 |
| 通用 AF_UNIX socket 脚手架 | 同上 | 与 dfs 无关的**通用**能力 |

`ua` 的调用现场（`objdump -d --start-address=0x403a28 --stop-address=0x403a90 ua`）显示
缓冲区地址来自 **`ioctl(fd, 0x65, &{count, sector})`**，而 `ua` 打开的是
`/dev/g_ms`、`/dev/scullp0`（`scullp` 模块只在 `UA_USE_OLD_P2_VERSION=1` 时才 `modprobe`）。
**【推测】** 这正是 USB gadget 的 DMA 缓冲：Linux 侧只传一个"地址"，`dfs` 再按物理地址解析。
这一条**必须真机验证**（见 §10）。

---

## 五、RTOS 通信：谁碰 `/dev/icc*`、`/dev/icsm`、`/dev/exmem`

### 5.1 全量扫描（281 库 + 96 二进制，逐个字符串）

```bash
python3 analysis/tools/libinv.py scan-dev --out /tmp/libinv
for f in work/libinv/allbin/*; do
  h=$(strings -a "$f" | grep -aoE '/dev/(icc[0-9]*|icsm|exmem|mem|usb_mem|g_ms|scullp0)' | sort -u | tr '\n' ' ')
  [ -n "$h" ] && printf '%-42s %s\n' "$(basename $f)" "$h"
done
```

**库（只有 3 个，全部在 `/usr/pvc/lib`）**

| 库 | 节点 | 结论 |
|---|---|---|
| `libiefwcpu.so` | `/dev/icc0`、`/dev/icc`（`snprintf` 格式）、`/dev/icsm`、`/dev/mem` | **唯一的 ICC/ICSM 入口** |
| `libpvc.so` | `/dev/exmem` | **唯一的 exmem 封装** |
| `libpvc_eeprom.so` | `/dev/exmem`、`/dev/pvc_eeprom` | EEPROM |

**二进制**

| 二进制 | ICC (`libiefwcpu`) | `/dev/exmem` / 其它 |
|---|:-:|---|
| `nwa` | ✅ 全套（Icc + **Icsm 全部 7 个 API**） | `/dev/exmem` |
| `CpuTest` | ✅ 全套（含 `GetLength`/`GetPhysicalAddress`） | — |
| `usbd` | ✅ Icc 4 个 | `/dev/usb_mem` |
| `uha` | ✅ Icc 4 个 | — |
| `frameio` | **只 `DT_NEEDED libiefwcpu`，不导入任何 `CPU_*`** | — |
| `dfs`、`dlna`、`link`、`lvdp`、`linuxutil` | ❌ | **字面量 `/dev/exmem`**（`nwa` 也有，见上） |
| `devmem3`、`devmem3_ioctl`、`xhdmac_drv_test` | ❌ | **字面量 `/dev/exmem`**（调试工具，`devmem2` 改） |
| `psm`、`picm`、`ptpip`、`bt`、`frameio` | ❌ | 不写字面量，但 `NEEDED libpvc` 且调用 `pvc_mem_open`/`pvc_mmap`（`ptpip` 还有 `pvc_exmem_cache_flush_dcache`） |
| `nws` | ❌ | **字面量 `/dev/mem`**（直接物理内存！） |

### 5.2 结论

1. **除 `libiefwcpu.so` 之外，没有任何库操作 `/dev/icc*` 或 `/dev/icsm`。** 想发 ICC 报文，只有
   `CPU_Icc_Write()` 一条路（或自己 `open()` + `write()` 到 0666 的 `/dev/icc1..6`）。
2. **`/dev/exmem` 有两个库级封装**：`libpvc.so`（`pvc_mmap`/`pvc_exmem_cache_flush_dcache`）和
   `libpvc_eeprom.so`。前者被 `ptpip`、`lvdp`、`picm`、`dlna`、`link`、`psm`、`frameio`、`bt` 共用，
   **是"Linux 读 RTOS 共享内存"的唯一正规通道**。
3. `frameio` 对 `libiefwcpu` 的依赖是**死依赖**（`readelf`-等效的 `objdump -p` 有 `NEEDED`，
   但 `nm -D -u` 里 0 个 `CPU_*`）——不要据此认为它也走 ICC。
4. `nws` 里有字面量 `/dev/mem`（原本是给 `devmem` 类调试工具用的），**这是另一个需要单独确认的面**。

---

## 六、`psm` 依赖了哪些库

```console
$ python3 tools/rfs2_image.py cat /usr/pvc/bin/psm --out /tmp/psm.bin
$ objdump -p /tmp/psm.bin | grep -E 'NEEDED|RPATH'
  NEEDED       libnetutil.so
  NEEDED       librt.so.1
  NEEDED       libpvc.so
  NEEDED       libnfs.so
  NEEDED       libipsearch.so
  NEEDED       libexpat.so.1
  NEEDED       libpcurl.so
  NEEDED       libcurl.so.4
  NEEDED       libparson.so
  NEEDED       libpthread.so.0
  NEEDED       libc.so.6
  RPATH        /usr/pvc/lib
```

（`/tmp/psm.bin` 与 `artifacts/ram/psm.bin` 逐字节相同，`sha256 = f737abea65a98f35…`。）

**但 `DT_NEEDED` 不等于"真的用了"。** 把 `nm -D -u` 按前缀归类后，实际导入是：

```bash
nm -D -u /tmp/psm.bin | awk '{print $NF}' | grep -oE '^[A-Za-z]+_' | sort | uniq -c | sort -rn
#   26 NFS_        23 NETUTIL_    14 json_       12 pthread_     7 pvc_
#    7 pcurl_       6 XML_         6 mq_          4 inet_        3 timer_
#    3 epoll_       1 PVC_         1 get_
```

| 库 | psm 实际导入的符号 | 用途 |
|---|---|---|
| `libnetutil.so` | **23 个 `NETUTIL_*`**：`GetConfigModelNumber`、`GetConfigModelInfo`、`GetConfigVideoSystem`、`GetConfigServiceMode`、`GetConfigUseLan`、`GetConfigVersionStr`、`SetInitStreamType`、`SetLvClientType`、`SetRtspPort`、`SetDefaultGateway`、`SetUtcDate`、`GetIpAddr`、`GetNetMask`、`GetEtherDevName`、`GetMacAddrFromIp`、`IsApMode`、`IsLan`、`ConvIpArray2Str`、`ConvIpStr2Array`、`DivideValue`… | **型号码 + 网络/流配置**（读 `/tmp/NETUTIL_Config_*`） |
| `libpvc.so` | **7 个 `pvc_*` + `PVC_NetEvt_sendFilter`**：`pvc_mem_open`、`pvc_mmap`、`pvc_munmap`、`pvc_memcpy_from_be`、`pvc_memcpy_to_be`、**`pvc_convaddr_be2nw`**、`pvc_escape_xml` | **直接读 RTOS 侧结构体**（大端→本机序），并把事件发出去 |
| `libnfs.so` | **26 个 `NFS_*`**（`init/mount/open/read/write/stat/readdir/mkdir/chmod/close`…） | 直存 NAS。**这是 psm 里最大的一块功能**，不是"顺带依赖" |
| `libparson.so` | **14 个 `json_*`**（含 `json_object_dotset_*` / `json_serialize_to_string_pretty`） | 云/REST 报文 |
| `libpcurl.so` | **7 个 `pcurl_*`**（`init/open/send/close/abort/set_header/set_post_contents`） | HTTP（`frame.io` 等） |
| `libexpat.so.1` | **6 个 `XML_*`**（`ParserCreate/Parse/SetElementHandler/SetCharacterDataHandler/…`） | 解析 `menuxml` 菜单定义 |
| `librt` / `libpthread` / `libc` | `timer_*`×3、`pthread_*`×12、`mq_*`×6、`epoll_*`×3、`inet_*`×4 | POSIX 定时器 / 线程 / **消息队列 `mq_open`** / epoll |
| **`libipsearch.so`** | **0 个** | ⚠️ **纯死依赖**：`DT_NEEDED` 里有，`nm -D -u` 里没有任何 `Ips_*` / `smb*` / `Encrypt*` |
| **`libcurl.so.4`** | **0 个直连** | 由 `libpcurl` 传递依赖（psm 里的 `curl_*` 命中全是 `pcurl_*` 的子串） |

### 6.1 两个"负结果"比正结果更重要

1. **`psm` 不依赖 `libiefwcpu.so`。** 它不能发 ICC 报文、不能用 ICSM。
   全 `psm` 字符串里也没有 `/dev/icc`、`/dev/icsm`。
   ⇒ **"改 `psm` 的格式表"最多只能改到"送给 `lvdp` 的那份参数"，改不到"送给 RTOS 的那条 ICC 消息"。**
2. **`psm` 不 dlopen 任何东西。** `nm -D -u psm | grep -E 'dlopen|dlsym'` 为空；全镜像 96 个 ELF 里
   只有 `lighttpd` 用 `dlopen`（加载它的模块）。⇒ **不存在"运行时换一个编码器库"的攻击面。**

### 6.2 消息面：12 个 AF_UNIX socket（全部以 `psm` 命名）

```
/tmp/unix_sockstream_psm_inside      /tmp/unix_sockstream_psm_lvdp
/tmp/unix_sockstream_psm_cgi         /tmp/unix_sockstream_psm_frameio
/tmp/unix_sockstream_psm_dlna        /tmp/unix_sockstream_psm_picmate
/tmp/unix_sockstream_psm_fugu        /tmp/unix_sockstream_psm_lldpd
/tmp/unix_sockstream_psm_overnat     /tmp/unix_sockstream_psm_ustream
/tmp/unix_sockstream_nwa             /tmp/unix_sockstream_ptpip
```

**【强推断】** 这些是 `psm` 的**服务端**套接字（命名规律 + 对端进程各自只出现自己那一条，
例如 `lvdp` 里只有 `_psm_lvdp` 和 `_lvdp_inside`）。若要坐实需要真机 `ls -l /tmp/unix_sockstream_*`。

### 6.3 进程拓扑（顺带查出，对定位"谁填参数"很关键）

```bash
# 谁启动谁：从 init 脚本和 net 的 execl 字符串看
python3 tools/rfs1_image.py cat /etc/init.d/S10-ifup    # ./nwa&
python3 tools/rfs1_image.py cat /etc/init.d/netstart    # ./net&  (+ mount /dev/mtdblock1 -> /mnt/rfs2)
python3 tools/rfs1_image.py cat /etc/init.d/mediastart  # ./dfs&  (+ modprobe pvc_dfs_lock)
python3 tools/rfs1_image.py cat /etc/init.d/usbdevstart # ./usbd&
# net 只依赖 libc，execl 的目标就是它 fork 出来的 5 个子进程
python3 tools/rfs2_image.py cat /usr/pvc/bin/net --out /tmp/net.bin
strings -a /tmp/net.bin | grep -xE 'picm|link|lvdp|linuxutil|frameio'
# → 5 行，就是全部子进程
```

```
init
├─ nwa          (S10-ifup)     ← ICC/ICSM 全套，收 RTOS 512 B 事件
│   └─ system("/etc/init.d/mediastart")  on RTOS type 0x500c
│        └─ dfs  (server of /tmp/unix_sockstream_dfslib)
├─ net          (netstart)     ← 纯 fork+execl 监督器，只依赖 libc
│   ├─ lvdp        (libpvc → /dev/exmem, 连 _psm_lvdp)
│   ├─ frameio     (libpvc + 死依赖 libiefwcpu, 连 _psm_frameio)
│   ├─ picm        (libpvc + libpcurl, 连 _psm_picmate)
│   ├─ link        (libnetutil, 连 _nws_link)
│   └─ linuxutil   (/dev/exmem)
├─ usbd         (usbdevstart)  ← ICC + /dev/usb_mem
└─ psm          ← **父进程没找到**（见 §10 缺口 1）
```

`nwa` 同时是**唯一**既碰 ICC/ICSM 又 `system()` 拉起 `dfs` 的进程 ⇒ RTOS 事件 → Linux 动作的
唯一"闸门"。

---

## 七、有没有"格式能力查询"类的导出函数

### 7.1 答案：**没有**

```bash
python3 analysis/tools/libinv.py exports --out /tmp/libinv \
  --grep 'capab|Capab|issupport|IsSupport|supported|Supported|checkformat|CheckFormat|getformat|GetFormat|setformat|SetFormat|isvalid|IsValid|getcap|GetCap|query|Query'
```

命中全部来自通用 OSS 的死代码，**厂商库 0 命中**：

| 命中 | 出处 | 与本任务相关吗 |
|---|---|---|
| `A2D_*`、`bta_av_co_audio_is_codec_supported`、`AVRC_IsValidAvcType`、`BTM_*Capabilities` | `libbluetoothdefault` | ❌ 蓝牙音频 |
| `SSL_extension_supported`、`X509_supported_extension` | `libssl`/`libcrypto` | ❌ |
| `xmlSchemaIsValid`、`xmlTextReaderIsValid` | `libxml2` | ❌ |
| `cfg_type_unsupported`、`dns_*_supported`、`dst_algorithm_supported` | ISC 套件 | ❌ |
| `nl_has_capability`、`libusb_has_capability` | netlink / libusb | ❌ |
| `instproxy_check_capabilities_match` | libimobiledevice | ❌ |
| `parse_recv_name_query`、`send_name_query` | `libipsearch`（**厂商**） | ❌ 是 SMB 名称查询，不是格式 |

厂商 9 个库的 246 KB 里，**导出符号中唯一带 "query/supported/valid/capability" 语义的是
`libipsearch` 的 4 个 SMB 名字查询函数**。

### 7.2 那"这台机器支持什么格式"是怎么回答的

**静态表 + 型号码跳转，纯数据，不是 API。** 三层：

1. **`psm` 的格式表**（`analysis/psm.md` §0）：`.rodata 0x475200`，179 × `{u64 格式码, u64 名字指针}`。
   它只回答"格式码 ↔ 名字"。
2. **`psm` 的型号跳转表**：型号码 `0x157` = S5M2 / `0x160` = S5M2X，44 项跳转决定菜单可见性
   （已知事实，`analysis/psm.md` 有交叉引用）。**"支持什么"= 菜单里那一项在不在。**
3. **`libnetutil.so` 的 `NETUTIL_GetConfigVideoSystem` / `GetConfigMediaKind` / `GetLvClientType` /
   `GetInitStreamType`** —— 这是 Linux 侧**唯一**算得上"查询格式能力"的库级入口，
   但它们读的是 `/tmp/NETUTIL_Config_*` 这个**文本配置**，不是能力数据库。

⇒ **如果想从 Linux 侧枚举"这台相机支持哪些编码格式"，没有函数可调；
只能离线解 `psm` 的表，或者读 `/tmp/NETUTIL_Config_*` 的运行时内容。**

---

## 八、`psm` 里的 H.264 / H.265 / JPEG 参数结构（"谁填的"）

虽然 `psm` 不含编码器，它**确实持有编码参数**，而且调试打印把字段名全暴露了。

### 8.1 三块调试打印（`initial_stream` / `set_h264` / `set_h265`）

```bash
OBJDUMP=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump
$OBJDUMP -d --no-show-raw-insn artifacts/ram/psm.bin > /tmp/psm.dis
# 三块打印集中在 0x432e58 .. 0x433450，直接切这一段最省事
$OBJDUMP -d --no-show-raw-insn --start-address=0x432e00 --stop-address=0x433500 \
  artifacts/ram/psm.bin | less
```

`.rodata` 里其实是**三块**，从低到高（`file off = VA - 0x400000`）：

```
0x483778  "PSM:%08u ----- initial_stream -----"   ← 先打这个
0x4837a0  "PSM:%08u Type            : %d"
0x4837c0  "PSM:%08u ----- set_jpeg[ch:%d] -----"     ← JPEG（之前没人注意）
0x4837e8  "PSM:%08u IsValid       : %d"
0x483808  "PSM:%08u IsTransmission: %d"
0x483828  "PSM:%08u Resolution    : %d"
0x483848  "PSM:%08u Quality       : %d"
0x483868  "PSM:%08u Framerate     : %lu"
0x483888  "PSM:%08u ----- set_h264[ch:%d] -----"
0x4838b0  "PSM:%08u IsValid             : %d"
0x4838d8  "PSM:%08u IsTransmission      : %d"
0x483900  "PSM:%08u Resolution          : %d"
0x483928  "PSM:%08u Framerate           : %lu"
0x483950  "PSM:%08u MaxBitrate          : %lu"
0x483978  "PSM:%08u MinBitrate          : %lu"
0x4839a0  "PSM:%08u Quality             : %d"
0x4839c8  "PSM:%08u TransmissionPriority: %d"
0x4839f0  "PSM:%08u TransmissionType    : %d"
0x483a18  "PSM:%08u UnicastPort_Image   : %d"
0x483a40  "PSM:%08u UnicastPort_Audio   : %d"
0x483a68  "PSM:%08u MulticastPort       : %d"
0x483a90  "PSM:%08u MulticastTTLLimit   : %d"
0x483ab8  "PSM:%08u IsInternetMode      : %d"
0x483ae0  "PSM:%08u MulticastAddress    : %s"
0x483b08  "PSM:%08u BandLimitBitrate    : %lu"
0x483b30  "PSM:%08u ----- set_h265[ch:%d] -----"
```

**注意字符串表的复用方式**：`set_jpeg` 用的是**紧凑版**（5 个字段，`0x4837e8`–`0x483868`），
而 `set_h264` 与 `set_h265` **共用同一套宽版格式串**（`0x4838b0`–`0x483b08`，16 个字段）——
两处 `printf` 指向**同一批**字符串地址，只是喂进去的 `[x21,#off]` 不同。
所以"16 个字段"是 H.264/H.265 那一族的，不是 JPEG 的。

### 8.2 字段偏移（把每条 `printf` 和它前面那条 `ldr` 配对）

方法：扫 `/tmp/psm.dis`，找每个 `adrp+add` 组成的**格式串地址**，再往前找最近的一条
`ldr/ldrb/ldrh w2, [x21, #imm]`。脚本见 §11 的 `fmtpair.py` 片段。结果（**加粗 = 直接从立即数读出**）：

| 字段 | H.264 块 | H.265 块 | JPEG 块 | 宽度 |
|---|---:|---:|---:|---|
| （块起始标记） | `0x432ecc` | `0x432f80` | `0x4331b8` | — |
| `IsValid` | **`+0x18`** | **`+0x64`** | **`+0xb0`** | u8 (`ldrb`) |
| `IsTransmission` | **`+0x1c`** | **`+0x68`** | **`+0xb4`** | u8 |
| `Resolution` | **`+0x20`** | **`+0x6c`** | **`+0xb8`** | u32，经 `0x449180` 转串 |
| `Framerate` | **`+0x24`** | **`+0x70`** | **`+0xc0`** | u32 |
| `MaxBitrate` | `+0x28`ᵈ | `+0x74`ᵈ | — | u32 |
| `MinBitrate` | **`+0x2c`** | **`+0x78`** | — | u32 |
| `Quality` | `+0x30`ᵈ | `+0x7c`ᵈ | **`+0xbc`** | u32 |
| `TransmissionPriority` | **`+0x34`** | **`+0x80`** | — | u32 |
| `TransmissionType` | `+0x38`ᵈ | `+0x84`ᵈ | — | u32 |
| `UnicastPort_Image` | **`+0x3c`** | **`+0x88`** | — | u16 (`ldrh`) |
| `UnicastPort_Audio` | `+0x3e`ᵈ | `+0x8a`ᵈ | — | u16 |
| `MulticastPort` | **`+0x40`** | **`+0x8c`** | — | u16 |
| `MulticastTTLLimit` | `+0x42`ᵈ | `+0x8e`ᵈ | — | u16 |
| `IsInternetMode` | **`+0x48`** | **`+0x94`** | — | u8 |
| `MulticastAddress` | `+0x4c`ⁿ | `+0x98`ⁿ | — | char[0x80]（`memcpy`，位置见下） |
| `BandLimitBitrate` | `+0xcc`ᵈ | `+0x118`ᵈ | — | u32 |

> **加粗** = 反汇编立刻数直接可见；**ᵈ** = 由上下相邻锚点按 `+4`（u32）/`+2`（u16）步长递推
> （我的"最近一条 ldr"启发式对这种**连续两个同宽度字段**会抓重一格，所以标为递推）；
> **ⁿ** = 来自 `memcpy(dst, stack, 0x80)` 的目标地址，不是 `ldr`。

三个块的锚点关系很干净：`0xb0 − 0x64 = 0x64 − 0x18 = 0x4c`。也就是说三块之间**等距 0x4c**。

> ⚠️ **这里有一个我解不开、但必须记下来的矛盾**：两个 `memcpy(dst, stack, 0x80)` 的目标
> 分别是 `x21+0x4c` 与 `x21+0x98`（`add x21, x20, #0x1e8` 之后再 `#0x128`，`x20+0x1e8+0x174`
> 与 `+0x1c0`），**恰好等于 H.265 块与 JPEG 块的起点**。若三块真是 0x4c 步长的紧邻记录，
> 那么 H.264 的 `MulticastAddress[0x80]` 会整块盖掉 H.265 记录。
> 三种解释都成立，**因此不做断言**：(a) 记录比 0x4c 大，"等距 0x4c"只是三个子块挨在一起、
> 共用一个地址字段；(b) 那两个 `memcpy` 属于**别的记录**（`set_h264` 之前紧挨着
> `----- initial_stream -----` 的打印块），只是代码顺序上贴在一起；
> (c) 这里本来就有一个**写越界**（`psm` 的 bug）。**§10 缺口 5 就是为它准备的。**

### 8.3 这些参数是谁填的、发给谁

* **填的人**：`psm` 自己。字段来源是 `psm` 的**逐通道运行期记录**（不是文件，
  和 `analysis/psm.md` 的"表在 `.rodata`、代码直接读"一致）。
  `IsValid`/`IsTransmission` 是**使能位**，`Resolution`/`Framerate` 是索引/枚举值（不是像素/Hz）。
* **何时打印**：受 `[x19+0x7b4]` 这个**全局调试开关**控制（`cbz` 跳过整块）。
  也就是说**默认不出这些日志**，要打开才能看到。
* **去哪**：同一进程里 `psm` 对 `/tmp/unix_sockstream_psm_lvdp` 写消息（§6），
  `lvdp` 再从 `/dev/exmem` 取帧。字符串 `PsmCmd_Rtp_CreateQosVideoStartInfoH265` /
  `…H264`（`0x470010`/`0x470038`）说明还有一条 **RTP/QoS 的封装路径**。
  **送给 `lvdp` 的确切报文格式尚未还原**（见 §10 缺口 2）。

> **一句话**：编码参数在 `psm` 里是**结构体字段**，不是函数入参；
> 想改码率/分辨率，改的是这块记录（运行期）或 `psm` 的静态表（离线改固件），
> **而不是"给某个库传不同参数"**——因为没有那个库。

---

## 九、已验证 vs 推测

### 【已验证】（指令/字节直接可见）

1. 281 个普通 `.so` 文件的清单、大小、ELF 类型；rfs1 有多少软链指向 rfs2。
2. 厂商库恰好 9 个（`/usr/pvc/lib`）+ 4 个厂商工具链的 AOSP/BlueZ 库。
3. **全库/全二进制没有 x265/x264/ffmpeg/libavcodec 指纹，没有 `/dev/video*`，没有编码驱动模块。**
4. 厂商库 0 个 `GetCapability`/`IsSupported`/`CheckFormat` 类导出。
5. `/dev/icc*`、`/dev/icsm` 只有 `libiefwcpu.so` 一个库入口；`/dev/exmem` 只有 `libpvc.so` +
   `libpvc_eeprom.so`。
6. `psm` 的 11 个 `DT_NEEDED` + `RPATH=/usr/pvc/lib`，且**不含 `libiefwcpu`**。
7. `libDFSLib.so` 的全部 14 个导出（7 `DFSLib_*` + 7 `com_socket_*`）。
8. `libDFSLib` 是 **client**（`com_socket_mk_client` → `connect`），不是 server。
9. `libDFSLib` 的 **208 B 固定帧**（`write(fd, buf, 0xd0)` + `read(fd, buf, 0xd0)`）+ 一把全局 mutex。
10. **5 个操作码 `0x53/0x54/0x55/0x56/0x57`** 与各自的 `+0x10` 落点。
11. `DeviceGetGeoInfo` 的应答在 `+0xe0` 返回 16 B。
12. `psm` 的 **H.264/H.265 各 16 个字段名 + 偏移**，以及**此前没人提到的 JPEG 块（5 个字段）**；
    三块锚点等距 `0x4c`（`0xb0-0x64 = 0x64-0x18`）。
13. `libDFSLib` 的 208 B 帧**完全初始化**（`stp xzr` 序列覆盖 `+0x04..+0xc3`），
    不像 `CPU_Icc_Write` 那样漏字节。
14. `net` 通过 `execl` 拉起 `{picm, link, lvdp, linuxutil, frameio}`。
15. `nwa` / `dfs` / `usbd` / `net` 的启动脚本（`S10-ifup` / `netstart` / `mediastart` / `usbdevstart`）。

### 【强推断】

1. H.264/H.265 **编码器在 RTOS 核上**（四条证据链收敛，但没有 RTOS 侧的函数级证据）。
2. `psm` 的 H.264/H.265/JPEG 记录经 `_psm_lvdp` 交给 `lvdp`，`lvdp` 再落到 ICC/exmem。
3. `ua` 传给 `DFSLib_DeviceSectorRead` 的 `+0x20` 是 **USB gadget DMA 缓冲地址**
   （来自 `ioctl(/dev/g_ms, 0x65)`）。
4. `dfs` 侧按 `body+0x10` 读操作码（修正 `binaries.md` 的 `body+0x00`）。
5. `/usr/pvc/lib` 的 9 个库是被 rfs1/rfs2 两个 squashfs **分层**，不是两份拷贝。

### 【推测】

1. `DFSLib` 的第 0 个设备是 SD 卡（`fs`、`dfs`、`sdd.ko` 的字符串强相关，但没闭环）。
2. `ua` 能读写的是"整个块设备"而不是"挂载点内的文件"——**这条如果成立，
   就是一条绕过 VFS 权限的块级写通道**，值得优先验证。
3. `psm` 的 `ustream` socket 由某个**不在两个 rootfs 里**的组件连接（USB 流媒体）。
4. §8.2 里 `MulticastAddress` 与下一块标量表重叠，**要么是布局没看对，要么是 `psm` 的写越界**。

---

## 十、还需要 dump 什么

按「每字节信息量 / 对当前阻塞点的决定性」排序。地址是**物理地址**，
建议一律用 `tools/svc_strict.py`（严格读、零重试、fail-closed），不要碰相机以外的写原语。

| # | 对象 | 起始 PA | 长度 | 理由 | 能决定什么 |
|---|---|---|---|---|---|
| **1** | **`rfs2` 的 `newc`/squashfs 完整镜像 + 是否有 rfs3** | `0x4_016A_0000`（slram1，已确认是 squashfs） | `0x00B50000` = **11.4 MiB**，而 rfs2.image 有 **19 MB** ⇒ **19 MB 那份根本装不进去**，slram1 上必然是**另一份** squashfs | `rfs1`+`rfs2` 加起来仍缺 **`ustream` 的实现**（`psm` bind 了 `_psm_ustream` 却无人 connect）、缺 `psm` 的父进程、`/etc/init.d` 里 `psm` 没有任何启动脚本引用它 | 补齐"谁连 `_psm_ustream`"、"谁 exec `psm`"；可能是**第三个** squashfs 分层 |
| **2** | **`lvdp` 的接收缓冲（运行期）** | `lvdp` 进程的 `.data`/堆，**先在 RAM 里找 `lvdp` 的 ELF 头**（`\x7fELF` + `libpvc.so` 串）定位基址 | 64 KiB | §8.3 的缺口：**送给 `lvdp` 的报文格式**。`lvdp` 只有 72 KB，`.data` 很小 | 直接给出 `psm → lvdp` 的报文结构，把"格式参数"链路闭到底 |
| **3** | **`nwa` 的 `Icsm_MemoryMap` 实参（运行期）** | 从 `0x4_AC00_0000`（**共享内存描述符**，`docs/37` 已证）读 8 B 指针后跟的 64 位地址 | 先 4 KiB 头，再按其内容追 512 B 事件体 | `binaries.md` §2.5 标了一个**矛盾点**（"分配得到块，但 mmap 回调可疑"）。这个描述符是唯一能一次性解开的入口 | 决定 ICSM 到底能不能用；决定"能不能从 Linux 侧直接读 RTOS 的 512 B 事件" |
| **4** | **`/dev/g_ms` 的 DMA 区** | 未知；但 `ua` 的 `ioctl(fd,0x65,&{count,sector})` 返回的就是地址 ⇒ **先用 `0x75` 读 `ua` 进程里那个返回值的落点** | 先 4 KiB 探针，再按返回值定长度（预计 512 B × N 扇区） | §4.6 的能力边界：缓冲区到底是 VA 还是 PA、`dfs` 怎么写进去 | 判定 `libDFSLib` 是"普通 RPC"还是"**跨进程裸指针**"——后者危害高一个量级 |
| **5** | `psm` 运行期的**逐通道记录** | `psm` `.bss` 基址 + 偏移；从 `artifacts/ram/psm.bin` 的 `PT_LOAD` 可算 `.bss` VA `0x4b87e8`，**需要在 RAM 里找到 `psm` 的加载基址**（搜 `\x7fELF` + `GCC: (GNU) 7.3.0`） | 8 KiB（含 `+0x1e8` 指针链与 `+0x128` 结构体数组） | §8 的结构只解到字段名，**通道数、数组步长、以及 `IsValid` 之外的控制位**都不清楚 | 把"格式记录"从"字段名"升级成"可改的布局"，对"离线改固件解锁格式"是决定性的一步 |
| **6** | RTOS 侧编码器窗口 | 未知。**线索**：`analysis/rtos.md` §5.1 的 4K 几何钳制在 `0x4_1EE074E8`，`码→分辨率` 解码函数在 `0x4_1EE1C32C` | 建议先补 `0x4_1ED00000` 1 MiB（rtos.md 的 #1） | 这些几何函数**紧邻**编码器参数的可能性最高；rtos.md 已把这一块列为最高优先级 | 若在这里找到 `分辨率 × 帧率 × 码率` 三元组，就能**用静态证据替代**本文 §9 的强推断 1 |
| **7**（可选） | `dfs` 的 208 B 分发 | `dfs` 的 `.text` 已在离线（`artifacts/rfs1/pvc/dfs`，477 KB），**不需要新 dump** | — | §4.5 的修正需要闭环：`strict` 地找到 `*(u32*)(body+0x10)` 的比较链 | 把 §4.5 从"强推断"升到"已验证" |

**不建议**再 dump 的：`/usr/lib/xtables`（112 个 iptables 模块）、`/usr/lib/ssl/engines`（12 个不用的
engine）、`/lib/security`（39 个 PAM 模块）——这三类共 163 个文件，占 281 个库的 58%，
**与编解码/格式/RTOS 通信零关系**，本文已逐个扫过（§2.4/§2.5）。

**一次最小可执行的组合**：先做 **#3（4 KiB @ `0x4_AC00_0000`）** + **#7（纯离线，0 成本）**——
前者可能一次性解开 ICSM 之谜，后者把本文最有价值的 `libDFSLib` 协议闭环。

---

## 十一、命令速查（全部离线）

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump

# 0) 全量清单 + 导出（本文所有"281 个库"的数据源）
python3 analysis/tools/libinv.py list --vendor
python3 analysis/tools/libinv.py extract --out /tmp/libinv
python3 analysis/tools/libinv.py dyn --out /tmp/libinv          # 全量 DT_NEEDED

# 1) 厂商库导出
nm -D --defined-only /tmp/libinv/rfs2/usr/pvc/lib/libDFSLib.so
objdump -p  /tmp/libinv/rfs2/usr/pvc/lib/libDFSLib.so | grep -E 'NEEDED|SONAME'

# 2) libDFSLib 协议
$OJ -d --no-show-raw-insn /tmp/libinv/rfs2/usr/pvc/lib/libDFSLib.so > /tmp/dfslib.dis
sed -n '/DFSLib_DeviceSectorRead/,+40p' /tmp/dfslib.dis        # 208 B 帧 + 0x55
grep -E 'mov[[:space:]]+w[0-9]+, #0x5[0-9a-f]' /tmp/dfslib.dis   # 0x53..0x57

# 3) psm 依赖 + H.264/H.265 参数块
python3 tools/rfs2_image.py cat /usr/pvc/bin/psm --out /tmp/psm.bin
objdump -p /tmp/psm.bin | grep -E 'NEEDED|RPATH'
$OJ -d --no-show-raw-insn artifacts/ram/psm.bin > /tmp/psm.dis
# 三块打印在 0x432e58..0x433450；用 §11-3b 的 fmtpair 片段一次性配对
strings -a -t x artifacts/ram/psm.bin | grep -E '^ *83(778|7a0|7c0|7e8|808|828|848|868|888|8b0|8d8|900)'
# 注：strings 打的是**文件偏移** = VA - 0x400000

# 3b) 把每条 printf 和它前面那条 ldr 配对（§8.2 的表就是这么来的）
python3 - <<'EOF'
import re
ins = []
for line in open('/tmp/psm.dis'):
    m = re.match(r'^\s*([0-9a-f]+):\s+(\S+)\s*(.*)$', line.rstrip())
    if m:
        ins.append((int(m.group(1), 16), m.group(2), m.group(3)))
for i, (pc, mn, ops) in enumerate(ins):
    m = re.match(r'adrp\s+(\w+),\s*0x([0-9a-f]+)', f'{mn} {ops}')
    if not m:
        continue
    reg, page = m.group(1), int(m.group(2), 16)
    for j in range(i + 1, min(i + 4, len(ins))):
        a = re.match(r'add\s+(\w+),\s*(\w+),\s*#0x([0-9a-f]+)',
                     f'{ins[j][1]} {ins[j][2]}')
        if a and a.group(2) == reg:
            v = page + int(a.group(3), 16)
            if 0x483778 <= v <= 0x483b30:
                off = None
                for k in range(i - 1, max(i - 10, 0), -1):
                    d = re.search(r'\[x21(?:, #0x([0-9a-f]+))?\]', ins[k][2])
                    if d and ins[k][1] in ('ldr', 'ldrb', 'ldrh'):
                        off = int(d.group(1), 16) if d.group(1) else 0
                        break
                print(f'{pc:#08x} fmt={v:#08x} off=' +
                      (f'{off:#04x}' if off is not None else '-'))
            break
EOF

# 4) 设备节点归属
python3 analysis/tools/libinv.py scan-dev --out /tmp/libinv
python3 -c "
import sys; sys.path.insert(0,'analysis/tools'); import libinv
e=libinv.ELF('/tmp/libinv/rfs1/usr/pvc/lib/libiefwcpu.so')
print([s['name'] for s in e.sections])"

# 5) 编解码指纹（应为空）
find /tmp/libinv -name '*.so*' -type f | while read f; do
  strings -a "$f" | grep -aoiE 'x265|x264|libde265|vvenc|openh264|libavcodec' \
    | sort -u | sed "s|^|$f: |"; done

# 6) 进程拓扑
for s in S10-ifup netstart mediastart usbdevstart; do
  echo "== $s"; python3 tools/rfs1_image.py cat /etc/init.d/$s; done
strings -a /tmp/net.bin | tail -20               # execl 目标（picm/link/lvdp/linuxutil/frameio）
```

产物：`/tmp/libinv/inventory.tsv`（1 行表头 + 281 条记录）、`/tmp/psm.dis`、`/tmp/dfslib.dis`。

---

## 十二、一句话交接

> 这套 rootfs 的 281 个 `.so` 里，**没有一个编解码器**——H.26x 在 RTOS 上，Linux 只有参数
> （`psm` 的 16 字段结构体）和搬运（`lvdp`/`frameio` 走 `/dev/exmem`）；
> RTOS 通信的库级入口只有两个：`libiefwcpu.so`（ICC/ICSM）和 `libpvc.so`（exmem）；
> 而 `libDFSLib.so` 的 208 B / 5 操作码协议是本次**新闭合**的一块，
> 它把 `binaries.md` 的最后一个 DFS 缺口填上了（并顺带修正了操作码偏移）。
