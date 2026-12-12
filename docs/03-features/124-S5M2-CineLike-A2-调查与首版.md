# 124 · S5M2 增加 CineLike A2：调查与首版（未完成）

> 日期：2026-12-06　|　状态：**未完成 / 负结果**（UI 层补丁已做，机身仍不显示 A2；图像参数未定位）
> 参考固件：`firmware/S1m2EV15.bin`（MC8241，V1.5）

> **勘误（2026-12-06）**：本文第 2.2 节的模拟器验证**测法有误**——当时的启动方式没有把打过补丁的
> `rfs1`/`rfs2` 交给模拟器（它用 `artifacts/ram/rfs*.image` 的裸二进制），所以 XML/`psm` 的改动
> 根本没被加载，"A2 不出现"不能作为 app 层无效的证据。
> 修正后的复测（`--rootfs1/--rootfs2` 显式传入补丁镜像）**仍然**不出现 A2，
> 因此"门在 RTOS 画质层"这一方向判断成立，但依据要换成 [docs/126](126-S5M2-A2移植-测法与载荷格式.md)。
> 另：本文结论"列表来自 `postboot5` 的 `resource→style` 表"也**未证实**，实测改该表不改变列表。

> 目标固件：`firmware/S5m2_V37.bin`（MC8223，V3.7）
> 关联：[docs/121](121-新增录制规格入口-五层表与包层.md)（五层表方法论）、[docs/103](../01-specs/103-可刷入固件包制作与验证规范.md)（打包/验证规范）、[docs/117](../04-firmware-crypto/117-S1M2E固件反编译.md)（S1M2E 对照）

---

## 0. 一句话

S1M2E 里 A2 的**内部 ID 是 `0x1D`**，但 S5M2 的机身 Photo Style 选择列表**不是**由菜单 XML、`psm` 的 photostyle 表、`postboot5` 的 enable 模板/值表驱动的；
把这四层都补上后，机身仍只显示 D2 → V2，**A2 不出现**。
真正决定列表的 RTOS 侧表、以及 A2 的图像参数表，**尚未定位**。

> 本文记录的是阶段性结论与已排除的路径，避免后续重复走弯路。
> 当前包**不要上真机**：UI 未生效、图像参数未知。

---

## 1. 已确认的事实

### 1.1 A2 的内部 ID = `0x1D`（证据等级 A）

S1M2E `psm` 的 photostyle 名称→ID 表（文件偏移 `0x7D580`，16 B/项 `{char *name; u64 id}`）：

| 名称 | ID |
|---|---:|
| `standard` | `0x01` |
| `cinelike_d2` | `0x2A` |
| `cinelike_v2` | `0x0E` |
| `leica_bw` | `0x29` |
| `arri_logc3` | `0x31` |
| **`cinelike_a2`** | **`0x1D`** |
| `custom1…10` | `0x14…0x34` |

S5M2 的同表（文件偏移 `0x77700`）只有 30 项，**没有 `cinelike_a2`**；`0x1D` 在 S5M2 的这张表里是空号。

### 1.2 S1M2E 有、S5M2 没有的三处数据

| 层 | S1M2E V1.5 | S5M2 V3.7 |
|---|---|---|
| `psm` photostyle 表 | 34 项，含 `arri_logc3` / `cinelike_a2` / `hlg_standard` / `hlg_bw` | 30 项，无 A2 |
| `postboot5_r#11` enable 模板 | 含 `menu_item_id_ph_sty_cinelike_a2` | 无 |
| `postboot3_r` 字符串池 | 含 `CINELIKE_A2`（在 D2 之后） | 只有 V/V2/D/D2 |
| `09_postboot3_r` 的 `CINELIKE_*` 池 | 5 个（V/V2/D/D2/A2） | 4 个 |

### 1.3 不是 LUT 分区

S5M2 与 S1M2E 的 LUT 分区逐字节关系：

| 文件 | 大小 | 内容 |
|---|---:|---|
| S5M2 `41_lut_data.bin` | 2,228,224 | **全 0** |
| S5M2 `42_lut2_data.bin` | 8,781,824 | **全 0** |
| S1M2E `39_lut_data.bin` | 8,781,824 | **全 0**，与 S5M2 `42_lut2_data` **SHA-256 相同** |

⇒ A2 不在 LUT 数据里；不可能靠替换 LUT 分区加出来。

### 1.4 DSP 固件有差异，但不能直接搬

| 分区 | S5M2 | S1M2E | 差异 |
|---|---:|---:|---:|
| `hm_c_ddr` | 3,145,728 | 3,145,728 | **完全相同** |
| `hm_d_ddr` | 1,048,576 | 1,048,576 | **完全相同** |
| `hr_c_prog` | 65,536 | 65,536 | 53,348 B 不同 |
| `hr_d_prog` | 524,288 | 524,288 | 510 B 不同 |

