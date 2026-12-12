# 130 · S5M2 V3.7 融合固件：CineLike A2 + MP4 Lite 4K 59.94p

> 日期：2026-12-07　|　状态：**全四道 QEMU 验证门通过（打包闸门 + 官方安装器刷入 + NAND 引导链复核 + 冷启动双功能同屏截图自证）**
> 一键构建工具：[`mods/build.py`](../../mods/build.py)（功能模块：[`mods/cinelike_a2/`](../../mods/plugins/cinelike_a2) + [`mods/mp4lite_4k60/`](../../mods/plugins/mp4lite_4k60)；QEMU 回归：[`mods/verify_qemu.py`](../../mods/verify_qemu.py)）
> 关联：[docs/109](109-MP4Lite-4K60-可刷包与模拟器刷入.md)、[docs/122](122-取景器状态行根因-OSD双表.md)、[docs/123](123-回放信息页缺项与修复.md)、[docs/125](125-S1M2E-CineLike-A2-色彩管线.md)、[docs/129](129-A2移植交接-2026-12-07.md)

---

## 一、包含功能

基于 S5M2 官方 `V3.7`（`S5m2_V37.bin`）单包融合两套已验证功能：

1. **CineLike A2（v3 完整版）**
   - S1M2E 原厂真 `CNEA2` 色彩管线：17³ R2Y 3D LUT（槽 `0x26` @ `0x210AEA0`，SHA-256 `bfc347ad8343…`）、4 档 A2 色调曲线（`0x67..0x6A → 0x5F..0x62`）、全部 8 处 Cinelike `-0x100` 动态范围补偿。
   - **照片 + 视频双模式**：重定位完整 `MAIN_TAB`（30 行）与 `SHORT_TAB`（19 行），保留 `HLG` / `REAL TIME LUT` / `MY PHOTO STYLE 1–10`；`0x56BD70` 继承 `Cinelike D2 (0x0F)` 资格；收窄全部 8 处 HLG Photo 区间判定。
   - **完整 UI + 29 语言 + 原生 `CNEA2` 矢量图标**：重定位 `07_postboot1` 全部 7 张 Photo Style 表（13 处字面量）；29 种语言写入 S1M2E 官方本地化名称；在 `27_osddata` 原地替换旧版 `CNED` + 0 引用法文 `DCINÉ` 槽位写入 S5M2 原生 `fmt=11` OpenVG `CNEA2` 小图（`37×15`，`27+0x615B58`）与大图（`52×24`，`27+0x4988A8`）。
2. **MP4 Lite 4K 59.94p 50Mbps（S9 V2.1 同规格 + 取景器状态行 + 回放 DISP）**
   - `05_program`：`01F9` 候选槽与数值行（`area=5` APS-C、`fps=7` 59.94p、50 Mbps），原厂 `01F8`（3.8K 29.97p FULL）不动。
   - `06_compress_pr`：`route50_recmode` 新建 RecMode `0x391` + 私有 RCP `0x11BD`（S9 1270 数值指纹）+ `0x550108 = NOP` + 59.94 Hz 成员表追加 `01F9`。
   - `07_postboot1_r#7`：菜单磁贴/帧率/长说明 + 取景器状态行 3 B（`MP4L 4K 420/10-L 59.94p APS-C`）+ 回放 DISP 信息页 16 B（`0x391` / `0xC9122`）。
   - `27_osddata`：2831 槽 `4K / 10bit / 50M / 60p` 矢量磁贴图元。
3. **`18_eep_fix`**：策略位载荷 `+0x1801A = 0x0001`（`policy=1`），同步更新目录 `h1`。

---

## 二、零字节冲突审计（`dec_v37_full` 原生偏移）

`mods/build.py`（经 `mods/registry.py` 的 `compose_mods`）分别在官方 V3.7 明文上独立计算全部已注册功能并逐字节断言交集为空，随后逐一执行每个功能的 `verify_static()` 回归断言：

| 分区 | CineLike A2 改动字节 | MP4 Lite 4K60 改动字节 | 冲突字节 | 备注 |
|---|---:|---:|---:|---|
| `05_program` | 28 B | 4 B | **0 B** | 引导头（存储表/U-Boot/内核/DTB）逐字节未动 |
| `06_compress_pr`（解压 `06u`） | 63,923 B | 933 B | **0 B** | HC12 重压 `0xE176AD → 0xE220F3`，往返校验通过 |
| `07_postboot1_r#7` | 1,433 B | 25 B | **0 B** | 含状态行 3 B + 回放 DISP 16 B |
| `26_osdover` | 29 语言标题 | 0 B | **0 B** | — |
| `27_osddata` | 3,885 B | 3,779 B | **0 B** | 均在有效加载区内部（`< 0xF94268`） |
| `18_eep_fix` | — | — | **0 B** | `policy=1`（`+0x1801A=0001`） |

