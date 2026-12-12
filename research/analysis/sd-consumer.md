# SD 卡消费者：卡上放什么文件会被相机读取 / 执行

> 建立日期：2026-11-29　|　分析者：离线静态分析（未接触相机）
> 范围：`artifacts/ram/*`、`artifacts/rfs1/*`、`artifacts/rfs2/*`、`docs/` 既有结论的交叉复核
> 产物：本文件 + 三个新工具 `tools/rfs_dump.py`（修 `dump-all` 的 bug）、`tools/strxref.py`（字符串 xref）、`tools/ioctl_scan.py`（ioctl request 解码）

**证据等级**沿用 `docs/61`：
**A** = 可由现有产物逐字节/逐指令复核；**B** = 多条静态证据支持但无运行态闭环；**C** = 候选假设。

**一句话结论**：卡上的文件**没有一处是"开机自动读"的**（A 级否证：Linux 侧 fstab / 启动脚本 / 设备树全关，BootROM 的 FAT 链指向 eMMC）；真正会读卡文件的是 **RTOS 侧的四条手动路径**（LUT 导入 / CAMSET 载入 / 菜单固件更新 / ROM BACKUP 回读）+ **Linux 侧的整卡扇区直通**（U 盘模式）。所以「SD 提供载荷」这条路必须靠"一次用户动作"或"自己写的 stub 去调 RTOS 的读卡例程"，而不是等开机自启。

---

## 〇、一页速览

| # | 卡上的对象 | 触发方式 | 由谁解析 | 证据 |
|---|---|---|---|---|
| 1 | 照片/视频（`DCIM` 一类的私有布局） | 拍照/录像时**写**；回放时**读** | **RTOS** | A（Linux 侧 0 命中）+ B（RTOS RAM 有文件记录表） |
| 2 | `AD_LUMIX/CAMSET/CAMSET0N.DAT` | 手动：`Save/Restore Camera Setting` → Load | **RTOS** | A（实物样本，docs/15）|
| 3 | `*.cube` / `*.vlt`（LUT） | 手动：LUT 库 → 添加 → 读卡 | **RTOS** | A（RTOS RAM 里有 LUT 槽名 `warm skin`）+ B |
| 4 | `S5M2U/A/F/X/K.TXT`（EEPROM 转储，卡根） | 手动：服务菜单 `ROM BACKUP → DSC→SD` 写 / `SDALL→DSC` 读回 | **RTOS** | A（真机产物，docs/05、docs/40）|
| 5 | 固件包（`UPD\0` 容器） | 手动：菜单固件更新；或按键旁路 | **RTOS** | A（docs/33 真机）+ C（卡上文件名）|
| 6 | 整张卡（扇区级） | 插 USB → 存储/PC 模式 | **Linux**：`sdd.ko` + `dfs` + `libDFSLib` + `ua` | A |
| 7 | 开机自动读任何文件 | — | — | **A 级否证**（见 §3.1）|
| 8 | `SD.DAT` / `SDRAM.PAR`（BootROM 字串） | — | BootROM | **未证**：无 xref，FAT 链指向 eMMC（docs/61）|

---

## 一、可复现基线

### 1.1 原料与哈希

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
shasum -a 256 artifacts/ram/{rtos_data.bin,pvc04v.dtb,rfs1.image,rfs2.image}
```

| 文件 | 大小 | 说明 |
|---|---:|---|
| `artifacts/ram/rfs1.image` | 3,541,669 | Linux 根 fs（squashfs/LZO，239 个普通文件），PA `0x4_012A0000` |
| `artifacts/ram/rfs2.image` | 19,063,281 | `/mnt/rfs2`（squashfs，470 个普通文件）|
| `artifacts/ram/rtos_data.bin` | 524,288 | **PA `0x4_21200000`**（见 §1.2）|
| `artifacts/ram/pvc04v.dtb` | 26,388 | 运行时设备树（`socionext,pvc04v-MC8223-2ND`）|

### 1.2 `rtos_data.bin` 的真实地址：`0x4_21200000`（重要）

`ram_dump.py` 的 `index` 是**半字索引**，`PA = 0x4_00000000 + 2×index`：

```bash
python3 - <<'PY'
import json
for f in ['rtos_data.bin','rtos_1ee00000.bin','kernel_2mb.bin','ipcu_2mb.bin','eeprom_ow.bin']:
    j=json.load(open(f'artifacts/ram/{f}.json'))
    pa=0x400000000+2*j["start"]
    print(f'{f:24s} PA = 0x{pa>>32:X}_{pa&0xFFFFFFFF:08X}')
PY
# rtos_data.bin            PA = 0x4_21200000   ← 本报告的主角
# rtos_1ee00000.bin        PA = 0x4_1EE00000   （与文件名自洽）
# kernel_2mb.bin           PA = 0x4_03700000   （与 u-boot 的 kernel_addr_r 自洽）
# ipcu_2mb.bin             PA = 0x4_AC000000   （与 DTS 的 SHMEM_TOP 自洽）
# eeprom_ow.bin            PA = 0x4_0F810000   （与 rtos.md 的待判 MMIO 候选自洽）
```

四条独立自洽 ⇒ 换算成立。**`0x4_21200000` 在 Linux 管理的 `0x4_03700000 + 160 MB`（到 `0x4_0D700000`）之外**，只能是 RTOS 世界的数据区；而 `rtos.md` 也记录「6,311 个绝对指针里 4,653 个指向 `0x4_212xxxxx`」——RTOS 代码直接操作这块。**这一条把"卡上文件簿记在 RTOS"从猜测变成结构证据。**

### 1.3 两个新工具

```bash
# 整树导出（rfs1_image.py 的 dump-all 有 bug：把输出目录当镜像打开）
python3 tools/rfs_dump.py artifacts/ram/rfs1.image work/sd/rfs1
python3 tools/rfs_dump.py artifacts/ram/rfs2.image work/sd/rfs2

