# LUT Plus r5 · S5M2 V3.7 实验插件

**unverified，限模拟器研究。** 可以直接使用原始 .cube 文件。真实色彩、录制中拔卡及外部写入路径尚未完成验收。无需改动现有兼容的 L1 或 Core ABI v11。

## 准备实验卡

1. 使用已安装兼容 L1 的模拟器 NAND。构建九模块用 `python3 mods/build.py --features all --all-plugins work/lut-build`。将 LUMEN.LMD 放在 /LUMIX/，其余模块与 LIST.TXT 放在 /LUMIX/MODS/。已有兼容卡只需替换 LUTPLUS.LMD 并确认清单中登记一次。保留用户 A/B KV 和模块启停配置。
2. 在加载插件的卡上创建 LUMIX/LUTS/LIST1 至 LIST8 中需要的目录，直接复制原始文件。无需运行 prepare.py。写入离线测试卡后逐文件回读，核对字节和 CRC32。示例目录如下。

```text
LUMIX/LUTS/
├── LIST1/
│   ├── 01 Amber.cube
│   └── 02 Rose.cube
└── LIST2/
    └── 01 Azure.cube
```

3. 冷启动，进入 **Lumen → 拍摄 → LUT 扩展 → LUT 列表**，选择「扩展列表 1」或「扩展列表 2」。英文名为 List 1、List 2。列表号跟随目录号，缺号不会重排记忆。更改卡上文件后重新冷启动。
4. 从原厂 Real-Time LUT 或照片格调 LUT 1 / LUT 2 选择槽位。给 Lumen 和 Real-Time LUT 分配不同的 Fn 键。要退出虚拟视图，选择「原厂 / Stock」或恢复原厂列表。**禁止录制中换组。** 使用 DUALFMT 前另行备份原始库，其长文件名恢复没有保证。

### 查看当前列表的 LUT 名称

在「拍摄 → LUT 扩展」直接查看前三个 Set。切换列表后名称随原厂 RAM 视图更新。向下滚动查看更多，从「LUT 列表」向上可跳到 Set 39。原厂列表也可浏览，未使用的位置显示「空槽 / Empty」。名称行仅用于浏览，SET 和右键不会应用 LUT、改变列表或写入记忆。实际选用 LUT 请进入原厂选择器。

Core v11 注册时复制挂载行数。子页固定为 3 个控制行和 39 个名称行。由于 ui_move 跳过 VAL_INFO，名称行使用可聚焦的 VAL_ACTION 并忽略交互。按原厂记录步长 0x308，从 +8 有界复制至各行独立缓冲，最多 31 个 UTF-16 码元。长名称受屏幕列宽限制。

菜单快速验证使用 --lumen-scenario lut-names --lumen-zh，并沿用下文 lut-bank 的模块数、路径和 Q 绑定。以原厂列表启动，LIST1 和 LIST2 首项分别为 Amber 和 Azure，LIST1 可追加样本验证滚动。验证脚本检查首尾回绕、只读行交互、换组及恢复原厂。

### 文件规则与错误处理

- 每组按 DFS 可见名称排序，ASCII 忽略大小写。取前 39 个 .cube 或 .cub，建议用两位数字前缀。非递归，忽略隐藏及系统属性、点开头的文件。DFS 查询按 DUALFMT 的 96 条记录边界执行，根目录和每组均需少于 96 个可见条目。路径中的文件名上限为 108 字节。标题优先用 UTF-8 TITLE，缺省用 DFS 返回的文件名去扩展名。DFS 只返回短名时可能看到 0AMBER~1。需要显示长名称时请在文件中提供 TITLE。显示最多 31 个 UTF-16 码元，字形取决于原厂字体。
- 单文件上限 2 MiB，单行上限 4096 字节。支持 UTF-8 BOM、CR/LF、注释、科学计数法、9/17/33 阶 3D RGB，红色变化最快。DOMAIN_MIN / MAX 可省略或明确为三个 0 / 三个 1。拒绝非单位域、1D、混合 LUT、65 阶、未知指令、非有限或越界 RGB、点数不符。文件异常时整组不发布，检查卡上源文件。解析在换组或冷启恢复时同步进行，大组会有等待。
- 识别独立注释行 `#LUMIXPHOTOSTYLE STD` 和 `#LUMIXPHOTOSTYLE VLOG`，基础格调 ID 分别为 0 和 10。默认 Standard。不能仅从 RGB 推断 V-Log。已识别的标记语法中不支持的值会使列表加载失败。依据为 06 的 0x11d227130 格式字符串指针、0x11d226c44 及 0x11d227110 后的映射。主机测试仅验证解析，尚未验证机身成像。
- 未发现原始候选文件时允许读取旧版 INDEX.BIN 和 B01S01.LUT 等文件。勿混用两种库。旧版 prepare.py 可用于离线对照。旧索引仍按 LUT1 头、76 字节记录和 RGB CRC 检查。

