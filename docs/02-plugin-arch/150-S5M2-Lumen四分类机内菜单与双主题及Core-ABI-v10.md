# 150 · S5M2 Lumen 四分类机内菜单与双主题（Core ABI v10）

本次将 [原型](../01-specs/design/menu.js)（`9682370`）移到 S5M2 V3.7 的 SD Core 和 L3 插件。已有配套纯 L1 的机身只需更新 SD 文件。首次进入使用亮色和原厂处理，读取到有效的 SD 设置时优先恢复记录。原型首屏演示的 Safe B1 需要主动选取。

## 操作与归属

通过原厂 Fn 分配或我的菜单打开 Lumen。上下键、拨轮和摇杆移动，SET 进入或确认，返回键依次退回父页、分类栏和取景器。已绑定的 Fn 再按一次关闭，半按快门关闭并透传 S1。左右键直接选分段或开关，SET 可单独打开选项列表。列表右侧的勾号表示已应用值，浏览和取消不提交。

| 一级分类 | 页面与控件 | 实际提供者 |
|---|---|---|
| 画质 | 处理预设、基础处理五项、进阶处理五项、切换模式时保持设置 | ISPCLEAN |
| 拍摄 | 闪光提速包含提速预设、帘幕下限、连拍快通道、同步复用、取景升频 | FLSHFST |
| 拍摄 | 自定义快门声，枚举并校验卡上 `/LUMIX/SHUTTER/*.RAW` | [SHUTTER](../../mods/plugins/shutter_sound/README.md) |
| 拍摄 | 解除 6K 录制时限，适用 5.9K / 6K 25p、30p | ISPCLEAN 的独立位 |
| 显示 | 连拍帧率显示、亮色和深色菜单主题 | FLSHFST 的 HUD、Core 的 SD KV |
| 扩展 | SD 插件管理、受保护设置、运行状态与诊断、重置增强设置 | Core 读取插件和 KV 台账 |

- 照片格调和录制规格继续使用原厂选择器。CineLike A2、ARRI LogC3、MP4 Lite 4K60 仅在插件管理里切换下次加载状态。PS_MGR 是受保护服务。全套卡加载七个插件，可切换的有六个。
- 插件开关立即保存到 `LIST.TXT`。由当前装载状态和下次启用意向计算待重启状态。关闭 Flash Fast 后冷启，拍摄入口和 HUD 禁用，焦点跳过禁用行。重新开启后 HUD 提示重启。加载失败有独立标记。
- 有待应用的变更时，在插件管理按 DISP. 打开重启确认。选择确认会退出菜单，按提示用机身电源开关关机并开机，走原厂关机回调。取消只关闭弹窗，撤回插件变更需拨回开关。
- 画质、闪光提速页按 DISP. 打开本页重置，分别保留 6K 和 HUD。全局重置调用各已加载页面的重置回调，保留主题、插件启停、Fn 和我的菜单。确认框默认选取消。运行状态页的 DISP. 用于显示或清除诊断横幅。
- 快门声在下一次电子快门播放时生效。卡上文件的选择与播放缓冲可回读。浏览器的本地文件选择器、网页试听不属于机身音频接口。

## 接口和绘制

[Core API](../../mods/sd_loader/core_api.h) 在 v9 函数表末尾追加 `osd_place_rows()`，AArch64 偏移 360。原有 56 字节页面描述符、64 字节 v9 行描述及 `osd_set_open` 的偏移保持不变。UI 状态共 67,360 字节，仍在既有 128 KiB 内。v8/v9 页面取项前整行清零，未声明位置的页面列在扩展末尾。新插件在 v10 之前的 Core 上仍按旧菜单接口工作，SHUTTER 最低要求 v9。

