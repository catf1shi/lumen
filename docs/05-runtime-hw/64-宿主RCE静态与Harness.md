# 64 · 宿主进程 RCE：静态 map 与 PTP raw harness

> 建立日期：2026-11-29　|　范围：**离线静态 + harness 离线测试**，未打开相机
> 目标：在 `ptpip` / `usbd` / `ua` 中找解析 bug，拿 root PC，调用 `system` / `pvc_mem_open` / `pvc_exmem_cache_flush_dcache`
> 结论：**harness 就绪（14 个 fake 测试）；静态显眼点已排除；PTP 解析器尚未定位；未上机。**

---

## 一、目标排序

| 目标 | 大小 | 外部输入 | 关键导入 | 评价 |
|---|---:|---|---|---|
| **`usbd`** | 44,096 B | USB 控制/描述符/PTP 转发 | **`system`**、`strcpy`、`memcpy`、`pvc_mem_open`、`pvc_mmap` | 首选；但显眼点多为静态 |
| **`ptpip`** | 39,536 B | PTP 容器/厂商 opcode | `pvc_exmem_cache_flush_dcache`、`pvc_mem_open`、`strcpy`、`memcpy` | 次选；拿到后直接有 cache flush |
| **`ua`/`ua_p2`** | 39/62 KB | mass-storage SCSI CDB | `DFSLib_DeviceSectorWrite`、`memcpy` | 切存储模式后可打 |
| `psm`/`picm` | 692/64 KB | HTTP/XML/expat | 物理内存、curl | 靠后；崩了可能卡 UI |

`ptpip`/`usbd` 都是 **非 PIE `ET_EXEC`（基址 `0x400000`）、partial RELRO（GOT 可写）**：

```text
ptpip: type=ET_EXEC entry=0x4017c0  RELRO 0x418ca8 filesz 0x358（非 BIND_NOW）
usbd : 44 KB，导入 system / strcpy / memcpy / malloc / pvc_mem_open
```

⇒ 一旦拿到写原语/控 LR，函数地址固定，GOT 可做 write-what-where。

---

## 二、静态 map：显眼点已被排除

### 2.1 `ptpip`

| 地址 | 内容 | 判断 |
|---|---|---|
| `0x4012d4` | `strcpy` | **启动时 argv/路径**，不是 PTP 输入 |
| `0x405c00–0x405e54` | `recv` 512 B + `malloc(0xD4/0x18/0x10)` + 固定 `memcpy` | **内部 IPC 命令分发**（命令类型 0..0x1A），不是 PTP 容器 |
| `0x406ae4/0x406b3c` | `memcpy(..., 0xD4)` | 固定长度表项复制 |
| `0x405c70/0x405d5c/...` | `malloc` 常量大小 | 固定内部结构，不是长度字段 |

⇒ `ptpip` 的 PTP 容器解析器**不在这些显眼调用点**；需要递归 xref。

### 2.2 `usbd`

| 地址 | 内容 | 判断 |
|---|---|---|
| `0x402124` / `0x402130` | `system` + 栈上 0x18 B 静态串 / `.rodata` | **静态命令**，参数不来自输入 |
| `0x4022c0` | `strcpy` 到 `x29+0x80 + index*32` | 描述符字符串构造，源为静态表 |
| `0x4023e4` | `system` + `snprintf` 栈缓冲 | 静态描述符/命令 |
| `0x402ca8` | `system` + `sprintf(.rodata)` | 静态 |
| `0x4044f0/0x404544` | `system(.rodata)` | 静态 |
| 31 个 `memcpy` | 绝大多数 `mov x2,#0x78` | 120 B 内部状态复制，不是输入长度 |

⇒ `usbd` 的 `system`/`strcpy` **不是外部输入入口**；PTP 数据可能只是转发。

### 2.3 下一步静态

需要从“读 PTP 12 字节头（`length/type/code/tid`）”的位置反向找：

