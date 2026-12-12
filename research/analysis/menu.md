# 菜单定义 XML 全解析：UI 操作 → 命令，以及 S5M2 / S5M2X 的精确差异

> 建立日期：2026-11-29　|　分析对象：`artifacts/menuxml_S5M2.xml`（455,470 B）、`artifacts/menuxml_old.xml`（394,696 B）
> 方法：**纯离线**。Python stdlib `ElementTree` 解析 + 与 `artifacts/ram/psm.bin`(692,064 B) 的静态数据交叉比对。
> 未连接、未操作相机。本文件所有数字都可用 `work/menu/*.py` 复现（脚本清单见 §10）。
> 等级标注：**【已验证】**＝本文件内可直接复现的数据事实；**【强推断】**＝有代码/字符串证据但未上机；**【推测】**＝解释性假设。

---

## 0. 结论摘要

1. **两份 XML 的关系是「严格超集」，不是「两个版本」**：X 版 = S5M2 版 + 354 行（177 个 `<item>` + 177 个 `<title>`），**删除 0 行、修改 0 行**。规范化排序后 `diff` 只有 `+`。【已验证】
2. **差异全部集中在 91 个新 id 上**：86 个 `videoquality`（42 条 ProRes + 44 条 MOV All-Intra 400/600/800 Mbps）+ 4 个 `videoquality_filter` 取值 + 1 个 `videoformat`（`prores`）。【已验证】
3. ⇒ **「X 只是换层皮」这个说法在菜单层不成立**：S5M2 的菜单只暴露了 psm 已知 179 个格式码中的 **93 个**，X 版暴露 **全部 179 个**（+12 个 HDMI RAW 名字）。差的 86 个正好是 §3.3 那张表。【已验证】
4. **`cmd_type` 是 53 种，不是 42 种**（docs/46 把 `func_type` 的 42 记成了 `cmd_type`）；`cmd_mode` 仍然 100% 是 `setsetting`。【已验证】
5. 命令有**三种形态**：`cmd_value`（定值）、`cmd_value="__value__"`（值由界面填，可带 `min/max/step`）、`func_type`（本地功能，**不发命令**）。87 个 `func_type` 项完全没有 `cmd_type`。【已验证】
6. **`framerate` 不是一种 `cmd_type`**——全部 191 个录像格式的帧率都烘进了 `cmd_value` 名字里。`pictsize` 也不是录像分辨率，是**照片**尺寸（24M…1.5M）。【已验证】
7. **XML 里不存在任何「某分辨率只在某帧率下可用」的声明**：整个 XML 的语法只有 16 种标签、13 种属性，没有任何 `condition/if/enable/disable/valid` 之类的条件元素或属性。`videoquality_filter` 是**显示筛选器菜单**（4 轴 × 取值），不是白名单。【已验证】
8. 真正把「哪些项可点」算出来的是 **psm 在打包 allmenu 时逐项注入的 `enable="…"` 属性**——psm.bin 里有 5 个 `<item id="menu_item_id_%s" enable="%s" …>` 模板字符串。**静态 XML 里没有 `enable`，它是运行期生成的**。【强推断】（字符串已验证，触发逻辑未反汇编）
9. 隐藏菜单：扩大关键词表后**仍然 0 项**。`rom/version/key/area/force/enable` 的命中全是 `Monochrome`、`low_key`、`fullarea`、`forcedflashon`、`proxy_enable` 之类假阳性。**两份 XML 里没有任何 service/debug/factory/update/校准入口**。【已验证】
10. **XML 层不需要任何新 dump**：两份文件已完整持有并解压，本报告是纯离线可复核的。要往下走，缺的是 **S5M2X 的 `psm`**（外部固件包）和 **IPCU 事件抓包**，不是新的 flash 读取。见 §9。【已验证】

---

## 1. 文件与结构总览

### 1.1 来源

| 文件 | rfs1 路径 | 大小 | 根元素 |
|---|---|---|---|
| `artifacts/menuxml_S5M2.xml` | `/etc/menuxml/MC8223X_allmenu.xml`（inode #286） | 455,470 B | `<menuset model="S5M2X" version="2.0" date="20240930">`（第 6 行）|
| `artifacts/menuxml_old.xml` | `/etc/menuxml/MC8223_allmenu.xml` | 394,696 B | `<menuset model="S5M2" version="2.0" date="20240930">`（第 6 行）|

两份文件都在 rfs1（`slram0 @ 0x4_012A_0000`，docs/46/47）里；rfs1 的 `/etc/menuxml/` **只有这两份**，而 psm 里硬编码了 20 条 `/etc/menuxml/*_allmenu.xml` 路径（MC471/MC501/MC502/MC513/MC571/MC792/MC801/MC8223/MC8223X/MC8224/MC891/MC892/MC893/MC5229/MC7231/DC1231/DC1232/CONVENTIONAL/SEMIPRO/WEARABLE）⇒ 型号码只可能是 0x157 或 0x160（与 docs/53 一致）。

> 注意两份文件的 `date` **完全相同**（20240930），`version` 也相同（2.0）。所以「谁新谁旧」不能按时间判断，只能按内容——内容是 X ⊋ 非 X。

### 1.2 元素与属性词表（这就是 XML 的全部语法）

元素 16 种：

```
camrply > result, menuset, home_menu, play_menu, record_top, record_qmenu,
           record_menu, record_tab, record_tab2, menu, group, item,
           titlelist > language > title
```

属性 13 种（X 版全量统计）：

| 属性 | 出现次数 | 说明 |
|---|---:|---|
| `id` | 4912 | = 1140 个 item + 3772 个 title |
| `title_id` | 1140 | 指向 `<titlelist>` 里的文字 |
| `cmd_mode` | 1053 | **全部等于 `setsetting`**，无第二个取值 |
| `cmd_type` | 1053 | 53 种（§2）|
| `cmd_value` | 1052 | 1053 − 1：`sh_burst_prerec` 父项没有值 |
| `cmd_value2` | 203 | 第二参数（117 个真值 + 86 个 `__value__`）|
| `func_type` | 111 | 本地功能，42 种；其中 87 项**没有** cmd_type |
| `img` / `img_type` | 288 / 288 | `img_type` 只有 `svg` 一个值；**全部在 `record_qmenu` 里** |
| `min_val`/`max_val`/`step_val` | 9 / 9 / 9 | 数值输入控件（见 §1.4）|
| `model`/`version`/`date` | 2 / 2 / 2 | 只在 menuset 与 titlelist 上 |
| `code` | 11 | 只用在一处：`<language code="en" default="yes">` |

**结论：没有 `enable` / `visible` / `condition` / `parent` / `depends` 之类的属性。XML 是纯静态目录，没有任何声明式约束。**

### 1.3 五个菜单区

| 区 | X item 数 | OLD item 数 | 含义（由内容推断）|
|---|---:|---:|---|
| `home_menu` | 0 | 0 | **空**（只有一个空 `<menu>`）|
| `play_menu` | 0 | 0 | **空** |
| `record_top` | 223 | 223 | 拍摄画面上的常驻/浮层控件（光圈、快门、曝光补偿、ISO、白平衡、快门角度 22 档…）|
| `record_qmenu` | 296 | 210 | Quick Menu（**唯一带 SVG 图标的区**）|
| `record_menu` | 610 | 519 | 主菜单（含全部 191 个格式、全部 setIs 设置项）|
| `record_tab` / `record_tab2` | 6 / 5 | 6 / 5 | 拍摄界面侧边 tab（变焦/触摸快门/峰值，AF 框/叠加）|

`group` 元素 71 个，本身**没有任何属性**——层级本身就是唯一的语义。

### 1.4 命令的三种形态（UI 操作 → 命令这一层的关键）

| 形态 | 数量 | 语义 | 例子（行号）|
|---|---:|---|---|
| A. `cmd_value` 是具体值 | 1052 − 32 = 1020 | 点击即把该字符串/数字发给 psm | `cmd_value="mp4lite_30p_50mbps_3_8k_10bit"`（L2008）|
| B. `cmd_value="__value__"` | 32（另 86 个在 `cmd_value2`）| **值由界面在点击时填**：滑杆/数值输入；9 个还带 `min_val/max_val/step_val` | `color_temp1` + `min=2500 max=10000 step=100`（L488，`record_top`）|
| C. 只有 `func_type` | 87 | **本地功能，不发 setsetting**（开菜单、开对话框、直接驱动硬件）| `func_type="sp_embeded_zoom"`、`func_type="select"`（子菜单容器）|

> `__value__` 的确切含义由上下文确定：`menu_item_id_ph_sty_customs_standard` 是
> `cmd_value="__value__" cmd_value2="standard"`——「把**当前选中的自定义槽位**设成 standard 底子」；
> 而 `menu_item_id_ph_sty_custom1` 是 `cmd_value="custom1" cmd_value2="__value__"`——「把 custom1 的
> **底子**设成界面当前值」。所以 `__value__` = **父项的当前值 / 界面输入值**。【强推断】

形态 C 里 `func_type` 共 **42 种**，按性质分三组：