| 文件 | 职责 |
|---|---|
| [s5m2_ui_menu.h](../../mods/sd_loader/s5m2_ui_menu.h) | 按注册者和语义目标映射行，检查范围、项数与冲突。整批校验成功才替换，卸载清理绑定 |
| [s5m2_ui_mgr.h](../../mods/sd_loader/s5m2_ui_mgr.h) 与 [状态](../../mods/sd_loader/s5m2_ui_state.h) | 焦点、子页返回行、选项光标、确认与重置范围 |
| [s5m2_ui_lumen.h](../../mods/sd_loader/s5m2_ui_lumen.h) 与 [图标](../../mods/sd_loader/s5m2_ui_icons.h) | 960×640 可视区、64 px 顶栏、216 px 分类栏、24 单位线图、分段轨道、计数、开关、六行滚动和遮罩弹窗 |
| [s5m2_ui_render.h](../../mods/sd_loader/s5m2_ui_render.h) | 复用原厂 FDL、OpenVG 路径缓存、显示投票、同步与状态恢复。渲染回调不做 SD I/O |
| [core_main.c](../../mods/sd_loader/core_main.c) 与 [Fn](../../mods/sd_loader/s5m2_ui_fn.h) | 挂载、生命周期、事件分发、Fn 和我的菜单入口 |

插件先调用 `osd_register_page()`，再按 `{target, first, count}` 声明本页的行。ISP 提交 PRESET、BASIC、ADVANCED、KEEP、LIMIT，Flash 提交 FLASH 和 BURST，快门声提交 SOUND。插件保留取值和提交逻辑。同一插件可以出现在多个分类，注册顺序和显示语言不影响路由。

主题沿用 `s5m2dk/theme`，仅写 SD A/B KV，保存失败回滚内存值并提示。没有新增相机 EEPROM ID 或 L1 写点。原有格调、规格、Fn、快门声的受保护设置继续遵守 [142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)。PRE_FLUSH 不为菜单设置写卡。

模式读数复用 V3.7 的键事件任务。原厂 `06` 函数 `0x11D008240` 在 `0x11D008258` 引用 `0x115D9B150`，读取偏移 6 的 bit 0。QEMU 在 PA `0x415D9B150` 逐次回读首字节和该位，视频、P、A、S、M 分别为 `(0x0B,1)`、`(0x0B,0)`、`(0x10,0)`、`(0x11,0)`、`(0x12,0)`。只在读数改变时通知 ISP。关闭保持设置时清除画质位，独立的时限位保持原值。

### 双主题无彩色高亮

[网页样式](../01-specs/design/styles.css)、[光圈图标](../01-specs/design/assets/iris.svg)与机内菜单统一使用 R=G=B 的灰阶。选中块靠细边、阴影和下凹轨道区分层次。焦点移到选中块时轮廓加粗，列表行用行首指示线定位。勾号只标记已应用的值，见[快门声列表](../evidence/lumen-menu/17f-shutter-options.png)。主按钮与诊断横幅用反白或反黑文字。

| 主题 | 面板 | 文字 | 轨道 | 悬浮块 | 细边 | 焦点线、勾号与激活态 |
|---|---|---|---|---|---|---|
| 亮色 | `#FFFFFF` | `#121212` | `#EFEFEF` | `#FFFFFF` | `#828282` | `#121212` |
| 深色 | `#232323` | `#F3F3F3` | `#161616` | `#3E3E3E` | `#929292` | `#EDEDED` |

OpenVG 的 `0xRRGGBBAA` 由 `S5M2_OSD_GRAY` 将同一灰度值写入三个通道，透明度独立设置。清屏也给 RGB 传同一个浮点数。[模拟器差异 Q1](../01-specs/146-QEMU模拟器与真机差异清单及修复路线.md) 的红蓝通道交换不影响灰阶。取景器 HUD 使用不透明的 `#202020` 底，先读取插件的显示标志，再将旧插件传来的彩色文字和指示点换成默认灰阶。原厂升级、Fn、我的菜单、Q.MENU 以及取景画面保留原色。