# 字符串 → 引用代码（stripped AArch64 ELF 也能用，只用 llvm-objdump）
python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/dfs 'modprobe sdd' --ctx 0
python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/nwa '/etc/init.d/mediastart' --ctx 0
```

⚠️ 已知局限（写在工具 docstring 里，这里重复一次，免得被误读成"没有 xref"）：
`strxref.py` 用 **PT_LOAD 段**做 `文件偏移 → vaddr` 换算，这对**可执行文件**正确，对 **`.ko`（ET_REL）不正确**——
`.ko` 的每个 section 地址都是 `0`，字符串靠 `.rela.text` 的 **section+addend** 引用。
所以对 `sdd.ko` 用 `strxref.py` 会得到假的 0 命中（例如 `debug_log_addr` 实际在 `.rodata` 里、被 `.rela.text` 引用）。

---

## 二、先修正两个前提（否则后面全错）

任务背景里给的两条前提，与本轮实测**不一致**，必须先修：

### 2.1 修正 A：`/dev/sdd0` `/dev/sdd1` 不是块设备，也不是「RTOS 导出的虚拟块设备」

```bash
grep -E '/dev/sdd' artifacts/rfs1_tree.lst
# crw-rw-rw-  /dev/sdd0 [80,0]
# crw-rw-rw-  /dev/sdd1 [80,1]
```

- `crw` = **字符设备**，主设备号 80（`register_chrdev_region` 拿的实验号段）；
- 提供者是 **Panasonic 自己的 Linux 内核模块 `sdd.ko`**（`rfs1/lib/modules/4.19.124/extra/sdd.ko`，459,896 B，未 strip，755 个符号）：

```bash
strings -a work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko | grep -E '^(description|author|license|name|vermagic)='
# description=V11 SD device driver
# author=Panasonic
# license=Proprietary
# name=sdd
# vermagic=4.19.124 SMP mod_unload modversions aarch64
```

- 它是**寄存器级**驱动：`MD_SD1_Reg_Init` 里直接 `ioremap(0x19820000)`：

```bash
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump
$OJ -dr --start-address=0x17150 --stop-address=0x17168 work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko
#   17158: d2a33040  mov x0, #0x19820000
#   1715c: 94000000  bl __ioremap            <R_AARCH64_CALL26 __ioremap>
nm work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko | grep -E 'io_sd|_phys'
# io_sd_ch1_uhs1_virt / io_sd_ch1_uhs2_virt / io_sd_ch2_uhs1_virt / io_sd_ch2_uhs2_virt
# addr_rng_uhs1_reg_phys / addr_rng_uhs2_reg_phys
```

内部符号名就直接写着 **两个通道（ch1/ch2）× UHS-I/UHS-II 两套寄存器块**，还带 CMD17/18/20、UHS 调相、错误恢复、`Bus Power OFF`、`Stop_Card_Clock`。

### 2.2 因此，对「SD 控制器归 RTOS 独占」这一条要降级

`docs/61` §2.2 自己已经留了口子：「此前 `0x19830000` 全零只能说明采样时该窗口状态，不能单独作为『RTOS 独占两个 SD 卡槽』的寄存器级闭环……证据口径应降级」。本轮补上了缺失的那一半：

- **Linux 侧有一份完整的 SD 主机驱动，并且它 ioremap 的正是 `0x19820000`** ⇒ 说"Linux 看不到这个 IP"不成立；
- 用 `0x5C` 读 SDHCI 全零、读 USB3 有真值，**同样可以用"空闲时控制器时钟被关、槽未上电"解释**——`sdd.ko` 自己就有 `MD_SD1_Stop_Card_Clock`、`Bus Power OFF` 这些路径（A 级字串）；
- 关键旁证：`pvc_dfs_lock.ko`（5,000 B）的 modinfo 是 `description=DFS Lock Device Driver for linux`，它只导出 `pvc_dfs_lock` / `pvc_dfs_unlock` 两个**内核互斥量**（`nm` 可见），`sdd.ko` 依赖它 ⇒ 说明这套访问是**按需装载、需要串行化**的，不是常驻抢占。

**修正后的表述（B 级）**：
> SD 卡的**文件系统层与日常所有权在 RTOS**；Linux 侧另有一份 Panasonic 自研的**寄存器级**SD 驱动 `sdd.ko`，但它**只在"媒体模式"（U 盘 / 存储模式）被 `dfs` 按需装载**，此时相机不在拍摄态，卡由 Linux 接管。

### 2.3 「文件系统层不在 Linux」的三条独立证据（这是本报告的地基）

| # | 证据 | 命令 | 等级 |
|---|---|---|---|
| 1 | Linux 侧**没有任何卡上路径字串**：`DCIM` / `AD_LUMIX` / `100_PANA` / `.cube` / `.vlt` / `CAMSET` 全 0 命中 | `grep -r -a -l DCIM work/sd`（空） | A |
| 2 | 全 rootfs 的"带扩展名文件名字面量"只有 Linux 守护进程配置名（`resolv.conf`、`qcom_cfg.ini`…），**没有一个属于相机业务** | `grep -r -a -o -hE '[A-Za-z0-9_./-]{1,40}\.(dat\|bin\|cfg\|lut\|ini)' work/sd \| sort -u` | A |
| 3 | `dfs` 内部确实有 FAT 代码（`FAT12/16/32`、`EXFAT`、`NO NAME`、`\ROOT`、`findfirst mmap error`），**但这张镜像里没有任何客户端用它** | `grep -r -a -l 'dfs_th' work/sd` → 只有 `dfs` 自己 | A |

第 3 条最要命：`dfs` 监听两个 socket（`/tmp/unix_sockstream_dfs_th` 自己的线程通道、`/tmp/unix_sockstream_dfslib` 给 `libDFSLib`），而**文件级那条通道在整个 rfs1+rfs2 里找不到任何客户端**。RTOS 不是 Linux 进程，更没有 socket 可连 ⇒ 相机自己的文件 I/O **不可能**由 `dfs` 提供。

---

## 三、卡上文件的完整消费者清单（按触发方式分类）

### 3.1 自动（开机）—— **零**

| 检查项 | 结果 | 命令 |
|---|---|---|
| `/etc/fstab` 有卡条目？ | 没有，只有 tmpfs/devpts | `python3 tools/rfs1_image.py cat /etc/fstab` |
| 启动脚本会 mount 卡？ | `S??*` 只有 `S02-mount`/`S03-modules`/`S10-ifup`；`S02-mount` 只 `mount -a` + tmpfs 覆盖 | `python3 tools/rfs1_image.py cat /etc/init.d/S02-mount` |
| 启动脚本会起 `dfs`？ | 不会。`dfs` 只被 `/etc/init.d/mediastart` 启动，而 `mediastart` **不在** `S??` 序列里 | `python3 tools/rfs1_image.py cat /etc/init.d/mediastart` |
| 谁调用 `mediastart`？ | 全树只有 `nwa`（`grep -rn mediastart work/sd`），且调用点前有一条**条件分支** | `python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/nwa '/etc/init.d/mediastart' --ctx 6` |
| Linux 设备树里有卡槽？ | **没有**：只有 `mmc0@19830000`（SDIO Wi-Fi，okay）；`0x19820000`/`0x19824000` 两个真槽**节点根本不存在**；`emmc@19810000` 是 `disabled` | 见 §1 命令（fdt.parse） |
| 内核从哪启动根 fs？ | `slram=slram0,0x4012A0000,+0x400000` ⇒ **根 fs 在 RAM 里**，Linux 全程没有任何持久存储 | `docs/47` |

**结论（A）**：Linux 侧不存在"开机读卡"的任何代码路径。

RTOS 侧我们看不到（`program` 分区是密文），但有一条**结构性反证**：如果 RTOS 开机扫卡并执行什么，`docs/28` §3.5 的实测（卡根只放 1 KB 全零 `MC8223e.upd`、六组按键）本该至少触发一次 updater —— 六组全阴性。

### 3.2 自动（运行期，非开机）—— 只有「卡插入/媒体服务」这一层

`nwa` 是负责服务编排的 ICC 客户端（它直接 `CPU_Icc_*`/`CPU_Icsm_*` 连 IPCU，见 `nm -D -u nwa`）。它收到的某个 RTOS 事件会依次跑：

```
/etc/init.d/netstart → /etc/init.d/usbdevstart → /etc/init.d/usbhostinit → （另一分支） /etc/init.d/mediastart
```

`mediastart` 一跑，`dfs` 就 `modprobe sdd` 并接管整卡。这条链**由 RTOS 事件驱动**，且 `mediastart` 那一步带条件（`nwa` 状态 `+0x34` 非 0 才走）。等价于相机在说："现在把卡让给你（U 盘模式）"。

### 3.3 手动（正常菜单）—— 读卡文件的真正入口

| 功能 | 卡上对象 | 方向 | 落点 | 证据 |
|---|---|---|---|---|
| LUT 库 → 添加 LUT | `*.cube` / `*.vlt` | 卡→机身 | `lut_data`/`lut2_data` 分区 + RTOS RAM 槽名 | A（RAM 里 `warm skin`）+ B（分区全零=用户区）|
| Save/Restore Camera Setting | `AD_LUMIX/CAMSET/CAMSET0N.DAT` | 双向 | `menu_save` 分区 | **A**（8,969,645 B 实物样本，docs/15）|
| 回放 | 照片/视频 | 卡→机身 | 解码缓冲 | B |
| 卡格式化 | 整卡 | 写 | — | B（`dfs` 里有 mkfs 代码，到底谁在格式化未定，见 §11）|
| 固件版本 | 固件包 | 读 | — | A（docs/33）|

### 3.4 手动（PC / 存储模式）—— 整卡扇区直通

| 层 | 组件 | 能力 |
|---|---|---|
| 内核 | `sdd.ko` | 打开卡、14 个 ioctl、mmap 数据窗，**没有 read/write** |
| 用户态 | `dfs` | 收发请求、FAT/格式化、把扇区搬到/搬出共享缓冲 |
| 客户 | `libDFSLib.so` → `ua` / `ua_p2` | **只有 5 个扇区级命令** |

```bash
nm -D --defined-only work/sd/rfs2/usr/pvc/lib/libDFSLib.so | grep DFSLib
# DFSLib_DeviceOpen / DeviceClose / DeviceSectorRead / DeviceSectorWrite / DeviceGetGeoInfo
# （外加 Init/Exit；没有任何 file/dir/open/read 类导出）
```

### 3.5 手动（服务模式）—— 卡根 `.TXT` 双向通道（**A 级，最被低估的一条**）

`docs/40` 的真机产物：`ROM BACKUP → DSC→SD` 在**卡根目录**写出 6 个文件：

```
S5M2U.TXT  → UPDATE   64 KB     （含 MY PHOTO STYLE 3–10、SKIN 等用户设置字串）
S5M2A.TXT  → ADJUST   64 KB
S5M2F.TXT  → FIX      64 KB
S5M2X.TXT  → XTK      32 KB
S5M2K.TXT  → KIZU    256 KB
```

格式（A）：`###### EEPROM DATA INFORMATION ######` 头 + `#@1 AREA / #@2 TYPE / #@3 START / #@4 SIZE` + `H<偏移> <16 个 4-hex 值>,`；值是 **16-bit 大端字**，所以字节数 = 声明值 × 2。

