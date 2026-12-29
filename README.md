# LUMEN — 松下 LUMIX S5M2 开源固件底座、热加载插件与逆向研究

**简体中文** | [English](README.en.md)

面向 Panasonic LUMIX S5M2（V3.7）的开源 RTOS 热加载框架、L3 功能插件、固件解包/打包与逆向工程研究仓库，内置 QEMU 完整仿真器与逆向研究文档体系。

> [!WARNING]
> 刷写修改版固件或通过 USB 改写相机内存存在**真实的变砖风险**。
> **当前防砖与 SD 救砖工具（`loader1-optA` 防砖桩与 SD 救砖卡）尚未在真机上完全跑通验证，请勿将其视为兜底保障，务必谨慎操作。**
> 请务必使用 `tools/guards/boot_guard.py` 与 `tools/guards/nand_boot_guard.py` 校对引导链完整性，并在上真机前先于 QEMU 模拟器（`s5m2-emulator/`）完成冷启动与升级回归验证。本仓库不包含任何松下官方固件镜像或 AES 密钥。

## 核心特点

- **配置持久化到 SD 卡，拔卡即恢复原厂**：插件状态与受保护自定义设置通过 A/B 双槽 KV 持久化保存在 SD 卡中，关机前自动写回机身原厂安全值；拔掉 SD 卡（或删除卡内 `/LUMIX/LUMEN.LMD`）开机即无痕恢复原厂系统。
- **L1 / L2 / L3 三层热加载架构，无需反复刷机**：机身仅刷一次极简 L1 微加载器（`mods/sd_loader/`，支持卡槽 1 → 卡槽 2 自动回退），L2 核心运行时（`LUMEN.LMD`）与 L3 功能插件（`.LMD`）全部置于 SD 卡，增删或升级功能只需替换卡上文件。
- **引导链保护与全链路回归**：内置打包期引导链门禁 `boot_guard`、NAND 回读门禁 `nand_boot_guard`，以及可冷启动到取景器并自动化验证菜单/录像/回放的 QEMU 仿真流水线。

## 功能一览

- **L2 Core 运行时（`LUMEN.LMD`，Core ABI v11）**：
  - [四分类机内菜单与无彩色双主题](docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md)。插件通过 `osd_mount()` 挂载行组和独立子页。
  - OpenVG + 原厂 FDL 矢量字库两栏机内 OSD 界面（原生接入「Fn 按钮设置」与「我的菜单」，支持热键唤起与按键防穿透拦截）；
  - 机内 Mods 管理器（读写 `/LUMIX/MODS/LIST.TXT` 实现插件启停持久化与状态展示）；
  - 动态 Hook 引擎与代码洞分配器、SMU 托管堆、A/B 双槽 KV 存储，以及 Guarded Setting（受保护设置开机恢复 / 关机零 SD I/O 安全回退）生命周期。
- **L3 热加载插件（`/LUMIX/MODS/*.LMD`）**：
  - **`PS_MGR.LMD`**（`mods/photo_style_mgr/`）— 照片格调单写者共享服务（含 Path B 3D LUT 独立缓存键、ISP / B2B 修正及 v2 子插件热重载支持）与 OpenVG 图标渲染器；
  - [`CINEA2.LMD`](mods/plugins/cinelike_a2/README.md) — 为 S5M2 带来 CineLike A2 照片格调（支持从本地 S5M2 V3.7 与 S1M2E 固件提取 3D LUT、色调曲线、色彩记录及多语言标题生成）；
  - [`LOGC3.LMD`](mods/plugins/arri_logc3/README.md) — **仅提供基于本地官方固件提取并编译的源码与脚本，不提供/不分发任何预编译 `LOGC3.LMD` 产物**；
  - [`LITE60.LMD`](mods/plugins/mp4lite_4k60/README.md) — 增加 MP4 (Lite) 4K 59.94p 50 Mbps 录制档位（接入 Guarded Setting 持久化与关机回退）；
  - [`ISPCLEAN.LMD`](mods/plugins/isp_clean/README.md) — ISP 画面洁净模式（直连机内 OSD 开关与配置持久化）。
  - [`FLSHFST.LMD`](mods/plugins/flash_fast/README.md) — 闪光提速子页和连拍帧率显示。
  - [`SHUTTER.LMD`](mods/plugins/shutter_sound/README.md) — 在拍摄页选择电子快门声。
  - [`DUALFMT.LMD`](mods/plugins/dual_format/README.md) — 扩展页的双卡安全格式化。**会清空两张卡，仅尝试保留卡 1 的 `LUMIX` 目录。** [v0.2.1 发布记录](docs/RELEASES.md)显示，该插件已通过 QEMU 和 S5M2 真机验证。
  - [`LUTPLUS.LMD`](mods/plugins/lut_plus/README.md) — 拍摄菜单中的 LUT 扩展，可直接读取 SD 卡上的 `.cube` 文件。[v0.2.2 发布记录](docs/RELEASES.md)显示，该插件已通过 QEMU 和真机验证。