- `ptpip` 里谁 `recv`/`read` 后解析 `length`，再 `malloc`/`memcpy`；
- `usbd` 里谁把 USB bulk 数据交给 `ptpip`，是否有自己的长度检查；
- 厂商 opcode dispatch 表（`0x9408` 等常量、`br`/`blr`/跳表）；
- 递归反汇编（Ghidra）从 `main`、`recv`、`read`、`usb` 事件入口出发，而不是线性 grep；
- **已定位**：`ptpip 0x402b30` 解析 PTP 头，`0x402b84 subs w2,w2,#0xc` 缺少 `length>=12` 下界；`0x401b28` 是分发入口。

---

## 三、`tools/ptp_fuzz.py`（harness）

### 3.1 能力

- **raw PTP**：`build_container(code, params, data, declared_len, ctype)`；可伪造容器声明长度与 data phase；
- **transaction**：command + 可选 data phase（同一 tid）+ 读 response/data；
- **liveness**：每次后发 `0x1001`，超时/短帧即判死；
- **control**：raw `libusb_control_transfer`（打 `usbd` 描述符/控制面）；
- **默认只读**：`0x1001/0x9408/0x9402/0x9104/0x9106/0x9108/0x910A`；
- 写/设置类 `0x9403/0x9409/0x910B/0x9422/0x9902/0x9904` 必须 `--allow-write`；
- 无自动重试；liveness 失败保存 case 并停止；
- `--dry-run` 不打开设备。

### 3.2 离线测试

```bash
python3 tools/test_ptp_fuzz.py -v
# Ran 14 tests ... OK
```

覆盖：命令/data 头、声明长度覆盖、cmd/data 同 tid、data+response 读取、短读、liveness true/false、默认只读 opcode、长度/参数/data 变异、max_cases、dry-run 不开设备、无 `--device` 拒绝、写 opcode 无 `--allow-write` 拒绝、control dry-run。

### 3.3 用法

```bash
# 离线看用例，不打开设备
python3 tools/ptp_fuzz.py --dry-run fuzz --opcodes 0x1001

# 上机（需正常 PTP 模式 04DA:2382）
python3 tools/ptp_fuzz.py --device smoke
python3 tools/ptp_fuzz.py --device --out work/ptp_fuzz.jsonl fuzz
python3 tools/ptp_fuzz.py --device --allow-write --opcodes 0x9422 fuzz
```

---

## 四、上机前需要什么

1. 相机从服务模式 `04DA:2370` 切到**正常 PTP 模式 `04DA:2382`**（USB 连接设为 PTP/PC(Tether)）；
2. 先 `smoke`：`0x1001` + `0x9408[0x06000010]` 必须正常；
3. 再只读长度变异；liveness 失败立即停，保存 case；
4. 不碰 `0x9403/0x9409/0x910B`，直到解析器 map 清楚；
5. 崩了走 USB 掉线/重启；不写 flash/EEPROM。

---

## 五、当前状态

| 项 | 状态 |
|---|---|
| `ptpip`/`usbd` 基础信息 | 已确认（非 PIE、partial RELRO、导入） |
| 显眼 `strcpy`/`system` | 已排除（静态/内部 IPC） |
| PTP 解析器定位 | **未完成**；需递归 xref |
| harness + fake 测试 | **PASS（14）** |
| 真机 smoke | **PASS**（需先 `0x1002 OpenSession`） |
| 真机 fuzz | **首个异常**：`declared_len=0` → liveness false |
| exploit | 未开始 |

---

## 六、首次真机结果（2026-11-29）

### 6.1 smoke

```text
0x1002 OpenSession(1)      rc=0x2001
0x1001 GetDeviceInfo       rc=0x2001
0x9408[0x06000010]         rc=0x2001  data=134 B
```

注意：`0x9408` 之前**必须** `0x1002 OpenSession(1)`；否则返回 `0x2003 SessionNotOpen`。`ptp_quality.py` 的注释说“OpenSession 失败可忽略”，但实际不能省。

### 6.2 第一个异常

有界 5 例，只读 opcode `0x1001`：

| # | case | 结果 |
|---|---|---|
| 0 | valid | `rc=0x2001`，data 233 B，live=true |
| 1 | `declared_len=0` | `rc=None`，**live=false** |

输入 12 B：

```text
00 00 00 00 01 00 01 10 01 00 00 00
length=0     type=1  code=0x1001  tid=1
```

解释（待复核）：

