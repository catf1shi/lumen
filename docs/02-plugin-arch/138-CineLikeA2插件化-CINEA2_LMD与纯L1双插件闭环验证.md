# 138 · CineLike A2 插件化：`CINEA2.LMD` 与纯 L1 双插件闭环验证

> **日期**：2026-12-09  
> **状态**：**AGENTS.md 四道 QEMU 验证门全通过（纯 L1 `sd_loader`-only 官方安装器刷入 + `nand_boot_guard` + FAT32 / 64 GiB exFAT 双插件冷启动 + 拔卡纯原厂对照 + Playback 安全键熔断 + 截图自证）**  
> **关联文档**：[docs/135](135-RTOS微加载器-sd_loader落地与QEMU验证.md)、[docs/136](136-RTOS微加载器交接-2026-12-08.md)、[docs/137](137-S5M2插件化架构设计-借鉴Luminol与MP4Lite4K60示例.md)、[docs/129](../03-features/129-A2移植交接-2026-12-07.md)、[docs/130](../03-features/130-融合固件-CineLikeA2与MP4Lite4K60.md)

---

## 0. 一句话结论

在**零修改 L1 常驻底座（`mods/sd_loader/loader.c` 保持不变，现有已刷 L1 NAND 无需重刷）**的前提下，扩展 L2 Core 与 LMOD 工具链支持 256 KiB 大插件槽（Slot 9–12），把完整的 CineLike A2 v3（S1M2E 真 17³ R2Y 3D LUT、4 档色调曲线、8 处 DR `-0x100` 补偿、照片+视频双模式、29 语言本地化标题与原生 OpenVG `fmt=11` `CNEA2` 大小矢量图标）全部下沉为 SD 卡 L3 插件 **`\LUMIX\MODS\CINEA2.LMD`**（`71,644 B`），与 **`LITE60.LMD`** 在同一块**纯 L1（仅改 `06_compress_pr` + `18_eep_fix`、`05/07/26/27` 100% 原厂）** NAND 上协同热加载并完成全流程 QEMU 闭环。

---

## 1. 架构与内存布局扩展（L2 + Tier-2 Slot 9–12）

| 区域 | VA 范围 | 容量 | 用途 |
|---|---|---|---|
| `Slot 4`（L2 Core） | `0x102A00000 .. 0x102A3FFFF` | 256 KiB | `S5M2DK.LMD`（`9,120 B`，`bss=49,736 B`） |
| Ledger + Persist | `0x102A40000 .. 0x102A4FFFF` | 64 KiB | `DKLG` 状态账本（16 KiB）+ 不可变持久区（48 KiB） |
| `Slot 5..8`（L3 标准槽） | `0x102A60000 .. 0x102A9FFFF` | 4 × 64 KiB | `LITE60.LMD` 落于 Slot 5（`5,940 B`） |
| Core I/O & KV Staging | `0x102AA0000 .. 0x102ADFFFF` | 256 KiB | `S5M2_CORE_IO_VA` 从 `0x102A50000`（64 KiB）迁出并扩容至 256 KiB，支撑大插件读取 |
| `Slot 9..12`（L3 大插件槽） | `0x102AE0000 .. 0x102BDFFFF` | 4 × 256 KiB | **`CINEA2.LMD` 落于 Slot 9（`0x102AE0000`）** |

L2 Core（`mods/sd_loader/core_main.c`）同步调整：
- `CORE_RB_MAX`: `256 → 512` 条、`CORE_BACKUP_CAP`: `16 KiB → 32 KiB`（双插件实占 `198` 条、`4,999 B`）。
- `core_guarded_target()` 保护红线扩展至 `0x102A00000..0x102BE0000`。

---

## 2. `CINEA2.LMD` 运行时实现要点

核心代码位于 [`mods/cinelike_a2/cinea2_plugin.c`](../../mods/plugins/cinelike_a2/cinea2_plugin.c) 与 [`mods/cinelike_a2/build_plugin.py`](../../mods/plugins/cinelike_a2/build_plugin.py)：