- **子菜单容器**：`select`(52)、`submenu`(12)、`on_off`(8)；
- **相机内嵌控件**（`sp_embeded_*`，39 种各 1 项）：`sp_embeded_f_and_ss`、`sp_embeded_zoom`、`sp_embeded_lc_start`、`sp_embeded_self_shot`、`sp_embeded_tch_shtr`、`sp_embeded_ph_sty_saturation/contrast/highlight/shadow/sharpness/noise_reduction`（这 6 个还带 `img`：`film_saturation` 等）…；
- 24 个 item 同时有 `func_type` 和 `cmd_type`：它们既是子菜单又能直接发命令（如 `recmode_creative_movie`：点它发 `recmode=creative_movie`，展开又能选 `recmode/_value2=program_ae…`）。

### 1.5 对 docs/46 的两处修正

| docs/46 的说法 | 实际 | 影响 |
|---|---|---|
| 「42 种 `cmd_type`」 | **53 种 `cmd_type`**；42 是 `func_type` 的种数 | 统计口径 |
| 「`videoquality` 382 项 / 191 个格式」 | 382 是 **item 数**（191 格式 × 2 处：qmenu + menu）| 格式数是 191 |
| 「`videoquality_filter` 是界面筛选器」 | 正确，但它**不是**门控；真正的门控是 psm 注入的 `enable`（§5.5）| 见 §5 |
| 「没有隐藏菜单」 | 正确，且本报告把关键词表扩到 60+ 个后仍为 0（§7）| 已加固 |
| 「同一份固件装着两个型号菜单 ⇒ X 只是换层皮」 | 「同一份固件」对；「换层皮」**不对**，X 版多 86 个录像格式（§3）| 结论需改 |

---

## 2. 完整 `cmd_type` 清单（53 种）

| # | cmd_type | X | OLD | 含义（由取值反推） |
|---|---|---:|---:|---|
| 1 | `videoquality` | 382 | 210 | 录像格式（容器_帧率_码率_分辨率_位深），值即 psm 格式名 |
| 2 | `photostyle` | 96 | 96 | 照片风格；cmd_value=风格名，cmd_value2=__value__（自定义槽位） |
| 3 | `drivemode` | 64 | 64 | 驱动模式；cmd_value=burst_1/burst_2/selftimer/hrs/…，cmd_value2=速度档 |
| 4 | `sensitivity_db` | 55 | 55 | 增益 dB（与 iso 同一物理量的另一种单位） |
| 5 | `iso` | 50 | 50 | 感光度（含 auto / 扩展档） |
| 6 | `pictsize` | 46 | 46 | **照片**尺寸（L 24M…XS 1.5M），与录像分辨率无关 |
| 7 | `shtrspeed_angle` | 44 | 44 | 快门角度 11°..358°（视频用） |
| 8 | `whitebalance` | 32 | 32 | 白平衡；color_temp1..4 带 min/max/step 数值输入（2500–10000，步 100） |
| 9 | `exposure` | 31 | 31 | 曝光补偿 -5..+5 EV，步 1/3 |
| 10 | `videoquality_filter` | 29 | 25 | 录像格式列表的**显示筛选器**，2 段：cmd_value=轴，cmd_value2=轴内取值 |
| 11 | `recmode` | 28 | 28 | 曝光模式 program_ae/aperture_ae/shutter_ae/manual_exposure/creative_movie/slow_quick/c1..c3/ia |
| 12 | `bracket_exposure_step` | 18 | 18 | 包围张数×步长 3shot_1/3ev … |
| 13 | `aspectratio` | 12 | 12 | 照片画幅 4:3/3:2/16:9/1:1/65:24/2:1 |
| 14 | `af_auto_parts` | 12 | 12 | 被摄体检测部位（人/动物/车/摩托/火车/飞机 × body/pinpoint/eye…） |
| 15 | `slow_quick` | 11 | 11 | 慢动作/快动作倍率 1..180 |
| 16 | `hrs_wait_time` | 10 | 10 | 高分辨率模式等待 off/1..30 |
| 17 | `bracket_focus_step` | 10 | 10 | 对焦包围步长 1..10 |
| 18 | `filter_setting` | 9 | 9 | 创意滤镜 noeffect/pop/retro/…9 种 |
| 19 | `selftimer_customset` | 9 | 9 | 自定义自拍 2..10 |
| 20 | `bracket` | 8 | 8 | 包围类型 off/exposure/wb/wb_k/focal/focus/aspect |
| 21 | `lightmetering` | 8 | 8 | 测光 multi/center/spot/highlight |
| 22 | `hrs_pictsize` | 8 | 8 | 高分辨率模式尺寸 ll/xl |
| 23 | `afmode` | 8 | 8 | AF 模式 1area/fullarea/aftracking/pinpoint/oval/1area_asst/v_h |
| 24 | `af_auto_target` | 6 | 6 | 被摄体检测目标 portrait/animal/car/bike/train/plane |
| 25 | `flash` | 6 | 6 | 闪光 forcedflashon/off/iauto/slowsync/redeye… |
| 26 | `quality` | 5 | 5 | 照片压缩 raw/raw_fine/fine/standard/raw_standard |
| 27 | `lc_shut_delay` | 5 | 5 | 快门延迟 off/1/2/4/8 |
| 28 | `hrs_quality` | 4 | 4 | 高分辨率模式像质 auto/fine/raw/raw_fine |
| 29 | `sh_burst_prerec` | 4 | 4 | SH 连拍预录 1.5/1.0/0.5 秒 |
| 30 | `videoformat` | 4 | 3 | 容器选择 mp4lite/mp4/mov/prores |
| 31 | `focusmode` | 3 | 3 | afs/afc/mf |
| 32 | `bracket_focal_shoot_num` | 3 | 3 | 焦距包围张数 3/5/all |
| 33 | `interval_start_time` | 3 | 3 | 间隔拍摄开始时间 -1/-2/数值 |
| 34 | `overlay` | 3 | 3 | 实时取景叠加 off/low/high |
| 35 | `hrs_handheld` | 2 | 2 | 手持高分辨率模式 on/off |
| 36 | `hrs_is_mode` | 2 | 2 | 高分辨率模式防抖 mode1/mode2 |
| 37 | `bracket_exposure_sequence` | 2 | 2 | 包围顺序 asc/center |
| 38 | `bracket_exposure_shoot_type` | 2 | 2 | 包围拍摄方式 burst/single |
| 39 | `bracket_focus_sequence` | 2 | 2 | 对焦包围顺序 asc/center |
| 40 | `liveviewsize` | 2 | 2 | 取景画质 standard/low |
| 41 | `touch_type` | 2 | 2 | 触摸快门/AE（值由界面填） |
| 42 | `peaking` | 2 | 2 | 峰值 on/off |
| 43 | `hrs_simul_rec` | 1 | 1 | 高分辨率模式同时记录（on_off，值由界面填） |
| 44 | `af_auto` | 1 | 1 | 被摄体检测开关（on_off） |
| 45 | `bracket_focus_shoot_num` | 1 | 1 | 对焦包围张数（数值输入 1..999） |
| 46 | `interval_set_interval` | 1 | 1 | 间隔拍摄：间隔开关（on_off） |
| 47 | `interval_shoot_num` | 1 | 1 | 间隔拍摄：张数（数值输入） |
| 48 | `interval_shoot_interval` | 1 | 1 | 间隔拍摄：间隔秒数（数值输入） |
| 49 | `interval_expo_leveling` | 1 | 1 | 间隔拍摄：曝光平滑（on_off） |
| 50 | `interval_create_folder` | 1 | 1 | 间隔拍摄：建文件夹（on_off） |
| 51 | `interval_reset_file_num` | 1 | 1 | 间隔拍摄：文件号复位（on_off） |
| 52 | `selftimer_disp` | 1 | 1 | 自拍显示（on_off） |
| 53 | `mov_selftimer` | 1 | 1 | 录像自拍（on_off） |

### 2.1 分档看这 53 种

- **顶层大项**：`videoquality`(382/210)、`photostyle`(96/96)、`drivemode`(64/64)、`sensitivity_db`(55/55)、`iso`(50/50)、`pictsize`(46/46)、`shtrspeed_angle`(44/44)、`whitebalance`(32/32)、`exposure`(31/31)——这 9 种占 800/1053 项。
- **两版唯一有数量差的三项**：`videoquality` 382↔210、`videoquality_filter` 29↔25、`videoformat` 4↔3。**其余 50 种完全一致**。
- **只有 1 项的**：`hrs_simul_rec`、`af_auto`、`bracket_focus_shoot_num`、`interval_*`(8 种各 1)、`selftimer_disp`、`mov_selftimer`——都是「`__value__` + on_off 开关」的形态。

### 2.2 `videoquality`：值就是 psm 的格式名

```xml
<!-- L2008（record_menu/…/v_quality 下，无 img）-->
<item id="menu_item_id_v_quality_mp4lite_30p_50mbps_3_8k_10bit"
      title_id="title_v_quality_mp4lite_30p_50mbps_3_8k_10bit"
      cmd_mode="setsetting" cmd_type="videoquality"
      cmd_value="mp4lite_30p_50mbps_3_8k_10bit" >
```
```xml
<!-- L756（record_qmenu/…/v_quality 下，同一个 cmd_value，多一个 img）-->
<item id="menu_item_id_v_quality_mp4lite_30p_50mbps_3_8k_10bit"
      title_id="title_v_quality_mp4lite_30p_50mbps_3_8k_10bit_q"   ← 注意 _q
      img="mnu_mp4l_3_8k_50m_30p_10bit" img_type="svg"
      cmd_mode="setsetting" cmd_type="videoquality"
      cmd_value="mp4lite_30p_50mbps_3_8k_10bit" >
```

