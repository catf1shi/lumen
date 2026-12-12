# 145 · S5M2 P1.3 机内 OSD 框架与原生 Fn 快捷键集成及 `ISP_CLEAN` 插件实现

> 当前菜单入口、双主题与插件路由见 [Lumen Core ABI v11](150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md)。下文保留旧版布局与验证记录。

## OSD 选项接口（Core ABI v9 起）

多选行使用 `S5M2_OSD_VAL_PRESET`。插件在 `get_item` 返回完整候选名数组 `options`、`option_count` 和 `current_option`。组合处于 Custom 时，以 `option_count` 表示没有对应的固定预设。Core 单独保存浏览光标，最多同时绘制六行，高亮随滚动移动。SET 打开和确认，返回取消，确认时仅调用一次 `on_action(row, S5M2_OSD_ACT_SELECT + index)`。二态开关和操作按钮沿用原有动作。

v9 在 item view 尾部追加字段，保留 v8 的页面描述符、回调签名和既有字段偏移。Core 在取项前清零整个 view。新的 ISP 和 Flash 插件在 Core v9 及以上填写扩展字段；既有 v8 插件可在新 Core 上按原行为运行。快门声文件页要求 v9。通过 `python3 mods/build.py --features all --osd-plugins DIR` 可构建四个配套模块。卡上布局与 A/B KV 的文件选择规则见 [SHUTTER 使用说明](../../mods/plugins/shutter_sound/README.md)。

下文记录 v8 框架的原始实现与当时的实测数据。


