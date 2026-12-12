# 30 · 从 LUMIX Flow APK 还原松下厂商 PTP 协议

> 建立日期：2026-11-23　|　证据等级：**A**（APK 反编译原文）
> 来源：`Panasonic LUMIX Flow_1.7.0.apk`（二代机通用 app，S9/S5M2 同用），jadx 反编译 19,058 个类。
> 关键类：`defpackage/lw1.java`（opcode 枚举）、`defpackage/j23.java`（USB 会话）、`defpackage/ir.java`、`defpackage/ba1.java`（Set 载荷构造）。

---

## 一、完整厂商 opcode 表（`lw1` 枚举原文）

Java 里用负数表示 0x9xxx（补码），换算后的全表：

| opcode | 名称 | 说明 |
|---|---|---|
| **0x9102** | `LuxOpenSession` | **开厂商会话**（参数 `0x00010001` + 一个空数据阶段） |
| **0x9103** | `LuxCloseSession` | 关厂商会话（无参数） |
| 0x9104 | `LuxGetDevieID` | 读设备 ID（40 B） |
| 0x9105 | `LuxGetTagListInfoSize` | tag 列表大小 |
| 0x9106 | `LuxGetTagListInfo` | tag 列表 |
| 0x9107 | `LuxGetCapabilityInfoSize` | 能力信息大小 |
| 0x9108 | `LuxGetCapabilityInfo` | 能力信息 |
| 0x9109 | `LuxGetPramNum` | 参数数量 |
| 0x910A | `LuxGetPramInfoEx` | 读参数 |
| **0x910B** | **`LuxSetParamInfoEx`** | **写参数** |
| 0x910C | `LuxExePramInfoEx` | 执行参数 |
| 0x9110 | `LuxGetObjectInfo` | 对象信息 |
| 0x9111 | `LuxGetObject` | 取对象 |
| 0x9112 | `LuxGetPartialObject` | 分段取对象 |
| 0x9113 | `LuxSkipObjectTransfer` | 跳过传输 |
| 0x9116 | `LuxSetEventTypeFromCamera` | 设置事件类型 |
| 0x9401 | `LuxGetAFInfo` | AF 信息 |
| 0x9402 | `LuxGetRecInfo` | 录制信息 |
| **0x9403** | **`LuxSetRecInfo`** | **写录制信息** |
| 0x9404 | `LuxCtrlRecRelease` | 快门 |
| 0x9405 | `LuxCtrlRecAFAE` | AF/AE |
| 0x9406 | `LuxCtrlSetup` | |
| 0x9407 | `LuxCtrl4KRec` | |
| **0x9408** | **`LuxGetMovieInfo`** | **读影片配置（我们一直在用的）** |
| **0x9409** | **`LuxSetMovieInfo`** | **写影片配置** |
| 0x940A | `LuxGetSetupInfo` | |
| 0x940B | `LuxSetSetupInfo` | 写 setup |
| 0x940C | `LuxCtrlMovieRec` | 录像控制 |
| 0x940D | `LuxCtrlPower` | |
| 0x940E | `LuxCtrlPlaySingle` | |
| 0x940F | `LuxCtrlPlayOther` | |
| 0x9410 | `LuxCtrlRecOther` | |
| 0x9411 | `LuxSendGPSData` | |
| 0x9412 | `LuxCtrlLiveView` | |
| 0x9413 | `LuxCtrlGet4KPhotoPict` | |
| 0x9414 | `LuxGetPramInfo` | |
| 0x9415 | `LuxSetPramInfo` | 写参数（旧版） |
| 0x9416 | `LuxExePramInfo` | |
| 0x9421 | `LuxExportConfigFile` | 导出配置文件 |
| **0x9422** | **`LuxImportConfigFile`** | **导入配置文件** |
| 0x9423 | `LuxSaveConfigFile` | 保存配置文件 |
| 0x9706 | `LuxGetLiveViewData` | |
| 0x9707 | `LuxGetStreamFrameData` | |
| 0x9901 | `LuxGetFlowMovRecInfo` | Flow 专用 |
| 0x9902 | `LuxSetXmlData` | |
| 0x9903 | `LuxEndOfSendData` | |
| 0x9904 | `LuxSendXmlData` | |
| 0x9905 | `LuxFlowCtrlMoviePlay` | |
| 0x9906 | `LuxFlowGetMoviePlayData` | |
| 0x9907 | `LuxFlowGetMoviePlayAudioData` | |

⚠️ 相机在 `GetDeviceInfo` 里只**广播** 4 个（`0x9102/0x9103/0x9104/0x9114`），
但**未广播 ≠ 未实现**——`0x9408` 就从未广播却一直可用（这解释了 docs/25 的疑点）。

## 二、会话流程（`j23.h` 原文还原）

```
1) Command: opcode=0x9102, param=[0x00010001], tid++
2) Data:    空数据容器（长度=端点最大包长）
3) 读响应
```

之后所有厂商命令都在这个会话里。`0x9103`（无参数）关闭。

## 三、读命令的应答格式

`LuxGetMovieInfo(0x9408)` 参数是**属性 ID**，应答是一个 TLV 集合（tag = 属性 ID）：