⇒ **每个格式在 XML 里出现两次**，一次 qmenu（带图标 + 短标题 `_q`），一次主菜单（无图标 + 长标题）。所以：
- `382 = 191 × 2`（X）、`210 = 105 × 2`（S5M2）。
- 快捷菜单短标题：`3840x2160,29.97p,422/10-L`；主菜单长标题：`MOV 3840x2160,29.97p,422/10-L 200Mbps`。

### 2.3 `framerate` 不存在

53 种 `cmd_type` 里没有 `framerate`。帧率只出现在两个地方：
① 191 个 `cmd_value` 名字里（`_30p_`、`_c24p_`）；② `videoquality_filter` 的**筛选轴**取值里。
⇒ 「先选帧率再选分辨率」在 XML 层**没有对应命令**，只能一次选完（一个 `videoquality` 值 = 容器+帧率+码率+分辨率+位深+压缩）。

### 2.4 `pictsize` 是照片尺寸，不是录像分辨率

46 项 / 23 个唯一值，全部是照片档位：`L 24M / L 21.5M / L 20M / L 18M / L 16M / L 13M / L 10.5M / L 9.5M / L 9M / L 7M / M 12M / M 10M / M 8M / M 5.5M / M 5M / M 4.5M / M 3.5M / S 6M / S 4M / S 3M / S 2.5M / S 2M / XS 1.5M`
（每档在 qmenu+menu 各一次；不随画幅变化，画幅另有 `aspectratio` 6 值）。

---

## 3. S5M2 vs S5M2X 的精确差异（重点）

### 3.1 方法：规范化排序后 diff

把每个 item 摊平成一行（路径 + 12 个属性），每个 title 摊平成一行（语言 + id + 文字），排序后 `diff`：

```bash
python3 work/menu/norm.py            # → work/menu/norm_X.txt (4304 行) / norm_OLD.txt (3950 行)
diff -u work/menu/norm_OLD.txt work/menu/norm_X.txt
```

结果（`work/menu/norm.diff`，674 行）：

```
354 行以 '+' 开头（其中 177 行 ITEM、177 行 TITLE）
  0 行以 '-' 开头（除 '---' 文件头）
⇒ X = OLD ∪ {177 item, 177 title}，且交集部分逐字节相同
```

同时用结构化的方式复核（`work/menu/diff1.py`）：

| 指标 | 值 |
|---|---|
| X item 数 / OLD item 数 | 1140 / 963（+177）|
| X 唯一 id / OLD 唯一 id / 交集 | 851 / 760 / 760 |
| **只在 X 的 id** | **91** |
| **只在 OLD 的 id** | **0** |
| 交集 id 的属性差异（含 img、title_id、cmd_value、路径）| **0 处** |
| 11 种语言下同名 title 的文字差异 | **0 处** |

### 3.2 91 个新 id 的构成

| cmd_type | 唯一 id | item 数 | 出现位置 |
|---|---:|---:|---|
| `videoquality` | **86** | 172 | 每个格式 **qmenu + menu 各一次**（qmenu 那 86 个还各带一个 `img`）|
| `videoquality_filter` | 4 | 4 | 只在 `record_menu` |
| `videoformat` | 1 | 1 | 只在 `record_menu` |
| 合计 | 91 | **177** | |

分区对账：`record_qmenu` +86（全是 `videoquality`）、`record_menu` +91（86 vq + 4 filter + 1 videoformat）、`record_top`/`record_tab`/`record_tab2` **0 变化**。

> 一个旁证：X 唯一 `img` 数比 OLD 多 86 个（288 vs 202 个带 img 的 item），说明新格式确实各配了一张 SVG。

### 3.3 只在 X 版出现的 86 个录像格式

构成：**42 个 ProRes + 44 个 MOV All-Intra**（没有 MP4、没有 AVCHD、没有任何一项是改名的）。

