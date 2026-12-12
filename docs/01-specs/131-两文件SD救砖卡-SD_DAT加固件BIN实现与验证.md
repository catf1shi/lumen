# 两文件 SD 救砖卡：`/SD.DAT` + 固件 `.BIN` 实现与验证

> **结论（v2 全 `05_program` 救砖升级版）**：已将 [docs/111](../04-firmware-crypto/111-冷启动救砖与整套系统SD启动总报告-外部记录.md) 的「`/SD.DAT` + 裸扇区 `LBA 0x20000` 64 MiB 明文」方案升级为**纯 FAT32 普通文件两项全盘救砖**：
> 1. `/SD.DAT`（129,024 B，文件名由 SoC Mask Boot ROM Mode 2/3 硬件固化，**不可改名**为 `SD_LOADER.BIN`）
> 2. 根目录任意单个官方或验证过的 S5M2 UPD 固件包（`.BIN` / `.UPD`，例如 `S5M2_V37.BIN` 或高版本带桩自制包）
>
> 无需 `dd` 写裸扇区、无需手工切分区、无需提前在电脑端解密明文。在 QEMU 4 核 Loader1 硬件保真模式下，即使**彻底破坏内置 NAND 的全部 46.9 MiB `05_program`（含 512 B 存储表、`rtos.bin`、`u-boot.bin`、`linux.gz`、`linux.dtb`、`rfs1.image`、`rfs2.image`、`slot7` DDR PHY 固件）+ 全部 16 MiB `06_compress_pr` 为 `0xDEADBEEF`**（以及实测复现 `S5M2_V49.BIN` 覆写 `slot7`+破坏 `rfs1`/`rfs2` 的真实砖机镜像），仅凭两文件 FAT32 卡即可在 **~10.9 秒完成 SD 实时解密预加载、~27–30 秒进入完整待机取景器**，且 RTOS NFC 驱动仍直连内置 NAND、机身正常挂载 `[1]` 号 SD 卡（可直接进 `Menu → Firmware Version → Firmware Update` 回刷修复内置 NAND）。

---

## 一、实现架构与内存布局

源码位于 `tools/sd_recovery/`（**不含任何密钥**，构建时由 `--key` 从 [docs/79](../04-firmware-crypto/79-固件解密密钥获取与验证.md) 注入并写入 `.gitignore` 保护的 `work/sd-recovery/SD.DAT`）：

