# 97 · S5M2X 与 S5M2 的真实差异，以及 USB-C 外录能不能解锁

> 日期：2026-12-01　|　证据等级：**A**（两包均解密并逐组件比对）/ **B**（硬件同板推断）/ **C**（解锁路径）
> 触发：确认 S5M2X 密钥位置后，回答「两台是不是只有软件差异」「能不能给 S5M2 开 USB-C 外录」

---

## 一、一句话结论

| 问题 | 结论 |
|---|---|
| S5M2X 的密钥在本仓库吗？ | **不在**。本仓库只有 S5M2 的 `analysis/keys/KEY_DC-S5M2.txt`；S5M2X 的密钥在上游 `lumix-s5iix-research-main/analysis/key-recovery/key-oracle-20261125/KEY_DC-S5M2X.txt`，**两把不同** |
| 两机是不是只有软件差异？ | **硬件层面是**：同一块板、同一 SoC/传感器/USB3 DRD/Type-C；Linux DTB 除型号字符串外**逐字节相同**。但软件不是"同一份固件加一个开关"，而是**两套按型号分别编译的构建** |
| S5M2 能不能开 USB-C 外录（接 SSD）？ | **硬件和 USB host 栈已经具备，但缺 X 的 USB-SSD 扇区服务（`dfs`）**。改型号/开菜单**不够**；需要把 X 的 `dfs` 换进来（或移植它的 USBSSD 后端），而当前没有普通模式下的代码执行/rootfs 写入通道 |
| 现在有"用户可执行"的解锁步骤吗？ | **没有**。不是缺一个菜单位，是缺"把 X 的 `dfs` 送进去并让它跑起来"的通道 |

---

## 二、密钥现状（先把事实说清）

| 项 | S5M2 | S5M2X |
|---|---|---|
| 密钥文件 | `analysis/keys/KEY_DC-S5M2.txt`（本仓库） | 上游 `.../key-oracle-20261125/KEY_DC-S5M2X.txt` |
| 密钥 SHA-256 前缀 | `6a813558a40be762…` | `1948cf9f9517602f…` |
| 适用包 | `firmware/S5m2_V37.bin`（V3.7） | `firmware/S5m2XV27.bin`（V2.7） |
| 解密校验 | 21/21 小组件 + `program` 全量 | **43/43 摘要匹配**（X 的 `loader1` 是全密文，没有 S5M2 那种明文前缀） |

实测交叉验证：

```text
S5M2 key 解 X 的 eep_act_a   → 摘要不符
S5M2X key 解 S5M2 的 eep_act_a → 摘要不符
```

⇒ **密钥是按机型独立的**，不是同一把钥匙换文件名。

> 重要：**密钥只解升级包，不是功能解锁器**。它让我们能离线对比 X 的软件，但不会让相机接受改过的固件，也不会绕过机内功能门控。

---

## 三、硬件：同板证据

### 3.1 设备树只差型号字符串

从两包的 `program` 中取出 DTB（各 26,624 B），反编译后 diff：

```text
- compatible = "socionext,pvc04v-MC8223-2ND", "socionext,sc2006";
+ compatible = "socionext,pvc04v-MC8223X-2ND", "socionext,sc2006";
- model = "Socionext pvc04v MC8223";
+ model = "Socionext pvc04v MC8223X";
```

**整个 1,229 行 DTS 只有这 4 行不同。** USB、GPIO、电源、I2C、显示、音频、存储控制器节点全部一致。

### 3.2 USB 控制器与 host 栈相同

两包 DTB 都有同一组节点：

```text
usb31@19880000  compatible = "socionext,f_usb31drd_m20v"
  dwc3@19880000 compatible = "snps,dwc3"
  dr_mode = "peripheral"   /* X 的源码注释写明 "or host" */
usbcclogic@1d    compatible = "sni,usbcclogic"
```

S5M2 内核里同样有 `USB_XHCI_HCD` / `USB_UAS` / `USB_STORAGE` / `EXFAT_FS` / `VFAT_FS`；两包 kernel 大小都是 5,625,856 B。

