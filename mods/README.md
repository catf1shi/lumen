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
│   ├── flash_fast/      #   FLSHFST.LMD（闪光灯连拍提速、取景升频与连拍帧率显示）
│   ├── shutter_sound/   #   SHUTTER.LMD（电子快门声、无头 PCM 转换与测试）
│   ├── isp_clean/       #   ISPCLEAN.LMD（画质与录制时长优化）
│   └── mp4lite_4k60/    #   LITE60.LMD（MP4 Lite 4K 59.94p 50Mbps）
└── _template/           # 新增 L1 功能脚手架
```

[Lumen 四分类机内菜单](../docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) 使用原厂 Fn 或我的菜单入口。画质、拍摄、显示、扩展固定在左侧。新 Core 和菜单插件只需更新 SD 卡。用 `python3 mods/build.py --features all --all-plugins DIR` 构建 LUMEN、七个可重定位插件和 LIST.TXT，使用本地 V3.7 与 S1M2E 素材。请在独立的构建目录生成文件，保留已有卡上的启停选择。

新增菜单插件只需引用 [core_api.h](sd_loader/core_api.h)，在 `mod_main` 调用 `osd_register_page()`，按 `api_ver >= 11` 判断后调用一次 `osd_mount()` 提交全部行组和子页。只注册页面时由「扩展」收纳。可独立编译的[示例插件](sd_loader/tests/test_category_plugin.c)同时挂到四个分类，验证场景为 `--lumen-scenario category-plugin`。它仅用于测试，不进入默认清单。

使用 `python3 mods/build.py --features all --osd-plugins DIR` 构建配套的 LUMEN、ISP、Flash 和 SHUTTER 模块。快门声素材放在 `/LUMIX/SHUTTER/`，格式约束与 QEMU 验证见 [SHUTTER 插件说明](plugins/shutter_sound/README.md)。

## 日常使用

```sh
# 查看已注册 L1 模块
python3 mods/build.py --list

# 运行全套主机单测与静态防回归测试（含全部 L3 插件编译验证）
python3 -m unittest mods/test_mods.py mods/sd_loader/tests/test_sd_loader.py mods/sd_loader/tests/test_plugin_arch.py \
  tools/tests/test_boot_guard.py tools/tests/test_opensource_hygiene.py mods/plugins/flash_fast/test_flash_fast.py mods/plugins/shutter_sound/test_shutter_sound.py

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