反向 `SDALL→DSC (ID CHECK)` / `SDALL→DSC (FORCE)` **把这些文件读回机身、跳过 ID 校验**。这是整个仓库里**唯一一条"卡根文本文件 → 机身解析 → 持久写入"的双向通道**，且不依赖固件签名——它比 LUT/CAMSET 更值得当注入面研究（`recsize` 类边界问题在 §8 讨论）。

### 3.6 更新（菜单）—— 见 §5

---

## 四、Q1：相机正常的 SD 卡工作流

### 4.1 写：谁把照片写进卡

- **RTOS**（B 级，但结构证据很强）：

| 证据 | 内容 |
|---|---|
| A | Linux 侧 `DCIM`/`RW2`/`MOV`/`AVCHD` 等路径字串 **0 命中**（§2.3-1）|
| A | RTOS 数据区 `0x4_21200000` 有 **888 字节步长**的记录表，4 条，字段是 `name[9]` + `ext[4]`（`JPG` / `MP4`）+ 若干「文件夹号 / 文件号」配对（`0x74`=116、`0xd61..0xd65`=3425..3429）|
| A | 记录里的 `116` 与 `3428` 正好拼出文件名：`116×10000+3428 = 1163428` → `P1163428`（Panasonic 的 `P+7 位` 命名）|
| B | 同一区域还有自指针 `0x2122bec0`（指回本区），说明这是一张**被 RTOS 代码遍历的表** |

复现：

```bash
python3 - <<'PY'
import struct
d=open('artifacts/ram/rtos_data.bin','rb').read()      # PA 0x4_21200000
base,stride=0x18e44,0x378
for i in range(4):
    r=d[base+i*stride:base+(i+1)*stride]
    print(i,
          r[0x08:0x11].split(b'\0')[0].decode(),
          r[0x11:0x15].split(b'\0')[0].decode(),
          'A=%d/%d' % (struct.unpack_from('<I',r,0x98)[0],  struct.unpack_from('<I',r,0x9c)[0]),
          'B=%d/%d' % (struct.unpack_from('<I',r,0xc0)[0],  struct.unpack_from('<I',r,0xc4)[0]))
PY
# 0 P1163428 JPG A=0/0            B=116/3429
# 1 P1163429 JPG A=116/3425       B=116/3425
# 2 P1163425 MP4 A=116/3426       B=116/3426
# 3 P1163426 JPG A=1/4294967295   B=0/1430838400   ← 第 4 槽像未写完/已失效
```

读法（诚实标注）：这四对数字**落在文件名的同一数值域**（116×10000+3425…3429 ⇒ `P1163425`…`P1163429`），
但**哪一对是"本文件"、哪一对是"下一个/上一个"，尚未解出（C）**：rec0 的 `B` 是 3429 而名字是 3428，
rec3 的 `A` 是 `0xFFFFFFFF`（空标记）。可以确定的是：**这是一张"文件夹 116 + 文件号 3425–3429"的文件簿记表**，
而它躺在 RTOS 的私有数据区里。

> 注意 rec2 的扩展名是 **MP4** —— 视频也在同一张表里，说明这是统一的"最近文件/目录项"缓存，不是照片专用。

- **不写卡的**：`ua`（只做 USB MSC 转发）、`psm`（只做 HTTP/JSON 与流媒体）、`dfs`（只在媒体模式）。
- **未见**：`100_PANA` 这类目录名。它只可能硬编码在未解密的 `program` 分区里（同族先例：GX9 的 `a:\MC282.upd` 就是硬编码在主程序里的，见 `docs/28`）。**这是本报告最大的空白，见 §11。**

### 4.2 读：相机会不会读卡上的文件

**会**，而且有 4 条互不相同的读路径（§3.3/§3.5/§5）。但它们全部是**用户动作触发**：

| 读法 | 谁发起 | 触发条件 |
|---|---|---|
| 回放 | RTOS | 用户按播放键 / 手机 App 拉 `/media/gallery/*`（`psm` 向 RTOS 要数据）|
| LUT 导入 | RTOS | 菜单操作 |
| CAMSET 载入 | RTOS | 菜单操作 |
| 固件更新 | RTOS | 菜单操作（或 GX9 式按键旁路）|
| EEPROM 回读 | RTOS | 服务菜单 |
| 整卡扇区 | Linux | 插 USB + 存储模式 |

---

## 五、Q2：固件更新流程

### 5.1 容器与校验（A，来自 `docs/02`/`docs/26`/`docs/33`）

```
+0x000  "UPD\0"         magic
+0x004  block size 512
+0x00C  机型 ID 16B     "MC8223"=S5M2 / "MC8223X"=S5M2X
+0x01C  版本 u16×2      ← 版本门的判据
+0x040  CRC32(d[0x200:])
+0x200  "panasonic"
+0x220  ECDSA P-256 签名（r‖s，覆盖整个镜像）
+0x2DC  分区表 58×92B   name/A/size/B/flags/SHA-256/nonce
```

