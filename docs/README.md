# 文档分类索引（`docs/`）

> 所有编号研究记录保留原文件名并按主题归入 `01-specs/` – `07-references/`；可视化字节/菜单图谱位于 [`visual/`](visual/README.md)；固件与插件发布台账见 [`RELEASES.md`](RELEASES.md)。

## 快速入口

- [LUTPLUS 虚拟列表与机内 .cube 解析](../mods/plugins/lut_plus/README.md)
- [八个功能插件的机内入口、依赖和验证等级](../mods/README.md#插件索引)

- **交互图谱**：[S5M2 V3.7 全工作流字节级图谱](visual/S5M2_V37_全工作流图谱.html) · [菜单设计说明](visual/菜单设计说明.html)
- **发布台账**：[RELEASES.md](RELEASES.md) · [manifest.json](releases/manifest.json)
- **现行核心规范**：[103 可刷入固件包制作与验证规范](01-specs/103-可刷入固件包制作与验证规范.md) · [127 启动链保护](01-specs/127-启动链保护-刷入后不得覆盖引导分区.md) · [131 两文件 SD 救砖卡](01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md) · [142 插件开发标准与受保护设置](01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)

## 一、现行规范与安全标准（[`01-specs/`](01-specs/README.md)）

- [103-可刷入固件包制作与验证规范.md](01-specs/103-可刷入固件包制作与验证规范.md) — 103 · 可刷入固件包的制作与验证规范
- [127-启动链保护-刷入后不得覆盖引导分区.md](01-specs/127-启动链保护-刷入后不得覆盖引导分区.md) — 127 · 启动链保护：改动分区不得覆盖开机引导分区（第 8 条铁律）
- [131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md](01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md) — 两文件 SD 救砖卡：`/SD.DAT` + 固件 `.BIN` 实现与验证
- [132-外部V5吸收-加固桩与跳签及ACM调试工具.md](01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md) — 外部 V5 方案吸收：87 指令加固桩、双基线跳签与 USB CDC-ACM 调试补丁
- [133-固件可用空间账本与rfs2安全扩容规范.md](01-specs/133-固件可用空间账本与rfs2安全扩容规范.md) — S5M2 V3.7 固件可用空间账本与 `rfs2` 安全扩容规范
- [142-S5M2插件开发标准与受保护设置自动记忆回退规范.md](01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md) — 142 - S5M2 插件开发标准与受保护设置自动记忆回退规范（Core ABI v6）
- [146-QEMU模拟器与真机差异清单及修复路线.md](01-specs/146-QEMU模拟器与真机差异清单及修复路线.md) — docs/146 — QEMU 模拟器与真机差异清单及修复路线

## 二、L1-L3 插件化架构与核心插件（[`02-plugin-arch/`](02-plugin-arch/README.md)）

- [134-RTOS微加载器-SD卡LMOD热加载方案设计.md](02-plugin-arch/134-RTOS微加载器-SD卡LMOD热加载方案设计.md) — 134 · RTOS 持久微加载器：SD 卡 `.LMOD` 热加载方案设计（方案 A）
- [135-RTOS微加载器-sd_loader落地与QEMU验证.md](02-plugin-arch/135-RTOS微加载器-sd_loader落地与QEMU验证.md) — 135 · RTOS 微加载器 `sd_loader` 落地与 QEMU 验证
- [136-RTOS微加载器交接-2026-12-08.md](02-plugin-arch/136-RTOS微加载器交接-2026-12-08.md) — 136 · RTOS 微加载器 `sd_loader` 交接（2026-12-08）
- [137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md](02-plugin-arch/137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md) — 137 · S5M2 插件化架构设计：借鉴 Luminol 三层解耦与 MP4 Lite 4K60 示例
- [138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md](02-plugin-arch/138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md) — 138 · CineLike A2 插件化：`CINEA2.LMD` 与纯 L1 双插件闭环验证
- [139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md](02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md) — 139 · S5M2 V3.7 RTOS 官方 DRAM 批发堆（SMU 逆向与托管堆实现）
- [140-暖关机自清理与LMODv2零基址重定位实现.md](02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md) — 140 · S5M2 V3.7 暖关机自清理（P0.1）与 LMOD v2 零基址重定位代码池（P1.1）
- [141-AArch64链式动态Hook引擎与勘误洞分配器实现.md](02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md) — 141 · S5M2 V3.7 AArch64 链式动态 Hook 引擎与 `06` 勘误洞分配器（P1.2）
- [143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md](02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md) — 143 · S1M2E ARRI LogC3 色彩管线定位与 S5M2 L3 插件化移植（`LOGC3.LMD`）
- [144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md](02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md) — 144 · S5M2 插件基础设施 ABI v7 与 `PS_MGR` 照片格调单写者服务重构
- [145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md](02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md) — 145 · 机内 OSD、原生 Fn、Core ABI v9 选项列表与 ISP Clean
- [148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md](02-plugin-arch/148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md) — 148 · `PS_MGR` 与 A2 / LogC3 深度 ISP 审计及修复记录
- [149-闪光灯提速插件FLSHFST交接-2026-12-12.md](02-plugin-arch/149-闪光灯提速插件FLSHFST交接-2026-12-12.md) — 149 · 闪光灯提速插件 `FLSHFST.LMD` 交接（2026-12-12）
- [150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md](02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) — 150 · Lumen 四分类机内菜单、双主题无彩色高亮、Core ABI v11 通用分类挂载与 QEMU 验证
- [151-L1挂载互斥与Phase-2重入.md](02-plugin-arch/151-L1挂载互斥与Phase-2重入.md) — 151 · L1 挂载互斥与 Phase-2 重入、驻留 Core 保护和失败重试
- [152-S5M2双卡安全格式化与DFS任务验证.md](02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md) — 152 · 双卡安全格式化、DFS 任务与 FAT32 / exFAT 混插及原厂格式化回读

## 三、相机功能逆向与录制/色彩研究（[`03-features/`](03-features/README.md)）

- [08-mp4lite-4k60调查.md](03-features/08-mp4lite-4k60调查.md) — 08 · MP4(Lite) 4K60 解锁调查
- [11-S9与S5M2固件对比.md](03-features/11-S9与S5M2固件对比.md) — 11 · S9 V2.1 与 S5M2 V3.7 固件包对比（首次实测）
- [20-快门音免密钥突破.md](03-features/20-快门音免密钥突破.md) — 20 · 快门音免密钥修改突破（RAM 运行时重定向路线首个落地证明）
- [31-S5M2换音效可行性.md](03-features/31-S5M2换音效可行性.md) — S5M2 V3.7 快门音资源表、48/96 kHz PCM 与 SHUTTER 文件选择页面
- [32-MP4Lite-4K60解锁可行性.md](03-features/32-MP4Lite-4K60解锁可行性.md) — 28 · 给 S5M2 解锁「MP4(Lite) 4K60p」：可行性与路径
- [44-从相机提取二进制与格式表.md](03-features/44-从相机提取二进制与格式表.md) — 44 · 从相机提取二进制（首次成功）与录像格式表
- [45-格式表运行时改写的三个负结果.md](03-features/45-格式表运行时改写的三个负结果.md) — 45 · 在运行时改写格式表：三个负结果
- [46-菜单定义XML.md](03-features/46-菜单定义XML.md) — 46 · 相机菜单全定义（`MC8223X_allmenu.xml`）
- [53-型号判定与X功能解锁链.md](03-features/53-型号判定与X功能解锁链.md) — 53 · 型号判定链 —— S5M2 与 S5M2X 的差别在哪
- [66-格式门控机制与绕过路径.md](03-features/66-格式门控机制与绕过路径.md) — 57 · 录像格式门控的真实机制与绕过路径
- [68-总汇总-格式门控与能力边界.md](03-features/68-总汇总-格式门控与能力边界.md) — 68 · 总汇总：格式门控机制与相机能力边界
- [82-RTOS录制模式表结构分析.md](03-features/82-RTOS录制模式表结构分析.md) — 82 · 自力更生：RTOS 录制模式表结构分析
- [97-S5M2X对比与USB-C外录解锁评估.md](03-features/97-S5M2X对比与USB-C外录解锁评估.md) — 97 · S5M2X 与 S5M2 的真实差异，以及 USB-C 外录能不能解锁
- [102-重建固件添加4K60-MP4Lite.md](03-features/102-重建固件添加4K60-MP4Lite.md) — 102 · 重建固件（S5M2 + S9 的 4K60 MP4 Lite）与刷入验证
- [104-S9-V20到V21新增录制格式.md](03-features/104-S9-V20到V21新增录制格式.md) — 104 · S9 V2.0 → V2.1 新增录制格式的完整差分（移植到 S5M2 的配方）
- [105-S9V21格式移植结构还原.md](03-features/105-S9V21格式移植结构还原.md) — 105 · S9 V2.1 加格式的完整结构还原（与 S5M2 移植条件）
- [106-MP4Lite-4K60-APSC-落地记录.md](03-features/106-MP4Lite-4K60-APSC-落地记录.md) — 106 · MP4 Lite / APS-C / 4K 59.94p / 50Mbps 落地记录
- [107-MP4Lite-4K60-50M-S9规格实现.md](03-features/107-MP4Lite-4K60-50M-S9规格实现.md) — 107 · 新增「MP4 Lite / APS-C / 4K59.94p / 10bit / 50Mbps」= S9 那条
- [109-MP4Lite-4K60-可刷包与模拟器刷入.md](03-features/109-MP4Lite-4K60-可刷包与模拟器刷入.md) — 109 · MP4 Lite 4K60 可刷包：一键构建与模拟器刷入记录
- [113-取景器状态行排查.md](03-features/113-取景器状态行排查.md) — 113 · 取景器状态行不跟随新档位：排查记录
- [114-PSM侧4K60格式调查.md](03-features/114-PSM侧4K60格式调查.md) — 114 · S5M2 的 PSM 侧 4K60 格式调查
- [115-真机验收操作单-4K60-MP4Lite.md](03-features/115-真机验收操作单-4K60-MP4Lite.md) — 115 · 真机验收操作单：MP4(Lite) 4K60
- [121-新增录制规格入口-五层表与包层.md](03-features/121-新增录制规格入口-五层表与包层.md) — 121 · 给原厂固件新增一个录制规格入口：五层表 + 包层（整理）
- [122-取景器状态行根因-OSD双表.md](03-features/122-取景器状态行根因-OSD双表.md) — 122 · 取景器状态行为何仍显示 `3.8K / 29.97p`：OSD 的两张独立映射表
- [123-回放信息页缺项与修复.md](03-features/123-回放信息页缺项与修复.md) — 123 · 回放 DISP 信息页：新档位“画幅 / 格式 / 质量”空白
- [124-S5M2-CineLike-A2-调查与首版.md](03-features/124-S5M2-CineLike-A2-调查与首版.md) — 124 · S5M2 增加 CineLike A2：调查与首版（未完成）
- [125-S1M2E-CineLike-A2-色彩管线.md](03-features/125-S1M2E-CineLike-A2-色彩管线.md) — 125 · S1M2E 的 CineLike A2 色彩管线（R2Y 3D LUT + 色调曲线）
- [126-S5M2-A2移植-测法与载荷格式.md](03-features/126-S5M2-A2移植-测法与载荷格式.md) — 126 · 向 S5M2 移植 CineLike A2：模拟器测法与 RTOS 载荷格式（阶段性）
- [129-A2移植交接-2026-12-07.md](03-features/129-A2移植交接-2026-12-07.md) — 129 · S5M2 CineLike A2 移植交接（2026-12-07）
- [130-融合固件-CineLikeA2与MP4Lite4K60.md](03-features/130-融合固件-CineLikeA2与MP4Lite4K60.md) — 130 · S5M2 V3.7 融合固件：CineLike A2 + MP4 Lite 4K 59.94p

## 四、固件容器、加解密、验签与救砖（[`04-firmware-crypto/`](04-firmware-crypto/README.md)）

- [02-固件格式与加密.md](04-firmware-crypto/02-固件格式与加密.md) — 02 · 固件格式与加密
- [14-SD卡加载路径源码证据.md](04-firmware-crypto/14-SD卡加载路径源码证据.md) — 14 · 「从 SD 卡加载代码」这条路的源码级证据（S5M2 官方 GPL 树实测）
- [15-CAMSET设置备份格式初查.md](04-firmware-crypto/15-CAMSET设置备份格式初查.md) — 15 · `CAMSET01.DAT` 相机设置备份格式初查（S5M2 实测样本）
- [17-EOSHD卡自启机制推断.md](04-firmware-crypto/17-EOSHD卡自启机制推断.md) — 17 · EOSHD「USB 激活 → 卡自启」机制推断（RAM detour 模型）
- [19-SD卡启动六条件分解.md](04-firmware-crypto/19-SD卡启动六条件分解.md) — 19 · 「从 SD 卡启动」的六条件分解（Codex gpt-6.2-sol 审计）
- [21-dc-s5固件包明文恢复外部报告与复核.md](04-firmware-crypto/21-dc-s5固件包明文恢复外部报告与复核.md) — 21 · DC-S5 固件包载荷明文恢复：外部报告记录与本仓库独立复核
- [25-u-boot源码本地编译实证.md](04-firmware-crypto/25-u-boot源码本地编译实证.md) — 25 · 官方 GPL u-boot 树本地编译实证
- [26-S5M2固件解密路线.md](04-firmware-crypto/26-S5M2固件解密路线.md) — 22 · 承接 DC-S5：DC-S5M2 升级包载荷明文恢复路线
- [28-同族研究对照与5轮AES.md](04-firmware-crypto/28-同族研究对照与5轮AES.md) — 24 · 同族研究对照：S9「Magic Lumix」与 GM1/GM5/GX9，以及 5 轮 AES 这个坑
- [33-S5M2更新链路验签实测.md](04-firmware-crypto/33-S5M2更新链路验签实测.md) — 29 · S5M2 更新链路是否强制验签：真机实测
- [35-USB固件更新协议.md](04-firmware-crypto/35-USB固件更新协议.md) — 31 · 从 LUMIX Tether 逆向 USB 固件更新协议
- [40-EEPROM与ROM_BACKUP.md](04-firmware-crypto/40-EEPROM与ROM_BACKUP.md) — 40 · ROM BACKUP 菜单与 EEPROM 结构
- [47-rfs1启动链与SD卡结论.md](04-firmware-crypto/47-rfs1启动链与SD卡结论.md) — 47 · rfs1 启动链还原 —— 以及「为什么不能从 SD 启动」
- [47-rfs1完整镜像分析.md](04-firmware-crypto/47-rfs1完整镜像分析.md) — 47 · rfs1 完整镜像分析（3,541,669 B 全量）
- [58-BootROM完整dump.md](04-firmware-crypto/58-BootROM完整dump.md) — 58 · Boot ROM 完整 dump：不止 64 KiB，有效内容到 `0x1566C`
- [59-BootROM-G9M2对比.md](04-firmware-crypto/59-BootROM-G9M2对比.md) — 59 · G9M2 与 S5M2 Boot ROM 对比：同一 128 KiB 框架，14.3% 差异，22 KB 共享代码段
- [60-BootROM共享段与payload.md](04-firmware-crypto/60-BootROM共享段与payload.md) — 60 · Boot ROM 共享段与 `0xD400` payload：A 线负结果
- [75-BootROM的SD启动路径.md](04-firmware-crypto/75-BootROM的SD启动路径.md) — 75 · BootROM 里有 SD 启动路径（`SD.DAT` / `SDRAM.PAR`）
- [79-固件解密密钥获取与验证.md](04-firmware-crypto/79-固件解密密钥获取与验证.md) — 79 · S5M2 固件解密密钥 —— 获取与验证
- [80-固件与DRAM的对应关系.md](04-firmware-crypto/80-固件与DRAM的对应关系.md) — 80 · 固件内容与 DRAM 的对应关系
- [84-完整启动链与内核位置.md](04-firmware-crypto/84-完整启动链与内核位置.md) — 84 · S5M2 完整启动链与内核的确切位置
- [98-原版SD升级与loader1装载.md](04-firmware-crypto/98-原版SD升级与loader1装载.md) — S5M2 V3.7 原版 SD 卡升级与 loader1 装载调查
- [99-升级验签的DRAM改写点.md](04-firmware-crypto/99-升级验签的DRAM改写点.md) — 99 · 用 DRAM 改写绕过升级验签 —— 可行性与三个开关
- [100-RAM-only功能补丁路线.md](04-firmware-crypto/100-RAM-only功能补丁路线.md) — 100 · RAM-only 功能补丁路线（LumiMod 范式移植到 S5M2）
- [101-密钥记录-S9.md](04-firmware-crypto/101-密钥记录-S9.md) — 101 · 密钥记录：DC-S9 固件载荷密钥
- [108-固件反编译可行性与首轮实测.md](04-firmware-crypto/108-固件反编译可行性与首轮实测.md) — 108 · 固件反编译：可行性与首轮实测（S5M2 V3.7）
- [110-真机免拆机跳签与方案A防砖手册-外部记录.md](04-firmware-crypto/110-真机免拆机跳签与方案A防砖手册-外部记录.md) — 110 · 真机免拆机跳签刷盘与方案 A 防砖手册（外部记录）
- [111-冷启动救砖与整套系统SD启动总报告-外部记录.md](04-firmware-crypto/111-冷启动救砖与整套系统SD启动总报告-外部记录.md) — 111 · 冷启动救砖与整套系统 SD 启动总报告（外部记录）
- [112-S9固件反编译.md](04-firmware-crypto/112-S9固件反编译.md) — 112 · S9 固件反编译（V2.1 实测）
- [116-密钥记录-S1M2E.md](04-firmware-crypto/116-密钥记录-S1M2E.md) — 116 · 密钥记录：S1M2E 固件载荷密钥
- [117-S1M2E固件反编译.md](04-firmware-crypto/117-S1M2E固件反编译.md) — 117 · S1M2E 固件反编译（V1.5 实测）与三机型对照
- [118-固件全量解密导出-工具与验证.md](04-firmware-crypto/118-固件全量解密导出-工具与验证.md) — 118 · 固件全量解密导出：工具与交叉验证
- [119-模拟器刷第三方optA包-打桩验证.md](04-firmware-crypto/119-模拟器刷第三方optA包-打桩验证.md) — 119 · 模拟器刷第三方 `S5M2_V380_optA_eep1.bin`：打桩（loader1-optA + eep_fix=1）验证
- [120-复核-模拟器刷自制包卡住不是基底不匹配.md](04-firmware-crypto/120-复核-模拟器刷自制包卡住不是基底不匹配.md) — 120 · 复核：模拟器刷自制包「卡住」不是基底不匹配

## 五、RTOS / Linux 运行时、内存与硬件外设（[`05-runtime-hw/`](05-runtime-hw/README.md)）

- [03-运行时架构.md](05-runtime-hw/03-运行时架构.md) — 03 · 运行时架构（这条路的关键）
- [04-内核漏洞清单.md](05-runtime-hw/04-内核漏洞清单.md) — 04 · 内核漏洞清单（FunctionFS 越界读写）
- [05-服务菜单与EEPROM.md](05-runtime-hw/05-服务菜单与EEPROM.md) — 05 · 服务菜单与 EEPROM 导出（最现实的一条路）
- [27-服务模式实证与读原语.md](05-runtime-hw/27-服务模式实证与读原语.md) — 23 · S5M2 服务模式实证：`04DA:2370` 与读原语（真机，2026-11-22）
- [29-服务固件反汇编.md](05-runtime-hw/29-服务固件反汇编.md) — 25 · 服务固件反汇编：dispatcher、handler 表与"运行时在 DRAM"的结论
- [30-Lumix_Tool对照与正确帧格式.md](05-runtime-hw/30-Lumix_Tool对照与正确帧格式.md) — 26 · `USER-HFC/Lumix_Tool`（DC-S5）对照：正确的服务帧格式与免密钥路线
- [34-厂商PTP协议从APK还原.md](05-runtime-hw/34-厂商PTP协议从APK还原.md) — 30 · 从 LUMIX Flow APK 还原松下厂商 PTP 协议
- [36-反编译全局扫描.md](05-runtime-hw/36-反编译全局扫描.md) — 32 · 三款官方 App 反编译全局扫描（线索地图）
- [37-内存地图与首次有依据的RAM读取.md](05-runtime-hw/37-内存地图与首次有依据的RAM读取.md) — 37 · 官方内存地图 × 首次"有依据"的 RAM 读取
- [38-RootFS文件清单.md](05-runtime-hw/38-RootFS文件清单.md) — 38 · S5M2 rootfs 文件清单（从 RAM 直接读出）
- [39-DRAM写原语.md](05-runtime-hw/39-DRAM写原语.md) — 39 · DRAM 写原语（`0x76` 索引半字写）—— 本轮最重要的突破
- [41-蓝牙配对与WiFi凭据协议.md](05-runtime-hw/41-蓝牙配对与WiFi凭据协议.md) — 41 · 蓝牙配对与 Wi-Fi 凭据下发协议
- [42-WiFi-HTTP通道与Bridge.md](05-runtime-hw/42-WiFi-HTTP通道与Bridge.md) — 41 · 相机 Wi-Fi HTTP 控制通道（ESP32 桥接）
- [43-0x75持续读取与自动恢复.md](05-runtime-hw/43-0x75持续读取与自动恢复.md) — 43 · `0x75` 持续读取与自动恢复（推翻「读取配额」结论）
- [48-IPCU共享内存描述符.md](05-runtime-hw/48-IPCU共享内存描述符.md) — 48 · IPCU 共享内存描述符（相机自述，权威）
- [49-服务模式读写协议.md](05-runtime-hw/49-服务模式读写协议.md) — 49 · 服务模式读写协议（0x75 读 / 0x76 写）
- [50-rfs1新发现-PVC平台库与设备服务.md](05-runtime-hw/50-rfs1新发现-PVC平台库与设备服务.md) — 50 · rfs1 深挖：PVC 平台库、设备服务、以及「cache safe」的确切实现
- [52-S5M2绝对地址空间打通.md](05-runtime-hw/52-S5M2绝对地址空间打通.md) — 52 · S5M2 的 0x9B / 0x5C 打通 —— 两套地址空间
- [55-0x5C可达范围实测.md](05-runtime-hw/55-0x5C可达范围实测.md) — 55 · `0x5C` 可达范围的实测结论
- [56-DRAM写后真断电实测.md](05-runtime-hw/56-DRAM写后真断电实测.md) — 56 · DRAM 写后真断电实测：拔电池 = 回原厂（Step 0）
- [57-服务固件live表负结果.md](05-runtime-hw/57-服务固件live表负结果.md) — 57 · 服务固件 live 表负结果：`0x4_084004B0` 不是运行态表
- [62-交接复核与严格读工具.md](05-runtime-hw/62-交接复核与严格读工具.md) — 62 · docs/61 交接复核：严格读工具、RTOS 锚点与 BootROM 描述符
- [63-阶段B准备.md](05-runtime-hw/63-阶段B准备.md) — 63 · 阶段 B 准备：12 个 `bl H` 可达性 + 白名单写工具
- [64-宿主RCE静态与Harness.md](05-runtime-hw/64-宿主RCE静态与Harness.md) — 64 · 宿主进程 RCE：静态 map 与 PTP raw harness
- [65-RTOS世界固件定位.md](05-runtime-hw/65-RTOS世界固件定位.md) — 56 · RTOS 世界固件定位（DRAM 跨重启比对）
- [67-地址空间安全清单.md](05-runtime-hw/67-地址空间安全清单.md) — 67 · 地址空间安全清单（实测）
- [69-内核重定位地址与0x9C写入确认.md](05-runtime-hw/69-内核重定位地址与0x9C写入确认.md) — 69 · 内核重定位地址 + `0x9C` 写入能力确认
- [70-服务模式协议在SPL里.md](05-runtime-hw/70-服务模式协议在SPL里.md) — 70 · 服务模式协议的实现位置（重大发现）
- [71-0x9C写入的能力边界.md](05-runtime-hw/71-0x9C写入的能力边界.md) — 71 · `0x9C` 写入的能力边界（实测）
- [73-0x76写入对RTOS可见-实测.md](05-runtime-hw/73-0x76写入对RTOS可见-实测.md) — 73 · `0x76` 的写入对 RTOS 是可见的（实测推翻核心怀疑）
- [74-RTOS模块分布图.md](05-runtime-hw/74-RTOS模块分布图.md) — 74 · RTOS 那 66 MB 的模块分布（采样实测）
- [75-RTOS续读工具与目标.md](05-runtime-hw/75-RTOS续读工具与目标.md) — 75 · RTOS 续读：严格可恢复 0x75 工具与目标
- [76-EL3代码执行-S5M2专用地址.md](05-runtime-hw/76-EL3代码执行-S5M2专用地址.md) — 76 · EL3 代码执行 —— S5M2 专用地址与完整补丁
- [76-band3复现与SDHCI地址不匹配.md](05-runtime-hw/76-band3复现与SDHCI地址不匹配.md) — 76 · band3 复现：对方的 SDHCI 地址与本机固件不匹配
- [77-EL3执行成功-实测记录.md](05-runtime-hw/77-EL3执行成功-实测记录.md) — 77 · EL3 代码执行成功 —— S5M2 实测记录
- [77-RTOS分区清单与dump覆盖.md](05-runtime-hw/77-RTOS分区清单与dump覆盖.md) — 77 · RTOS 分区清单与 dump 覆盖
- [78-EL3直接读36位DRAM-成功.md](05-runtime-hw/78-EL3直接读36位DRAM-成功.md) — 78 · EL3 直接读 36 位 DRAM —— 成功验证
- [85-多段SRAM写入事故与安全边界.md](05-runtime-hw/85-多段SRAM写入事故与安全边界.md) — 85 · 多段 SRAM 写入事故与安全边界
- [86-stager在S5M2上验证成功.md](05-runtime-hw/86-stager在S5M2上验证成功.md) — 86 · stage 2c stager 在 S5M2 上验证成功
- [87-内核dump成功.md](05-runtime-hw/87-内核dump成功.md) — 87 · S5M2 内核 dump 成功（stage 2c + 0x5C）
- [90-RTOS镜像定位与提取.md](05-runtime-hw/90-RTOS镜像定位与提取.md) — 90 · RTOS 镜像定位与提取
- [94-显示控制器定位.md](05-runtime-hw/94-显示控制器定位.md) — 94 · 显示控制器定位（真机取证）

## 六、QEMU 模拟器专题（[`06-emulator/`](06-emulator/README.md)）

- [16-QEMU与函数级仿真可行性.md](06-emulator/16-QEMU与函数级仿真可行性.md) — 16 · 「QEMU 跑固件」可行性：整机不行，函数级已跑通（2026-11-19 实测）
- [83-S5M2模拟器平台搭建.md](06-emulator/83-S5M2模拟器平台搭建.md) — 83 · S5M2 模拟器平台搭建（QEMU aarch64）
- [88-模拟器定位到memblock根因.md](06-emulator/88-模拟器定位到memblock根因.md) — 88 · 模拟器：内核启动失败根因锁定为 `memblock.current_limit == 0`
- [89-模拟器启动真实固件成功.md](06-emulator/89-模拟器启动真实固件成功.md) — 89 · 模拟器启动真实固件成功（内核 → rootfs → userspace）
- [91-可视化界面.md](06-emulator/91-可视化界面.md) — 91 · 可视化界面（帧缓冲设备）
- [92-补丁注入与观察.md](06-emulator/92-补丁注入与观察.md) — 92 · 补丁注入与观察
- [93-模拟器平台完工总结.md](06-emulator/93-模拟器平台完工总结.md) — 93 · S5M2 QEMU 模拟器平台 —— 完工总结
- [95-模拟器交付报告.md](06-emulator/95-模拟器交付报告.md) — S5M2 模拟器 —— 交付报告

## 七、生态调研、外部对照与阶段交接（[`07-references/`](07-references/README.md)）

- [01-github生态.md](07-references/01-github生态.md) — 01 · GitHub 研究生态
- [06-路线评估与风险.md](07-references/06-路线评估与风险.md) — 06 · 路线评估与风险
- [07-来源与哈希.md](07-references/07-来源与哈希.md) — 07 · 来源与哈希（可复现）
- [09-eoshd逆向路线.md](07-references/09-eoshd逆向路线.md) — 09 · EOSHD（Andrew Reid）逆向路线全梳理
- [10-s5m2自定义固件路线.md](07-references/10-s5m2自定义固件路线.md) — 10 · 按 EOSHD 路线逆向 S5M2：可行性与分步做法
- [12-从显示到功能的能力阶梯.md](07-references/12-从显示到功能的能力阶梯.md) — 12 · 从「能画字」到「能改功能」——能力阶梯与 S5M2 落地路径
- [13-dc-s5成果对照.md](07-references/13-dc-s5成果对照.md) — 13 · 外部成果对照：`yis2014/Lumix_S5`（原代 DC-S5）逆向路径与本机迁移裁决
- [18-Codex评审结论.md](07-references/18-Codex评审结论.md) — 18 · 第三方模型评审结论（Codex CLI / gpt-6.2-sol，2026-11-19）
- [22-EOSHD帖子回看-2026-11-27.md](07-references/22-EOSHD帖子回看-2026-11-27.md) — 22 · EOSHD 主帖回看（窗口 2026-11-19 → 11-27）
- [23-S5-Unlocker公开实现对照与S5M2迁移评估.md](07-references/23-S5-Unlocker公开实现对照与S5M2迁移评估.md) — 23 · S5 Unlocker 公开实现对照 × S5M2 迁移评估
- [24-第三方索引复核-LRumors全表.md](07-references/24-第三方索引复核-LRumors全表.md) — 24 · 第三方索引复核：L-Rumors「Sigma 与 Panasonic 项目全表」
- [51-公开S5解锁器的完整机制.md](07-references/51-公开S5解锁器的完整机制.md) — 51 · 公开 S5 Unlocker 的完整机制 —— 我们缺的到底是什么
- [54-阶段性总结-2026-11-29.md](07-references/54-阶段性总结-2026-11-29.md) — 54 · 阶段性总结（2026-11-29）
- [61-自定义固件与Detour研究交接.md](07-references/61-自定义固件与Detour研究交接.md) — 61 · 自定义固件与 Detour 研究交接：候选点、纠偏与分阶段实验
- [72-最终汇总-能力矩阵与未解之谜.md](07-references/72-最终汇总-能力矩阵与未解之谜.md) — 72 · 最终汇总：能力矩阵与未解之谜
- [81-参考S5改造项目的技术路线.md](07-references/81-参考S5改造项目的技术路线.md) — 81 · 参考 `lumix-s5-all-in-one` 的技术路线
- [96-交接文档.md](07-references/96-交接文档.md) — S5M2 模拟器项目 · 交接文档
- [128-外部项目Lightbulb评估与可借鉴点.md](07-references/128-外部项目Lightbulb评估与可借鉴点.md) — 128 · 外部项目 Lightbulb 评估：哪些工程方法值得借鉴


## 其他辅助目录

- [`visual/`](visual/README.md) — S5M2 V3.7 全工作流交互图谱与菜单说明
- [`evidence/`](evidence/README.md) — 模拟器与真机验证截图、日志与回读证据