- `length=0 < 12` 是非法容器；解析器可能做 `length - 12` 下溢，或阻塞等待“0 字节 data”，导致 PTP 线程挂起/失联；
- 至少是 **DoS/挂起**；是否 crash、是否可控，需恢复后复现并观察 USB 是否重枚举；
- 只读 opcode，没有写设置；相机 UI 可能仍正常，但 PTP 路径不可用。

### 6.2.1 复现与分类（2026-11-29 13:28）

恢复后 smoke 全通，再单发一次：

| 步骤 | 结果 |
|---|---|
| valid `0x1001` | `rc=0x2001`，data 233 B，live=true |
| `declared_len=0` | `rc=None`，**live=false** |
| 2 s 后枚举 | **`04DA:2382` 仍在**（PID/bcdDevice/bNumConfigurations 不变）|
| 再 smoke | `bulk OUT rc=-7`（libusb **TIMEOUT**）|

解释：

- USB gadget/`usbd` 还活着（设备仍枚举）；
- **PTP 服务（`ptpip` 线程）已崩溃或挂死**，OUT 端点不再被读；
- 这是 **协议层 DoS**；是否 segfault/可控，需静态定位后才能判断；
- 没有写设置/flash/EEPROM。

复现记录：`work/ptp_fuzz_repro.jsonl`；输入 12 B：`00 00 00 00 01 00 01 10 01 00 00 00`。

### 6.2.2 静态定位（`ptpip 0x402b30`）

```asm
402b80: b9400022      ldr  w2, [x1]          ; length
402b84: 71003042      subs w2, w2, #0xc      ; length - 12
402b88: 54000260      b.eq 0x402bd4
402b8c: b9400c23      ldr  w3, [x1, #0xc]    ; param1
402b90: 7100105f      cmp  w2, #4
402b94: b9002fa3      str  w3, [x29, #0x2c]
402b98: 540000e9      b.ls 0x402bb4
402b9c: b9401023      ldr  w3, [x1, #0x10]   ; param2
...
402bb4: 7100305f      cmp  w2, #0xc
...
402bd4: 97fffbd5      bl   0x401b28           ; dispatch
```

- **没有 `length >= 12` 下界检查**；`length=0` → `w2=0xFFFFFFF4`，`b.eq` 不成立，继续读 `[x1,#0xc..0x1c]` 四个 param；
- 解析结果放在 `x29+0x20`（code/tid/4 params），`bl 0x401b28` 分发；
- `x1 = [x19]`，需确认它是不是 512 B `recv` 缓冲：如果是，0x20 B 读取仍在缓冲内，**不一定**是内存破坏；挂起更可能在下游 `read`/dispatch；
- 重插 USB 后 PTP 恢复、smoke 全通 ⇒ **每连接 DoS**，不是 USB/整机崩溃；
- 下一步：确认 `x1` 缓冲大小、`0x401b28` 的 opcode handler、以及 `length-12` 是否被下游用作 `read`/`memcpy` 长度。

### 6.2.3 DoS 解释与数据路径候选

**`length=0` 的 DoS 位置**：`0x404E08`（发送状态）里：

```asm
404ea8: ldr  w19, [x20, #0x8]
404eac: sub  w19, w19, #0xc    ; length - 12
...
404ed0: ldr  w0, [x20]
404ed4: mov  x2, #0x1
404ed8: mov  x1, x21
404edc: bl   read@plt          ; 1 字节读
404ec8: subs w19, w19, #0x1
404ecc: b.eq ...
```

`length=0` → `w19=0xFFFFFFF4`，循环 40 亿次 1 字节 `read` → 挂死；**不是内存破坏**。

**更值得追的数据路径 `0x404620`**（回调表 `0x419170` 第 0 项）：

```asm
40467c: ldr  x25, [x0, #0x10]   ; buffer
404688: bl   0x408218           ; read(fd, x25+8, 16)
404698: add  x20, x25, #0x18
4046a8: ldr  w23, [x24, #0x8]
4046ac: sub  w23, w23, #0x1c    ; length - 0x1c
4046b4: bl   0x408218           ; read(fd, x25+0x18, w23)  ← 先读
...
404710: cmp  w23, #0x50         ; 后检查
```

