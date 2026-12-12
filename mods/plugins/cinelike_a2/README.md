# CINEA2.LMD · CineLike A2

为 S5M2 V3.7 的照片和视频增加 CineLike A2 格调（ID `0x1D`）。[插件定义](cinea2_plugin.c)包含色调曲线、17³ LUT、色彩记录、标题和图标。现有 Cinelike D2 仍可选。

## 在机身上选择

- 打开原厂 **照片格调 → CineLike A2**。在支持的模式下，它排在 Cinelike D2 前。也可通过已配置照片格调的 Q.MENU 切换。取景器显示 `CNEA2`。
- HLG 路径排除了此格调。找不到该项时，先检查当前模式，再到「Lumen → 扩展 → SD 插件管理」检查加载状态。此处的开关在下次启动生效。要立即退出 A2，直接选回其他格调。

## 依赖和验证范围

[构建脚本](build_plugin.py)读取本地 S5M2 V3.7 与 S1M2E 素材。需要 Core ABI v7 及以上提供的服务接口，且 [PS_MGR](../../photo_style_mgr/ps_mgr_plugin.c) 必须[先加载](../../README.md#插件索引)。它统一管理格调表、图标和受保护设置。主格调在正常关机时回退为标准，SD 卡保留选择供带卡启动恢复。

可与 [ARRI LogC3](../arri_logc3/README.md) 同时安装，同一选择器只应用一个格调。A2 可与 [MP4 Lite 4K60](../mp4lite_4k60/README.md) 同时使用，切换格调不会替用户更改录制规格。

[发布台账](../../../docs/RELEASES.md) 中的 `v0.2.0` 已通过真机验收。含 DUALFMT 的新组合仅通过 QEMU。可核对[照片选择器](../../../docs/evidence/plugin-a2/case1-fat32-photo-a2-selector.png)、[视频取景器](../../../docs/evidence/plugin-a2/case1-fat32-liveview-cnea2-4k60.png)及[两种格调的 ISP 与缓存核查](../../../docs/02-plugin-arch/148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)。截图无法验证实际色差，建议按常用曝光条件试拍。
