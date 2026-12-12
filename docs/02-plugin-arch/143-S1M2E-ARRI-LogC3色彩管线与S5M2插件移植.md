# 143 · S1M2E ARRI LogC3 色彩管线定位与 S5M2 L3 插件化移植（`LOGC3.LMD`）

> **关联代码**：[`mods/arri_logc3/__init__.py`](../../mods/plugins/arri_logc3/__init__.py)、[`mods/arri_logc3/build_plugin.py`](../../mods/plugins/arri_logc3/build_plugin.py)、[`mods/arri_logc3/logc3_plugin.c`](../../mods/plugins/arri_logc3/logc3_plugin.c)、[`mods/sd_loader/test_plugin_arch.py`](../../mods/sd_loader/tests/test_plugin_arch.py)、[`mods/verify_qemu.py`](../../mods/verify_qemu.py)
> **证据目录**：[`docs/evidence/plugin-logc3/`](../evidence/plugin-logc3)
> **前置规范**：[docs/125](../03-features/125-S1M2E-CineLike-A2-色彩管线.md)、[docs/138](138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md)、[docs/142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、[docs/148](148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)

---

## 1. 结论总览

已完成 **S1M2E V1.5** 固件中 **ARRI LogC3（Photo Style ID `0x25`）** 完整色彩管线与 UI 资产的定位，并在 **S5M2 V3.7** 上以纯 L3 热加载插件 **`LOGC3.LMD`（Slot 10 @ `0x102B20000`，`84,184 B`）** 落地移植——**零改动 Stage-1 L1 NAND 与 L2 Core（`S5M2DK.LMD`）**，并实现了与已发布的 **`LITE60.LMD` + `CINEA2.LMD`** 三插件热共存：

- **QEMU 三阶段双启动闭环通过**：
  - **Boot 1**：`LITE60.LMD` + `CINEA2.LMD` + `LOGC3.LMD` 三插件同载（`loaded=3, failed=0, rb=336/512, hook_sites=3, hook_nodes=5, gset_count=21`），依次通过 Check 1（`Cinelike A2` 拍照/Q.Menu）、Check 2（`MP4 Lite 4K 59.94p` + `CNEA2` 视频/Q.Menu）与 Check 3（`ARRI LogC3` `0x1F` 拍照选择条/主菜单/Q.Menu + 视频取景器 `ISO AUTO 640` / Q.Menu / 主菜单），关机 `PRE_FLUSH` 自动由 `0x01F9 / 0x1F` 写回原厂 `0x01F8 / 0x00` 且全量回滚 336 条补丁；
  - **Boot 2A（带卡冷启动）**：`ext6=(21, 2, 0, 0)`，`eep_qid=0x01f9` 与 `eep_ps=0x1f / live_ps=0x1f` 自动恢复并亮灯进入取景器（`LogC3` + `4K 59.94p` + `ISO AUTO 640`）；
  - **Boot 2B（拔卡冷启动）**：`ext6=(0, 0, 0, 0)`，纯净回退至原厂 `STD.` + `3.8K 29.97p`（`0x00 / 0x01F8`）；
  - 三次运行 `uart.log` 均零内核恐慌或异常。
- **Host 单元测试通过**：80/80 全部通过（含合成与真实 S1M2E 资产 `LOGC3.LMD` LMOD v1/v2 构建、Capstone 零 FP/SIMD/LSE 审计与 CRC32 校验）。

---

## 2. S1M2E V1.5 ARRI LogC3 数据全景定位

在 `work/dec_s1m2e_full/` 中逆向定位出的 ARRI LogC3 全部核心数据与 ISP 控制点如下（`06_compress_pr_raw.bin` 基址 `0x11D3D6000`）：

| 层级 | S1M2E 定位（偏移 / 地址） | 规格 / 指纹 | 说明 |
|---|---|---|---|
| **Photo Style ID / Name** | `06+0x1EB0428` (`evm_filmmode`) | `key = 0x25` → `"LOGC3"` (`06+0x1EB0850`) | — |
| **多语言标题** | `07+0x52E060` | `"ARRI LogC3"`（UTF-16LE） | 29 国语言统一显示字符串 |
| **EXIF MakerNote ID** | `06+0x1EB05B8` | `0x25 → 0x17` | 写入照片 EXIF 与回放 `DISP` 识别 |
| **17³ R2Y 3D LUT** | `06+0x2161480` | `0xE64C` (`58,956 B`)，`sha256[:12]=3d8d19f52733` | Path A 查表 `06+0x20FB5B4[0x25] → 0x8B4D18 → 0x8B2C30` 及 Path B 直连 `0x8B7E5C` |
| **49 点 LogC3 OETF 色调曲线** | `06+0x1E8BBC0` (`desc[0x65]` @ `0x1E85488+0x65*0x48`) | `0xD0` (`208 B`)，`hdr=(3633,10,0,0,64853,0)` | `x=0..16383 → y=0..782`；`desc[0x66]` @ `0x1E8BAF0` 与之相同 |
| **`0x424` 色彩矩阵 / 色度表** | `06+0x1E926A0` (`0x1E8E460 + 0x10*0x424`) | `0x424` (`1,060 B`)，`sha256[:8]=874372e1` | `m1=(-28,-45,16,-15,-15,24,0,0,-8)`；注：S1M2E 与 S5M2 V3.7 的 V-Log 色彩表（`sha=14e793a0`）与 17³ 立方（`sha=ef4eeb30ee72`）逐字节一致 |
| **R2Y 输出缩放与 10-bit 黑电平基座** | `06+0x8B5C20 → 0x8B6920` 及 `06+0x8B54D8 → 0x8B7180` | 输出缩放 `w0=0x331 (817)`, `w1=0xDC (220)`, `w2=0x40 (64)`；Full Range `mode=2` + 10-bit 黑电平偏置 **`0x5F`（95）**（对比 V-Log `0x80` / 128） | 已通过 `PS_MGR.LMD` `06+0x80E6F8`（Pedestal）与 `06+0x80E430`（Full-Range `mode=2` + `0x5F` 黑电平偏置）完整镜像接入 S5M2 |
| **曝光 / ISP DR 偏移** | `06+0x30BF58` 及 4 处 ISP DR 点（`0x898FC0`, `0x8A3E80`, `0x8A7530`, `0x8A77A8`） | **`-0x22B`**（555，~2.17 EV，对比 V-Log `-0x2AB`） | 控制传感增益基线、高光余量与 Dual Native ISO 联动 |
| **共享 `is_vlog \|\| is_logc3` 标志** | `06+0xA4F750`、`0xA509F0` | 合成 `tst w, #0xff00ff00`（覆盖 ~48 处 `pq_*` 调用点） | 对齐 S5M2 `06+0x984708` / `0x984E70` |
| **（附）33³ `ARRI 709` 监看 LUT** | `06+0x1FF2ED0` | `0x34A60` (`215,648 B`)，`sha256[:12]=ddf048089781` | 20 B 头 `+0x10 = 0x25`，R-fastest 33³ 16-bit；对应字符串 `"ARRI 709"` 位于 `06+0x126EE60`（已导出为 `work/plugin-logc3/ARRI_709.cube`） |

---

## 3. S5M2 移植设计与关键工程问题排查

### 3.1 槽位、ID 与插件资产布局
- **加载槽位**：Slot 10（`0x102B20000`，256 KiB；代码段 `84,120 B`，`.bss` `48,312 B`，总占 `132,432 B`）。
- **S5M2 映射 ID**：Photo Style ID `0x1F`（S5M2 空闲槽）、EXIF ID `0x17`、色调曲线描述符 `0x63`、色彩表索引 `0x14`、标题 RID `0x081B`（`"ARRI LogC3"`）、大小图标 RID `0x35AA` / `0x35AB` → GID `0x1327` / `0x1328`。
- **原生 OpenVG `fmt=11` 图标合成**：由 [`mods/arri_logc3/build_plugin.py`](../../mods/plugins/arri_logc3/build_plugin.py) 从 S5M2 原厂 `27_osddata` 拆解 `VLOG`（`0x1A20`/`0x1A21`）、`CNED2`（`0x1C30`/`0x1C34`）与 `MY3`（`0x1815`）矢量图元，按外框 `37×15`（小）与 `52×24`（大）无依赖合成为纯原厂矢量格式，经 4096 B 缓冲消除编译期常量折叠陷阱后驻留 Slot 10 `.bss`。

### 3.2 三插件热共存排查与解决记录（免改 `S5M2DK.LMD` / `CINEA2.LMD`）
1. **`DFS_Mount` 二次重入时 `CINEA2.LMD` 自检失败（`init_rc=-9`）**：
   - 最初 `LOGC3.LMD` 直接把 `06+0x4B025C`（`OFF06_TONE_LIMIT`）由 `cmp w0, #0x62` 改写为 `#0x63`，导致第二次 `DFS_Mount` 重入时已发布的 `CINEA2.LMD` `is_06_07_active()` 检查失败并返回 `-9`。
   - **修法**：保持 `06+0x4B025C` 原样不动，改为钩住紧随其后的 `06+0x4B0260`（`b.hi 0x4B04B8`），在代码洞内实现「`w0 <= limit`（`b.ls`）或 `w0 == 0x63`（`b.eq`）继续，否则跳 `0x4B04B8`」，彻底兼容 `CINEA2.LMD`。
2. **Q.Menu（`12_postboot1`）链式表合并与动态锚点**：
   - `LOGC3.LMD` 在 `verify_all_anchors()` 与 `apply_07()` 中改为从字面量动态读取当前表指针并追加 `0x1F` 行（`QMENU_GRID`、`QMENU_TITLE`、`PB12_SM`、`Q_TITLE64`、`Q_ICON64`、`Q_LBL8` 及 `QMENU_STRIP_ICON_LIT`），既可独立加载，也可在 `CINEA2.LMD` 之后无缝叠装。
3. **V-Log 授权门控（`06+0x5FE830`）与 `g_settings[0x4F01+0x1F]` 显隐门控**：
   - `06+0x56BD70` 若把 `0x1F` 映射到 `0x0A`（V-Log），在 `0x10F890002 == 0` 的未激活机身上会被 `06+0x5FE830` 隐藏；改为与 `CINEA2` 一致映射到 `0x0F`（`Cinelike D2`）绕过菜单门控（色彩/曲线/曝光/DR/EXIF 仍全部走 `0x1F`）。
   - 同时发现 S5M2 V3.7 在 `DFS_Mount` 之后会由 RTOS 初始化把 `g_settings + 0x4F01 + 0x1F`（`0x116091B00`）写为 `0x00`（隐藏），致使 `MAIN_TAB` 对 `0x1F` 记 `state=1`。最终在 [`logc3_plugin.c`](../../mods/plugins/arri_logc3/logc3_plugin.c) 用代码洞 Hook 接管三处读取指令（`06+0x56BFB0`、`06+0x56C09C`、`06+0x56C698`），对 `0x1F` 直接返回 `1`，彻底消除启动时序依赖并在关机时自动恢复原指令。

---

## 4. Core ABI v6 受保护设置接入

按 [docs/142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md) 强制规范，[`logc3_plugin.c`](../../mods/plugins/arri_logc3/logc3_plugin.c) 登记全部 `0x1F` 持久化与活体槽位：
- **Setter Hooks（P1.2 `hook_inline`）**：`VA_FN_SET_PHOTO_STYLE` (`0x11CFA85A0`) 与 `VA_FN_SET_EEP_PS` (`0x11CFA2AE0`) 触发 `guarded_setting_sync("logc3")` 运行期边沿同步写卡；
- **登记槽位**：`gs_ps_main`（`0x10F81F0CB`）、`gs_ps_vidsep`（`0x10F81F6B5`）、`gs_ps_ia`（`0x10F82048D`）、`gs_ps_flt`（`0x10F81F0CC`）以 `fallback_val = 0x00` 登记 `RESTORE_ON_BOOT`；`gs_ps_lut_p` / `gs_ps_lut_v`（`0x10F8200EF..F0`）以 `fallback_val = 0x0A` 登记；活体镜像 `0x11608D9EC`、`0x11608D9F7`、`0x116091ADF`、`0x116090E08` 及 `My Photo Style 1..10` 与模式档位表在 `PRE_FLUSH`/`POWER_OFF` 时由 `logc3_on_deinit()` 清回原厂且 **零 SD I/O**。

---

## 5. 全量验证实测

### 5.1 QEMU 三插件全功能回归 + Boot 2A/2B 矩阵（基于 Pure-L1 `work/p31-heap/out-pass/nand-cold.raw`）

1. **Boot 1（`LITE60.LMD` + `CINEA2.LMD` + `LOGC3.LMD` 共存 + 开关机回退与 NAND 写回）**：
   - Ledger：`loaded=3 failed=0 kv_slot=2 kv_gen=12 kv_flushes=9 rb=336 backup=5840`，`ext5: hook_sites=3 hook_nodes=5 cave_chunks=3 cave_bytes=48`，`ext6=(21, 0, 10, 0)`；
   - `Check 1 + 2`：`Cinelike A2` 拍照选择器/Q.Menu（`tile_dark=740 name_px=1211 strip_cyan=764`）+ 视频 `4K 59.94p` / `3.8K 29.97p` 切换与视频 Q.Menu 全部通过；
   - `Check 3`：`ARRI LogC3`（`0x1F`）拍照选择器 + 拍照主菜单 + 拍照 Q.Menu（`tile_dark=642 name_px=1381 strip_cyan=663`）+ 视频取景器（`LogC3` + `ISO AUTO 640`）+ 视频 Q.Menu + 视频主菜单全部通过；
   - `PRE_FLUSH` 后关机审计：`eep_qid=0x01f9, style=0x1f` 精确退回 `0x01f8, style=0x00`，`ext6=(0, 0, 10, 6)`，`rolled=336`；`05/06/07/12/LOGC3` 全量指针与指令恢复原厂字节（含 `06+0x41E8A700E=0xFFD8`、`06+0x41D2477E8=0x11E729D70`、`06+0x41CFA1FB0=0x397C0421`、`0x416091B00=0x00`）。
2. **Boot 2A（带卡冷启动 · `--verify-auto-restore --expect-restored --expect-style-id 0x1F`）**：
   - `eep_qid=0x01f9 live_qid=0x01f9 eep_ps=(0x1f,0x00) live_ps=0x1f ext6=(21, 2, 0, 0)`；取景器顶部显示 `LogC3` 与 `MP4L 4K 420/10-L 59.94p APS-C`。
3. **Boot 2B（拔卡冷启动 · `--no-card --verify-auto-restore --expect-stock`）**：
   - `eep_qid=0x01f8 live_qid=0x01f8 eep_ps=(0x00,0x00) live_ps=0x00 ext6=(0, 0, 0, 0)`；取景器纯净显示 `STD.` 与 `MP4L 3.8K 420/10-L 29.97p FULL`。

#### 关键截图证据

````carousel
![ARRI LogC3 拍照选择器](../evidence/plugin-logc3/10-photo-logc3-selector.png)
<!-- slide -->
![ARRI LogC3 拍照主菜单](../evidence/plugin-logc3/11-photo-logc3-mainmenu.png)
<!-- slide -->
![ARRI LogC3 拍照 Q.Menu](../evidence/plugin-logc3/11b-photo-qmenu-logc3.png)
<!-- slide -->
![ARRI LogC3 视频取景器](../evidence/plugin-logc3/12-video-logc3-liveview-38k30.png)
<!-- slide -->
![ARRI LogC3 视频 Q.Menu](../evidence/plugin-logc3/12b-video-qmenu-logc3.png)
<!-- slide -->
![ARRI LogC3 视频主菜单](../evidence/plugin-logc3/13-video-logc3-mainmenu.png)
<!-- slide -->
![Boot 2A 带卡冷启动自动恢复](../evidence/plugin-logc3/boot2a-video-logc3-4k60.png)
<!-- slide -->
![Boot 2B 拔卡冷启动纯净原厂](../evidence/plugin-logc3/boot2b-video-stock.png)
````

### 5.2 待实机补充（未宣称真机验收）
- 已在 [docs/144](144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md) 中补齐之前遗漏的 S5M2 `06+0x80E430` R2Y Full Range（`mode=2`）与 10-bit 黑电平偏置 **`0x5F`（95）** Hook（现已覆盖 3×3 CC0、49 节点 Gamma、17³ 3D LUT、Pedestal `0x331/0xDC/0x40`、`mode=2 + 95` 黑电平及 `-0x22B` 曝光/DR 偏移）；进一步的深层 ISP/架构审计与修复台账见 [docs/148](148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)。
- 本文档与 `docs/144` 所有结果均已在 **QEMU + Pure-L1 底座** 上完成 Boot 1 → Boot 2A → Boot 2B 端到端闭环；真实 S5M2 V3.7 机身上卡实拍（灰卡/色彩实测及搭配 `ARRI_709.cube`）验证尚待实际拍摄确认（当前仅限 QEMU 已验证，按台账门控规范不得标为 `hw_verified`）。