- `0x408218` 是 `read(fd, buf, len)` 循环；
- **读取发生在 `cmp w23,#0x50` 之前**；若 `x25` 是固定缓冲区且 `w23 > 缓冲区`，就是**长度可控的溢出**；
- 回调表 `0x419170`：`0x404620, 0x404820, 0x404A28, 0x404C50, 0x404E08, 0x4051E8, 0x405350, 0x4056A0, 0x405790`（状态机）；
- `0x406a28` mode 1/3 还有 `memcpy(0xD4)`，源是 `x22`；若某调用者传 0x20 的解析结构，会是 0xC0 字节栈 over-read（信息泄露），需查 `bl 0x406a28` 的 `w2`。

**对象/缓冲布局（`0x405c00` IPC 处理器）**：

```asm
405c70: malloc(0xD4) -> x20
405c7c: stp  x4,x5, [x20]       ; +0x00/+0x08
405c84: stp  x2,x3, [x20,#0x10] ; +0x10/+0x18（来自 IPC 报文 x21+0x28/0x30）
...
405dc8: ldr  x28, [x29, #0x88]  ; 物理地址
405dcc: mov  w27, w24           ; w24=[x29+0x94]
405e38: bl   pvc_mmap(x28, w27) ; 映射大小 = [x29+0x94]
```

- `0xD4` 对象的 `+0x10` 是 IPC 报文里的指针，`+0x08` 是长度（`[x29+0x90]`）；
- `pvc_mmap` 的映射大小是 `[x29+0x94]`；
- `0x404620` 用 `x25=[x0+0x10]` 作缓冲、`w23=[x0+8]-0x1c` 作读取长度，**没有比较 `[x0+8]` 与映射大小 `[x29+0x94]`**；
- 如果 IPC 报文里的 `length` 大于 `map_size`，`read` 就会越过映射区 → **长度可控溢出候选**；两个字段都来自 `usbd` 的 IPC 报文，可能在异常输入下不一致。

**下一步静态**：看 `usbd` 如何填这两个字段（`length` 与 `map_size`），以及 PTP data 声明长度如何映射到它们。

- 若 `usbd` 用同一个值填两字段 → 一致，`0x404620` 不溢出；
- 若 `map_size` 是固定/分块大小、`length` 来自声明 → 可制造 `length > map_size`；
- 在确认前不要盲发大数据阶段；每次挂起都要拔插。

### 6.3 恢复

1. 拔 USB，等 5 s，重新插；
2. 若 `04DA:2382` 不回来：正常关机→开机（必要时拔电池 60 s）；
3. 恢复后先跑 `smoke`，确认 `0x1001/0x9408` 正常；
4. 不要连续重发 `length=0`；复现一次即可。本次复现后拔 USB 重插，PTP 已恢复、smoke 全通；若下次重插不回来，正常关机/开机（必要时拔电池 60 s）。

---

## 七、下一步

1. 静态：Ghidra/递归 xref 找 PTP 头解析 + opcode dispatch；
2. 真机：切正常模式，跑 `smoke`，再跑只读长度变异；
3. 若命中崩溃：最小化、判断可控性（非 PIE/partial RELRO 有利），再设计 ROP/GOT 路径；
4. `ua`/`psm` 留到 `ptpip`/`usbd` 之后。

> 本文记录首次真机只读 smoke/fuzz；未写设置、未写 flash/EEPROM。

---

## 八、USB 路线验证状态（2026-11-29，goal round 1）

| 项 | 状态 | 证据 |
|---|---|---|
| 正常模式 PTP `04DA:2382` | **PASS** | 设备枚举 + smoke |
| `0x1002/0x1001/0x9408` smoke | **PASS** | 全 `0x2001` |
| `0x1001 declared_len=0` DoS | **PASS（复现）** | PTP 失联、USB 仍枚举、bulk OUT `-7`；重插恢复 |
| DoS 根因 | **已定位** | `0x402b84` 缺 `length>=12`；`0x404E08` 的 `length-12` 单字节读循环 |
| IPC 512 B 布局 | **已确认** | `+0x10` cmd、`+0x18` phys、`+0x20` length、`+0x24` map_size |
| 数据路径溢出候选 | **未闭环** | `0x404620` 用 `[x0+8]` 读入 `x25+0x18`，未比较 `map_size` |
| 512 B 报文字段来源 | **未定位** | 端点已纠正：`psm`(server) / `ptpip`(client)，不是 `usbd` |
| `usbd` 的角色 | **已排除** | `usbd` 用 `msgrcv`/`socketpair`，无 `/tmp/unix_sockstream_ptpip` 字符串 |
| RCE | **未证实** | 只有 DoS；无控制流/写原语证据 |

