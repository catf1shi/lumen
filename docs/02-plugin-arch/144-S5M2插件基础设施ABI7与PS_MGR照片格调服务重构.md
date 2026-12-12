# 144 · S5M2 插件基础设施 ABI v7 与 `PS_MGR` 照片格调单写者服务重构

> **关联代码**：[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)、[`mods/sd_loader/core_main.c`](../../mods/sd_loader/core_main.c)、[`mods/sd_loader/s5m2_hook.h`](../../mods/sd_loader/s5m2_hook.h)、[`mods/sd_loader/s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h)、[`mods/photo_style_mgr/`](../../mods/photo_style_mgr)、[`mods/cinelike_a2/`](../../mods/plugins/cinelike_a2)、[`mods/arri_logc3/`](../../mods/plugins/arri_logc3)
> **证据目录**：[`docs/evidence/plugin-psmgr/`](../evidence/plugin-psmgr)
> **前置规范**：[docs/137](137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md)、[docs/138](138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md)、[docs/142](../01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)、[docs/143](143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/148](148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)

---

## 1. 结论总览

在 **零改动 Stage-1 L1 NAND**（复用 `work/p31-heap/out-pass/nand-cold.raw`）前提下，完成从「各照片格调插件各自硬编码槽位并互打 `05/06/07/12` 表补丁」向「**L2 Core ABI v7 插件间服务总线 + LMOD v2 `--reloc` + `PS_MGR.LMD` 单写者（Single-Writer）服务**」的架构升级：

1. **L2 Core ABI v7（[`S5M2DK.LMD`](../../mods/sd_loader/core_main.c)，`31,768 B < 32 KiB`）**：
   - 新增 `service_register(name, ptr)` / `service_get(name)` 插件间服务发现总线（上限 `S5M2_CORE_MAX_SERVICES = 16`）；
   - 将 `06+0x832060`（紧邻 `06+0x8125F4` `OFF06_R2Y_JBASE` `±128 KiB` 内）与 **7 个经 `07_postboot1` 逐字节核验全零的 Erratum-843419 代码洞** 并入 `s5m2_cave_init_v37()`（`S5M2_CAVE_MAX_REGIONS = 40`）；
   - 修正 `core_main.c` 卸载/关机清理顺序：先完成 `rb[]` 指令与表指针回滚，**之后再调用 `s5m2_cave_free_owner()` / `s5m2_cave_free_all()` 清零代码洞**，防止回滚前仍在执行的分支落入已清零洞区。
2. **全 L3 插件默认切换 LMOD v2 `--reloc`**：
   - `LITE60.LMD`（`7,536 B`）、`PS_MGR.LMD`（`22,848 B`）、`CINEA2.LMD`（`65,292 B`）、`LOGC3.LMD`（`65,108 B`）默认全部生成无固定加载地址的 `ABI=2 (FLAG_RELOC)` 可重定位包，四插件严格紧凑排布于 Arena Seg 0 `[0x102A60000, 0x102AA0000)`（`arena_used = 262,144 B`），彻底消除固定槽位冲突（保留显式传 `slot` 时的 v1 兼容分支）。
3. **`PS_MGR.LMD` 单写者照片格调服务 + 纯声明式插件**：
   - [`mods/photo_style_mgr/`](../../mods/photo_style_mgr) 唯一接管 `05/06/07/12` 共 10 处 P1.2 动态 Hook、**25 处**表驱动代码洞 Stub（含补齐 S1M2E LogC3 对齐的 `06+0x80E430` Full-Range `mode=2` + 10-bit `0x5F`/95 黑电平偏置）、常驻 `.bss` UI/ISP/EXIF/Tone/Color 表及 `PRE_FLUSH`/`POWER_OFF` 深层回退清扫；
   - [`cinea2_plugin.c`](../../mods/plugins/cinelike_a2/cinea2_plugin.c)（1,429 → 精简为纯声明式描述）与 [`logc3_plugin.c`](../../mods/plugins/arri_logc3/logc3_plugin.c)（1,716 → 精简为纯声明式描述 + `.r2y_blk_offset = 0x005Fu`）启动时通过 `api->service_get("ps_mgr")->register_style(&desc)` 幂等注册；
   - 新增扩展一个自定义照片格调不再需要触碰任何 `05/06/07/12` 补丁点或新增代码洞冲突。
4. **Host 与 QEMU 全矩阵验收（仅 `qemu_verified`，尚未上真机实测）**：
   - **Host 单元测试**：**88/88 PASS**（含 `06+0x80E430` `0xB913E730` Capstone 反汇编自检）；
   - **QEMU Boot 1（4 插件全功能回归 + `PRE_FLUSH`/`POWER_OFF` 写回）**：`Cinelike A2` + `MP4 Lite 4K 59.94p / 3.8K 29.97p` + `ARRI LogC3` 全通过，`rb=213` / `cave_chunks=38`（含 `06+0x80E430` 加固与关机恢复 `0x39473A60` 断言，较重构前三插件 `rb=336` 减少 36.6% 补丁项）；
   - **QEMU Boot 2A（带卡冷启动自动恢复）**：`LogC3`（`0x1F`）与 `4K 59.94p`（`0x01F9`）自动恢复亮屏；
   - **QEMU Boot 2B（拔卡冷启动纯净回退）**：纯净回退至原厂 `STD.`（`0x00`）+ `3.8K 29.97p FULL`（`0x01F8`）；
   - **QEMU 逆序加载（`LOGC3.LMD` 先于 `CINEA2.LMD`，基础设施基准测试）**：`loaded=4 failed=0`，`hook_sites=11, cave_chunks=37, gset_count=21, arena_used=262144`（加 `06+0x80E430` 前同版服务总线顺序无关性验证）。

---

## 2. Step 1：Core ABI v7 与 `07_postboot1` 代码洞扩充

### 2.1 `service_register` / `service_get` 与生命周期护栏
在 [`core_api.h`](../../mods/sd_loader/core_api.h)、[`s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h) 与 [`core_main.c`](../../mods/sd_loader/core_main.c) 中升级：
- `S5M2_CORE_API_VER = 7u`，在 `struct s5m2_core_api` 末尾追加两个函数指针：
  - `int (*service_register)(const char *name, void *ptr);`
  - `void *(*service_get)(const char *name);`
