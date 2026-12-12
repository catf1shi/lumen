# Lumen 机内增强菜单

在仓库根目录启动静态服务，然后打开[本地菜单](http://127.0.0.1:4173/)。浏览器模拟菜单和插件状态，不连接机身、不写卡。

```sh
python3 -m http.server 4173 --bind 127.0.0.1 --directory docs/01-specs/design
```

## 菜单与状态

| 入口 | 操作 |
| --- | --- |
| 画质 | 直接进入 [ISP Clean](../../../mods/plugins/isp_clean/isp_clean_plugin.c)。首次打开选中 Safe B1。每组的五格与子菜单五个开关一一对应。单项改变后重新判断预设，无法匹配时显示「自定义」。 |
| 拍摄 | [闪光提速](../../02-plugin-arch/149-闪光灯提速插件FLSHFST交接-2026-12-12.md)、自定义快门声和 5.9K / 6K 录制时限。时限由 ISP Clean 提供，独立于画质预设。 |
| 显示 | 连拍帧率显示、菜单主题。机身在机械快门连拍时显示本轮平均帧率和最近两张的时间间隔。Flash Fast 停用时，帧率开关置灰并提供 SD 插件管理入口。重新启用并确认重启后恢复之前的选择。菜单主题始终可用。 |
| 扩展 | [SD 插件管理](../../../mods/sd_loader/s5m2_ui_mgr.h)、[受保护设置](../142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、运行状态与诊断、重置增强设置。诊断页显示本地模拟状态。 |

照片格调、微调、录制质量、音量和原厂音色均由原厂菜单控制。CineLike A2、ARRI LogC3 与 MP4 Lite 4K60 只在插件管理中提供加载开关。

在「显示 → 菜单主题」点选「亮色」或「深色」，也可以用左右键即时切换。首次打开和旧版设置默认使用亮色。主题随 `lumen.menu.v3` 保存，刷新页面、重启模拟菜单和重置增强设置都会保留选择。浏览器禁止本地存储时，切换仅在当前页面生效。

「拍摄 → 闪光提速」包含提速预设、帘幕下限、连拍快通道、同步复用和取景升频。SAFE 组合使用 14 ms 帘幕下限、连拍快通道和连拍同步复用。切换预设保留取景升频。机身的升频条件为匹配手动闪光灯且半按或全按快门。网页仅演示设置。

启停插件会标注「重启关闭」或「重启启用」。在插件管理顶栏选择「重启应用」并确认后，更新本次运行的插件。浏览器刷新保留待重启选择。当前页重置仅影响画质处理或闪光提速，保留「显示」中的选择。扩展页全局重置还会恢复录制时限、快门声和连拍帧率显示。所有重置都保留插件启停选择。设置存于浏览器的 `lumen.menu.v3`，无存储权限时仅本次有效。

## 操作

| 操作 | 触屏与鼠标 | 键盘 |
| --- | --- | --- |
| 切换分类 | 点击或在左栏滚动 | 顶层按 Esc 回左栏，上下换页，向右进入 |
| 开关与分段 | 点整行开关或分段选项 | 上下选行，左右调整，Enter 切换或打开列表 |
| 查看列表 | 点选项目，左上角返回 | 上下选项，Enter 确认，Esc 取消 |
| 试听 | 点文件右边的「试听」 | 选中文件后按空格 |
| 全屏 | 点右上角全屏按钮 | F 切换 |

桌面和手机均只显示居中的 3:2 屏幕。鼠标滚轮在左栏切换分类，在内容区选行。插件变更后，从最后一个插件继续往下可到「重启应用」。浏览器不支持全屏时使用窗口内最大尺寸。

## 快门声

「原厂默认」、CLICK.RAW、SOFT.RAW 使用 Web Audio 合成示例。也可点「选取 RAW 文件」读取自己选择的[快门声音频](../../../mods/plugins/shutter_sound/README.md)，先试听，再点文件名确认。原始文件和文件名仅留在页面内存中，不上传。原型为本地文件保留两个位置，再次选取会替换未选用的本地素材。刷新后自选文件回退为原厂默认。

- 选择无文件头、48 kHz、双声道交错、16 位小端有符号 PCM。长度为 4 至 65,536 字节，须为 4 的倍数。网页校验长度和常见容器头，无法从裸 PCM 识别实际采样率。
- 文件名主体为 1 至 8 位英文字母、数字、短横线、下划线或波浪号，扩展名为 .RAW，显示时转为大写。

## 尺寸与字形

- 两套主题只使用 R=G=B 的中性灰阶。亮色用白底、近黑文字和焦点线，深色用炭灰底、银白图标和焦点线。分类和分段的悬浮块保留阴影，细边标出已选项，粗轮廓或行首指示线标出键盘焦点。勾号始终跟随已应用值。参见[机内配色与 QEMU 截图](../../02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md#双主题无彩色高亮)。
- 两套主题共用相同的布局和触控区。左栏与分段选中块在完整触控区内缩进。开关通过滑块位置和底色区分状态。系统开启减少动态效果时关闭动效。
- [S5M2 规格](https://www.panasonic.com/nz/consumer/cameras-camcorders/lumix-s-series/lumix-s-full-frame-cameras/dc-s5m2.specs.html)与 [S9 规格](https://help.na.panasonic.com/answers/features-and-specifications-lumix-s-series-model-dc-s9k/)均标注 3.0 英寸、3:2、约 184 万点的触控背屏。按对角线折算，可视区域约为 63.4 × 42.3 mm。
- [文档 145 §2.1](../../02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)和 [S5M2 渲染源码](../../../mods/sd_loader/s5m2_ui_render.h)确认可见视口为 960 × 640，底层 EGL 表面为 1280 × 960。网页采用 S5M2 逻辑坐标，未独立测量 S9 OSD。
- 在 960 × 640 下，顶栏高 64，左栏四项各高 144，约 9.5 mm。闪光提速五行，每行高 115.2，约 7.6 mm。插件管理六行，每行高 96，约 6.3 mm。窄屏另为顶栏保留整高点击区。浏览器 CSS 像素与机身实际毫米数无固定换算关系。
- [文档 145 §2.2](../../02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)说明原厂 DynaComware FDL 按语言装载。网页使用 S5M2 V3.7 简体中文模式生成的 OpenVG [矢量字样](assets/lettering.js)。菜单文案整段排版，每条记录包含排版宽度和 SVG 路径。动态文件名拼接同一渲染器生成的字符和字宽。正文三档为 28、31、36 个逻辑单位，浏览器最小 13 px。DOM 保留无障碍文本，CSP 通过 `font-src 'none'` 禁止加载字体。

## 回归

静态服务运行时，在能解析 Playwright 的 Node.js 环境中执行以下命令。可通过 `CHROMIUM_PATH` 指定 Chromium，通过 `LUMEN_SCREENSHOTS` 指定截图目录。

```sh
node docs/01-specs/design/tests/menu.cjs
python3 -m unittest tools/tests/test_opensource_hygiene.py
```

亮色与深色分别测试 1440 × 900、390 × 844、320 × 568 和 844 × 390。测试逐像素检查 Chromium 合成后的画面，包括 SVG、悬停、按下、焦点、阴影及遮罩。每个像素都必须满足 R=G=B。文字对比度至少 4.5:1，图标、选中边缘、开关和焦点标记至少 3:1。交互还覆盖触控、滚轮、键盘、主题持久化、预设联动、音频解码、插件依赖、重启与重置、全屏及减少动态效果。

Chromium 148.0.7778.96 共通过 262 张截图的检查，完整输出保存在本地 `work/web-menu/themes/`。下表列出实测最低对比度和[截图样例](../../evidence/lumen-web/)。

| 主题 | 文字 | 图标和控件 | 桌面 | 手机 |
| --- | --- | --- | --- | --- |
| 亮色 | 5.57:1 | 3.34:1 | [分段焦点](../../evidence/lumen-web/1440x900-light-segment-focus.png) · [确认按下](../../evidence/lumen-web/1440x900-light-confirm-pressed.png) | [竖屏](../../evidence/lumen-web/390x844-light-quality.png) · [小屏弹窗](../../evidence/lumen-web/320x568-light-confirm-focus.png) · [横屏](../../evidence/lumen-web/844x390-light-display.png) |
| 深色 | 6.16:1 | 3.20:1 | [分段焦点](../../evidence/lumen-web/1440x900-dark-segment-focus.png) · [确认按下](../../evidence/lumen-web/1440x900-dark-confirm-pressed.png) | [竖屏](../../evidence/lumen-web/390x844-dark-quality.png) · [小屏弹窗](../../evidence/lumen-web/320x568-dark-confirm-focus.png) · [横屏](../../evidence/lumen-web/844x390-dark-display.png) |
