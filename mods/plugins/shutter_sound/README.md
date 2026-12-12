# S5M2 V3.7 电子快门声替换

`SHUTTER.LMD` 是现有纯 L1 底座、Core ABI v9 及以上的 SD 插件。原厂播放任务请求电子快门音时，插件返回卡上素材的 PCM。自动对焦提示、菜单声、机身静音和音量设置仍由原厂处理。在 [Core ABI v11](../../../docs/02-plugin-arch/150-S5M2-Lumen四分类机内菜单与双主题及Core-ABI-v11.md) 上通过 `osd_mount()` 挂载到「拍摄」。v9/v10 Core 继续使用页面注册接口。实机扬声器听感待验。

**依赖与验证等级**　可单独启用 SHUTTER，无需启用 ISP 或闪光提速。[发布台账](../../../docs/RELEASES.md)中包含此模块的 `v0.2.0` 已通过真机验收。配套新 Core 和 DUALFMT 的组合仅通过 QEMU，核对了菜单、音频缓冲和选择恢复。下方保留旧版测试记录。与 [DUALFMT](../dual_format/README.md) 同用时，请在格式化前独立备份音频并检查所有文件符合其大写 8.3 限制。

## 准备音频

| 项目 | SD 文件要求 |
|---|---|
| 文件 | `/LUMIX/SHUTTER/*.RAW`，从第一个采样值开始的纯 PCM，无 WAV/RIFF、CAF 或其它容器头 |
| 采样 | 48,000 Hz，有符号 16 位小端，双声道交错。每帧 4 字节，顺序为左低、左高、右低、右高 |
| 长度 | 1–16,384 个完整帧，即 4–65,536 字节，必须是 4 的倍数。最大时长 341⅓ ms |
| 建议 | 150–260 ms。原厂三种单段音约为 201、260、260 ms。转换器输出同相、等幅的左右声道，与原厂素材一致 |
| 对齐 | 卡上文件只需整帧。插件在 RAM 中补零到 2,048 字节；播放器缓冲起始地址满足 128 字节对齐，96 kHz 路径由插件逐帧复制并保持时长 |

65,536 字节是本插件在已核实的缓冲范围内设定的上限。固件证据没有给出适用于所有声音或所有机型的硬件最大时长。无头 PCM 不携带格式信息，单靠文件内容无法识别错采样率、错端序或所有压缩格式。请先转换；改扩展名不会改变音频编码。

在仓库根目录执行：

```sh
python3 mods/build.py --features all --osd-plugins work/build/shutter-menu
python3 mods/plugins/shutter_sound/convert_shutter_sound.py click.wav CLICK.RAW
```

有 FFmpeg 时可直接输入 WAV、MP3、M4A、FLAC；没有 FFmpeg 时可转换 8/16/24/32 位整数 PCM WAV。默认混为单声道、重采样后复制到左右声道，施加 −3 dB 增益，不做响度归一化。建议源素材峰值留有余量，在编辑器给首尾加约 2–5 ms 淡入淡出，避免瞬态削波与切边爆音。超长默认报错并保留已有输出；显式加 `--trim` 才会保留前 16,384 帧。可用 `--gain-db -6` 进一步降低电平。

## 安装和撤回

1. 在已有纯 L1 底座的卡上更新 `/LUMIX/LUMEN.LMD`。旧版底座从 `/LUMIX/S5M2DK.LMD` 加载 Core，使用该路径的卡须将同一份新 Core 复制到该文件名。将 `SHUTTER.LMD` 和需要的其他插件放入 `/LUMIX/MODS/`。在原有 `LIST.TXT` 中为需要启用的插件各留一行。写卡后逐文件比对本地产物的字节与 CRC32。
2. 首次带卡启动会在加载插件的卡槽创建 `/LUMIX/SHUTTER/`。将不同名字的音频放入该目录，再带卡启动。支持 FAT 8.3 可显示的 ASCII 短文件名，例如 `CLICK.RAW`、`SOFT.raw`。每次加载最多采集 64 个匹配短名，随后逐文件读取并校验。菜单按目录枚举顺序列出通过校验的文件。
3. 在 Lumen OSD 中进入 **拍摄 → 自定义快门声**（英文为 **Shoot → Shutter sound**，旧 Core v9 仍从 Shutter 进入）。按 SET 打开列表，上下键或转盘移动光标，SET 确认，返回键取消。右侧勾号表示当前已生效的选择。选中素材后下一次电子快门播放即采用新音色。
4. **Stock / 原厂默认**始终可选。首次使用且没有选择记录时，有效的旧文件 `/LUMIX/SHUTTER.RAW` 会作为 Legacy 项继续生效。也可以将旧文件移入新目录，自行命名并在机内选中。显式选择 Stock 后，旧文件仍在卡上也会保持 Stock。
5. 选择结果使用 `shutter` 命名空间的 A/B KV 保存，两个 32 位字完整编码短文件名的主体，确认时一并刷盘。文件被删除、改名或替换为无效内容时使用原厂音。播放开关注册为插件 RAM 的 `LIVE_ONLY` 受保护设置，PRE_FLUSH 停用播放，POWER_OFF 撤销数据区和两处播放钩子。原厂 EEPROM 音色、音量和静音设置继续生效。关机后移除插件或拔卡，冷启回到原厂播放路径。