更关键的是 S5M2 的 rootfs 里**已经有完整 host 启动脚本**：

```sh
# /etc/init.d/usbhoststart
modprobe xhci-plat-hcd
modprobe dwc3-milbeaut hostmode=1
echo "054c:0cfe:u" > /sys/module/usb_storage/parameters/quirks

# /etc/init.d/usbvbus_on
echo 233 > /sys/class/gpio/export   # GPIO89
echo 234 > /sys/class/gpio/export   # GPIO8A
echo 1   > /sys/class/gpio/gpio234/value   # VBUS on
```

`uha`（USB host agent）会调用 `usbhoststart` / `usbhoststop`；`usbvbus_on` 是给外接设备供 5V 的 GPIO 脚本，由 host 流程/RTOS 事件使用。

### 3.3 USB 相关用户态二进制逐字节相同

| 文件 | S5M2 vs X |
|---|---|
| `uha` | **完全相同**（10,328 B） |
| `usbd` | **完全相同**（44,096 B） |
| `ua` | **完全相同**（39,288 B） |
| `ua_p2` | **完全相同**（62,376 B） |
| `libnetutil.so` | **完全相同**（35,096 B） |
| `libpvc.so` / `libpvc_eeprom.so` | **完全相同** |

⇒ 枚举、host 模式、VBUS 供电、USB 存储类协议这些**都不是差异点**。

### 3.4 外部资料同向

- Panasonic 官方对比表把 S5M2X 的增量写成 **USB-SSD 记录 / ALL-Intra / ProRes / 直播**，S5M2 是"固件升级后有償 RAW"。
- 官方 S5M2X 说明书明确 `[USB-SSD]` 设置、相机给 SSD 供电、开 SSD 时不能录卡/推流。
- 第三方拆机/评测普遍结论是"same sensor, processor, stabilization, autofocus"，主要差在外壳黑化和视频功能。

> 结论：**USB-C SSD 外录没有硬件障碍。** S5M2 的板子、口、VBUS、host 控制器、内核驱动都在。

---

## 四、软件差在哪：不是"一个型号位"，是两套构建

### 4.1 两包骨架相同，但内容按型号编译

| 项 | S5M2 V3.7 | S5M2X V2.7 |
|---|---|---|
| UPD 大小 | 179,207,168 | 179,207,168 |
| 组件数 | 58（43 加密） | 58（43 加密） |
| `program` | 46,923,776 | 46,923,776 |
| 其中 RTOS | 1,724,928 | 1,726,976 |
| kernel | 5,625,856 | 5,625,856 |
| DTB | 26,624 | 26,624 |
| rfs1 | 3,543,040 | 3,497,984 |
| rfs2 | 19,066,880 | 19,226,624 |
| 36 MB 相机 App | 36,029,824 | 36,160,000 |
| App 构建路径 | `20260210T195630.MC8223.VDC` | `20260210T195728.MC8223X.Zrv` |

两个 App 构建时间只差 **98 秒**，但型号标签不同 ⇒ 同一天、同一源码树、**按型号分别编译**。

两包的 `loader1` 解密后**逐字节相同**（h1 `f2fd6cd3…`），一级加载器是两机型共用的。

### 4.2 关键差异：`dfs` 的 USB-SSD 后端

`/usr/pvc/bin/dfs` 是 Linux 侧的"扇区服务器"：Linux 负责把 SD/SSD 的裸扇区搬给 RTOS，RTOS 跑文件系统。两版对比：

| 项 | S5M2 `dfs` | X `dfs` |
|---|---|---|
| 大小 | 477,648 | 481,832 |
| 基址/依赖 | 0x400000，libnetutil/libpvc/libpvc_eeprom/libpthread/libc | **完全相同** |
| socket 协议 | `dfs_th` / `dfslib` / `nwa` | **完全相同** |
| `/dev/sdd0`、`/dev/sdd1`（SD） | ✅ | ✅ |
| `/dev/sda`、`/dev/sdb`（USB SSD） | ❌ | ✅ |
| `SDM_USBSSD_*` | ❌ | ✅ |
| `/sys/class/scsi_disk/...`、`/sys/bus/usb/devices/...` | ❌ | ✅ |
| `fdisk -l`、`blockdev --flushbufs`、`popen`、`pread/pwrite` | ❌ | ✅ |

