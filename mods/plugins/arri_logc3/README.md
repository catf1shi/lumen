# LOGC3.LMD · ARRI LogC3

在 S5M2 V3.7 的原厂照片格调中增加 ARRI LogC3（ID `0x1F`）。插件提供独立色调曲线、17³ LUT、色彩记录和黑电平等参数。选择后会影响成像，取景图标只能确认当前选择。

## 在机身上选择

1. 在拍照或视频模式打开原厂 **照片格调 → ARRI LogC3**，也可从已配置照片格调的 Q.MENU 切换。开启照片与视频分离设置时，请分别检查两边的选择。
2. 切回原有格调即可停止使用。Lumen 的「扩展 → SD 插件管理」只控制下次启动是否加载，没有单独的 LogC3 参数页。

## 依赖和验证范围

- [本地构建脚本](build_plugin.py) 使用 S5M2 V3.7 和 S1M2E 素材。仓库不分发预编译 LOGC3。按[加载顺序](../../README.md#插件索引)先启用 `PS_MGR.LMD`。插件通过 Core ABI v7 及以上的服务接口注册格调，缺少服务时初始化失败。
- 可与 [CineLike A2](../cinelike_a2/README.md) 和 [MP4 Lite 4K60](../mp4lite_4k60/README.md) 同载。每个格调选择器一次选一种，两个格调使用不同的 LUT 缓存键。PS_MGR 负责在 SD 卡记忆选择，正常关机时将主格调回退为标准，带卡启动按条件恢复。
- [发布台账](../../../docs/RELEASES.md) 中含此模块的 `v0.2.0` 已通过真机验收，新 Core 与 DUALFMT 的组合仅通过 QEMU。已验证[原厂选择器](../../../docs/evidence/plugin-logc3/10-photo-logc3-selector.png)、[带卡冷启动和 4K60 同用](../../../docs/evidence/plugin-logc3/boot2a-video-logc3-4k60.png)。这些测试不证明与其他机型的输出逐像素相同。用于正式拍摄前请试录并检查曝光和调色流程。

[格调定义](logc3_plugin.c) · [色彩管线](../../../docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md) · [ISP 与缓存核查](../../../docs/02-plugin-arch/148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)
