# AGENTS.md

> 刷写固件与改写内存存在真实变砖风险，严谨度优先。改动前先按下方路由表精读与当前任务直接相关的最新规范与源码（新旧结论冲突时以较新实证为准）；所有地址、偏移、协议与行为均须以代码、反汇编或测试实证为准，禁止凭猜测修改，且不得跳过任何验证门。


本仓库做的是**相机固件的格式逆向与刷写验证**（Panasonic LUMIX S5M2 / S9），结论都落在 `docs/`。
这个文件只做**路由**：先看下面前提，再按任务点进对应文档。

## 前提（任何时候都成立）

1. **只在官方包上做最小替换**，不要从零构造更新容器。
2. **卡上的文件必须逐字节等于本地包**，写完自检「卡上 == 本地」+「CRC32 一致」，否则安装器**静默拒绝**。
3. **不改签名字节，不改目录 `h1`**；跳签靠 `policy=1`，不靠伪造。
4. **重加密 `program` 必须保留第一个密文块**。
5. **真机包必须注入 `loader1-optA`**（否则刷一次就把防砖桩覆盖掉），且版本 ≥ `0x0380`。
6. **版本号 ≥ `0x0380`**（V3.7 机身）。
7. 结论只认 **NAND 回读 + 冷启动**，不认界面。
8. **改动分区不得覆盖开机引导链**：`01_loader1` 只能是同版本 `loader1-optA`；
   `program` 的存储表 / U-Boot / 内核 / DTB 必须逐字节不变；`boot/loader2/loader3/storage`
   不得写入；更新目录布局冻结。打包期由 `tools/guards/boot_guard.py` 默认拦截，
   刷入后由 `tools/guards/nand_boot_guard.py` 从 NAND 复核。
   → [docs/103 §5.2](docs/01-specs/103-可刷入固件包制作与验证规范.md)、[docs/127](docs/01-specs/127-启动链保护-刷入后不得覆盖引导分区.md)

完整解释与命令：→ [docs/103](docs/01-specs/103-可刷入固件包制作与验证规范.md)

## 验证门（每次改固件都必须走完，缺一不可）

1. **冷启动 + 截图自证**：改完的固件必须在模拟器（QEMU）里冷启动进到取景器/菜单，并用**截图**证明改动的功能
   （如新档位、状态行）真的生效；只回读分区字节不算验证。
2. **真机包必须不掉桩**：能上真机的包要注入 `loader1-optA`、版本 ≥ `0x0380`、`eep_fix` 策略位
   `+0x1821A=1`，并通过 `--real-hardware` 预检；否则只能算模拟器包。
3. **必须走一次 QEMU 升级路径**：在「只打桩 + policy=1 的原厂固件」上，用原厂菜单的
   `Firmware Version → Firmware Update` 把包**通过安装器**刷进去（**不能**用 `nand_inject.py` 旁路代替），
   刷完后用写入的 NAND **冷启动必须正常**，再截图/回读确认功能。
   `nand_inject.py` 只用于开发调试，不构成升级验证。
4. **引导链未被覆盖**：包必须过 `tools/guards/boot_guard.py`（`build_package.py` 默认已开，
   改 `program` 要给 `--program-plaintext`）；刷后必须过
   `tools/guards/nand_boot_guard.py`（`loader1` 四份冗余 / MBR / `program` 引导头），
   真机包加 `--real-hardware`。不通过就没有「刷入成功」这一说。

> 判据永远是 **NAND 回读 + 冷启动 + 截图**，三者缺一不可；界面显示只作辅助。

## 目录职责与功能叠加防回归规则（硬性约束）

1. **工具脚本与功能脚本严格分离**：
   - `tools/` **只放通用基础设施与逆向/打包/验证工具**（按 `packaging/`、`guards/`、`recovery/`、`re/`、`probes/`、`tests/` 分层）；**禁止把具体相机功能的补丁脚本写进 `tools/`**。
   - `mods/` **集中存放纯 L1 底座与 L3 热加载插件**：纯 L1 微加载器 `mods/sd_loader/`（`compose_mods()` 接口，`tests/` 收拢测试插件与单测）、共享服务 `mods/photo_style_mgr/`、L3 功能插件 `mods/plugins/<feature_name>/`；新 L1 模块脚手架 `mods/_template/`。