- `struct core_service_entry services[16]` 存放于 `S5M2_CORE_RT_VA`（`0x102A55000`，44 KiB `_Static_assert` 内），不占用额外 DRAM 分段：
  - 同名服务仅允许同一 `owner_slot` 幂等覆盖（`DFS_Mount` 二次重入场景），跨 `owner_slot` 碰撞返回 `-2` 拒绝；
  - 新增 `core_service_owner_count(owner_slot)` 阻止仍对外暴露服务的插件被 One-Shot 回收内存；
  - 关机路径在 `core_run_deinit_callbacks()` 与 `core_rollback_all()` **完成并清点后**，统一触发 `s5m2_cave_free_owner()` / `s5m2_cave_free_all()` 与 `services[]` 清零。

### 2.2 新增 8 个 Erratum-843419 代码洞（`S5M2_CAVE_MAX_REGIONS = 40`）
在 [`s5m2_hook.h`](../../mods/sd_loader/s5m2_hook.h) 中核验 S5M2 V3.7 原厂 `06_compress_pr` 与 `07_postboot1` 首字节守卫分支 `0x14000400`（`b +0x1000`）与洞体全零后纳入管理（仍排除传统 v1 占用的 `06+0x818028`、`07+0x0A60B0`、`07+0x0AF078`）：

