# 官方固件与 OSPO 开源源码包（本地放置说明）

为遵守版权与开源合规要求，官方升级包二进制（`*.bin`）与上游 OSPO 源码压缩包（`ospo/*.tar.*`）均已通过 `.gitignore` 屏蔽，**不进入 Git 跟踪**。

在本地进行固件解包、静态分析、L3 插件资产提取或 QEMU 打包测试前，请从 Panasonic 官方支持页面自行下载对应固件并放置到本目录：

- `firmware/S5m2_V37.bin` — DC-S5M2 V3.7 官方固件升级包（打包与基础校验默认输入）
- `firmware/S9_V20.bin` / `firmware/S9_V21.bin` — DC-S9 官方固件（录制规格对比研究用）
- `firmware/S1m2EV15.bin` — DC-S1M2E 官方固件（CineLike A2 / ARRI LogC3 色彩数据提取用）
- `firmware/ospo/` — Panasonic 官方 OSPO 开源组件源码包（`linux-4.19.124.tar.gz`、`u-boot-v2019.07.tar.gz`、`FreeRTOS.tar.gz` 等）

解密后的工作产物默认输出至本地忽略目录 `work/`（如 `work/dec_v37_full/`、`work/dec_s1m2e_full/`）。