## V3.7 的固件证据

以下地址为 V3.7 的虚拟地址（明确标注 PA 的除外）。`test_shutter_sound.py` 使用本地 `work/dec_v37_full/` 的 `05_program.bin` 和 `06_compress_pr_raw.bin` 复核指令指纹、表长、资源地址、字节数和 36 份原厂 PCM。测试不导出原厂音频。

| 环节 | 实证 |
|---|---|
| 资源表与存储 | `program` VA `0x10FA3DE80`（文件偏移 `0x118080`），28 项 × 64 字节。每项含 ID，偏移 +8/+16 为 48 kHz 两个源地址，+24/+32 为 96 kHz 两个源地址，+40 为 48 kHz 字节数。原厂源地址指入解压后的 `06_compress_pr`，音频初始化函数 `0x11CE1B550` 将各项拷到播放用 DRAM（PA `0x42C488800` 起），并更新运行期表指针 |
| 快门事件 | `0x11D26F494`、`0x11D26F56C` 和 `0x11D26F4FC` 分别给出基准 ID 14、17、20，`0x11D376240` 按原厂三种音色加 0–2。前两组用于分段事件，20–22 用于单段事件。插件对九个 ID 均提供同一素材；若机身发出两段事件，两次均会取该素材 |
| 播放取数 | 播放任务 `0x11CE1BB30` → `PlaySound`（`0x11CE1AB10`）→ `0x11CE1AC20` 的 BL → `audio_soundplay_get_data`（`0x11CE1B700`）。通过链式 BL Hook 先调用下游，仅替换属于原厂快门项的返回地址和字节数。保留其它 Hook 的自定义返回值 |
| 格式与块长 | 音频配置 `0x11CE1D128` 附近可对照原厂音频测试字符串识别 48/96 kHz、16 位编码；播放路径设置双声道。九个快门 ID 的四个指针共 36 份素材逐帧按 s16le 解读，左右样本全部相同。高速率表项用两倍字节数。驱动 `0x11D5D9094` 检查缓冲地址 128 字节对齐；`0x11CE1AC30` 起的快门播放分支将总长分成两页、每页向下取整到 1,024 字节，因此插件补齐总长。提交前在 `0x11CE18E28` 检查物理起止地址同属 64 MiB 窗口 |
| 缓冲所有权 | 原厂诊断加载器 `0x11CE1B860` 读取其独立的 `\sound.raw`；缓冲 VA `0x115CB8700` 至长度字 `0x115CE9440` 相距 200,000 字节。插件最多占用 196,608 字节，在该区空闲、指纹及原值校验通过时登记可撤回的零填充区补丁。托管堆保留一块 192 KiB 暂存区，到卸载或暖关机释放。已经提交过播放地址时，改选先在暂存区准备数据，下一个匹配的播放请求才复制新样本。PRE_FLUSH 停用替换，Core 暖关机清除数据并恢复 Hook。文件身份保存在卡上 |

原厂 48 kHz 表长如下。96 kHz 分支的每项长度为下列数值的两倍。

| 音色 | 第一段（ID / 字节） | 第二段（ID / 字节） | 单段（ID / 字节） |
|---|---|---|---|
| 1 | 14 / 38,400 | 17 / 38,400 | 20 / 38,528 |
| 2 | 15 / 38,400 | 18 / 48,000 | 21 / 49,984 |
| 3 | 16 / 28,800 | 19 / 48,000 | 22 / 49,984 |

## 复核

```sh
python3 -m unittest -v mods/plugins/shutter_sound/test_shutter_sound.py
```

在已有验证用 NAND 和装好上述文件的 FAT 卡镜像上，将 `EXPECTED_RAW` 指向与当前选中素材逐字节一致的本地非全零 RAW，再运行：

```sh
python3 mods/verify_qemu.py coldboot --nand "$BASE_NAND" --card "$TEST_CARD" \
  --out-dir work/shutter-sound/replay --lmod-only \
  --lmod-state-pa 0x402900000 --core-ledger-pa 0x402A40000 --heap-meta-pa 0x402A50000 \
  --shutter-raw "$EXPECTED_RAW" --test-poweroff
```

`--shutter-raw` 逐字节比对两种采样率的实际缓冲，并在暖关机后检查零填充和原始指令。另有仅用于 QEMU 的 [取数测试插件](../../sd_loader/tests/test_shutter_query.c)。把同一源码分别用 `build_lmod.py build --reloc` 构建为 `SHTQUERY`、`SHTCHECK`，在测试清单中将两者排在 `SHUTTER` 的前后；正常测试供给 4,096 帧测试音，预期日志为 `shutter query 56/56`。回退测试另放内容为四字节 `STOK` 的 `/LUMIX/STOCK.QA`，并缺省素材或提供无效素材，预期为 `shutter stock 56/56`。测试插件不随用户插件归档。