| 分区 + 偏移 | `guard_va` | `base_va` | 可用 `size` | 用途说明 |
|---|---|---|---|---|
| `06+0x832060` | `0x11D268060` | `0x11D268070` | `4,080 B` | 位于 `OFF06_R2Y_JBASE`（`06+0x8125F4`）`±128 KiB` `i16` 跳转范围内，供动态 R2Y Path A Stub 分配 |
| `07+0x0C8480` | `0x11EE7E480` | `0x11EE7E490` | `4,080 B` | `07_postboot1` P1.2 Hook / Mid-Cave 池 |
| `07+0x0D20B8` | `0x11EE880B8` | `0x11EE880D0` | `4,064 B` | 同上 |
| `07+0x0DE32C` | `0x11EE9432C` | `0x11EE94340` | `4,064 B` | 同上 |
| `07+0x1F20E0` | `0x11EFA80E0` | `0x11EFA80F0` | `4,080 B` | 同上（实测 P1.2 4 处 `07` Hook Stub 自动就近落入此处） |
| `07+0x28F7D8` | `0x11F0457D8` | `0x11F0457F0` | `4,064 B` | 同上 |
| `07+0x2924A0` | `0x11F0484A0` | `0x11F0484B0` | `4,080 B` | 同上 |
| `07+0x29CC68` | `0x11F052C68` | `0x11F052C80` | `4,064 B` | 同上 |

---

## 3. Step 2：`PS_MGR.LMD` 单写者架构与纯声明式插件

### 3.1 四插件 LMOD v2 内存分布（`arena_used = 262,144 B`）
构建产物均通过 `tools/build_lmod.py` Capstone 零 FP/SIMD/LSE 审计与 `R_AARCH64_ABS64` 重定位表生成：

| 插件 | `ABI / flags` | 文件大小 | 运行代码段 (`code_size`) | `.bss` | Reloc 数 | QEMU 分配基址（正序） |
|---|---|---|---|---|---|---|
| [`PS_MGR.LMD`](../../mods/photo_style_mgr/build_plugin.py) | `2 / reloc=1` | `22,848 B` | `22,656 B` | `87,504 B` | `32` | `0x102A60000` |
| [`LITE60.LMD`](../../mods/plugins/mp4lite_4k60/lite60_plugin.c) | `2 / reloc=1` | `7,536 B` | `7,472 B` | `10,534 B` | `0` | `0x102A7B000` |
| [`CINEA2.LMD`](../../mods/plugins/cinelike_a2/build_plugin.py) | `2 / reloc=1` | `65,292 B` | `65,176 B` | `0 B` | `13` | `0x102A80000` |
| [`LOGC3.LMD`](../../mods/plugins/arri_logc3/build_plugin.py) | `2 / reloc=1` | `65,108 B` | `65,008 B` | `0 B` | `9` | `0x102A90000` |

### 3.2 `PS_MGR.LMD` 接管的共享资源与工作流
1. **一次性锚点校验与重定位表拷贝**（[`ps_mgr_tables.h`](../../mods/photo_style_mgr/ps_mgr_tables.h)）：
   - 仅 `PS_MGR.LMD` 检验 `05/06/07/12` 原厂锚点并将 `MAIN_TAB`、`SHORT_TAB`、`TONE_DESC`、`COLOR_TAB`、`EXIF_TAB`、`u16_tabs[6]`、`PARENT_TAB`、`PB_TAB[2]`、`INFO_TAB[2]`、`QMENU_GRID`、`QMENU_TITLE`、`PB12_SM`、`Q_TITLE64`、`Q_ICON64`、`Q_LBL8` 共 20+ 张表一次性搬移到 `.bss` 并重指全固件字面量。
