# 固件与插件发布台账（RELEASES）

> 本文件由 `python3 tools/packaging/release_manager.py` 根据 [docs/releases/manifest.json](releases/manifest.json) 自动生成。
> 严禁将 `*.bin` 等大体积固件二进制直接提交进 Git；所有已验证成品均作为自建 Git 仓库 Release 附件分发，含密钥的 `SD.DAT` 严禁上传。

## 一、已验证与发布版本总览

| Tag | 状态 | 类别 | 固件版本 | 防砖桩与热键 | 附件数 | Git Release |
|---|---|---|---|---|---|---|
| `v3.80-pure-l1-r1` | 真机已验证 | 纯 L1 底包+插件 | 0x0380, 0x0390 | optA-v2 (Playback + 半按快门) | 7 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-pure-l1-r1) |
| `v3.80-plugins-p12-rc1` | QEMU 已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 5 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-rc1) |
| `v3.80-plugins-p12-r1` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 5 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-r1) |
| `v3.80-plugins-p12-r2` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 5 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-r2) |
| `v3.80-plugins-p13-r1` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 8 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r1) |
| `v3.80-plugins-p13-r2` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 8 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r2) |
| `v3.80-plugins-p13-r3` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 8 | [Release](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r3) |
| `v0.1.1-flashfast-rc1` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 1 | 仅本地已归档（未推送） |
| `v0.2.0-lumen-menu-rc1` | QEMU 已验证 | 静态融合固件 | 0x0380 | optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM) | 10 | 仅本地已归档（未推送） |
| `v0.2.0-lumen-menu-rc2` | QEMU 已验证 | 静态融合固件 | 0x0380 | optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM) | 10 | 仅本地已归档（未推送） |
| `v0.2.0-lumen-menu-rc3` | QEMU 已验证 | 静态融合固件 | 0x0380 | optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM) | 10 | 仅本地已归档（未推送） |
| `v0.2.0-l1-reentry-rc1` | QEMU 已验证 | 静态融合固件 | 0x0380 | optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM) | 10 | 仅本地已归档（未推送） |
| `v0.2.0` | 真机已验证 | 静态融合固件 | 0x0380 | optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM) | 10 | 仅本地已归档（未推送） |
| `v0.2.0-dual-format-rc1` | QEMU 已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 10 | 仅本地已归档（未推送） |
| `v0.2.1` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 10 | 仅本地已归档（未推送） |
| `v0.2.2` | 真机已验证 | SD 卡插件更新 | SD 卡热加载（无需重刷 NAND） | 沿用机身纯 L1 底包 | 11 | 仅本地已归档（未推送） |

## 二、各版本详情与校验信息

### `v3.80-pure-l1-r1` — S5M2 V3.80 纯 L1 底包 + 双插件 + optA-v2 配套救砖包 (真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-pure-l1-r1
- **发布时间 (UTC)**: 2026-12-09T15:51:21Z
- **本地归档目录**: `work/releases/v3.80-pure-l1-r1`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `pure-l1`（纯 L1 底包+插件）
- **固件版本**: 0x0380, 0x0390
- **防砖桩 / 热键**: optA-v2 (Playback + 半按快门)
- **对应代码提交**: `8f77ac4`

### 说明

