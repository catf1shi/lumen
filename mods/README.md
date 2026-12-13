# `mods/` · S5M2 V3.7 纯 L1 底座与 L3 热加载插件

本目录集中存放**面向相机的固件改造模块与 L3 SD 卡插件**，与 `tools/`（通用逆向/加解密/容器打包/引导链保护工具）严格解耦。
历史纯 L1 静态补丁已移出仓库，当前统一采用 **纯 L1 底座（`sd_loader`）+ L3 热加载 `.LMD` 插件** 路线。

## 目录结构

```text
mods/
├── registry.py          # 功能注册表、FirmwareMod 标准接口、N 路逐字节冲突检测与合并引擎
├── build.py             # 统一 L1 打包入口（合并注册模块 + 静态回归 + boot_guard）
├── verify_qemu.py       # 统一 QEMU 安装器刷入 + nand_boot_guard + 全插件冷启动回归脚本
├── test_mods.py         # 自动化单测与 L1 静态防回归测试
├── sd_loader/           # L1+L2 核心：RTOS 微加载器、Core ABI v11、Hook/Heap/KV/OSD/Fn 底座
│   └── tests/           #   测试插件（hello_mod/fail_mod/test_*_plugin.c）与主机单测
├── photo_style_mgr/     # L3 公共服务 PS_MGR.LMD（照片格调单写者）+ openvg_glyph.py
├── plugins/             # 现行 L3 SD 卡热加载功能插件
│   ├── arri_logc3/      #   LOGC3.LMD（ARRI LogC3 色彩管线）
│   ├── cinelike_a2/     #   CINEA2.LMD（CineLike A2 色彩管线）
│   ├── lut_plus/        #   LUTPLUS.LMD（实验性 RAM 虚拟列表）
│   ├── dual_format/     #   DUALFMT.LMD（双卡格式化与 LUMIX 备份还原）
│   ├── flash_fast/      #   FLSHFST.LMD（闪光灯连拍提速、取景升频与连拍帧率显示）
│   ├── shutter_sound/   #   SHUTTER.LMD（电子快门声、无头 PCM 转换与测试）
│   ├── isp_clean/       #   ISPCLEAN.LMD（画质与录制时长优化）
│   └── mp4lite_4k60/    #   LITE60.LMD（MP4 Lite 4K 59.94p 50Mbps）
└── _template/           # 新增 L1 功能脚手架
```

[Lumen 四分类机内菜单](../docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) 使用原厂 Fn 或我的菜单入口。画质、拍摄、显示、扩展固定在左侧。新 Core 和菜单插件只需更新 SD 卡。用 `python3 mods/build.py --features all --all-plugins DIR` 构建 LUMEN、九个可重定位插件和 LIST.TXT，使用本地 V3.7 与 S1M2E 素材。请在独立的构建目录生成文件，保留已有卡上的启停选择。

新增菜单插件只需引用 [core_api.h](sd_loader/core_api.h)，在 `mod_main` 调用 `osd_register_page()`，按 `api_ver >= 11` 判断后调用一次 `osd_mount()` 提交全部行组和子页。只注册页面时由「扩展」收纳。可独立编译的[示例插件](sd_loader/tests/test_category_plugin.c)同时挂到四个分类，验证场景为 `--lumen-scenario category-plugin`。它仅用于测试，不进入默认清单。

使用 `python3 mods/build.py --features all --osd-plugins DIR` 构建配套的 LUMEN、ISP、Flash 和 SHUTTER 模块。快门声素材放在 `/LUMIX/SHUTTER/`，格式约束与 QEMU 验证见 [SHUTTER 插件说明](plugins/shutter_sound/README.md)。

[双卡安全格式化](plugins/dual_format/README.md) 位于「扩展」。配套 L2 通过 [sd.session.v1](sd_loader/sd_session.h) 提供 SD 独占会话，无需更换 L1。**确认会格式化两张卡，仅保留卡 1 的 LUMIX 目录。** 已在 QEMU 验证 4 GiB FAT32、64 GiB exFAT 和双向混插，入口为 `--lumen-scenario dual-format --dual-media exfat-exfat`。尚未在真机上验证。

## 插件索引