`hr_c_prog` 几乎是另一套构建；`hr_d_prog` 的 510 B 差异看起来像地址/偏移变化，不像单纯新增一条 gamma 曲线。
**没有证据支持“把 S1M2E 的 DSP 固件搬过来就能得到 A2”**；直接搬有成像/校准风险。

### 1.5 S5M2 的 `postboot3` 字符串池

S5M2 `09_postboot3_r.bin` 在文件 `0x5BAED0` 起是 16 B/项的固定字符串池：

```
CINELIKE_V, CINELIKE_V2, CINELIKE_D, CINELIKE_D2, STILL, STANDARD, VIVID, …
```

S1M2E 在 `0x5E11E0` 起同结构，但 D2 与 STILL 之间多了：

```
CINELIKE_A2
```

S5M2 的这张池**只被字符串哈希/查找表引用**（例如 `0x5E7B80` 之类的指针指向池首），
不是“名称→参数”的结构数组；把 `CINELIKE_A2` 插进去不足以带来参数。

---

## 2. 首版做了什么（UI 层补丁）

产物在 `work/photostyle/`，可复现脚本：

| 步骤 | 脚本/命令 | 结果 |
|---|---|---|
| 1. 菜单 XML 加 A2 项/标题 | `work/photostyle/patch_xml_a2.py` | 主列表 2 处、customs 1 处、14 个语言标题；`cinelike_a2` 共 17 处 |
| 2. rfs1 重打包 | `mksquashfs work/photostyle/s5m2_rfs1_a2 … -comp lzo -b 131072` | 3,502,080 B < `0x361000` |
| 3. psm 加 `cinelike_a2 → 0x1D` | `work/photostyle/patch_psm_a2.py` | 新表 31 项；数据段 `p_filesz 0x5AA0 → 0x5CB0` |
| 4. rfs2 重打包 | `mksquashfs work/photostyle/s5m2_rfs2_a2 …` | 19,025,920 B < `0x2060000` |
| 5. 重建 `program` | `work/photostyle/rebuild_program_fast.py`（C 版 5 轮 AES） | 往返一致；明文 SHA-256 `4fc2700e…` |
| 6. postboot5 enable 模板 | `work/photostyle/patch_postboot5_a2.py` | 把 legacy `cinelike_d` 模板换成 A2；后续又试了 exact id、主块 `custom_lut10` 槽位 |
| 7. 打包 | `tools/build_package.py … --version 0x0380 --eep-fix-policy 1` | CRC/版本/eep_fix 自检通过 |

### 2.1 产物

| 文件 | 用途 | 备注 |
|---|---|---|
| `work/photostyle/pkg-a2d.bin` | 模拟器测试（最新一版） | 含 XML/psm/模板补丁；**不含 optA 桩** |
| `work/photostyle/pkg-a2-optA.bin` | 早期 optA 版本 | 基于旧版补丁；**未验证**，不要上真机 |
| `work/photostyle/nand-a2d-menu.raw` | 已注入 A2d 包的 NAND | 用于 QEMU 冷启动 |

### 2.2 模拟器验证结果

| 项 | 结果 |
|---|---|
| 冷启动 | **正常**（能完成首次设置、进菜单、打开 Photo Style 选择器） |
| Photo Style 选择器 | **能打开**，D2 在第 13 项、V2 在第 14 项（从 Standard 起算） |
| **A2** | **不出现**；12 次右 = `CineLike D2`，13 次右 = `CineLike V2` |
| 崩溃/黑屏 | 无 |

截图证据：

- `work/photostyle/final-nav2-05-down.png`：视频模式下 Photo Style 行被选中
- `work/photostyle/final-nav2-06-ret.png`：选择器打开，当前 `Standard`
- `work/photostyle/final-a2f-03-after-12-right.png`：`CineLike D2`
- `work/photostyle/final-a2f-03-after-13-right.png`：`CineLike V2`（**A2 应在这两者之间，但没有**）

---

## 3. 负结果说明什么

### 3.1 选择列表不是菜单 XML

XML 里 A2 项已经插在 D2 与 V2 之间，但选择器仍然是 D2 → V2。
⇒ 机身选择器的**顺序和成员**来自另一张表，XML 只负责标题/图标等显示资源，或只被远程接口使用。

### 3.2 不是 psm 的 photostyle 表

psm 表已经加到 31 项（`cinelike_a2 → 0x1D`），但选择器不变。
⇒ 这张表服务于 `setsetting`/JSON 远程链路，不是机身 UI 的列表源。