X 独有的字符串（节选）：

```text
SDM_USBSSD_open_device
SDM_USBSSD_SGIOv3_send_cmd
SDM_USBSSD_Ioctl Low Level Format ...
/dev/sda
/dev/sdb
/sys/class/scsi_disk/0:0:0:0
/sys/bus/usb/devices/1-1/
fdisk -l %s
blockdev -q --flushbufs %s
```

⇒ **X 的 USB-C 外录，核心就是这只 `dfs` 里的 USB-SSD 扇区后端。** S5M2 的 `dfs` 没有它，所以即使菜单出现 `[USB-SSD]`，也没有进程去打开 `/dev/sda`、把扇区送给 RTOS。

### 4.3 `psm` 几乎是同一份

| 项 | S5M2 | X |
|---|---|---|
| 大小 | 692,064 | 692,328 |
| `usb_ssd` 状态字段 | ✅ | ✅ |
| `request_to_use_ssd` | ✅ | ✅ |
| `err_prores_sd_disable` | ✅ | ✅ |
| ProRes/RAW 格式名 | ✅ | ✅ |
| X 额外 | — | `/tmp/unix_sockstream_psm_rtmp`、`_rtp`、`_rtsp` |

⇒ **UI/网络层其实已经认识 USB-SSD 和 ProRes**；S5M2 缺的是底层扇区服务，不是菜单文案。

### 4.4 RTOS App 的 slot 差异

两版 36 MB App 都有 USB host / 文件写入相关字符串：

```text
USBMNT
USB_StartHost
USBC_MasMng_*
REC_SEQLOG_ID_SFW_THREADING_USB_FILE_WRITE
mov play single ... [slot0/slot1/ssd]
```

但 slot 调试字符串不同：

```text
S5M2:  SD1,%d,SD2,%d
X:     SD1,%d,SD2,%d,SSD,0
       SD1,0,SD2,%d,SSD,1
```

⇒ X 的 RTOS 侧明确把 SSD 作为第 3 个逻辑槽位；S5M2 的对应字符串只有两槽。**这未必是唯一阻塞**，但说明 RTOS 侧也可能要补一小块 slot 逻辑，不能只换 `dfs` 就 100% 保证。

### 4.5 菜单差异不是 USB-SSD 的关键

`analysis/menu.md` 已证明：S5M2 菜单只暴露 179 个格式码中的 93 个，X 暴露全部 179 个（+42 ProRes +44 MOV All-Intra +12 HDMI RAW 名字）。这是**格式门控**，与"能不能写 USB SSD"是两条线：

- 改型号 → 可能让 X 菜单出现、ProRes/All-Intra 可选（需真机验证）；
- 但 USB-SSD 需要 `dfs` 的扇区后端，菜单不会创造这个进程。

---

## 五、为什么"改型号 / 开菜单"不够

型号链路已经清楚（docs/53）：

```text
/tmp/NETUTIL_Config_ModelNumber
  → psm 缓存 0x4b94fc
  → (码 - 0x135) 查 44 项跳转表
  → 0x157 加载 MC8223_allmenu.xml（S5M2）
  → 0x160 加载 MC8223X_allmenu.xml（S5M2X）
```

但 `dfs` 是**独立的 ELF 文件**，不是菜单 XML，也不是 `psm` 里的一个布尔量。型号变化不会替换 `/usr/pvc/bin/dfs`。

所以：

| 目标 | 改型号/菜单能否达成 |
|---|---|
| 显示 X 菜单 | 可能 |
| ProRes / All-Intra 档位 | 可能（取决于 RTOS 后续门控） |
| **USB-C SSD 记录** | **不能**（缺 `dfs` USBSSD 后端） |

