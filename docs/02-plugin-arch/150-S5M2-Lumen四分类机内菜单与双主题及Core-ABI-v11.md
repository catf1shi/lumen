# 150 · S5M2 Lumen 四分类机内菜单与双主题（Core ABI v11）

[原型](../01-specs/design/menu.js)（`9682370`）对应 S5M2 V3.7 的 SD Core 和 L3 插件。已有配套纯 L1 的机身只需同步更新卡上的 `LUMEN.LMD`、`ISPCLEAN.LMD`、`FLSHFST.LMD` 和 `SHUTTER.LMD`。保留用户的清单和 KV。首次进入使用亮色和原厂处理，已有有效设置时优先恢复。原型首屏演示的 Safe B1 需要主动选取。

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

## 通用分类挂载

[Core API](../../mods/sd_loader/core_api.h) v11 在 AArch64 函数表偏移 368 追加 `osd_mount(items, count)`。每个插件在 `mod_main` 先通过 `osd_register_page()` 提供取值、选项和动作回调，再一次性提交本插件的全部挂载。新增功能只需编译自己的 LMD 并加入卡上清单。驱动导航的标识来自注册者和行范围，显示名、文件名、图标和顺序值均不用于选择回调。

下面是[独立测试插件 CATTEST](../../mods/sd_loader/tests/test_category_plugin.c) 的单分类简化写法。`page` 的前两行是开关和三段选择，后八行组成详情页。`styles` 和 `reset` 的完整定义见示例插件。

```c
static const struct s5m2_osd_mount menu[] = {
    {.category=S5M2_OSD_SHOOT, .order=10, .kind=S5M2_OSD_INLINE,
     .first=0, .count=2, .styles=styles, .style_count=2},
    {.category=S5M2_OSD_SHOOT, .order=20, .kind=S5M2_OSD_SUBPAGE,
     .first=2, .count=8, .icon=S5M2_ICON_CHIP, .title={u"Test details",u"测试详情"},
     .summary=S5M2_OSD_SUMMARY_VALUE, .reset=&reset}
};

int mod_main(const struct s5m2_core_api *api)
{
    if (!api || api->magic != S5M2_CORE_API_MAGIC || api->api_ver < 8 ||
        !api->osd_register_page || api->osd_register_page(&page)) return -1;
    if (api->api_ver < 11 || !api->osd_mount) return 0;
    return api->osd_mount(menu, sizeof(menu)/sizeof(menu[0]));
}
```

| 声明 | Core 行为 |
|---|---|
| `category`、`order` | `S5M2_OSD_QUALITY / SHOOT / DISPLAY / EXTENSIONS` 分别对应画质、拍摄、显示、扩展。各分类按 `order` 升序，同序按注册者槽号、声明次序排列。扩展的四个内置操作始终在前，显示的主题行位于挂载项之后。 |
| `kind`、`first`、`count` | 默认 `S5M2_OSD_INLINE` 展开一行或连续行组。`S5M2_OSD_SUBPAGE` 只占一个入口，进入后从 `first` 起显示 `count` 行。动作索引始终是原页面的索引。可跨分类复用相同范围。 |
| `icon`、`title`、`note` | 子页必须有英文标题，中文可选。单行可覆盖标题。两种挂载均可声明图标和第二行说明。双语字符串用 UTF-16，缺中文时回退英文。 |
| `layout`、`styles` | 行内默认样式可按行覆盖，子页内部用 `styles`。提供样式表时 `style_count == count`。`SEGMENTS` 用于至多三项的选项，`WIDE` 在不超过五行的列表首行加高。长列表保留普通选择器。 |
| `summary` | 子页的 `VALUE` 读首行实时 `val_u16`，`METER` 按 `is_on` 统计比例，至多五项时同步画分格。默认无摘要。 |
| `reset`、`flags` | `reset` 提供重置提示和说明。DISP. 确认后调用 `on_action(first, S5M2_OSD_ACT_RESET_PAGE)`。行内声明作用于所在分类，每类只允许一个。独立子页各自声明。全局重置按已注册页面调用一次 `ACT_RESET`。`HEADING` 可采用插件的页面标题。`MODE_EDGE` 订阅模式变化，每个插件最多一次。 |
| `requires_plugin` | 填依赖插件的小写文件主名。Core 根据台账判断可用性。不可用时禁用入口，`disabled_kind` 可选提示文字或带依赖说明的开关。 |