1. **零写 `26_osdover` / `27_osddata`（全部在 Slot 9 驻留 + `07` 跳板拦截）**：
   - **29 语言本地化标题（RID `0x0DAC`）**：在 `07+0xA60C0` / `0xA60F0` 植入两条跳板，分别拦截 `07+0x17A060`（取字符）与 `07+0x17A130`（取指针）；命中 `w0 == 0x0DAC` 时转入插件内 `a2_get_title_char` / `a2_get_title_ptr`（读取运行期语言字节 `0x1212D91B0`，从 Slot 9 `.rodata` 去重 UTF-16LE 池返回对应语言标题，支持运行期切换语言）。
   - **原生 `fmt=11` OpenVG `CNEA2` 矢量图标**：在 Slot 9 `.bss` 运行期构建小图标（`37×15`）与大图标（`52×24`）`fmt=11` 记录（坐标以 IEEE-754 `u32` 字面量存储，零 FP 指令）并刷 D-cache；通过 `api->patch_bytes` 改写 `07+GBASE5`（`0x507AF0`）中已停用旧槽 `0x1139`/`0x11CB`（小）与 `0x10F9`/`0x11C5`（大）指针；同时在 `07+0xA6120` 拦截 `07+0x17A240`（`ensure_glyph_loaded`），对上述 4 个 GID 在非 `kind=3` 路径直接 `ret`，避免原厂 NAND 按需分页覆写。
   - **7 张 Photo Style UI 表**：原地重定位到 `07+0xA6180..` 零区（`patch_zero_fill`，占 2,208 B，零备份池开销）并重指 13 处字面量。
2. **色彩管线与双模式（`05_program` + `06_compress_pr`）**：
   - `58,956 B` S1M2E `CNEA2` 17³ R2Y 3D LUT（SHA-256 `bfc347ad8343…`）直接驻留 Slot 9 `.rodata`，`06+0x818040` 代码洞通过 `ADRP + ADD` 引用。
   - 4 档色调曲线（`8 × 0xD0`）驻留 Slot 9 `.rodata`，`99` 项描述符表（克隆原厂 `95` 项 + 新增 `0x5F..0x62`）、`MAIN_TAB`（30 行）、`SHORT_TAB`（19 行）在 Slot 9 `.bss` 构建并刷 D-cache；`05_program`（相对 `BASE05 = 0x10F926000` 减去 `0x200` 文件头偏移）与 `06_compress_pr` 全部字面量同步重指。
   - 保留 `06+0x56BD70` 资格继承钩子、8 处 HLG Photo 区间收窄、8 处 DR `-0x100` 补偿洞、以及 A/B 双槽 KV 记录（`boot_cnt`, `enabled=1`, `style_id=0x1D`, `rid_title=0x0DAC`, `rid_sm=0x14B8`, `rid_lg=0x14B5`）。
3. **工具链扩展**：[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py) 新增 `Slot 9..12`（256 KiB）与 `-I`/`--include-dir` 参数。

---

## 3. 构建命令

```sh
# 1) 编译 L2 Core + L3 插件（无需重刷已有 L1 NAND；密钥见 docs/79）
mkdir -p work/plugin-a2
python3 tools/build_lmod.py build --src mods/sd_loader/core_main.c --name S5M2DK --slot 4 --out work/plugin-a2/S5M2DK.LMD
python3 tools/build_lmod.py build --src mods/mp4lite_4k60/lite60_plugin.c --name LITE60 --slot 5 --out work/plugin-a2/LITE60.LMD
python3 mods/cinelike_a2/build_plugin.py --out work/plugin-a2/CINEA2.LMD
printf "LITE60.LMD\nCINEA2.LMD\n" > work/plugin-a2/LIST.TXT

# 2) （仅首次需要）打纯 L1 底座 UPD 包（仅改 06_compress_pr + 18_eep_fix；真机请加 --loader1-optA ... --real-hardware）
python3 mods/build.py --features sd_loader --key <docs/79 密钥> \
  --work-dir work/plugin-a2/build-l1 \
  --out work/plugin-a2/pkg-l1-sdloader.bin
```

产出校验：
- `S5M2DK.LMD`：`9,120 B`（`slot=4 load_va=0x102a00000 code_size=9056 bss_size=49736 CRC32=0xb8c54ddd`）
- `LITE60.LMD`：`5,940 B`（`slot=5 load_va=0x102a60000 code_size=5876 bss_size=10510 CRC32=0x37725860`）
- `CINEA2.LMD`：`71,644 B`（`slot=9 load_va=0x102ae0000 code_size=71580 bss_size=13468 CRC32=0x1829c0a4`）
- `pkg-l1-sdloader.bin`：`179,207,168 B`（`CRC32=0x82c94768`, `SHA-256=bebb8e7a93b15684c9267d223292f6ea5dc345a3bcea81a136e15713961e5d46`）

