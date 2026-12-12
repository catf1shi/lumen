# 106 · MP4 Lite / APS-C / 4K 59.94p / 50Mbps 落地记录

> 目标：在 S5M2 上让「MP4(Lite)」提供 **APS-C 4K 59.94p** 档位。
> 方法：直接改 NAND 后 `--boot-from-nand` 启动，不经过卡升级流程。
> 历史脚本：`tools/make_lite4k60.py`（历史 L1 静态补丁已移出仓库，现行 L3 实现见 [lite60_plugin.c](../../mods/plugins/mp4lite_4k60/lite60_plugin.c)）

---

## 一、成品状态（已在模拟器截图验证）

菜单路径：`视频 → 图像格式 → 录制文件格式 = MP4(Lite) → 录制质量`

| 项 | 结果 |
|---|---|
| 磁贴 | `4K / 10bit / 100M / 60p` |
| 长说明 | `MP4, APS-C`<br>`3840x2160(16:9),59.94p`<br>`420/10bit/LongGOP,AAC`<br>`50Mbps` |
| 图像区域 | APS-C（数值行第 3 字段 = `5`，原生 APS-C 模式） |

证据：[`docs/evidence/mp4lite-4k60/quality-page-4k60-apsc.png`](../evidence/mp4lite-4k60/quality-page-4k60-apsc.png)、
[`format-page-tile-4k60.png`](../evidence/mp4lite-4k60/format-page-tile-4k60.png)

> **已知遗留**：磁贴左下角显示 `100M`，而实际码率与长说明都是 `50Mbps`。
> 原因见第四节——磁贴是矢量图元，复用了现有 `4K/10bit/100M/60p` 那一块。

---

## 二、改了哪四处

| # | 组件 | 偏移 | 原值 → 新值 | 作用 |
|---|---|---|---|---|
| 1 | `program` | `0x12CF10` | `1f8 b b 3 1 32 …` → `1f8 b 5 7 1 32 …` | 数值行：区域 3.8K全幅→4K APS-C、帧率 29.97→59.94 |
| 2 | `program` | `0x12CF38` | `1f9 b b 2 …` → `1f9 b 5 7 1 32 …` | 同上的备用行（25p 槽） |
| 3 | `postboot1_r#7` | `0x3B51B8` | `01f8 459a 459a` → `01f8 3c26 3c26` | 磁贴资源 → 4K60 图元 |
| 4 | `postboot1_r#7` | `0x3B7E60` | `01f8 237f 237f` → `01f8 1ba1 1ba1` | 长说明 → `3840x2160(16:9),59.94p` |
| 5 | `postboot1_r#7` | `0x3B7388` | `01f8 1771 1771` → `01f8 176f 176f` | 帧率标签 → `59.94p` |

数值行字段含义（已由实验确认）：

```
[key, class, area, fps, ?, bitrate(Mbps), ?, ?, ?, ?]
  class: b = MP4 Lite（原厂判据要求 == 0x0B）
  area : b = 3.8K 全画幅（跟随"视频图像区域"设置）
         5 = 4K APS-C（原生 APS-C 模式）
         4 = FHD
  fps  : 2=25  3=29.97  7=59.94
  bitrate: 0x32=50  0x64=100  0xc8=200
```

S9 V2.1 的同表对照（`work/s9/program.bin` `0x1340A8` 起）：

```
232 b b 3 1 32 …   Lite 3.8K 29.97p（全幅）
23d b 5 7 1 32 …   Lite 4K 59.94p（APS-C）   ← 我们抄的就是这一行
23f b 4 b 1 18 …   Lite FHD 119.88p 24M
```

---

## 三、直接启动验证的做法