全套 SD 清单包含下列八个功能插件和一个受保护的[照片格调服务 PS_MGR](photo_style_mgr/ps_mgr_plugin.c)。[构建器](build.py)将 PS_MGR 放在所有格调插件之前。按下表顺序加载其余模块。

| 插件说明 | 机内入口 | 依赖或限制 |
|---|---|---|
| [LITE60.LMD](plugins/mp4lite_4k60/README.md) | 原厂 MP4 (Lite) 录制质量 | 59.94 Hz |
| [CINEA2.LMD](plugins/cinelike_a2/README.md) | 原厂照片格调 → CineLike A2 | 先加载 PS_MGR，不用于 HLG |
| [LOGC3.LMD](plugins/arri_logc3/README.md) | 原厂照片格调 → ARRI LogC3 | 先加载 PS_MGR，需本地构建 |
| [SHUTTER.LMD](plugins/shutter_sound/README.md) | Lumen → 拍摄 → 自定义快门声 | 使用无头 PCM |
| [FLSHFST.LMD](plugins/flash_fast/README.md) | Lumen → 拍摄 → 闪光提速，显示 → 连拍帧率显示 | 提速要求匹配的手动闪光设备 |
| [ISPCLEAN.LMD](plugins/isp_clean/README.md) | Lumen → 画质，拍摄 → 解除 6K 录制时限 | 两组配置独立 |
| [DUALFMT.LMD](plugins/dual_format/README.md) | Lumen → 扩展 → 双卡安全格式化 | 仅 QEMU 验证，会清空两张卡 |
| [LUTPLUS.LMD](plugins/lut_plus/README.md) | Lumen → 拍摄 → LUT 扩展 | V3.7 实验版，直接读取 LIST1–8 原始 .cube，尚未通过真机验收 |

已有适配的 L1 时，卡上的 Core 放在 `/LUMIX/LUMEN.LMD`，插件及 `LIST.TXT` 放在 `/LUMIX/MODS/`。在「Lumen → 扩展 → SD 插件管理」更改启停后正常关机再开机。更新前备份清单和 `UD_A.BIN`、`UD_B.BIN`，保留已有选择，逐文件比对写入内容与 CRC32。

[发布台账](../docs/RELEASES.md)按整套产物记录验证等级。`v0.2.0` 为 `hw_verified`。上表前六个功能插件和 PS_MGR 的 SHA-256 在两个版本间一致。新增 DUALFMT 和 SD 会话服务的 `v0.2.0-dual-format-rc1` 为 `qemu_verified`，真机验收仍待完成。

## 日常使用

```sh
# 查看已注册 L1 模块
python3 mods/build.py --list

# 运行全套主机单测与静态防回归测试（含全部 L3 插件编译验证）
python3 -m unittest mods/test_mods.py mods/sd_loader/tests/test_sd_loader.py mods/sd_loader/tests/test_plugin_arch.py \
  tools/tests/test_boot_guard.py tools/tests/test_opensource_hygiene.py mods/plugins/flash_fast/test_flash_fast.py mods/plugins/shutter_sound/test_shutter_sound.py mods/plugins/dual_format/test_dual_format.py mods/plugins/dual_format/test_media.py

# 一键打包纯 L1 底座固件（密钥从本地 research/keys/KEY_DC-S5M2.txt 读取，勿入库）
python3 mods/build.py --key "$(cat research/keys/KEY_DC-S5M2.txt)" \
  --features all \
  --out work/build/pure-l1/pkg-l1.bin

# 真机底包（必须注入 loader1-optA 并开启 --real-hardware 闸门）
python3 mods/build.py --key "$(cat research/keys/KEY_DC-S5M2.txt)" \
  --features all \
  --loader1-optA /path/to/S5M2_V380_optA_eep1.bin \
  --real-hardware \
  --out work/build/pure-l1/pkg-l1-optA.bin
```

## 新增模块与防回归要求

详见仓库根目录 [AGENTS.md](../AGENTS.md)：

1. **禁止往 `tools/` 塞具体相机功能补丁**。
2. **新 L3 插件优先接入 `mods/plugins/<name>/`**，遵守 Core ABI v6+ `register_guarded_setting()` 规范。
3. **修改前后跑全套单测**：确保 `mods/test_mods.py`、`mods/sd_loader/tests/` 与 `tools/tests/test_opensource_hygiene.py` 全绿。