完整收录 work/release-v380-plugin/ 已真机验证交付物：主卡纯 L1 底包 S5M2_V38.BIN（0x0380，optA-v2 Playback+半按快门，eep_fix=1，不动 05_program）、双插件稳定版（CineLike A2 + MP4 Lite 4K60），以及配套 optA-v2 救砖/还原底包 S5M2_R39.BIN（0x0390）。依安全红线不含展开 AES-5 轮密钥的 SD.DAT（本地保留于 work/release-v380-plugin/rescue-card/SD.DAT，可用 tools/sd_recovery/build_sddat.py 复现）；新版 optA-v3 (Playback+LVF) 救砖包尚未验证通过，暂不纳入发布。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `04c53f55` | `44203dee0603dc03…` | ver=0x0380; stub=optA-v2 (Playback + 半按快门); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `S5M2_R39.BIN` | 170.9 MiB (179,207,168 B) | `c6278868` | `04859d3f67f20479…` | ver=0x0390; stub=optA-v2 (Playback + 半按快门); changed=loader1#1,eep_fix#18; guard=real-hardware-pass |
| `S5M2DK.LMD` | 9.1 KiB (9,352 B) | `a8e77a87` | `76519f5c9721c0c7…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `CINEA2.LMD` | 73.2 KiB (74,988 B) | `163a069c` | `4efb27a5ea89e640…` | ABI v1 flags=0x01 va=0x102ae0000 name=`CINEA2` |
| `LITE60.LMD` | 6.9 KiB (7,016 B) | `5237be22` | `e89fb448512805f3…` | ABI v1 flags=0x01 va=0x102a60000 name=`LITE60` |
| `LIST.TXT` | 22 B | `b7f0a3fd` | `a4d7950a9ed48649…` | - |
| `LUMIX-plugins-v3.80-r1.zip` | 52.3 KiB (53,560 B) | `a247fb10` | `cc42019f3743e2a0…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p12-rc1` — S5M2 SD 卡插件包 P1.2 Pre-release (ABI v5 + 暖关机自清理 + 动态 Hook)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-rc1
- **发布时间 (UTC)**: 2026-12-09T15:30:14Z
- **本地归档目录**: `work/releases/v3.80-plugins-p12-rc1`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `1b779eb`

### 说明

纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。S5M2DK.LMD 升级至 ABI v5：合入 P0.1 暖关机自动回退与清理（防重启污染 EEPROM）、P1.1 LMOD v2 零基址重定位、P3.1 SMU 托管堆与 P1.2 链式动态 Hook 引擎；LIST.TXT 仅启用 CINEA2.LMD 与 LITE60.LMD。已完成 QEMU 端到端全功能+暖关机回归，待上真机验收后转正式版。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2DK.LMD` | 26.8 KiB (27,480 B) | `ae31b548` | `b83e9624dc120b8f…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `CINEA2.LMD` | 73.5 KiB (75,256 B) | `e2544919` | `eb1f08193453c1ba…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LITE60.LMD` | 7.0 KiB (7,152 B) | `2c96c5ba` | `d7817954ad4a4335…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `LIST.TXT` | 22 B | `b7f0a3fd` | `a4d7950a9ed48649…` | - |
| `LUMIX-plugins-p12-rc1.zip` | 63.2 KiB (64,702 B) | `35fc8300` | `d696f840fa1fdb59…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p12-r1` — S5M2 SD 卡插件包 P1.2 正式版 (ABI v6 + 受保护设置自动记忆与安全回退，真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-r1
- **发布时间 (UTC)**: 2026-12-09T17:27:08Z
- **本地归档目录**: `work/releases/v3.80-plugins-p12-r1`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `f9c9386`

### 说明

纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。S5M2DK.LMD（30,608 B, CRC32=0x0cdf8925）升级至 ABI v6（Guarded-Setting 标准）：通过 P1.2 运行期 Hook（LITE60 Hook 0x11CF78D60；CINEA2 Hook 0x11CFA85A0 + 0x11CFA2AE0）即时边沿同步自定义档位至 SD 卡 A/B KV，PRE_FLUSH 零 SD I/O 安全回退写回原厂默认，带卡冷启自动恢复（含无卡改选不覆盖护栏）。LIST.TXT 仅启用 CINEA2.LMD（76,728 B）与 LITE60.LMD（7,536 B）；已完成 76/76 Host 单测、QEMU 三阶段双启动回归及真机 S5M2 实测验收。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2DK.LMD` | 29.9 KiB (30,608 B) | `0cdf8925` | `70134ed5387e9dc8…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `CINEA2.LMD` | 74.9 KiB (76,728 B) | `2059c8fd` | `271b4649eb8275aa…` | ABI v1 flags=0x01 va=0x102ae0000 name=`CINEA2` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `LIST.TXT` | 22 B | `b7f0a3fd` | `a4d7950a9ed48649…` | - |
| `LUMIX-plugins-p12-r1.zip` | 65.9 KiB (67,509 B) | `c81216b4` | `ea1d09bb9d43e174…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p12-r2` — S5M2 SD 卡插件包 P1.2 正式版 r2 (修复 CineLike A2 Q 菜单图标与名称，真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p12-r2
- **发布时间 (UTC)**: 2026-12-09T18:21:36Z
- **本地归档目录**: `work/releases/v3.80-plugins-p12-r2`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `fbbd55b`

### 说明

纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。在 v3.80-plugins-p12-r1（Core ABI v6 受保护设置自动记忆与 PRE_FLUSH 零 SD I/O 回退）基础上，修复 CineLike A2 在照片/视频 Q 菜单中格调格子空白、副标题缺失及底部格调条图标缺失的问题：CINEA2.LMD（79,936 B，CRC32=0x55914408）重定位 12_postboot1（BASE12=0x120F96000）与 07_postboot1 共 6 张 UI 表并改写 8 处指针、基于原厂 Q_D2+Q_LAND 合成 33x18 OpenVG fmt=11 CNEA2 矢量图标（经空闲 RID 0x153D / GID 0x1555 与 5-GID 跳板接入）。S5M2DK.LMD（30,608 B）、LITE60.LMD（7,536 B）与 LIST.TXT 保持与 r1 一致；已完成 80/80 Host 单测、QEMU 三阶段（冷启 + Q 菜单回归 + 关机回滚 + 带卡/无卡双启动）验证及 S5M2 真机实测确认。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2DK.LMD` | 29.9 KiB (30,608 B) | `0cdf8925` | `70134ed5387e9dc8…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `CINEA2.LMD` | 78.1 KiB (79,936 B) | `55914408` | `ced5962c1d8d5e6c…` | ABI v1 flags=0x01 va=0x102ae0000 name=`CINEA2` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `LIST.TXT` | 22 B | `b7f0a3fd` | `a4d7950a9ed48649…` | - |
| `LUMIX-plugins-p12-r2.zip` | 67.8 KiB (69,472 B) | `aef9fa36` | `9603695cc7f5c16e…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p13-r1` — S5M2 SD 卡插件包 P1.3 正式版 (ABI v8 零闪烁机内 OSD + 原生 Fn/我的菜单入口 + ISP Clean + ARRI LogC3，真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r1
- **发布时间 (UTC)**: 2026-12-11T11:38:11Z
- **本地归档目录**: `work/releases/v3.80-plugins-p13-r1`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `da3bf1d`

### 说明

纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。S5M2DK.LMD（62,816 B，CRC32=0xad52c2d9）升级至 Core ABI v7/v8：新增服务注册与 --reloc 动态重定位、零闪烁主任务邮箱唤醒（0x000EE0FF）OpenVG/FDL 机内 OSD 框架、原生 Fn 快捷键（0x0130）与我的菜单（0x039B）双入口、0xFC 仅遮罩 GR0 图层投票、半按快门 S1 直返取景器及双缓冲关闭清理。配套全量 5 枚 LMOD v2 --reloc 插件：PS_MGR.LMD（照片格调单写者服务）、LITE60.LMD（MP4 Lite 4K 59.94p）、CINEA2.LMD（CineLike A2）、LOGC3.LMD（ARRI LogC3）与 ISPCLEAN.LMD（P2.5.1 ISP 降噪/锐化/30m 解除 30 站点可视化控制）。已完成单元测试、QEMU 冒烟与 S5M2 真机验收，零改动 Stage-1 L1 NAND，拔卡/关机自动回原厂。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2DK.LMD` | 61.3 KiB (62,816 B) | `ad52c2d9` | `f628a42d42a3b9aa…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `PS_MGR.LMD` | 21.7 KiB (22,176 B) | `d02dda8d` | `2f04c7a709a7ea07…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 63.8 KiB (65,284 B) | `c723f29b` | `5737ed4677c4defd…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.6 KiB (65,100 B) | `5536d631` | `f0eaff2ae7d72fa1…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `ISPCLEAN.LMD` | 11.2 KiB (11,424 B) | `7a616874` | `8527dd0c83e21e77…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `LIST.TXT` | 56 B | `a1584583` | `d9c3ef981136a366…` | - |
| `LUMIX-plugins-p13-r1.zip` | 130.6 KiB (133,686 B) | `47a80723` | `dae2fb8592851e57…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p13-r2` — Lumen — S5M2 SD 卡插件包 P1.3-r2 正式版 (极简全屏两栏 OSD + Mods 管理 + 真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r2
- **发布时间 (UTC)**: 2026-12-11T12:58:40Z
- **本地归档目录**: `work/releases/v3.80-plugins-p13-r2`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `edac9d6`

### 说明

正式命名为 Lumen 的纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。S5M2DK.LMD（65,496 B，整文件 CRC32=0x28aca01b，LMOD CRC32=0xcffcd093）包含三项升级：(1) 全屏 960×640 极简两栏 OSD 重构，移除顶部标题栏与底部说明/按键栏，引入 V3.7 原生 FDL 实测字宽表（UI_FDL_EM=78）实现精确右对齐与中英文防重叠；(2) 新增 Mods 目录页，读取并即时写回 \LUMIX\MODS\LIST.TXT（# 注释/取消注释 + 非截断安全填充）实现单插件启停持久化，严格锁定 Lumen 核心框架与 PS_MGR 照片格调服务不可关闭；(3) 原厂 Fn 按钮设置（0x0130）、我的菜单（0x039B）及内置页全面统一命名为 Lumen。配套全量 5 枚 LMOD v2 --reloc 插件（PS_MGR、LITE60、CINEA2、LOGC3、ISPCLEAN）。已完成 39 项单元测试、QEMU 中英文/双启动启停实测与 S5M2 真机验收，拔卡/关机自动回原厂。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2DK.LMD` | 64.0 KiB (65,496 B) | `28aca01b` | `959cdd53aa406914…` | ABI v1 flags=0x01 va=0x102a00000 name=`S5M2DK` |
| `PS_MGR.LMD` | 21.7 KiB (22,176 B) | `d02dda8d` | `2f04c7a709a7ea07…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 63.8 KiB (65,284 B) | `c723f29b` | `5737ed4677c4defd…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.6 KiB (65,100 B) | `5536d631` | `f0eaff2ae7d72fa1…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `ISPCLEAN.LMD` | 11.2 KiB (11,424 B) | `7a616874` | `8527dd0c83e21e77…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `LIST.TXT` | 56 B | `a1584583` | `d9c3ef981136a366…` | - |
| `LUMIX-lumen-p13-r2.zip` | 133.0 KiB (136,196 B) | `cf5349f7` | `30e5d24f760f29f1…` | SD 卡 /LUMIX 一键解压包 |

### `v3.80-plugins-p13-r3` — Lumen — S5M2 SD 卡插件包 P1.3-r3 正式版 (A2/LogC3 深度 ISP 修复 + Path B 独立缓存键 + 真机已验证)
- **Git Release**: https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r3
- **发布时间 (UTC)**: 2026-12-11T18:28:33Z
- **本地归档目录**: `work/releases/v3.80-plugins-p13-r3`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v3.80-pure-l1-r1`
- **对应代码提交**: `981b55c`

### 说明

纯 SD 卡插件热更新（无需重刷机身 NAND，沿用 v3.80-pure-l1-r1 纯 L1 底包）。主入口 L2 Core 为 LUMEN.LMD（66,640 B，ABI v8 极简两栏 OSD + Mods 管理），升级照片格调单写者服务与两枚色彩插件至 P1.3-r3（详见 docs/148）：(1) Path B 3D LUT 独立缓存键（A2=0x10013，LogC3=0x10014，消除与原厂 0x1F4A430 的 0x1000C 撞键），并将 06+0x8104E4 与 06+0x80DF00 完全解耦；(2) 修复 LogC3 第一 ISP Builder 06+0x984708 丢失活跃 w2，并补齐 4 处 3DNR/CNR/B2B +0x80 有符号插值偏移（0x7E13D0/0x7E4D44/0x7EBEB4/0x7FB540，判定 S5 +0xB == 0x1F）；(3) 补全 CineLike A2 专属 S1 0x424 色彩记录（06+0x1E9330C）、消除四档 tone case 硬编码 color_idx=0x10、开启 Path B 3D LUT（0x10013）、Full-Range mode=2 + 黑电平 16、+1.0 EV（0x100）曝光余量及 06+0x7FC0A4 17 半字 B2B 标定；(4) 修复 06+0x984060 掩码覆盖 0x1D/0x1F（严格保 x4）及 PS_MGR v2 子插件热重载指针/补丁重绑定。配套 LITE60.LMD 与 ISPCLEAN.LMD。已完成 89/89 Host 单测、4 组 QEMU 正/反序回归与 S5M2 真机验收，拔卡/关机自动回原厂。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `LUMEN.LMD` | 65.1 KiB (66,640 B) | `497a7ead` | `4f8cee74e06f939a…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `ISPCLEAN.LMD` | 11.2 KiB (11,424 B) | `7a616874` | `8527dd0c83e21e77…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `LIST.TXT` | 56 B | `a1584583` | `d9c3ef981136a366…` | - |
| `LUMIX-lumen-p13-r3.zip` | 137.1 KiB (140,397 B) | `c7118e8d` | `cbed3d6bb5302f84…` | SD 卡 /LUMIX 一键解压包 |

### `v0.1.1-flashfast-rc1` — LUMEN v0.1.1 — FLSHFST 闪光灯提速与 120Hz 屏显升频插件
- **本地归档目录**: `work/releases/v0.1.1-flashfast-rc1`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **对应代码提交**: `184bfab42eedc1b0a0ab078f206e8a46bec12528`

### 说明

S5M2 V3.7 FLSHFST.LMD 精简日用正式版（13,744 B，CRC32=0x4CF10A5F）：保留 Flash Fast (STOCK/SAFE)、Curtain Floor、FastLane、S1-A Sync、Display Refresh Boost (OFF/LCD->120/LCD+EVF->120) 与 Burst HUD 连拍帧率显示，已通过单测 23/23、全仓回归 59/59、QEMU 6 插件冷启/关机回归及真机实测确认可用。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `FLSHFST.LMD` | 13.4 KiB (13,744 B) | `4cf10a5f` | `09a9c4122bcf173a…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |

### `v0.2.0-lumen-menu-rc1` — S5M2 Lumen 四分类机内菜单与双主题（Core ABI v10）
- **本地归档目录**: `work/releases/v0.2.0-lumen-menu-rc1`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `fused`（静态融合固件）
- **固件版本**: 0x0380
- **防砖桩 / 热键**: optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)
- **对应代码提交**: `9682370-dirty`

### 说明

纯 L1 底座保持不变。SD 包含 LUMEN、七个 L3 插件和清单。完成原厂菜单升级、NAND 复核、冷启动、菜单截图、关机清理、带卡恢复及无卡回退。仅在 QEMU 验证，尚未上机。代码基于 9682370 的本地工作区，详见 docs/02-plugin-arch/150。

## 使用范围

本地 QEMU 验证归档。已有配套纯 L1 底座时菜单更新只涉及 SD 文件。保留已有卡上的启停选择、音频和 A/B KV。新菜单支持画质、拍摄、显示和扩展，插件变更确认后请用电源开关重新开机。

快门声素材请放在 /LUMIX/SHUTTER/。请按 SHUTTER 插件说明准备无头 PCM。此次未验证真机色彩、扬声器、实际取景刷新率、连拍速度或长时录制。截图和复测步骤见仓库文档 150。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `0ae5ac53` | `65e6e20a5a894428…` | ver=0x0380; stub=optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `LUMEN.LMD` | 81.0 KiB (82,936 B) | `238cc143` | `be9ab8c9d55c2e73…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.3 KiB (6,432 B) | `5d4dbfc3` | `5e780ba9252c1f22…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 13.8 KiB (14,144 B) | `3cef7813` | `effb51bebf008766…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 12.6 KiB (12,872 B) | `795558ac` | `1e618bdec0909b1f…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `Lumen-Menu-SD.zip` | 157.1 KiB (160,909 B) | `8e8fd2b7` | `772f9f93a535f416…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.0-lumen-menu-rc2` — S5M2 Lumen 双主题无彩色高亮与连拍 HUD（Core ABI v10）
- **本地归档目录**: `work/releases/v0.2.0-lumen-menu-rc2`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `fused`（静态融合固件）
- **固件版本**: 0x0380
- **防砖桩 / 热键**: optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)
- **对应代码提交**: `9682370-dirty`

### 说明

亮色和深色菜单、高亮及 HUD 均使用中性灰阶。仅 LUMEN、FLSHFST 和 ISPCLEAN 变化，纯 L1 底包与 rc1 一致。原厂菜单升级、NAND 回读、冷启动、55 张菜单逐像素检查、带卡恢复及无卡回退已通过。仅本地 QEMU 验证，未上真机。详见文档 150。

## 本次改动

两套主题的选中块、焦点线、文字、图标、按钮、诊断横幅和取景器连拍 HUD 均使用中性灰阶。保留轨道、浮起边缘、阴影和勾号。相较 rc1，只有 LUMEN、FLSHFST、ISPCLEAN 三个模块变化，底包、其余插件与默认清单逐字节一致。未改动原厂菜单。

## 使用范围

本地 QEMU 验证归档。已有配套纯 L1 底座的设备仅涉及 SD 文件更新。保留卡上已有插件启停选择、快门音频和 A/B KV。全套 SD 压缩包包含默认 LIST.TXT，快门声素材由用户自行提供。

QEMU 通过原厂菜单升级、NAND 回读、冷启动、引导链复核、七插件联动、关机清理、带卡恢复、无卡回退、中文主题切换和重置测试。55 张 Lumen 菜单原始画面逐像素满足 R=G=B，取景器单独核对 HUD。原始截图与复测步骤见仓库文档 150。未进行真机验证。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `0ae5ac53` | `65e6e20a5a894428…` | ver=0x0380; stub=optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `LUMEN.LMD` | 81.6 KiB (83,600 B) | `753a73b1` | `cf334105cfbef327…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.3 KiB (6,432 B) | `5d4dbfc3` | `5e780ba9252c1f22…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 13.8 KiB (14,144 B) | `63089831` | `2bb9a41103ab244c…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 12.6 KiB (12,872 B) | `e7ddb1fe` | `27fb3935390bf97e…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `Lumen-Menu-SD.zip` | 157.4 KiB (161,209 B) | `31c17923` | `163356f5148fb6e5…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.0-lumen-menu-rc3` — S5M2 Lumen 通用分类挂载与独立子页（Core ABI v11）
- **本地归档目录**: `work/releases/v0.2.0-lumen-menu-rc3`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `fused`（静态融合固件）
- **固件版本**: 0x0380
- **防砖桩 / 热键**: optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)
- **对应代码提交**: `442cba0-dirty`

### 说明

三个界面插件统一通过 osd_mount 注册行组与子页。底包与 rc2 逐字节一致。原厂菜单升级、NAND 回读、冷启动、带卡恢复、无卡回退及独立测试插件的四分类交互和关机清理均通过。仅本地 QEMU 验证，未上真机。详见文档 150。

## 本次改动

Core ABI v11 增加通用四分类挂载接口。ISPCLEAN、FLSHFST 和 SHUTTER 分别提供处理预设、画质子页、闪光提速、连拍 HUD、快门声及录制时限入口。只注册页面的旧插件仍可从扩展进入。新增插件可单独构建，示例见仓库文档 150。

## 使用范围

本地 QEMU 验证归档。已有配套纯 L1 底座时仅需更新卡上的 LUMEN、ISPCLEAN、FLSHFST 和 SHUTTER。保留用户清单、音频和 A/B KV。其余四个插件与默认清单和 rc2 一致。压缩包中的九项只含 Core、七个插件和默认清单，不包含测试模块和快门声素材。

55 张原有菜单帧均为中性灰阶，52 张与 rc2 完全一致，三张状态或诊断帧只变更了 ABI 版号。独立测试卡添加 CATTEST 后，沿用同一份 LUMEN 完成四个分类的 24 张菜单帧检查及关机表项清理。未发布，未进行真机验证。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `0ae5ac53` | `65e6e20a5a894428…` | ver=0x0380; stub=optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `LUMEN.LMD` | 87.6 KiB (89,656 B) | `d5769617` | `e3dbc651f86b3122…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `Lumen-Menu-SD.zip` | 161.6 KiB (165,522 B) | `8defb42f` | `b4e36e289ef3b8c0…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.0-l1-reentry-rc1` — S5M2 L1 挂载互斥与驻留 Core 保护
- **本地归档目录**: `work/releases/v0.2.0-l1-reentry-rc1`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `fused`（静态融合固件）
- **固件版本**: 0x0380
- **防砖桩 / 热键**: optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)
- **对应代码提交**: `71d9afc`

### 说明

修复 Issue #1 的 L1 共享栈竞争，保留同槽 Phase-2 重入。原厂菜单升级、引导链和 NAND 回读、七插件冷启动、堆复用、关机清理、带卡恢复及无卡回退均在 QEMU 验证。未上真机，仅本地归档。详见文档 151。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `12fd16b0` | `8df4c696f686fc10…` | ver=0x0380; stub=optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `LUMEN.LMD` | 87.8 KiB (89,864 B) | `a7d15b14` | `ce6995ad135cd3c6…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `Lumen-SD.zip` | 161.7 KiB (165,625 B) | `82eb3aa5` | `a38092475500b84d…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.0` — LUMEN v0.2.0 — S5M2 V3.80 四分类机内菜单 (Core ABI v11) + L1 挂载互斥修复
- **本地归档目录**: `work/releases/v0.2.0`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `fused`（静态融合固件）
- **固件版本**: 0x0380
- **防砖桩 / 热键**: optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM)
- **对应代码提交**: `71d9afc`