2. **后续新增功能必须保证之前所有功能正常运行（防回归硬门槛）**：
   - **零字节冲突**：每次新增或改动 L1 模块，必须默认以**全功能融合模式（`python3 mods/build.py --features all`）**构建；`mods/registry.py` 的 `compose_mods()` 会对全部已注册功能执行逐分区逐字节冲突检测，任何字节重叠都会直接拒绝构建。
   - **静态回归必过**：改动前后必须运行 `python3 -m unittest mods/test_mods.py mods/sd_loader/tests/test_sd_loader.py mods/sd_loader/tests/test_plugin_arch.py tools/tests/test_boot_guard.py tools/tests/test_opensource_hygiene.py`，确保合并后的镜像与全部 L3 插件通过静态断言且零秘密泄露。
   - **QEMU 端到端全功能回归**：验证门 1–4 必须针对目标固件包与全套 `.LMD` 插件在 `mods/verify_qemu.py` 跑通，才算通过验收。
   → 详见 [mods/README.md](mods/README.md)
3. **L3 插件自定义持久化设置强制规范（Guarded-Setting Standard · Core ABI v6）**：
   - 凡引入自定义菜单 ID / 录制规格 / 照片风格 / 持久化状态位的 L3 插件，**必须**接入 Core ABI v6 `register_guarded_setting()` + P1.2 运行期 Setter Hook `guarded_setting_sync()`：运行期改选即刻边沿同步写入 SD 卡 A/B KV，`PRE_FLUSH` 关机前**零 SD I/O** 自动写回原厂 `fallback_val`（含 `eep_ow` 与 `g_settings` 活体缓存），带卡冷启自动恢复且具备「无卡期间用户改选他档不覆盖」安全护栏；禁止为此改动或重刷 Stage-1 L1 NAND。
   → 详见 [docs/142](docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md)
4. **架构迭代必须同步维护 `AGENTS.md` 路由与索引**：
   - 凡发生架构演进、ABI 升级、目录/模块迁移、新增核心规范或淘汰旧方案，必须在同次改动内同步更新 `AGENTS.md` 的路由表、脚本速查与 [docs/README.md](docs/README.md)（及对应专题目录 `README.md`），并及时清理已被取代的早期过渡/交接条目（历史文档仍保留在 `docs/` 由总索引归档），保证 `AGENTS.md` 始终只指向当前有效基线且零死链。

## 按任务路由