真机已验（`docs/33`）：把目录项 `flash` 改 1 处 + 版本抬 1 + 重算 CRC32 → **菜单接受、进度条跑到中途中止、重启后仍是 3.7**。⇒ **版本门在验签之前；验签在写 flash 之前**；相机无损。

### 5.2 是 RTOS 还是 Linux 做的

**RTOS。** 三条证据：

| # | 证据 | 命令 |
|---|---|---|
| 1 | rfs1/rfs2 里**没有任何 updater**：`UPD`/`.upd`/`MC8223` 的命中全是无关项（`wlan.ko` 的 "firmware upd"、`strace` 字串表、`psm` 的型号串、`sdd.ko` 的型号串） | `grep -r -a -l 'UPD' work/sd/rfs1 work/sd/rfs2` |
| 2 | `/usr/pvc/bin` 下 35 个条目里没有 updater（只有 `ua`/`ua_p2`/`psm`/`dfs`/`nwa`/`link`/`lvdp`/`ptpip`/`picm`/`nws`/`usbd`/`uha`/`dlna`/`bt*`/测试工具） | `python3 tools/rfs1_image.py list \| grep /usr/pvc/bin` |
| 3 | 更新所需的两个能力（读卡根文件 + 写 flash）都只在 RTOS 侧（卡归 RTOS；flash 是 `flags=3` 加密分区） | `docs/02`、`docs/26` |

另外 **USB 固件更新是第三条独立通道**（Tether 的 `0x9406` + `0x9606/0x9607`，`docs/35`），同样不经 Linux；真机发 `0x9406` 被拒（`docs/35` §4.5）。

### 5.3 卡上文件名：**未验证（C）**，这是必须补的一格

| 线索 | 内容 | 等级 |
|---|---|---|
| GX9 反汇编（同族先例） | 主程序里硬编码 `a:\MC282.upd` / `MC282e.upd`，由**三路 ADC 的按键谓词**（bits `0x508`）触发 | A（他人产物）|
| S5M2 类推 | `MC8223.upd` / `MC8223e.upd` | C |
| 实测 | `docs/28` §3.5：卡根只放 1 KB 全零 `MC8223e.upd`，试 6 组按键 → 全部正常开机、无提示 | A（阴性）|
| 菜单路径 | `docs/33` 把改过的包**复制到卡**后菜单接受了它 ⇒ 菜单确实读卡根文件；但**没记录用的是什么文件名** | A（对"读卡"）/ C（对文件名）|

⇒ **零风险补测**（不用改固件、不用写内存）：拿官方 `S5m2_V37.bin` 分别以 `S5m2_V37.bin`、`MC8223.upd`、`MC8223e.upd` 三个名字单独放卡根，进菜单「固件版本」看是否弹出可更新项。**三种都试，一次只放一个。**

---

## 六、Q3：`dfs` 的角色、5 个操作码、以及"反过来能不能读文件"

### 6.1 它怎么起来的

```bash
python3 tools/rfs1_image.py cat /etc/init.d/mediastart
# export LD_LIBRARY_PATH=/usr/pvc/lib
# modprobe pvc_dfs_lock
# cd /usr/pvc/bin ; ./dfs &
```

`dfs` 开头自己还会 `system("modprobe sdd debug_log_addr=%lld debug_log_size=%d")`，然后：

```asm
40f604: adrp x20, 0x46c000 ; 40f614: add x20, x20, #0xb60   ; "/dev/sdd0"
40f650: bl open@plt                                          ; O_RDWR|... 
40f670: bl pvc_eeprom_read@plt                               ; 从 EEPROM 读 2 字节
40f688: bl ioctl@plt                                         ; 0x40045d15，参数 20
```

（`pvc_eeprom_read(1, …)` + 旁边那条 `power cycle time set error (%d)` 字符串 ⇒ 疑似在跟机身对"卡上电计数"，B/C。）

### 6.2 接口只有 ioctl + mmap（**没有 read/write**）

```bash
nm -D -u work/sd/rfs1/usr/pvc/bin/dfs | grep -E ' (read|write|lseek|lseek64)$'   # 空
```

`dfs` 对 `/dev/sdd0` 的全部 I/O 走 **14 个 `_IO*('0x5d', …)` 命令**（A，逐条从反汇编抽出）：

| request | 语义类型 | 首次出现 |
|---|---|---|
| `0x40185d03` | `_IOW(0x5d,0x03, 24)` | 0x40fcb8 |
| `0x80045d04` | `_IOR(0x5d,0x04,  4)` | 0x40fcdc |
| `0x80045d05` | `_IOR(0x5d,0x05,  4)` | 0x40fb54 |
| `0xc0085d06` | `_IORW(0x5d,0x06, 8)` | 0x40fd80 |
| `0x80805d07` | `_IOR(0x5d,0x07,128)` | 0x40fba8 |
| `0x81005d0a` | `_IOR(0x5d,0x0a,256)` | 0x40fc70 |
| `0x80045d0b` | `_IOR(0x5d,0x0b,  4)` | 0x40fc28 |
| `0x40045d0c` | `_IOW(0x5d,0x0c,  4)` | 0x40fcfc |
| `0x400c5d0d` | `_IOW(0x5d,0x0d, 12)` | 0x40fc94 |
| `0xc0105d0e` | `_IORW(0x5d,0x0e,16)` | 0x40f468 |
| `0xc0105d0f` | `_IORW(0x5d,0x0f,16)` | 0x40f558 |
| `0x80045d10` | `_IOR(0x5d,0x10,  4)` | 0x40f4a8 |
| `0x40345d13` | `_IOW(0x5d,0x13, 52)` | 0x40f72c |
| `0x40045d15` | `_IOW(0x5d,0x15,  4)` | 0x40f688 |

复现（一条命令，14 条全部重算）：

```bash
python3 tools/ioctl_scan.py work/sd/rfs1/usr/pvc/bin/dfs --dis work/sd/dfs.dis
python3 tools/ioctl_scan.py work/sd/rfs1/usr/pvc/bin/dfs          # 不缓存也行，现场反汇编
# 输出与本表逐行一致，末行 "--- 14 个互不相同的 request ---"
```

> `0x13`（52 字节）、`0x07`（128 字节）、`0x0a`（256 字节）的尺寸很像 CID/CSD/SCR/SD-Status 这类寄存器块；`0x03`（24 字节）、`0x06`（8 字节）很像"扇区读/写请求"。**语义未逆出（C）**，但尺寸分布强烈提示这是一套"卡片初始化 + 状态查询 + 数据搬运"的私有 ABI。

### 6.3 5 个操作码是给谁用的

`libDFSLib.so`（10,144 B，**只有 5 个业务导出**）从 `/tmp/unix_sockstream_dfslib` 连 `dfs`。请求结构（A：布局；B：字段名）：

```
+0x00  u32  1                协议版本
+0x10  u32  opcode           0x53 Open / 0x54 Close / 0x55 SectorRead / 0x56 SectorWrite / 0x57 GetGeoInfo
+0x18  u32  device handle    （Open 传入设备号；句柄 <0 视为未打开）
+0x20  u64  buffer 地址      （**客户端地址**，因为 dfs 用 mmap 共享同一段内存）
+0x28  u32  sector
+0x2c  u32  sector count
+0xc0  u64  自指针
回复： +0xdc u32 = opcode 回显（不匹配就 perror 并返回 0xFFFF）
       +0xf0 16 B = GetGeoInfo 的 4×u32（每扇区字节数/扇区数/…）
```