### 3.3 不是 postboot5 的普通值表/模板

我们试了三种 postboot5 改法：

1. 把 legacy `cinelike_d` 模板行换成短 id `menu_item_id_ph_sty_a2`；
2. 把 customs 块里的 `customs_cinelike_d2` 换成 exact id `menu_item_id_ph_sty_cinelike_a2`；
3. 把主块里的 `custom_lut10` 换成 exact id，并把 XML 项 id 也改成 exact。

三次都**没有**让 A2 出现在选择器里。
⇒ 要么 enable 模板的 id 不匹配（RTOS 侧还有一张 id 表），要么列表本身由 RTOS 的**数值表**生成，模板只控制 `enable`。

### 3.4 图像参数尚未定位

即使列表加出来，A2 的 gamma/色彩参数也还没找到。已排除：

- LUT 分区（全 0/两机型相同）；
- 菜单 XML / psm 表（只是名字/ID）；
- postboot3 字符串池（只是字符串）。

仍可能的位置：

- RTOS/postboot1 里的**数值型 style 表**（按 `0x1D` 索引）；
- S1M2E 的 `postboot1`/`postboot3` 中与 S5M2 不同的参数块；
- `hr_c_prog`/`hr_d_prog`（DSP 图像管线）——风险高。

---

## 4. 下一步（建议顺序）

1. **先找列表源**：在 RTOS 侧找“30 项、顺序与选择器一致”的表。
   选择器顺序（实测）：Standard, Vivid, Natural, L.ClassicNeo, Flat, Landscape, Portrait,
   Monochrome, L.Monochrome, L.Monochrome D, L.Monochrome S, Leica Monochrome,
   **CineLike D2, CineLike V2**, Like709, V-Log, REAL TIME LUT, HLG, HLG Full, MY PHOTO STYLE 1–10。
   在 S5M2 的 `program`/postboot1 里搜这张顺序对应的**数值数组**（不是字符串），
   再和 S1M2E 同表对齐，确认 A2 应该插在 D2 与 V2 之间还是别处。
2. **再找 enable id 表**：在 RTOS/postboot1 里搜 `menu_item_id_ph_sty_cinelike_d2` 对应的
   数值/字符串匹配逻辑，确认新 id 为什么没被接受。
3. **最后找参数表**：用 S1M2E/S5M2 的 `postboot1` 运行时镜像做差分，
   重点看 D2/V2 附近新增的 0x1D 项；不要先动 DSP。
4. 真机前必须按 [docs/103](../01-specs/103-可刷入固件包制作与验证规范.md) 重新打 optA 包，
   并在模拟器走一次**安装器升级路径**（不是 `nand_inject`）+ NAND 回读 + 冷启动。

---

## 5. 复现命令（当前版本）

```sh
# 1) XML + rfs1
python3 work/photostyle/patch_xml_a2.py
mksquashfs work/photostyle/s5m2_rfs1_a2 work/photostyle/s5m2_rfs1_a2.img \
  -comp lzo -b 131072 -noappend -no-progress -all-root

# 2) psm + rfs2
python3 work/photostyle/patch_psm_a2.py
cp work/photostyle/psm_a2 work/photostyle/s5m2_rfs2/usr/pvc/bin/psm
mksquashfs work/photostyle/s5m2_rfs2 work/photostyle/s5m2_rfs2_a2.img \
  -comp lzo -b 131072 -noappend -no-progress -all-root

# 3) program（C 版 5 轮 AES，秒级）
python3 work/photostyle/rebuild_program_fast.py

# 4) postboot5（按当前版本）
python3 work/photostyle/patch_postboot5_a2.py

# 5) 包
python3 tools/build_package.py --stock firmware/S5m2_V37.bin \
  --out work/photostyle/pkg-a2d.bin --version 0x0380 \
  --replace program=work/photostyle/program_a2.enc \
  --replace postboot5_r#11=work/photostyle/postboot5_a2d.enc \
  --eep-fix-policy 1 --key <docs/79 的密钥>
```

> 注意：`work/photostyle/` 下的中间文件名会随每轮实验变化；
> 以本文第 2 节的“产物”表为准。

---

## 6. 结论

- **A2 的 ID `0x1D` 已确认**，这是后续所有工作的锚点。
- **UI 列表不在 XML/psm/postboot5 值表**这三层；补丁能让固件正常启动，但不能让 A2 出现。
- **图像参数表未定位**，当前不能声称“已经加上 A2 格调”。
- 已经排除了 LUT 分区和“直接搬 DSP”这两条捷径。
- 下一步应集中找 **RTOS 侧的数值型 style 列表 + 参数表**，而不是继续在 XML/psm 上堆补丁。