2. **10 处 P1.2 `hook_inline` 链表动态钩子**（[`ps_mgr_plugin.c`](../../mods/photo_style_mgr/ps_mgr_plugin.c)）：
   - `06+0x56BD70`（资格代理 `elig_proxy_id`）、`06+0x56C270`（`is_cinelike_06`）、`06+0x56C260`（`is_vlog_06`）、`06+0x4A0A60`（`exif_writer`）、`0x11CFA85A0` & `0x11CFA2AE0`（Core ABI v6 Setter 边沿同步 `guarded_setting_sync`）、`07+0x17A060` / `0x17A130`（多语言或通用 `rid_title` 字符串分发）、`07+0x17A240`（OpenVG `GBASE5` 常驻图标免 NAND 按需分页）、`07+0x110A10`（`is_cinelike_07`）。
3. **25 处表驱动中段代码洞 Stub**（[`ps_mgr_caves.h`](../../mods/photo_style_mgr/ps_mgr_caves.h)）：
   - 由 `api->cave_alloc()` 动态申请并执行 `api->flush_icache()`（严禁对 active chunk 调用 `patch_zero_fill`），包含：色调上限 (`06+0x4B0260`)、动态色调 `switch` (`06+0x4B1018`, 支持 4 档 Cinelike 与单曲线 Log)、EXIF 表遍历上限 (`06+0x572D6C`)、R2Y Path B 分发与 Log 参数 (`06+0x8104E4` / `0x80DF00`)、R2Y Full-Range `mode=2` 与 10-bit 黑电平偏置 (`06+0x80E430`，通过 `.r2y_blk_offset = 0x5F` 写入 `[x25, #0x13E0]=2` 与 `[x25, #0x13E4]=0x5F` 后合流至 `06+0x80E488`)、Pedestal 查表 (`06+0x80E6F8`)、3 处 Show-bit 旁路 (`06+0x56BFB0` / `0x56C09C` / `0x56C698`)、2 处 ISP `is_vlog` 合成 (`06+0x984708` / `0x984E70`)、曝光偏移与 4 处 ISP DR (`06+0x2F7210` / `0x7E739C` / `0x7F678C` / `0x803EAC` / `0x803EB8`) 及 8 处 Cinelike `-0x100` DR 检查。
4. **受保护设置与顺序无关幂等注册**：
   - `ps_mgr->register_style(&desc)` 动态分配 `color_idx`（`0x14+`）、`tone_case_id`（`0x24+`）与 `TONE_DESC` 槽位（`0x5F+`），按注册者各自 `owner_slot` 绑定 Core ABI v6 受保护槽位（`gs_ps_main` 等），并在 `PRE_FLUSH`/`POWER_OFF` 执行 `ps_mgr_on_deinit()` 深层清扫；
   - 因为只有 `PS_MGR.LMD` 修改共享表和洞口，`CINEA2.LMD` 与 `LOGC3.LMD` 可按任意先后顺序加载且互不干扰。

---

## 4. 验证证据（Host + QEMU 四阶段全矩阵）

> 验证状态：**`qemu_verified`**（已在 QEMU + Pure-L1 底座完成全矩阵闭环；真机 S5M2 V3.7 实拍验证尚待上机）。后续面向 A2 与 LogC3 的深度 ISP/缓存键/热重载审计与修复台账见 [docs/148](148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md)。

### 4.1 关键测试指标