### 说明

S5M2 V3.80 真机正式版：融合 Core ABI v11 四分类双主题机内菜单（支持通用分类挂载与独立子页）、7 个全功能 L3 插件（PS_MGR / LITE60 / CINEA2 / LOGC3 / SHUTTER / FLSHFST / ISPCLEAN），以及 Issue #1 修复（L1 原始栈原子互斥、活跃 Core CRC 预校验保护与 Phase-2 重入）。已完成全套单测、QEMU 端到端回归及 S5M2 真机实测验收。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `S5M2_V38.BIN` | 170.9 MiB (179,207,168 B) | `12fd16b0` | `8df4c696f686fc10…` | ver=0x0380; stub=optA-v7 (Playback + LVF, Self-Contained C SDHCI/FAT32, Zero BootROM); changed=loader1#1,compress_pr#6,eep_fix#18; guard=real-hardware-pass |
| `LUMEN.LMD` | 87.8 KiB (89,864 B) | `a7d15b14` | `ce6995ad135cd3c6…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `Lumen-SD.zip` | 161.7 KiB (165,625 B) | `82eb3aa5` | `a38092475500b84d…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.0-dual-format-rc1` — S5M2 双卡安全格式化 · SD 插件与 Core
- **本地归档目录**: `work/releases/v0.2.0-dual-format-rc1`

- **发布状态**: `qemu_verified`（QEMU 已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v0.2.0-lumen-menu-rc3`
- **对应代码提交**: `90443b5e7f08b87748a1c4bb7d7ddbf6aac834fb`