```bash
# 1) 生成改动
python3 tools/make_lite4k60.py

# 2) 打包
python3 tools/build_package.py --stock firmware/S5m2_V37.bin \
    --out work/build/pkg-lite4k60.bin --version 0x0380 --eep-fix-policy 1 \
    --key <payload-key> \
    --replace program=work/build/program-lite4k60.bin \
    --replace "postboot1_r#7=work/build/postboot1-lite4k60.enc"

# 3) 注入 NAND（自校准，按内容定位每个分区）
python3 tools/nand_inject.py --base <已装好的NAND> --ref <产生它的那个包> \
    --package work/build/pkg-lite4k60.bin --key <payload-key> \
    --out work/build/nand-lite4k60.raw --only program,postboot1_r

# 4) 直接启动
./s5m2-emulator/emulator/run.sh --camera-ui --display cocoa \
    --nand-raw work/build/nand-lite4k60.raw --boot-from-nand --nand-writeback
```

### NAND 注入的落点规律（已核对到 100%）

```
flash 上每个分区 = [16 字节载入头] + 明文[0x210:]
  有载入地址的分区，头是 "LOAD" + 0 + u64 addr
  没有的，头是 16 个零
```

早期"一改 `postboot1_r` 就黑屏"全部是这个 16 字节错位造成的，不是校验。
`tools/nand_inject.py` 现在用参考包按内容反推每个分区的 flash 起点，写入时保留原载入头。

---

## 四、为什么磁贴的码率格子还是 100M

磁贴四格**不是文字**，是矢量图形对象：

```
07:0x3B51B8  {u16 key, u16 资源A, u16 资源B, u16 0}
   → 资源号经 26 组件查表 → 图形号 → 27 组件的矢量对象（路径命令 + 坐标）
```

| 键 | 资源 | 图形 | 渲染结果 |
|---|---|---|---|
| `01F8`（Lite 30p 原配） | `459A` | `2832` | `3.8K / 10bit / 50M / 30p` |
| `017C`（4K60 100M） | `3C26` | `1AB4` | `4K / 10bit / 100M / 60p` |

我们把 Lite 指向了 `3C26`，所以 `4K/10bit/60p` 都对，只有码率格沿用 `100M`。
要彻底修好需要**新造一块 `4K/10bit/50M/60p` 的矢量图元**（把 `1AB4` 的左下轮廓换成
`2832` 的 `50M`），涉及 `27` 组件的命令/坐标数组搬移，尚未做。

---

## 五、想做「两条」（保留 3.8K30p + 新增 4K60）还差什么

列表来源已确认为 `program:0x0DAEB8`（59.94Hz 子表，16 字节/项，`FFFF` 终止）。
目前用「把 `81F8` 这一格改成 `01F9`」腾出过第二个位置，条目能显示但**灰色不可选**。

codex 定位到判据在 RTOS 载荷（`compress_pr` 解压后）：

```
59.94Hz 允许成员表 @ 解压偏移 0x1D210E0，共 166 项，终止符 FFFF 在 0x1D2122C
该表里没有 01F9 → 该项被判为不可用
```

补一条即 `0x1D2122C: FF FF 00 00 → F9 01 FF FF`，但：

- 该块是 LZ4 压缩（`compress_pr` 分区 `0xA00` 起，长度 `0xE176AD`）
- 用 LZ4 HC 最高级别重压缩后是 **`0xE176AF`，比原块大 2 字节**，塞不回固定长度
- 想"就地改压缩流"也不行：这 4 字节在流里是 **back-reference（匹配段）**，不是字面量

**结论**：要做出第二条，必须换掉这块的压缩路径（例如让 RTOS 按新长度解压，
或改用能压得更小的编码器），否则只能在「只有一条 4K60」与「两条但第二条不可选」之间选。

---

## 六、当前产物

| 文件 | 说明 |
|---|---|
| `work/build/pkg-lite4k60.bin` | 可刷入的完整包（CRC 自洽，版本 `0x0380`，`policy=1`） |
| `work/build/nand-lite4k60.raw` | 可直接 `--boot-from-nand` 的 NAND |
| `work/build/program-lite4k60.bin` | 改好的 program 明文 |
| `work/build/postboot1-lite4k60.enc` | 改好的 `postboot1_r#7` 密文 |