---

## 六、跨刷 S5M2X 固件可行吗？——签名按机型隔离，不行

UPD 外层头 `file[0x000:0x2A0]` 不在 CRC、也不在 ECDSA 签名范围内（docs/33、`work/re/upd-sign.md`），`model_id@0x0C` 看起来可以"免费"改成 `MC8223`。但实测：

```text
S5M2 公钥（compress_pr @0xBD2834）验 S5M2 包  → True
S5M2 公钥验 S5M2X 包                          → False
```

⇒ **X 包的签名在 S5M2 公钥下不通过**。跨刷不是"改个型号字符串"就能过，签名按机型隔离；改 `model_id` 只会让校验用 S5M2 公钥去验 X 签名，仍然失败。

> 结论：**不要尝试把官方 X 包改头跨刷 S5M2**。既过不了签名，又有变砖风险。

---

## 七、真正可行的解锁路径（按现实程度排序）

### 7.1 目标物：把 X 的 `dfs` 换进 S5M2

X `dfs` 从 ELF 基址、依赖库、协议 socket 看是 **drop-in 候选**（尚未在真机/模拟器上跑过）：

- 同为 `ET_EXEC`，基址 `0x400000`；
- 依赖库完全相同；
- 协议 socket 完全相同；
- 只多了 USB-SSD 后端和 `fdisk/blockdev/popen` 等调用；
- `.text` 只大 7,576 B。

所以最干净的做法不是"给 S5M2 的 `dfs` 打补丁"，而是**直接运行 X 的 `dfs`**（或者把它的 USBSSD 函数移植进 S5M2 `dfs`）。

### 7.2 卡点：怎么把 `dfs` 送进去