### 说明

Lumen 扩展中的双卡格式化。仅保留卡 1 的 LUMIX，清空两张卡。仅供 QEMU 验证。

已在 S5M2 V3.7 QEMU 验证双 4 GiB FAT32、双 64 GiB exFAT 和双向混插，未上真机。**确认清空两张卡，仅保留卡 1 的 LUMIX。** 必须另有双卡完整备份。卡 2 不得已有同名目录。只支持 DFS 可见的规范大写 8.3 名称，最多 95 项/层、256 项/树，路径上限 127 字节。长文件名不受支持，未验证隐藏条目、热拔卡或断电。此次补充验证未改动 SD 包内容。
配套 LUMEN.LMD + 八个插件和默认清单。保留用户原有启停选项和 KV，写卡后逐文件回读及校验 CRC32。完整矩阵使用 v0.2.0-lumen-menu-rc3 的已有 L1，另在 v0.2.0 底包上复测双 exFAT 和恢复卡冷启动。不含 NAND 更新。详见 docs/02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `DUALFMT.LMD` | 8.2 KiB (8,400 B) | `57081347` | `ec154e36af19613d…` | ABI v2 flags=0x05 va=0x0 name=`DUALFMT` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `LUMEN.LMD` | 89.4 KiB (91,528 B) | `4c2ced29` | `db92f2032cb344e4…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `Lumen-DualFormat.zip` | 167.6 KiB (171,665 B) | `367a6d6e` | `e607bc5864e01d16…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.1` — LUMEN v0.2.1 — 双卡安全格式化 (DUALFMT.LMD) + 全插件说明
- **本地归档目录**: `work/releases/v0.2.1`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v0.2.0`
- **对应代码提交**: `d2161a6`