---

## 4. 四道验证门 + 五组 QEMU 实测矩阵

- **门 1（打包闸门 `tools/boot_guard.py`）**：✅ 通过（仅改 `compress_pr#6` 与 `eep_fix#18`，`05/07/26/27` 与引导头 0 字节改动）。
- **门 2 & 门 3（官方 QEMU 安装器 + `tools/nand_boot_guard.py`）**：✅ 在原厂 `nandA.raw` 通过菜单 `Firmware Version → Firmware Update` 33 s 完成刷入并重启；`nand_boot_guard.py` 验证 `loader1` 四份冗余（`f2fd6cd3d04f30e4…`）、MBR 与 `program` 引导头完整未变。
- **门 4（同一份纯 L1 NAND 五组冷启动矩阵）**：

| 用例 | 卡介质与内容 | Ledger / State 实测 | 界面与卡文件判据 | 结果 |
|---|---|---|---|---|
| **Case 1 FAT32 双插件首启** | FAT32：`S5M2DK.LMD` + `LIST.TXT`（`LITE60.LMD`, `CINEA2.LMD`） | `last_rc=0`, `loaded=2 failed=0`, `rec0(LITE60)=106p`, `rec1(CINEA2)=92p`, `rb=198 backup=4999`, `kv_slot=2 kv_gen=2` | 照片选择器 `Cinelike A2` + 右上 `CNEA2`、主菜单 `CNEA2`、视频 Live View 大 `CNEA2`、MP4 Lite `4K 10bit 50M 60p`、取景器同屏 `CNEA2` + `MP4L 4K 59.94p APS-C`、切回 `3.8K 29.97p` | ✅ PASS（[选择器](../evidence/plugin-a2/case1-fat32-photo-a2-selector.png)、[主菜单](../evidence/plugin-a2/case1-fat32-photo-a2-mainmenu.png)、[4K60列表](../evidence/plugin-a2/case1-fat32-mp4lite-4k60.png)、[4K60取景](../evidence/plugin-a2/case1-fat32-liveview-cnea2-4k60.png)、[3.8K30对照](../evidence/plugin-a2/case1-fat32-liveview-cnea2-38k30.png)） |
| **Case 2 FAT32 二次启动（A/B KV 乒乓）** | 同一 `card-fat32.raw` 复启 | `loaded=2 failed=0`, `kv_slot=2 kv_gen=4`, `kv_flushes=2` | 回读卡上 `UD_A.BIN`（`216 B, gen=3`）与 `UD_B.BIN`（`216 B, gen=4`）双槽乒乓轮转与 `CORE.LOG` 一致 | ✅ PASS |
| **Case 3 64 GiB SDXC exFAT 双插件** | 64 GiB 稀疏 exFAT：`S5M2DK.LMD` + `LIST.TXT` + 双插件 | `last_rc=0`, `loaded=2 failed=0`, `kv_slot=2 kv_gen=2`, `rb=198 backup=4999` | 全套 UI 回归（`osd=4335` Rec Quality 与 `osd=4097` Live View）+ `CORE.LOG`/`UD_A.BIN`/`UD_B.BIN` 回读全过 | ✅ PASS（[选择器](../evidence/plugin-a2/case3-exfat64-photo-a2-selector.png)、[4K60列表](../evidence/plugin-a2/case3-exfat64-mp4lite-4k60.png)、[4K60取景](../evidence/plugin-a2/case3-exfat64-liveview-cnea2-4k60.png)） |
| **Case 4 无卡纯净对照** | `--no-card --verify-stock-no-plugins` | `magic=0`（未挂载跳过） | 照片 Photo Style 循环 20 步无 `Cinelike A2`；MP4 Lite 仅原厂 `3.8K 29.97p` 单项 | ✅ PASS（[无卡PhotoStyle](../evidence/plugin-a2/case4-nocard-stock-photostyle.png)、[无卡MP4Lite](../evidence/plugin-a2/case4-nocard-stock-mp4lite.png)） |
| **Case 5 Playback 安全键熔断** | FAT32 双插件卡 + 开机按住 `Playback` | `last_rc=10`, `flags=0x00010000`, `loaded=0`, `log='safe key'` | 未加载 L2/L3，卡上未生成 `CORE.LOG` / `UD_A.BIN` / `UD_B.BIN` | ✅ PASS |
