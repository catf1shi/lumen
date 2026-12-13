# L1-L3 插件化架构与核心插件（`02-plugin-arch/`）

[← 返回文档总目录](../README.md) · [插件使用说明与加载顺序](../../mods/README.md#插件索引)

包含 RTOS 微加载器 `sd_loader`、SMU 托管堆、LMOD v2 重定位、动态 Hook 引擎、Core ABI v11 四分类挂载、独立子页、双主题、原生 Fn 与 PS_MGR 实证。

[LUTPLUS 原始 .cube、虚拟列表、原厂界面与独立记忆实验](../../mods/plugins/lut_plus/README.md)

## 文档列表

- [134-RTOS微加载器-SD卡LMOD热加载方案设计.md](134-RTOS微加载器-SD卡LMOD热加载方案设计.md) — 134 · RTOS 持久微加载器：SD 卡 `.LMOD` 热加载方案设计（方案 A）
- [135-RTOS微加载器-sd_loader落地与QEMU验证.md](135-RTOS微加载器-sd_loader落地与QEMU验证.md) — 135 · RTOS 微加载器 `sd_loader` 落地与 QEMU 验证
- [136-RTOS微加载器交接-2026-12-08.md](136-RTOS微加载器交接-2026-12-08.md) — 136 · RTOS 微加载器 `sd_loader` 交接（2026-12-08）
- [137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md](137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md) — 137 · S5M2 插件化架构设计：借鉴 Luminol 三层解耦与 MP4 Lite 4K60 示例
- [138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md](138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md) — 138 · CineLike A2 插件化：`CINEA2.LMD` 与纯 L1 双插件闭环验证
- [139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md](139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md) — 139 · S5M2 V3.7 RTOS 官方 DRAM 批发堆（SMU 逆向与托管堆实现）
- [140-暖关机自清理与LMODv2零基址重定位实现.md](140-暖关机自清理与LMODv2零基址重定位实现.md) — 140 · S5M2 V3.7 暖关机自清理（P0.1）与 LMOD v2 零基址重定位代码池（P1.1）
- [141-AArch64链式动态Hook引擎与勘误洞分配器实现.md](141-AArch64链式动态Hook引擎与勘误洞分配器实现.md) — 141 · S5M2 V3.7 AArch64 链式动态 Hook 引擎与 `06` 勘误洞分配器（P1.2）
- [143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md](143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md) — 143 · S1M2E ARRI LogC3 色彩管线定位与 S5M2 L3 插件化移植（`LOGC3.LMD`）
- [144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md](144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md) — 144 · S5M2 插件基础设施 ABI v7 与 `PS_MGR` 照片格调单写者服务重构
- [145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md](145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md) — 145 · 机内 OSD、原生 Fn、Core ABI v9 选项列表与 ISP Clean
- [148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md](148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md) — 148 · `PS_MGR` 与 A2 / LogC3 深度 ISP 审计及修复记录
- [149-闪光灯提速插件FLSHFST交接-2026-12-12.md](149-闪光灯提速插件FLSHFST交接-2026-12-12.md) — 149 · 闪光灯提速插件 `FLSHFST.LMD` 交接（2026-12-12）
- [150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md](150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) — 150 · Lumen 四分类机内菜单、双主题无彩色高亮、Core ABI v11 通用分类挂载与 QEMU 验证
- [151-L1挂载互斥与Phase-2重入.md](151-L1挂载互斥与Phase-2重入.md) — 151 · L1 挂载互斥与 Phase-2 重入、驻留 Core 保护和失败重试
- [152-S5M2双卡安全格式化与DFS任务验证.md](152-S5M2双卡安全格式化与DFS任务验证.md) — 152 · 双卡安全格式化、DFS 任务与 FAT32 / exFAT 混插及原厂格式化回读