| 组件 | 文件 | 职责 |
|---|---|---|
| 独立 AArch64 载荷（v2） | `tools/sd_recovery/sd_hook.c` | Hook `01_loader1` 的 `nand_read(sector, count, dst, ch)`（`0x08205E08`）：<br>• `ch != 0` 透传原版 NAND；<br>• `ch == 0`（`05_program` 与 `06_compress_pr`）：初始化 SDHCI v3.0（Slot 1 `0x19820000`，失败回退 Slot 2 `0x19824000`）、挂载 FAT32（兼容 MBR/VBR、SDSC/SDHC）、扫描根目录首个 ≥64 MiB 且头部含 `UPD\0` + `MC8223` 的 `.BIN`/`.UPD`、合并 FAT 簇链为 extent 表、解析 UPD 58 分区目录定位 `program` 与 `compress_pr`、按需随机寻址计算 CBC IV 用 5 轮 AES-128 Equivalent Inverse Cipher（1 KiB `Td0` 表 + `ror32`）就地解密并 `dc cvac` 刷 D-cache：<br>  1) 自动接管 512 B 存储表（`sec 0`）、**`slot7` DDR PHY 训练固件（`sec 0xe726`）**、`rtos.bin`（`sec 1`）与 `06_compress_pr`（`sec 0x16604`）；<br>  2) 加载 `06_compress_pr` 后，直接从 SD `.BIN` 预解密 **`u-boot.bin`（`0x400180000`）+ `linux.gz`（`0x400200000`）+ `linux.dtb`（`0x401290000`）+ `rfs1.image`（`0x4012A0000`）+ `rfs2.image`（`0x4016A0000`）** 到 DRAM；<br>  3) 向内存中的 `rtos.bin` 空洞 `0x10F937480` 注入 33 条指令（132 B）的 post-LZ4 挂钩（拦截 `0x10F9580D4`：`LZ4_decompress_safe` 刚把 `06_compress_pr` 解压到可写内存 `0x11CA36000` 后、全缓存刷清前），带首条指令锚点校验（`0xD12043FF`），把 `06_compress_pr` 的 5 个内置 NAND Linux/rfs 装载函数（`0x11D1F2580..0x11D1F2740`）改为 `mov w0, #0; ret`，并把 `0x11D1F27B0` 改为直接携带 `(0x400180000, 0x401290000)` 尾调 `0x11D3C9480` 启动 CPU0，同时**保持 RTOS NFC 驱动 100% 指向内置 NAND** 以便开机后用固件升级修复内置闪存；<br>  4) 若 SD 读取失败自动回退原版内置 NAND。 |
| 编译器/链接器/打包器 | `tools/sd_recovery/build_sddat.py` | 1) 生成 5 轮 AES-128 逆变换轮密钥与 `Td0`/`InvSBox` 表；<br>2) 编译宿主机自测程序，逐字节比对实包 `S5m2_V37.bin` 密文解密结果与 `work/dec_v37_full/` 明文；<br>3) `clang -target aarch64-none-elf -ffreestanding -fno-builtin -mgeneral-regs-only -mstrict-align -Os` 编译为 ELF64；<br>4) 静态链接到 `01_loader1` 零空洞 `0x08216000`（DDR-PHY 固件始于 `0x0821C000`，共 24 KiB 空间）；<br>5) Patch `0x08205E08` 为 `b 0x08216000` 并剥离 2 KiB 容器头输出 129,024 B `/SD.DAT`。 |
| 两文件卡制作器 | `tools/sd_recovery/make_recovery_card.py` | 生成标准 4 GiB SDHC（32 KiB 簇、8 MiB 数据区对齐、完整主备 VBR/FSInfo/sec+2，与松下机身格式化几何一致；稀疏文件仅占 ~179 MiB 磁盘），根目录只放 `SD.DAT` 与目标 `.BIN`，并做 FAT32 链式回读逐字节自检。 |
| QEMU 硬件保真验证 | `tools/sd_recovery/test_sd_recovery.py` | 1) 全清零破坏测试（将**全部 46.9 MiB `05_program` + 16 MiB `06_compress_pr`** 全写 `0xDEADBEEF`）：正例（官方 V3.7）、负对照（原版 `01_loader1`）、扩展正例（自制 CineLike A2 v2）；<br>2) 可选真实砖包复现测试（`--only brick --brick-fw <BIN> --key <KEY>`）：将砖包的 `05_program` 注入 NAND，先证原版 `01_loader1` 无法开机，再证 v2 `/SD.DAT` 直接救活到取景器。 |

### 空间占用与关键坑点

- **空间占用（v2）**：链接基址 `0x08216000`
  - 代码 + 只读数据 + AES-5 查找表（`g_aes_rk` 96 B + `g_td0` 1024 B + `g_inv_sbox` 256 B）：**7,040 B**（`0x08216000..0x08217B80`）
  - 含 `.bss`（extent 表 + 扇区/FAT 缓存 + 512 B 存储表缓存）：**14,832 B**（`0x08216000..0x082199F0`），距 `0x0821C000` DDR-PHY 还有 **9.5 KiB 余量**。
  - 最终 `/SD.DAT` 严格 **129,024 B**（126 KiB ≤ Mask Boot ROM 128 KiB 上限）。
