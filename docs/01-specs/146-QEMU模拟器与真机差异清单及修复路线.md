# docs/146 — QEMU 模拟器与真机差异清单及修复路线

> **状态**：**待集中修复台账（主仓库跟踪，暂未改动 `s5m2-emulator` 子模块）**　|　**日期**：2026-12-11  
> **基准版本**：Panasonic S5M2 V3.7 真机 + [`s5m2-emulator/emulator/qemu/s5m2.c`](../../s5m2-emulator/emulator/qemu/s5m2.c)  
> **关联文档**：[docs/145](../02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)、[docs/121](../03-features/121-新增录制规格入口-五层表与包层.md)、[docs/123](../03-features/123-回放信息页缺项与修复.md)、[docs/126](../03-features/126-S5M2-A2移植-测法与载荷格式.md)、[docs/129](../03-features/129-A2移植交接-2026-12-07.md)、[s5m2-emulator/AGENTS.md](../../s5m2-emulator/AGENTS.md)

---

## 1. 总览表（按严重程度分级）

| ID | 优先级 | 问题分类 | QEMU 表现 | 真机（S5M2 V3.7）实测表现 | 根因定位 | 状态 |
|---|---|---|---|---|---|---|
| Q1 | **P0** | OpenVG 色彩字序错位 | 渲染呈暖橙/红，但其实误用 ARGB 字节序 | 按 QEMU 做的 R/B 互换导致真机暖橙发蓝；回正后 QEMU 截图中 `#FFC594`/`#E5384F` 显浅蓝/蓝 | `s5m2.c:397, 4312, 4349-4350, 4434-4440` 误将 Vivante `0x2808` (`S5M2_VG_SOLID_COLOR`) 当作 ARGB；V3.7 `vgSetColor` (`0x11D5B72A0 -> 0x11D56CE44`) 实为标准 `0xRRGGBBAA -> ABGR` | 待修复 |
| Q2 | **P0** | GC355 命令流零延迟执行掩盖帧同步竞态 | `vgFlush()` 完全不闪烁、无黑帧 | 每次按键重绘闪过黑缓冲；必须改调同步 `vgFinish()` (`0x11D581030`) | `s5m2.c:4573-4587` 在 MMIO 写入当场同步跑完 `s5m2_gpu_vg_stream()`，掩盖真机异步 `vgFlush()` (`stall=0`) 先于渲染完成被 `eglSwapBuffers` 提交的问题 | 待修复 |
| Q3 | **P0** | AVIO 缺 `GR0` 叠层、图层投票生效及非纯黑底图 | 只扫描输出 0 Layer 6 (`GR1`)；看不到对焦框/水平仪；`GR1` 后固定黑底 | 对焦框/人脸框/水平仪位于 `GR1` 之上的 `GR0`（`0x04`）；无图层投票时会穿透压在自绘 OSD 上；透明后缓冲闪烁真机实拍画面 | `s5m2.c:412, 1471-1534` 仅扫 `0x415cf28e0` (`GR1`)，未合成 `GR0` (CLUT8)、未尊重 `0x11CE2F6C0` 图层屏蔽投票（`0xCC`/`0xFF`），也缺少可观测透底的取景底图 | 待修复 |
| Q4 | **P1** | 中文语言与 FDL 字库回归缺失 | 默认英文环境（`0x1211786F0 == 0`），仅测试英文 FDL 渲染 | 真机中文菜单载入简体字库块（`26_osdover.bin` `0xFDAE4` B）；易漏检中文字体宽度溢出或 UTF-8 扩宽乱码（如 `ABI v8 Â·`） | `mods/verify_qemu.py` 未覆盖中文模式 OSD 截图与字符串完整性检查 | 待修复 |
| Q5 | **P1** | SD 卡文件系统差异 | 自动化回归镜像全部采用 FAT32 (`DOS_FAT_32`) | 大容量真机相机卡常为 exFAT（SDXC 64GB+） | QEMU 测卡与真机卡文件系统不同，缺 exFAT 下 `sd_loader` 与 `UD_A/B.BIN` A/B KV 烟雾测试 | 待修复 |
| Q6 | **P1** | 半按快门 S1 / 全按 S2 等按键自动化缺口 | `s5m2-emulator` 已支持 Space (`S1`) / F (`S2`)，但自动化未覆盖 | 之前曾在实机发现 OSD 内半按快门无法直返取景器 | `mods/verify_qemu.py` Check 4 未断言 S1 半按退出 OSD 并返回 LiveView (`4097`) | 待补齐用例 |
| Q7 | **P2** | 固有硬件边界与已知研究开关 | 无真实 CMOS/ISP 出图管线、无 HEVC 编解码；受环境变量/启动参数控制 | 仅真机可验证画质、色彩曲线、3D LUT、录制成片封装及回放信息页 | 模拟器定位与已知约束（`S5M2_ALLOW_CUSTOM_BLOCK=1`、`--nand-writeback`、无物理传感器/编解码硬件） | 固有边界 |

