# 31 · 从 LUMIX Tether 逆向 USB 固件更新协议

> 建立日期：2026-11-24　|　证据等级：**A**（官方桌面版二进制反汇编）
> 来源：`LUMIXTether_v2_11.pkg`（macOS，74.7 MB）→ `LUMIX Tether.app/Contents/Frameworks/libLmxptpif.dylib`（6.6 MB，x86_64+arm64 通用）

---

## 一、结论：存在完整的 USB 固件更新通道

Tether 通过 USB 把 `.upd` 文件直接发给相机。关键函数：

| 符号 | 地址（arm64） | 作用 |
|---|---|---|
| `LMX_func_api_FirmwareUpdate_Th` | `0x4608c` | 总编排：读文件 → 请求 → 发送 → 等完成 |
| `Myapp_func_FWUP_ThreadProc` | `0x45fe0` | 线程入口（调用上一个） |
| `Lmx_func_api_fwup_Check_FileType_from_FilePath` | `0x46730` | **检查文件头是否为 `UPD`**（`0x55 0x50 0x44`） |
| `Lmx_func_api_fwup_Get_FileData_FileSize` | `0x468dc` | 只做 open/stat/read——**不验签** |
| `Lmx_func_api_fwup_Send_FWUP_Data` | `0x46cf0` | 分块发送 |
| `Lmx_lib_ptpif_LmxExt_Send_Data_Info` | `0x471f4` | 发数据信息 |
| `Lmx_lib_ptpif_LmxExt_Send_Data` | `0x473fc` | 发数据块 |
| `Lmx_lib_ptpif_LmxExt_Get_Event_Info` | `0x46f0c` | 轮询事件 |
| `Lmx_lib_ptpif_LmxExt_Setup_Ctrl` | `0x3c7f8` | 发 setup 控制 |

## 二、协议流程（从反汇编还原）

```
1) 0x9406 LuxCtrlSetup
     setup 结构体：
       +0  u32  0x00090013     ← FWUP 请求 ID
       +4  u16  1              ← 后续参数个数
       +8  u32  文件大小
2) 等待 FWUP_READY 事件
3) 循环发送：
     0x9606 Send_Data_Info   {地址/偏移, 传输长度, 数据类型}
     0x9607 Send_Data        数据块（每块 0x7D000 = 512,000 字节）
4) 等待 FWUP_PROGRESS 3（UPDATE）→ 4（CMP/RESET）
```

事件码：`LMX_DEF_PTP_EVENTCODE_EXT_LMX_FWUP_PROGRESS`（tag `0x00410015`）。

## 三、对"改机"目标的意义

| 事实 | 含义 |
|---|---|
| Tether **不做验签**（只检查 `UPD` 魔数 + 读文件） | 校验完全在相机侧 |
| 通道走的是 `0x9406` + `0x9606/0x9607`，都可以用我们的 PTP 工具复现 | 可以自己发任意 `.upd` 给相机 |
| 与 SD 卡更新是**两条独立路径** | 相机对 USB 路径的校验策略未必与 SD 路径相同 |

⇒ **决定性问题**：相机在 USB 固件更新路径上是否同样强制 ECDSA 验签？
- 若**不强制** → 可直接刷入改过的固件（EOSHD 那条路）
- 若强制 → 回到原结论

## 四、验证方案（按风险递增）

| 步骤 | 内容 | 风险 |
|---|---|---|
| 1 | 只发 `0x9406` 请求（不带数据），看相机是否进入 FWUP 模式、返回什么事件 | 低（超时应可恢复） |
| 2 | 用**官方原版** `.upd` 走完整 USB 更新 | 中（等于做一次正常固件更新） |
| 3 | 用**改过的** `.upd`（目录改一处、version 抬 1、CRC 重算） | 中（若被接受则目标达成；若拒绝应无副作用） |

⚠️ 步骤 2/3 必须在传输完整时进行——**中途断电/断线有变砖风险**。

## 四点五、真机实验：`0x9406` 请求（2026-11-24 00:05）

在 Tether 模式（PID `0x2382`）下，开 PTP 会话 + `0x9102` 厂商会话后，尝试 7 种 `0x9406` 帧格式：

| 帧格式 | 响应 | 事件（EP `0x82`） |
|---|---|---|
| `param=setupId, data=size(4B)` | `0x2002 GeneralError` | `0xc107` 参数 `0x12000020` |
| `param=setupId,1, data=size` | `0x2002` | `0xc107` `0x12000020` |
| `param=setupId, data=count+size` | `0x2002` | `0xc104` `0x1000c015` |
| LMX 包（+0 opcode/+0x0A setup/+0x0E params/+0x1E count+1） | `0x2002` | `0xc107` `0x12000020` |
| LMX 包 + `param=setup` | `0x2002` | `0xc104` `0x1000c015` |
| LMX 包 + `param=setup,2` | `0x2002` | `0xc107` `0x12000020` |
| `struct{setup,1,0,size}` | `0x2002` | `0xc107` `0x12000020` |

**判读**：
- 相机**能解析** `0x9406`（每次都回厂商事件，不是超时/无响应），但**拒绝执行**；
- 事件码 `0xc107`/`0xc104` 是厂商事件（`GetDeviceInfo` 里广播的 `c1xx` 系列），语义未解；
- 说明还差一个前置条件或帧字段——最可能是 `Lmx_lib_wpdif_SendCommand` 在包外还有一层封装（需继续反汇编该函数），或者相机要求先进入某个 update 上下文。

**下一步**：反汇编 `Lmx_lib_wpdif_SendCommand`（PTP_VENDOR_DATA_IN/OUT 结构），还原最外层容器格式。

## 五、复现要点

```bash
# 解包
pkgutil --expand-full LUMIXTether_v2_11.pkg out/
# 库位置
out/LUMIXTether.pkg/Payload/LUMIX Tether.app/Contents/Frameworks/libLmxptpif.dylib
# 反汇编（arm64）
otool -arch arm64 -tv Frameworks/libLmxptpif.dylib > dis.txt
```