- **已排雷的工程坑**：
  1. **EL3 无 MMU 严格对齐**：`01_loader1` 早期运行在 Device 内存语义下，任何非对齐 `ldr w`（如解析 MBR `+454` 字节偏移的分区起始 LBA）会触发 Alignment Fault (`ESR_EL3=0x96000021`)。编译必须加 **`-mstrict-align`**。
  2. **防止编译器常量折叠**：`g_aes_rk` / `g_td0` / `g_inv_sbox` 声明为 `extern const`，由链接器解析到独立只读段，杜绝 `-Os` 将占位常量折叠进指令。
  3. **真机 SD 卡供电、时钟分频、外设门控与复原（2026-12-09 v4/v5 修复）**：
     - `01_loader1` 在进入 `nand_read`（`0x08205E08`）前，会通过 `p_clk`（`0x0820CFF0`）关闭 `0x0D1520A0` 的 SD1/SD2 时钟，并通过 `p_pin`（`0x0820D410`）写 `0x0D1501AC = 0x8000`、覆写 `0x0D151130..1430`，且将 SD 卡槽 1 3.3V VDD1（`0x0D151034` bit 2 = 1）与卡槽 2 VDD1（`0x0D151030` bit 5 = 1）置为关闭状态；此外真实 Mask Boot ROM（`0x0000E320`）跳转到 `/SD.DAT` 前也会调用 `0x14B64(0xFF)` 还原硬件。
     - 反汇编 V3.7 RTOS `sdm_sdif_v11.c` / `sdm_sdif_2_v11.c` / `ios_memory_card_port.c` 确认 S5M2 SD 卡 3.3V 负载开关（主动低电平）GPIO 为：
       - **Slot 1（`0x19820000`）**：VDD1 3.3V = `0x0D151034` bit 2（`0`=开，`1`=关），VDD2 = `0x0D151060` bit 13（`0`），VOL 3.3V = `0x0D151060` bit 8（`0`）& `0x0D151030` bit 7（`0`）；
       - **Slot 2（`0x19824000`）**：VDD1 3.3V = `0x0D151030` bit 5（`0`=开，`1`=关），VDD2 = `0x0D151060` bit 5（`0`），VOL 3.3V = `0x0D151060` bit 4（`0`）& `0x0D151020` bit 8（`0`）；
     - `sd_log_test.c` 与 `sd_hook.c` 现已在 `sdhci_init_slot(base, slot_idx)` 入口执行：打开 `CLK_20C0 = 0x2000` + 使能对应卡槽 VDD1/VOL 3.3V 负载开关并 `delay_ms_hw(50)` 稳定 50 ms + 完整 Mask Boot ROM `0x1529c`/`0x152d0`/`0x21e4`/`0x2070` 时钟/Pinmux/Socionext wrapper 初始化（`0x0D1520A0`/`0x0D152000`/`0x0D1501AC`/`0x0D151430`/`1330`/`1130` 与 `+0x200`/`+0x1E0`/`+0x1E4`/`+0x124`/`+0x3C`）；并在 `sdhci_hw_restore()` 修复了仅写 `g_save_2000 | 0x00008080U`（绝不触及 bit 31/27/24 NAND/eMMC 位），所有 `REG_SWRST & 0x06` 等待循环均加有限超时上限。
  4. **post-LZ4 挂钩的真机 MMU 安全性**：挂钩点 `0x10F9580D4` 紧跟在 `LZ4_decompress_safe`（`0x10F9580B4`）把 36 MiB `06_compress_pr` 写入 `0x11CA36000` 之后、且紧邻全 D-cache 清理（`0x10F9370A4`）与 I-cache 失效（`0x10F937334`）之前，因此在真机上该区域 100% 可写且天然保证多核指令缓存一致性。
  5. **松下机身卡挂载校验**：若用测试镜像，必须具备 4 GiB SDHC + 主备 VBR/FSInfo/`sec+2`（末尾 `0x55AA`），否则 RTOS 启动后会报 `"Insert memory card again."`；实体卡需为 **MBR 分区表 + FAT32**（不要 GPT/exFAT，Windows 可用 DiskGenius 或 `diskpart clean` + `convert mbr` 格式化，或直接用相机格式化）。

---

## 二、构建与复现命令

```bash
# 1) 生成 /SD.DAT（<KEY_HEX> 从 docs/79 取，切勿写入脚本或提交）
python3 tools/sd_recovery/build_sddat.py \
  --key <KEY_HEX> \
  --out work/sd-recovery/SD.DAT

# 2) 生成两文件 FAT32 救砖卡镜像（官方 V3.7 与自制 A2 v2）
python3 tools/sd_recovery/make_recovery_card.py \
  --sddat work/sd-recovery/SD.DAT \
  --fw firmware/S5m2_V37.bin \
  --fw-name S5M2_V37.BIN \
  --out work/sd-recovery/card-v37.raw

python3 tools/sd_recovery/make_recovery_card.py \
  --sddat work/sd-recovery/SD.DAT \
  --fw work/photostyle/v2/pkg-a2v2.bin \
  --fw-name S5M2_V38.BIN \
  --out work/sd-recovery/card-a2v2.raw

# 3) 运行 QEMU 4 核 Loader1 全清零三组验证（正例 + 负对照 + 自制包）
python3 tools/sd_recovery/test_sd_recovery.py --only all

# 4) 可选：对任意导致变砖的 .BIN 做复现 + 救活对照
python3 tools/sd_recovery/test_sd_recovery.py \
  --only brick --brick-fw /path/to/BRICK.BIN --key <KEY_HEX>
```