---

## 三、一键构建

```sh
# 0) 查看功能注册表 + 静态防回归单测
python3 mods/build.py --list
python3 -m unittest mods/test_mods.py tools/test_boot_guard.py

# 1) 模拟器融合包（loader1 为原厂，仅限 QEMU 验证；--features all 默认融合全部已注册功能）
python3 mods/build.py \
  --key <32-hex 密钥，见 docs/79> \
  --features all \
  --stock firmware/S5m2_V37.bin \
  --dec-v37 work/dec_v37_full \
  --dec-s1m2e work/dec_s1m2e_full \
  --work-dir work/build/a2-lite4k60 \
  --out work/build/a2-lite4k60/pkg-a2-lite4k60.bin

# 2) 真机包（必须注入 loader1-optA 并过 --real-hardware 闸门；刷机前须用户确认）
python3 mods/build.py \
  --key <32-hex 密钥，见 docs/79> \
  --features all \
  --loader1-optA /path/to/S5M2_V380_optA_eep1.bin \
  --real-hardware \
  --out work/build/a2-lite4k60/pkg-a2-lite4k60-optA.bin
```

---

## 四、QEMU 四道验证门实测记录

- **测试包**：`work/build/a2-lite4k60/pkg-a2-lite4k60.bin`
  - 大小：179,207,168 B
  - 版本四处：`0x0380`
  - CRC32：`0xf4f7296f`（自洽）
  - SHA-256：`5b1a773368b5982f142ef7de54f287e42d4260f80e8024dca2bbdab3b0ce8969`
- **门 1（打包闸门 `tools/boot_guard.py`）**：✅ 通过（改动 6 个分区，`program` 存储表 / U-Boot `0x1a5400` / 内核 `0x1f0c00` / DTB `0x74e400` 逐字节未动）
- **门 2（官方 QEMU 安装器刷入）**：✅ SD 卡写入校验 `卡上==本地: True` + CRC `0xf4f7296f OK`；在原厂 `nandA.raw` + `policy=1` 上通过菜单 `Firmware Version → Firmware Update` 刷入，39.1 s 完成并触发 `power cycle after NAND update`
- **门 3（刷后 NAND 引导链复核 `tools/nand_boot_guard.py`）**：✅ 通过（`loader1` 四份冗余一致 / MBR LBA 256 未变 / `program` 引导头未变；6 个包内改动分区全部落盘）
- **门 4（冷启动同屏截图自证）**：✅ 使用安装器写出的未修改 NAND 冷启动，所有界面均正常：
  - 照片模式选择器（`Cinelike A2` + 右上角小框 `CNEA2`）：[photo-a2-selector.png](../evidence/a2-lite4k60/photo-a2-selector.png)
  - 照片模式主菜单（`Photo Style = CNEA2`）：[photo-a2-mainmenu.png](../evidence/a2-lite4k60/photo-a2-mainmenu.png)
  - MP4 Lite 录制质量列表（同时可见 `3.8K 30p` 与 `4K 10bit 50M 60p APS-C`）：[mp4lite-rec-quality-4k60.png](../evidence/a2-lite4k60/mp4lite-rec-quality-4k60.png)
  - 视频 `Image Format` 页（`MP4 (Lite)` + `APS-C` + `4K 10bit 50M 60p`）：[video-imageformat-4k60.png](../evidence/a2-lite4k60/video-imageformat-4k60.png)
  - **取景器同屏验收（4K60）**：同时显示 **`CNEA2`** 与 **`MP4L 4K 420/10-L 59.94p APS-C`** → [liveview-cnea2-mp4lite-4k60.png](../evidence/a2-lite4k60/liveview-cnea2-mp4lite-4k60.png)
  - **取景器切回原厂档对照（3.8K30）**：同时显示 **`CNEA2`** 与 **`MP4L 3.8K 420/10-L 29.97p FULL`**（原厂 `01F8` 未受影响）→ [liveview-cnea2-mp4lite-38k30.png](../evidence/a2-lite4k60/liveview-cnea2-mp4lite-38k30.png)