### 8.1 拓扑纠正（round 2）

- `/tmp/unix_sockstream_ptpip` 只出现在 **`psm` 和 `ptpip`**，`usbd` 里没有；
- `psm` 在 `0x4060e0`：`socket(AF_UNIX)` → `bind` → `listen` → `accept` → **`recv(512)`** → `close`，它是 **server**；
- `ptpip` 在 `0x4012e0` 对 AF_UNIX 做 **`connect`**，是 **client**；`0x401450` 发 512 B，`0x405838` 做 `send(512)+recv(512)`，`0x405be8` 解析 512 B；
- `usbd` 用 `msgrcv`（0x401f30）和 `socketpair`（0x408724），是 **USB gadget/配置**路径，**不是** 512 B IPC 的构造者；
- 结论：`0x404620` 的 `+0x18 phys/+0x20 length/+0x24 map_size` 由 **`ptpip` 的 USB 读线程或 `psm`** 填写，不是 `usbd`；下一步找 512 B 的**生产者**（`0x401450`/`0x405838` 的调用者）和字段赋值点。

### 8.2 512 B 请求构造链（round 3）

- `0x405838`：`send(fd, buf, 512)` → `recv(fd, buf, 512)`，是通用的 512 B 请求/响应 helper；
- 它的 13 个调用点（0x405980–0x406604）都是同一形态：
  ```asm
  bl   0x405888          ; 取连接 id
  bl   0x4059b8          ; 构造 512 B：x0=buf, w1=cmd(0xc..0x3a), x2=payload
  ldr  w0, [table + id*8 + 0x3c]  ; fd
  bl   0x405838          ; send/recv 512
  ```
- `ptpip` 在 `0x403ec0` `bind` 的是 **TCP 15740**（`0x7c3d` 小端 = 网络序 `0x3d7c`=15740，标准 PTP/IP），不是 UNIX；`0x404394` 是 `accept`；
- `psm` 的 `/tmp/unix_sockstream_ptpip` server 是 `accept + recv(512) + close`，是**通知**通道，不是 512 B 解析器；
- ⇒ 512 B 解析器 `0x405be8/0x405c00` 很可能是 **PTP/IP（TCP 15740）** 或 `ptpip` 的本地线程；USB 路径也复用了同一解析器（`length=0` DoS 已证）；
- 尚未确认：`0x405be8` 线程的 fd 是 TCP accept 还是本地 socket；`0x4059b8` 的 payload 是否携带 `+0x18/+0x20/+0x24` 三字段；
- 下一步：确认 `0x405be8` 的 `pthread_create` 参数/fd 来源，以及 `0x4059b8` 的 payload 布局。

### 8.3 本地 512 B 通道（round 4）

- `0x405BE8` 由 `pthread_create`（0x401444）启动，start routine = **0x405BE8**，arg（malloc 8 B）为：
  ```text
  [arg+0] = [0x4197e8+0x4c]   ; socketpair 的一端
  [arg+4] = [0x41...?+0x278]  ; pvc_mem_open_no_sync(2) 的 /dev/exmem fd
  ```
