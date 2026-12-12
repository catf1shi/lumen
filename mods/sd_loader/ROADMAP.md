# `sd_loader` 插件化架构演进路线图（S5M2 V3.7）

> 机内菜单现行实现见 [Lumen 四分类与 Core ABI v11](../../docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md)。下文按当时的阶段记录设计和实测。

> **日期**：2026-12-10  
> **目标机型**：Panasonic LUMIX DC-S5M2 V3.7（`MC8223` / `0x0374`）  
> **对照参考**：
> - [LumiMod/Luminol](https://github.com/LumiMod/Luminol)（DC-S5 `MC801` V2.90 模块化插件固件）  
> - [LoredCast/lightbulb](https://github.com/LoredCast/lightbulb)（DC-S5M2 `MC8223` FW 3.7，截至 OS 1.8 / Studio 2.5.0；**仅借鉴工程方法与硬件线索，GPL-2.0 隔离不拷源码**）  
> **关联文档**：[docs/128](../../docs/07-references/128-外部项目Lightbulb评估与可借鉴点.md)、[docs/135](../../docs/02-plugin-arch/135-RTOS微加载器-sd_loader落地与QEMU验证.md)、[docs/136](../../docs/02-plugin-arch/136-RTOS微加载器交接-2026-12-08.md)、[docs/137](../../docs/02-plugin-arch/137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md)、[docs/138](../../docs/02-plugin-arch/138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md)、[docs/139](../../docs/02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md)、[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)、[docs/141](../../docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md)、[docs/142](../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、[docs/143](../../docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)

---

## 1. 当前基线（现状快照）

截至 2026-12-10 基线，S5M2 已完成**纯 L1 底座 + L2 Core ABI v7（`S5M2DK.LMD` `31,768 B < 32 KiB`）+ 四插件全 LMOD v2 `--reloc` 闭环**（`PS_MGR.LMD` 单写者照片格调服务 + `LITE60.LMD` + 纯声明式 `CINEA2.LMD` / `LOGC3.LMD`，参见 [docs/138](../../docs/02-plugin-arch/138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md)、[docs/142](../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、[docs/143](../../docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）：

- **L1 常驻加载器（[loader.c](loader.c)、[__init__.py](__init__.py)）**：
  - 仅在 `06_compress_pr` 写入 **1 条分支指令**（`06+0x4FE84C`，`DFS_Mount` 解锁公共出口 `VA 0x11CF3484C`，同时覆盖冷启 Phase-1 与热启 Phase-2 挂载）和 **1 个 4 KiB 勘误洞**（`06+0x174040`）；`05/07/26/27` 与 `06+0x21A7550..0x21BE550` 字符串区保持 100% 原厂（真机纯 L1 底包已发布 `v3.80-pure-l1-r1`，`hw_verified`）。
  - 运行时状态、专用栈、I/O 缓冲与临时区迁至独立 **Tier-2 连续 DRAM** `0x102900000..0x102917000`（92 KiB，`LMOD_STATE_VA` 见 [lmod_api.h](lmod_api.h)）。
  - 内置 **`Playback` 物理安全键熔断**（`0x0D15101C` bit 7 active low，跳过加载 `last_rc=10`）与 **`BootGuard` 连续失败计数器**（`consecutive_fail >= 2` 自动进入 `safe_mode`）。
  - 目前仅探测卡槽 1（`drive == 0`），按序尝试 `\LUMIX\S5M2DK.LMD` → `\LUMIX\AUTO.LMD` → `\LUMIX\AUTO.LMOD` → `\AUTO.LMD`（遵守 DFS 8.3 大写规则）。
- **L2 Core 运行时（[core_main.c](core_main.c)、[core_api.h](core_api.h)、[s5m2_heap.h](s5m2_heap.h)、[s5m2_hook.h](s5m2_hook.h)、[s5m2_gset.h](s5m2_gset.h)、[s5m2_code_arena.h](s5m2_code_arena.h)、`\LUMIX\S5M2DK.LMD`）**：
  - 加载于 Tier-2 `Slot 4`（`0x102A00000..0x102A3FFFF`，256 KiB，现占 `31,768 B`），搭配 `0x102A40000` 账本（`DKLG` 16 KiB）+ 不可变持久区（48 KiB）、`0x102A50000` 托管堆元数据区（`'S5HP'` 20 KiB）、`0x102A55000` 常驻 Core 运行时控制块（`'S5CR'` 44 KiB）、`0x102AA0000`（256 KiB I/O 暂存区）、`0x102BE0000` Hook 状态区（`'S5HK'` 64 KiB）与 `0x102BF0000` Tier-2 跳板池（64 KiB）。
  - 演进至 **Core ABI v7**（支持 v2–v7 后向兼容）：覆盖 SMU `16 MiB` 托管堆（[docs/139](../../docs/02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md)）、暖关机/休眠自清理双钩子（`06+0x5EDC10` `PRE_FLUSH` + `06+0x5087F0` `SysPowerOffFinal` → `06+0x1690B0/C0`）、Tier-2 `1.25 MiB` 页对齐 Best-Fit 代码池（支持 16 插件、[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）、两级远跳板链式动态 Hook + 40 洞 `06`/`07` Erratum-843419 分配器（[docs/141](../../docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md)、[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）、**Core ABI v6 受保护设置自动记忆与安全回退**（`register_guarded_setting` / `guarded_setting_sync`，32 槽，已真机发布 `v3.80-plugins-p12-r1/r2`）、以及 **Core ABI v7 插件间服务发现总线**（`service_register` / `service_get`，上限 16 服务，先回滚 `rb[]` 后清零代码洞）。
  - 支持严格显式 `\LUMIX\MODS\LIST.TXT` 加载顺序、SD 卡 A/B 乒乓 KV（`\LUMIX\UD_A.BIN` / `UD_B.BIN` + 策略 A 停用清理）、以及带红线防火墙（拦截 `eep` 内存副本、`loader` 自身、关机钩子与跳板、`27_osddata` 未加载 `0xFF` 尾区、`shared_commem.video` 环、L2/L3 Arena、活跃 Hook 站与活跃 Cave 切片）与按 `owner_slot` 自动回滚的字节级补丁（`CORE_RB_MAX = 512`、`CORE_BACKUP_CAP = 28 KiB`）。
- **L3 插件与可重定位代码池（[build_lmod.py](../../tools/packaging/build_lmod.py)、[lmod_check.h](lmod_check.h)）**：
  - 原生支持零基址可重定位 **LMOD v2**（`--reloc`，AArch64 4 KiB 页不变性 + `R_AARCH64_ABS64` 加载期重定位），自动装入 Tier-2 两段 `1.25 MiB` RWX 代码池（Seg 0 `[0x102A60000, 0x102AA0000)` + Seg 1 `[0x102AE0000, 0x102BE0000)`），同时保持对旧 v1 固定槽 `.LMD` 的完全后向兼容。
  - **当前验证分层**：
    - `hw_verified`：ABI v6 底座 + `CINEA2.LMD` + `LITE60.LMD`（`v3.80-plugins-p12-r1/r2`，含真机 4K60 录制、不抠电池开关回退与拔卡纯净恢复）；
    - `qemu_verified`：ABI v7 + `PS_MGR.LMD` 单写者 + 全 `--reloc` 四插件（`PS_MGR`/`LITE60`/`CINEA2`/`LOGC3`，紧凑装入 Seg 0 `arena_used = 262,144 B`），已通过 Host `83/83` 单测及 QEMU Boot 1 / Boot 2A / Boot 2B / 逆序加载全矩阵，待真机实拍验收。

---

## 2. 与 `LumiMod/Luminol` 对照后的架构裁定

对 `LumiMod/Luminol`（面向 DC-S5 `MC801` V2.90，ARMv7 Cortex-A7）源码进行逐文件对照后，两者同属松下 Venus Engine（CPU0–2 μITRON RTOS + CPU3 Linux + 同源 DFS 8.3 `0xA402` 约束），架构裁定如下：

### 2.1 明确坚持（我们更有优势的部分）

1. **坚持 `DFS_Mount` 解锁公共出口（`06+0x4FE84C`）自动加载**
   - Luminol 采用首次按键/软键触发（`0x064759C6` / `0x06642F5C`），开机后需首次按任意键才加载插件；我们已经在 S5M2 上绕过 DFS 锁死锁并验证了 `DFS_Mount` 公共出口，开机插卡即全自动无感生效（`CNEA2` 与 `4K60` 状态行直接出现在初始取景器），不应退回按键懒加载。
2. **坚持主动物理逃生门与底层防砖链**
   - 保留开机按住 `Playback` 物理键硬跳过、`BootGuard` 连续失败熔断、`loader1-optA`（[docs/132](../../docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）及两文件 `/SD.DAT` 救砖卡（[docs/131](../../docs/01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)）。
3. **坚持独立 Tier-2 连续 DRAM（`0x102900000+`）布局**
   - 不与 Luminol 一样在 `03_program` 尾部拼装碎片洞（`108K + 512K + 392K`），而是保持 L1 仅占 1 条分支 + 4 KiB 勘误洞，把 L2/L3 放在连续的大块 Tier-2 RAM 中，零侵入原厂字符串区与 OSD 分区。

### 2.2 与 Luminol 的逐项对照（当前现状 vs 仍待补齐）

| 能力维度 | Luminol 现状 | S5M2 `sd_loader` 当前现状与仍待补齐项 |
|---|---|---|
| **暖关机还原** | 钩 `dram_sleep (0x0644F9BE)`，0 ms 纯内存撤销 Hook、卸载插件并清 `env->loaded = 0`（零 SD I/O） | ✅ **已补齐（P0.1，[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）**：挂载 `PowerOff_FlushAndShutdown (06+0x5EDC10)` + `SysPowerOffFinal (06+0x5087F0)`，刷盘前自动回落原厂档位（`0x01F9→0x01F8`/`0x1D→0x0A`）、零 SD I/O 逆序 `on_deinit`、220 项补丁全回滚、SMU 归还与 Stage-1 复位（**已通过真机不抠电池开关复核**） |
| **插件重定位与内存池** | 零基址 `S5P3` + `R_ARM_ABS32` 重定位 + 3 段 Best-Fit 可合并 Arena（最多 24 插件） | ✅ **已补齐（P1.1，[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）**：LMOD v2 零基址 4 KiB 页不变性重定位 + `R_AARCH64_ABS64` + Tier-2 `1.25 MiB` Best-Fit 代码池（支持 16 插件，**已通过真机三插件加载验证**）；可再通过 One-Shot 回收与 SMU 临时加载缓冲合出连续 `1.5 MiB` |
| **动态挂钩引擎** | `s5_hook.c` 尾插双向链表（128 站 / 256 节点）+ Thumb-2 PC 相对序言审计 + 49 红线区防火墙 + O(1) 卸载 | ✅ **已补齐（P1.2，[docs/141](../../docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md)）**：ABI v5 `s5m2_hook.h` 两级远跳板链式引擎（128 站 / 256 节点 / `'S5HK'` @ `0x102BE0000` + `0x102BF0000` 跳板池）+ 32 洞 `06` 勘误洞统一分配器 + 9 类 AArch64 序言安全解码器 + `LMOD_FLAG_ONESHOT` + 前置组件/指纹校验（**已通过 65/65 单测 + QEMU 7 插件含 20.9 万次活体链式调用与 `--test-poweroff` 全清理闭环**） |
| **内置 OSD 菜单与 HUD 框架** | `s5_ui_mgr.c` + `s5_ui_render.c` 编入 Stage-2 Core（`S5_DK.BIN`，实占 ~129 KiB），Hook `eglSwapBuffers` OpenVG 叠画 + 复用原厂 FDL 矢量字库 + 劫持「在线使用手册」入口 + 4 路按键防穿透，供插件池统一注册页面/控件/HUD | ⏳ **P1.3 规划（融合 Lightbulb）**：目前无统一 OSD 界面；S5M2 `S5M2DK.LMD` 现占 `31,768 B / 256 KiB`（余 `~224 KiB`），可在 P1.2 链式 Hook 之上结合 Luminol OpenVG+FDL 主线与 Lightbulb CLUT8/图层投票/7 热键学习/诊断横幅方案建统一菜单与 HUD，零侵入机内 `26_osdover`/`27_osddata` |
| **卡槽回退与启动时序** | `A:` → `B:` 双卡槽回退；三阶段生命周期（`on_register` 纯 RAM → 批量 KV → `on_config_ready`）+ 异步写日志，实机总计 106–145 ms | ⏳ **P2 规划**：仅读卡槽 1（`drive == 0`）；`mod_main()` 同步完成读盘/打补丁/写 `CORE.LOG` |
| **大内存堆与服务治理** | 向官方 DRAM 池批发 `16 MiB` Cached 内存（带 `"S5HP"` 热启守卫）；11 域 FourCC Service Registry；USB-C PTP DevLink 热推 | ✅ **P3.1 批发堆已完成（[docs/139](../../docs/02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md)）** + ✅ **ABI v7 服务总线第一阶段已完成（[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）**：`service_register`/`service_get` 支撑 `PS_MGR` 单写者；⏳ **P3.2 待建**：FourCC 强类型能力校验与在线热推送 |

### 2.3 与 `LoredCast/lightbulb`（S5M2 V3.7 · OS 1.8 / Studio 2.5.0）对照裁定

对 [LoredCast/lightbulb](https://github.com/LoredCast/lightbulb)（初始评估见 [docs/128](../../docs/07-references/128-外部项目Lightbulb评估与可借鉴点.md)，2026-12-10 复评已演化至 **OS 1.8 / Studio 2.5.0**）开展只读对比后，裁定如下：

#### 1. 明确坚持（我方核心优势，不可退让）

1. **真正免电脑的换电池启动持久化**：Lightbulb 虽把主程序（`\BULB.TXT`）与设置放进 SD 卡，但其 `Stays installed after a battery pull` 仍为 `Later`——拔电池 ≥5 s 清空 DRAM 后即回原厂，必须重新进服务模式插电脑/手机用 USB 注入 512 B 引导桩才能复活；我方 Pure-L1 `sd_loader` + A/B KV（`Guarded-Setting`）实现**换电池/断电冷启动全自动热加载与状态恢复、拔卡冷启纯净回原厂**，彻底脱离外部主机。
2. **完整“事前闸门 + 事后救砖”防砖体系**：Lightbulb 靠「绝不碰闪存」事前避险，一旦 NAND/引导链受损没有任何软件救砖手段（其 `SAFETY_BOUNDARIES.md` 明言 `NAND/boot failure → hardware programmer only; no software recipe`）；我方兼具打包期 [`boot_guard.py`](../../tools/guards/boot_guard.py)、刷后 [`nand_boot_guard.py`](../../tools/guards/nand_boot_guard.py)、关机前 `PRE_FLUSH` 原厂回落与硬件级 **`loader1-optA` + 两文件 `/SD.DAT` 救砖卡**（[docs/131](../../docs/01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)、[docs/132](../../docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）。
3. **容器加密与跳签以我方实测为准**：Lightbulb 早期文档关于容器加密（AES-CTR 类）和跳过验签的结论与实测冲突或已过时，继续以 [docs/98](../../docs/04-firmware-crypto/98-原版SD升级与loader1装载.md) / [docs/110](../../docs/04-firmware-crypto/110-真机免拆机跳签与方案A防砖手册-外部记录.md) 为准；其文档中的 flash 偏移相对 `boot` 分区起点，换算为我们 NAND 逻辑偏移须 **`+0x20000`**。

#### 2. 逐项吸收对照（只取方法论与硬件线索，全部独立复核后融入）

| 维度 | Lightbulb（OS 1.8 / Studio 2.5.0）做法 | 融入我方路线图的落点 |
|---|---|---|
| **运行期 RAM 写安全与提交护栏** | `write_ladder.py` 5 级写权限、`eep_*` RAM 副本拉黑（`0x1_0F81_0000–0x1_0F91_63FF`）、manifest + `--dry-run` + 回读/自动回滚 + `ic ialluis`；片上 guarded commit stub、规避 `op 0x48` bit31 `sxtw` bug 与 500 ms 半字重试 | **P1.4**：落地 `tools/write_guard.py`（仅 `0x1_0F88801A` `policy` 位设为显式审批白名单）接入 [`rampatch.py`](../../tools/probes/rampatch.py) 等 USB/RAM 探针 |
| **CLUT8 叠层、图层投票、热键学习与遥测** | Port-2 CLUT8 调色板（`0x1_1E8A_0640` 含半/全透明）、三缓冲防闪烁、按图层投票隐藏 Pipe-0 GR1；K19 Bank0/Bank2 + `TSK4302` 7 种可配热键与按键一键学习；实时 IMX410/ISP 遥测条与不静默失败诊断横幅；模块 `svc_mask` + `MOD_DEGRADED` 状态机 | **P1.3**：作为 OpenVG+FDL 方案的轻量化增强与零阻塞备选，统一进入 Stage-2 Core UI/HUD 与生命周期治理 |
| **声明式补丁引擎与运行期互斥** | `lantern_patch.h` 统一原语 + `LPATCH_FLAG_REASSERT` 防模式切换重置；`lantern_modes.h` 运行期单元格级互斥与叠加求值（`excl` / `clashing` / `cell_value`） | **P1.3 / P2.5**：在 `PS_MGR.LMD` 单写者范式基础上推广至 `REC_MGR.LMD`（录制模式管理器）与 `ISP_CLEAN.LMD` |
| **T-Kernel 2.0 SMP ABI 与 DFS 约束** | 还原 `0x1_0F95_9420..` 83 个 `svc #0x6` 桩与 64-bit `T_CTSK`；实证**裸 `tk_cre_tsk` 线程未进 308 项 OSAL TID 表，直调 `DFS_Open` 必死锁**；非缓存 `0x4_...` 禁 `stp` | **P2.2 / P3.5**：直接规范后台线程与异步 SD 写入环的线程模型，避开 DFS 死锁与非缓存访存坑 |
| **Host 仿真、独立校验与 CI 门禁** | 同份 C 代码加回调桩进 Host 单测 + 负例断言；不 import 主工具的 `artifact_consumer.py` 独立 SHA 校验；`check_public.sh` 禁私货入库；录像 `ffprobe` 断言；文档 `[M]/[F]/[X]/[A]/[?]` 证据标签与证伪/恢复字段 | **P1.4**：补齐我方 CI、`ffprobe` 真机视频验收单、独立报告复核脚本与文档模板 |
| **ISP 画质补丁、录制硬件链与负结果** | B25 纯代码段降噪/锐度全关 + 解除 5.9K/6K 30 分钟限制（避开 `eep_fix`）；`sensor drv LUT → timing → ISP crop → LV aspect → HEVC TILE → 3-pipe` 下游链；实机 `sdd.ko` 证实原厂无 USB-SSD 后端 | **P2.5**：孵化 `ISP_CLEAN.LMD` 与 `REC_MGR.LMD`，补全 [docs/121](../../docs/03-features/121-新增录制规格入口-五层表与包层.md) 并避免 USB-SSD 菜单死胡同 |
| **12-bit Bayer RAW 旁路采集与编码** | `IO_PRO` 空闲 `SRO0_P2M0/1 → SRO0_PWCH0/1`（`SROTOP 0x16100000`、`PWCH 0x16007000`、`PRCH 0x1600F500`）零侵入旁路；3 核无 FP 噪声匹配量化（$\le 1\sigma$）+ Block Rice + 32 MiB 异步 SD 环 + 防丢帧降质 + 4ch 音频同步 + 追加式容灾容器 | **P3.5**：结合我方免电脑热加载优势，长期探索 `RAWREC.LMD` + 离线 CinemaDNG 转换工具 |

> **GPL-2.0 隔离红线**：Lightbulb 因包含 Doom 采用 **GPL-2.0-or-later**，**严禁直接拷贝源码或长段文本**；一切地址、寄存器与机制仅作为研究线索，必须在本仓库固件反汇编与 Host/QEMU/真机证据门下独立复核并重写。

---

## 3. 分阶段演进路线（P0 → P3）

> **当前执行优先级（2026-12-10 已融合 Luminol + Lightbulb 路线）**：
> 1. ~~**暖关机清理（P0.1）**~~：✅ 已完成（[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）。
> 2. ~~**LMOD v2 重定位（P1.1 瘦身版）**~~：✅ 已完成（[docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）。
> 3. ~~**链式动态 Hook 引擎（P1.2）**~~：✅ 已完成（[docs/141](../../docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md)）。
> 4. ~~**Core ABI v6 受保护设置自动记忆回退规范（P1.2+）**~~：✅ 已完成含真机验收（`v3.80-plugins-p12-r1/r2`，[docs/142](../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)）。
> 5. ~~**Core ABI v7 服务总线与 `PS_MGR.LMD` 单写者重构（P1.2++）**~~：✅ 已完成 QEMU 83/83 + 四阶段全矩阵（`qemu_verified`，待真机实拍，[docs/143](../../docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）。
> 6. **Stage-2 Core 内置 OSD 菜单与 HUD 框架（P1.3 ← 下一步焦点，融合 Luminol + Lightbulb）**：基于 P1.2 在 `S5M2DK.LMD` 内建公共 OSD/HUD + 按键拦截与诊断横幅（Luminol OpenVG+FDL 主线，结合 Lightbulb CLUT8/图层投票/热键学习/实时遥测，免重刷 L1）。
> 7. **运行期 RAM 写安全门与工程治理护栏（P1.4 ← 可与 P1.3 并行，借鉴 Lightbulb）**：落地 `tools/write_guard.py`、CI `check_public.sh`、独立校验与 `ffprobe` 实拍验收门。
> 8. **业务 L3 插件梯队（P2.5，借鉴 Lightbulb）**：独立复核并落地 `ISP_CLEAN.LMD`（纯代码段降噪/锐度全关 + 去 30 分钟限制）与 `REC_MGR.LMD`（录制模式单写者 + 运行期互斥/timing/TILE 链）。
> 9. **启动性能、双卡槽回退与 DevEx 工具链（P2.1–P2.4）**：融入 T-Kernel 2.0 SMP + OSAL TID 约束、`CNTVCT` 耗时剖析、写卡回读校验与机内 SDBENCH。
> 10. **生态与长期差异化（P3.2–P3.5）**：完善 FourCC 服务治理/在线热推送，并在前置多核/异步环/OSD 就绪后探索免电脑热加载 12-bit RAW 插件 **`RAWREC.LMD`（P3.5）**。

### P0：真机实用前提（✅ 已全部完成）

#### P0.1 暖关机 / 休眠自清理钩子 + `on_deinit(reason)`（✅ 已完成 · 含真机实测闭环，见 [docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）
- **已完成落地**：[`core_api.h`](core_api.h)（ABI v4）、[`s5m2_code_arena.h`](s5m2_code_arena.h)（`'S5CR'` @ `0x102A55000`）、[`core_main.c`](core_main.c) 与 [`verify_qemu.py`](../verify_qemu.py) `--test-poweroff`；挂载 `0x11D023C10`（`S5M2_DEINIT_PRE_FLUSH` 自动把 `0x01F9→0x01F8`、`0x1D→0x0A` 写回原厂默认档位再刷 EEPROM）与 `0x11CF3E7F0`（`S5M2_DEINIT_POWER_OFF` 全量逆序回滚 220 项补丁、归还 SMU `16 MiB` slab、自恢复双钩子、复位 Stage-1 `done/cfail`）；QEMU `--test-poweroff` 与**真机 S5M2 停留在 `Cinelike A2 + 4K 60p` 拨开关关机 → 不抠电池拔卡开机**均已实测 100% 干净退回原厂且右栏完整，**免重刷 L1 NAND**。

#### P0.2 真机 EL1 页表与 Tier-2 可写/可执行红线复核（✅ 已由真机实测闭合）
- **实测结论**：Pure-L1 底座 + `S5M2DK.LMD` + `LITE60.LMD` 已于 2026-12-09 在真实 S5M2 机身上完成冷启动、电源开关热重启（Phase-2 `06+0x4FE84C`）及 3.8K30p / 4K60p MP4 完整录制落盘验证（`0178ac0`），实证 `0x102900000..0x102BE0000` Normal WB 可写可执行（无 `PXN`/只读阻断）且 `06` 目标页可写。

---

### P1：消除撞槽与多插件真叠加（仅改 L2 与工具链，不重刷 L1）

#### P1.1 AArch64 可重定位插件格式（LMOD v2）+ Tier-2 1.25 MiB 连续代码池（✅ 已完成 · 见 [docs/140](../../docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md)）
- **已完成落地**：[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py)（`--reloc` 与 `SHN_UNDEF`/白名单审计）、[`lmod_check.h`](lmod_check.h)（`lmod_parse_hdr_any()` 后向兼容）、[`s5m2_code_arena.h`](s5m2_code_arena.h)（4 KiB 页对齐 Best-Fit 合并代码池）、[`core_main.c`](core_main.c) 与 [`mods/cinelike_a2/build_plugin.py`](../plugins/cinelike_a2/build_plugin.py)；`38/38` Host 单测 + QEMU 三插件零基址加载（`114,688 B`、`6×ABS64`）+ `HEAPFL` 失败释放 `0x102A60000` 精确复用全部通过，**免重刷 L1 NAND**。

#### P1.2 AArch64 链式动态 Hook 引擎（✅ 已完成 · 含 `06` 勘误洞分配器、One-Shot 回收与前置指纹校验，见 [docs/141](../../docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md)）
- **已完成落地**：[`core_api.h`](core_api.h)（ABI v5）、[`s5m2_hook.h`](s5m2_hook.h)（`'S5HK'` @ `0x102BE0000` + 跳板池 @ `0x102BF0000`）、[`core_main.c`](core_main.c)、[`lmod_api.h`](lmod_api.h) / [`lmod_check.h`](lmod_check.h)（`LMOD_FLAG_ONESHOT`）、[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py)（`--oneshot`）、4 个 P1.2 验证插件与 [`verify_qemu.py`](../verify_qemu.py) `--test-p12-hooks`；65/65 Host 单测 + QEMU 7 插件活体链式调用（`a_in=209613 / a_bl=170420`、`sync=0x1234`、`st=1`）+ `--test-poweroff` 全量自清理全部通过，**免重刷 L1 NAND**。

#### P1.2+ Core ABI v6 受保护设置自动记忆回退标准（✅ 已完成 · 含真机验收闭环，见 [docs/142](../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)）
- **已完成落地**：[`core_api.h`](core_api.h)（ABI v6）、[`s5m2_gset.h`](s5m2_gset.h)、[`s5m2_code_arena.h`](s5m2_code_arena.h)（32 槽受保护设置表）、[`core_main.c`](core_main.c)（`register_guarded_setting` / `guarded_setting_sync` / `PRE_FLUSH` 安全回退与 `DKLG +0x490` 遥测）、[`lite60_plugin.c`](../plugins/mp4lite_4k60/lite60_plugin.c)（Hook `0x11CF78D60`）与 [`cinea2_plugin.c`](../plugins/cinelike_a2/cinea2_plugin.c)（Hook `0x11CFA85A0` + `0x11CFA2AE0`）；76/76 Host 单测、QEMU Boot 1 → Boot 2A（带卡自动恢复 `CNEA2` + `4K 59.94p`）→ Boot 2B（拔卡纯净回落 `STD.` + `3.8K 29.97p`）以及**真机 S5M2 实测（`S5M2DK.LMD` `30,608 B` + `CINEA2.LMD` `76,728 B` + `LITE60.LMD` `7,536 B`）全部通过**，**零改动 Stage-1 L1 NAND**，确立为所有 L3 插件强制规范（正式版 `v3.80-plugins-p12-r1`）。

#### P1.2++ Core ABI v7 插件间服务总线与 `PS_MGR` 照片格调单写者（✅ QEMU 全矩阵通过 · 待真机实拍，见 [docs/143](../../docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）
- **已完成落地**：[`core_api.h`](core_api.h)（ABI v7 `service_register` / `service_get`，上限 16 服务）、[`s5m2_hook.h`](s5m2_hook.h)（`06+0x832060` + 7 个 `07_postboot1` 洞，洞池扩至 40 区域）、[`core_main.c`](core_main.c)（`S5M2DK.LMD` `31,768 B`，关机先回滚 `rb[]` 后清零洞区 + 阻止暴露服务的插件被 One-Shot 回收）、[`mods/photo_style_mgr/`](../photo_style_mgr)（`PS_MGR.LMD` 单写者唯一接管 `05/06/07/12` 10 处 Hook / 24 处洞 Stub / 常驻 `.bss` 表 / 深层回退清扫）、以及纯声明式 [`CINEA2.LMD`](../plugins/cinelike_a2/cinea2_plugin.c)（88 行）与 [`LOGC3.LMD`](../plugins/arri_logc3/logc3_plugin.c)（86 行），四插件全 `--reloc` 装入 Seg 0（`arena_used = 262,144 B`）；`83/83` Host 单测 + QEMU Boot 1 / Boot 2A / Boot 2B / 逆序加载全过，**零改动 Stage-1 L1 NAND**（状态：`qemu_verified`）。

#### P1.3 Stage-2 Core 内置 OSD 菜单与 HUD 渲染框架（✅ QEMU 全矩阵通过 · 待真机实测，见 [docs/145](../../docs/02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)）
- **已完成落地**：在零改动 Stage-1 L1 NAND 前提下，将 `S5M2DK.LMD` 升级至 **Core ABI v8（`54,784 B / 256 KiB`）**：新增 [`s5m2_ui_state.h`](s5m2_ui_state.h)、[`s5m2_ui_render.h`](s5m2_ui_render.h)（Hook Plane-0 `eglSwapBuffers` `0x11D537280` + 逐帧新建/释放 `rect_path`/`fill_paint` + Hook `VA_GMW_VG_DEINIT` `0x11EE59B80` 防切分辨率悬空句柄 + `ABGR` 色彩转换 + 合成器全刷新标志 + 复用原厂 FDL 矢量字库与随 `0x1211786F0` 语言切换双语标签 + `DISP` 72% 半透明取景叠加 + 取景器状态 HUD + 非静默红字诊断横幅）、[`s5m2_ui_fn.h`](s5m2_ui_fn.h)（重定位 Fn 表将 `S5M2DK OSD` `0x0130`/`RID 0x0DAD` 原生注入「Fn 按钮设置」Image Quality 1 第 2 项 + 26 个 REC Fn 槽位接入 ABI v6 `Guarded-Setting` 守护）、以及 [`s5m2_ui_mgr.h`](s5m2_ui_mgr.h)（`ProcessKeyEvent` 防穿透拦截保留电源/拨盘 + `DISP+Q`/`DISP长按` 兜底热键 + `Fn & HUD`/`Plugins`/`System` 内置页）；54/54 Host 单测与 QEMU Boot 1 / Boot 2A / Boot 2B 全过，**状态：`qemu_verified`**。
- **原设计目标与关键技术要点备忘**（已落地主线：Luminol OpenVG + FDL + 原生 Fn 入口 + 防穿透 + 非静默红字横幅；Lightbulb CLUT8 与一键热键学习留作按需参考）：
  1. **图形链路寄生（OpenVG 主线，已完成）**：逆向定位 S5M2 V3.7 RTOS Plane-0 OpenVG/EGL `eglSwapBuffers` 提交点，保存/恢复 OpenVG 上下文状态并处理 `gmw_vg_deinit` 上下文重建；
  2. **零内嵌大字库（已完成）**：复用原厂 FDL 矢量字库引擎并随 `0x1211786F0` 语言状态切换双语矢量字符串；
  3. **原生 Fn 菜单注入 + 兜底热键与防穿透（已完成）**：以 `S5M2DK OSD`（`0x0130`）原生接入相机「Fn 按钮设置」+ 物理热键兜底，激活态阻断按键穿透；
  4. **统一控制面板与非静默红字诊断（已完成）**：统一注册插件页面与 HUD，指纹不匹配直接展示 `PATCH REJECTED` 红字诊断地址/期望值/实际值。
- **是否需重刷 L1 NAND**：**否**。

#### P1.4 运行期写安全门与工程治理护栏（借鉴 Lightbulb，免重刷 L1）
- **目标**：在已有打包期 [`boot_guard.py`](../../tools/guards/boot_guard.py) 与刷后 [`nand_boot_guard.py`](../../tools/guards/nand_boot_guard.py) 之外，补齐 **USB/RAM 运行期探针防误写**、**CI 防泄露** 与 **真机量化验收门**。
- **涉及文件**：新增 `tools/write_guard.py`、`scripts/check_public.sh`、`tools/verify_report.py`（或独立校验入口），更新 [`tools/rampatch.py`](../../tools/probes/rampatch.py)、`.github/` 与真机验收文档模板。
- **关键技术要点**：
  1. **`tools/write_guard.py`（运行期防误写闸门）**：接入 `rampatch.py` 等在线写工具，落地 5 级 write-class、强制 patch manifest（`target` / `expected_stock` / `proposed` / `restore` / `risk` / `approval`）、默认 `--dry-run`、写前核对原厂字节、写后回读、自动回滚 + `ic ialluis`；整段拉黑 `0x1_0F81_0000–0x1_0F91_63FF`（`eep_*` 内存副本），**仅将 `0x1_0F88801A`（`policy` 位）设为需显式审批的白名单例外**；吸收其 USB 500 ms 超时单半字重试与规避 `op 0x48` bit31 `sxtw` bug 的读策略。
  2. **Host 仿真负例 + 不自洽独立校验**：对复杂状态机（UI/模式互斥/KV/Hook）保持 Host 编译回调桩单测并强制包含负例用例；新增不 import 主打包/验证代码的独立消费者脚本，仅按 SHA-256 与 schema 复核产物与报告。
  3. **CI 与证据标准升级**：落地 `scripts/check_public.sh` 自动拦截 `*.bin`/dump/密钥入库与文档死链；真机录制类验收单强制引入 **`ffprobe` 断言**（实测分辨率、帧率、码率、色深、丢帧数）；研究记录按 `[M]/[F]/[X]/[A]/[?]` 标注来源并补齐“未审计面、证伪方法、已知失败恢复”。
- **验收判据**：负例测试证实越界写 `eep_*` 或错原厂字节被 `write_guard` 硬拦截；CI 脚本在无固件包环境下全绿；真机/QEMU 报告通过独立校验脚本复核。
- **是否需重刷 L1 NAND**：**否**。

#### 阶段性真机验证门（Hardware Milestone · 核心项已真机通过）
1. **✅ 已通过 · 真机物理开关暖关机 / Pre-Flush 回落与 LMOD v2 三插件加载**：已在真实 S5M2 V3.7 机身上实测 `S5M2DK.LMD` + `CINEA2.LMD` + `LITE60.LMD` + `HEAPTS.LMD`（`CORE.LOG`: `listed=3 loaded=3 failed=0 arena=114688 pwroff=1`、`UD_B.BIN`: `heapts.pass=1, slab_va=0x1_5447_9200`），并实证停留在 `Cinelike A2 + 4K 60p` 时拨开关关机 → 不抠电池拔卡重启后 100% 干净回归纯原厂（右栏完整、无 `Cinelike A2`、`3.8K 30p`）。
2. **可选压测 · 真机 SMU `16 MiB` 堆长时间并发录像/连拍压力测试**：如后续开发需长期驻留大块 SMU slab 的重型功能插件，再补齐持有 `16 MiB` slab 期间的高码率录像与 RAW 高速连拍长时压测。

---

### P2：启动性能与健壮性

#### P2.1 双卡槽回退（`drive == 0 -> 1`）
- **目标**：允许把 `S5M2DK.LMD`、`LIST.TXT`、`MODS/*.LMD` 与 `UD_A/B.BIN` 放在卡槽 2（`B:`），卡槽 1 无卡或无文件时自动回退卡槽 2，适配主拍摄卡（Slot 1）与插件卡（Slot 2）分离的工作流。
- **涉及文件**：`mods/sd_loader/loader.c`、`mods/sd_loader/lmod_api.h`、`mods/sd_loader/core_main.c`、`mods/sd_loader/s5m2_kv.h`。
- **关键技术要点**：
  1. 取消 `loader.c` 中 `if (drive != 0u) return;` 的单槽硬限制，优先尝试 `drive = 0`（`A:`），失败且检测到卡槽 2 已挂载时回退 `drive = 1`（`B:`）；
  2. 把命中的 `active_drive` 经 `lmod_api` 传给 L2 Core，使 `api_file_read` / `api_file_write` / `LIST.TXT` / `UD_A.BIN` 全部绑定到同一个生效盘符（避免读 `B:` 插件却写 `A:` KV）。
- **验收判据**：QEMU 双卡槽测试中 Slot 1 插空白拍摄卡、Slot 2 插插件卡，能正常加载双插件并在 Slot 2 写出 `CORE.LOG` 与 `UD_A/B.BIN`。
- **是否需重刷 L1 NAND**：**是**（需修改 `loader.c`，可与其它 L1 增强合并为一次底座版本更新，并同步过 `boot_guard.py` / `nand_boot_guard.py`）。

#### P2.2 三阶段插件生命周期、延迟 I/O、T-Kernel 多核约束与启动剖析
- **目标**：仿照 Luminol M0–M3.5 优化经验（实机启动从 1,258 ms 压至 106–145 ms）并吸收 Lightbulb 的 T-Kernel 2.0 SMP 实测约束，避免插件增多后阻塞 `DFS_Mount` 或触发文件服务死锁。
- **涉及文件**：`mods/sd_loader/core_main.c`、`mods/sd_loader/core_api.h`、后续复杂/后台线程插件。
- **关键技术要点**：
  1. 升级插件入口描述符为三阶段生命周期：`on_register()`（纯内存注册 Hook/KV/回调，**零重磁盘 I/O**）→ Core 统一批量恢复持久化状态 → `on_config_ready()` → `on_deinit(reason)`；
  2. **T-Kernel 2.0 SMP 后台任务与 DFS–OSAL TID 硬约束（Lightbulb 线索独立复核）**：复核 S5M2 `0x1_0F95_9420..` `tk_cre_tsk`/`tk_sta_tsk`/`tk_slp_tsk`/`tk_exd_tsk` ABI，明确**裸 `tk_cre_tsk` 任务未登记在 308 项 OSAL TID 表中，严禁直接调用 `DFS_Open/Read/Write`（会永久阻塞）**；所有文件 I/O 必须留在 OSAL 上下文或由异步写入环代理，且任务栈按 `-mgeneral-regs-only`（无 `TA_COP0` 浮点上下文切换）运行于 RTOS Core 0–2；
  3. 逆向低优先级延迟工作投递接口，将 `\LUMIX\CORE.LOG` 写入与大体积外置资产推迟到挂载关键路径之外；采用 **ARM `CNTVCT`（24 MHz）** 输出各阶段毫秒级耗时（`kv` / `list` / `plg_io` / `plg_init` / `tot`）。
- **验收判据**：多插件加载时 `DFS_Mount` 返回链路零卡顿；后台工作线程与 OSAL SD 代理环并发读写不死锁；耗时统计正常落盘。
- **是否需重刷 L1 NAND**：**否**。

#### P2.3 SD 插件包一键构建、部署验真与机内卡速诊断（DevEx）
- **目标**：收拢分散的 L2 Core + 多个 L3 v2 插件编包流程，确保真机部署零拷错、零缓存未刷盘，并提供机内卡速基准能力。
- **关键技术要点**：
  1. 一条命令完成 `S5M2DK.LMD` 与已选 `*.LMD` 编译、生成规范 `LIST.TXT`、自动静态审计（ASCII 8.3 大写、CRC32、`target_fw == 0x0374`、ABI 兼容及零槽/零洞冲突）；
  2. 写卡工具强制执行 `flush/sync` 并回读文件校验 SHA-256（避免“插卡即用却未落盘”）；
  3. 借鉴 Lightbulb `SDBENCH` 与排障体验，在 Core 工具页规划**机内分块写速自测**（64 KiB / 256 KiB / 1 MiB / 4 MiB 真实写入吞吐）与一键带时间戳日志导出（`CORE.LOG` + `DKLG` 快照）。
- **是否需重刷 L1 NAND**：**否**。

#### P2.4 SMU 临时读盘缓冲与连续 `1.5 MiB` RWX 代码池（按需低优先优化，免重刷 L1）
- **目标**：利用已落地的 P3.1 SMU 托管堆仅作 `.LMD` 加载期的**纯读写临时缓冲**（读盘、验 `CRC32`、解析重定位，**严禁在 SMU 堆执行任何代码**），把常驻段拷入 Tier-2 RWX 池后立刻释放临时缓冲，从而回收正中间的 `0x102AA0000`（`256 KiB` 静态 I/O 暂存区）。
- **降级说明与收益边界**：由于 P1.3 OSD 框架复用原厂 FDL 矢量字库（或极简 CLUT8）、且大体积 LUT/媒体资源应以独立外部文件直接读入 P3.1 SMU 数据堆（不编译进 `.LMD`），单个 `.LMD` 体积长期远低于 `256 KiB`（当前 Core `31.8 KiB`、`PS_MGR` `22.2 KiB`、`LITE60` `7.5 KiB`、`CINEA2` `65.3 KiB`、`LOGC3` `65.1 KiB`）。因此回收 `0x102AA0000` 将两段合为连续 **`1.5 MiB`**（`0x102A60000..0x102BDFFFF`）仅属消除碎片的按需低优先优化，不阻塞 P1/P2 主线；若将来连 `1.5 MiB` 仍不够，`0x102BE0000..0x1036FFFFF` 之间仍剩余 ~11 MiB 连续空地可原地扩池。
- **是否需重刷 L1 NAND**：**否**。

#### P2.5 业务 L3 插件梯队：ISP 画质控制与 `REC_MGR` 录制模式单写者（借鉴 Lightbulb，免重刷 L1）
- **目标**：在复用 ABI v7 服务总线与 `PS_MGR.LMD` 单写者成功范式的基础上，独立复核 Lightbulb（OS 1.8 / Studio 2.5.0）已探明的画质与录制格式硬件链，按功能需求规格表分批孵化两大业务插件梯队：

##### P2.5.1 `ISP_CLEAN.LMD`（✅ QEMU 全矩阵通过 · 待真机实拍，见 [docs/145](../../docs/02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)）
- **已完成落地**：[`mods/isp_clean/isp_clean_plugin.c`](../plugins/isp_clean/isp_clean_plugin.c) + [`mods/isp_clean/build_plugin.py`](../plugins/isp_clean/build_plugin.py)（`ISPCLEAN.LMD` `11,688 B`, LMOD v2 `--reloc`, 零 FP/SIMD/LSE）。完整在 `06_compress_pr_raw.bin` 独立反汇编核验 **30 处纯代码段指令位点（11 项控制：Batch 1 5 项稳态 IQ + Batch 2 5 项 EXP IQ + HEAT 5.9K/6K 30m 解除）**，**零触碰 `eep_fix` 内存副本**；接入 Core ABI v8 OSD 页、`Master Preset`（`STOCK -> SAFE B1 -> MAX B1+B2`）、`Auto-Reassert` 防模式切换重置及取景器 HUD，关机全回滚；已通过 54/54 Host 单测及 QEMU 五插件共生 Boot 1 / Boot 2A / Boot 2B 全回归验证（**状态：`qemu_verified`**）。
- **11 项画质控制 + 时长解除复核清单**：

| 批次 | 功能项 | 原厂态 | 目标态 | Lightbulb 参考状态（待我方复核） |
|---|---|---|---|---|
| **第一批** | 时域降噪 3DNR Alpha | 默认多帧混合 | 仅取当前帧 | 参考已实测 |
| **第一批** | 亮度降噪（YNR） | 开启 | 关闭 | 参考已实测 |
| **第一批** | 边缘平滑（EdgeNR） | 开启 | 关闭 | 参考已实测 |
| **第一批** | 彩噪抑制（实时 + 离线 CNR） | 开启 | 关闭 | 参考已实测 |
| **第一批** | 锐化（高/中/低三频） | 开启 | 全关（含 B25 setup 防重置路径） | 管线关闭已测 / setup 路径待我方复核 |
| **第二批** | 空间降噪 | 开启 | 关闭 | 参考实验性（未测） |
| **第二批** | 高光/阴影彩色抑制 | 开启 | 关闭 | 参考实验性（未测） |
| **第二批** | 肤色平滑 + R2Y 彩噪 | 开启 | 关闭 | 参考实验性（未测） |
| **第二批** | 边缘点噪滤镜 + 色彩参考边缘调整 | 开启 | 关闭 | 参考实验性（未测） |
| **第二批** | 3DNR 权重代码强制拉满 | 随 NR -5..+2 变化 | 代码路径强制最高权重 | 参考实验性（未测） |
| **独立项** | 解除 5.9K / 6K 25/30p 30 分钟时长限制 | 30 分钟硬限制（`0x1_1CF7F9B4` 线索） | 无限制（需在 UI 提示机身发热量告警） | 参考实验性（未测） |

##### P2.5.2 `REC_MGR.LMD`（录制模式单写者服务 + 额外录制格式、画幅与码率解锁）
- **架构机制**：
  - 参考 `PS_MGR.LMD` 接管共享录制格式表（MOV/MP4 菜单表、白名单、98 条 descriptor `0x1_1E6CA8D8`、459 条 master quality `0x1_1FA4ECE0` 与 `0x60` 步长 encoder mode 表），将 `LITE60.LMD` 收敛为轻量声明式模式注册；
  - 吸收 Lightbulb 运行期单元格级互斥/叠加求值（`excl` / `clashing` / `cell_value`）与下游硬件联动链（补入 [docs/121](../../docs/03-features/121-新增录制规格入口-五层表与包层.md) 作为第 6/7 层检查）：`sensor drv LUT (0x1_1EAB4C30)` → `sensor timing (0x1_1EADAC00，缺行静默回落 59.94p)` → `ISP crop` → `LV aspect` → `HEVC TILE`（高像素速率必须多 slice 防编码器 watchdog）→ `3-pipe`；
  - **全部新增自定义 `QID` / 模式状态位强制接入 Core ABI v6/v7 `Guarded-Setting`**（如 ProRes `0x01EF`/`fmt=9` 绝不允许脏留在 `eep_ow`）。
- **分批目标功能清单**：
  - **A. 第一批全画幅额外录制模式（10-bit H.265 4:2:0，取景与成片比例均修正；参考已真机实测）**：
    - `3K Open Gate`（2880×1920）：`48p`、`50/60p`；
    - `2K Open Gate`（1920×1280）：`100/120p`；
    - `3K CinemaScope`（2880×1152）：`100/120p`（约 150 Mbps，标准版与 **3-pipe** 版）；
    - `6K XPan 2.40:1 裁切`（3840×1600 / 4096×1728）：`48p`（约 93% 传感器宽度）；
    - `6K XPan 全宽 8:3`（3840×1440 / 4096×1536）：`48p`；
    - `全画幅 12-bit 读出 4K`（3840×2160）：`48p`；
    - `FHD ProRes 422 / 422 HQ` 与 `C4K 29.97p 400 Mbps All-Intra`；
    - *已知待解瑕疵项*：`Full height 4:3`（2560×1920，`48/50p`；参考存在中心 8 px 拼接条纹，定位修复后再开放）。
  - **B. 第二批实验性全画幅 / All-Intra / 画幅码率调节（参考未充分测试，逐项验证后开放）**：
    - 未测全画幅档：`6K XPan` `50/60p`（59.94p 像素率可能中断，先验 50p）、`6K XPan 5952×2304 24p`、`3K Open Gate 24p`、`3K UltraScope`（2880×960 `100/120p`）、`2K Open Gate 50/60p`；
    - 全套 **All-Intra（10-bit H.264 4:2:2）**：FHD `23.98–59.94p` 200M、FHD `100/119.88p` 400M、4K/C4K/3.3K 4:3 `23.98–29.97p` 400M、4K/C4K/3.3K 4:3 `47.95–59.94p` 600M/800M（≥600 Mbps 需 V90 卡，>720 Mbps 超 V90 标称）；
    - 画幅替换与码率/读出调节：6K CinemaScope（5952×2512）替换 5.9K、全幅宽 CinemaScope 4K `48/60p`（4096×1728 / 3840×1600）、自定义 3:2 Open Gate 分辨率（5376×3584 / 4608×3072 / 4224×2816 / 2880×1920）、Extra MOV 菜单模式（True 24p / 48p / 3.3K 60p / FHD 120p / 4K 120p）、各档码率上下调（100/150/200/300/400 Mbps）及 Sensor lab 多种 IMX410 底层读出几何。
  - **C. 显式互斥与占位规则**：
    - `REC_MGR` 在运行期自动关闭互斥组合：`6K XPan 50/60p` 互斥 `3K Open Gate 50/60p`；`CinemaScope 4K 48/60p` 互斥 `3K OG 48/50/60p` 与 `6K XPan 50/60p`；`6K CinemaScope` 互斥 `6K XPan 24p`；`Open Gate Size` 互斥 `3K OG 24p`；
    - 同名尺寸帧率文本替换原厂 4:2:2 条目防绿屏误录；`ISP_CLEAN` 画质补丁与全部录制模式正交共存。
- **显式避坑备忘（负结果复用）**：S5M2 原厂 `dfs` 与 `sdd.ko` 已被实证仅挂载双 SD 槽（`/dev/sdd0`、`/dev/sdd1`），无 USB-SSD 存储后端；因此 `REC_MGR` 明确**不尝试**“仅解锁菜单开关实现 USB-SSD 录制”。
- **验收判据**：Host 单测覆盖互斥/叠加矩阵；QEMU 冷启动与暖关机回退全过；真机实拍通过 **`ffprobe` 强断言**（实测分辨率、帧率、码率、10/12-bit、音频同步、0 丢帧）。
- **是否需重刷 L1 NAND**：**否**。

---

### P3：生态与开发效率（中长期能力建设）

#### P3.1 托管动态 DRAM 批发堆（对标 `s5_heap`，✅ 已完成 · 见 [docs/139](../../docs/02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md)）
- **已完成落地**：[`s5m2_heap.h`](s5m2_heap.h)、[`core_api.h`](core_api.h)（ABI v3）、[`core_main.c`](core_main.c) 与 [`test_plugin_arch.py`](tests/test_plugin_arch.py)；61/61 单测与 Pure-L1 QEMU 双用例闭环（`CINEA2 + LITE60 + HEAPTS` 16 MiB SMU 批发 + `HEAPFL` -77 失败回收并归还 SMU）全部通过，免重刷 L1 NAND。
- **后续延伸（按需）**：若未来重型插件突破 `16 MiB`，可扩展为多 16 MiB SMU Slab 链，并在接入录像真机实拍时回归录制/连拍与 `SMU` 并发压力测试。

#### P3.2 域服务注册表完善与在线热推送
- **进展与剩余目标**：服务发现总线第一阶段（`service_register` / `service_get`，上限 16 服务及卸载防悬空保护）已随 **ABI v7（[docs/144](../../docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)）** 落地；下一步解决扁平服务校验与开发期频繁插拔 SD 卡效率低的问题。
- **涉及文件**：`mods/sd_loader/core_api.h`、`mods/sd_loader/core_main.c`、以及相关调试链路（USB-C PTP 或 Linux Core 3 CDC-ACM）。
- **关键技术要点**：
  1. **强类型服务契约**：为 `service_register` / `service_get` 补齐 `fourcc + version + struct_size + svc_mask` 校验与引用计数，避免跨版本结构体漂移；
  2. **在线热推送**：评估在 RTOS USB PTP 路径（对标 Luminol `s5_devlink.c`）或借助已有 Linux Core 3 CDC-ACM + 跨核共享内存通道（[docs/132](../../docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）实现免拔卡直接向 Core 热推送、校验并替换运行中 `.LMD` 插件（配合 `write_guard` 约束）。
- **验收判据**：跨插件版本契约拒收负例与热卸载/热重载替换闭环通过，且卸载时自动校验无悬空消费者。
- **是否需重刷 L1 NAND**：**否**。

#### P3.3 固件版本外壳/机身分离与原厂一键回滚评估
- **目标**：评估借鉴 Luminol「刷入包外壳高版本（如 `0x0381`）过升级检查 + 机身显示低版本以便随时用官方原厂包原生刷回」机制在 S5M2 V3.7 上的可行性。
- **关键技术要点与约束**：S5M2 真机涉及 `01_loader1` 防砖桩（`loader1-optA`）、`eep_fix+0x1821A` 跳签策略位以及 `0x0380` 最低版本门禁（见 `AGENTS.md` 前提 5–6），**严禁直接降低机身版本号破坏防砖门禁或造成降级变砖风险**；该方向仅作独立专题评估，需先确认官方原厂包重刷是否会覆盖 `loader1-optA` 及如何与 [docs/131](../../docs/01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md) 救砖卡配合。

#### P3.4 Linux Core 3 极简 SD 触发桩（双系统插件协同，⏸️ 暂缓实施）
- **目标**：在不通过 RTOS 跨核硬改 Linux 用户态内存的前提下，支持未来面向 Linux Core 3（如 `psm` 远程控制、自定义 Wi-Fi/USB 服务、视频流转发、终端工具）的 SD 卡插件化扩展，同时严格维持“拔卡即 100% 原厂功能”。
- **方案（路线 2）**：
  1. **RTOS 侧保持不变**：Pure-L1 与 L2 Core 架构无需针对 Linux 做跨核侵入；
  2. **Linux 侧一次性极简只读触发钩子**：在 `rfs1` 或 `rfs2` 启动脚本（参考 [docs/132](../../docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）植入极简逻辑——等待 SD 卡挂载后检测并校验卡上入口（如 `\LUMIX\LINUX\INIT.SH` 或带签名/CRC 校验的入口脚本），存在且通过校验才执行；无卡或无入口文件时零行为直接退出，拔卡即 100% 原厂；
  3. **SD 卡热更新全量 Linux 侧插件**：后续 `mount --bind`、`ptrace`、自定义守护进程及与 RTOS L2 Core 共享内存协作等全部存放于 SD 卡热更新，免反复重刷固件。
- **当前状态与验证要求**：仅录入路线图备忘，**当前暂不实施**（优先推进 **P1.3 OSD 菜单与 P1.4 运行期安全护栏**）；未来若启用该项，需一次性重编/同步 `rfs1`/`rfs2` 镜像，并严格走完 `tools/boot_guard.py`、`tools/nand_boot_guard.py` 与完整四核冷启动（含 `S5M2_LOADER1_BOARD=1`）验证门。

#### P3.5 长期差异化探索：免电脑热加载 12-bit 机内 RAW 视频插件（`RAWREC.LMD`）
- **核心价值**：吸收 Lightbulb OS 1.8（`DIRECT_RAW_SRO_SEN_MAP` / `TAP_SPEC` / `S5RAW2_SPECS` / `SAFETY_BOUNDARIES`）的硬件旁路与编码器工程方法，并在我方 **Pure-L1 免电脑持久化** 底座上实现**插卡开机即用、换电池不掉、拔卡回原厂**的差异化机内 RAW 内录能力（独立反汇编复核并重写，严禁拷贝其 GPL-2.0 代码）。
- **前置依赖**：**P1.3**（HUD/直方图/状态控制）+ **P2.2**（T-Kernel 3 核并行任务与 OSAL 异步 SD 写入环）+ **P2.3**（机内 SDBENCH 卡速自测）+ **P3.1 多 Slab 扩展**（支持 32–76 MiB SMU 异步写缓冲与帧池）。
- **关键技术要点**：
  1. **零侵入硬件旁路（`IO_PRO` 空闲 `SRO0` 通道）**：不动原厂取景与编码主通路 `B2B0`，利用 `SRO0_P2M0/1 → SRO0_PWCH0/1`（复核基址 `SROTOP 0x16100000`、`PWCH 0x16007000`、`PRCH 0x1600F500`）采集 16-bit LE Bayer 帧，通过 `P2M` `PTRMV/H/VW/HW` 实现 3K Open Gate / 16:9 / 2.39:1 裁剪；
  2. **目标录制规格、卡速边界与落盘格式**：
     - 首要稳录档：`3K 2.39:1`（2984×1248）`23.98p`（无损单帧约 1.3 MB / ~2.7–3 bpp；30p 超卡速会跳帧）；实验档：`3K 3:2 Open Gate`（2984×1992，受 SD ~37 MB/s 持续写入上限制约约 15–22 fps）；
     - 落盘规范：单镜独立 `DATA/RAWnnn.BIN` + `.TXT` 报告 + `.LOG` 日志（支持单镜一文件或 3.5 GB 自动分段，严格不覆盖旧素材，每帧独立校验，断电最多损最后 ≤4 MiB 写单元）；
  3. **编码档位矩阵与多核实时压缩（S5RAW 2 思路独立重写）**：
     - RTOS 核 0–2 并行跑无 FP/NEON/LSE 的噪声匹配量化（误差 $\le 1\sigma$ 防暗部拉亮断层）+ Block Rice 编码 + 32 MiB 异步 SD 写入环（由 OSAL 线程落盘）；
     - 档位设计：`12-bit lossless AUTO`（默认无损，SD 环将满时单帧降级 HQ 保不丢帧并计数）、`12-bit lossless`（纯无损，短镜高速卡用）、`AUTO HQ / AUTO STD`（噪声匹配动态降档）、以及固定压缩档 `HQ / STD / CMP / V30`；
  4. **阶梯式安全探针门（强制先验后写）**：严格按「Step 0 只读 `PWCH/PRCH/P2M` 快照 → Step 1 `PWF` 被动单帧拷贝与 `dc ivac` 验图 → Step 2 空闲通道（`PWCHTRG=0`）寄存器验写与恢复 → Step 3 最小活跃流单帧接管 → Step 4 持续旁路与音频同步」逐阶推进；遇到 `PWEF/PWXF`、写超时 >100 ms、预览花屏或热告警立即触发 Stop 条件并自动还原寄存器；
  5. **机内 HUD、拍摄联动与离线 CinemaDNG 工具链**：
     - 6 项可开关实时 HUD（时间码 `HH:MM:SS:FF`、录写文件名、L/R 音频电平、16-bin RAW 直方图、fps/MBps/编码 ms 遥测、裁切画幅参考线）；
     - 开录自动读取机身 ISO（支持手动覆盖）、REC 键起停（配 P1.3 一键学习）、机内 SDBENCH 标定卡速阈值、同步采集 4ch 音频；
     - 上位机提供离线回放与批量 **CinemaDNG** 导出器（无损 LJ92 / 无压缩 12/16-bit、去 banding、无低通 bin 读出抗锯齿选项、真实时间码/ISO/白平衡与音画同步，直出 DaVinci Resolve）。
- **验收判据**：Host 编解码器实现无损/近无损 byte-exact 往返与模糊截断测试；实机逐阶通过 Step 0–4 安全门，生成可经离线转换器在 DaVinci Resolve 正常解码、黑电平/白平衡/音画同步与零未标注丢帧的 DNG 序列；暖关机/拔卡 100% 回归原厂。
- **是否需重刷 L1 NAND**：**否**。

---

## 4. 不可破坏的架构不变量与验收门禁

无论推进到 P0–P3 哪一阶段，以下红线长期有效：

1. **L1 极简与最小入侵铁律 + L1 合并升级纪律**：业务功能永远不下沉到 L1；L1 绝不改动 `05_program`、`07_postboot1`、`26_osdover`、`27_osddata`、`boot/loader1~3/storage`（`01_loader1` 仅允许同版本 `loader1-optA`）。**严禁为单个小需求反复重刷 L1 NAND**：所有确需修改 `loader.c` 的需求（如 P2.1 双卡槽回退）统一积攒为一次规划好的 L1 v2 合并发布，其余演进全部只改 SD 卡侧 L2 Core 与工具链。
2. **代码与大块数据严格物理分离**：可执行插件代码**只**运行于已实证无 `PXN` 的 Tier-2 连续 RWX 代码池（可按需向 `0x102BE0000..0x1036FFFFF` 原地扩池，搭配 `06` 勘误洞放 16 B 远跳桩）；大块运行期数据与临时缓冲按需走 P3.1 SMU `16 MiB` 托管堆（纯 RW 数据语义，**不在 SMU 堆执行代码**）。
3. **ASCII 8.3 大写路径铁律**：尽管 64 GiB exFAT 实测可兼容 `.LMOD`，但 FAT32 下非 8.3 路径会被 RTOS DFS 解析器以 `0xA402` 直接拒收；所有 SD 卡常驻文件（`S5M2DK.LMD`、`LIST.TXT`、`UD_A.BIN`、`UD_B.BIN`、`*.LMD`）必须严格遵守 **ASCII 8.3 大写**。
4. **默认零 FP / SIMD / LSE 指令审计**：L1、L2 Core 与 L3 插件必须通过 `tools/packaging/build_lmod.py` 的指令和符号审计。仅 [L1 挂载入口](../../docs/02-plugin-arch/151-L1挂载互斥与Phase-2重入.md) 允许四条固定位置与编码的 ARMv8.0 同步指令。
5. **融合构建零字节冲突**：每次改动 `mods/sd_loader/` 都必须通过 `python3 mods/build.py --features all`（`compose_mods()` 逐字节冲突检测）与 `python3 -m unittest mods/test_mods.py tools/test_boot_guard.py mods.sd_loader.test_sd_loader`。
6. **QEMU 四道验证门全回归**：涉及底座或加载链路改动时，必须按 `AGENTS.md` 执行完整闭环：`tools/boot_guard.py` 打包闸门 → 官方安装器菜单刷入 → `tools/nand_boot_guard.py` 刷后引导链复核 → 冷启动全功能矩阵（含多插件、无卡原厂对照与 `Playback` 安全键熔断）+ 截图自证。
7. **外部参考许可证隔离、独立复核与受保护设置强制门禁**：
   - GPL-2.0-or-later 项目（如 `LoredCast/lightbulb`）严禁直接拷贝源码；其所有寄存器、地址、偏移与机制仅作研究线索，必须在本仓库固件反汇编与 Host/QEMU/真机证据门下独立复核并重写（注意 flash 偏移相对 `boot` 分区起点，换算 NAND 逻辑偏移须 `+0x20000`）；
   - 凡引入自定义菜单 ID / 录制规格 / 照片风格 / 持久化状态位的 L3 插件，**强制**接入 Core ABI v6/v7 `Guarded-Setting`（`register_guarded_setting` + `guarded_setting_sync` + `PRE_FLUSH` 原厂回落，见 [docs/142](../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)），严禁将脏设置遗留在机内 `eep_ow`/`eep_fix`。
