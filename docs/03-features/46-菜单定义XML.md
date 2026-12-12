# 46 · 相机菜单全定义（`MC8223X_allmenu.xml`）

> 建立日期：2026-11-28　|　证据等级：**A**（从 rfs1 解出原始文件）
> 文件：`artifacts/menuxml_S5M2.xml`（436 KB）· `artifacts/menuxml_old.xml`（395 KB，老机型）

---

## 一、来源

```
rfs1（slram0 @ 0x4_012A_0000）squashfs
  → inode #286 = MC8223X_allmenu.xml (455,470 B)
  → blocks_start=380339, 6 个数据块（LZO）
  → 本地 lzo1x_decompress_safe 还原
```

## 二、文件概况

```xml
<menuset model="S5M2X" version="2.0" date="20240930">
```

- **1,140 个 `<item>`**
- **1,053 个带命令**，全部是 `cmd_mode="setsetting"`
- **42 种 `cmd_type`**

item 的完整结构：

```xml
<item id="menu_item_id_v_quality_mp4lite_30p_50mbps_3_8k_10bit"
      title_id="title_v_quality_mp4lite_30p_50mbps_3_8k_10bit_q"
      img="mnu_mp4l_3_8k_50m_30p_10bit" img_type="svg"
      cmd_mode="setsetting" cmd_type="videoquality"
      cmd_value="mp4lite_30p_50mbps_3_8k_10bit">
```

⇒ **界面 → 命令的映射就是 `cmd_value`**；显示图标来自 `img`（SVG 资源）。

> 这解释了 docs/45 的三个负结果：改 `psm` 的 `.rodata` 字符串不影响界面，
> 因为界面用的是**解析后的 XML**（`cmd_value` 和 `img`），那串 .rodata 只被 `sprintf` 用于日志/另一条路径。

## 三、`cmd_type` 全表（前 20）

| 类型 | 项数 |
|---|---|
| `videoquality` | 382 |
| `photostyle` | 96 |
| `drivemode` | 64 |
| `sensitivity_db` | 55 |
| `iso` | 50 |
| `pictsize` | 46 |
| `shtrspeed_angle` | 44 |
| `whitebalance` | 32 |
| `exposure` | 31 |
| `videoquality_filter` | 29 |
| `recmode` | 28 |
| `aspectratio` / `af_auto_parts` / `slow_quick` / `bracket_*` … | … |
| **`videoformat`** | **4**（mp4lite / mp4 / mov / prores）|

## 四、格式宇宙的交叉核对

| 来源 | 唯一格式名 |
|---|---|
| 菜单 XML（`cmd_type="videoquality"`）| **191** |
| `psm` 格式表（docs/44）| **179** |
| **两边都有** | **179** |
| XML 有、表里没有 | **12**（全部是 `hdmi_raw_mov_*`，HDMI RAW 输出）|
| 表里有、XML 没有 | **0** |

⇒ 两个来源高度一致，**不存在"XML 藏着、表里没有"的隐藏格式**。

## 五、MP4 Lite 的三重确认

| 来源 | 结论 |
|---|---|
| `psm` 格式表 | `mp4lite_*` 只有 25p / 30p 四条（含 4:3）|
| 菜单 XML | `cmd_value="mp4lite_*"` 只有 25p / 30p |
| 相机界面 | 只显示 30p |

⇒ **固件里不存在 MP4 Lite 60p**，这一点已经是三路独立印证。

## 六、没有隐藏菜单

搜索 `service` / `debug` / `diag` / `dump` / `test` / `factory` / `engineering`：
**全部 0 命中**。菜单里没有工程/调试入口。

（`videoquality_filter` 是**界面筛选器**，按 `framerate`/`pictsize` 过滤列表，不是"启用白名单"。）

## 七、现有的 60p 格式（供对比）

```
mp4_60p_100mbps_4k_10bit          ← MP4 侧最低码率的 4K60
mp4_60p_28mbps                     ← 非 4K
mov_60p_200mbps_4k_10bit
mov_60p_200mbps_4k_422_10bit
mov_60p_600mbps_4k_422_10bit
mov_60p_100mbps_10bit
…
```

⇒ 4K60 是有的，只是**没有 Lite 容器 + 50 Mbps 这个组合**。