- [注册与清理](../../mods/sd_loader/s5m2_ui_mount.h)先校验整批再替换。装载期最多 8 个页面，每个页面最多 12 个挂载。挂载子页最多 255 行，分类容量也为 255 行，包含为内置项、兼容页与停用提示预留的空间。同一插件在同一分类的行范围不能重叠。无对应注册页、参数错误或挂载数超限返回 `-1`，描述无效返回 `-2`，冲突或分类容量不足返回 `-3`。失败保留上次成功提交的挂载。
- Core 复制 72 字节的挂载描述符。字符串、样式表和重置文案由插件保持只读且驻留至卸载。每次取项前清零整个视图。重新注册会撤销旧挂载，卸载时释放页面、HUD 和引用，重建索引并关闭旧子页、选项框和确认框。UI 状态版本为 2，大小 74,544 字节，仍在原有 128 KiB 内。
- 兼容路径保留 v8 的 56 字节页面、v9 的 64 字节行描述和 `osd_set_open` 偏移 352。仅注册页面或调用 `osd_mount(NULL, 0)` 时，入口排在「扩展」末尾。v10 偏移 360 的 `osd_place_rows` 仅保留二进制兼容，忽略旧位置并沿用扩展页。新插件在旧 Core 上只注册页面，ISPCLEAN 和 FLSHFST 最低 v8，SHUTTER 最低 v9。
- [随包名称与停用提示](../../mods/plugins/menu_catalog.h)只保留随包插件的别名、图标和未挂载时的静态说明。插件提交挂载后由其声明完整替换对应提示。新增插件无需加入该表，SD 插件管理自动显示去掉扩展名的文件名和通用图标，未装载时没有专属占位。

### 已迁移的提供者

| 插件声明 | 分类和页面行号 |
|---|---|
| [ISPCLEAN 的 isp_menu](../../mods/plugins/isp_clean/isp_clean_plugin.c) | 画质第 0 行为预设，2–6 和 7–11 为两个计数子页，第 1 行负责保持与模式通知。第 12 行单独挂到拍摄。 |
| [FLSHFST 的 flash_menu](../../mods/plugins/flash_fast/flash_fast_plugin.c) | 拍摄页的闪光提速入口展示首行预设，子页含 0–4 行。第 5 行挂到显示，闪光子页重置时保留 HUD。 |
| [SHUTTER 的 sound_menu](../../mods/plugins/shutter_sound/shutter_sound.c) | 拍摄页的一条行内选择器，复用第 0 行的动态音频候选列表。 |

### 绘制与状态

| 文件 | 职责 |
|---|---|
| [s5m2_ui_menu.h](../../mods/sd_loader/s5m2_ui_menu.h) | 遍历分类索引，生成入口、行组、子页、摘要、依赖状态和扩展兼容页 |
| [s5m2_ui_mgr.h](../../mods/sd_loader/s5m2_ui_mgr.h) 与 [状态](../../mods/sd_loader/s5m2_ui_state.h) | 焦点、子页返回行、选项光标、确认与重置范围 |
| [s5m2_ui_lumen.h](../../mods/sd_loader/s5m2_ui_lumen.h) 与 [图标](../../mods/sd_loader/s5m2_ui_icons.h) | 960×640 可视区、64 px 顶栏、216 px 分类栏、24 单位线图、分段轨道、计数、开关、六行滚动和遮罩弹窗 |
| [s5m2_ui_render.h](../../mods/sd_loader/s5m2_ui_render.h) | 复用原厂 FDL、OpenVG 路径缓存、显示投票、同步与状态恢复。渲染回调不做 SD I/O |
| [core_main.c](../../mods/sd_loader/core_main.c) 与 [Fn](../../mods/sd_loader/s5m2_ui_fn.h) | 挂载、生命周期、事件分发、Fn 和我的菜单入口 |

主题沿用 `s5m2dk/theme`，仅写 SD A/B KV，保存失败回滚内存值并提示。没有新增相机 EEPROM ID 或 L1 写点。原有格调、规格、Fn、快门声的受保护设置继续遵守 [142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)。PRE_FLUSH 不为菜单设置写卡。