### r5 实现

[raw_catalog.h](raw_catalog.h) 在初始化校验 V3.7 指令指纹，使用 DFS 0x11cf33ae0 / 0x11cf33e10 枚举和释放查询。目录项布局参见 [文档 152](../../../docs/02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md)。切换时走 Core file_read 逐文件复用一个 2 MiB 缓冲。按候选个数预留每槽最大 215622 字节，优先双缓冲。只够单缓冲时切换大组先回原厂，失败保持原厂。标题、格调、阶数和 RGB 指纹决定该组记忆是否有效。

[cube.h](cube.h) 采用有界整数十进制解析，保留 14 位有效数字并跟踪舍弃的非零尾数，量化为小端 RGB16。极接近量化边界时可能和浮点解析相差一个单位。原厂 0x11d2268c0 / 0x11d227260 用于格式对照，不调用完整导入流程。PQ 加载只读 RAM，原厂对象 +0x10 和标题记录 +6 使用所选基础格调。PRE_FLUSH 不进行读卡、解析或 KV 写入。

## 使用与记忆

Lumen → 拍摄 → LUT 扩展 → LUT 列表。选原厂或使用恢复原厂列表可退出虚拟视图。进入原厂 MY PHOTO STYLE 的 LUT 1 或 LUT 2 后，使用原厂 LUT Select、DISP、方向键与 SET。Bank 0 保留机身原有内容。虚拟列表仅用于选择，所有导入、删除、重命名、排序及样例恢复都应先回原厂。状态行的只读指插件的写入保护，原厂按钮没有全部置灰。

- 每个列表在 `lutplus` 命名空间中使用 `bN_0` 校验内容和顺序，`bN_1` 到 `bN_4` 存两组 8 字节状态。每组为实时 LUT 开关与 ID、双层开关、双层 ID 和两层不透明度。各 MY PHOTO STYLE 共用该 Bank 的选择。原厂启用照片与视频分离时分别记忆。更换排序、标题或数据会使该位置的旧记忆失效。
- `bank` 记录当前列表。`gs_virtual` 的比较地址指向插件私有 RAM 标志，Core 负责同步与 PRE_FLUSH 清零。原厂 EEPROM 不承载自定义 ID。关机回调只恢复 RAM 快照，禁止 SD I/O。启动时还比较 OW 原厂字段指纹，发生变化则留在原厂。指纹不覆盖所有机身状态。另在按键任务检测卡存在信号，详见下文。
- 整组校验完成后发布。优先使用双缓冲。两组过大时先回原厂再复用单缓冲，读取失败可停留原厂。单组最大 8,409,258 字节，另需 30,264 字节保存 39 条原厂名称记录。实际受共享堆剩余容量限制。禁止录制过程中换组。

## 实现依据

仅支持当前 V3.7 的 06 镜像。全部拦截点和指令指纹见 [sites.h](sites.h)。入口为 [lut_plus.c](lut_plus.c)，没有 L1、引导分区或原厂菜单 XML 改动。

- 名称镜像位于 `g_settings + 0x114bc`，记录间隔 `0x308`。Set 1 对应内部 ID 2，Set 39 对应 40，41 为 No LUT。虚拟视图覆盖记录 2–40 的映射、基础格调和 UTF-16 标题。阻止 `0x11d079130` 在切换模式时重新拷入原厂标题。
- 实时 ID、图层 ID、开关和密度的 setter 入口分别包括 `0x11cfa1770`、`0x11cfa3100`、`0x11cfa2e90` 和 `0x11cfa7850`。虚拟分支更新 RAM、A/B KV，并调用 guarded_setting_sync。原厂分支沿原调用链继续。
- `0x11d2244d4` 和 `0x11d224560` 分别处理 PQ 版本键与加载。沿用原厂 `0x11d225d90` 分配对象和原厂释放路径，RGB 从对象 +0x14 开始。换组后使上游比较失效，再调用 `0x11cfa6b30`。诊断计数在复制后递增，记录的是索引 CRC，不能替代 ISP 像素或文件验证。
- 虚拟分支拦截现已定位的写入及名称回写点。原厂 `0x11cf8d880` 异步保存由 `0x11cf8db30` 轮询。只跳过调用会导致关机停在警告画面。虚拟保存无待写数据，若不存在排队的原厂传输，则同步标记完成。若原厂传输在途，保留原处理。尚未验证覆盖所有外部控制和设置恢复路径。