复现：

```bash
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump
nm -D --defined-only work/sd/rfs2/usr/pvc/lib/libDFSLib.so | grep DFSLib    # 只有 5 个 Device* + Init/Exit
$OJ -d --print-imm-hex work/sd/rfs2/usr/pvc/lib/libDFSLib.so \
  | sed -n '/<DFSLib_DeviceSectorRead>:/,/<DFSLib_DeviceSectorWrite>:/p'    # 看 opcode 0x55 与请求字段
```

**调用者只有两个**，而且都只做扇区搬运：

```bash
nm -D -u work/sd/rfs2/usr/pvc/bin/ua   | grep DFSLib   # 7 个（5 业务 + Init/Exit）
nm -D -u work/sd/rfs2/usr/pvc/bin/ua_p2| grep DFSLib   # 同上
grep -r -a -l 'DFSLib_DeviceOpen' work/sd              # 只有 ua / ua_p2 / libDFSLib.so
```

`ua` 是 USB **MSC（U 盘）** 的用户态实现：它转发 SCSI 命令，数据走 `/dev/scullp0`（buffer 驱动）+ `/dev/g_ms`（`g_pvc_mass_storage` gadget），扇区读写落到 `libDFSLib`。字符串自证：`ua_NotifyMediaAccess`、`UA_MEDIA_SD`、`UA_MEDIA_XQD`、`ua_USBDriverSetInquiryData`、`ua_SetCommandResult: Invalid Parameter, LUN=%ld`。

### 6.4 「反过来」有没有读卡上文件的能力？

分三层回答：

| 层 | 有没有文件级 API | 依据 |
|---|---|---|
| `libDFSLib.so` | **没有**。只有 5 个 `Device*`（扇区/几何），没有 open/read/dir/mkdir | `nm -D --defined-only` |
| `dfs` 进程内部 | **有**。`FAT12/16/32`、`EXFAT`、`NO NAME`、`\ROOT`、`findfirst mmap error`，以及 BPB `+0x52` 写 `"FAT32   "`、`+0x1FE` 写 `55 AA` ⇒ **它还带一个 mkfs** | `python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/dfs 'FAT32' --ctx 4` → 4 处引用，其中 `0x412520` 是 mkfs |
| 这张镜像里的客户端 | **没有**。文件级通道 `/tmp/unix_sockstream_dfs_th` 在整个 rootfs 里只有 `dfs` 自己引用 | `grep -r -a -l dfs_th work/sd` |

⇒ **结论（A）**：`dfs` 对 Linux 暴露的**只有扇区级**能力；它自己的 FAT 层在本机镜像里没有消费者，属于**未使用/为别的机型变体准备**。所以「任何 Linux 进程都能读卡上的文件」**不成立**；能做的只有"把整张卡当裸盘读"，也就是 U 盘模式的语义。

（这也顺带解释了为什么 `psm` 的相册 API 拿不到卡：它走 `libpvc` 的 `pvc_mem_open`/`pvc_mmap` 共享内存向 RTOS 要 JPEG，而不是去读文件。`nm -D -u psm | grep pvc_` 可见。）

---

## 七、Q4：相机有没有「从 SD 卡启动 / 加载」的概念

### 7.1 静态否证（A）

| 层 | 结论 | 依据 |
|---|---|---|
| u-boot | 卡启动命令编进去了但三道闸全关（`BOOTCOMMAND` 写死 `unzip+booti`、`BOOTDELAY=-2`、u-boot DTS 里 `sd1/sd2` disabled、无 env 存储后端） | `docs/14` §3 |
| Linux | 无（§3.1） | 本文件 |
| BootROM | 有 FAT12/16/32 字串 + 8.3 名 `SD      .DAT` / `SDRAM   .PAR`，**但 0 处 A64 xref**，可见的 FAT 链落在 eMMC `0x19810000` | `docs/61` §2.3/§2.5 |

BootROM 的证据我再复核了一遍（A）：

```bash
python3 - <<'PY'
d=open('artifacts/ram/bootrom_full_128k.bin','rb').read()
for p in [b'FAT12   ',b'FAT16   ',b'FAT32   ',b'SD      .DAT',b'SDRAM   .PAR']:
    i=d.find(p); print(f'{p!r:16s} @0x{i:05x}  ->  0x{0x08200000+i:08x}')
PY
# FAT12/16/32  @0x15308/0x15318/0x15328
# SD      .DAT @0x15338      ← 8.3 目录项模板（不是可执行契约）
# SDRAM   .PAR @0x15348
```

**「名字存在」≠「有代码用它」**。而且这五个字串在 G9M2 的 BootROM 里**逐字节相同**（`docs/59`），说明它们是共享驱动/库代码的一部分，不是机型专属的启动契约。

#### 7.1.1 本轮新查：那一页唯一的消费者是「容量/类型解码器」，不是文件加载器

`docs/61` 只说了"没找到 xref"。我把整份 BootROM 包成 ELF 后**再把那一页的所有引用找了一遍**，结论更明确：

```bash
python3 analysis/tools/raw2elf.py artifacts/ram/bootrom_full_128k.bin work/sd/bootrom.elf 0x08200000
$OJ -d --print-imm-hex work/sd/bootrom.elf > work/sd/bootrom.dis
python3 tools/strxref.py work/sd/bootrom.elf 'FAT12   ' --dis work/sd/bootrom.dis --ctx 0   # xref 0
python3 tools/strxref.py work/sd/bootrom.elf 'SD      .DAT' --dis work/sd/bootrom.dis --ctx 0 # xref 0
grep -n '0x8215000' work/sd/bootrom.dis        # 全 ROM 只有 1 处：0x82144e8
```

全 ROM 只有 **一条** 指令摸到这一页（`0x82144e8: adrp x2, 0x8215000`），而且它取的是**字符串后面 0x20 字节**的那张 u16 表（`+0x358`），不是文件名。看它怎么用（A）：

```asm
82144e0: ubfx x1, x1, #3, #4        ; [x19+0x40b] 的 bits3..6 → 表索引 0..15
82144e4: add  w1, w1, w1            ; ×2（u16）
82144e8: adrp x2, 0x8215000 ; add x2,x2,#0x358
82144f0: ldrh w2, [x2, w1]          ; 表值 ∈ {0x64,0x78,0x82,0x96,0xC8,0x104,0x12C,0x15E,0x190,0x1C2,0x208,0x226,0x258,0x2BC,0x320}
82144f4: and  w1, w3, #7            ; [x19+0x40b] 的低 3 位 = 4 路选择
82144f8: cmp  w1,#1 ; b.eq → mul w2, w2, #10      (0x146a4)
8214500: cbz  w1    →            w2 原值        (0x146ac)
8214504: cmp  w1,#2 ; b.eq → mul w2, w2, #100     (0x146b4)
8214508: cmp  w1,#3 ; b.eq → mul w2, w2, #1000    (0x146c0)
82146ac: str  w2, [x20, #0x8]
...
8214520: mov  w1,#0x2f ; strb w1,[x0,#1]          ; 写字符 '/' 
8214534: mov  w1,#0x208 ; mov w0,#0x306 ; bl 0xec78 ; bl 0x1041c   ; 造串 + 画
```