- `0x403738`/`0x4041E8` 是 select/事件循环，不是报文构造；
- `psm` 客户端 `0x405B90`：`memset(512)` → `str w0,#0x602a`（+0）→ socket/connect → **`send(512)`**；这是 512 B 通道的**通知**消息，命令在 +0x10，其余字段为零；
- `ptpip` 在 `0x403EC0` bind 的是 **TCP 15740**（PTP/IP），是**另一条**路径，不是这个本地 socketpair；
- ⇒ 512 B 解析器的输入来自 **`psm` → `ptpip` 的本地消息**；`+0x18 phys/+0x20 length/+0x24 map_size` 由 `psm` 的**数据请求构造器**填写（不是 0x405B90 这条通知）；
- 后续可选：在 `psm` 里找带 `+0x18/+0x20/+0x24` 的 512 B 构造器（可能在 `0x602a` 之外用其他 magic/命令），确认 length 与 map_size 是否可能不一致；这属于新的 RCE 目标，不属于本次 USB 路线验证。

### 8.4 USB 路线验证结论

**已验证（本目标范围）**：

- 正常模式 PTP `04DA:2382` 可达，`0x1002/0x1001/0x9408` 全 `0x2001`；
- `0x1001 declared_len=0` 导致 PTP 失联，可稳定复现；
- 根因：`0x402b84` 缺 `length>=12` 下界；`0x404E08` 的 `length-12` 单字节 `read` 循环；
- USB 仍枚举，bulk OUT `-7`（TIMEOUT）；**重插 USB 即可恢复**，不需要重启相机；
- 已区分：`psm`/`ptpip` 的本地 512 B 通道 vs `ptpip` 的 TCP 15740（PTP/IP）；`usbd` 不是该通道的构造者。

**未验证（后续独立目标）**：

- RCE：`0x404620` 数据路径是否可制造 `length > map_size`；
- `psm` 数据请求构造器的 `+0x18/+0x20/+0x24` 字段；
- 受控数据阶段测试与 exploit 链。

**结论**：USB 路线验证完成，结论为 **DoS-only**。

| 维度 | 结论 |
|---|---|
| 可达性 | 正常模式 PTP `04DA:2382` 可达，smoke 全 `0x2001` |
| 已证实影响 | `length=0` 的 per-connection DoS；USB 仍枚举，bulk OUT `-7` |
| 根因 | `0x402b84` 缺 `length>=12`；`0x404E08` 的 `length-12` 单字节读循环 |
| 恢复 | 拔插 USB 即恢复，不需要重启相机 |
| RCE | **未证实**；`0x404620` 数据路径候选未闭环 |
| 数据路径候选 | 需单独目标：定位 512 B 数据请求的 `+0x18/+0x20/+0x24` 生产者，确认 `length > map_size` 是否可制造 |

**后续（新目标，不属于本次 USB 路线验证）**：

1. 定位 `psm`/`ptpip` 的 512 B 数据请求构造器，确认 `length` 与 `map_size` 是否可分离；
2. 若可分离 → 受控数据阶段实验；若不可 → 转其他 handler/进程；
3. 不盲发大数据阶段；每次挂起拔插恢复。

> 本次验证未写设备；相机正常模式，PTP 已通过重插恢复。

### 8.5 512 B 数据请求构造器（round 6）

**构造器已定位**：`ptpip 0x4059B8`，命令 `0x10` 分支：

```asm
4059b8: str  w1, [x0, #0x10]    ; cmd
4059c0: str  w3, [x0]           ; 0x3a (magic/version)
405a34: ldr  w1, [x2]           ; payload +0x00
405a38: str  w1, [x0, #0x18]
405a3c: ldrh w1, [x2, #0x4]     ; payload +0x04
405a40: strh w1, [x0, #0x1c]
405a44: ldr  w1, [x2, #0x8]     ; payload +0x08
405a48: str  w1, [x0, #0x20]    ; ← length
405a4c: ldr  w1, [x2, #0xc]     ; payload +0x0c
405a50: str  w1, [x0, #0x24]    ; ← map_size
```

**结论**：`length`（payload `+0x8`）与 `map_size`（payload `+0xc`）是**两个独立的 32 位字段**，构造器分别拷贝到消息 `+0x20/+0x24`。**结构上可分离。**

**但实际是否会被设成不同值未证实**：