| # | cmd_value（X 新增） | 分辨率/帧率（en 标题） | 179 表 code | NetType:index |
|---|---|---|---|---|
| 1 | `mov_100p_400mbps_422_10bit` | 1920x1080,100.00p | 0x216 | 161:210 |
| 2 | `mov_120p_400mbps_422_10bit` | 1920x1080,119.88p | 0x1f9 | 161:199 |
| 3 | `mov_24p_200mbps_10bit` | 1920x1080,23.98p | 0xf9 | 161:64 |
| 4 | `mov_24p_400mbps_4k_10bit` | 3840x2160,23.98p | 0xe7 | 161:66 |
| 5 | `mov_24p_400mbps_a4k_10bit` | 3328x2496,23.98p | 0xf1 | 161:67 |
| 6 | `mov_24p_400mbps_c4k_10bit` | 4096x2160,23.98p | 0xe0 | 161:93 |
| 7 | `mov_25p_200mbps_10bit` | 1920x1080,25.00p | 0x296 | 161:55 |
| 8 | `mov_25p_400mbps_4k_10bit` | 3840x2160,25.00p | 0x294 | 161:57 |
| 9 | `mov_25p_400mbps_a4k_10bit` | 3328x2496,25.00p | 0x32e | 161:58 |
| 10 | `mov_25p_400mbps_c4k_10bit` | 4096x2160,25.00p | 0x293 | 161:97 |
| 11 | `mov_30p_200mbps_10bit` | 1920x1080,29.97p | 0xf7 | 161:44 |
| 12 | `mov_30p_400mbps_4k_10bit` | 3840x2160,29.97p | 0xe5 | 161:46 |
| 13 | `mov_30p_400mbps_a4k_10bit` | 3328x2496,29.97p | 0xee | 161:47 |
| 14 | `mov_30p_400mbps_c4k_10bit` | 4096x2160,29.97p | 0x17a | 161:96 |
| 15 | `mov_48p_200mbps_422_10bit` | 1920x1080,47.95p | 0x200 | 161:201 |
| 16 | `mov_48p_600mbps_4k_422_10bit` | 3840x2160,47.95p | 0x1f2 | 161:179 |
| 17 | `mov_48p_600mbps_a4k_422_10bit` | 3328x2496,47.95p | 0x2fd | 161:249 |
| 18 | `mov_48p_600mbps_c4k_422_10bit` | 4096x2160,47.95p | 0x1e8 | 161:157 |
| 19 | `mov_48p_800mbps_4k_422_10bit` | 3840x2160,47.95p | 0x1f1 | 161:177 |
| 20 | `mov_48p_800mbps_a4k_422_10bit` | 3328x2496,47.95p | 0x2fc | 161:248 |
| 21 | `mov_48p_800mbps_c4k_422_10bit` | 4096x2160,47.95p | 0x1e7 | 161:155 |
| 22 | `mov_50p_200mbps_10bit` | 1920x1080,50.00p | 0x295 | 161:51 |
| 23 | `mov_50p_600mbps_4k_422_10bit` | 3840x2160,50.00p | 0x210 | 161:185 |
| 24 | `mov_50p_600mbps_a4k_422_10bit` | 3328x2496,50.00p | 0x2f9 | 161:251 |
| 25 | `mov_50p_600mbps_c4k_422_10bit` | 4096x2160,50.00p | 0x20a | 161:164 |
| 26 | `mov_50p_800mbps_4k_422_10bit` | 3840x2160,50.00p | 0x20f | 161:184 |
| 27 | `mov_50p_800mbps_a4k_422_10bit` | 3328x2496,50.00p | 0x2f8 | 161:250 |
| 28 | `mov_50p_800mbps_c4k_422_10bit` | 4096x2160,50.00p | 0x209 | 161:163 |
| 29 | `mov_60p_200mbps_10bit` | 1920x1080,59.94p | 0xf5 | 161:40 |
| 30 | `mov_60p_600mbps_4k_422_10bit` | 3840x2160,59.94p | 0x1ef | 161:178 |
| 31 | `mov_60p_600mbps_c4k_422_10bit` | 4096x2160,59.94p | 0x1e5 | 161:156 |
| 32 | `mov_60p_800mbps_4k_422_10bit` | 3840x2160,59.94p | 0x1ee | 161:176 |
| 33 | `mov_60p_800mbps_c4k_422_10bit` | 4096x2160,59.94p | 0x1e4 | 161:154 |
| 34 | `mov_c24p_200mbps_10bit` | 1920x1080,24.00p | 0xfb | 161:75 |
| 35 | `mov_c24p_400mbps_4k_10bit` | 3840x2160,24.00p | 0xe9 | 161:77 |
| 36 | `mov_c24p_400mbps_a4k_10bit` | 3328x2496,24.00p | 0xf4 | 161:78 |
| 37 | `mov_c24p_400mbps_c4k_10bit` | 4096x2160,24.00p | 0xe2 | 161:79 |
| 38 | `mov_c48p_200mbps_422_10bit` | 1920x1080,48.00p | 0x22a | 161:222 |
| 39 | `mov_c48p_600mbps_4k_422_10bit` | 3840x2160,48.00p | 0x225 | 161:191 |
| 40 | `mov_c48p_600mbps_a4k_422_10bit` | 3328x2496,48.00p | 0x2fb | 161:253 |
| 41 | `mov_c48p_600mbps_c4k_422_10bit` | 4096x2160,48.00p | 0x220 | 161:170 |
| 42 | `mov_c48p_800mbps_4k_422_10bit` | 3840x2160,48.00p | 0x224 | 161:190 |
| 43 | `mov_c48p_800mbps_a4k_422_10bit` | 3328x2496,48.00p | 0x2fa | 161:252 |
| 44 | `mov_c48p_800mbps_c4k_422_10bit` | 4096x2160,48.00p | 0x21f | 161:169 |
| 45 | `prores_24p_1034mbps_5_8k_17_9_422` | 5776x3056,23.98p | 0x305 | 238:44 |
| 46 | `prores_24p_121mbps_422_10bit` | 1920x1080,23.98p | 0x2b2 | 238:34 |
| 47 | `prores_24p_1551mbps_5_8k_17_9_422_hq` | 5776x3056,23.98p | 0x301 | 238:42 |
| 48 | `prores_24p_181mbps_422_hq_10bit` | 1920x1080,23.98p | 0x2b1 | 238:31 |
| 49 | `prores_24p_487mbps_3_3k_422` | 3328x2496,23.98p | 0x30f | 238:52 |
| 50 | `prores_24p_519mbps_c4k_422_10bit` | 4096x2160,23.98p | 0x2a6 | 238:22 |
| 51 | `prores_24p_730mbps_3_3k_422_hq` | 3328x2496,23.98p | 0x30a | 238:50 |
| 52 | `prores_24p_778mbps_c4k_422_hq_10bit` | 4096x2160,23.98p | 0x2a5 | 238:19 |
| 53 | `prores_25p_1078mbps_5_8k_17_9_422` | 5776x3056,25.00p | 0x303 | 238:46 |
| 54 | `prores_25p_126mbps_422_10bit` | 1920x1080,25.00p | 0x2ae | 238:38 |
| 55 | `prores_25p_1618mbps_5_8k_17_9_422_hq` | 5776x3056,25.00p | 0x2ff | 238:45 |
| 56 | `prores_25p_189mbps_422_hq_10bit` | 1920x1080,25.00p | 0x2ad | 238:36 |
| 57 | `prores_25p_508mbps_3_3k_422` | 3328x2496,25.00p | 0x30d | 238:56 |
| 58 | `prores_25p_541mbps_c4k_422_10bit` | 4096x2160,25.00p | 0x2a2 | 238:26 |
| 59 | `prores_25p_761mbps_3_3k_422_hq` | 3328x2496,25.00p | 0x308 | 238:54 |
| 60 | `prores_25p_811mbps_c4k_422_hq_10bit` | 4096x2160,25.00p | 0x2a1 | 238:24 |
| 61 | `prores_30p_1293mbps_5_8k_17_9_422` | 5776x3056,29.97p | 0x302 | 238:43 |
| 62 | `prores_30p_151mbps_422_10bit` | 1920x1080,29.97p | 0x2ac | 238:33 |
| 63 | `prores_30p_1939mbps_5_8k_17_9_422_hq` | 5776x3056,29.97p | 0x2fe | 238:41 |
| 64 | `prores_30p_227mbps_422_hq_10bit` | 1920x1080,29.97p | 0x2ab | 238:30 |
| 65 | `prores_30p_609mbps_3_3k_422` | 3328x2496,29.97p | 0x30c | 238:51 |
| 66 | `prores_30p_648mbps_c4k_422_10bit` | 4096x2160,29.97p | 0x2a0 | 238:21 |
| 67 | `prores_30p_913mbps_3_3k_422_hq` | 3328x2496,29.97p | 0x307 | 238:49 |
| 68 | `prores_30p_972mbps_c4k_422_hq_10bit` | 4096x2160,29.97p | 0x29f | 238:18 |
| 69 | `prores_50p_1015mbps_3_3k_422` | 3328x2496,50.00p | 0x30b | 238:55 |
| 70 | `prores_50p_1081mbps_c4k_422_10bit` | 4096x2160,50.00p | 0x29e | 238:25 |
| 71 | `prores_50p_1523mbps_3_3k_422_hq` | 3328x2496,50.00p | 0x306 | 238:53 |
| 72 | `prores_50p_1622mbps_c4k_422_hq_10bit` | 4096x2160,50.00p | 0x29d | 238:23 |
| 73 | `prores_50p_252mbps_422_10bit` | 1920x1080,50.00p | 0x2aa | 238:37 |
| 74 | `prores_50p_378mbps_422_hq_10bit` | 1920x1080,50.00p | 0x2a9 | 238:35 |
| 75 | `prores_60p_1296mbps_c4k_422_10bit` | 4096x2160,59.94p | 0x29c | 238:20 |
| 76 | `prores_60p_1944mbps_c4k_422_hq_10bit` | 4096x2160,59.94p | 0x29b | 238:17 |
| 77 | `prores_60p_302mbps_422_10bit` | 1920x1080,59.94p | 0x2a8 | 238:32 |
| 78 | `prores_60p_454mbps_422_hq_10bit` | 1920x1080,59.94p | 0x2a7 | 238:29 |
| 79 | `prores_c24p_1035mbps_5_8k_17_9_422` | 5776x3056,24.00p | 0x304 | 238:48 |
| 80 | `prores_c24p_121mbps_422_10bit` | 1920x1080,24.00p | 0x2b0 | 238:40 |
| 81 | `prores_c24p_1553mbps_5_8k_17_9_422_hq` | 5776x3056,24.00p | 0x300 | 238:47 |
| 82 | `prores_c24p_182mbps_422_hq_10bit` | 1920x1080,24.00p | 0x2af | 238:39 |
| 83 | `prores_c24p_487mbps_3_3k_422` | 3328x2496,24.00p | 0x30e | 238:58 |
| 84 | `prores_c24p_519mbps_c4k_422_10bit` | 4096x2160,24.00p | 0x2a4 | 238:28 |
| 85 | `prores_c24p_731mbps_3_3k_422_hq` | 3328x2496,24.00p | 0x309 | 238:57 |
| 86 | `prores_c24p_779mbps_c4k_422_hq_10bit` | 4096x2160,24.00p | 0x2a3 | 238:27 |

分组看，这 86 条就是「S5M2 菜单里缺的高码率/高帧率家族」：