> **安全提示**：生成的 `work/sd-recovery/SD.DAT` 内嵌展开后的 5 轮 AES 轮密钥，**仅限个人本地使用，严禁公开发布或提交进 Git**（`work/` 已被 `.gitignore` 忽略）。

---

## 三、QEMU 4 核硬件保真验证结果（v2，2026-12-08 实测）

### 3.1 全分区清零测试（46.9 MiB `05_program` + 16 MiB `06_compress_pr` 全部覆盖 `0xDEADBEEF`）

破坏条件：基于 `s5m2-emulator/work/stock-fidelity/v37-loader1.raw`，将内部 NAND 的**全部 46.9 MiB `05_program`（含 512 B 存储表、`rtos.bin`、`u-boot.bin`、`linux.gz`、`linux.dtb`、`rfs1`、`rfs2`、`slot7`）+ 全部 16 MiB `06_compress_pr`** 全部覆写为 `0xDEADBEEF`。

| 用例 | 加载物 + 卡内容 | Loader1 解密耗时 & SD 读块 | DRAM 明文核验 & post-LZ4 挂钩 | 引导结果 |
|---|---|---|---|---|
| **正例 1：官方 V3.7** (`pos-v37-totalwipe`) | v2 `/SD.DAT` + 卡上仅 `/SD.DAT` & `/S5M2_V37.BIN` | **10.85 s**（1,530 条 SD 命令，89,329 扇区 ≈ 45.7 MiB） | • `rtos.bin`（还原 132 B 挂钩后）`af6889c4...378601` ✅、`compress_pr` `674d5c8f...2a2c622` ✅<br>• `u-boot.bin` / `linux.gz` / `linux.dtb` / `rfs1` / `rfs2` 全部 5 项逐字节一致 ✅<br>• 6 个 NAND 装载函数挂钩验证通过、`0x0840fff0 == 0xbeefcafe` ✅ | `+12.5 s` U-Boot → `+26.2 s` Linux → **29.7 s 进入完整取景器**，`[1] 4m29s` 卡槽 1 正常挂载（`work/sd-recovery/pos-v37-totalwipe-ui.png`） |
| **负对照** (`neg-stock-totalwipe`) | 原版 `01_loader1` + 同一全清零 NAND + 同一卡 | — | `0x40f926000` 全零 | 卡死 `PC=0x082021a4`（DDR PHY 训练失败 `b .`），**无 U-Boot、无 Linux** ✅ |
| **正例 2：自制 A2 v2** (`pos-a2v2-totalwipe`) | v2 `/SD.DAT` + 卡上仅 `/SD.DAT` & `/S5M2_V38.BIN` (`pkg-a2v2.bin`) | **10.75 s**（1,532 条 SD 命令，89,412 扇区） | • `rtos.bin`（还原挂钩后）`2bfc7194...a24ba07` ✅、`compress_pr` `5a3ae923...4ea6a3` ✅<br>• 6 个 NAND 装载函数挂钩验证通过、`0x0840fff0 == 0xbeefcafe` ✅ | `+12.3 s` U-Boot → `+12.8 s` Linux → **26.3 s 进入完整取景器**，`[1] 4m29s` 正常挂载（`work/sd-recovery/pos-a2v2-totalwipe-ui.png`） |

### 3.2 真实砖机复现与救活测试（`S5M2_V49.BIN`：`rfs2` 越界覆写 `slot7` DDR PHY + 损坏 `rfs1`/`rfs2`）

| 用例 | 现象与根因 | 引导结果 |
|---|---|---|
| **砖机复现负对照** (`neg-brick-stock`) | 将 `S5M2_V49.BIN` 的 `05_program`（46,923,776 B）注入 NAND 后用原版 `01_loader1` 启动：`01_loader1` 在 `0x0820219c`（`bl 0x08201c48`）加载已被 `rfs2` 覆写的 `slot7 @ 0x1CE4C00`（DDR PHY 固件）失败，永久死锁在 **`PC=0x082021a4`（`b .`）**——DDR 未起，原厂 `MC8223.upd` 救砖也无法进入。 | 黑屏死机（`uboot=False`, `kernel=False`, `cam_svc=0`）✅ |
| **砖机救活正例** (`pos-brick-rescued`) | 同一份 `S5M2_V49.BIN` 砖机 NAND + v2 `/SD.DAT` + `/S5M2_V37.BIN`：10.98 s 完成全量 SD 解密预加载（89,329 扇区），绕过内置损坏的 `slot7`/`rfs1`/`rfs2`。 | `+12.6 s` U-Boot → `+13.1 s` Linux → **27.2 s 进入完整取景器**，`[1] 4m29s` 卡槽 1 正常挂载（`work/sd-recovery/pos-brick-rescued-ui.png`）✅ |