`表值 100…800 × {1,10,100,1000}` + 写 `/` + 造串 —— 这是**容量/类别的十进制分组解码 + 文本生成**，典型形态是诊断屏/状态显示，**不是"读文件"**。

⇒ 判定（B）：`FAT12/FAT16/FAT32` 与 `SD.DAT/SDRAM.PAR` 这五个 8.3 字串是**孤立的模板数据**，同一页里被真正使用的只有那张 u16 容量表。结合
`docs/61` §2.3 的「可追的 FAT 链落在 eMMC `0x19810000`」，BootROM 里的 FAT 代码**更可能是给内部 eMMC 用的**，`SD.DAT` 只能算"待证线索"，不能算"开机读卡"。

> 仍需保留的一句：BootROM 的 `0x0–0xFFFF` 段里大量代码不是干净 A64（`docs/61` §2.4：218 次 `bl` 进 `0xD400–0xFFFF`，只有 14 个目标）。**"没 xref" 的可信度只覆盖"干净 A64 段"**，覆盖不到那段。

### 7.2 唯一有实据的「卡根文件名 → 机身」硬编码

- **GX9**（同族、更早一代）：主程序里硬编码 `a:\MC282.upd` / `MC282e.upd`，需要按键谓词（A，他人反汇编）。
- **S5M2**：同族类推的 `MC8223e.upd` 六组按键实测阴性（A）；菜单路径确实读卡（A）。
- **服务模式**：卡根 `S5M2*.TXT` 可被 `SDALL→DSC` 读回（A，`docs/40`）。

⇒ **「从卡加载」在这台机上是真的，但形态是"特定文件名 + 特定用户动作 + 特定解析器"，不是 autoexec。** 这与 `docs/14` 的启发 2（三条免签名通道）完全一致，本轮只是把"用户动作"这一维补实了。

### 7.3 还没被否掉的可能

`program` 分区（RTOS 主程序）是密文，我们**没有它的明文**，所以严格说只能否证"Linux/BootROM/u-boot 层没有自启"，**不能否证 RTOS 主程序里有硬编码的卡路径**。这是 `docs/19` 的 C2/C4 至今未闭合的根本原因，也是 §11 的第一优先级。

---

## 八、Q5：LUT / CAMSET / 自定义设置

### 8.1 LUT —— **RTOS 侧，且能在 RAM 里看到用户数据的落点**（A）

```bash
python3 - <<'PY'
import re
d=open('artifacts/ram/rtos_data.bin','rb').read()      # PA 0x4_21200000
print([hex(m.start()) for m in re.finditer(rb'warm skin', d)])
PY
# 7 处：0x12eae 0x15b6e 0x171ce 0x2ba7e 0x2d606 0x2ed1e 0x31b4e
# （多份副本，像"设置缓存 / UI 缓存 / 回写缓冲"各存一份；为什么 7 份未解，C）
```

槽位现场（A）：

```
0x012e98: 01 00 00 00 00 00 00 00        ← 使能 / 类型
0x012ea6: 64 00 00 00                    ← 0x64 = 100，很像"LUT 强度 0–100"
0x012eae: 11 | "warm skin" + 长串 00    ← 前 1 字节 0x11（序号/类型？），后面是定长名字槽（槽长未定）
```

`0x11` 是槽位序号的候选（第 17 个？）——但菜单 XML 里自定义槽只有 10 个（`menu_item_id_ph_sty_custom_lut1..10`），**对不上，未解**（C）。

```bash
grep -o 'menu_item_id_ph_sty_custom_lut[0-9]*' artifacts/menuxml_S5M2.xml | sort -u
grep -o '<title id="[^"]*">[^<]*LUT[^<]*</title>' artifacts/menuxml_S5M2.xml | sort -u
# <title id="title_ph_sty_rt_lut">REAL TIME LUT</title>（多语言各一条）
```

配套（`docs/14` §10.2）：`lut_data`/`lut2_data` 分区在固件包里**全零** = 纯用户数据区；`.cube` 是公开文本格式、`LUT_3D_SIZE` 由文件自己声明——**注入面就在这一句**：若 RTOS 解析器按声明尺寸分配/寻址而不校验 ≤33，就是堆/栈溢出候选（C，需主核明文才能判）。

**能不能注入别的东西**：`.cube` 是文本，解析器是 C 写的，边界只在 `LUT_3D_SIZE` / `DOMAIN_MIN|MAX` / 行数三处；**比 CAMSET 更适合 fuzz**（可脚本批量生成、可版本控制、失败通常只是"文件不支持"）。**但目前没有主核明文，无法判定是否越界**——这是"能造料、不能判死"的状态。

### 8.2 CAMSET —— **A 级实物，格式骨架已确证**（`docs/15`）

```
卡内路径：AD_LUMIX/CAMSET/CAMSET01.DAT      （8,969,645 B，zip store 未压缩）
头 52 B： "Panasonic" / "DC-S5M2" / +0x2c 尾偏移 / +0x30 对齐 0x800
记录：    [id u16][recsize u16][payload]，**步进 = recsize**
终止：    文件尾 id=0xFFFF, recsize=0
```

- 明文、无压缩 ⇒ 反序列化目标直接可见；
- 攻击面：`recsize`（≤0xFFFF）与 `id`（可重复/可乱序）完全由文件决定，落点是 `menu_save` 明文区（512 B 零头 + `0xFF` 空槽）；
- **仍未定**：块间结构、ID→设置项映射、`0x2C` 长度字段语义。

### 8.3 与 LUT/CAMSET 同级的第三条：ROM BACKUP 的 `.TXT`（§3.5）

它的价值被低估了：**唯一"卡根文本文件 → 机身解析 → 持久写入"** 的双向通道，且 `SDALL→DSC (FORCE)` 明确**跳过 ID 校验**。如果回读解析器对 `H<偏移>` 的偏移/长度不设上限，那是比 `recsize` 更直接的越界写候选（C）。风险提示：`SDRAM.PAR` / `S5M2*.TXT` 相关的错误内容可能导致**不开机**，`docs/59` 已明确警告，别在唯一工作机上盲试。

---

## 九、Q6：最关键的猜测——卡上的载荷怎么进 RAM

### 9.1 先把「为什么需要 SD」讲清楚：这是**带宽**问题，不是引导问题

| 通道 | 实测速率 | 出处 |
|---|---|---|
| 服务模式 `0x5C` 块读（1 KiB/次） | **≈537 KB/s** | `tools/dump5c.py` docstring |
| 服务模式 `0x75` 半字读 | **≈1 KB/s**（512 KB 用了约 8 分钟） | `artifacts/ram/rtos_data.bin.log` 尾部 `1042 B/s` |
| 服务帧开销 | 每次读 3 个控制传输，约 **3 ms**，是固件硬下限 | `docs/40` §五 |

⇒ 一个 10–100 MB 级的载荷**不可能**走 USB 服务通道（`0x75` 要走 **10 小时 / 10 MB**）。`0x5C` 虽然 537 KB/s，但要按 1 KiB 分块、且长跑会挂（`docs/43`），10 MB 也要 ~20 秒且高概率中断。

⇒ **分工必然是：USB 只写一个几 KB 的 stub（RAM 补丁 + 跳转），MB 级载荷放卡上。** 这正好解释了用户情报里的「S9 和 S5M2 都是通过 USB 和 SD 卡实现的」——**两者不是二选一，是"小数据走 USB、大数据走卡"**。（C，但推理链是硬的。）