### 说明

在 v0.2.0（纯 L1 挂载互斥修复 + Core ABI v11 四分类菜单）基础上新增 DUALFMT.LMD 双卡安全格式化插件及 L2 sd.session.v1 独占会话服务，支持机内「卡 1 \LUMIX\ 备份至卡 2 → 原厂格式化卡 1 → 回写卡 1 → 原厂格式化卡 2」闭环（FAT32 / exFAT / 混插均已通过 QEMU 与真机验收），并补齐全部 7 个插件的 README 说明。无需重刷 Stage-1 L1 NAND，仅更新 SD 卡 \LUMIX\ 目录即可使用。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `LUMEN.LMD` | 89.4 KiB (91,528 B) | `4c2ced29` | `db92f2032cb344e4…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `DUALFMT.LMD` | 8.2 KiB (8,400 B) | `57081347` | `ec154e36af19613d…` | ABI v2 flags=0x05 va=0x0 name=`DUALFMT` |
| `Lumen-SD.zip` | 167.6 KiB (171,665 B) | `367a6d6e` | `e607bc5864e01d16…` | SD 卡 /LUMIX 一键解压包 |

### `v0.2.2` — LUMEN v0.2.2 — LUT 扩展库 (LUTPLUS.LMD)
- **本地归档目录**: `work/releases/v0.2.2`

- **发布状态**: `hw_verified`（真机已验证）
- **产物类别**: `plugins`（SD 卡插件更新）
- **固件版本**: SD 卡热加载（无需重刷 NAND）
- **防砖桩 / 热键**: 沿用机身纯 L1 底包
- **依赖底包版本**: `v0.2.0`
- **对应代码提交**: `f41426f038e91670723000a1331e00dbbe2b868b`

### 说明

在 v0.2.1 基础上新增 LUTPLUS.LMD 免预处理 LUT 扩展库插件（已通过 QEMU 与真机验收）：直接扫描 SD 卡 LUMIX/LUTS/LIST1–LIST8 原始 .cube 文件（每组 39 槽、共 312 个扩展 LUT + 原厂 39 槽），原生接入 Real-Time LUT、照片格调双层 LUT 1/2 与不透明度调节，支持每列表独立记忆、拍摄菜单下查看 LUT 名称列表、热拔卡回退与原厂写保护。无需重刷 Stage-1 L1 NAND，仅更新 SD 卡 \LUMIX\ 目录即可使用。

### 文件校验清单

| 文件名 | 大小 | CRC32 | SHA-256 | 关键信息 |
|---|---|---|---|---|
| `LUMEN.LMD` | 89.4 KiB (91,528 B) | `4c2ced29` | `db92f2032cb344e4…` | ABI v1 flags=0x01 va=0x102a00000 name=`LUMEN` |
| `PS_MGR.LMD` | 25.9 KiB (26,476 B) | `5dc7f4ea` | `787d0842e2faf6c7…` | ABI v2 flags=0x05 va=0x0 name=`PS_MGR` |
| `LITE60.LMD` | 7.4 KiB (7,536 B) | `952d1fa4` | `26c3b73752f5c6b7…` | ABI v2 flags=0x05 va=0x0 name=`LITE60` |
| `CINEA2.LMD` | 65.0 KiB (66,544 B) | `839601c2` | `b68c39079366fd28…` | ABI v2 flags=0x05 va=0x0 name=`CINEA2` |
| `LOGC3.LMD` | 63.8 KiB (65,300 B) | `270ba11b` | `3c1bf58bd9a1a941…` | ABI v2 flags=0x05 va=0x0 name=`LOGC3` |
| `SHUTTER.LMD` | 6.4 KiB (6,520 B) | `f9ede066` | `232303be39d95c86…` | ABI v2 flags=0x05 va=0x0 name=`SHUTTER` |
| `FLSHFST.LMD` | 14.3 KiB (14,600 B) | `a9e3e40a` | `1edfc9504d2739c0…` | ABI v2 flags=0x05 va=0x0 name=`FLSHFST` |
| `ISPCLEAN.LMD` | 13.3 KiB (13,656 B) | `d7a59c7f` | `024b118676d2849d…` | ABI v2 flags=0x05 va=0x0 name=`ISPCLEAN` |
| `DUALFMT.LMD` | 8.2 KiB (8,400 B) | `57081347` | `ec154e36af19613d…` | ABI v2 flags=0x05 va=0x0 name=`DUALFMT` |
| `LUTPLUS.LMD` | 18.8 KiB (19,256 B) | `ac7deed1` | `0254469bed9a4b74…` | ABI v2 flags=0x05 va=0x0 name=`LUTPLUS` |
| `Lumen-SD.zip` | 178.4 KiB (182,664 B) | `5a52d8ad` | `7182591576007c03…` | SD 卡 /LUMIX 一键解压包 |

## 三、未验证 / 暂不发布构建（仅本地登记）

> 以下构建尚未完成全部冷启动或实机/模拟器全链路验证，**禁止推送为正式 Release**（如确需远端暂存只能 `--draft`）。

### `unverified-optA-v3-lvf-20261209` — 新版 loader1-optA-v3 (Playback + LVF) 救砖与底包系列（未验证）
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: 新版救砖包尚未验证通过，仅本地登记留档，严禁推送为正式 Release

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/optA/S5M2_V380_optA_lvf_eep1.bin` | 170.9 MiB (179,207,168 B) | 0x0380 | optA-v3 (Playback + LVF) | loader1#1, eep_fix#18 | `0350448f` | `b6fd5fe524a0cb6d…` |
| `work/optA/S5M2_V3A0_optA_lvf_eep1.bin` | 170.9 MiB (179,207,168 B) | 0x03a0 | optA-v3 (Playback + LVF) | loader1#1, eep_fix#18 | `dd471098` | `1b19ab4d2a26310d…` |
| `work/optA/pkg-all-optA-lvf.bin` | 170.9 MiB (179,207,168 B) | 0x0380 | optA-v3 (Playback + LVF) | loader1#1, program#5, compress_pr#6, postboot1_r#7, eep_fix#18, osdover#26, osddata#27 | `28dd1705` | `c6fb48b105085fa0…` |