> **关联代码**：[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)、[`mods/sd_loader/core_main.c`](../../mods/sd_loader/core_main.c)、[`mods/sd_loader/s5m2_ui_state.h`](../../mods/sd_loader/s5m2_ui_state.h)、[`mods/sd_loader/s5m2_ui_render.h`](../../mods/sd_loader/s5m2_ui_render.h)、[`mods/sd_loader/s5m2_ui_fn.h`](../../mods/sd_loader/s5m2_ui_fn.h)、[`mods/sd_loader/s5m2_ui_mgr.h`](../../mods/sd_loader/s5m2_ui_mgr.h)、[`mods/isp_clean/isp_clean_plugin.c`](../../mods/plugins/isp_clean/isp_clean_plugin.c)
> **证据目录**：[`docs/evidence/plugin-osd-isp/`](../evidence/plugin-osd-isp)
> **验证状态**：**`qemu_verified`（零闪烁重构待真机复测）**（39/39 单测 `test_plugin_arch` + `test_mods` + `test_boot_guard` + QEMU LiveView 取景器呼出/导航/切换/双缓冲清理关闭冒烟通过并完成截图目视核验；之前版本完成 54/54 全矩阵三启动实测，本次零闪烁重编待真机 SD 卡实测）
> **前置规范**：[docs/142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、[docs/144](144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)、[ROADMAP](../../mods/sd_loader/ROADMAP.md)

---

## 1. 结论总览

在**零改动 Stage-1 L1 NAND**（复用 `work/p31-heap/out-pass/nand-cold.raw`）前提下，完成 **P1.3 Stage-2 Core 机内 OSD 与原生 Fn 按键集成框架（Core ABI v8）** 及首个可视化控制插件 **P2.5.1 `ISPCLEAN.LMD`（LMOD v2 `--reloc`）** 闭环：

1. **Core ABI v8 机内 OpenVG + FDL 矢量 OSD 与原生入口集成框架（[`S5M2DK.LMD`](../../mods/sd_loader/core_main.c)，`62,816 B / 256 KiB`，Slot 4 `0x102A00000`，`CRC32=0xad52c2d9`）**：
   - 寄生 Plane-0 LCD `eglSwapBuffers`（`0x11D537280`）与 `gmw_render_and_swap`（`0x11EE5B680`）；**零取景器常驻 HUD**、无非原生固定快捷键、无半透明切换，仅在通过原生自定义按键或我的菜单呼出时全屏覆盖 `960×640` 原厂比例暗黑控制台（仅保留插件页 + 极简 3 行 `System` 页，去掉冗余 `Shortcuts` / `Plugins` 页及右侧二级标题；`34u` 页首、`28u` 栏标、`29u` 项名、`26u` 值与 `58×30` 胶囊开关、`94px` 行距；`#000000` 纯黑底 + `#3C4346` 细发丝 + `#202427` 选中条 + `#FFC594` 暖橙激活点缀 + `BACK Close` + 底部详情/红字告警横幅）；
   - 通过纯整数 IEEE-754 Bezier 圆角矩形（`ui_vg_fill_rrect` / `ui_vg_stroke_rrect`）与多边形箭头/24×24 线框图标渲染，并在渲染结束、`eglSwapBuffers` 前同步调用 `vgFinish()`（`0x11D581030`）等待硬件队列完成（消除真机异步提交导致的按键黑屏闪烁）；同时修复真机 `vgSetColor` 色彩字序与 `S5M2_K0_SHUTTER_HALF`（`1<<8`）半按快门直接回取景器；
   - **原生「Fn 按钮设置 / 取景长按 Fn」与「我的菜单（👤）-> 添加」双原生入口**：
     - 将 **`S5M2DK OSD`（`FN_ID = 0x0130`, `RID = 0x0DAD`）** 重定位注入原生 `0x4011` Fn 选择器第 1 页，不仅可在菜单 `0x4037 -> 0x4011` 设置，更支持**在取景画面直接长按实体 Fn 键**（`0x11CFBF5C0 -> 0x11CBDFCA0`）呼出原生分配列表直接绑定（实测长按 `Q` 绑定到 `Q`）；
     - 新增 [`s5m2_ui_mymenu.h`](../../mods/sd_loader/s5m2_ui_mymenu.h) 将 **`S5M2DK OSD`（`MM_ID = 0x039B`, `RID = 0x0DAD`）** 重定位注入主菜单「我的菜单（👤 图标，cat 4）」的 **My Menu Setting -> Add（`0x70BC`）第 1 页第 1 项**（`VA_MYMENU_CAT_ARRAY` 扩展至 6 项、`VA_MAIN_MENU_UI_TAB` 扩展至 `476×64 B` 仅占用 `249/250` 槽位实现零溢出）；Hook `0x11CC8FE80` 支持在我的菜单内点击直接唤起 OSD，并通过 Core ABI v6 对全部 26 个 REC Fn 槽位与 **23 槽稠密 `0xFFFF` 结尾我的菜单数组**（紧缩移除 + 按序重建回插）实现关机零痕迹回滚与带卡冷启自动恢复。
   - **L3 插件与字库兼容**：复用 S5M2 V3.7 原厂 DynaComware FDL 矢量字库（`0x11EE567A0` / `0x11EE56150`）实现无内嵌大字库渲染，并随 `0x1211786F0` 语言感知切换中/英标签（无缺字方块）；激活态全键防穿透并保留 `+0x30..+0x3F` 电源开关与模式拨盘，且**半按快门 (`S1`) 退出 OSD 并透传 S1 回到取景器**（全按 S2 则清空）；`ISPCLEAN.LMD`（`11,424 B`, `LMOD v2 --reloc`, `relocs=96`, 零 FP/SIMD/LSE）维持 **30 处指令位点 / 11 项控制开关**（统一使用 `OFF`/`ON`（`关`/`开`）与 `OFF` / `Safe B1` / `Max B1+B2` / `Custom` 文案）、零写 `eep_*`、关机全量恢复与 I-Cache 刷新。

---

## 2. 核心设计与关键工程发现

### 2.1 OpenVG 色彩字序、`1280×960` 视口与合成器脏标志
- **Plane-0 LCD OpenVG 表面筛选**：S5M2 V3.7 LCD EGL surface（`*(void **)0x121283658`）尺寸为 `1280×960`（偏移 `+0x1BC` / `+0x1C0`），可见 LCD 顶部 `960×640` 视口对应 VG 坐标顶部翻转矩阵 `mat[7] = 960.0f`（`0x44700000`）；过滤 `surf == lcd_surf && sw >= 960 && sh == 960` 避免误绘副屏或离屏离合表面。
- **OpenVG `0xRRGGBBAA` 真机字节序与 QEMU 差异澄清**：经反汇编 V3.7 `vgSetColor`（`0x11D5B72A0` -> `0x11D56CE44`）确认，原厂内部直接接收标准 Khronos `0xRRGGBBAA` 并将其按 `(A<<24)|(B<<16)|(G<<8)|R` 打包写入 Vivante GC355 寄存器 `0x2808`。而 QEMU 模拟器 `s5m2.c:4312` 误将 `0x2808` 当作 `ARGB` 解析。因此之前为迎合 QEMU 做的 R/B 互换导致真机橙色发蓝。[`s5m2_ui_render.h`](../../mods/sd_loader/s5m2_ui_render.h) 的 `ui_rgba_to_vg()` 已恢复恒等返回 `rgba`（真机呈现准确暖橙 `#FFC594` 与警示红 `#E5384F`；QEMU 截图内对应色调会按预期偏蓝/浅蓝 `#94C5FF`/`#4F38E5`）。
- **原生 DISP 硬件图层屏蔽（`0xFC` 仅遮罩 GR0，保留 Video + GR1 在线）**：实证 S5M2 V3.7 `AVIO` 叠放顺序为 `Video (0x01/0x02) < GR1 (0x10/0x20, OpenVG/GMW 菜单与本 OSD) < GR0 (0x04/0x08, Port-2 CLUT8 — 对焦框/人脸追踪/水平仪/波形等全部取景辅助)`。在 [`s5m2_ui_fn.h`](../../mods/sd_loader/s5m2_ui_fn.h) 中通过 `0x11CE2F710(out, slot=19, &saved)` 先读取当前输出通道先验投票，按输出通道作用域（`ui_get_lcd_output_id()` 读取 `0x1212836C8`）提交 `saved & 0xFC`（**仅屏蔽 GR0-A/B，绝不投 `0xCC` 误灭 Video 与 GR1**），并在**第 1 帧完整 OSD 渲染并 `eglSwapBuffers` 提交完成之后**才隐藏 GR0，关闭、Context 销毁及关机 `PRE_FLUSH` 时精确恢复 `saved` 原值。
- **零闪烁双缓冲主任务唤醒与 OpenVG/EGL 全状态隔离（Codex `max` 联合诊断修复）**：
  1. **消除输入钩子强制重绘清帧**：彻底移除插件侧对 `VA_G_OSD_FORCE_REDRAW`（`0x1212D9C78`）的全部写入（原厂该字节置 `1` 会经 `0x11EF38460 -> 0x11EF309F0(0x0F) -> 0x11EE5B470(1) -> 0x11EE5B588` 在绘制前投 `old & 0xF0` 先关 GR1 引发黑屏闪屏）；同时纠正 `hk_ui_gmw_swap()` 返回值签名为 `u32`（原厂 `0x11EE5B680` 返回状态决定后续 `0x11EE5D0B0` 锁存等待）。
  2. **OSD 主任务私有邮箱唤醒 (`0x000EE0FF`) 与同步 GMW 提交**：在主 OSD 接收点 `VA_OSD_MBX_RECV_BL`（`0x11EF3BC80`，按主邮箱 ID `*(u32*)0x11E7D1990` 过滤）挂载 `api_hook_bl` 钩子 `hk_ui_osd_mbx_recv`；按键与入口钩子仅递增 `desired_gen` 并通过 `VA_RTOS_MBX_SEND`（`0x11CB65510`）发送非阻塞合并唤醒消息（`msg_id=0x000EE0FF`, `payload="SDK8"`）；OSD 主任务在 `ui_owner_present_once()` 中持有 `VA_GMW_LOCK`（`0x11EEFC030`）、校验双屏上下文 `VA_GMW_MAKE_CURRENT`（`0x11EE59B30`）、调用 `VA_GMW_RENDER_AND_SWAP()` 后释放锁并等待 `VA_GMW_WAIT_LATCH(1)`（`0x11EE5D0B0`），同时支持关闭时双缓冲连续原厂重绘清理（`close_clean_cnt >= 2`）。
  3. **严格规范表面校验、硬件 `vgClear` 与全状态保存/恢复**：[`s5m2_ui_render.h`](../../mods/sd_loader/s5m2_ui_render.h) 强制校验 `lcd_surf == *(void**)0x121283658`、`gmw_ctx == *(void**)0x12129FF68`、`gmw_dpy == *(void**)0x12129FF70`、`eglGetCurrentDisplay/Context/Surface(EGL_DRAW)` 及 EGL TLS 绑定 API（`+0x14 == 0x30A1` OpenVG），拦截 V3.7 `0x11F05405C` 第二 `1280×960` 窗口；使用硬件 `vgClear(0, 320, 960, 640)` 替代整屏路径填充，完整保存/禁能/恢复 `VG_MASKING`、`VG_COLOR_TRANSFORM`、`VG_SCISSORING`、`VG_CLEAR_COLOR`（`vgGetfv`）、`VG_STROKE_JOIN_STYLE`（`0x1112`）与全部 4 组 OpenVG 矩阵（`0x1400..0x1403`），检查 `VA_FDL_DRAW_TEXT_PATH` 返回值 `< 0`，并在 `vgFinish()` + `orig_egl_swap` 返回非零且零错时才推进 `rendered_gen`。
  4. **状态机遥测与崩溃保护**：[`s5m2_ui_state.h`](../../mods/sd_loader/s5m2_ui_state.h) 在 `_pad_lv` 之后严格追加 `desired_gen / rendered_gen / submitted_gen / presented_gen`、双缓冲地址 `last_front_buf / last_back_buf`、唤醒与清理计数及 64 项环形轨迹 `trace[]`；5 枚核心 UI Hook 改为原子成组安装（任一失败全组回滚）。
- **半按快门（`S1`）直返取景器与实拍比例排版**：[`s5m2_ui_mgr.h`](../../mods/sd_loader/s5m2_ui_mgr.h) 拦截 `S5M2_K0_SHUTTER_HALF`（`1<<8`）与 `S5M2_K0_SHUTTER_FULL`（`1<<9`）：触发时立即关闭 OSD、置位 `dirty` 并回落图层投票，但**仅向固件透传 `S5M2_K0_SHUTTER_HALF`**（`press` 与 `state`），让底层菜单同步收起直返取景器且不误触发快门；界面精简为插件页 + 3 行 `System` 页（去掉 `Shortcuts` 与 `Plugins` 展示页，字体放大至 `34u/28u/29u/26u`、行距 `94px`、开关 `58×30`）。

### 2.2 EGL 上下文销毁重建与 FDL 字库分语种装载规律
1. **切分辨率后同址重建问题**：`07_postboot1_r` 中的 `gmw_vg_deinit`（`0x11EE59B80`）在录像规格切换时会销毁旧 `EGLSurface` 与 `EGLContext`（`0x11EE6FAB0`），随后重建的新 `EGLContext` 指针可能恰好落在 RTOS 堆原地址上。`rect_path` 与 `fill_paint` 改为在 `ui_vg_begin_frame()` 中逐帧新建并在 `ui_vg_end_frame()` 销毁，`text_cache[]` 由 P1.2 Hook `VA_GMW_VG_DEINIT` 在销毁瞬间清空，彻底消除跨上下文悬空句柄。
2. **FDL 矢量字库分语种按需加载**：`07+0x11EE54900` 在系统初始化时按当前语言 ID（`0x1211786F0`）仅将 `26_osdover.bin` 中 1 个非英文字库分块调入 `PA 0x423A9E000`（`0` 为英文/JIS，`2` 为 `0xFDAE4` B 简体中文字库），而 `0x11EDD1814` 会拒绝非 type-1 的 8 字库复合句柄 `0x12125BB50`。因此 `ui_is_zh_font()` / `isp_is_zh_font()` 在简体中文模式下启用完整中文 UI，在英文模拟器/英文菜单环境下自动切为清晰 ASCII 英文，杜绝任何 `□` 缺字方块。

### 2.3 原生 Fn 快捷键表重定位与双模式保护
- [`s5m2_ui_fn.h`](../../mods/sd_loader/s5m2_ui_fn.h) 将新条目 `FN_ID = 0x0130` 插入拷贝至 `.bss` 的 `fn_rec_menu` 列表索引 `1`（Image Quality 1 第 2 项）、`fn_ui_tab`（`319×64 B`）与 `fn_ov_tab`（`317×32 B`），通过 Core ABI `patch_bytes` 改写固件内 39 处表指针（关机自动归还原厂指针）。
- 同步挂载 `VA_UI_STR_CHAR_FN` / `VA_UI_STR_PTR_FN` 提供 `DISP.` 角标与 `"S5M2DK OSD"` 字符串，挂载 `VA_FN_EXEC_PRESS` 截获绑定为 `0x0130` 的实体 Fn 按下事件并唤醒 OSD，挂载 `VA_FN_SETTER_REC` 在改绑即时调用 `api_guarded_setting_sync("s5m2dk")` 将 26 个可配 REC 槽位边沿持久化到 SD 卡 A/B KV（带无卡防覆盖护栏）。

---

## 3. `ISPCLEAN.LMD` 指令位点台账（全部独立复核 `06_compress_pr_raw.bin`）

| 组别 | 功能项（11 项） | 站点数 | 目标地址段（V3.7 VA） | 原厂状态 (`STOCK`) | 启用态 (`CLEAN`/`UNLIM`) |
|---|---|---|---|---|---|
| Batch 1 | 3DNR Alpha 时域降噪 | 1 | `0x11DA61544` | `ldrb w3, [x1]` | `mov w3, #1`（仅取当前帧） |
| Batch 1 | YNR 亮度降噪 | 1 | `0x11DABEEE8` | `str w3, [x0, #0x2f00]` | `str wzr, [x0, #0x2f00]` |
| Batch 1 | EdgeNR 边缘平滑 | 1 | `0x11DABF030` | `ldrb w3, [x1]` | `mov w3, #0` |
| Batch 1 | CNR 彩噪抑制（OTF+OFL） | 6 | `0x11DA69C78..C94..CA4`, `0x11DA698E4..908..918` | `bfi` 开启位写回 | `nop`（保留清零屏蔽效果） |
| Batch 1 | Sharpening 高/中/低 + B25 Setup | 9 | `0x11DABF2A8..C0670` | 写非零锐化增益 | `wzr` 清零三频及 setup 增益 |
| EXP B2 | Spatial NR (SPNR0+SPNR1) | 2 | `0x11DA61254`, `0x11DA6126C` | 读取开启标志 | `mov w2, #0` |
| EXP B2 | Hi/Lo 高光/阴影色度抑制 | 2 | `0x11DAC1698`, `0x11DAC1488` | 读取/写入开启位 | `nop` / `mov w2, #0` |
| EXP B2 | Skin + R2Y 肤色平滑与彩噪 | 2 | `0x11DAC4F44`, `0x11DAC11D4` | 写入寄存器值 | `wzr` 清零 |
| EXP B2 | Edge Dot + CRef 边缘滤镜 | 2 | `0x11DAC09B8`, `0x11DAC0ECC` | 写入寄存器值 | `wzr` 清零 |
| EXP B2 | 3DNR Weight 代码强制拉满 | 3 | `0x11DA60E04..E54` | 动态权重计算 | `mov w2, #-1`（权重 255，不改 `eep_fix`） |
| HEAT | 5.9K/6K 解除 30 分钟限制 | 1 | `0x11CF7F9B4` | `csinc` 时长上限检查 | `nop`（硬件过热保护保留） |

> 注：以上 30 个站点在 `mod_main()` 与每次切开关时均会先核对当前字等于 `stock_word` 或目标 `patch_word`，并在关机 `PRE_FLUSH` 时全量恢复原厂指令字与 I-Cache。

---

## 4. 全矩阵验证结果（`qemu_verified`）

### 4.1 构建产物与 Host 单元测试
- **S5M2DK.LMD（零闪烁重构版）**：`62,816 B`（`ABI=1`, Slot 4 `0x102A00000`, `code_size=62,752 B`, `bss_size=4,764 B`, `CRC32=0xad52c2d9`），零 FP/SIMD/LSE。
- **ISPCLEAN.LMD**：`11,424 B`（`ABI=2`, `reloc=1`, `relocs=96`, `code_size=10,976 B`, `bss_size=220 B`, `CRC32=0x67a60982`），零 FP/SIMD/LSE。
- **本轮回归单元测试**（`python3 -m unittest mods/sd_loader/test_plugin_arch.py mods/test_mods.py tools/test_boot_guard.py`）：**39/39 PASS**（含 `0xFC` 仅屏蔽 GR0 投票及 trace 记录校验、全 `mods/sd_loader/*.{c,h}` 零 `0x1212D9C78` / `VA_G_OSD_FORCE_REDRAW` 引用审计、`0x11EF3BC80 == 0x9770A6A0` 指令校验、纯整数 IEEE-754 `f32` 与按键防穿透/半按快门 S1 透传/稠密 My Menu 回插/30 站点静默拒绝负例）。
- **QEMU Targeted Smoke（零闪烁重构版）**：
  - LiveView `Q`（绑定 `0x0130`）呼出 → `DOWN` → `UP` → `RET` → `ESC` 关闭：`fr` 由 `0` 随操作推进至 `3 -> 5 -> 8`，`dgen == rgen == sgen == pgen == 8`、`mbxh=9`、`wfail=0`、`vg_err=0`、`vg_trc=0`；开启期间 `slot=19=0xFC`，关闭触发双缓冲清理（`ccc=2, crs=2`）后恢复 `slot=19=0xFF`，`smoke_osd_open.png` / `smoke_osd_down.png` / `smoke_lv_close.png` 目视核验均正常且关闭后取景器无残影。（注：`mods/verify_qemu.py` 1553 行投票断言已同步更新为 `0xFC`，此前 `S5M2DK.LMD` 版本已通过完整 3 启动矩阵；重构版尚未重跑 5 分钟全矩阵与真机上电）。

### 4.2 QEMU 端到端全功能三启动矩阵（Boot 1 -> Boot 2A / Boot 2B）
1. **Boot 1（五插件共舞 + 取景长按 Fn + 我的菜单 👤 添加与直启 + OSD 控制 + 关机回滚 + NAND 回写）**：
   - 5 个 L3 插件（`PS_MGR.LMD`、`LITE60.LMD`、`CINEA2.LMD`、`LOGC3.LMD`、`ISPCLEAN.LMD`）全 `--reloc` 协同装载成功（`listed=5 loaded=5 failed=0 arena_used=274432 hook_sites=22 hook_nodes=24 gset_count=47`）；
   - Check 1–3 全既有功能零回归（`Cinelike A2`、`MP4 Lite 4K 59.94p / 3.8K 29.97p`、`ARRI LogC3` 拍照+录像+Q.MENU 全过）；
   - Check 4：
     - **取景长按实体 Fn 绑定**：在干净无 HUD 取景器（`ui_lw[4] == 0`）直接长按 `Q` 键（`[FN-HOLD]`），原厂自动弹出 `0x4011` Fn Picker 并选中第 1 页第 2 项 `DISP. S5M2DK OSD`（`0x0130`）绑至 `Q`（`eep=0x0130 live=0x0130`）；
     - **主菜单我的菜单（👤）添加与直启**：进入主菜单 cat 4 👤「我的菜单」->「添加」（`0x70BC`）第 1 页第 1 项选中添加 `S5M2DK OSD`（`0x039B`，`slot0 eep=0x039b live=0x039b`），随后在「我的菜单」列表点击 `S5M2DK OSD` 直接唤起全屏 OSD（`mid_nz=1188`, `last_vg_err=0x0`, `vg_ready=1`）；
     - 切换 `Master Preset -> Safe B1` 实证 5 项 Batch 1 RAM 指令精确改写，验证 `[OSD-VOTE] open=0xcc`（关闭与关机自动恢复 `0xff`）、`System` 页第 1 项红字诊断横幅与第 0 项一键重置，按 `Q` 键二次呼出与关闭后取景器纯净零残留（注：QEMU 截图内暖橙/红按 `s5m2.c:4312` Quirk 呈浅蓝/蓝，真机 Vivante `0x2808` 呈现准确 `#FFC594`/`#E5384F`）；
   - `--test-poweroff` 实测关机后：`eep_qfn=0x0036`、`live_qfn=0x0036`、`mm0=(0xffff, 0xffff)`、`isp_3dnr=0x39400023`、`arena_used=0`、`rolled=275`、`loaded=0`、`deinit_ran=3`。
2. **Boot 2A（回写 NAND + 带卡冷启自动恢复）**：
   - 冷启自动恢复 `LogC3 (0x1F)` + `4K 59.94p (0x01F9)` + `eep_qfn=0x0130` + `mm0=(0x039b, 0x039b)` + `isp_3dnr=0x52800023 (Safe B1)`，`rb=276`；按 `Q` 直接打开已恢复状态面板。
3. **Boot 2B（同张回写 NAND + 拔卡冷启）**：
   - 无卡冷启纯净回落至 `STD. (0x00)` + `3.8K 29.97p (0x01F8)` + `eep_qfn=0x0036` + `mm0=(0xffff, 0xffff)` + `isp_3dnr=0x39400023`；按 `Q` 打开原厂原生 `Q.MENU`。

### 4.3 实测截图证据

| 取景器长按 `Q` 直达 Fn 列表 (`0x4011`) | 我的菜单（👤）添加列表 (`0x70BC`) | 我的菜单列表已添加 `S5M2DK OSD` | `S5M2DK` OSD 面板 (`OFF`) |
|---|---|---|---|
| ![fn](../evidence/plugin-osd-isp/15-native-fn-menu-s5m2dk-osd.png) | ![mmadd](../evidence/plugin-osd-isp/15b-mymenu-add-s5m2dk-osd.png) | ![mmadded](../evidence/plugin-osd-isp/15c-mymenu-entry-added.png) | ![osd0](../evidence/plugin-osd-isp/16-osd-isp-clean-stock.png) |

| `Master Preset -> Safe B1` | `System` 页 + 诊断横幅 (`QEMU偏蓝/真机红`) | `System` 页 (`Reset All Settings`) | 关闭后干净取景器（无常驻 HUD） |
|---|---|---|---|
| ![b1](../evidence/plugin-osd-isp/17-osd-isp-clean-b1.png) | ![diag](../evidence/plugin-osd-isp/19-osd-diag-banner.png) | ![sys](../evidence/plugin-osd-isp/20-osd-system-tab.png) | ![lvclean](../evidence/plugin-osd-isp/21-liveview-clean-no-hud.png) |

| 初始干净取景器（无常驻 HUD） | Boot 2A 带卡冷启自动恢复 (`Q` 呼出) | Boot 2B 同 NAND 拔卡冷启回原厂 `Q.MENU` |
|---|---|---|
| ![lv0](../evidence/plugin-osd-isp/14-video-logc3-liveview-ready.png) | ![b2a](../evidence/plugin-osd-isp/22-boot2a-osd-restored.png) | ![b2b](../evidence/plugin-osd-isp/23-boot2b-stock-qmenu.png) |

---

## 5. 待办与风险边界
- 本里程碑为 **`qemu_verified`**：真机上仍需实地确认（a）中文机身语言下的 `FDL` 简体字库渲染实拍效果，（b）高码率录像模式下启用 `ISPCLEAN` 后的画质成片对比及长时热稳定性。
- 本工作未修改任何 Stage-1 L1 NAND / `26_osdover` / `27_osddata` / `boot/loader1~3`，拔卡后相机行为 100% 等同原厂 V3.7。