| 我要做的事 | 读这里 |
|---|---|
| **全仓文档总索引（按 7 个专题分类）** | [docs/README.md](docs/README.md) |
| **机内菜单与界面设计规范（原型 `design/`）** | [docs/01-specs/design/](docs/01-specs/design/README.md)、[01-specs/README.md](docs/01-specs/README.md) |
| **S5M2 V3.7 全工作流交互图谱 / 菜单说明** | [S5M2_V37_全工作流图谱.html](docs/visual/S5M2_V37_全工作流图谱.html)、[菜单设计说明.html](docs/visual/菜单设计说明.html) |
| **固件与插件发布台账（已发布 Release 与未验证清单）** | [docs/RELEASES.md](docs/RELEASES.md)、[docs/releases/manifest.json](docs/releases/manifest.json) |
| 打一个能刷的自制包、写卡、验证 | [docs/103](docs/01-specs/103-可刷入固件包制作与验证规范.md) |
| **引导链保护（改动分区不得覆盖开机分区）** | [docs/127](docs/01-specs/127-启动链保护-刷入后不得覆盖引导分区.md)、[docs/103 §5.2](docs/01-specs/103-可刷入固件包制作与验证规范.md) |
| **外部项目对照：Lightbulb 的 RAM-only / 写安全 / CI 方法** | [docs/128](docs/07-references/128-外部项目Lightbulb评估与可借鉴点.md) |
| 真机刷入 / 防砖 / loader1-optA / 掉桩恢复 | [docs/110](docs/04-firmware-crypto/110-真机免拆机跳签与方案A防砖手册-外部记录.md) |
| 冷启动救砖与整套系统 SD 启动（方案 A 第二三层） | [docs/111](docs/04-firmware-crypto/111-冷启动救砖与整套系统SD启动总报告-外部记录.md) |
| **两文件 SD 救砖卡（`/SD.DAT` + 固件 `.BIN`）实现与验证** | [docs/131](docs/01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md) |
| **加固版 optA 桩 / 双基线跳签 / USB ACM 调试工具** | [docs/132](docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md) |
| **固件可用空间账本（146×4KiB 代码洞）与 `rfs2` 安全扩容规范** | [docs/133](docs/01-specs/133-固件可用空间账本与rfs2安全扩容规范.md) |
| **L1 挂载互斥、Phase-2 重入与驻留 Core 保护** | [docs/151](docs/02-plugin-arch/151-L1挂载互斥与Phase-2重入.md) |
| **RTOS 微加载器 `sd_loader` 初版落地与 QEMU 验证** | [docs/135](docs/02-plugin-arch/135-RTOS微加载器-sd_loader落地与QEMU验证.md) |
| **S5M2 插件化架构设计（借鉴 Luminol、A/B KV 与 4K60 示例）** | [docs/137](docs/02-plugin-arch/137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md) |
| **CineLike A2 插件化（`CINEA2.LMD` + 纯 L1 双插件闭环）** | [docs/138](docs/02-plugin-arch/138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md) |
| **RTOS 托管堆（SMU 批发堆）、暖关机自清理与 `--reloc`（ABI v5）** | [docs/139](docs/02-plugin-arch/139-RTOS官方DRAM批发堆-SMU逆向与托管堆实现.md)、[docs/140](docs/02-plugin-arch/140-暖关机自清理与LMODv2零基址重定位实现.md) |
| **AArch64 链式动态 Hook 引擎与勘误洞分配器** | [docs/141](docs/02-plugin-arch/141-AArch64链式动态Hook引擎与勘误洞分配器实现.md) |
| **S5M2 插件开发标准与受保护设置自动记忆回退规范（Core ABI v6）** | [docs/142](docs/01-specs/142-S5M2插件开发标准与受保护设置自动记忆回退规范.md) |
| **S1M2E ARRI LogC3 色彩管线定位与 S5M2 L3 插件移植（`LOGC3.LMD`）** | [docs/143](docs/02-plugin-arch/143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md) |
| **插件基础设施 ABI v7（`service_register` / `--reloc`）与 `PS_MGR` 照片格调服务重构** | [docs/144](docs/02-plugin-arch/144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md) |
| **Lumen 四分类菜单、双主题无彩色高亮、通用分类挂载与独立子页（Core ABI v11）与全套 SD 构建和验证** | [docs/150](docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md)、[网页原型与 Chromium 回归](docs/01-specs/design/README.md#回归) |
| **八个 L3 功能插件的 README、菜单入口与依赖** | [插件索引](mods/README.md#插件索引) |
| **LUTPLUS 原厂槽位虚拟列表（实验）** | [原始 .cube、回退与 QEMU 验证](mods/plugins/lut_plus/README.md) |
| **双卡安全格式化（FAT32 / exFAT，仅 SD 更新，清空两张卡，仅保留卡 1 的 LUMIX）** | [docs/152](docs/02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md)、[DUALFMT 使用与限制](mods/plugins/dual_format/README.md) |
| **机内 OpenVG/FDL、原生 Fn 与选项接口的实证基础** | [docs/145](docs/02-plugin-arch/145-S5M2-P13机内OSD框架与Fn快捷键集成及ISP_CLEAN插件实现.md) |
| **`PS_MGR` 与 A2/LogC3 深度 ISP 审计修复记录（Path B 缓存键 / 热重载）** | [docs/148](docs/02-plugin-arch/148-PS_MGR与A2_LogC3深度ISP审计与修复记录.md) |
| **S5M2 电子快门声、原厂 PCM 与 SD 替换插件** | [docs/31](docs/03-features/31-S5M2换音效可行性.md)、[SHUTTER 使用与实证](mods/plugins/shutter_sound/README.md) |
| **闪光灯提速插件 `FLSHFST.LMD`（真机实测 7.30 fps + Gap A/B 与 LCD 升频交接）** | [docs/149](docs/02-plugin-arch/149-闪光灯提速插件FLSHFST交接-2026-12-12.md) |
| **QEMU 模拟器与真机差异清单及修复路线（P0–P2 台账）** | [docs/146](docs/01-specs/146-QEMU模拟器与真机差异清单及修复路线.md) |
| **S5M2 插件化架构演进路线图（含 Luminol 与 Lightbulb 吸收规划）** | [mods/sd_loader/ROADMAP.md](mods/sd_loader/ROADMAP.md) |
| 理解更新容器 / 安装链路 / NAND 布局 | [docs/98](docs/04-firmware-crypto/98-原版SD升级与loader1装载.md) |
| 跳过验签（policy、`0x76`、DRAM 改写点） | [docs/99](docs/04-firmware-crypto/99-升级验签的DRAM改写点.md) |
| **给原厂固件新增一个录制规格入口（五层表结构参考）** | [docs/121](docs/03-features/121-新增录制规格入口-五层表与包层.md) |
| 菜单/格式门控机制（psm 的 NetType 与 ID 表） | [docs/66](docs/03-features/66-格式门控机制与绕过路径.md)、[docs/68](docs/03-features/68-总汇总-格式门控与能力边界.md) |
| 密钥记录 | [docs/79](docs/04-firmware-crypto/79-固件解密密钥获取与验证.md)、[docs/101](docs/04-firmware-crypto/101-密钥记录-S9.md)、[docs/116](docs/04-firmware-crypto/116-密钥记录-S1M2E.md) |
| 把整个包解成逐分区明文（全量导出） | [docs/118](docs/04-firmware-crypto/118-固件全量解密导出-工具与验证.md) |
| 在模拟器里跑相机 | [s5m2-emulator/AGENTS.md](s5m2-emulator/AGENTS.md) |
| 反编译固件（读 psm / RTOS 的 C 代码） | [docs/108](docs/04-firmware-crypto/108-固件反编译可行性与首轮实测.md)、[docs/112](docs/04-firmware-crypto/112-S9固件反编译.md)、[docs/117](docs/04-firmware-crypto/117-S1M2E固件反编译.md) |
| 取景器状态行不跟随新档位（OSD 双表根因） | [docs/122](docs/03-features/122-取景器状态行根因-OSD双表.md) |
| 回放 DISP 信息页缺“画幅/格式/质量” | [docs/123](docs/03-features/123-回放信息页缺项与修复.md) |
| **S1M2E 的 CineLike A2 色彩管线（R2Y 3D LUT + 色调曲线）** | [docs/125](docs/03-features/125-S1M2E-CineLike-A2-色彩管线.md) |

> 早期探索与已被插件化替代的历史过渡文档仍保留在 `docs/` 中，按专题查阅见 [docs/README.md](docs/README.md)。

## 脚本速查（`mods/` 功能脚本 vs `tools/` 通用工具）

- **固件功能脚本（`mods/`）**：
  - 统一打包与回归：`mods/build.py`（`--all-plugins DIR` / `--osd-plugins DIR` / `--list` / `--features all` / `--loader1-optA` / `--real-hardware`）、`mods/verify_qemu.py`（`--verify-lmod-reentry` / `--verify-osd-isp` / `--verify-lumen-restore` / `--preview-tabs --lumen-zh` / `--check-lut-boot fn|recall|guard|eject|film|dual|stock` / `--lumen-scenario lut-bank|lut-swap|lut-names|reset-disable|missing-flash|category-plugin|dual-format|dual-format-existing|dual-format-longname` / `--dual-media fat32-fat32|exfat-exfat|exfat-fat32|fat32-exfat`）、`mods/test_mods.py`
  - L1+L2 微加载器底座与 Core ABI：`mods/sd_loader/`（测试与测试插件：`mods/sd_loader/tests/`；新 L1 脚手架：`mods/_template/`）
  - 机内菜单见 `mods/sd_loader/core_api.h` 与 `s5m2_ui_{mount,menu,mgr,state,lumen,icons,render}.h`。L3 先 `osd_register_page()`，再用 v11 `osd_mount()` 声明分类、行组和子页。仅注册页面时自动进入扩展。新增插件参照 [CATTEST](mods/sd_loader/tests/test_category_plugin.c)，无需修改 Core 或预留槽位
  - L3 共享服务与功能插件：`mods/photo_style_mgr/`（含 `openvg_glyph.py`）、`mods/plugins/{cinelike_a2,arri_logc3,mp4lite_4k60,isp_clean,flash_fast,shutter_sound,dual_format,lut_plus}/`
- **通用工具脚本（`tools/`）**：
  - 容器打包与写卡（`tools/packaging/`）：`build_package.py`、`build_lmod.py`、`put_package_on_card.py`、`patch_program_rfs1.py`、`upd_oracle.py`、`upd_extract.py`（[docs/118](docs/04-firmware-crypto/118-固件全量解密导出-工具与验证.md)）、`s9_unpack.py`、`release_manager.py`（[docs/RELEASES.md](docs/RELEASES.md)）
  - 引导链闸门（`tools/guards/`）：`boot_guard.py`（打包期）、`nand_boot_guard.py`（刷后 NAND 复核）、`build_optA_loader1.py`
  - 救砖 / 跳签与调试（`tools/recovery/`）：`build_sddat.py` / `make_recovery_card.py`（两文件 `/SD.DAT` + `.BIN` 救砖卡，[docs/131](docs/01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)）、`s5m2_sig_unlock.py`、`patch_rfs1_acm_debug.py`（[docs/132](docs/01-specs/132-外部V5吸收-加固桩与跳签及ACM调试工具.md)）
  - 逆向与反编译（`tools/re/`）：`decompile.py`（[docs/108](docs/04-firmware-crypto/108-固件反编译可行性与首轮实测.md)）、`build_s5m2_atlas.py`、`key_sweep.py`、`rfs_audit.py`
  - 历史硬件探针（`tools/probes/`）与单测门禁（`tools/tests/`，含 `test_opensource_hygiene.py`）

## 打包产物管理与 Git Release 发布规范

1. **统一归档与台账**：每次打包完成后必须用 `tools/packaging/release_manager.py` 校验并归档到 `work/releases/<tag>/`（含 `CHECKSUMS.txt`、`RELEASE_NOTES.md`），同步登记到 [docs/releases/manifest.json](docs/releases/manifest.json) 并更新 [docs/RELEASES.md](docs/RELEASES.md)。
2. **验证分层门控（硬约束）**：
   - `unverified`（如尚未验证通过的新救砖包）：仅可在台账登记留档（`register-unverified`），**严禁推送为正式或预发布 Release**（如确需远端暂存只能显式 `--draft`）；
   - `qemu_verified`（QEMU 端到端通过、未上真机）：仅可推送为 **Pre-release**；
   - `hw_verified`（完成真机验收）：才允许推送为正式 **Release**。
3. **安全与仓库红线（开源隔离 + 本地研究）**：
   - **本地密钥自动读取规范**：所有固件 AES-5 载荷密钥均保存在 `.gitignore` 屏蔽的 `research/keys/` 下（如 `KEY_DC-S5M2.txt`、`s9.txt`、`s1m2e.txt`、`s1r2.txt`、`l10.txt`）。Agent 需要解密/打包密钥时直接从本地 `research/keys/*.txt` 读取，**严禁**将明文密钥写回代码、文档、日志或提交信息；文档中一律使用 `<S5M2_AES_KEY_HEX>` 等占位符。
   - **本地固件与转储资产**：`firmware/`、`work/`、`research/artifacts/`（二进制转储）与 `vendor/local/` 均已在 `.gitignore` 中屏蔽、仅保留本地用于研究与构建，绝不提交进 Git。
   - `SD.DAT` 含展开后的 AES-5 轮密钥，默认**严禁归档或上传**到 Git Release；固件 `.bin`/`.BIN` 不进 Git 提交。
   - 推送或查询自建 Gitea Release 时，若本机启用代理需设置 `NO_PROXY` 直连，API 通过 `tools/packaging/release_manager.py`（或环境变量 `RELEASE_GITEA_URL` / `GITEA_TOKEN`）调用。

## 仓库约定

- **开源干净度门禁**：每次提交前必须确保 `python3 -m unittest tools/tests/test_opensource_hygiene.py` 通过（零明文密钥、零被禁止二进制入库）。
- 真机实验前必须先在模拟器走通 `--nand-writeback` + 冷启动。