| 家族 | 条数 | 说明 |
|---|---:|---|
| ProRes 5.8K(17:9) HQ / 标准 | 4 + 4 | 5776×3056，24/25/30p |
| ProRes C4K(17:9) HQ / 标准 | 6 + 6 | 4096×2160，24/25/30/48/50/60p |
| ProRes 3.3K(4:3) HQ / 标准 | 5 + 5 | 3536×2656，24/25/30/50p |
| ProRes FHD HQ / 标准 | 6 + 6 | 1920×1080，24/25/30/50/60p |
| MOV **800 Mbps** 422/**10-I** | 11 | 4K / C4K / 3.3K，48/50/60p 家族 |
| MOV **600 Mbps** 422/**10-I** | 11 | 同上 |
| MOV **400 Mbps** 422/**10-I** | 14 | 4K / C4K / 3.3K 的 24/25/30p + FHD 100/120p |
| MOV **200 Mbps** 422/**10-I** FHD | 8 | 24/25/30/48/50/60p |

⇒ 44 条 MOV 新增**全部是 `422/10-I`（All-Intra，帧内压缩）**，没有一条是 `10-L`。
⇒ 换句话说：**S5M2 的菜单里没有任何 All-Intra 选项**（`mov_*_200mbps_10bit`、`mov_*_400mbps_*` 等），
   而 S5M2X 的菜单把 All-Intra 从 200 到 800 Mbps 全给了。这是本次分析最硬的一条产品差异。

### 3.3b 用压缩方式给全部格式分类（最直观的一张表）

按 en 标题里的压缩标记统计 191 / 105 个唯一格式：

| 压缩标记 | X | OLD | 含义 |
|---|---:|---:|---|
| `420/10-L` | 52 | 52 | 4:2:0 10bit LongGOP（6K/5.9K/All-Intra 之外的全部 MP4+部分 MOV）|
| `422/10-L` | 33 | 33 | 4:2:2 10bit LongGOP |
| **`422/10-I`** | **44** | **0** | **All-Intra（帧内）—— S5M2 菜单里完全没有** |
| `422 HQ`（ProRes HQ）| 21 | **0** | ProRes 422 HQ |
| `422`（ProRes 标准）| 21 | **0** | ProRes 422 |
| 其它（HDMI RAW 等，无压缩标记）| 20 | 20 | 12 HDMI RAW + 8 条无标记(MOV 200Mbps 等) |
| 合计 | **191** | **105** | — |

⇒ 一句话：**S5M2 的菜单 = 只有 LongGOP；S5M2X 的菜单 = LongGOP + All-Intra + ProRes。**
   这比"多 86 条"更能说明差异的性质。

> 注意：**`mov_*_400mbps_*`、`mov_*_200mbps_10bit` 这些名字在 S5M2 版 XML 里一条都没有**，而 psm 的 MOV 值列表（NetType=161）里**全都有**（§4.4）。

### 3.4 只在 X 版出现的 4 个筛选器取值 + 1 个容器

```xml
L1965: <item id="menu_item_id_videoquality_filter_pictsize_5_8k_17_9" … cmd_value="pictsize" cmd_value2="5_8k_17_9" >
L1981: <item id="menu_item_id_videoquality_filter_compression_422_10i" … cmd_value="compression" cmd_value2="422_10i" >
L1987: <item id="menu_item_id_videoquality_filter_compression_422_hq" … cmd_value="compression" cmd_value2="422_hq" >
L1989: <item id="menu_item_id_videoquality_filter_compression_422"    … cmd_value="compression" cmd_value2="422" >
L2428: <item id="menu_item_id_videoformat_prores" … cmd_type="videoformat" cmd_value="prores" >
```

它们的显示文字（en）：`5.8K(17:9)`、`422/10-I`、`422 HQ`、`422`、`ProRes`。
⇒ 这 5 项和 §3.3 的 86 个格式是**同一件事的两面**：多出 ProRes 容器 / All-Intra 编码，所以筛选器也要多出对应的轴取值。**逻辑自洽，不是噪声。**

### 3.5 「同一个 `cmd_value` 的图标/文字在两版是否不同」→ **不同为 0**

三重复核，全部 0：

1. 760 个共有 id 的 12 个属性（`title_id`/`img`/`img_type`/`cmd_value`/`cmd_value2`/`func_type`/`min/max/step`/所在区/路径）逐一比对：**0 处不同**。
2. 11 种语言、837 个共有 title id 的文字：**0 处不同**。
3. 排序后的原文行 diff：**0 行 `-`**。

> 更强的说法：**S5M2 版的每一行都原封不动地出现在 X 版里，只是中间插进了新行。** 没有"换皮"、没有改名、没有图标替换。

### 3.6 新条目是「就地插入」，不是追加

`record_menu` 里 191 个格式的**顺序**：S5M2 版的 105 个序列是 X 版 191 个序列的**子序列**（`work/menu/final_checks.py` 实测 `True`）。新条目散落在第 27…178 位之间，且都插在同族兄弟旁边：

```
L806:  <item … v_quality_mov_c24p_200mbps_5_9k_10bit>   img=mnu_mov_5_9k_24p_420_10l   ← 两版都有
L808:  <item … v_quality_mov_50p_800mbps_a4k_422_10bit> img=mnu_mov_3_3k_50p_422_10i_h ← 仅 X
L810:  <item … v_quality_mov_50p_600mbps_a4k_422_10bit> img=mnu_mov_3_3k_50p_422_10i_l ← 仅 X
L812:  <item … v_quality_mov_50p_200mbps_a4k_422_10bit>                                 ← 两版都有
```

⇒ 这不是"打补丁追加"，而是**用同一套生成流程重新出了一版**（家族内按 800 → 600 → 200 的码率降序排列）。【强推断】

### 3.7 结论：X 版不是换皮

| 维度 | S5M2（`MC8223`）| S5M2X（`MC8223X`）| 差异 |
|---|---|---|---|
| item 总数 | 963 | 1140 | +177 |
| 命令项 | 876 | 1053 | +177 |
| `cmd_type` 种数 | 53 | 53 | 0 |
| `func_type` 种数 | 42 | 42 | 0 |
| 录像格式（唯一）| **105** | **191** | **+86** |
| 其中在 psm 179 码表内 | 93 | **179** | +86 |
| 容器（`videoformat`）| mp4lite/mp4/mov | +**prores** | +1 |
| 筛选轴取值 | 25 | 29 | +4 |
| 图标/文字 | — | — | 0 改动 |

> 所以 correct 的说法是：**X 版 = S5M2 版 + ProRes 容器 + All-Intra 高码率家族 + 对应筛选器**。
> 「换皮」只在"共用 87 个 `func_type` 控件、共用全部 UI 骨架"这个意义上成立。
> 而这 86 个格式在 S5M2 的 psm 里**本来就有名字、有格式码**（§4.4），所以对 S5M2 而言它们不是"不存在"，
> 是"**菜单没列出来**"。

---

## 4. 录像格式全表（191 项）与三方交叉比对

### 4.1 191 的构成

| 前缀 | X | OLD | 179 码表里有码 | psm NetType |
|---|---:|---:|---:|---|
| `mp4lite_*` | 2 | 2 | 2 | 257 |
| `mp4_*` | 13 | 13 | 13 | 95 |
| `mov_*` | 122 | 78 | 122 | 161 |
| `prores_*` | 42 | **0** | 42 | 238 |
| `hdmi_raw_mov_*` | 12 | 12 | **0** | 246 |
| 合计 | **191** | **105** | 179 | — |

### 4.2 与 psm 179 项格式码表（`0x475200`，docs/44/psm.md）的交叉比对

| 比对 | 结果 |
|---|---|
| 表里的 179 个名字，出现在 X 版 XML | **179 / 179（100%）** |
| 表里的 179 个名字，出现在 S5M2 版 XML | **93 / 179**（缺 86，即 §3.3 那 86 条）|
| X 版有、表里没有 | **12**（全部是 `hdmi_raw_mov_*`，**没有数值格式码**）|
| 表里有、X 版没有 | **0** |

⇒ docs/46 的「两个来源高度一致」对 X 版成立；对 S5M2 版**不成立**（缺 86）。
⇒ 12 个 HDMI RAW 格式**只有名字、没有码**，说明它们不走 `0x427010` 的「码→名字」路径，只能走名字路径（§4.4 的 NetType=246）。
⇒ 也说明「XML 里藏着表里没有的隐藏格式」这个假设**不成立**：X 版是 179 的超集，且多出来的 12 个是 HDMI RAW 这种明确用途的东西。

### 4.3 MP4 Lite：psm 有 4 个名字，XML 只有 2 个

| 来源 | 内容 |
|---|---|
| psm 值列表（NetType=257，`0x4b51b8`，count=5）| `mp4lite_30p_50mbps_3_8k_10bit`(0)、`mp4lite_25p_50mbps_3_8k_10bit`(1)、`mp4lite_30p_50mbps_3_8k_10bit_4_3`(2)、`mp4lite_25p_50mbps_3_8k_10bit_4_3`(3) |
| 两份 XML | 只有前两个（`_4_3` 两个名字**从不出现**）|
| psm 179 码表 | 只有 `mp4lite_30p_...`(0x347) 和 `mp4lite_25p_...`(0x348)，`_4_3` 两个**没有码** |

⇒ 「MP4 Lite 只有 25p/30p」三处印证仍然成立（这一点 docs/46 没错），但**补一条新事实**：4:3 版本在 psm 侧存在 index 2/3，只是 XML 不给入口、码表也不给码。
⇒ 4:3 只能通过别的机制（大概率是 `aspectratio` 或另一条"画幅"命令）在 psm 内部映射到 index 2/3——**这条没有证据，纯属推测**，要验证得抓一次真实请求（§9）。

### 4.4 与 psm 的 10 个 `videoquality` NetType 值列表比对（name → NetType:index）

psm 的 NetType 分派表在 `0x47b7d0..0x47d090`（264 项 × 0x18 B，`[+0]=类型串指针 [+8]=值列表指针 [+0x10]=count`），按 `0x47d078 - k*0x18` 逆序扫描；`NetType = 263 - k`。其中类型串 == `"videoquality"` 的有 **10 条**（另有 1 条 `videoquality_filter`，见 §5.3）：

| NetType | 表项地址 k | 类型串 | 列表地址 | count 字段 | 有效项 | 容器族 |
|---|---|---|---|---|---|---|
| 257 | k=6 | `videoquality` | 0x4b51b8 | 5 | 4 | mp4lite×4 |
| 246 | k=17 | `videoquality` | 0x4b56d0 | 13 | 12 | hdmi×12 |
| 238 | k=25 | `videoquality` | 0x4b51e0 | 60 | 59 | prores×59 |
| 211 | k=52 | `videoquality` | 0x4b53c0 | 4 | 3 | mp4hevc×3 |
| 162 | k=101 | `videoquality` | 0x4b53e0 | 94 | 93 | mp4ed×93 |
| 161 | k=102 | `videoquality` | 0x4b5738 | 255 | 254 | mov×254 |
| 140 | k=123 | `videoquality` | 0x4b6c08 | 3 | 2 | mp4×2 |
| 95 | k=168 | `videoquality` | 0x4b7430 | 62 | 61 | mp4×45 + 无前缀 fps 名×16 |
| 94 | k=169 | `videoquality` | 0x4b7620 | 22 | 21 | avchd×21 |
| 0 | k=263 | `videoquality` | 0x4b7ca0 | 77 | 76 | mp4×39, mov×17, avchd×9, 无前缀 fps 名×10, 空串×1（AVCHD 老表）|

要点：

1. **每个 XML 格式名都能在唯一一条列表里找到，且只属于一条**（`work/menu/map.py` 实测：0 个多归属、0 个找不到）。
2. 所以 **`cmd_value` 一个字符串 = 一个 `(NetType, index)` 二元组**，这才是真正发到 RTOS 的东西（psm.md §4）。
3. **44 条 All-Intra + 42 条 ProRes 在 S5M2 的 psm 里早就有 index**（NetType=161 和 238），只是 S5M2 的 XML 不列。这是「X 解锁」在数据层的落点。
4. 反过来：psm 的 10 条 vq 列表共有 **557 个唯一名字**，其中 **366 个在任何 XML 里都没有**——`mp4ed_*`(93)、`mov_*`(149)、`mp4_*`(69)、`avchd_*`(24)、`prores_*`(17，其中 9 条是 RAW 12/16bit)、`mp4hevc_*`(3)、`mp4lite_*_4_3`(2)、无前缀 fps 名 8 + 1 个空串。见 §7.3。

### 4.5 名字 → 实际分辨率（size token 对照表，用 en 标题反解）

| 名字里的 token | 实际像素 | 显示文字（`videoquality_filter_pictsize_*` 的 en 标题）| 显示图标的写法 |
|---|---|---|---|
| `3_8k`（仅 mp4lite）| **3840×2560** | — | `mnu_mp4l_3_8k_…` |
| `6k` | 5952×3968 | `6K(3:2)` | `mnu_mov_6k_…`（与 6k_17_9 共用）|
| `6k_17_9` | 5952×3136 | `6K(17:9)` | 同上 |
| `5_9k` | 5888×3312 | `5.9K(16:9)` | `mnu_mov_5_9k_…` |
| `5_8k_17_9` | 5776×3056 | `5.8K(17:9)` | `mnu_prores_5_8k_…` |
| `a4k` | 3328×2496 | **`3.3K(4:3)`** | `mnu_mov_3_3k_…`（图标用 3.3K）|
| `c4k` | 4096×2160 | `C4K(17:9)` | `mnu_mov_c4k_…` |
| `4k` | 3840×2160 | `4K(16:9)` | `mnu_mov_4k_…` |
| `3_3k`（仅 prores）| 3536×2656 | （无独立筛选值）| `mnu_prores_3_3k_…` |
| `fhd`(无 token) | 1920×1080 | `FHD(16:9)` | `mnu_mov_fhd_…` |
| `hdmi_raw_*_a4k` | **3536×2656** | — | 无图标 |

> 两个坑：① `a4k` 在内部 MOV 里是 3328×2496，在 HDMI RAW 里是 3536×2656，**同名不同分辨率**；
> ② 文件名 token 与图标 token 用两套词（`a4k` vs `3_3k`）。

### 4.6 图标（`img`）的复用关系：241 个不同 SVG 覆盖 288 个 item

- `img` 只出现在 `record_qmenu`（288 个 item），`record_menu` 里 **0 个**。
- 这 288 个分两组，**两组用的图标集合完全不重叠**（交集 0）：
  - 录像格式 191 个 → **150 个不同 SVG**；
  - 非格式项 97 个 → 91 个不同 SVG（`photostyle` 39、`drivemode` 26、`whitebalance` 16、`aspectratio` 6、`lightmetering` 4、6 个 `sp_embeded_ph_sty_*` 滑杆）。
- 191 个格式只用了 150 个图标，即 **39 个图标被 2–4 个格式共用**，规律很干净：

| 共用原因 | 例子（同一图标的多个 `cmd_value`）|
|---|---|
| 23.98p 与 24.00p 共用一个格子 | `mnu_mov_4k_24p_422_10i` ← `mov_24p_400mbps_4k_10bit` + `mov_c24p_400mbps_4k_10bit` |
| 6K(3:2) 与 6K(17:9) 共用一个格子 | `mnu_mov_6k_24p_420_10l` ← `mov_24p_200mbps_6k_10bit` + `…6k_17_9_420_10bit`（还含两个 c24p）|
| ProRes 24.00p 与 23.98p 共用 | `mnu_prores_5_8k_24p_422_hq` ← `prores_24p_1551…` + `prores_c24p_1553…` |

⇒ **图标是"显示格子"，不是"命令"**。同一个格子里可以点出 2–4 条不同命令，靠 `title_id` 文字区分（文字里带完整分辨率/帧率/码率）。
⇒ 这解释了为什么 `img` 只在 qmenu 出现：qmenu 是图标网格，主菜单是纯文字列表。

---

## 5. `videoquality_filter` 机制：它不是门控

### 5.1 XML 侧结构

```xml
L1927: <item id="menu_item_id_videoquality_filter" title_id="title_videoquality_filter" func_type="submenu" >
         <menu>
L1929:     <item id="menu_item_id_videoquality_filter_framerate" func_type="select" >
             <group>
L1931:         <item id="…_framerate_all"  cmd_type="videoquality_filter" cmd_value="framerate" cmd_value2="all" >
L2006:     <item id="menu_item_id_v_quality" func_type="select" >    ← 紧跟着就是 191 个格式
```

- 4 个轴（`framerate` / `pictsize` / `compression` / `proxy`），共 29 个取值项；**命令是两段式**：`cmd_value`=轴名，`cmd_value2`=轴内取值。
- 两个轴之间**没有任何交叉约束**：XML 不声明「选了 120p 之后 pictsize 只能选 FHD」。全部组合（11×9×6×3）在语法上都是合法的。

### 5.2 全部 29 项

| cmd_value（轴） | cmd_value2（取值） | en 标题 | X | OLD | psm 轴白名单 |
|---|---|---|---|---|---|
| `framerate` | `all` | ANY | ✓ | ✓ | ✓ |
| `framerate` | `120p` | 119.88p | ✓ | ✓ | ✓ |
| `framerate` | `60p` | 59.94p | ✓ | ✓ | ✓ |
| `framerate` | `48p` | 47.95p | ✓ | ✓ | ✓ |
| `framerate` | `30p` | 29.97p | ✓ | ✓ | ✓ |
| `framerate` | `24p` | 23.98p | ✓ | ✓ | ✓ |
| `framerate` | `100p` | 100.00p | ✓ | ✓ | ✓ |
| `framerate` | `50p` | 50.00p | ✓ | ✓ | ✓ |
| `framerate` | `25p` | 25.00p | ✓ | ✓ | ✓ |
| `framerate` | `c48p` | 48.00p | ✓ | ✓ | ✓ |
| `framerate` | `c24p` | 24.00p | ✓ | ✓ | ✓ |
| `pictsize` | `all` | ANY | ✓ | ✓ | ✓ |
| `pictsize` | `6k` | 6K(3:2) | ✓ | ✓ | ✓ |
| `pictsize` | `6k_17_9` | 6K(17:9) | ✓ | ✓ | ✓ |
| `pictsize` | `5_9k` | 5.9K(16:9) | ✓ | ✓ | ✓ |
| `pictsize` | `5_8k_17_9` | 5.8K(17:9) | ✓ | **仅X** | ✓ |
| `pictsize` | `a4k` | 3.3K(4:3) | ✓ | ✓ | ✓ |
| `pictsize` | `c4k` | C4K(17:9) | ✓ | ✓ | ✓ |
| `pictsize` | `4k` | 4K(16:9) | ✓ | ✓ | ✓ |
| `pictsize` | `fhd` | FHD(16:9) | ✓ | ✓ | ✓ |
| `compression` | `all` | ANY | ✓ | ✓ | ✓ |
| `compression` | `422_10i` | 422/10-I | ✓ | **仅X** | ✓ |
| `compression` | `422_10l` | 422/10-L | ✓ | ✓ | ✓ |
| `compression` | `420_10l` | 420/10-L | ✓ | ✓ | ✓ |
| `compression` | `422_hq` | 422 HQ | ✓ | **仅X** | ✓ |
| `compression` | `422` | 422 | ✓ | **仅X** | ✓ |
| `proxy` | `all` | ANY | ✓ | ✓ | ✓ |
| `proxy` | `enable` | ON | ✓ | ✓ | ✓ |
| `proxy` | `disable` | OFF | ✓ | ✓ | ✓ |

### 5.3 psm 侧：只有 6 个轴名，而且比 XML 多两个

psm 的 `NetType=230`（k=33，`0x47cd60`，列表 `0x4b4698`，count=7）类型串就是 `videoquality_filter`，值列表是：

```
0 framerate   1 pictsize   2 compression   3 vfr   4 hlg   5 proxy   6 NULL
```

⇒ **psm 认 6 个轴，XML 只给 4 个**（`vfr`、`hlg` 两个轴在 XML 里 0 命中）。
⇒ 这也说明：`cmd_value2`（`all`/`60p`/`422_10i`…）**不在这个列表里**，它必须走第二个参数（psm 里有通用模板 `mode=setsetting&type=%s&value=%s&value2=%s` 和符号 `PsmCmd_Setsetting_WithValue2` / `PsmCmd_Setsetting_VideoQualityFilter`）。【强推断】

### 5.4 「某分辨率只在某帧率下可用」——XML 里没有这种声明

对两份 XML 做穷举检查：

| 检查 | 结果 |
|---|---|
| 元素名里含 `cond/if/valid/enable/disable/depend/require/when/only` | **0** |
| 属性名里含上述词 | **0** |
| `group` 上有任何属性 | **0**（71 个 group 全裸）|
| 同一个 `cmd_value` 出现在多个互斥分支下 | **0**（每个格式只在 v_quality 下出现两次）|
| 任何「格式 × 帧率」的二维表/矩阵 | **0** |

⇒ **XML 是"全量平铺的目录"，不是"条件化菜单"。** UI 上"MP4 Lite 只有 30p/25p"这件事，绝对不是 XML 说出来的：
   - XML 里 mp4lite 就 2 条，但那是因为**目录里只写了 2 条**，不是因为"写了 4 条然后按条件筛掉 2 条"；
   - 而 psm 的值列表里其实有 4 条（含 `_4_3`）。
⇒ 所以「UI 层门控」在**磁盘上的 XML 里不存在**，它必须在 psm 运行时发生。

### 5.5 真正的门控：psm 运行期注入的 `enable` 属性【强推断】

psm.bin 里有 5 个**生成菜单 XML 片段**的 `sprintf` 模板（VA 由文件偏移换算，`.rodata` 起于 0x400000）：

| VA | 模板 |
|---|---|
| `0x46e2e0` | `<item id="menu_item_id_%s_%s" enable="%s" value="%s" />` |
| `0x46e320` | `<item id="menu_item_id_%s" enable="%s" value="%s" />` |
| `0x46e358` | `<item id="menu_item_id_%s_%s" enable="%%s" />`（注意 `%%s`，字面量 `%s`）|
| `0x46e388` | `<item id="menu_item_id_%s" enable="%s" />` |
| `0x47b2c0` | `<item id="menu_item_id_%s" enable="%s" value="%s" value2="%s" />` |

配套字符串：`PsmCmd_GetinfoAllmenu`、`PSM:%08u xmlDataSize:%u xmlSingleSize:%u sdCard:%u`（分片下发）、`yes`(0x46e2d0)、`preset`(0x46e2d8)。

⇒ 结论（把 §5.4 和这里接起来）：

```
磁盘 XML（静态，无 enable）
   ↓ psm 读入、套用 5 个模板，逐项算出 enable="yes/no/…" 和当前 value
下发给客户端 UI 的 XML（带 enable，可能分片）
   ↓ 客户端按 enable 决定"灰不灰"
用户点击 → cmd_value（或 __value__）→ psm setsetting → (NetType,index) → RTOS
```

⇒ **「UI 操作 → 命令」这一层的门控是 psm 运行时算的，不是 XML 声明的。** 这也解释了 docs/45 的三个负结果：
改 psm 的 `.rodata` 字符串不影响界面（界面用的是 psm 现算的 XML + 客户端渲染），但改 `.data` 里的值列表会影响能发什么。
> 未验证的部分：`enable` 的取值集合（`yes`/`preset`/…?）与判定条件（机型？当前 recmode？卡？）。要坐实得反汇编
> 引用这 5 个模板的函数——**纯离线，不需要新 dump**。

---

## 6. 8K / 6K / 开放门 / 6K Photo 的踪迹

### 6.1 8K：两份 XML 里**一条都没有**

关键陷阱：`grep 8k` 在 X 版命中 95 次，**全部是假阳性**——`mp4lite_*_3_8k_*`（3840×2560，即 3.8K）和 `prores_*_5_8k_17_9_*`（5776×3056，即 5.8K）。真正的 8K 名字一个都没有：

| 搜索 | X | OLD |
|---|---:|---:|
| `mov_*_8k_*` / `mp4_*_8k_*` / `*c8k*` | **0** | **0** |
| `8K(` 出现在任何标题里 | **0** | **0** |
| `videoquality_filter` 里有没有 8K 轴值 | **0**（最大是 6K）| **0** |

### 6.2 6K：两种画幅，各 4 个帧率（这份机器的最"高"格式）

| `cmd_value` | 分辨率 | 显示 |
|---|---|---|
| `mov_{c24p,24p,25p,30p}_200mbps_6k_420_10bit` / `…_6k_10bit` | 5952×3968 | `6K(3:2)` |
| `mov_{c24p,24p,25p,30p}_200mbps_6k_17_9_420_10bit` | 5952×3136 | `6K(17:9)` |

- 6K 家族**只有 200 Mbps、只有 420/10-L**，没有 All-Intra、没有 ProRes、没有 6K50/60p。
- 6K 3:2 就是全传感器读数（5952×3968 = 3:2），也就是别家说的 "open gate"。**但 XML 里没有 `open`/`gate`/`anamorph` 这些字**（0 命中）。

### 6.3 psm 里却有 8K / 6K 变形 / ProRes RAW 的名字（XML 完全没有）

统计口径：psm.bin 的 **10 条 `videoquality` NetType 值列表**共有 **557 个唯一格式名**，其中 **366 个不在任何 XML 里**。
下表各分类**互相重叠**（例如 8K 名字同时也是 300 Mbps），所以加起来不等于 366。

| 家族 | 条数 | 例子 |
|---|---:|---|
| **真 8K**（`_8k_` / `_c8k_`，已排除 3.8K/5.8K）| **11** | `mov_30p_300mbps_8k_420_10bit`、`mov_c24p_300mbps_c8k_420_10bit`、`mp4_25p_300mbps_8k_10bit` |
| `a6k`（6K 变形/开放门形态）| 32 | `mov_30p_400mbps_a6k_10bit`、`mov_25p_100mbps_a6k`、`mp4ed_30p_200mbps_a6k_10bit` |
| `5_7k`（5.7K）| 20 | `mov_30p_200mbps_5_7k_420_10bit`、`prores_30p_2769mbps_5_7k_raw_16bit` |
| `5_4k`（5.4K）| 2 | `mov_30p_200mbps_5_4k_10bit` |
| 300 Mbps 档 | 29 | `mov_100p_300mbps_4k_420_10bit` |
| **ProRes RAW**（12/16bit）| 9 | `prores_60p_c4k_raw_12bit`、`prores_30p_2769mbps_5_7k_raw_16bit` |
| 高帧率（96/100/120/150/180/200/240p）| 42 | `mov_240p_200mbps_422_10bit`、`mp4_120p_80mbps` |
| `mp4ed_*`（整族 XML 从未出现）| 93 | `mp4ed_30p_100mbps_4k` |
| `mp4hevc_*`（HEVC 的 MP4）| 3 | `mp4hevc_30p_72mbps_4k_10bit` |
| `avchd_*`（老容器）| 24 | `avchd_60i_24mbps`、`avchd_ha` |
| `mp4lite_*_4_3`（MP4 Lite 4:3）| 2 | `mp4lite_30p_50mbps_3_8k_10bit_4_3` |
| `mp4_*` 家族合计 | 69 | 含 8K 3 条、Lite 之外的旧命名 |
| `mov_*` 家族合计 | 149 | 含 8K 8 条、a6k 16 条、5.7K 8 条、旧命名/旧码率 59 条 |

⇒ 这些是**同族其它机型共用同一份 psm 二进制**时留下的字典项，本机菜单不列、179 码表也没有对应码。
⇒ 这直接支撑「XML 是白名单而不是能力表」：**psm 知道的格式（557）远多于任何一台机器能拍的（本机 191 / S5M2 105）**。
⇒ 「6K Photo」这个具体产品名：两份 XML、psm 字符串池里都**没有**（`6k_photo` / `photo_6k` 均 0 命中）。本机 6K 只以 MOV 视频存在（5952×3968 / 5952×3136）。

---

## 7. 隐藏菜单搜索（扩大关键词表后仍为 0）

### 7.1 关键词表（61 个，含任务指定的 rom/update/version/inquiry/adjust）

```
service debug diag dump test factory hidden engineer engineering
rom firmware update upgrade version inquiry adjust calib
unlock key license serial model region area secret internal
sample demo trial option extend limit mask restrict prohibit
disable_all gray grayed unavail not_avail inactive enable force
maintenance tool menu_dev dev_ special advanced expert pro_
8k 4k 6k a6k open gate anamorph crop pixel
hdr hlg log lut vlog proxy raw photo intra iframe
```

### 7.2 结果

| 关键词 | X 命中 | OLD 命中 | 是否真命中 |
|---|---:|---:|---|
| `service` `debug` `diag` `dump` `test` `factory` `hidden` `engineer` `firmware` `update` `upgrade` `inquiry` `adjust` `calib` `unlock` `license` `serial` `region` `secret` `internal` `sample` `demo` `trial` `option` `extend` `limit` `mask` `restrict` `prohibit` `gray` `unavail` `inactive` `maintenance` `tool` `special` `advanced` `expert` `open` `gate` `anamorph` `crop` `intra` `iframe` | **0** | **0** | — |
| `rom` | 46 | 46 | **假**：`Monochrome` / `L.Monochrome`（10 种语言的"黑白"）|
| `key` | 31 | 31 | **假**：`low_key` / `high_key`（创意滤镜）、`title_…` 里的 Key |
| `area` | 48 | 48 | **假**：`fullarea` / `1area` / `1area_asst`（AF 模式）|
| `force` | 45 | 45 | **假**：`forcedflashon` / `forced_on_redeye`（闪光灯）|
| `enable` | 5 | 5 | **假**：`proxy_enable`（筛选器取值）|
| `version` | 3 | 3 | **假**：`<?xml version>` + `<menuset version>` + `<titlelist version>` |
| `model` | 2 | 2 | **假**：两个 `menuset model=` |
| `8k` | 95 | 18 | **假**：`3_8k`(mp4lite 3.8K) + `5_8k_17_9`(ProRes 5.8K) |

### 7.3 结论

**两份 XML 里没有任何工程/服务/诊断/更新/校准入口。** X 版的 851 个唯一 item id（1140 个 item）里，没有一个 `menu_item_id_*` 带上述词根。
`home_menu` 和 `play_menu` 两个区**完全为空**——连"能藏东西"的地方都没有。

> 真正的"隐藏能力"不在菜单里，而在 §4.4/§6.3：psm 的 10 条 vq 值列表里共有 557 个名字，其中 **366 个任何 XML 都不列**。
> 这才是这台机器上"藏起来的格式"的所在，而且它是数据（可以离线枚举完），不是代码。

---

## 8. 已验证 / 推测 分栏

### 8.1 已验证（本文件内有可复现数据）

| # | 结论 | 证据 |
|---|---|---|
| V1 | X 版 = S5M2 版 + 177 item + 177 title，改动 0、删除 0 | `norm.diff` 674 行，354 `+` / 0 `-` |
| V2 | 新 id 91 个 = 86 vq + 4 filter + 1 videoformat | `diff1.py` |
| V3 | 86 个新格式 = 42 ProRes + 44 MOV All-I | `vq.py`、`t2.md` |
| V4 | 交集 760 个 id 的 12 个属性、11 种语言文字：0 差异 | `diff1.py`、`diff2.py` |
| V5 | 191 个格式名全部落在 psm 179 码表内（12 个 HDMI RAW 除外）| `map.py` |
| V6 | S5M2 版只覆盖 179 码表的 93 个 | 同上 |
| V7 | 每个格式名对应唯一 `(NetType,index)`：257/246/238/211/162/161/140/95/94/0 | `psmvq.py` |
| V8 | psm 有 10 条 `videoquality` NetType 记录（+1 条 `videoquality_filter`），共 557 个格式名 | 同上 |
| V9 | XML 只有 16 种标签 / 13 种属性，无条件语法；71 个 group 无属性 | `inv.py` |
| V10 | `videoquality_filter` 4 轴 29 值；psm 认 6 轴（多 vfr/hlg）| `t4.md`、`psmvq.py` |
| V11 | mp4lite：psm 列表 4 个名字，XML 2 个，码表 2 个 | `psmvq.py` |
| V12 | 191 个格式 → 150 个 SVG，39 个图标被 2–4 个格式共用；`img` 只在 qmenu（288 项 / 241 个不同 SVG；S5M2 为 202 项 / 174 个）| `img.py` |
| V13 | 61 个关键词 0 真命中；`home_menu`/`play_menu` 为空 | `kw.py`、`kw2.py` |
| V14 | psm 里有 5 个 `<item … enable="%s" …>` 模板 | `psmstr.py` 上下文 dump，VA 0x46e2e0 起 |
| V15 | psm 里硬编码 20 条 `/etc/menuxml/*_allmenu.xml`，本机只落地 2 份 | `psm_menuxml_paths.txt`、rfs1 listing |
| V16 | 新格式在 `record_menu` 里是"就地插入"，S5M2 序列是 X 序列的子序列 | `final_checks.py` |

### 8.2 推测 / 未验证

| # | 说法 | 置信度 | 缺什么 |
|---|---|---|---|
| S1 | `enable` 是 psm 逐项算出来注入的，且它就是 UI 灰化/门控的**主要**来源 | 高 | 反汇编引用 5 个模板的函数（离线可做）|
| S2 | 打开 X 菜单（型号→0x160）后，客户端 UI 就能看到 179 个格式 | 高 | 上机一次（改型号，任务禁止）|
| S3 | 这些格式在 S5M2 硬件上**拍得出来**（psm 有名字有码 ⇒ 编码器支持）| 中 | RTOS 侧确认（§9 P3）|
| S4 | `cmd_value2` 走 `value2=` 参数 | 高 | 反汇编 `PsmCmd_Setsetting_WithValue2` |
| S5 | `__value__` = 父项当前值 / 界面输入值 | 高 | 反汇编 ph_sty 相关分支 |
| S6 | MP4 Lite 4:3 通过 `aspectratio` 之类另一条命令映射到 index 2/3 | 低 | 抓一次真实请求 |
| S7 | 6K(3:2) = open gate | 中 | 只看名字/分辨率，没有产品文案证据 |
| S8 | 366 个 psm-only 名字是同族机型共用字典，本机不可用 | 中 | 反汇编 psm 的机型分支 / RTOS |

---

## 9. 还需要 dump 什么

### 9.1 结论先行

**就「把两份菜单 XML 挖穿」这个目标而言：不需要任何新的 dump。**
两份文件（455,470 B + 394,696 B）已经完整解压落盘，本报告的每一个数字都可以离线复现。
要继续的是下面 P0–P2 三件事 + 一件可选的 P4；其中**只有 P2 需要读相机内存**，P0 是下载一个固件包，P1 是反汇编已有文件。

### 9.2 需要的东西（按性价比排序）

| 优先级 | 目标 | 物理地址 / 来源 | 长度 | 为什么需要 |
|---|---|---|---|---|
| **P0** | **S5M2X 的 `psm`** | 公开固件包（Panasonic S5M2X v2.0 更新文件，~100 MB 下载）→ 解出 `/usr/pvc/bin/psm` | 约 692 KB | 本机的 psm 是 S5M2 的（rfs2 抽出）。**"86 个格式在 S5M2 上到底能不能拍"取决于 S5M2X 的 psm 与本机 psm 的差异**：① 值列表是否相同；② `enable` 生成逻辑有没有机型分支；③ 179 码表是否不同。**这不是相机 dump，是下载一个文件。** |
| **P1** | 把 psm 的 `enable`/菜单打包逻辑反汇编掉 | 不需要 dump：`artifacts/ram/psm.bin` + VA。起点：模板 `0x46e2e0 / 0x46e320 / 0x46e358 / 0x46e388 / 0x47b2c0` 的交叉引用；型号选择 `0x4047e8`（docs/53）；码表 `0x427010`；名字→(NetType,index) `0x42bfa8`；NetType 表 `0x47b7d0..0x47d090` | — | 回答 S1/S4/S5：`enable` 的取值集合与判定条件。**纯离线，今天的机器就能做。** |
| **P2** | IPCU 消息环前后差分 | `0x4_AC100000`，长度 `0xC0000`（768 KB，`artifacts/ram/ipcu_2mb.bin` 里已有描述符证实）| 768 KB × 2 次（改设置前/后）| 看相机**自己**改格式时真的发出什么：`payload[0x10..0x13]` 是不是 `01 01 00 00`(257)，还是 `A1 00 00 00`(161 MOV)。这一步能一锤定音地回答「MOV 到底走 NetType=161 还是被 0x42bfa8 的"首匹配"钉死在 257」。判据见 psm.md §9 P0 |
| **P3** | RTOS 侧格式表/字符串 | `0x4_1EE00000` + `0x200000`（2 MB）；`0x4_1CB00000` + `0x10000`（64 KB）| 2 MB + 64 KB | 搜 `prores`、`300mbps`、`8k` 是否存在于 RTOS 侧 → 判定 S3。这是「86 个格式能不能真拍」的**唯一**硬证据来源 |
| **P4**（可选）| 相机 Web/CGI 的 `allmenu` 实际响应 | 不需要内存 dump：`GET /cam.cgi?mode=getinfo&type=allmenu`（psm 的 `PsmCmd_GetinfoAllmenu`）| 约 455 KB 响应 | 直接拿到**带 `enable` 的那份 XML** = 运行期门控表。比反汇编快得多。需要相机在线（本次任务禁止）|

### 9.3 明确不需要的

| 项目 | 为什么不需要 |
|---|---|
| 再读 `/etc/menuxml/` | 两份文件已 100% 落盘，长度与 rfs1 listing 一致（455,470 / 394,696）|
| 找第三份 XML | rfs1 里只有这两份（listing L287-288）；psm 里另外 18 条路径本机没有文件 |
| 找"隐藏菜单项" | 61 个关键词 + 全属性/全标签穷举后为 0；`home_menu`/`play_menu` 是空的 |
| 再解 psm 的格式字符串 | `artifacts/ram/psm.bin` 已在手，456 个格式串已枚举（`work/menu/psm_formats_all.txt`）|
| 照片侧（`pictsize`/`quality`/`aspectratio`）| 两版完全一致，且与录像格式无交叉，对本题无增益 |

---

## 10. 复现脚本（`work/menu/`）

| 脚本 | 作用 |
|---|---|
| `model.py` | 解析两份 XML → items + 11 语言 title 表 |
| `inv.py` | 标签/属性/属性组合普查（V9）|
| `census.py` | `cmd_type` 全量计数（T1）|
| `diff1.py` / `diff2.py` | id 集合差、属性差、多语言文字差（V4）|
| `norm.py` | 摊平 + 排序 → `norm_X.txt` / `norm_OLD.txt`，配 `diff -u`（V1）|
| `vq.py` | 191/105 与 179 码表交叉（V5/V6）|
| `psmtable.py` / `psmvq.py` | 从 `psm.bin` 解 264 项 NetType 表、10 条 vq 列表 + 1 条 filter 列表（V7/V8/V10/V11）|
| `map.py` | `cmd_value → (NetType,index) + 码` 映射表 → `videoquality_map.tsv` |
| `psmstr.py` | psm 全字符串扫描（456 个格式串、5 个 enable 模板）（V14）|
| `img.py` | 图标复用分析（V12）|
| `kw.py` / `kw2.py` | 61 关键词扫描 + 假阳性归因（V13）|
| `final_checks.py` | 子序列/插入位置、`func_type` 普查、func+cmd 混合项（V16）|
| `gen_tables.py` | 生成本文 5 张表 |

产物：`work/menu/videoquality_map.tsv`（191 行，含 code / NetType:index / 是否仅 X）、
`work/menu/psm_vq_records.txt`（11 条 psm 值列表原文：10 条 videoquality + 1 条 videoquality_filter）、`work/menu/norm.diff`、`work/menu/psm_formats_all.txt`。