### `unverified-shutter-sound-v37-r1` — S5M2 V3.7 电子快门音 SD 插件
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: 基于 v3.80-pure-l1-r1。QEMU 已验证 28 个音效 × 2 种采样率、五种无效素材回退与暖关机清理。实拍音频输出与真机听感待验。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/releases/unverified-shutter-sound-v37-r1/SHUTTER.LMD` | 2.8 KiB (2,832 B) | - | - | - | `2465e215` | `dc92628006df620e…` |

### `unverified-osd-shutter-v37-r2` — S5M2 菜单下拉框与快门声文件选择
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: 沿用 v3.80-pure-l1-r1。七插件 QEMU 菜单与 PCM 回读、暖关机、写回 NAND 带卡恢复及无卡回退通过。原厂菜单升级与实机扬声器验收待完成。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/releases/unverified-osd-shutter-v37-r2/LUMEN.LMD` | 68.1 KiB (69,736 B) | - | - | - | `133e6ff7` | `9699d52fe429557c…` |
| `work/releases/unverified-osd-shutter-v37-r2/SHUTTER.LMD` | 6.3 KiB (6,408 B) | - | - | - | `99d6d693` | `3bfe8f7c0690ba1d…` |
| `work/releases/unverified-osd-shutter-v37-r2/ISPCLEAN.LMD` | 11.4 KiB (11,684 B) | - | - | - | `fda18626` | `b47f00980876b90e…` |
| `work/releases/unverified-osd-shutter-v37-r2/FLSHFST.LMD` | 27.1 KiB (27,700 B) | - | - | - | `30687329` | `0f7816ae0918d988…` |