模式读数复用 V3.7 的键事件任务。原厂 `06` 函数 `0x11D008240` 在 `0x11D008258` 引用 `0x115D9B150`，读取偏移 6 的 bit 0。QEMU 在 PA `0x415D9B150` 逐次回读首字节和该位，视频、P、A、S、M 分别为 `(0x0B,1)`、`(0x0B,0)`、`(0x10,0)`、`(0x11,0)`、`(0x12,0)`。只在读数改变时通知订阅 `MODE_EDGE` 的插件，当前由 ISP 订阅。关闭保持设置时清除画质位，独立的时限位保持原值。

### 双主题无彩色高亮

[网页样式](../01-specs/design/styles.css)、[光圈图标](../01-specs/design/assets/iris.svg)与机内菜单统一使用 R=G=B 的灰阶。选中块靠细边、阴影和下凹轨道区分层次。焦点移到选中块时轮廓加粗，列表行用行首指示线定位。勾号只标记已应用的值，见[快门声列表](../evidence/lumen-menu/17f-shutter-options.png)。主按钮与诊断横幅用反白或反黑文字。

| 主题 | 面板 | 文字 | 轨道 | 悬浮块 | 细边 | 焦点线、勾号与激活态 |
|---|---|---|---|---|---|---|
| 亮色 | `#FFFFFF` | `#121212` | `#EFEFEF` | `#FFFFFF` | `#828282` | `#121212` |
| 深色 | `#232323` | `#F3F3F3` | `#161616` | `#3E3E3E` | `#929292` | `#EDEDED` |

OpenVG 的 `0xRRGGBBAA` 由 `S5M2_OSD_GRAY` 将同一灰度值写入三个通道，透明度独立设置。清屏也给 RGB 传同一个浮点数。[模拟器差异 Q1](../01-specs/146-QEMU模拟器与真机差异清单及修复路线.md) 的红蓝通道交换不影响灰阶。取景器 HUD 使用不透明的 `#202020` 底，先读取插件的显示标志，再将旧插件传来的彩色文字和指示点换成默认灰阶。原厂升级、Fn、我的菜单、Q.MENU 以及取景画面保留原色。