## 验证与复现

本地运行 `python3 -m unittest mods/plugins/lut_plus/test_prepare.py`。包括原始文本解析、排序、容量保护、转换顺序、边界与损坏输入、06 指纹、C 状态机。主机测试用模拟 RAM 和 KV 直接驱动 setter，覆盖实时 ID、双层 ID 与密度、照片和视频分离、读失败、挂载失效、关机零 I/O。它无法证明物理成像效果。

QEMU 使用英文菜单、Q 已绑定 Lumen 的私有实验卡和原厂安装器升级后的 NAND。请先按 [双卡实验的卡镜像准备流程](../../../docs/02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md) 准备一次性副本。出厂菜单记忆应停在 Firmware Version，加载顺序以本次构建的 LIST.TXT 为准。测试卡 LIST1 下按序为 Amber、Rose、Copper，LIST2 为 Azure、Ocean、Indigo，分别为 17、9、33 阶。使用不同 RGB 数据。首次运行要清除实验卡的旧 LUT 记忆或换新副本，保留 Q 绑定。

```sh
r=work/lutplus
n="$r/install5/work/nand.raw"
set -- --lmod-state-pa 0x402900000 --core-ledger-pa 0x402a40000 --heap-meta-pa 0x402a50000 --core-expect-loaded 9 --core-expect-failed 0
python3 mods/verify_qemu.py coldboot --nand "$n" --card "$r/raw5.raw" --out-dir "$r/raw5" "$@" --lumen-scenario lut-bank --test-poweroff --nand-writeback
python3 mods/plugins/lut_plus/compare.py "$n" "$r/raw5/nand-cold.raw"
python3 mods/verify_qemu.py coldboot --nand "$r/raw5/nand-cold.raw" --card "$r/raw5.raw" --out-dir "$r/raw5-card" "$@" --lmod-only --check-lut-boot film
python3 mods/verify_qemu.py coldboot --nand "$r/raw5/nand-cold.raw" --no-card --out-dir "$r/raw5-stock" --lmod-only --check-lut-boot stock
```

标准九模块场景核验列表、名称、原厂不透明度、同槽跨组调用、原厂回退和关机。双层场景使用另一张新卡，在清单最后追加仅限 QEMU 的 [LUTKEY](../../sd_loader/tests/test_lut_select.c)，预期模块数改为 10，带卡复检使用 `--check-lut-boot dual`。测试模块的构建命令如下。

```sh
python3 - <<'PY'
from pathlib import Path
from tools.packaging.build_lmod import build, TARGET_FW
build(Path("mods/sd_loader/tests/test_lut_select.c").resolve(), "LUTKEY", None,
      Path("work/lutplus/LUTKEY.LMD").resolve(), TARGET_FW, None, reloc=True)
PY
```

模拟器 MICON 没有原厂 LUT Select 键。测试模块在照片格调 LUT 行将左右事件转为 `0x54`，由原厂 `0x11cbd7b20` 分发，`0x11cbda248` 和 `0x11cbda22c` 分别进入两层选择器。列表滚动、DISP、SET、选择与保存走原厂事件流程。它不设置任何 LUT 值。严禁部署此辅助模块到机身。

r2 本地证据位于 `work/lutplus/`。九模块回归见 `r2.log`，独立列表场景见 `b5.log`，双层场景见 `dl2.log`。原厂列表及两个图层分别见 `dl2/lut-native-list.png`、`dl2/lut-one-rose.png`、`dl2/lut-two-amber.png`。带卡冷启 `dl2-card.log` 回读开关 0x0101、ID 0x0203 和密度 0x5a5a。无卡冷启 `b5-stock.log` 回读 Sample LUT1。

### r5 本地实测记录