### 9.2 载荷进 RAM 的三条可能机制

| # | 机制 | 可行性 | 判据 |
|---|---|---|---|
| **M1 开机自动扫卡** | RTOS 在 boot 阶段读卡根某文件并执行 | **低**：Linux/BootROM 层已 A 级否证；RTOS 层未见；`docs/28` 六组按键全阴性 | 若 M1 成立，无 USB 冷启动也能跑 ⇒ `docs/19` 的 C2/C3 必须成立 |
| **M2 用户动作触发** | 借官方解析器把文件内容搬进 RAM，再由 stub 劫持 | **高**：四条手动路径全部实测存在（§3.3/§3.5/§5），每条都必然把文件内容读进 RAM 缓冲 | 一次菜单操作即可，不需要开机 |
| **M3 stub 主动调 RTOS 读卡例程** | USB 写入的 detour 跳到 RTOS 已有的"读卡→缓冲"函数 | **最高**：与 `docs/17` 的 detour 模型完全兼容，且不依赖任何"文件契约" | 需要定位 RTOS 的读卡函数（§11-2）|

**我的判断（C→B）**：**M3，或者 M2+M3 的组合**。理由：

1. `docs/17` 已经把 DC-S5 的机制钉死到"RAM detour + 用户操作触发"（计数器 0→2 是真机实证）；EOSHD 多做的**唯一一步**是"找到了开机必经路径上的代码点"。但本项目 `docs/28` 的实测（六组按键 + 卡根文件）恰恰说明**开机路径没有被找到**；
2. 而 M3 不需要开机路径：stub 只要 hook **任意一个**"会读卡并把内容放进 RAM"的 RTOS 函数，然后让用户做一次正常操作（打开 LUT 库 / 进固件版本 / 载入 CAMSET），载荷就进 RAM 了；
3. 这也解释了他为什么必须"每个固件版本重新做"——hook 的是按版本变化的固定地址。

### 9.3 这个模型的可证伪点（很便宜）

| 观测 | 结论 |
|---|---|
| 已激活的机器**拔电池**后无 USB 仍能跑卡上程序 | **推翻 M1**（RAM 补丁不跨断电）⇒ 只剩 M2/M3 或"存在持久 flag" |
| 换一张**只复制可见文件**的卡，行为不变 | 卡上没有"绑定卡身份"的隐藏文件 ⇒ 载荷就是普通文件 |
| 换卡后失效、原卡有效 | 存在卡身份绑定（CID/序列号）⇒ 需要 dump 卡的 CID |
| 卡上什么文件都不放，仍能启动 hack | 载荷全在 RAM 且不跨断电 ⇒ 与 M3 矛盾，倾向"写 flash 持久化" |

---

## 十、判定实验（离线做完的 / 需要相机的）

### 10.1 离线、零风险（现在就能做）

| # | 动作 | 产出 |
|---|---|---|
| 1 | ~~扫 BootROM 的 `0x15308` xref~~ **已做，见 §7.1.1**：全 ROM 只有 `0x82144e8` 一处摸这一页，取的是 `+0x358` 的 u16 表（容量解码），五个 8.3 字串仍无 xref | 结论前置给 §7.1 的 B 级判定 |
| 2 | 在 RTOS 区 `0x4_1CB00000..0x4_20DFFFFF` 里找**不需要字符串**的 FAT 特征：`0xAA55`/`0x55AA` 立即数、`0x1FE`/`0x200` 常量、除以簇大小的 `madd` 序列 | 定位 RTOS 的 FAT 代码（不依赖字符串） |
| 3 | 把 `ipcu_2mb.bin`（PA `0x4_AC000000`）按 `docs/48` 的描述符切开，找 RTOS→Linux 的命令表 | 若存在 "read card file" 命令 ⇒ Linux 也有文件级能力 |
| 4 | 用 `dfs` 的 mkfs 参数（`0x4124xx` 附近）反推它写出的 BPB | 与真机格式化出来的卡比对，判定"格式化是 RTOS 还是 dfs" |

### 10.2 需要相机（当前被 dump 占用，排队）

| # | 动作 | 风险 |
|---|---|---|
| 5 | 卡操作进行中（回放/存图瞬间）用 `0x5C` 读 `0x19820000` / `0x19824000` | 零（只读）|
| 6 | 三种文件名各试一次菜单固件更新（§5.3） | 零（不点"开始"）|
| 7 | 一张卡先由相机格式化，再拷到 PC 看分区表/簇大小/卷标 | 零 |
| 8 | 拆机接 serial7（`0x0e700070`，115200n8），冷启录 bootlog | 低（唯一能直接看"开机是否碰卡"的观测面）|

---

## 十一、还需要 dump 什么（按价值排序）

| # | 目标 | 为什么必须 | 怎么拿 |
|---|---|---|---|
| **1** | **`program` 分区明文**（或 RTOS 主程序任一版本明文） | **唯一**能给出卡路径字串（`DCIM`、目录名、`MC8223.upd`、`.cube`）和按键谓词的层。没有它，Q1 的目录结构、Q2 的文件名、Q4 的自动分支全部只能到 B/C | 需要 `flags=3` 的解密密钥（`docs/02`/`docs/26`：静态穷举阴性）；或 `0x38` flash 读 + 已有密钥 |
| **2** | **RTOS 读卡例程的地址**（在 `0x4_1CB00000..0x4_20DFFFFF` 里） | M3 方案的落点：hook 它 = 载荷自动进 RAM | 离线可做（§10.1-2）：不需要字符串，靠 `0xAA55`/`0x200`/簇步进常量 |
| **3** | **RTOS RAM 里 888 字节文件表的遍历者** | 找到它 = 找到 RTOS 的目录操作入口，顺藤摸到 FAT | 用 `rtos.md` 的 6,311 个指针表，反查指向 `0x4_2120xxxx` 的代码 |
| **4** | **`ipcu_2mb.bin` 的命令表** | 判定 Linux 有没有"代 RTOS 读卡文件"的命令 | 已有产物，纯离线 |
| **5** | **DFS 文件级通道的真实客户端**（`nwa` 状态 `+0x34` 谁写） | 若它真有客户端，§6.4 的结论要改 | 反汇编 `nwa` 的 ICC 收包路径 |
| **6** | **MBR / BPB 快照**（用户自己拷一张卡的扇区 0–1） | 确认"两个槽 vs 两个分区"：`/dev/sdd0` 是整盘、`sdd1` 是分区 1，还是两个槽？直接决定 U 盘模式能看到什么 | 零风险，PC 上 `dd` 即可 |
| **7** | **服务模式 `0x38`（flash 字读）** | 若能读 flash，可绕过"program 不在 RAM"的死结 | 有变砖/冻机风险，`docs/28` 明示未试 |
| **8** | **serial7 bootlog** | C1/C2 的唯一直接观测 | 拆机 |
| **9** | **`sdd.ko` 的 `debug_log_addr` / `debug_log_size` 两个模块参数**（`brainstorm.md` 的 B19） | 若"把 I/O 日志写到指定物理地址"里的**地址或内容**能被外部影响，就是一条"任意物理地址写"候选 | 离线：本次已确认 `sdd.ko` 的未定义符号里有 `param_ops_ullong` + `param_ops_uint`（正好对应这两个参数的类型），而 `dfs` 是从**自己的 BSS**（`0x486330`/`0x486338`，`0x486000` 在 `__bss_start__` 之后 = 零初始化）取值传给 `modprobe sdd debug_log_addr=%lld debug_log_size=%d` 的 ⇒ **地址由 `dfs` 运行时决定，目前未见外部输入能影响它**（B/C，谁的写入者未定位）|

