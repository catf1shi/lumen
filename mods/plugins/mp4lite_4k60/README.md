# LITE60.LMD · MP4 Lite 4K 59.94p

在 S5M2 V3.7 的 MP4 (Lite) 录制质量列表中增加 **4K 59.94p，标称 50 Mbps**。菜单和代码中的 4K60 指 59.94p。保留原厂 3.8K 29.97p。

## 进入与恢复

1. 进入视频模式，使用 **59.94 Hz** 系统频率，选择 **MP4 (Lite) → 录制质量 → 4K 59.94p**。其他系统频率及封装格式不在本插件的扩展范围内。
2. 要换回原厂档位，在同一列表选 3.8K 29.97p。Lumen 的「扩展 → SD 插件管理」控制下次加载，插件没有独立码率调节页。
3. 选中自定义档位后，[受保护设置](../../../docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)记录在 SD 卡。正常关机前将质量 ID 从 `0x01F9` 回退到 `0x01F8`，带卡冷启动满足恢复条件时重新选中。无卡启动使用原厂档位。

## 依赖和实测

使用[配套 Core](../../README.md#插件索引)，记忆和回退要求 ABI v6 及以上。没有 PS_MGR 依赖，可与 CineLike A2 或 ARRI LogC3 同用。避免同时加载其他改写同一录制质量表或质量 ID 的模块。

[发布台账](../../../docs/RELEASES.md)中的 `v0.2.0` 已通过真机验收。新 Core 与 DUALFMT 的组合仅通过 QEMU。回归覆盖[录制质量选择](../../../docs/evidence/plugin-4k60/case1-fat32-rec-quality-4k60.png)、[取景器](../../../docs/evidence/plugin-4k60/case1-fat32-liveview-4k60.png)、两档切换和[无卡回退](../../../docs/evidence/plugin-4k60/case3-nocard-stock-only.png)。标称码率取自[插件配置](lite60_plugin.c)，模拟器菜单验证不能代替实拍文件的帧率、码率及长时间录制检查。
