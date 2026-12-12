# 137 · S5M2 插件化架构设计：借鉴 Luminol 三层解耦与 MP4 Lite 4K60 示例

> **日期**：2026-12-08  
> **状态**：设计方案（待 P0 核验与分阶段落地）  
> **目标机型**：Panasonic LUMIX DC-S5M2 V3.7（`MC8223` / `0x0374`）  
> **上游参考**：[LumiMod/Luminol](https://github.com/LumiMod/Luminol)（DC-S5 / `MC801` V2.90 模块化插件固件架构）  
> **关联文档**：
> - [docs/134](134-RTOS微加载器-SD卡LMOD热加载方案设计.md)（SD 卡 `.LMOD` 热加载方案 A）
> - [docs/135](135-RTOS微加载器-sd_loader落地与QEMU验证.md)（`sd_loader` 落地与 QEMU 四道验证门闭环）
> - [docs/136](136-RTOS微加载器交接-2026-12-08.md)（现状、地址表与真机前红线）
> - [docs/133](../01-specs/133-固件可用空间账本与rfs2安全扩容规范.md)（146×4 KiB `.text` 代码洞与 `rfs2` 空间账本）
> - [docs/121](../03-features/121-新增录制规格入口-五层表与包层.md) / [docs/122](../03-features/122-取景器状态行根因-OSD双表.md) / [docs/123](../03-features/123-回放信息页缺项与修复.md)（MP4 Lite 4K60 改造层与显示修复）
> - [docs/132](../01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)（加固版 `loader1-optA`、双基线跳签与 USB CDC-ACM 调试补丁）

---

## 0. 一句话目标

在已经完成 QEMU 全验证门闭环的 `mods/sd_loader`（Stage-1）基础上，引入 `Luminol` 的**三层解耦 + 链式动态 Hook + SD 卡 A/B 双槽 KV + 崩溃熔断**架构：让底座只需一次性刷入 NAND，后续所有功能开发、菜单扩展与设置持久化全部下沉到 SD 卡热加载插件，**拔掉 SD 卡即 100% 退回纯净原厂固件**。

---

## 1. 外部参考剖析：`LumiMod/Luminol` 的三层解耦与六道防线

`LumiMod/Luminol`（面向 DC-S5 / `MC801` V2.90，4 核 ARMv7-A Cortex-A7）之所以能够安全地持续新增与叠加功能，核心在于把“高风险的 NAND 刷写”与“高频迭代的业务功能”彻底拆开：

### 1.1 三层解耦结构

| 层级 | 载体 | 核心内容与内存约束 | 迭代方式 |
|---|---|---|---|
| **L1：防变砖底座** | 机身 NAND（47/48 分区与官方 0 字节差异，仅改 `03_program`） | `0x070F8000` 植入 Safe-Updater v2.1 机内硬门禁（`5,224 B`）；`0x070FA000` 植入 Stage-1 极简引导器（`984 B`，零业务 Hook，仅透传监听首次按键并加载 SD 卡 Core） | **只刷一次**，永不因业务更新重刷 NAND |
| **L2：Core 运行时** | SD 卡 `A:\S5_DK.BIN`（装入 `0x07100000` 的 `256 KiB` 槽） | 暴露统一 `S5CoreApi`：尾插链式 Hook 引擎（128 站点 / 256 节点）、显式 `LIST.TXT` 插件加载器、OpenVG + 原生 FDL 矢量字库控制面板、A/B 双槽 KV 存储、`16 MiB` 官方 DRAM 托管堆、USB-C PTP DevLink 热加载、跨核网络/蓝牙桥接 | 拷卡或 USB-C 热推送升级 |
| **L3：独立热插拔插件** | SD 卡 `A:\MODS\*.s5p` + `LIST.TXT`（装入 3 段合计 `1,012 KiB` Best-Fit 可合并 RWX 竞技场） | `"S5P1"` 零基址可重定位二进制，零外部符号依赖，全部通过 `api->*` 调用系统服务；现有 `lut17`、`v_patch`、`wfm`、`sfx`、`menu_bg`、`flash`、`cinhud`、`dualiso`、`lumixlab` 等全部以插件交付 | 改 `LIST.TXT` 行序调优先级，加 `#` 注释即停用，拔卡即回原厂 |

### 1.2 六道安全防线

1. **PC 端 + 机内双层防变砖硬门禁（Safe-Updater v2.1）**：PC 端锁死容器校准标志、`23` 个不可解锁硬锁分区（含 `usbcharge` 充电 MCU、`loader1~3`、`storage`、`postboot2/4`、`eep_*` 校准与持久化库）及 `48` 个核心保护区（`1,965,678 B`）；机内门禁在常规菜单/服务模式刷机时做二次拦截，同时自动直通放行通道 4 应急盲刷（`MC801.upd`）。
2. **2 次崩溃自动熔断 + 暖关机无损还原**：`S5BootGuard`（`0x07202000`）记录连续启动失败次数，满 2 次自动置 `safe_mode = 1` 退回原厂；钩住 `dram_sleep`（`0x0644F9BE`）在 LPDDR4 自刷新关机前纯内存撤销所有动态 Hook 并清零 `env->loaded`（零 SD I/O），保证拔卡或改 `LIST.TXT` 后正常开关机即可干净重载。
3. **链式动态 Hook + 49 区间防火墙 + 失败自动回滚**：多插件 Hook 同一地址时按 `LIST.TXT` 顺序串成尾插链表（`Mod A -> Mod B -> 原厂`），任意节点可 O(1) 卸载；引擎强制拦截 49 个运行时红线区（返 `-2`）和含 PC 相对指令/分支/`IT` 块的不安全函数序言（返 `-5`）；插件 `init()` 返回非 0 时自动回收它已注册的 Hook、UI 与堆内存。
4. **统一声明式控制面板，不踩原厂菜单表**：仅接管「设置 → 其他 → 在线使用手册」入口，所有插件的开关/参数均通过 `ui_add_l1_tab()` / `ui_register_item()` 注册到统一菜单；确需改原厂视频表时（`v_patch`），只做锚点护栏下的原地写入与链式 Hook，绝不重指原厂表基址。
5. **单一真源（SSOT）+ 5 重编译期静态审计**：`registry/s5_v29.json` 由 `sdkgen.py` 生成头文件并检查内存区间零重叠；构建器硬性拦截默认 FPU/NEON 指令、ARM `BLX`、单函数栈 `> 1,024 B` / VLA、未定义外部重定位符号及非 FAT32 8.3 命名。
6. **L0–L3 四层验证金字塔**：L0 静态体检 → L1 Host + ASan/UBSan 单测 → L2 快速 Cortex-A7 HLE QEMU（16 套件）→ L3 全启动链硬件级 QEMU（`pvc03v` 4 核 + 活体 DRAM 锚点 + 意外 NAND 写盘 = 0）。

### 1.3 迁移边界声明

如 [docs/96](../07-references/96-交接文档.md#L297) 所记录，DC-S5（32 位 ARMv7）与 DC-S5M2（64 位 AArch64）的指令集、内存布局、分区结构及外设地址完全不同，**所有二进制代码、地址与寄存器偏移均不可照搬**；本方案仅吸收其**三层架构范式、双槽 KV 机制与纵深安全纪律**。

---

## 2. S5M2 三层插件化演进架构（L1 / L2 / L3）

将本仓库已完成 QEMU 闭环的 `mods/sd_loader`（当前为 Stage-1 雏形，支持从卡槽 1 读取单文件 `/LUMIX/AUTO.LMD`）升级为完整的三层结构：

```mermaid
flowchart TD
    L1["L1 NAND 底座 (只刷一次): loader1-optA + 极简 sd_loader"] --> G1{"安全熔断检查: Playback 键按下 或 BootGuard 连续失败 >= 2?"}
    G1 -->|"是"| STOCK["返回原厂流程 (0 补丁进取景器)"]
    G1 -->|"否"| L2["加载 L2 Core 运行时: LUMIX/S5M2DK.LMD -> 档2 连续槽 0x1_02A0_0000"]
    L2 -->|"无卡 / 校验失败"| STOCK
    L2 -->|"校验通过"| KV["初始化 A/B KV: 校验 LUMIX/UD_A.BIN 与 UD_B.BIN"]
    KV --> L3["按 LUMIX/MODS/LIST.TXT 顺序加载 L3 插件 (.LMD)"]
    L3 --> PRUNE["策略 A 双槽擦除已停用插件 KV + 恢复 UI/模式状态"]
    PRUNE --> RUN["通过 S5M2CoreApi 链式 Hook / 原地改表生效"]
```

### 2.1 各层职责与文件布局

1. **L1：NAND 极简底座（仅刷一次）**
   - 引导保护：`loader1-optA`（87 指令加固版，见 [docs/132](../01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）+ `boot_guard.py` / `nand_boot_guard.py` 闸门。
   - 常驻加载器：保留当前已验证无死锁的挂钩落点 `06+0x41E2A4`（`bl DFS_Mount` 之后，见 [docs/135](135-RTOS微加载器-sd_loader落地与QEMU验证.md)）与 `06+0x174040`（`4 KiB` 勘误洞）；在现有 `Playback` 物理安全键熔断之外，新增 `BootGuard` 连续失败计数器（`consecutive_fail >= 2` 自动进 `safe_mode`）。
   - 加载目标固定为 ASCII 8.3 大写路径 `A:\LUMIX\S5M2DK.LMD`（兼容回退保留现阶段单文件 `AUTO.LMD`），**L1 本身永不固化具体功能代码**。

2. **L2：SD 卡 Core 运行时（`LUMIX/S5M2DK.LMD`）**
   - **落点优先采用档 2 连续槽**（[docs/134 §3](134-RTOS微加载器-SD卡LMOD热加载方案设计.md)）：`VA 0x1_02A0_0000` 起划出 `4 MiB`（位于 `slram1`/`rfs2` 末尾与 Linux `0x4_0370_0000` 之间的空隙，需在 P0 核验 EL1 页表属性），彻底摆脱 `4 KiB` 碎片洞容量限制。
   - 向上暴露 `S5M2CoreApi`，内置：
     - **AArch64 链式动态 Hook 引擎**（含序言安全审计 + 红线防火墙 + 多核缓存同步 + 归属追踪与失败回滚）；
     - **写一次不可变持久区**（在热卸载/重载插件时保持数据有效，防止 RTOS 异步任务持悬空指针）；
     - **Best-Fit 可合并插件竞技场** + 显式 `LIST.TXT` 加载器；
     - **SD 卡 A/B 双槽 KV 存储服务**。

3. **L3：独立功能插件（`LUMIX/MODS/*.LMD` + `LIST.TXT`）**
   - 遵循 S5M2 DFS 的 **严格 ASCII 8.3 大写约束**（路径形如 `\LUMIX\MODS\LITE60.LMD`、`\LUMIX\MODS\LIST.TXT`，避免 `0xA402` 语法拒收）。
   - 严格按 `LIST.TXT` 逐行顺序加载、初始化与挂载 Hook（**行序 = 初始化序 = Hook 链序**）；不扫描目录中未登记的 `.LMD` 文件。

### 2.2 加载时机选择、两段式激活与大容量 exFAT 兼容性

1. **为什么主触发点固定在 `DFS_Mount` 返回之后（`06+0x41E2A4`）**
   - **不能放进 `loader1` / Bootloader 极早期**：此时 `06_compress_pr` / `07_postboot1` / `27_osddata` 尚未全部就绪，且 SoC Mask Boot ROM 与 `loader1` 救砖钩子（[docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)）**只支持 FAT12/16/32、没有 exFAT 驱动**，裸操 SDHCI 还会与后续 RTOS 驱动抢控制器。
   - **不能放进 `DFS_*` 函数内部**：如 [docs/135 §1.2](135-RTOS微加载器-sd_loader落地与QEMU验证.md#L36-L46) 实测，把钩子挂在 `DFS_GetMountHandle` 入口并再调 DFS 会因持有 DFS 锁引发**互等死锁**。
   - **放在 `06+0x41E2A4`（`bl 0x11CF346A0` 之后）的优势**：DFS 锁已释放、全部目标分区已解压进 DRAM、自带 `w0` 挂载状态与 `w20` 盘号；开机插卡自动无感触发（无需先按物理键唤醒），且运行时拔插卡可再次触发加载。

2. **两段式加载与延迟激活**
   - **阶段 A（`DFS_Mount` 返回后，`06+0x41E2A4`）**：`sd_loader` 核验 `Playback` 安全键与 `BootGuard` 连续失败计数 → 装入 L2 Core 与 `LIST.TXT` 插件 → 安装不依赖 UI 的底层表补丁与动态 Hook → 置 `done = 1` 防止拔插卡重复初始化。
   - **阶段 B（UI / 按键 / 帧回调首次就绪后）**：需要 OpenVG/UI 上下文、或按 A/B KV 自动切回扩展录制档位（如 `0x01F9`）的动作，由 L2 Core 延迟到 UI 任务就绪后触发一次。
   - **暖关机清零**：拨电源开关进入休眠前，由关机钩子卸载全部 Hook 并把 `done` 清零，确保下次开机重新挂载 SD 卡时自动热重载最新插件。

3. **128 GB+ SDXC exFAT 兼容性与卡格式分工（[docs/135 §2.3](135-RTOS微加载器-sd_loader落地与QEMU验证.md#L110-L123)）**
   - **救砖卡 vs 插件卡分工**：`loader1` 阶段救砖卡（`/SD.DAT` + `.BIN`）必须用 **4–32 GB FAT32**；而 `DFS_Mount` 之后 RTOS 已具备原厂完整的 `EXFAT / FAT12 / FAT16 / FAT32` 驱动（`06+0x1D350C8..0x1D35118`），QEMU 已完成 64 GiB SDXC exFAT 读写闭环（128 GB 真机实体卡待 P3 复核）。日常使用 **128 GB / 256 GB / 512 GB 主力拍摄 exFAT 卡即可直接热加载，无需强转 FAT32**。
   - **两条实操约束**：
     1. 大容量 SDXC 卡建议直接用**相机机身格式化**：反汇编证实原厂 exFAT Up-case Table 校验（`06+0x6c98fc`）采用 16 位偏移追踪，未压缩的 `>= 64 KiB` 全表会导致死循环，而机身格式化生成的是 260 B 标准压缩表，100% 兼容；
     2. 虽然 exFAT 后端实测可识别 4 字符扩展名 `.LMOD`，但所有文件名仍统一遵守 **ASCII 8.3 大写**（`AUTO.LMD`、`S5M2DK.LMD`、`LIST.TXT`、`UD_A.BIN`、`UD_B.BIN`），以同时兼容 FAT32 与 exFAT。

---

## 3. 运行期安全机制设计（S5M2 AArch64 专项）

| 安全维度 | 具体机制 | 作用 |
|---|---|---|
| **防变砖闸门** | 打包期 `tools/boot_guard.py` + 刷后 `tools/nand_boot_guard.py` + `loader1-optA` + 两文件 SD 救砖卡（[docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)） | 守死开机引导链与线下救砖能力 |
| **运行时写保护黑名单** | Core 的 `patch_u32` / `patch_bytes` / `hook_*` 内置红线表：硬拒 `eep` 持久化副本 `0x1_0F81_0000..0x1_0F91_63FF`、`0x4_0000_0000+` 非缓存别名、外设 MMIO、`loader` 自身、以及 `0x1_C27E_0000` 视频环 | 杜绝插件误改持久化校准/设置区或破坏录像缓冲 |
| **双重熔断与热关机还原** | ① 开机按住 `Playback` 物理安全键跳过；<br/>② `BootGuard` 连续启动失败 `>= 2` 次自动熔断；<br/>③ 钩住 S5M2 暖关机/休眠入口，关机前纯内存撤销全部 Hook、恢复原厂字节并清 `loaded` 标记（**零 SD 卡写操作**） | 坏插件不死机；删插件/拔卡后重启即纯净原厂 |
| **AArch64 链式 Hook 与序言检查** | 尾插双向链表管理同一挂钩点的多个插件；`hook_inline` 自动解码前导指令，拒绝含 `ADR` / `ADRP` / `B` / `BL` / `B.cond` / `CBZ` / `CBNZ` / `TBZ` / `TBNZ` / `LDR(literal)` 的 PC 相对序言，强制改用 `hook_bl` | 避免指令重定位错误导致飞指针，支持多插件无冲突叠加 |
| **AArch64 多核缓存同步** | 改数据表执行 `dc cvau` → `dsb ish`；写指令或装卸 Hook 后强制执行 `dc cvau` → `dsb ish` → `ic ialluis` → `dsb ish` → `isb` | 确保 RTOS Core 0/1/2 三核指令与数据视图一致 |
| **失败原子回滚** | Core 追踪每个 Hook / 内存写入的插件槽位；任意插件 `init()` 返回非 0 时，自动逆序摘除该插件已装 Hook 并恢复修改前备份的原厂字节，跳过该插件继续加载后续插件 | 单插件故障不拖垮整套系统 |
| **SSOT + 构建期审计** | 建立 `registry/s5m2_v37.json` 单一真源；构建脚本强制检查 8.3 路径合规、零未定义外部符号、内存槽不重叠、静态缓冲区阈值 | 将越界、命名不合规与冲突消灭在编译期 |

---

## 4. 设置持久化不丢失：SD 卡 A/B 乒乓双槽 KV 存储

借鉴 Luminol 的 `s5_kv` 设计并适配 S5M2 DFS 的 8.3 限制，所有插件配置与扩展状态**绝不写入机身 EEPROM / NAND**，统一落在 SD 卡根目录：

- **文件路径**：`A:\LUMIX\UD_A.BIN` 与 `A:\LUMIX\UD_B.BIN`（卡槽 1 优先；若扩展双卡槽支持，可回退 `B:\LUMIX\UD_A.BIN` / `UD_B.BIN`）。
- **线格式约束**：带文件魔数（如 `"S5KV"`）、格式版本号、单调递增的 **`generation`（代数）**、小端序 TLV 记录体以及覆盖整份文件的 **IEEE CRC32**。

### 4.1 乒乓写入与断电恢复流程

1. **写入永远只写非活动槽**：
   - 若当前生效槽为 `A`（`generation = N`），`kv_flush()` 将内存配置序列化为完整二进制块，把 `generation` 置为 `N + 1` 并重算全量 CRC32，仅写入 **`UD_B.BIN`**。
   - 仅当写盘完整返回成功后，内存才将 `active_slot` 切换为 `B`、`generation` 更新为 `N + 1`。
   - **断电安全性**：如果在写 `UD_B.BIN` 中途突然拔电池或断电，`UD_B.BIN` 损坏或残缺，但 **`UD_A.BIN`（`generation = N`）完整无损**。
2. **开机双槽严格校验**：
   - Core 初始化时依次读出 `UD_A.BIN` 与 `UD_B.BIN`，不仅校验魔数、版本与 CRC32，还执行**逐记录结构边界走查**（校验长度、类型、不越界总容量）。
   - 两槽都合法 → 取 **`generation` 更大** 的一槽；
   - 只有一槽合法 → 自动回退到合法槽；
   - 两槽均缺失或损坏 → 干净回落默认值。
3. **落盘时机（不在关机断电瞬间写卡）**：
   - 关闭控制菜单时检测到 `dirty` 标志立即同步 `kv_flush()`；
   - 用户点击“立即保存”或插件在关键参数切换后主动调用 `api->kv_flush()`；
   - 在软件发起冷重启前强制先落盘；
   - 物理关机钩子内**禁止做 SD 卡写操作**，防止掉电瞬间写坏卡文件系统。
4. **命名空间隔离与停用清理（策略 A）**：
   - 每个插件通过 `api->kv_open_self()` 只能访问以自身规范名隔离的命名空间，使用固定静态 `.bss` 池（零 `malloc`）+ 自旋锁保护多核并发。
   - 开机核对 `LIST.TXT` 时，若发现某个旧插件已被移除或注释，Core 从内存清除其命名空间并连续执行两次乒乓落盘（先写 `gen + 1` 到非活动槽，成功后再写 `gen + 2` 到另一槽），实现**双槽原子擦除**，既彻底清掉废弃数据又不失断电保护。

---

## 5. 开机模式保持问题：时序根因与解法

针对**「新增菜单项（如 `MP4 Lite 4K 60p`）后把相机调到该模式，重新开机能否保持」**，三种实现路线表现完全不同：

| 路线 | 重新开机能否保持？ | 原因与机制 |
|---|---|---|
| **静态刷固件（`mods/mp4lite_4k60`）** | **原生直接保持** | 候选键 `0x01F9`、成员表、RecMode/RCP 与显示表均在 NAND 中，RTOS 开机极早期校验持久化设置时天然承认 `0x01F9` 合法。 |
| **USB 串口 `devmem3` 临时改内存** | **不能保持** | 断电重启后 DRAM 重载原厂镜像，开机原厂校验直接把扩展模式回退到默认档。 |
| **SD 卡热加载插件（本架构）** | **需配合 KV 记忆 + 加载后自动回切** | 存在**开机时序差**：RTOS 读取 `menu_save`/EEPROM 并校验模式合法性发生在冷启动极早期；而 `sd_loader` 要等到卡槽 1 挂载完成（QEMU 实测约 `+34.6 s`，见 [docs/136](136-RTOS微加载器交接-2026-12-08.md)）才加载插件。此时原厂早期自检已把非原厂白名单的键回退成默认档（如 `3.8K 30p`）。 |

### SD 卡插件架构下的标准解法（KV 记忆 + 自动回切）

1. **状态记忆**：插件挂接质量切换回调（或轮询当前质量键），当用户切换到扩展档位 `0x01F9` 时，将 `saved_qid = 0x01F9` 写入本插件的 A/B KV 并落盘（当用户主动切回原厂档位如 `0x01F8` 时同步更新 KV 清除记忆）。
2. **开机自动回切**：下次开机等 L2 Core 与 L3 插件把菜单表、59.94Hz 成员表和全部动态 Hook 装稳之后，插件读取 KV；若 `saved_qid == 0x01F9`，调用 RTOS 内部的质量切换/OSD 刷新接口把当前档位自动恢复为 `0x01F9`。
3. **拔卡安全性**：若用户拔掉 SD 卡或按住 `Playback` 键开机，原厂开机自检把 `menu_save` 安全回退到默认档，不会因残留未知档位而报错卡死。

---

## 6. 端到端改造示例：将 `MP4 Lite 4K 60p` 插件化（`MODS\LITE60.LMD`）

以早期静态 L1 方案 `mods/mp4lite_4k60`（`S9` 规格 `3840x2160 / 59.94p / 10bit / 50Mbps / APS-C`；现行 L3 实现见 [lite60_plugin.c](../../mods/plugins/mp4lite_4k60/lite60_plugin.c)）为例，从静态 4 分区补丁迁入本插件化架构的改造清单如下：

### 6.1 四层运行时改造对照表

| 改造层 | 涉及原厂分区与基址 | 插件运行期改法 | 关键安全约束 |
|---|---|---|---|
| **1. 菜单入口与数值行** | `05_program`（`rtos.bin`，基址 `VA 0x10F926000`） | **原地复用旧 25p 槽 `0x01F9`**（保留原厂 `01F8` 3.8K30p 不动）：<br/>• 59.94Hz 子表（`+0xDAEC8`）：`81F8 → 01F9`（2 B）<br/>• `01F9` 数值行（`+0x12CF38`）：`area=5 (APS-C)`、`fps=7 (59.94p)`（8 B） | **严禁扩表或改表基址指针**：避免破坏原厂硬编码偏移；写前必须校验 `01F8`/`01F9` 整行锚点，并备份原值供卸载还原 |
| **2. 显示层（菜单 / 取景器 / 回放 / 磁贴）** | `07_postboot1`（`VA 0x11EDB6000`）<br/>`27_osddata`（`VA 0x11FDD6000`） | **原地替换已加载区槽位**：<br/>• `#07` 菜单帧率 `1772→176F`、长说明 `2380→1BA1`<br/>• `#07` 取景器状态行 3 B（[docs/122](../03-features/122-取景器状态行根因-OSD双表.md)）：`4598→3C17` (`4K`)、帧率分派 `1C→17` (`59.94p`)<br/>• `#07` 回放 DISP 16 B（[docs/123](../03-features/123-回放信息页缺项与修复.md)）<br/>• `#27` 磁贴 `2831` 原地写 OpenVG 命令（`0x11E B`）+ 坐标（`0xEE0 B`）+ 计数 | **严禁向 `27_osddata` 尾部 `0xFF` 未加载区写入**（[docs/129 §10.2](../03-features/129-A2移植交接-2026-12-07.md#L370-L374)，必导致黑屏报错）；总写入约 4 KB，支持全量备份与卸载还原 |
| **3. 成员表与录制预设（RecMode / RCP）** | `06_compress_pr`（`VA 0x11CA36000`） | **链式 Hook + 不可变持久槽（不在运行期搬移 650 行邻表）**：<br/>• 将新建 `RecMode 0x391` 行与私有 `RCP 0x11BD`（`0x80 B` 主块 + `0x74C B` 编码块）预填进 **Core 托管不可变持久区**；<br/>• 挂 3 个链式 Hook：<br/>  ① 59.94Hz 成员校验放行 `0x01F9`；<br/>  ② 质量键分派器（`0x11CF7DD90`）命中 `0x01F9` 返回 `0x391`；<br/>  ③ RecMode/RCP 查表命中 `0x391`/`0x11BD` 返回不可变区指针，其余 100% 透传原厂 | ① 热卸载插件时**不清空不可变区**，彻底避免正在使用或刚切出的编码器持悬空指针崩溃；<br/>② 绝对不动共享的 `0x1066` 块，只克隆修改私有 `0x11BD` |
| **4. 开关控制与开机保持** | 控制面板 + A/B KV | 注册开关（启用/停用 4K60）并监听质量键切换；选中 `0x01F9` 后记入 KV，开机加载完成后自动回切 | 录像状态标志非 0 时**硬锁禁止卸载或改写 RCP** |

### 6.2 插件生命周期骨架

```c
int lite4k60_init(const struct s5m2_core_api *api) {
    /* 1. Fail-Closed 全量锚点预检：05/06/07/27 指纹任意不符立即退出（0 字节写入） */
    if (!verify_v37_anchors_05_06_07_27())
        return -1;

    /* 2. 预填不可变 RecMode(0x391) + 私有 RCP(0x11BD) 到 Core 持久区（热卸载不清零） */
    if (init_immutable_recmode_rcp(api->persist_area) != 0)
        return -2;

    /* 3. 安装链式 Hook（引擎内置红线防火墙 + 序言检查 + 多核 ic ialluis） */
    if (api->hook_inline(VA_5994_MEMBER_CHK, hk_member_allow_01f9, &s_hk1, &s_next1) != 0 ||
        api->hook_inline(VA_KEY_DISPATCH,    hk_dispatch_01f9,     &s_hk2, &s_next2) != 0 ||
        api->hook_inline(VA_RCP_LOOKUP,      hk_rcp_0x391_0x11bd,  &s_hk3, &s_next3) != 0) {
        return -3; /* Core 自动回滚已装 Hook 并跳过本插件 */
    }

    /* 4. 备份原字节后，通过受保护接口原地修改 05 / 07 / 27 菜单与显示槽 */
    if (patch_menu_and_osd_with_backup(api) != 0)
        return -4;

    /* 5. 注册控制面板项、注册卸载回调、读取 A/B KV 自动恢复上次选中的 0x01F9 */
    api->register_deinit(lite4k60_deinit);
    register_ui_and_restore_saved_qid(api);
    return 0;
}

void lite4k60_deinit(void) {
    if (is_recording_active())
        return; /* 录像进行中严禁拆除编码预设与 Hook */
    /* Core 自动摘除 s_hk1..3；此处恢复 05 / 07 / 27 备份的原厂字节并同步缓存 */
    restore_menu_and_osd_backups();
}
```

---

## 7. 与 USB CDC-ACM 串口调试（[docs/132](../01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）的分工

两者定位互补，互不冲突：

- **USB CDC-ACM 调试串口（[tools/patch_rfs1_acm_debug.py](../../tools/recovery/patch_rfs1_acm_debug.py)）**：运行在 **Linux Core 3**，提供免拆机 `root` Shell、`/tmp/boot_info.log`、只读 `ipc_probe.sh` 与 `devmem3` / `strace`。**定位是开发期在线探针、跨核状态观测与内存实验**；因 Linux 侧不直连 SD 卡且 rootfs 只读，它不适合做持久化功能载体或直接修改菜单文件（修改 XML 只影响 Wi-Fi App 远程链路，不影响机身屏幕菜单）。
- **SD 卡热加载插件架构（本文）**：运行在 **RTOS Core 0/1/2**，与菜单、OSD、录制编码和原生 DFS 同核，**负责所有机身功能的正式交付、多插件无冲突叠加、以及通过 SD 卡 A/B KV 实现断电不丢配置**。

---

## 8. 分阶段实施路线与前置未决项（P0 → P3）

| 阶段 | 核心任务与交付判据 |
|---|---|
| **P0：前置逆向与真机红线（阻塞后续写入）** | 1. **真机 `06` `.text` 可写性实测**：在服务模式用 `0x76` 对槽页 `PA 0x41CB9F0B0` 做 4 B 写 → `0x75` 回读核验（[docs/136 §6](136-RTOS微加载器交接-2026-12-08.md#L152-L162)），确认真机 EL1 页表非只读；<br/>2. **档 2 内存槽页表核验**：在 QEMU 读取 `VA 0x1_02A0_0000`（4 MiB）对应的 RTOS L2 页表项，核实 Normal WB 属性与 `PXN` 执行权限；<br/>3. **5 个核心 RTOS 符号逆向**：定位 S5M2 V3.7 的① 暖关机/休眠入口、② 录制进行中状态标志、③ 59.94Hz 成员校验函数入口、④ RecMode/RCP 查表函数、⑤ RTOS 内部质量档位切换与 OSD 刷新函数（用于开机自动回切）。 |
| **P1：底座升级与 Core 运行时** | 1. 建立 `registry/s5m2_v37.json` SSOT 与 `tools/` 构建期静态审计（8.3 路径、栈深、重定位/PC 相对指令检查）；<br/>2. 扩展 `mods/sd_loader` 增加 2 次崩溃 `BootGuard` 与 L2 Core 加载；<br/>3. 实现 `LUMIX/S5M2DK.LMD`：AArch64 链式 Hook 引擎、红线防火墙、写一次不可变区、以及 `UD_A.BIN`/`UD_B.BIN` A/B 双槽 KV。 |
| **P2：试点插件与 QEMU 全验证门** | 1. 将 `mods/mp4lite_4k60` 改造为首个 L3 插件 `LITE60.LMD`；<br/>2. 按 `AGENTS.md` 验证门 1–4 在融合底座下跑通全量 QEMU 回归：官方安装器刷入 + `nand_boot_guard` + 冷启动 `4K 60p` 截图 + 重启自动回切 `0x01F9` 验证 + 拔卡退回原厂验证 + 2 次崩溃熔断与 A/B KV 断电模拟测试。 |
| **P3：真机分步验收** | 备好已验证可用的两文件 SD 救砖卡（[docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)），使用 `--loader1-optA --real-hardware` 打出底座包并上真机闭环实测（含 exFAT 真卡）。 |