---

## 2. 逐项根因分析与修复方案

### Q1 [P0]：OpenVG `0x2808`（`S5M2_VG_SOLID_COLOR`）ARGB vs ABGR 字节序错位

- **现象与隐患**：
  - V3.7 `S5M2DK.LMD` 第一版在 QEMU 截图里呈现准确暖橙（`#FFC594`）和警示红（`#E5384F`），但烧录上真机后全部变为蓝色系。
  - 回正 [`s5m2_ui_render.h`](../../mods/sd_loader/s5m2_ui_render.h#L81-L90) 的 `ui_rgba_to_vg()` 为直接透传 `rgba` 后，真机颜色准确，但 QEMU 截图中橙色 `#FFC594` 显示为浅蓝 `#94C5FF`、红色 `#E5384F` 显示为蓝色 `#4F38E5`。
- **源码证据**：
  - **V3.7 固件反汇编**（`work/dec_v37_full/06_compress_pr_raw.bin`，基址 `0x11ca36000`）：`vgSetColor`（`0x11D5B72A0` -> `0x11D56CE44`）接收标准 Khronos `0xRRGGBBAA`，内部按 `(A << 24) | (B << 16) | (G << 8) | R`（小端内存序为 `R, G, B, A`，字序 `ABGR`）写入 Vivante GC355 寄存器 `0x2808`。
  - **QEMU 源码**：`s5m2-emulator/emulator/qemu/s5m2.c:397, 4312, 4349-4350, 4434-4440` 直接把 `regs[S5M2_VG_SOLID_COLOR]` 当成 `ARGB`（`0xAARRGGBB`）参与填充（`target_alpha_first` 时才 `bswap32`）和 `s5m2_argb_premultiply()` / `s5m2_argb_over()`，导致与真机 Vivante GC355 的 R/B 通道完全相反。
- **修复路线**：
  1. 在 `s5m2-emulator/emulator/qemu/s5m2.c` 核对 `s5m2_fb_camera_scanout` / `DisplaySurface` 格式与 `S5M2_VG_TARGET_FORMAT`（如 `0x10023` 与默认格式）及原厂菜单（蓝高亮、灰底、白字、黄/橙提示图标）的实际 `0x2808` 写入值。
  2. 将 `0x2808`（`S5M2_VG_SOLID_COLOR`）及 `s5m2_vg_draw_path` / `s5m2_vg_fill_coverage` / `s5m2_fb_camera_scanout` 中的颜色通道统一为与真机 Vivante GC355 一致的通道排列，确保**原厂蓝高亮/红录影点**与**自绘 `#FFC594` / `#E5384F`** 在同一字节序下同时正确，无需固件侧再做任何宏或 R/B 翻转兼容。
  3. **验收标准**：原厂拍照菜单蓝条、红色 `REC` 图标以及 `S5M2DK` OSD `#FFC594` / `#E5384F` 在不改 `ui_rgba_to_vg()` 的前提下，在 QEMU 与真机色彩完全一致。

### Q2 [P0]：GC355 命令流零延迟执行掩盖 `vgFlush()` vs `vgFinish()` 竞态

- **现象与隐患**：
  - 使用 `vgFlush()`（`0x11D580F90`）时，QEMU 里按键完全不闪烁；但真机每次按键重绘都会整屏黑闪一下。
- **源码证据**：
  - **V3.7 固件反汇编**：`vgFlush()`（`0x11D580F90`）调用 `gcoVG_Commit(vg, stall=0)`，立即返回；而原厂菜单/渲染路径在 `07_postboot1_r.bin`（`0x11ee61c94..0x11ee6a61c`）均在关键提交前调用同步 **`vgFinish()`（`0x11D581030`，`gcoVG_Commit(vg, stall=1)`）**。真机若不 `stall=1`，`eglSwapBuffers`（`0x11D536E9C`）异步翻页线程会在 GC355 清屏完成或绘制中间态把未绘完的黑缓冲推上 DISP GR1。
  - **QEMU 源码**：`s5m2.c:4573-4587` 在驱动提交前端地址写寄存器时即刻同步跑完整个 `s5m2_gpu_vg_stream()` 并拉起 `S5M2_GPU_VG_INTID`，命令流完成零延迟，因此任何只调 `vgFlush()` 未等完成的 bug 在 QEMU 上都会被掩盖。
- **修复路线**：
  1. 在 `s5m2.c` 保持默认快速模拟的同时，可增加调试开关（或日志警告）：当 Guest 提交 VG 路径绘制到当前显示 Surface 后未调用同步 stall/事件等待即翻转 `AVIO Layer 6` 地址时输出警告（或在特定环境变量下模拟 1 帧异步延迟），方便及早在 QEMU 暴露类似实机黑屏闪烁。

### Q3 [P0]：AVIO 仅扫描 `GR1`（Layer 6），缺失 `GR0`（CLUT8）叠加、硬件图层投票生效及非纯黑底图

- **现象与隐患**：
  - 真机测试暴露过两个仅在真机出现、QEMU 未暴露的显示问题：
    1. 对焦框、水平仪等处于 **`GR0`（`0x04`，Port-2 CLUT8）** 的组件叠放层级高于 `GR1`（`0x10`，OpenVG/GMW 菜单），无 `0x11CE2F6C0(disp, slot=19, 0xCC/0xFF, ...)` 图层投票时直接盖在插件 OSD 上；
    2. 按键置位 `VA_GMW_PLANE0_DIRTY` / `VA_GMW_FORCE_REDRAW` 导致前置重配循环把透明后缓冲推到屏幕上时，真机按键会闪出背后取景器画面，而 QEMU 背景常为黑且只读单层缓冲，不易肉眼察觉。
- **源码证据**：
  - `s5m2.c:412` 硬编码 `#define S5M2_RTOS_LCD_PLANE 0x415cf28e0ULL /* V3.7 AVIO output 0, layer 6 */`。
  - `s5m2.c:1471-1534`（`s5m2_fb_camera_scanout`）仅从 `plane + 8` 读取 `GR1` 主帧缓冲并叠加 `pic` / `fb->preview`，完全不扫描 `GR0`（CLUT8 平面），也不检查 DISP 图层启用/投票状态（`s5m2.c:3034-3110` 仅做了最简 vblank 与寄存器存取）。
- **修复路线**：
  1. 逆向确认 V3.7 AVIO 输出 0 的 `GR0`（CLUT8 调色板与像素地址偏移）及 `0x11CE2F6C0` 实际写入的 AVIO/DISP 使能掩码寄存器。
  2. 在 `s5m2_fb_camera_scanout` 中按真机 Z 轴 `Video (0x01/0x02) < GR1 (0x10) < GR0 (0x04)` 合成 `GR0`（支持至少常用调色板与透明色 `0`），并尊重图层使能/投票状态（当投 `0xCC` 关闭 `GR0` 与底层视频时，QEMU 画面上对应组件同步隐藏，否则复现对焦框穿透现象）。
  3. 为 LiveView 无图时提供可选非纯黑网格/棋盘/取景测试底图开关，使任何透明背板闪烁或清零竞态在 QEMU 截图中一目了然。

### Q4 [P1]：中文语言与简体中文字库（`FDL` B 块）回归缺失

- **现象与隐患**：
  - 本次验证曾出现英文下不明显、但系统层或中文模式值得关注的问题：`ui_u16_append_ascii` 将 UTF-8 字符串 `"ABI v8 · "` 逐字节扩成 UTF-16，导致截图中实际显示了 `ABI v8 Â· 5 Mod Â· 268KB`；同时简体中文字库布局宽度、折行与字体边界在全英文 QEMU 回归中完全未测。
- **源码证据**：
  - [docs/145 §2.2](../02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md) 已证明：`07+0x11EE54900` 仅在开机按 `0x1211786F0` 语言 ID 将对应语种的 FDL 字库分块加载到 `PA 0x423A9E000`（`0` 英文 / `2` 简体中文 `0xFDAE4` B）。`mods/verify_qemu.py` 默认使用英文 EEPROM 启动。
- **修复路线**：
  1. 在 `mods/verify_qemu.py` 新增至少 1 组简体中文语言模式 OSD 截图检查（或独立 `--verify-zh-osd` 烟雾用例），截图目视核对所有中文标题、开关标签（`开`/`关`/`关闭`）与页脚说明无超界截断、无方块缺字、无 UTF-8 扩宽乱码；顺带修复 [`s5m2_ui_mgr.h`](../../mods/sd_loader/s5m2_ui_mgr.h) 中 `"ABI v8 · "` 的 ASCII 拼接（改为纯 ASCII `|` 或宽字符 `u"·"`）。

### Q5 [P1]：存储介质差异（FAT32 回归卡 vs 真机 exFAT SDXC）

- **现象与隐患**：
  - 所有 QEMU 自动化卡镜像（如 `work/plugin-osd-isp/card-clean.raw`）均以 `DOS_FAT_32`（FAT32）挂载和读写；而用户 64GB 以上相机原卡在机内格式化后通常为 **exFAT**。两者目录遍历、8.3 短文件名大小写行为及剩余空间处理在 RTOS DFS 层路径不完全相同。
- **修复路线**：
  1. 在宿主工具与 QEMU 测试矩阵中增加一张轻量 **exFAT** 虚拟 SD 镜像用例，验证 `sd_loader`、`LIST.TXT`、`PS_MGR/ISPCLEAN` 加载以及 `UD_A.BIN`/`UD_B.BIN` 乒乓写入与恢复。

### Q6 [P1]：自动化脚本按键覆盖缺口（`S1` 半按快门等）

- **现象与隐患**：
  - `s5m2-emulator/AGENTS.md`（第 26 行）已明确模拟器支持 `空格`（半按快门 S1）与 `F`（全按快门 S2），但 [`mods/verify_qemu.py`](../../mods/verify_qemu.py) 当前仅在 Host C 单测验证了 `S5M2_K0_SHUTTER_HALF` / `S5M2_K0_SHUTTER_FULL` 的掩码处理，尚未在 QEMU 实机帧里发送 QMP 按键测试“打开 OSD -> 半按快门 -> OSD 关闭且底层菜单一并收起直接回到 LiveView (`osd=4097`)”。
- **修复路线**：
  1. 在 `mods/verify_qemu.py` Check 4 中确认 `space` 键映射到 `S5M2_K0_SHUTTER_HALF`，增加“打开 `S5M2DK` OSD 后按一次半按快门，断言 `ui_closed[3] == 0`、`vote == 0xff` 且 `cam.osd()[2] == 4097`”端到端用例。

### Q7 [P2]：固有硬件边界与已知研究开关（非 Bug，须严格区分验证边界）

以下能力受模拟器硬件模型范围限制，**永远需要在真机上完成最终验收**（不可仅凭 QEMU 通过即标为 `hw_verified`）：
1. **无真实传感器 / ISP 图像管线 / HEVC 编码与回放**（参见 [docs/121](../03-features/121-新增录制规格入口-五层表与包层.md)、[docs/123](../03-features/123-回放信息页缺项与修复.md)、[docs/129](../03-features/129-A2移植交接-2026-12-07.md)、[docs/145](../02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md)）：
   - `CineLike A2`、`ARRI LogC3` 的实际 3D LUT / 色调曲线成片色彩、`MP4 Lite 4K60` 实际封装与 `ffprobe` 码率/帧率，以及 **`ISPCLEAN` 各项 3DNR/YNR/EdgeNR/CNR/Sharpening/30m 解除的实际成片降噪锐化观感与长期热稳定性**，必须在真机实拍确认。
2. **自定义 RTOS 块环境开关**（`s5m2.c:7434-7435`）：
   - 对改写过的 `compress_pr` 需传 `S5M2_ALLOW_CUSTOM_BLOCK=1`；真机上是否可通过固件验证仍取决于 `loader1-optA` + `policy=1` + `boot_guard` / `nand_boot_guard`。
3. **跨断电 EEPROM/NAND 持久化需显式 `--nand-writeback`**（参见 [docs/126](../03-features/126-S5M2-A2移植-测法与载荷格式.md)、[docs/129](../03-features/129-A2移植交接-2026-12-07.md)）：
   - QEMU 默认仅读写内存副本不回写 NAND；验证真机跨断电与无卡回退必须像现在的三启动矩阵一样显式执行 `Boot 1 (--nand-writeback --test-poweroff) -> Boot 2A / Boot 2B`。

---

## 3. 建议集中修复批次

- **第一批（先消除与真机渲染/图层结论相反的高危误导）**：`Q1`（`0x2808` ABGR 统一）+ `Q3`（AVIO `GR0` 叠加与图层投票尊重）+ `Q2`（未 sync 提交告警/延迟测试模式）。
- **第二批（补齐回归盲区与真机一致性细节）**：`Q4`（简体中文 FDL 测试 + `s5m2_ui_mgr.h` 的 `Â·` 乱码修复）+ `Q6`（QEMU `S1` 半按快门退出测试）+ `Q5`（exFAT 卡镜像烟雾测试）。