---

## 十二、本报告修正 / 新增的结论

### 修正

1. **「SD 控制器归 RTOS 独占」→ 降级**（B）：Linux 侧有一个 Panasonic 自研的**寄存器级** SD 驱动 `sdd.ko`（`ioremap(0x19820000)`，ch1/ch2 × UHS-I/II，755 符号），它按需装载、用 `pvc_dfs_lock` 串行化；`0x5C` 读 SDHCI 全零更可能是"空闲时时钟关闭/槽未上电"。**但文件系统层仍然在 RTOS**（§2.3 三条独立证据）。
2. **「`/dev/sdd0`/`sdd1` 是 RTOS 导出的虚拟块设备」→ 更正**（A）：它们是 `sdd.ko` 注册的**字符设备**（major 80），且 `dfs` 只用 `ioctl`+`mmap`，**从不用 read/write**。
3. **「`dfs` 只是个转发器」→ 更正**（A）：它内置 FAT12/16/32/exFAT 解析 + **mkfs**（BPB `+0x52` 写 `"FAT32   "`、`+0x1FE` 写 `55 AA`），但这张镜像里**没有文件级客户端**——所以它对本机只暴露扇区级能力。

### 新增（A 级）

4. **`rtos_data.bin` = PA `0x4_21200000`**（换算经 4 处独立自洽校验，§1.2），区内含：
   - 888 字节步长的**文件记录表**（`P1163428.JPG` / `P1163425.MP4` …），文件名与计数器 `116×10000+3428` 自洽；
   - **LUT 槽名 `warm skin`**（×7 份）+ `0x64`=100（强度）+ 使能位；
   - 机身序列号 `WJ5CC001247`（×9）。
   ⇒ **"卡上文件簿记 + LUT 库"在 RTOS**，这是本轮最硬的新证据。
5. **`sdd.ko` 的 14 个 `_IO*('0x5d', …)` 私有 ABI** 完整列表（§6.2）。
6. **`libDFSLib.so` 的请求结构**（§6.3）：opcode 在 `+0x10`、句柄 `+0x18`、**buffer 是客户端地址**（靠 mmap 共享，`dfs` 里那句 `dfs_strmr_addr out of range (%p)` 就是它的边界检查）。
7. **`dfs` 的启动链**：`S10-ifup → nwa → （RTOS 事件，带条件）→ /etc/init.d/mediastart → modprobe pvc_dfs_lock + ./dfs &`，`dfs` 再 `system("modprobe sdd …")`。

### 新增工具

| 工具 | 作用 |
|---|---|
| `tools/rfs_dump.py` | 修掉 `rfs1_image.py dump-all` 的 bug（把输出目录当镜像打开），整树导出 rfs1/rfs2 |
| `tools/strxref.py` | stripped AArch64 ELF 的字符串 xref（只用 macOS 自带 `llvm-objdump`），本文件所有 xref 结论都由它复现 |
| `tools/ioctl_scan.py` | 扫 `mov`+`movk` 拼出来的 ioctl request 并解码成 `_IOW/_IOR/_IOWR(type,nr,size)`；§6.2 的 14 条由它重算 |

---

## 附录：本文件用到的全部命令（可直接粘）

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump

# 0) 导出两个根 fs（symlink 跳过）
python3 tools/rfs_dump.py artifacts/ram/rfs1.image work/sd/rfs1
python3 tools/rfs_dump.py artifacts/ram/rfs2.image work/sd/rfs2

# 1) Linux 侧有没有卡上路径字串？（全部应为空）
for t in DCIM AD_LUMIX 100_PANA .cube .vlt CAMSET; do grep -r -a -l -F "$t" work/sd || true; done

# 2) 谁在用 dfs / DFSLib
grep -r -a -l 'dfs_th'      work/sd          # 只有 dfs
grep -r -a -l 'DFSLib_DeviceOpen' work/sd   # 只有 ua / ua_p2 / libDFSLib.so
nm -D --defined-only work/sd/rfs2/usr/pvc/lib/libDFSLib.so | grep DFSLib

# 3) /dev/sdd0 / sdd1 是什么设备
grep -E '/dev/sdd' artifacts/rfs1_tree.lst                      # crw [80,0] / [80,1]
strings -a work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko | grep -E '^(description|author|license|name)='
$OJ -dr --start-address=0x17150 --stop-address=0x17168 \
    work/sd/rfs1/lib/modules/4.19.124/extra/sdd.ko | tail -4     # mov x0,#0x19820000 ; bl __ioremap

# 4) 设备树里有没有卡槽
python3 -c "
import sys; sys.path.insert(0,'analysis/tools'); import fdt
for p,pr in fdt.parse('artifacts/ram/pvc04v.dtb'):
    f='/'+'/'.join(p[1:])
    if any(k in f for k in ['mmc','emmc','nand']):
        print(f, pr.get('status',b'okay').decode().strip(chr(0)))"

# 5) dfs 的启动链与 ioctl ABI
python3 tools/rfs1_image.py cat /etc/init.d/mediastart
python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/dfs 'modprobe sdd' --ctx 0
python3 tools/strxref.py work/sd/rfs1/usr/pvc/bin/nwa '/etc/init.d/mediastart' --ctx 6
$OJ -d --print-imm-hex work/sd/rfs1/usr/pvc/bin/dfs > work/sd/dfs.dis
python3 tools/ioctl_scan.py work/sd/rfs1/usr/pvc/bin/dfs --dis work/sd/dfs.dis   # 14 条 _IO*('0x5d')

# 6) RTOS 数据区（PA 0x4_21200000）里的文件名 / LUT 名 / 序列号
python3 - <<'PY'
import re,struct
d=open('artifacts/ram/rtos_data.bin','rb').read()
print('lut   ', [hex(m.start()) for m in re.finditer(rb'warm skin', d)])
print('p-num ', [hex(m.start()) for m in re.finditer(rb'P\d{7}', d)])
print('serial', [hex(m.start()) for m in re.finditer(rb'WJ5CC001247', d)])
base,stride=0x18e44,0x378
for i in range(4):
    r=d[base+i*stride:base+(i+1)*stride]
    print(i, r[0x08:0x11].split(b'\0')[0].decode(), r[0x11:0x15].split(b'\0')[0].decode(),
          'A=%d/%d' % (struct.unpack_from('<I',r,0x98)[0], struct.unpack_from('<I',r,0x9c)[0]),
          'B=%d/%d' % (struct.unpack_from('<I',r,0xc0)[0], struct.unpack_from('<I',r,0xc4)[0]))
PY

# 7) BootROM 的 FAT 字串与 8.3 名
python3 - <<'PY'
d=open('artifacts/ram/bootrom_full_128k.bin','rb').read()
for p in [b'FAT12   ',b'FAT16   ',b'FAT32   ',b'SD      .DAT',b'SDRAM   .PAR']:
    i=d.find(p); print(p, hex(i) if i>=0 else 'miss')
PY
```