[机内配色单测](../../mods/sd_loader/tests/test_plugin_arch.py)检查两套调色板、清屏、旧插件回退和 2,048 种 ISP 状态。文字对比度下限为 4.5:1，图标、焦点标记和选中边缘为 3:1。桌面、手机实测值和示例图见[网页回归](../01-specs/design/README.md#回归)。

## 构建与复测

从仓库根目录执行 `python3 mods/build.py --features all --all-plugins work/mount-abi11/modules`。生成的 LUMEN.LMD 放在 `/LUMIX/`，其余七个 LMD 和 LIST.TXT 放在 `/LUMIX/MODS/`。清单依次为 PS_MGR、LITE60、CINEA2、LOGC3、SHUTTER、FLSHFST、ISPCLEAN。旧底座若使用 S5M2DK.LMD 路径，沿用该加载名。实际升级已有卡时保留用户清单中的启停选择和 UD_A/UD_B。写卡后逐文件读回，确认字节和 CRC32 一致。

测试介质准备采用 [103](../01-specs/103-可刷入固件包制作与验证规范.md)、[127](../01-specs/127-启动链保护-刷入后不得覆盖引导分区.md) 和 [SHUTTER 的音频夹具](../../mods/plugins/shutter_sound/README.md)。测试的两个 SD 镜像分开，升级卡只含底包，另一张为全插件卡，首次启动前没有 KV，放入两个不同的有效音频 FIRST.RAW、SECOND.RAW 及无效样本。下列示例使用本地实验目录和已有的测试文件。运行时保持每个镜像只有一个写入者。

```sh
d=work/mount-abi11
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
| `--lumen-scenario category-plugin` | 使用下述独立测试卡，预期加载 8 个、失败 0 个。每个分类操作开关、分段、八选一列表、子页末行、返回、摘要和局部重置。 |

先用 `--preview-tabs --lumen-zh` 的深色输出卡副本做重置测试，再从重置后的副本做停用测试。独立插件场景使用另一张已绑定 Q 的全套卡副本，保持原 `LUMEN.LMD` 不变。将下述产物放到 `/LUMIX/MODS/`，在该测试卡清单末尾追加 `CATTEST.LMD` 一行并读回校验。测试模块不进入发布清单。

```sh
python3 tools/packaging/build_lmod.py build --src mods/sd_loader/tests/test_category_plugin.c \
  --name CATTEST --reloc --out "$d/CATTEST.LMD"
python3 mods/verify_qemu.py coldboot --nand "$d/install/work/nand.raw" --card "$d/test.raw" \
  --out-dir "$d/test" --lmod-state-pa 0x402900000 --core-ledger-pa 0x402a40000 \
  --heap-meta-pa 0x402a50000 --core-expect-loaded 8 --core-expect-failed 0 \
  --lumen-scenario category-plugin

# 在该卡的另一份副本上单独验证关机清理。七插件完整设置与关机回归见上方。
cp "$d/test.raw" "$d/teardown.raw"
python3 mods/verify_qemu.py coldboot --nand "$d/install/work/nand.raw" --card "$d/teardown.raw" \
  --out-dir "$d/teardown" --lmod-state-pa 0x402900000 --core-ledger-pa 0x402a40000 \
  --heap-meta-pa 0x402a50000 --core-expect-loaded 8 --core-expect-failed 0 \
  --lmod-only --test-poweroff --verify-osd-isp
```

## QEMU 原始截图

QEMU LCD 的 960×640 原始 PPM 转为 PNG 后逐像素回读。常规 55 帧与 CATTEST 的 24 帧全部满足 R=G=B，PNG 与原始帧的 RGB 完全相同。与 rc2 同主题、同操作对照，52 帧逐像素相同，只有[中文状态](../evidence/lumen-mount/14-status.png)、[英文状态](../evidence/lumen-mount/18g-status.png)和[诊断横幅](../evidence/lumen-mount/19-osd-diag-banner.png)的 ABI 版号由 10 变为 11。每帧仅 153 个像素发生变化，位于 x=912–924、y=225–246。其余相同画面沿用[已归档截图](../evidence/lumen-menu/)。

### 仅新增 CATTEST.LMD 的测试卡

[画质](../evidence/lumen-mount/mount-0-summary.png)、[拍摄](../evidence/lumen-mount/mount-1-summary.png)、[显示](../evidence/lumen-mount/mount-2-summary.png)和[扩展](../evidence/lumen-mount/mount-3-summary.png)均能进入同一独立插件的详情页。选项设为 Eight 后返回入口会更新摘要。确认重置后摘要回到 One，开关和分段的值保留。每个分类重置后的父页与打开子页前逐像素一致。

| [八项选择](../evidence/lumen-mount/mount-1-options.png) | [滚到子页末行](../evidence/lumen-mount/mount-1-scrolled.png) |
|---|---|
| ![局部重置](../evidence/lumen-mount/mount-1-confirm.png) | ![返回后保留行内设置](../evidence/lumen-mount/mount-1-reset.png) |

### 随包菜单

| 画质与拍摄 | 显示与扩展 |
|---|---|
| ![画质与处理计数](../evidence/lumen-menu/02-quality.png) | ![深色主题](../evidence/lumen-menu/10-theme.png) |
| ![闪光提速五项](../evidence/lumen-menu/06-flash.png) | ![扩展管理](../evidence/lumen-menu/11-extensions.png) |
| ![快门声枚举](../evidence/lumen-menu/08-sounds.png) | ![重启确认](../evidence/lumen-menu/restart.png) |

- 画质有[基础](../evidence/lumen-menu/03-basic.png)、[进阶](../evidence/lumen-menu/04-advanced.png)和[深色计数](../evidence/lumen-menu/16-quality-alt.png)。模式切换对比见 [A 档保持](../evidence/lumen-menu/mode-a.png)和[视频档回退](../evidence/lumen-menu/mode-v.png)。
- [拍摄](../evidence/lumen-menu/05-shoot.png)与[取景升频](../evidence/lumen-menu/07-refresh.png)使用同一插件提供者。[亮色显示页](../evidence/lumen-menu/09-display.png)可对照深色主题。页面重置后 [HUD 仍开](../evidence/lumen-menu/hud-after-flash-reset.png)，全局重置后 [HUD 关闭](../evidence/lumen-menu/display-after-reset.png)，[快门声和时限恢复原厂](../evidence/lumen-menu/shoot-after-reset.png)。
- [插件列表](../evidence/lumen-menu/12-plugins.png)、[待重启](../evidence/lumen-menu/pending.png)、[停用后的拍摄页](../evidence/lumen-menu/shoot-disabled.png)、[HUD 禁用](../evidence/lumen-menu/hud-disabled.png)、[HUD 等待重启](../evidence/lumen-menu/hud-pending.png)、[受保护设置](../evidence/lumen-menu/13-guard.png)、[运行状态](../evidence/lumen-mount/14-status.png)与[重置确认](../evidence/lumen-menu/15-confirm.png)。

## 底包和引导链证据

使用已审定的同版本 optA、`--real-hardware` 和全功能融合构建。纯 L1 仍为 0x0380，包头 CRC32 为 `ed77878b`，整文件 CRC32 为 `0ae5ac53`。升级卡和安装器使用的卡副本均已读回，179,207,168 字节与本地包一致。两次构建的底包及全插件目录分别逐字节一致。

相较 `v0.2.0-lumen-menu-rc2`，底包、另外四个插件和默认清单逐字节不变。下表列出 `rc3` 有变化的 SD 文件，CRC32 按整文件计算。

| 模块 | 字节数 | CRC32 |
|---|---:|---|
| `LUMEN.LMD` | 89,656 | `d5769617` |
| `FLSHFST.LMD` | 14,600 | `a9e3e40a` |
| `ISPCLEAN.LMD` | 13,656 | `d7a59c7f` |
| `SHUTTER.LMD` | 6,520 | `f9ede066` |

1. QEMU 起点为 V3.7 原厂内容和四份同版本 optA，更新会话读回 policy 为 `0100`。经过[原厂 Firmware Version](../evidence/lumen-menu/01-firmware-version.png)和[更新确认](../evidence/lumen-menu/02-start-update.png)，开启 NAND 写回。检测到电源循环后，首个进程按原厂块校验拒绝已变化的 06。随后在正常自制包冷启动流程中使用上一步的 NAND。未使用旁路分区注入。
2. 打包和安装后引导链闸门均启用真机标准。物理 PB0–3、MBR、完整 05_program 逐字节未变。06_compress_pr 等于融合构建结果，SHA-256 为 `eb5253d981ec12e164a47db9882eaa45b2ab99c16ff5ba44d56eed4f5af5730e`。18_eep_fix 仅变化一个字节，载荷内偏移为 `+0x1801A`，以目录 off 为基准是 `+0x1821A`。
3. B4 另列出运行期分区差异。复核时用原厂表 addrB 相对 program 的差值加 MBR 首分区起点，先确认刷前所有非空 05–57 与原厂 h1 一致。#20 起存在分区对齐空隙，B4 使用的连续包偏移会把部分差异归入相邻分区。按对齐后的地址复核，安装会话另有 #15–17、#19–24、#29–30、#41 的设置和数据变化。以上均在引导区以外。

## 2026-12-12 · v11 实测记录

- 改动前 92 项通过，新增[分类交互与独立编译测试](../../mods/sd_loader/tests/test_plugin_arch.py)后 94 项通过。另有 LMOD、FAT32 和归档工具 43 项通过，均无跳过。全功能融合 `06u_raw` 的改动为 3,503 字节，重叠 0 字节。
- [主机测试](../../mods/sd_loader/tests/test_category_host.c)与 CATTEST 分开编译，覆盖四个分类、同名同序、选项取消与提交、跳过只读行、局部与全局重置、依赖切换、注册失败原子性、重新注册、旧页面和管理名称兜底。分别在选项框和确认框打开时卸载，检验旧引用消失且其他注册者仍能操作。另用 AddressSanitizer 和 UndefinedBehaviorSanitizer 复测通过。
- 原厂菜单安装写回后冷启动，七个 L3 全部加载且失败数为零。核对格调与规格、Fn、我的菜单、明暗主题、HUD、快门声 PCM、ISP 与时限联动、各级重置、插件停用和重新启用。关机执行七个退出回调、回滚 283 条，堆与插件代码区释放。关机写回的 NAND 带卡冷启动恢复深色主题、Safe B1、时限、SECOND.RAW、闪光设置、HUD、LogC3 与 4K60，A/B 两份 KV 的 CRC 均通过。无卡冷启动恢复原厂格调、规格、Q.MENU、我的菜单和 ISP。
- 第二张测试卡仅追加 CATTEST 和一行清单，Core 与全套七个插件读回逐字节一致。八插件全部成功加载，测试模块单独贡献八个挂载。关机专测读回 16 个索引，关机后页面、HUD、挂载描述符的存储区逐字节清零，索引计数归零。
- 首轮两个模拟器同时冷启时，RTC 回读为 2022 年末并出现关机提示。错开启动后使用相同 NAND 和模块通过。按键复测曾遇到首个 Q 键和返回键漏收，脚本改为检查打开状态与焦点区域后再继续。重置截图用预览后的深色卡对齐 rc2。仅收录完整通过的测试轮次。
- [台账](../RELEASES.md)登记本地 `v0.2.0-lumen-menu-rc3`，状态为 `qemu_verified`。已复核 10 个归档文件的大小、CRC32 和 SHA-256，压缩包中 9 项与构建产物逐字节相同。未发布，未上真机。
- 本地 `work/mount-abi11/` 保存 `install.log`、`readback-final.log`、`nand-final.log`、`proof.log`、`boot2a.log`、`boot2b.log`、`zh.log`、`reset.log`、`disabled.log`、`test.log`、`teardown.log`、`frame-audit.log` 和 `proof-check.log`。

## 2026-12-12 · v10 双主题历史记录

- 改动前 91 项静态与插件回归通过。新增 `test_lumen_achromatic_palette_and_contrast` 后，含 Flash Fast、Shutter Sound、引导链及开源干净度的 92 项全部通过。另有 43 项 LMOD、FAT32 和归档工具测试通过，均无跳过。全功能融合报告 `06u_raw` 由 sd_loader 改动 3,503 字节，重叠 0 字节。
- 升级写回后从 NAND 冷启，七个 L3 全部加载，失败为零。验证原厂格调、规格、[Fn 分配](../evidence/lumen-menu/15-native-fn-menu-s5m2dk-osd.png)与[我的菜单入口](../evidence/lumen-menu/15c-mymenu-entry-added.png)，再通过按键操作 ISP 两级处理、[闪光设置](../evidence/lumen-menu/17e-flash.png)、[第二个 RAW 和时限开关](../evidence/lumen-menu/17g-shoot-selected.png)、明暗主题、插件管理与[诊断](../evidence/lumen-menu/19-osd-diag-banner.png)。快门声另核对播放缓冲和挂接点。
- [打开 HUD](../evidence/lumen-menu/20c-liveview-burst.png)时，指示点为 RGB(237, 237, 237)，文字区域有 504 个高亮像素，HUD 内部满足 R=G=B。[关闭 HUD](../evidence/lumen-menu/21-liveview-clean-no-hud.png) 后指示点和文字计数均清零。模拟电源关机后七个插件均已退出，回滚记录 283 条，托管堆释放，PCM、ISP、Fn 及菜单挂接点均已清理。
- 复测时，模拟器方向键连发曾跳过 A2，SET 漏收也可能让插件启用测试停在父页。A2 选择改用与 LogC3 相同的短按方式。插件测试增加页面、焦点行和 HUD 提示变化断言，另读回 `LIST.TXT` 核对实际选择。只收录完整通过的轮次及对应截图。
- 从同一份关机写回的 NAND 进行两次冷启动。带卡时[取景器](../evidence/lumen-menu/01-boot-video-liveview.png)恢复 LogC3、MP4 Lite 4K60 和 HUD，[画质](../evidence/lumen-menu/02-boot2a-osd-restored.png)恢复 Safe B1，[拍摄](../evidence/lumen-menu/03-boot2a-shooting.png)恢复 SECOND.RAW 与时限开关，[闪光](../evidence/lumen-menu/04-boot2a-flash.png)恢复 SAFE、14 ms、快通道、连拍复用及 LCD + EVF 120 Hz 选项，[显示](../evidence/lumen-menu/05-boot2a-display.png)恢复深色和 HUD。两份 KV 的 CRC 均正确。无卡时[原厂 Q.MENU](../evidence/lumen-menu/02-boot2b-stock-qmenu.png)和 Standard 返回，录制规格、Fn、我的菜单和 ISP 回读均为原厂值。
- [台账](../RELEASES.md)登记本地归档 `v0.2.0-lumen-menu-rc2`，状态为 `qemu_verified`。已复核 10 个文件的大小、CRC32 和 SHA-256，SD 压缩包内 9 项与构建输出逐字节一致。未发布，未上真机。真机屏幕、刷新率、扬声器和长录时限仍需实机验证。
- 本地 `work/lumen-mono/` 保留 `install.log`、`nand-final.log`、`proof.log`、`boot2a.log`、`boot2b.log`、`zh.log`、`reset.log`、`disabled.log`、`frame-audit.log` 和 `proof-check.log`。