- **固件容器与开发工具链（`tools/`）**：
  - 官方 `.bin` UPD 容器全量并行解密解包（`upd_extract.py`）、5 轮 AES-CBC 加解密（`aes_pure.py`）、重打包（`build_package.py`）与 LMOD v1/v2 编译器（`build_lmod.py`）；
  - 引导链门禁（`boot_guard.py`、`nand_boot_guard.py`）与实验性防砖/救砖工具（`build_optA_loader1.py`、`build_sddat.py`、`make_recovery_card.py`）；
  - USB 服务模式双基线跳签解锁工具（`s5m2_sig_unlock.py`）与严格只读探针（`svc_strict.py`）；
  - 固件逆向辅助、Ghidra/反编译脚本与 Release 管理（`tools/re/`、`release_manager.py`）。
- **QEMU 模拟器与研究文档体系**：
  - `s5m2-emulator/` — 基于 QEMU 的 S5M2 虚拟机（AArch64 / GICv3 / 帧缓冲 / SD / 按键模拟），支持端到端自动化验收 `mods/verify_qemu.py`；
  - `docs/` — 完整固件格式、加解密、硬件外设、内核/RTOS 逆向、L1/L2/L3 插件架构演进及验收证据归档，总索引见 [docs/README.md](docs/README.md)。

## 机内使用方式

将固件与 `/LUMIX/` 插件文件就绪后冷启动相机，可通过以下两种原生入口打开 **Lumen** 机内菜单（均接入 SD 卡 A/B KV 持久化保护，**不侵入原厂已有主菜单目录**，拔卡开机即恢复原厂）：

1. **长按快捷键（Fn 按钮设置）**：
   - 在取景器界面**长按任意可自定义的 Fn 按键**（或进入相机菜单 `Fn按钮设置 → 拍摄模式中的设置`），在功能列表中即可看到 **`Lumen`**，将其分配给该快捷键。
   - 绑定后，短按该 Fn 键即可呼出 Lumen 菜单；再按一次可关闭，半按快门会关闭菜单并透传 S1 对焦。
2. **我的菜单（My Menu）**：
   - 进入相机菜单 **`我的菜单（用户图标）→ 我的菜单设置 → 添加`**，在分类列表中即可看到独立的 **`Lumen`** 入口（仅使用独立分类槽位，不侵入原厂任何常规菜单目录）。
   - 添加后，可直接从「我的菜单」中打开 Lumen。
3. **机内操作**：
   - 上下键 / 拨轮 / 摇杆移动光标，`SET` 进入子页或确认，左右键直接切换开关或分段选项，返回键逐级退出。

## 仓库目录结构

- `mods/` — 纯 L1 底座（`sd_loader/`）、L2/L3 共享服务（`photo_style_mgr/`）、L3 插件（`plugins/`）、零冲突融合构建器（`build.py`）与 QEMU 端到端回归脚本（`verify_qemu.py`）。
- `tools/` — 通用工具链，按 `packaging/`、`guards/`、`recovery/`、`re/`、`probes/`、`tests/` 分层。
- `s5m2-emulator/` — S5M2 QEMU 模拟器子模块（[s5m2-emulator/README.md](s5m2-emulator/README.md)）。
- `docs/` — 按 7 个专题整理的规格、插件架构、功能记录、固件加密、运行态、模拟器与外部参考文档（[docs/README.md](docs/README.md)）。
- `firmware/`、`research/keys/`、`work/`、`vendor/local/` — 本地研究目录，均已在 `.gitignore` 中屏蔽（仅保留 `README.md` / 非密钥文本）。

## 环境依赖与快速开始

### 环境依赖

- Python 3.9+，安装依赖：
  ```bash
  pip install -r requirements.txt
  ```
  其中 `capstone` 供 `tools/packaging/build_lmod.py` 进行 AArch64 指令审计。
- `clang` + `ld.lld`（支持 `aarch64-none-elf` 目标的 LLVM 工具链），用于编译 `LUMEN.LMD`、L3 `.LMD` 插件与 `loader1-optA`。
- **无需外部 `aes5` 二进制**：`upd_extract.py` 与 `mods/build.py` 默认自动使用内置纯 Python 5 轮 AES 实现（`tools/packaging/aes_pure.py`）；如需加速大分区加解密，可自行提供原生 `aes5` 可执行文件并通过 `--aes5 <路径>` 传入。
- 实机执行 USB 服务模式工具（`s5m2_sig_unlock.py`）需安装 `libusb`。

### 1. 解包本地官方固件

将官方固件放到 `firmware/`、对应 32 位十六进制 AES-5 密钥放到 `.gitignore` 屏蔽的 `research/keys/`（例如 `research/keys/KEY_DC-S5M2.txt`）：

```bash
python3 tools/packaging/upd_extract.py \
  --upd firmware/S5m2_V37.bin \
  --key "$(tr -d '\r\n' < research/keys/KEY_DC-S5M2.txt)" \
  --out work/dec_v37_full \
  --jobs 6
```

如需本地构建 `CINEA2.LMD` 或按配方自编译 `LOGC3.LMD`，请按同样方式将本地 S1M2E 固件及其密钥解包到 `work/dec_s1m2e_full`。