相对 work/lutplus/。r5 卡将 0Amber.cube、1Rose.cube、2Copper.cube 以及 0Azure.cube、1Ocean.cube、2Indigo.cube 分组倒序写入两个目录。每组依次为 17、9、33 阶。只含原始 LUT 文本，未放 INDEX.BIN 或转换文件。raw5-cardcheck.log 记录文件大小、短名和模块校验。机内标题来自 TITLE，实际短名如 0AMBER~1.CUB。两个 17 阶样本的原厂加载诊断 CRC 为 0x8721ac48 与 0xf71e535f，与离线转换对照一致。

- 安装器与引导复核见 install5.log、r5/install-check.log、raw5-guard.log。九模块全功能卡见 clean5b.log，带卡及无卡复检见 clean5brestore.log 和 clean5bstock.log。中文菜单见 zh5b/lut-shoot.png、zh5b/lut-picker-film.png，英文切组和关机见 raw5.log。带卡 raw5-card.log 为 Amber 90，无卡 raw5-stock.log 为 Sample LUT1 100。
- 使用已在原厂菜单将 Q 绑定 Real-Time LUT 的 diag/nand-cold.raw，复制测试卡并仅清除覆盖 Q 的 gs_fn14 值及更新校验。fn5/lut-fn-list.png 和 recall5/lut-fn-entry.png 显示虚拟列表与重启恢复。仅恢复卡副本的 Q 到 Lumen 后，swap5.log 记录实时选择 0x401 → 0x201 → 0x401。双层专用十模块场景见 dual5.log，dual5-card.log 冷启记录开关 0x0101、ID 0x0203、密度 0x5a5a。
- 卡 1 空闲热拔见 eject5/lut-ejected.png。复用 offline4 无卡用户改选 No LUT 后的 NAND，在 guard5 冷启动保留用户选择，kv5.log 复核 A/B 两份 CRC 与清零状态。
- 原厂编辑按钮仍可触发成功提示，实际修改已被拦截。writes5/walk2.png 至 walk4.png、walk5.png 至 walk7.png、walk12.png 至 walk13.png 依次为确认删除、换序、改名 AmberA 后仍保留原 Amber。另用镜像副本在根目录增加 AZURE.CUBE 并确认覆盖，命中 0x11d227e60 后被拒绝，见 import5/walk3.png。回读见 writes5-compare.log、import5-compare.log 与下文 NAND 核对范围。不要用虚拟列表编辑原厂库。

### NAND 证据的范围

以安装完成后的 NAND 为基线，按 [文档 98](../../../docs/04-firmware-crypto/98-原版SD升级与loader1装载.md) 目标地址减 0x60000 并按 OOB 映射。两次实验中 `menu_save`、`lut_data`、`lut2_data` 逻辑内容逐字节相同，OW 两份的 +0x7c00、+0x100d9、+0x100f1 三段也相同。通用引导保护器 B4 使用文件载荷偏移差，报告的 menu_save 范围与该映射不一致。保留两份结果。正常关机后 menu_save 两块及 eep_ow_b 首块发生重映射，未激活虚拟列表的全功能对照也有同样现象。可确认核对范围内未留下虚拟内容，不能据此宣称 NAND 无写事务或无擦除。引导保护器 B1–B3 仍须单独通过。

### r4 原厂 Real-Time LUT Fn

在原厂 Fn Button Set → Setting in REC mode → Q → Image Quality 1 选择 REAL TIME LUT。日常请为 Lumen 和实时 LUT 分配不同的按键。以下路径均相对本地 work/lutplus/。