| 检查项 | 核心观测输出 | 结果 |
|---|---|---|
| **Host 单元测试全集**（`mods/test_mods.py` + `tools/test_*.py` + `mods/sd_loader/test_*.py`） | `Ran 88 tests in 14.062s — OK`（含 ABI v7 服务总线、8 个新洞原厂全零验证、`PS_MGR`/`CINEA2`/`LOGC3` LMOD v2 `--reloc` 与 `06+0x80E430` Stub Capstone 检查） | **88/88 PASS** |
| **QEMU Boot 1**（`PS_MGR` + `LITE60` + `CINEA2` + `LOGC3` + `--verify-logc3 --test-poweroff --nand-writeback`） | `loaded=4 failed=0`, `rb=213`, `backup=5316`, `hook_sites=11`, `cave_chunks=38 (1888 B)`, `gset_count=21`, `arena_used=262144`；Check 1 (`Cinelike A2`)、Check 2 (`4K 59.94p` / `3.8K 29.97p`)、Check 3 (`ARRI LogC3` `0x1F` + Q.Menu `tile_dark=642 name_px=1381` + `06+0x80E430` 激活/恢复 `0x39473A60`) 全过；`[PWROFF]` 回退 `0x01F8/0x00`、`rolled=213`、`arena_used=0` | **PASS**（`Year : 2023`, 0 panics） |
| **QEMU Boot 2A**（带 Boot 1 卡冷启动 · `--verify-auto-restore --expect-restored --expect-style-id 0x1F`） | `eep_qid=0x01f9`, `live_qid=0x01f9`, `eep_ps=(0x1f,0x00)`, `live_ps=0x1f`, `ext6=(21, 2, 0, 0)`, `rb=214`, `cave_chunks=38`；取景器顶部显示 `LogC3` + `MP4L 4K 420/10-L 59.94p APS-C` | **PASS**（`Year : 2023`, 0 panics） |
| **QEMU Boot 2B**（拔卡冷启动 · `--no-card --verify-auto-restore --expect-stock`） | `eep_qid=0x01f8`, `live_qid=0x01f8`, `eep_ps=(0x00,0x00)`, `live_ps=0x00`, `ext6=(0, 0, 0, 0)`；取景器纯净显示 `STD.` + `MP4L 3.8K 420/10-L 29.97p FULL` | **PASS**（`Year : 2023`, 0 panics） |
| **QEMU 逆序加载**（`LIST.TXT`: `PS_MGR`, `LITE60`, `LOGC3`, `CINEA2`，ABI v7 基线） | `rec2='LOGC3.LMD' @ 0x102a80000`, `rec3='CINEA2.LMD' @ 0x102a90000`；`loaded=4 failed=0`, `rb=212`, `hook_sites=11`, `cave_chunks=37`, `gset_count=21`, `arena_used=262144` | **PASS**（`Year : 2023`, 0 panics） |

### 4.2 截图证据

````carousel
![Boot 1 Cinelike A2 拍照选择器](../evidence/plugin-psmgr/boot1-01-photo-a2-selector.png)
<!-- slide -->
![Boot 1 MP4 Lite 4K 59.94p 菜单](../evidence/plugin-psmgr/boot1-06-mp4lite-4k60.png)
<!-- slide -->
![Boot 1 Cinelike A2 + MP4L 4K60 取景器](../evidence/plugin-psmgr/boot1-08-liveview-a2-4k60.png)
<!-- slide -->
![Boot 1 ARRI LogC3 拍照选择器](../evidence/plugin-psmgr/boot1-10-photo-logc3-selector.png)
<!-- slide -->
![Boot 1 ARRI LogC3 拍照 Q.Menu](../evidence/plugin-psmgr/boot1-11b-qmenu-logc3.png)
<!-- slide -->
![Boot 1 ARRI LogC3 视频取景器](../evidence/plugin-psmgr/boot1-14-video-logc3-liveview.png)
<!-- slide -->
![Boot 2A 带卡冷启动自动恢复 LogC3 拍照](../evidence/plugin-psmgr/boot2a-00-photo-logc3.png)
<!-- slide -->
![Boot 2A 带卡冷启动自动恢复 LogC3 + 4K60 视频](../evidence/plugin-psmgr/boot2a-01-video-logc3-4k60.png)
<!-- slide -->
![Boot 2B 拔卡冷启动纯净原厂 STD 拍照](../evidence/plugin-psmgr/boot2b-00-photo-stock.png)
<!-- slide -->
![Boot 2B 拔卡冷启动纯净原厂 3.8K30 视频](../evidence/plugin-psmgr/boot2b-01-video-stock.png)
<!-- slide -->
![逆序加载正常冷启动](../evidence/plugin-psmgr/reverse-00-boot-liveview.png)
````