| 通道 | 状态 | 说明 |
|---|---|---|
| 官方升级包 | ❌ | 目录 ECDSA 按机型签名；改载荷/改 hash 都破签名 |
| 跨刷 X 包 | ❌ | X 签名在 S5M2 公钥下失败（本次实测） |
| 服务模式 EL3 | ❌（对 `dfs`） | EL3 stub 只在服务模式跑服务固件；主 Linux/`dfs` 不在可执行空间 |
| UART root shell | ⚠️ | `finit` 确实 `execl("/bin/sh")` 到 `/dev/ttyUSI1`，但 docs/62 复核：DTB 只 enable `uart1`，`uart7` disabled，`/dev/ttyUSI1` 只是静态节点；实际能否开出 shell 未证 |
| 普通模式 root/RCE | ❌ 未拿到 | `psm`/`ptpip`/`usbd` 是候选（docs/64），但只有 harness 和 DoS，没有可用 RCE |
| 拆机直写 NAND | ⚠️ | 需要编程器/BGA 操作；可改 rfs1 里的 `dfs` 并用 S5M2 密钥重新封装，但风险高、不可逆 |
| SD 卡启动载荷 | ❌ 未打通 | 服务运行态转储含 FAT 代码，外部卡冷启动和无卡回退仍缺实测。[启动介质复核](../04-firmware-crypto/98-原版SD升级与loader1装载.md#用两个原厂版本辨认真机-sram-中的-loader1) |

**当前唯一"低风险、可逆"的路径仍然是先拿到普通模式下的 root/代码执行**；没有它，`dfs` 换不进去。

### 7.3 如果拿到 root shell，验证步骤

```sh
# 0) 备份原文件（只读分区，备份到 /tmp 或 SD）
cp /usr/pvc/bin/dfs /tmp/dfs.s5m2.orig

# 1) 把 X 的 dfs 放到 /tmp（通过 SD/网络/USB 传入）
#    校验：481,832 B，sha256 f9ec1e166c092111bbab7e36a375f2246ab95f6de60be54b8140fc8889ca4693

# 2) 用 bind mount 覆盖（不写 flash；重启/拔电池即回滚）
mount --bind /tmp/dfs.x /usr/pvc/bin/dfs

# 3) 重启 dfs（mediastart 里是 cd /usr/pvc/bin; ./dfs&）
killall dfs
/etc/init.d/mediastart

# 4) 接 exFAT USB-C SSD，确认：
ls -l /dev/sda
cat /sys/class/scsi_disk/0:0:0:0/cache_type
# 相机端应出现 USB-SSD 状态；试录一段，确认文件可读
```

若 bind mount 不可用，可把 X `dfs` 放到 `/tmp` 并用 `chroot`/`LD_LIBRARY_PATH` 直接运行；但 `mediastart` 固定跑 `/usr/pvc/bin/dfs`，最终仍要覆盖路径或改脚本。

### 7.4 先做零风险验证（不需要改机）

1. 给 S5M2 接一个 **exFAT 格式的 USB-C SSD**（带独立供电更稳）。
2. 观察相机是否给 SSD 上电（SSD 灯亮/转动）、是否报"USB 设备"。
3. 通过 psm 的 HTTP 状态接口查 `<usb_ssd>` 字段（`psm` 两版都有这个字段）。
4. 若 `usb_ssd=true` / 内核枚举出 `/dev/sda` ⇒ host 栈和 VBUS 都正常，缺的确实只是 `dfs`；若完全不枚举 ⇒ 还要查 `uha`/`usbhoststart` 的触发条件，问题比 `dfs` 更大。

---

## 八、结论与建议

1. **硬件同板**：S5M2 与 S5M2X 在 Linux DTB 层面只差型号字符串；USB3 DRD、Type-C 逻辑、VBUS GPIO、host 脚本、`uha/usbd/ua` 全部相同。**USB-C SSD 没有硬件障碍。**
2. **软件不是"一个开关"**：X 是另一套按型号编译的固件；USB-SSD 的核心差异在 `dfs` 的 `SDM_USBSSD_*` 后端，S5M2 的 `dfs` 没有；RTOS 侧还多出 `SD1,SD2,SSD` 三槽逻辑。
3. **改型号/开菜单不够**：可能解锁 ProRes/All-Intra 菜单，但不会让 `dfs` 去打开 `/dev/sda`。
4. **跨刷 X 固件不可行**：X 包在 S5M2 公钥下验签失败；签名按机型隔离。
5. **现实解锁路线**：先拿普通模式 root/代码执行 → 用 X 的 `dfs` 覆盖 `/usr/pvc/bin/dfs`（bind mount 或 tmpfs，拔电池回滚）→ 验证 USB-SSD → 再决定是否持久化。没有 root 通道之前，**不建议动 flash/NAND**。
6. **如果只是想用 USB-C 外录**：目前买/借 S5M2X 或走 HDMI 外接录机，比等这个软件移植更现实。

---

## 九、证据与产物（本机，均不入库）

| 项 | 位置 / 值 |
|---|---|
| S5M2 官方包 | `firmware/S5m2_V37.bin`（179,207,168 B，sha256 `99180a17…`） |
| S5M2X 官方包 | `firmware/S5m2XV27.bin`（179,207,168 B，sha256 `58603257…`，本机下载，gitignore） |
| S5M2 解密组件 | `work/re/plain/`（43 项，摘要 43/43） |
| S5M2X 解密组件 | `work/dec_x/all/`（43/43） |
| 36 MB App | `work/tmp/rtos_app.bin`（S5M2）/ `work/tmp/rtos_app_x.bin`（X） |
| X `dfs` | `work/tmp/rfs1_x/usr/pvc/bin/dfs`（481,832 B） |
| S5M2 `dfs` | `artifacts/rfs1/pvc/dfs`（477,648 B） |
| DTB diff | `work/tmp/dtb.diff`（仅 4 行） |
| 快速解密脚本 | `work/tmp/decrypt_upd_fast.py` + `work/tmp/bin/cbcdec`（上游 `cbcdec.c` 编译） |

> 本仓库不保存 S5M2X 密钥值；需要复现时从上游 `KEY_DC-S5M2X.txt` 读取。两把密钥都**不要公开、不要提交**。