- rt2.log 的临时桥只在 0x11cfcfcb0 改按下事件，Q 槽 0x14 的实际绑定仍是 Lumen 0x130。0x11cfd0480 读取绑定，0x11cfcfdd0 记录活动槽，0x11cfcfebc 对此分支跳往 0x11cfd0118 返回。后续分发 0x11cfd8a10 经 0x11cfd8bd4 和表 0x11e74a284 将 0x133 导向 0x11cfd9930，取 0x23 的选择后调用 0x11cbd6c80。未单独跟踪释放指令。fnp/walk11.png 至 walk13.png 和 fnp.log 记录正式绑定变化。模拟器 TAB 即 Q，九模块 write4/walk10.png 也能进入。
- Standard 格调下还存在确认丢失。无插件 nc/qemu.log 中 0x11cfa3b00 在 0x11cfa3b10 因格调不等于 0x23 早退，确认路径 0x11cbd5cac 跳过常规设置。仅在虚拟列表、格调 0、来源字节 0x1150d605f 为 1 或 2 时，0x11cbd6d94 恢复实时对，0x11cbd5ca0 与 0x11cbd5974 校验游标并在确认时提交。未强制切换格调，不能据此判断 Standard 下 ISP 会启用 LUT。
- 在已保存 Q 绑定的 diag/nand-cold.raw 上使用 coldboot 的 --lmod-only --check-lut-boot fn --test-poweroff --nand-writeback，随后用其 NAND 和卡副本运行 --lmod-only --check-lut-boot recall。fn4.log 与 fn4/lut-*.png 显示 0x408b 单项和 DISP 0x4089 列表，Amber → Rose → Copper，预览不提交，确认后实时字段依次为 0x201、0x301、0x401。recall4/lut-fn-entry.png 冷启恢复 Copper。另用卡副本切回 Q 绑定 Lumen，保留 LUT KV，--lumen-scenario lut-swap 在 swap4.log 读到 Film → Studio → Film 为 0x401 → 0x201 → 0x401。该场景截图是照片格调行，实时 ID 以日志为准。这些卡含第十个测试模块 LUTKEY，只转换照片格调行的方向事件，未代理 Q。

### r4 拔卡与无卡改选

- DFS 挂载状态可能滞后。0x11cfdba00 的按键任务检查 0x11d2a9bc0 和 0x11d2a91c0 对应的卡存在信号，发现移除时恢复 RAM 并使挂载失效。使用一次性镜像和 --lmod-only --check-lut-boot eject。eject4.log 在 QMP 弹出 sd0 后、下次用户输入前检测到原厂标题，eject4/lut-ejected.png 为 Sample LUT1。依赖任务继续收到事件，未覆盖卡 2、写入或录制中拔卡、热插自动重挂。
- 从 fn4 关机 NAND 复制无卡启动，仅在可丢弃副本上用原厂 Library 删除正在使用的 Sample LUT1，Fn 确认 No LUT 后正常关机。offline4/walk4.png 和 reinsert4/lut-user-choice.png 显示重新插入原 Film 卡冷启后仍为 No LUT，reinsert4/lut-user-library.png 保留其余样片。--check-lut-boot guard 核验 OW 和游标 41。kv4.log 中两个副本 CRC 均通过，bank 与 gs_virtual 从 1 变为 0。原厂 Standard 下 live 仍为 0x201，和无卡原厂行为一致。此例只证明已采样的 OW 变化受保护，未覆盖直接换成另一非空 LUT。

### r4 写入审计与回归

- xrefs.log 为直接分支审计。原厂导入 0x11d224638 → 0x11d227e60，后续写入及样片恢复分别指向 0x11d228550、0x11d228640。imp5/qemu.log 命中读取入口，imp5/walk3.png 为读取失败。write4/qemu.log 命中 0x11cfa3c40、0x11cfa3df0、0x11cfa3b60，walk2 至 walk9 覆盖删除、排序与改名确认。按钮可能仍可点击。未穷尽间接调用、外部控制和在途事务。
- phase-summary.log 按 QEMU 日志字节位置记录关机时序。PRE_OFF 后 0x11d025920 调用 Custom Mode 保存 0x11cf8cbb0，事件 0xf0040016、缓冲 0x11093e450、长度 0x23c00。首个观测 DMA 0x9093ec50 匹配缓冲加 0x800 的物理地址，早于 LUT 保存调用点 0x11d0259e4。LUT 保存 0x11cf8d880 的事件为 0xf004001d，缓冲 0x110935450，本次未观察到该入口。TCG 翻译日志不能统计每次执行，也不能归因每一页。
- compare.py 可追加 --trace 对应的 qemu.log。trstock、phase、bank4、write4、imp5 的 -compare.log 按前后 OOB 映射的物理块统计。menu_save 有 66 次编程、2 次擦除，OW 交替副本之一有 2 次编程、1 次擦除。两份 LUT 数据均为零次。menu_save 和两份 LUT 数据全量一致，每份 OW 仅核对 441 字节。无法排除中间映射或其他物理块写入。通用 B4 告警仍保留。
- install3.log 为原厂安装器升级，clean4.log、clean4restore.log、clean4stock.log 为干净九模块卡全回归及带卡、无卡检查。bank4.log、bank4-card.log、bank4-stock.log 为列表场景。Fn 实验卡带自定义 Q 绑定，不能替代要求默认 Q 的通用回归初始卡。r4 仅归档实验插件，保持 unverified。