---

## 四、真机使用与覆盖边界

### 实体救砖卡制作步骤
1. 取一张 **4 GB – 32 GB SDHC 卡**，确认分区表为 **MBR**、分区格式为 **FAT32**（标识 `0B`/`0C`，不要用 GPT 或 exFAT；Mask Boot ROM 仅支持 MBR + FAT12/16/32）。
2. 根目录**只拷入两个文件**，并做逐字节/CRC32 校验：
   - `/SD.DAT`（来自 `work/sd-recovery/SD.DAT`，严格 **129,024 B**）
   - 根目录放**唯一一个**干净的 S5M2 `.BIN` 固件包：
     - 仅验证能否开机：官方 `S5M2_V37.BIN` 即可；
     - **开机后要直接用机身 `菜单 → 版本显示 → 固件升级` 回刷修复内置 NAND**：注意该 `.BIN` 的版本号必须 **大于当前机身记录的版本**（例如刷过 `ver=0x0410` 的包后，需要放版本号 ≥ `0x0420` 的干净带 `loader1-optA` + `eep_fix policy=1` 包），否则开机没问题但进菜单升级会被版本检查拒绝。
3. **真机救砖流程**：插卡进 **Slot 1** → 按住 **`回放 + LVF`**（`loader1-optA` v3 默认；v2 旧桩为 `回放 + 半按快门`）打开电源开关（看到卡槽灯闪烁或按住 ~3–5 秒即可松手）→ **等待约 30–90 秒**（v2 需通过 PIO 读取解密 ~45.7 MiB 全套镜像，黑屏等待时间比 v1 更长，请耐心等不要断电）→ 进系统后打开 **菜单 → 版本显示 → 固件升级**，用**同一张卡上的 `.BIN`** 回刷修复内置 NAND。

### 最小链路自测版 `/SD.DAT`（写一行 `/SDTEST.LOG`）

若只想验证 `loader1-optA` 已成功唤起 Boot ROM Mode 2/3 并执行 `/SD.DAT`（无需 AES 密钥）：

```bash
python3 tools/sd_recovery/build_sddat_logtest.py --out work/sd-recovery/SD_LOGTEST.DAT
# 将 SD_LOGTEST.DAT 拷到 MBR+FAT32 卡根目录并重命名为 SD.DAT（129,024 B，v7/v6+ 真卡 ACMD41 1s 退避与双槽 VDD1 关闭 + 16位时钟掩码修复后 sha256 88d12e458674824f6655c608baaf7773680364b61054811a163b897b842bfa80）
# 按住 回放 + LVF 开机后，会在根目录写入/覆写一行 /SDTEST.LOG 并继续从内置 NAND 正常进取景器
python3 tools/sd_recovery/test_sd_logtest.py --only all
# 在将 0x00000000..0x0003FFFF Boot ROM 全部投毒为 udf #0 下全量通过：
# 10 项按键与 SMP Core-1 矩阵（10/10）、optA v7 4 核冷启动进取景器、
# v7 端到端加载 SD_LOGTEST.DAT 首/次开机写入与幂等审计、及 v7 无卡 Fail-Safe 4 核进取景器
```

### 覆盖边界说明
- **覆盖（第二层 + 准第三层全盘救砖）**：只要机身保留 `loader1-optA` 桩，无论内置 NAND 的 `05_program`（512 B 存储表、`rtos.bin`、`u-boot.bin`、`linux.gz`、`linux.dtb`、`rfs1`、`rfs2`、`slot7` DDR PHY 固件）还是 `06_compress_pr` 损坏到什么程度（甚至全部擦空），两文件 FAT32 卡均可直接冷启动进完整取景器与菜单，并通过机身菜单回刷永久修复内置 NAND。
- **唯一不覆盖**：机身未装 `loader1-optA`（或刷了不带桩的包导致掉桩）→ 无法触发冷启动键进 Mode 2（见 [docs/110](../04-firmware-crypto/110-真机免拆机跳签与方案A防砖手册-外部记录.md)）。