### 2. 构建 Stage-1 固件包与 SD 卡 `LUMEN` 插件包

```bash
# 1) 生成实验性 Option A loader1 桩（可选；真机链路尚未完全跑通，慎用）
python3 tools/guards/build_optA_loader1.py \
  --input work/dec_v37_full/01_loader1.bin \
  --out work/loader1-optA.bin

# 2) 构建通过 boot_guard 检查的 Stage-1 固件包
LUMIX_KEY_HEX="$(tr -d '\r\n' < research/keys/KEY_DC-S5M2.txt)" \
  python3 mods/build.py \
    --features all \
    --loader1-optA work/loader1-optA.bin \
    --real-hardware \
    --version 0x0380 \
    --out work/S5M2_LUMEN_V380.bin

# 3) 编译 L2 Core 运行时与 L3 插件，按下列结构放到 SD 卡
python3 tools/packaging/build_lmod.py build --src mods/sd_loader/core_main.c --name LUMEN --slot 4 --out work/lmod/LUMEN.LMD
python3 mods/photo_style_mgr/build_plugin.py --out work/lmod/PS_MGR.LMD
python3 mods/plugins/cinelike_a2/build_plugin.py --out work/lmod/CINEA2.LMD
python3 mods/plugins/arri_logc3/build_plugin.py --out work/lmod/LOGC3.LMD  # 仅提供本地产出方式，不分发预编译产物
python3 mods/plugins/isp_clean/build_plugin.py --out work/lmod/ISPCLEAN.LMD
python3 tools/packaging/build_lmod.py build --src mods/plugins/mp4lite_4k60/lite60_plugin.c --name LITE60 --reloc --out work/lmod/LITE60.LMD
```

完整的模块清单可用 `python3 mods/build.py --features all --all-plugins work/build/modules` 在新目录生成。各模块的菜单、加载顺序和验证范围见[插件索引](mods/README.md#插件索引)。

以下为部分插件的 SD 卡目录示例（支持卡槽 1，卡槽 1 无 `LUMEN.LMD` 时自动回退卡槽 2）：

```text
/LUMIX/
├── LUMEN.LMD
└── MODS/
    ├── LIST.TXT       # 逐行写明加载的插件文件名（如 PS_MGR.LMD、LITE60.LMD、ISPCLEAN.LMD 及可选的本地构建插件）
    ├── PS_MGR.LMD
    ├── LITE60.LMD
    ├── ISPCLEAN.LMD
    └── (可选：本地自编译后的 CINEA2.LMD / LOGC3.LMD)
```

### 3. 运行 QEMU 模拟器与测试

```bash
# 初始化并构建 S5M2 QEMU 模拟器
git submodule update --init -- s5m2-emulator
./s5m2-emulator/emulator/build.sh

# 运行全套单元测试与开源干净度检查
python3 -m unittest \
  mods/test_mods.py \
  mods/sd_loader/tests/test_sd_loader.py \
  mods/sd_loader/tests/test_plugin_arch.py \
  tools/tests/test_boot_guard.py \
  tools/tests/test_opensource_hygiene.py
```

更多细节、USB 跳签与文档索引请见 [docs/README.md](docs/README.md) 与 [AGENTS.md](AGENTS.md)。

## 致谢与参考开源项目

本项目站在多位社区研究者与开源项目的肩膀上完成，在此诚挚感谢：

| 项目 | 致谢说明 |
|---|---|
| [USER-HFC/Lumix_Tool](https://github.com/USER-HFC/Lumix_Tool) | Panasonic 服务模式通信帧格式、密钥推导与固件容器工具参考 |
| [flickering-star/lumix-firmware-research](https://github.com/flickering-star/lumix-firmware-research) | LUMIX 固件格式逆向与 5 轮 AES 研究参考 |
| [ShaoCI-Hz/lumix-fullframe-reverse](https://github.com/ShaoCI-Hz/lumix-fullframe-reverse) | 全画幅 LUMIX 固件与阶段二 stager 分析参考 |
| [Siegfried82/lumix-s1m2-research](https://github.com/Siegfried82/lumix-s1m2-research) | S1M2 / S1M2E 固件逆向、内核与色彩管线对照参考 |
| [rileydeacon/s5-unlocker](https://github.com/rileydeacon/s5-unlocker) | DC-S5 服务模式通信、静态锚点护栏与回退设计参考 |
| [libusb/libusb](https://github.com/libusb/libusb) | USB 服务模式工具跨平台底层通信支持 |
| **Luminol** ([LumiMod/Luminol](https://github.com/LumiMod/Luminol)) | 启发 LUMEN 的 RTOS SD 卡热加载、OpenVG/FDL 机内 OSD 与 A/B KV 持久化架构 |
| **Lightbulb** ([LoredCast/lightbulb](https://github.com/LoredCast/lightbulb)) | 启发安全写入校验、引导链保护与 CI/门禁防回归实践（详见 [docs/128](docs/07-references/128-外部项目Lightbulb评估与可借鉴点.md)） |

以及所有参与 Panasonic LUMIX 社区逆向讨论的开发者与贡献者。