[机内配色单测](../../mods/sd_loader/tests/test_plugin_arch.py)检查两套调色板、清屏、旧插件回退和 2,048 种 ISP 状态。文字对比度下限为 4.5:1，图标、焦点标记和选中边缘为 3:1。桌面、手机实测值和示例图见[网页回归](../01-specs/design/README.md#回归)。

## 构建与复测

从仓库根目录执行 `python3 mods/build.py --features all --all-plugins work/lumen-mono/modules`。生成的 LUMEN.LMD 放在 `/LUMIX/`，其余七个 LMD 和 LIST.TXT 放在 `/LUMIX/MODS/`。清单依次为 PS_MGR、LITE60、CINEA2、LOGC3、SHUTTER、FLSHFST、ISPCLEAN。旧底座若使用 S5M2DK.LMD 路径，沿用该加载名。实际升级已有卡时保留用户清单中的启停选择和 UD_A/UD_B。写卡后逐文件读回，确认字节和 CRC32 一致。

测试介质准备采用 [103](../01-specs/103-可刷入固件包制作与验证规范.md)、[127](../01-specs/127-启动链保护-刷入后不得覆盖引导分区.md) 和 [SHUTTER 的音频夹具](../../mods/plugins/shutter_sound/README.md)。测试的两个 SD 镜像分开，升级卡只含底包，另一张为全插件卡，首次启动前没有 KV，放入两个不同的有效音频 FIRST.RAW、SECOND.RAW 及无效样本。下列示例使用本地实验目录和已有的测试文件。运行时保持每个镜像只有一个写入者。

```sh
d=work/lumen-mono
python3 mods/verify_qemu.py install --package "$d/S5M2_V38.BIN" --card "$d/upd.raw" \
  --base-nand "$d/base.raw" --out-dir "$d/install" --real-hardware
set -- --lmod-state-pa 0x402900000 --core-ledger-pa 0x402a40000 --heap-meta-pa 0x402a50000 \
  --core-expect-loaded 7 --core-expect-failed 0
python3 mods/verify_qemu.py coldboot --nand "$d/install/work/nand.raw" --card "$d/proof.raw" \
  --out-dir "$d/proof" --verify-osd-isp --verify-logc3 --expect-style-id 0x1f "$@" \
  --shutter-menu work/shutter-menu/FIRST.RAW --shutter-raw work/shutter-menu/SECOND.RAW \
  --test-poweroff --nand-writeback
cp "$d/proof.raw" "$d/restore.raw"
python3 mods/verify_qemu.py coldboot --nand "$d/proof/nand-cold.raw" --card "$d/restore.raw" \
  --out-dir "$d/boot2a" --verify-auto-restore --expect-restored --verify-osd-isp --expect-style-id 0x1f "$@" \
  --verify-lumen-restore --shutter-raw work/shutter-menu/SECOND.RAW
python3 mods/verify_qemu.py coldboot --nand "$d/proof/nand-cold.raw" --no-card \
  --out-dir "$d/boot2b" --verify-auto-restore --expect-stock --verify-osd-isp --expect-style-id 0x1f
```

中文、重置和依赖回归使用单独的全套测试卡副本，起始状态为已保存 Q 键绑定和 Safe B1。选择以下模式时使用同一份已安装的 NAND，单独指定输出目录。

| coldboot 参数 | 验证内容 |
|---|---|
| `--preview-tabs --lumen-zh` | 经原厂语言菜单改为简体中文，进入四分类、子页和选项，实时切换主题。该操作会保存新主题 |
| `--lumen-scenario reset-disable --lumen-zh` | 转动 A 和视频模式拨盘，验证保持与回退、两个页面重置、全局重置和重启确认。此场景会清除测试卡上的增强设置并停用 Flash Fast |
| `--lumen-scenario missing-flash --lumen-zh` | 用上一步写回的卡冷启动，预期加载 6 个、失败 0 个。仅 FLSHFST 状态应为 7，其地址、大小、CRC、返回码和补丁计数均为 0。确认焦点在[停用的 Flash Fast 行](../evidence/lumen-menu/plugin-disabled.png)，重新勾选后核对[待重启状态](../evidence/lumen-menu/pending-enable.png)、HUD 提示和卡上清单 |

## QEMU 原始截图

图片来自模拟器 LCD 的 `screendump`，仅由 PPM 转为 PNG。55 张 Lumen 菜单逐像素检查通过，覆盖中英文、两套主题、诊断、重置、停用与恢复。每张 PNG 的 RGB 都与原始 PPM 一致。[截图目录](../evidence/lumen-menu/)收录 35 张菜单和 8 张升级、原厂入口及取景器画面，尺寸均为 960×640。

| 画质与拍摄 | 显示与扩展 |
|---|---|
| ![画质与处理计数](../evidence/lumen-menu/02-quality.png) | ![深色主题](../evidence/lumen-menu/10-theme.png) |
| ![闪光提速五项](../evidence/lumen-menu/06-flash.png) | ![扩展管理](../evidence/lumen-menu/11-extensions.png) |
| ![快门声枚举](../evidence/lumen-menu/08-sounds.png) | ![重启确认](../evidence/lumen-menu/restart.png) |

- 画质有[基础](../evidence/lumen-menu/03-basic.png)、[进阶](../evidence/lumen-menu/04-advanced.png)和[深色计数](../evidence/lumen-menu/16-quality-alt.png)。模式切换对比见 [A 档保持](../evidence/lumen-menu/mode-a.png)和[视频档回退](../evidence/lumen-menu/mode-v.png)。
- [拍摄](../evidence/lumen-menu/05-shoot.png)与[取景升频](../evidence/lumen-menu/07-refresh.png)使用同一插件提供者。[亮色显示页](../evidence/lumen-menu/09-display.png)可对照深色主题。页面重置后 [HUD 仍开](../evidence/lumen-menu/hud-after-flash-reset.png)，全局重置后 [HUD 关闭](../evidence/lumen-menu/display-after-reset.png)，[快门声和时限恢复原厂](../evidence/lumen-menu/shoot-after-reset.png)。
- [插件列表](../evidence/lumen-menu/12-plugins.png)、[待重启](../evidence/lumen-menu/pending.png)、[停用后的拍摄页](../evidence/lumen-menu/shoot-disabled.png)、[HUD 禁用](../evidence/lumen-menu/hud-disabled.png)、[HUD 等待重启](../evidence/lumen-menu/hud-pending.png)、[受保护设置](../evidence/lumen-menu/13-guard.png)、[运行状态](../evidence/lumen-menu/14-status.png)与[重置确认](../evidence/lumen-menu/15-confirm.png)。

## 底包和引导链证据

使用已审定的同版本 optA、`--real-hardware` 和全功能融合构建。纯 L1 仍为 0x0380，包头 CRC32 为 `ed77878b`，整文件 CRC32 为 `0ae5ac53`。升级卡和安装器使用的卡副本均已读回，179,207,168 字节与本地包一致。两次构建的底包及全插件目录分别逐字节一致。

相较 `v0.2.0-lumen-menu-rc1`，底包、另外五个插件和默认清单逐字节不变。下表列出 `rc2` 有变化的 SD 文件，CRC32 按整文件计算。

| 模块 | 字节数 | CRC32 |
|---|---:|---|
| `LUMEN.LMD` | 83,600 | `753a73b1` |
| `FLSHFST.LMD` | 14,144 | `63089831` |
| `ISPCLEAN.LMD` | 12,872 | `e7ddb1fe` |

1. QEMU 起点为 V3.7 原厂内容和四份同版本 optA，更新会话读回 policy 为 `0100`。经过[原厂 Firmware Version](../evidence/lumen-menu/01-firmware-version.png)和[更新确认](../evidence/lumen-menu/02-start-update.png)，开启 NAND 写回。检测到电源循环后，首个进程按原厂块校验拒绝已变化的 06。随后在正常自制包冷启动流程中使用上一步的 NAND。未使用旁路分区注入。
2. 打包和安装后引导链闸门均启用真机标准。物理 PB0–3、MBR、完整 05_program 逐字节未变。06_compress_pr 等于融合构建结果，SHA-256 为 `eb5253d981ec12e164a47db9882eaa45b2ab99c16ff5ba44d56eed4f5af5730e`。18_eep_fix 仅变化一个字节，载荷内偏移为 `+0x1801A`，以目录 off 为基准是 `+0x1821A`。
3. B4 另列出运行期分区差异。复核时用原厂表 addrB 相对 program 的差值加 MBR 首分区起点，先确认刷前所有非空 05–57 与原厂 h1 一致。#20 起存在分区对齐空隙，B4 使用的连续包偏移会把部分差异归入相邻分区。按对齐后的地址复核，安装会话另有 #15–17、#19–24、#29–30、#41 的设置和数据变化。以上均在引导区以外。

## 2026-12-12 实测记录

- 改动前 91 项静态与插件回归通过。新增 `test_lumen_achromatic_palette_and_contrast` 后，含 Flash Fast、Shutter Sound、引导链及开源干净度的 92 项全部通过。另有 43 项 LMOD、FAT32 和归档工具测试通过，均无跳过。全功能融合报告 `06u_raw` 由 sd_loader 改动 3,503 字节，重叠 0 字节。
- 升级写回后从 NAND 冷启，七个 L3 全部加载，失败为零。验证原厂格调、规格、[Fn 分配](../evidence/lumen-menu/15-native-fn-menu-s5m2dk-osd.png)与[我的菜单入口](../evidence/lumen-menu/15c-mymenu-entry-added.png)，再通过按键操作 ISP 两级处理、[闪光设置](../evidence/lumen-menu/17e-flash.png)、[第二个 RAW 和时限开关](../evidence/lumen-menu/17g-shoot-selected.png)、明暗主题、插件管理与[诊断](../evidence/lumen-menu/19-osd-diag-banner.png)。快门声另核对播放缓冲和挂接点。
- [打开 HUD](../evidence/lumen-menu/20c-liveview-burst.png)时，指示点为 RGB(237, 237, 237)，文字区域有 504 个高亮像素，HUD 内部满足 R=G=B。[关闭 HUD](../evidence/lumen-menu/21-liveview-clean-no-hud.png) 后指示点和文字计数均清零。模拟电源关机后七个插件均已退出，回滚记录 283 条，托管堆释放，PCM、ISP、Fn 及菜单挂接点均已清理。
- 复测时，模拟器方向键连发曾跳过 A2，SET 漏收也可能让插件启用测试停在父页。A2 选择改用与 LogC3 相同的短按方式。插件测试增加页面、焦点行和 HUD 提示变化断言，另读回 `LIST.TXT` 核对实际选择。只收录完整通过的轮次及对应截图。
- 从同一份关机写回的 NAND 进行两次冷启动。带卡时[取景器](../evidence/lumen-menu/01-boot-video-liveview.png)恢复 LogC3、MP4 Lite 4K60 和 HUD，[画质](../evidence/lumen-menu/02-boot2a-osd-restored.png)恢复 Safe B1，[拍摄](../evidence/lumen-menu/03-boot2a-shooting.png)恢复 SECOND.RAW 与时限开关，[闪光](../evidence/lumen-menu/04-boot2a-flash.png)恢复 SAFE、14 ms、快通道、连拍复用及 LCD + EVF 120 Hz 选项，[显示](../evidence/lumen-menu/05-boot2a-display.png)恢复深色和 HUD。两份 KV 的 CRC 均正确。无卡时[原厂 Q.MENU](../evidence/lumen-menu/02-boot2b-stock-qmenu.png)和 Standard 返回，录制规格、Fn、我的菜单和 ISP 回读均为原厂值。
- [台账](../RELEASES.md)登记本地归档 `v0.2.0-lumen-menu-rc2`，状态为 `qemu_verified`。已复核 10 个文件的大小、CRC32 和 SHA-256，SD 压缩包内 9 项与构建输出逐字节一致。未发布，未上真机。真机屏幕、刷新率、扬声器和长录时限仍需实机验证。
- 本地 `work/lumen-mono/` 保留 `install.log`、`nand-final.log`、`proof.log`、`boot2a.log`、`boot2b.log`、`zh.log`、`reset.log`、`disabled.log`、`frame-audit.log` 和 `proof-check.log`。