### `unverified-lutplus-v37-r2` — S5M2 V3.7 LUT Plus 虚拟列表实验版
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: QEMU 验证原厂双层 LUT 选择、列表记忆与关机回退。Real-Time LUT 独立入口、热拔卡和实拍 ISP 尚待验证。仅本地研究，禁止发布。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/lutplus/modules/LUTPLUS.LMD` | 11.3 KiB (11,544 B) | - | - | - | `a3967b6b` | `d389ac8093e66a9b…` |

### `unverified-lutplus-v37-r4` — S5M2 V3.7 LUT Plus 原厂 Fn 与热拔卡实验版
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: QEMU 原厂 Fn、跨列表记忆、卡 1 空闲热拔、无卡改选 No LUT 和四类写入口已测。真实 ISP、并发拔卡及物理零擦写未证实，暂不发布。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/lutplus/v4/LUTPLUS.LMD` | 12.6 KiB (12,888 B) | - | - | - | `e9559840` | `b86df252fa8ed060…` |

### `unverified-lutplus-v37-r5` — S5M2 V3.7 LUT Plus 原始 CUBE 实验版
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: Lumen 拍摄菜单直接读取 LIST1 至 LIST8 的 CUBE。QEMU 已验证两组切换、Fn、冷启和卡 1 空闲拔卡。真实 ISP 和并发拔卡未验证，限本地研究。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/lutplus/v5/LUTPLUS.LMD` | 18.3 KiB (18,760 B) | - | - | - | `13fa7478` | `3a94114554b79060…` |

### `unverified-lutplus-v37-r5-names` — S5M2 V3.7 LUT Plus r5 槽位名称浏览
- **状态**: `unverified`（未验证（暂不发布））
- **未发布原因**: 拍摄菜单直接浏览 Set 1–39 的当前 LUT 标题和空槽。仅做菜单专项验证，未上真机。

| 产物路径 | 大小 | 固件版本 | 防砖桩 | 改动分区 | CRC32 | SHA-256 |
|---|---|---|---|---|---|---|
| `work/lutplus/v5/LUTPLUS.LMD` | 18.8 KiB (19,256 B) | - | - | - | `ac7deed1` | `0254469bed9a4b74…` |