| 属性 ID | 名称（来自 `el1` 枚举 / 实测） | 实测内容 |
|---|---|---|
| `0x06000010` | `GetAll` | 完整配置 TLV（38 条质量表等） |
| `0x06000011` | `MicrophoneLevel` | 2 B |
| `0x06000012` | `Microphone4CH` | 2 B |
| `0x06000013` | （未命名） | 实测 `0x01FF`，疑为**当前画质选择** |
| `0x06000014` | （未命名） | 格式维度（3=非 Lite，7=MP4(Lite)） |
| `0x0600001A` | 质量表 | count/stride/cur + N×18 B |

## 四、写命令的载荷格式（`ir.java` / `ba1.java` 原文还原）

```
Command: opcode=0x9403, param=[propertyId], tid++
Data:    propertyId(u32) | length(u32) | value(length 字节)
```

例（`ir.java` 里设置 LUT 辅助）：
```
cmd.a(4); cmd.j(Command); cmd.i(LuxSetRecInfo); cmd.f(propertyId)
data.a(10); data.j(Data); data.d=LuxSetRecInfo
data.f(propertyId); data.f(2); data.e((short)value)
```

⇒ **这是官方 App 用来改相机设置的真实写入通道**，此前本仓库完全不知道它存在。

## 五、对目标的直接意义

1. **"能不能写设置"这个问题解决了**：`0x9403` / `0x9409` / `0x910B` 都是写命令，格式已知；
2. **可用来验证"假设 A"**：把 `0x06000013`（当前画质）设成表里其它 qid，看相机是否接受；
3. **配置导入通道**（`0x9422`）还没研究，它可能接受一个结构化配置文件——是另一条值得看的写路径；
4. ⚠️ 但**这些都不改固件**：质量表里没有 4K59.94@50M 这条记录这一事实（docs/28）不变，
   写通道只能选"表里已有的档位"。要真正解锁，仍需固件层改动。

## 五点五、真机实测：LUMIX Flow 模式（PID `0x2384`）

### 会话与读写通道

| 操作 | 结果 |
|---|---|
| `0x9102(0x00010001)` + 空数据阶段 | ✅ OK（厂商会话打开） |
| `0x9104` LuxGetDevieID | ✅ 40 B（恒定，与 Tether 模式一致） |
| `GetMovieInfo(pid)` `0x9408` | ✅ OK，返回 `pid(u32)+len(u32)+value` |
| `GetRecInfo(pid)` `0x9402` | ✅ OK（同一格式，部分属性可用） |
| **`SetRecInfo(pid,value)` `0x9403`** | ✅ **实测写入成功**（见下） |
| `SetMovieInfo` `0x9409` / `SetSetupInfo` `0x940B` | ❌ 影片属性一律 `0x201D` |

### 唯一成功的写入（证明通道真实存在）

```
SetRecInfo(0x02000211 FrameDisplaySetting, 1) → OK
  → 相机屏幕立即叠加宽幅构图框（LUMIX Flow 的 frame guide）
SetRecInfo(0x02000211, 0) → OK   （已还原）
GetRecInfo(0x02000211) → 11020002 02000000 0000   （值=0，确认恢复）
```

⇒ `0x9403` 对 **LUMIX Flow 自有属性组（`sk1` = `0x020002xx`）可写**，
对**影片属性组（`fl1` = `0x060000xx`）只读**。

### MP4(Lite) 状态下的影片属性全表（真机逐项读取）

| 属性 ID | 名称 | 值 | 说明 |
|---|---|---|---|
| `0x06000010` | GetAll | 126 B | 上述属性的合并 TLV |
| `0x06000011` | CreativeVideoMode | 3 | |
| `0x06000012` | HDMIConversionSetting | 2 | |
| **`0x06000013`** | **QualityVideo** | **`0x0347`(839)** | 当前画质 |
| **`0x06000014`** | **VideoRecordingSetting** | **`0x0007`** | **格式 = MP4(Lite)** |
| `0x06000015` | EXTelesconSetting | 0 | |
| `0x06000016/17/18` | Brightness/ElectronicCorrection/RecordingAndPhoto | — | `0x2002`（此状态下不提供） |
| `0x06000019` | VideoQualityDetail | 14 B | |
| **`0x0600001A`** | **VideoQualityList** | **count=1, stride=18, cur=`0x0347`** | 唯一记录：`839 / 29.97p / res 0x1D / 50 Mbps` |
| `0x0600001B` | SSGainSetting | 1 | |
| `0x0600001E` | HDMIRawOutput | 0 | |
| `0x0600001F` | VFRSettings | 0 | |

### 结论（对 MP4 Lite 4K60 目标）

- 厂商协议**不能**改画质/录制格式（只读）；
- Lite 表确实只有 1 条 3.8K30/50M（与 docs/28 的 Tether 采集一致，此处用更干净的逐属性读复核）；
- 因此"用 App 的协议去解锁 4K60 Lite"**此路不通**；
- 但这条通道对**其它**目标（读取相机全部状态、写 LUMIX Flow 显示设置）是有效的，值得保留。

## 六、复现要点

- APK：`Panasonic LUMIX Flow_1.7.0.apk`（127 MB，4 个 dex，jadx 可解）
- 关键文件：
  - `defpackage/lw1.java` — opcode 全表
  - `defpackage/j23.java` — USB 会话（`openLumixSession`）
  - `defpackage/ir.java`、`ba1.java` — Set 载荷
  - `defpackage/el1.java` — movie info 属性 ID
  - `defpackage/sk1.java` — LUMIX Flow 专用属性（取景框/LUT）