### 文件页回归（历史测试）

下例使用当时的七模块清单。当前八模块清单的完整复测命令见 [152](../../../docs/02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md#本地复验)。

使用一张全功能测试卡，首次启动前确认 `/LUMIX/SHUTTER` 尚不存在。加载 SHUTTER 后，离线枚举卡镜像确认该目录已创建。在其中依次放入两份不同的有效素材 `FIRST.RAW`、`SECOND.RAW` 与含头、非整帧、超限文件。从 Stock 和空 KV 开始，运行：

```sh
python3 mods/verify_qemu.py coldboot --nand "$BASE_NAND" --card "$TEST_CARD" \
  --out-dir work/shutter-menu/rc-boot1 --verify-osd-isp --verify-logc3 --expect-style-id 0x1f \
  --lmod-state-pa 0x402900000 --core-ledger-pa 0x402a40000 --heap-meta-pa 0x402a50000 \
  --core-expect-loaded 7 --core-expect-failed 0 --shutter-menu FIRST.RAW --shutter-raw SECOND.RAW \
  --test-poweroff --nand-writeback
```

此场景使用英文机内菜单和七插件清单。脚本操作快门声、闪光提速的取景升频和 ISP Clean 预设列表，并核对关闭后字节回读。用写回的 NAND 和同一张卡运行 `--verify-auto-restore --expect-restored --shutter-raw SECOND.RAW` 可重复检查文件恢复。换用 `--no-card --expect-stock` 检查原厂回退。

本次使用 `v3.80-pure-l1-r1` 底座。最终构建通过了指定的 67 项单测和 32 项闪光灯插件测试。QEMU 暖关机时七个插件均完成清理，两处播放指令恢复原值，声音缓冲清零。用写回 NAND 带卡冷启后，两种采样率的缓冲都匹配 `SECOND.RAW`。用同一 NAND 无卡冷启后，两处播放指令保持原厂值。截图与日志分别位于本地 `work/shutter-menu/rc-boot1/`、`rc-boot2a/`、`rc-boot2b/` 和同名的 `.log` 文件。

引导链复核通过。NAND 比对另列出 `eep_ow_b`、`lens_hist`、`music`、`menu_save`、`kizu_data` 五个运行期分区有差异。本次验证使用已装纯 L1 的 NAND；原厂菜单升级与实机扬声器听感仍待验证。构建与校验和在 `work/releases/unverified-osd-shutter-v37-r2/`。

另外复制两张保留同一份选择记录的卡。第一张将 `SECOND.RAW` 换成 4,096 帧有效素材，冷启后 18 项快门查询均指向自定义缓冲，其余 38 项保持原厂值。第二张将同名文件换为带头文件，冷启后 56 项均返回原厂地址与长度。日志为 `work/shutter-menu/rc-probe-good.log` 和 `work/shutter-menu/rc-probe-bad.log`。

### 旧版单文件插件的验证记录

- 指定的 59 项仓库测试和 7 项快门音测试通过，连同闪光灯插件共 97 项通过。覆盖 WAV/MP3/M4A/FLAC 实际编解码、纯 Python WAV 回退、上限和裁剪、读卡失败、托管堆分配失败、指纹不符、重复加载、诊断区让出与撤销。
- 以全套七插件和两枚测试探针进行 QEMU 冷启。有效音频时 18 项快门查询返回自定义缓冲，其余 38 项保留原厂值；缺文件、空文件、6 字节非整帧文件、超限文件、RIFF 五张独立测试卡分别获得 56/56 原厂结果。每次暖关机后核对了 Core 清理。65,536 字节上限另行实测，48/96 kHz 两个缓冲共 196,608 字节，逐字节匹配并在暖关机后清零。日志位于本地 `work/shutter-sound/matrix-*/run.log`。
- 采用上列七插件顺序，全菜单通过 CineLike A2、4K60、LogC3、Fn 和 ISP Clean 回归。暖关机后回读，两个声音 Hook 恢复且缓冲清零；再从同一写回 NAND 带卡冷启，LogC3、4K60 和 ISP 预设均恢复。拔卡冷启恢复原厂格调、录制规格、Fn 与 Q 菜单。本地日志和截图位于 `work/shutter-sound/integration/`。
- 原厂取景器截图与按键追踪已记录。模拟器采到了半按、全按，重试半按时超时，未捕获实际音频播放提交。固件取数、缓冲回读和截图都不足以证明机身扬声器出声。
- 使用既有 `v3.80-pure-l1-r1` 验证底包，此次未生成固件包或重走菜单升级。引导链核对使用 `boot_guard.py` 与 `nand_boot_guard.py --real-hardware`。带写回的全菜单运行中，后者报告五个运行期分区有变化（包括 `music`），四份 loader1、MBR、program 引导头均通过核对。