- cmd `0x10` 的包装器 `0x406378` 在 API 表 `0x4192A0`（9 个方法：`0x406378/0x4062E8/0x406258/0x4061C8/0x406138/0x4060A8/0x406018/0x405F88/0x405940`），没有直接 `bl` 调用者，属于虚拟/导出 API；
- `psm` 侧找到的 512 B 发送点（`0x405B90`、`0x44AD08`、`0x4588A8`、`0x458A70`、`0x42DE60`）都是**事件通知**（magic `0x601a/0x6024/0x602a/0x602c/0x6032`），不是 cmd `0x10` 数据请求；
- 因此：**格式可分离 = 已证实；调用者是否制造 `length > map_size` = 未证实**；RCE 仍未证实。

**下一步（新目标）**：定位 cmd `0x10` 包装器的虚拟调用者/`psm` 数据请求发送者，确认 payload `+0x8/+0xc` 的实际来源；若可制造不一致，再做受控数据阶段实验。

### 8.6 调用者/发送者排查结论（round 1，负结果）

- `0x406378`（cmd `0x10` 包装器）只出现在 API 表 `0x4192A0`，**没有直接 `bl` 调用者**，也没有找到代码/重定位引用；
- 用 `0x4059B8` 前几条指令的字节模式跨二进制搜索：**只在 `ptpip` 命中**，`psm`/其他 rfs2 二进制没有副本；
- `artifacts/rfs2` 只有 `bin/`，**没有共享库**；`rfs1` 的 `libpvc` 属于另一个 rootfs，不能作为 rfs2 调用者的证据；
- `psm` 的 512 B 发送点（`0x405B90`、`0x44AD08`、`0x4588A8`、`0x458A70`、`0x42DE60`）都是**事件通知**（magic `0x601a/0x6024/0x602a/0x602c/0x6032`），不是 cmd `0x10` 数据请求；
- `ptpip` 没有 `msgget/msgrcv/msgsnd` 导入；`usbd` 的 SysV 队列没有连到 `ptpip`。

**结论**：在已分析的 rfs2 二进制里，**找不到 cmd `0x10` 的活调用者或 `psm` 数据请求发送者**。该路径很可能是**死代码/导出 API**；payload `+0x8/+0xc` 没有可达来源，`length > map_size` 的实践可分离性**不支持**。

**保留的不确定性**：相机运行时若加载了未 dump 的插件/库，调用者可能在其中；但 rfs2 rootfs 本身没有库，当前静态证据只能到此。

### 8.7 运行时库/插件全量扫描（round 1）

对 **完整 rfs2 squashfs 镜像** `artifacts/ram/rfs2.image`（19,063,281 B）做内存遍历扫描：

| 项 | 结果 |
|---|---|
| 文件总数 | 470（其中 `.so` 217 个） |
| 编码器模式 `43078052011000b9030000b9` | **只命中 `/usr/pvc/bin/ptpip`** |
| `/tmp/unix_sockstream_ptpip` | 只在 `/usr/pvc/bin/psm`、`/usr/pvc/bin/ptpip` |
| `0x602a` 通知 magic | 只在 `/usr/pvc/bin/psm` |
| `0x601a` | `psm` + `wlan.ko`（非 PTP 数据构造器） |

补充分布：

- `ptpip` 的 `NEEDED`：`libpthread.so.0`、**`libpvc.so`**、`libssl.so.1.0.2`、`libcrypto.so.1.0.2`、`libc.so.6`；RPATH `/usr/pvc/lib`；
- rfs2 镜像的 `/usr/pvc/lib` 只有 5 个库（`libDFSLib/libipsearch/libnfs/libparson/libpcurl`），**没有 `libpvc.so`**；`libpvc.so` 在 rfs1 根 `/usr/pvc/lib`（rfs1_full 内），已反汇编扫描：只有 `pvc_mmap/pvc_mem_open/pvc_escape_xml` 等，**不含编码器/调用者**；
- `ptpip`/`psm`/`usbd`/`ua`/`picm` 均**没有 `dlopen/dlsym` 导入**，不存在运行时插件加载路径。

**结论**：**没有未收录的 cmd `0x10` 调用者或 `psm` 数据请求发送者**。编码器只存在于 `ptpip`；`psm` 的 512 B 发送是事件通知；运行时库/插件均为负。cmd `0x10` 路径是**死代码/导出 API**，payload `+0x8/+0xc` 无可达来源，`length > map_size` 的实践可分离性**不支持**。
