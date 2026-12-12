# psm 录像格式设置链：表、索引与 RTOS 事件

> 结论日期：2026-11-29　|　对象：`artifacts/ram/psm.bin`（692,064 B，aarch64 ELF，stripped，VA 基址 `0x400000`）
> 方法：**纯静态**。`nm -D` + `llvm-objdump` + 对 ELF 的直接字节解析；没有连接相机。
> 证据分级：**【已验证】** = 指令/字节直接可见且语义闭环；**【强推断】** = 多条独立静态证据收敛；
> **【推测】** = 需要真机 dump 才能确认。
>
> 本文修正了 `docs/44`、`docs/45` 中两个关键点：
> 1. 格式表基址不是 `0x475208`，而是 **`0x475200`**；布局是 **`[u64 格式码][u64 名字指针]`**，不是名字在前。
> 2. 名字**没有**被发给 RTOS；RTOS 收到的是 512 B 二进制事件里的 **NetType + 序号（index）**。
>    这解释了三次实验的**主要**失败机制；实验 2 在「XML 名字路径」下仍可能叠加 cache/入口问题，
>    但「堆拷贝」假设没有静态证据。

---

## 0. 速览

| 问题 | 结论 | 等级 |
|---|---|---|
| 格式表在哪、多大 | `0x475200`，179 × 16 B，止于 `0x475d30`；`[0:8)` 格式码，`[8:16)` 名字指针 | 已验证 |
| 谁读这张表 | `0x427010`，静态唯一直接读者；把「格式码」翻成「名字」，再拼成内部 CGI query | 已验证 |
| 名字用来干什么 | 只用于 `0x42bfa8` 里的 `strcmp`，在**当前值列表**中求**序号 index** | 已验证 |
| psm 把名字发给 RTOS 吗 | **不发**。512 B 事件体从 `packet+0x200` 开始，query 字符串在 `packet+0x000`，不在发送范围 | 已验证 |
| RTOS 靠什么选格式 | 事件体里的 `+0x210 = NetType`、`+0x214 = index`（这份 psm 的 `videoquality` 静态首匹配为 `NetType=257`，index 0..3） | 强推断（包结构已验证，字段语义需 RTOS dump） |
| 三次实验为什么失败 | 实验 3 改的是 **25p 的码**（`0x475210`），且 `0x1af` 是 **4K50p**；实验 1/2 改的字符串与值列表第 0 项是**同一个地址**：数字码路径下两边别名→index 恒 0；名字路径下 30p 与改后的 list[0] 失配→不发送 | 已验证（静态） |
| 「psm 启动时把表复制到堆」 | **没有找到证据**。表和名字列表都在 `.rodata`/`.data`，代码直接读；没有 `memcpy(0xb30)`，也没有第二张表 | 已验证（静态） |
| D-cache 是不是主因 | **不是**。三次实验在 cache 完全一致时也不会变；只有改列表指针/顺序时才需要担心 cache | 强推断 |

**一句话**：`psm` 里的「格式名」只是给 `strcmp` 用的标签；真正决定录像格式的是
`(NetType, index)` 这两个整数。实验 1/2 改的字符串与值列表第 0 项是**同一个地址**：
数字码路径下 query 和 list[0] 看到同一份新字节，index 恒为 0；
名字路径下 query 仍是旧的 30p，而 list[0] 已变成新名字，30p 失配→不发送。
两条路都仍是 30p。实验 3 则是改错了项和码。**cache 不是任何一次失败的必要条件。**

---

## 1. 方法、地址换算与可复现命令

### 1.1 文件偏移

`psm.bin` 是两个 `PT_LOAD`：

| 段 | VA 范围 | 文件偏移换算 |
|---|---|---|
| 只读段（`.text`/`.rodata`） | `0x400000..0x4a1eac` | `off = VA - 0x400000` |
| 可写段（`.data`/`.bss`） | `0x4b2d48..0x4e9198` | `off = VA - 0x410000`（仅 `.data` 文件内有内容） |

`.data` 的文件尾是 `0x4b87e8`；`0x4b87e8` 之后是 `.bss`，文件里没有内容。

### 1.2 反汇编

```bash
OBJDUMP=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump

# 全量反汇编（约 108k 行）
$OBJDUMP -d --no-show-raw-insn artifacts/ram/psm.bin > /tmp/psm.dis

# 关键函数：码→名→query
$OBJDUMP -d --start-address=0x427010 --stop-address=0x427220 artifacts/ram/psm.bin

# query→(NetType,index)
$OBJDUMP -d --start-address=0x42bfa8 --stop-address=0x42c220 artifacts/ram/psm.bin

# 事件打包与入队
$OBJDUMP -d --start-address=0x469188 --stop-address=0x469210 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x468e58 --stop-address=0x468ed0 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x422230 --stop-address=0x4222d0 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x458070 --stop-address=0x4580a8 artifacts/ram/psm.bin
```

### 1.3 直接读表

```bash
python3 - <<'PY'
import struct
b = open('artifacts/ram/psm.bin','rb').read()

def off(va):
    return va - 0x400000 if va < 0x4b2d48 else va - 0x410000

def cstr(va):
    o = off(va); e = b.index(b'\0', o)
    return b[o:e].decode('latin1')

base = 0x475200
for i in range(6):
    va = base + i*16
    code, namep = struct.unpack_from('<QQ', b, off(va))
    print(i, hex(va), hex(code), hex(namep), cstr(namep))
PY
```

输出（本文后续全部以这个为准）：

```
0 0x475200 0x347 0x479408 mp4lite_30p_50mbps_3_8k_10bit
1 0x475210 0x348 0x479428 mp4lite_25p_50mbps_3_8k_10bit
2 0x475220 0x1ae 0x479448 mp4_60p_100mbps_4k_10bit
3 0x475230 0x1af 0x479468 mp4_50p_100mbps_4k_10bit
4 0x475240 0xb1  0x479488 mp4_30p_100mbps_4k
5 0x475250 0xb2  0x4794a0 mp4_25p_100mbps_4k
```

---

## 2. 格式表的真实布局（纠正 `0x475208`）

### 2.1 字节级证据【已验证】

```
0x4751e0: ... "PsmCmd_JsonGetSetting_Request\0"
0x475200: 47 03 00 00 00 00 00 00   08 94 47 00 00 00 00 00
          └────── 0x347 ──────┘   └──── 0x479408 ───────┘
0x475210: 48 03 00 00 00 00 00 00   28 94 47 00 00 00 00 00
          └────── 0x348 ──────┘   └──── 0x479428 ───────┘
0x475220: ae 01 00 00 00 00 00 00   48 94 47 00 00 00 00 00
          └────── 0x1ae ──────┘   └──── 0x479448 ───────┘
0x475230: af 01 00 00 00 00 00 00   68 94 47 00 00 00 00 00
          └────── 0x1af ──────┘   └──── 0x479468 ───────┘
```

- 表基址：**`0x475200`**
- 记录：16 B，`[0:8)` = u64 格式码，`[8:16)` = u64 名字指针
- 项数：**179**（`0xb3`），`0x475200 + 179*16 = 0x475d30`
- `0x475d30` 正好是下一条字符串 `PsmCmd_JsonSetsetting_VideoQuality` 的开头
- 名字字符串区从 `0x479408` 起，`0x479408` 就是第 0 项的名字
- 修正后的 179 项表已导出到 `analysis/psm_format_table_corrected.tsv`

### 2.2 为什么 `0x475208` 是错的

`0x475208` 是**第 0 项的名字指针字段**，不是表基址。以它为基址按 16 B 步长解析，会得到：

```
old[0] = [name0=0x479408, code1=0x348]   ← 把 25p 的码配给了 30p
old[1] = [name1=0x479428, code2=0x1ae]   ← 把 4K60 的码配给了 25p
old[2] = [name2=0x479448, code3=0x1af]   ← 把 4K50 的码配给了 4K60
...
old[178] = [name178, 0x475d30 处的字符串] ← 越界，读到 "PsmCmd_..."
```

也就是说，`docs/44` 的 `psm_format_table.txt` 和 `docs/45` 的第三次实验，
**整体错位了一项**：

| 名字 | 真实码（`0x475200` 基址） | 旧文档码（`0x475208` 基址） |
|---|---|---|
| `mp4lite_30p_50mbps_3_8k_10bit` | **`0x347`** | `0x348` |
| `mp4lite_25p_50mbps_3_8k_10bit` | **`0x348`** | `0x1ae` |
| `mp4_60p_100mbps_4k_10bit` | **`0x1ae`** | `0x1af` |
| `mp4_50p_100mbps_4k_10bit` | **`0x1af`** | `0xb1`（第 4 项的码） |

**两个直接后果**：

1. `docs/45` 实验 3 写 `0x4_07949210`（VA `0x475210`）把 `0x348` 改成 `0x1af`，
   改的是**第 1 项 25p 的格式码**，不是 30p 的 `0x347`。
2. `0x1af` 在真实表里是 **`mp4_50p_100mbps_4k_10bit`**，不是 4K60p；
   4K60p 是 **`0x1ae`**。所以实验 3 既改错了项，也选错了「目标码」。

这一条已经足以否定实验 3，不需要引入 cache。

反过来还有一个**行为旁证**：`0x42703c` 硬编码了 `0x347`，所以 30p 的码不可能是 `0x348`；
如果客户端真的发 `0x348`，按真实表会命中第 1 项 25p。
三次实验录出来始终是 29.97fps（30p），不是 25p；这**倾向**说明客户端发的是 `0x347`
（或直接发名字）。不过也可能是设置失败后 RTOS 保持原来的 30p，所以这条只作辅助证据；
真正的硬证据是表里的 `0x347` 和指令里的 `0x347`。

---

## 3. 谁读格式表：`0x427010`【已验证】

### 3.1 反汇编骨架

```
427010  sub sp, sp, #0x4e0
427014  adrp x3, 0x474000
427018  add  x3, x3, #0xc50        ; x3 = 0x474c50
42701c  add  x3, x3, #0x5b0        ; x3 = 0x475200  ← 格式表基址
427020  ...
427038  mov  w0, #0x7fffffff
42703c  mov  x1, #0x347            ; ★ 硬编码的首次比较值，不是「初值」
427040  ...
427068  b    0x427084
427070  add  x0, x0, #1
427074  lsl  x1, x0, #4            ; i*16
427078  cmp  x0, #0xb3             ; 179 项上限
42707c  b.eq 0x427138              ; 找不到
427080  ldr  x1, [x1, x3]          ; ★ 读 [0:8) = 格式码
427084  cmp  x1, x2                ; 与输入 code 比较
427088  b.ne 0x427070
42708c  adrp x2, 0x474000
427090  add  x2, x2, #0xc50
427094  add  x2, x2, x0, lsl #4     ; &entry[i]
427098  ...
42709c  adrp x1, 0x478000
4270a0  add  x0, x29, #0x40         ; 目标缓冲区
4270a4  add  x1, x1, #0x218         ; "mode=setsetting&type=videoquality&value=%s"
4270a8  ldr  x2, [x2, #0x5b8]       ; ★ 读 [8:16) = 名字指针
4270ac  bl   sprintf
```

关键点：

- `x3 = 0x475200`，循环 `i = 0..0xb2`，读 `[0x475200 + i*16]` 作为格式码；
- 命中后读同一项 `+8` 作为名字指针；
- 用 `0x478218` 的格式串拼出内部 query。

**一个必须注意的细节**：`0x42703c` 把 `0x347` 硬编码在 `x1`，然后 `0x427068`
直接跳到 `0x427084` 做第一次比较。也就是说：

- 第一次比较用的是**硬编码的 `0x347`**，不是 `table[0].code`；
- `table[0].code`（`0x475200`）在整个查找中**从未被读取**；
- 只有第一次不匹配，才 `x0=1` 并从 `table[1].code`（`0x475210`）开始读表。

所以 30p 的码有**双重证据**：表里写的是 `0x347`，代码里也硬编码了 `0x347`。
这也意味着：改 `0x475200` 不会改变「客户端发 `0x347`」的映射；要改 30p 的码，
必须改指令 `0x42703c`，或者改名字/列表。

`0x478218` 的字符串是：

```
mode=setsetting&type=videoquality&value=%s
```

### 3.2 后续：不是直接发，而是先「自解析」

```
427100  add x2, x29, #0x3c        ; &value
427104  add x1, x29, #0x38        ; &nettype
427108  add x0, x29, #0x40        ; query
42710c  bl  0x42bfa8              ; PsmCom_CgiQuery2NetTypeValue
427110  cbz  w0, 0x427174         ; 0 = 成功
427114  ...                        ; 失败：打日志，返回 2，不发送
427174  ...
427188  mov  w1, #2
42718c  add  x0, x29, #0xc0       ; packet base
427190  bl   0x469188             ; 建 0x420 包
...
4271c0  ldp  w2, w1, [x29, #0x38] ; w2=NetType, w1=index
4271c4  str  w2, [x29, #0x2d0]    ; packet + 0x210
4271c8  str  w1, [x29, #0x2d4]    ; packet + 0x214
4271cc  ...
4271d0  mov  w0, #0
4271d4  bl   0x4583d0
4271d8  add  x1, x29, #0xc0
4271dc  bl   0x468e58             ; 入队 → 发送
```

注意：`0x42bfa8` 返回的 `index` 被写进 `packet+0x214`，而**名字字符串在 `packet+0x000..0x1ff`，不会进入最终发送的 512 B**（见第 5 节）。

### 3.3 唯一调用者

```bash
grep -n 'bl\s*0x427010' /tmp/psm.dis
#  4288b4: bl 0x427010
```

`0x427010` 只被 `0x4288b4` 调用，位于 JSON setsetting 分发函数 `0x428380` 内：

```
4286f8  ldr x1, [x29, #0x98]
4286fc  ldr w0, [x26, #0x7b4]
428700  ldrb w1, [x1]
428704  cbnz w1, 0x428638        ; strtol 后有剩余字符 → 报错
428708  cbnz w0, 0x4288c0
42870c  adrp x1, 0x46e000
428710  mov x0, x21
428714  add x1, x1, #0x698       ; "videoquality"
428718  ...
42871c  bl strcmp
428720  cbnz w0, 0x428730
428724  b 0x4288a8               ; type == videoquality
...
4288a8  ldr x2, [x29, #0x70]     ; strtol 的结果（格式码）
4288ac  mov w1, w27
4288b0  mov x0, x22
4288b4  bl 0x427010
```

所以 JSON 侧的 `Value` 必须是**数字格式码**（`strtol` 可解析、且不能有尾随字符），
不是名字。`Type` 必须精确等于 `"videoquality"`。

> 这说明：JSON/Lumix Sync 侧的「格式选择」用的是数字码；XML/Web 侧如果直接送名字，
> 走的是另一条入口（见 6.2），但两条路最终都汇聚到 `0x42bfa8` 的 name→index。

---

## 4. 名字如何变成 RTOS 参数：`0x42bfa8`【已验证】

### 4.1 函数语义

`0x42bfa8` 可以还原为：

```c
int PsmCom_CgiQuery2NetTypeValue(const char *query, int *nettype, int *value)
{
    char type[32], val[128];
    if (cgi_get_param(query, "type",  type, 31)  != 0) return -1;
    if (cgi_get_param(query, "value", val, 128) != 0) return -1;

    for (i = 263; i >= 0; i--) {                 // 表从 0x47d078 向下扫
        rec = &type_table[i];                    // 0x18 B/项
        if (strcmp(rec->type, type) != 0) continue;
        int idx = list_find(rec->values, val);   // 0x42b9f0，返回下标
        if (idx < 0) continue;
        *nettype = i;                            // ★ NetType 就是表项序号
        *value   = idx;                          // ★ index
        return 0;
    }
    return -1;
}
```

反汇编对应：

```
42c070  adrp x20, 0x47b000
42c074  add  x20, x20, #0x7d0      ; 0x47b7d0
42c078  mov  w19, #0x108           ; 264
42c07c  sub  w19, w19, #1
42c080  sub  x20, x20, #0x18
42c084  cmn  w19, #0x1
42c088  b.eq 0x42c158
42c08c  ldr  x2, [x20, #0x18c0]    ; type 字符串
42c090  ...
42c09c  bl   strcmp
42c0a0  cbnz w0, 0x42c07c
42c0a4  ldr  x2, [x20, #0x18c8]    ; values 列表
42c0a8  ...
42c0b4  bl   0x42b9f0             ; 在列表里找 value 的下标
42c0b8  cmn  w0, #0x1
42c0bc  b.eq 0x42c07c
...
42c1d8  str  w19, [x22]            ; *nettype = 循环序号
42c1e4  str  w0,  [x21]            ; *value   = 列表下标
```

`0x42b9f0` 就是一个带 NULL 结尾的指针数组线性查找：

```
42ba00  ldr  x0, [x0]              ; list[0]
42ba2c  strcmp(list[i], value)
42ba38  mov  w0, w20               ; 返回下标
```

### 4.2 静态模拟：`videoquality` 的首个匹配

`0x42bfa8` 的扫描顺序是**从高地址往低地址**，第一项是 `0x47d078`，每步 `-0x18`。
按这个顺序模拟：

```bash
python3 - <<'PY'
import struct
b = open('artifacts/ram/psm.bin','rb').read()
def off(va): return va - 0x400000 if va < 0x4b2d48 else va - 0x410000
def cstr(va):
    o=off(va); e=b.index(b'\0',o); return b[o:e].decode('latin1')

for k in range(264):
    va = 0x47d078 - k*0x18
    typ, lst, cnt = struct.unpack_from('<QQQ', b, off(va))
    if typ == 0x46e698:                       # "videoquality"
        print('k=', k, 'record=', hex(va), 'list=', hex(lst), 'count=', cnt,
              'nettype=', 264-1-k)
        for i in range(cnt):
            p = struct.unpack_from('<Q', b, off(lst+i*8))[0]
            print('  ', i, hex(p), repr(cstr(p)) if p else 'NULL')
        break
PY
```

输出：

```
k= 6 record= 0x47cfe8 list= 0x4b51b8 count= 5 nettype= 257
   0 0x479408 'mp4lite_30p_50mbps_3_8k_10bit'
   1 0x479428 'mp4lite_25p_50mbps_3_8k_10bit'
   2 0x47e538 'mp4lite_30p_50mbps_3_8k_10bit_4_3'
   3 0x47e560 'mp4lite_25p_50mbps_3_8k_10bit_4_3'
   4 0x0
```

这是**整条链的核心**：

- 对于 `type=videoquality`，静态代码第一个命中的就是 `0x47cfe8`；
- 它只认 **4 个值**（`count=5` 含结尾 NULL）；
- 名字→下标的映射就是 `0x4b51b8[0..3]`；
- 返回的 `NetType = 257 (0x101)`，`index = 0..3`。

`0x4b51b8` 是 `.data` 里的**静态指针数组**，每一项直接指向 `.rodata` 的名字字符串：

```
0x4b51b8: 08 94 47 00 ...   → 0x479408  (30p)
0x4b51c0: 28 94 47 00 ...   → 0x479428  (25p)
0x4b51c8: 38 e5 47 00 ...   → 0x47e538  (30p 4:3)
0x4b51d0: 60 e5 47 00 ...   → 0x47e560  (25p 4:3)
0x4b51d8: 00 00 00 00 ...   → NULL
```

> **重要**：这里没有「另一份名字拷贝」。列表元素是**指针**，指回 `0x479408`。
> 所以改 `0x479408` 的字符串内容，`strcmp` 仍然会命中同一个下标 0。
> 这直接否定了「psm 在启动时把字符串复制到堆，所以改 .rodata 没用」的解释。

### 4.3 其他 `videoquality` 表项

`0x47d078` 往下还有多个 `videoquality` 记录（`0x47cee0`、`0x47ce20`、`0x47cb98`、`0x47c700`、`0x47c6e8`、
`0x47c4f0`、`0x47c0b8`、`0x47c0a0`、`0x47b7d0`），分别指向不同的值列表（AVCHD / MP4 / MOV / ProRes / HDMI RAW）。
按 `0x42bfa8` 的固定扫描顺序，**只有第一个**（`0x47cfe8`）会被 `type=videoquality` 命中。
其余表项要么给别的入口用，要么在当前机型上是死条目。

这一点很重要，但需要真机确认：如果 S5M2 在 MOV/MP4 模式下也能用 `type=videoquality`，
那它不应该落到 mp4lite 的 4 项列表；可能实际请求用了别的 `type`，或表在运行期被重排。
**静态代码只能给出「按字面执行会落到 0x47cfe8」这个结论。**

---

## 5. 事件包与发送点：名字没有出境【已验证】

### 5.1 `0x469188`：0x420 字节命令对象

```
469188  cmp x0, #0
46918c  ccmp x2, #0, #4, ne
469190  b.eq 0x469208
...
4691c0  mov x2, #0x420
4691c4  mov w1, #0
4691c8  bl  memset
4691cc  mov x1, x20              ; source query
4691d0  mov x2, #0x200
4691d4  mov x0, x19              ; dest
4691d8  bl  memcpy
4691dc  str w23, [x19, #0x200]   ; class / 命令类别
4691e0  mov w0, #0
4691e4  str x22, [x19, #0x400]   ; callback
4691e8  str x21, [x19, #0x408]   ; context
4691ec  str w24, [x19, #0x410]   ; aux
4691f0  str wzr, [x19, #0x204]
```

对象布局：

```
+0x000 .. +0x1ff : 512 B query 字符串（"mode=setsetting&..."）
+0x200           : class（videoquality 路径是 2）
+0x204           : 0
+0x208           : 序列号（0x468e58 填）
+0x210           : NetType（0x427010 填）
+0x214           : index  （0x427010 填）
+0x400 / +0x408  : 回调/上下文
+0x410           : aux
+0x418           : 链表 next
```

### 5.2 `0x468e58`：只把 `+0x200` 之后的部分交给事件层

```
468e58  ...
468e70  bl   0x41cff0            ; 取序列号
468e74  add  x1, x19, #0x200     ; ★ 从 +0x200 开始
468e78  str  w0, [x19, #0x208]
468e7c  mov  w0, w20
468e80  bl   0x422230            ; 建事件包
468e84  mov  x0, x19
468e88  bl   0x468d78            ; 入队
```

**`x1 = packet + 0x200`**。query 字符串在 `packet + 0x000`，从这里开始根本不在拷贝范围。

### 5.3 `0x422230`：type + 512 B body

```
422230  ...
42224c  mov  w0, #0x210
422250  bl   malloc
42225c  mov  x2, #0x210
422264  bl   memset
422268  mov  x0, x19
42226c  mov  x1, x20
422270  mov  x2, #0x200
422274  str  w21, [x0], #8       ; event type 在 +0
422278  bl   memcpy              ; body = source[0..0x1ff]
```

事件包：

```
+0x000 : u32 event type（videoquality 路径是 0）
+0x008 : 512 B body = 原 packet[0x200..0x3ff]
```

body 的前 4 字节是 `packet+0x200` 的 class（2），所以 RTOS 看到的 body 开头是 `02 00 00 00`，
随后是 `0`、序列号、NetType、index……

### 5.4 `0x458070`：真正的 `send`

```
458070  ...
458084  mov  x19, x1            ; body
458088  mov  w21, w0            ; fd
45808c  mov  w3, #0
458090  mov  x2, #0x200
458094  bl   send               ; send(fd, body, 512, 0)
```

调用者 `0x456e90`：

```
456ef4  bl   0x422330           ; 按 event type 找过滤器
456ef8  mov  x23, x0
456f00  add  x1, x0, #8         ; ★ 跳过 8 字节事件头
456f04  ldr  w0, [x19]          ; fd
456f08  bl   0x458070
```

所以最终网线上的 512 B 是：

```
event[0..7]   = {u32 type, u32 pad}       （不发送）
payload[0x000] = packet[0x200] = class 2
payload[0x004] = packet[0x204] = 0
payload[0x008] = packet[0x208] = seq
payload[0x010] = packet[0x210] = NetType (=257)
payload[0x014] = packet[0x214] = index   (=0..3)
...
```

**结论**：`mode=setsetting&type=videoquality&value=<name>` 这串名字**没有**出现在 `send()` 的 512 B 里。
它只在 psm 进程内被 `0x42bfa8` 解析，用来算出 `index`。RTOS 能看到的只有 `class/seq/NetType/index`。

### 5.5 通道：socket，不是 ICC 直调

`nm -D` 里没有任何 ICC/IPCU 符号；`PVC_NetEvt_sendFilter` 只在 `0x457650` 出现一次，
不在格式链上。格式链是裸 `send()`。

psm 里有这些 unix socket 路径：

```
/tmp/unix_sockstream_nwa
/tmp/unix_sockstream_nws_psm
/tmp/unix_sockstream_psm_dlna
...
```

`0x4a8508` 处有指向 `/tmp/unix_sockstream_nwa` 的指针，和 512 B 事件表在同一片描述符区。
body 首 u32 是 `2`（`packet+0x200` 的 class），这与 `analysis/binaries.md` 里
「nwa 从 ICC 读固定 512 B 事件、按 body 首 u32 分发」的已知行为一致。**强推断**：

```
psm  --(unix socket, 512 B, body[0]=2)-->  nwa/nws  --(ICC /dev/icc*)-->  RTOS
```

具体走 `_nwa` 还是 `_nws_psm`、fd 在哪个过滤器表项里，需要运行期确认。
`0x458488` 另有一个 TCP connect 辅助函数（端口 `0x3d40`），但它是否服务于这条链未静态确认。

---

## 6. 两条入口链

### 6.1 JSON/Lumix Sync：数字码入口【已验证】

```
客户端 JSON: {"Type":"videoquality","Value":839}      // 839 = 0x347
   │
   ▼ 0x428380 (JSON setsetting 分发)
   │   - json_object_get_string("Type")  == "videoquality"
   │   - json_object_get_number/strtol("Value") == 0x347
   ▼ 0x4288b4
0x427010:
   │   for i in 0..178:
   │       if table[i].code == 0x347:  name = table[i].name  → 0x479408
   │   sprintf(query, "mode=setsetting&type=videoquality&value=%s", name)
   ▼ 0x42bfa8
   │   type == "videoquality" → 0x47cfe8 (NetType 257)
   │   list_find(0x4b51b8, name) → index 0
   ▼
packet+0x210 = 257, packet+0x214 = 0
   ▼ 0x469188 → 0x468e58 → 0x422230 → send(fd, body, 512, 0)
```

这条链的每个门都是可验证的：

- 码必须在 `0x475200` 表里（179 项，首个匹配）；
- 名字必须能在 `0x4b51b8` 列表里 `strcmp` 命中（否则 `0x42bfa8` 返回非 0，`0x427010` 不发送）；
- `Value` 必须是纯数字（`strtol` 后不能有尾随字符）。

### 6.2 XML/Web：名字入口【强推断，入口未完全定位】

XML 里：

```xml
<item cmd_mode="setsetting" cmd_type="videoquality"
      cmd_value="mp4lite_30p_50mbps_3_8k_10bit" ...>
```

`cmd_value` 与 `0x479408` 的字符串完全相同。浏览器把 `cmd_value` 作为
`value=` 回传时，`0x42bfa8` 会直接拿它去 `0x4b51b8` 里找下标：

```
"mp4lite_30p_50mbps_3_8k_10bit" → index 0
"mp4lite_25p_50mbps_3_8k_10bit" → index 1
"mp4lite_30p_..._4_3"          → index 2
"mp4lite_25p_..._4_3"          → index 3
```

没有第 5 个名字，也没有 60p。**这是 XML 侧真正的白名单**，不是 179 项格式表。

> 未定位的部分：psm 的顶层 CGI `type` 表（`0x485040`，245 项，`0x436a00` 使用）里**没有**
> `videoquality`；`0x435bb0` 的 NetType 分发也没有 `0x101` 的分支。
> 这说明 XML 名字入口可能走的是另一条 `mode=` 分支，或由 nws/ua 转发。
> 但无论入口在哪，只要它调用 `0x42bfa8`，最终都得到同一个 `(NetType,index)`。
> 这一点需要一次真机请求 dump 来钉死。

### 6.3 两条链的汇合点

```
数字码 ──0x427010──┐
                   ├──> (NetType, index) ──> 0x469188 ──> send
名字 ───0x42bfa8───┘
```

**名字和数字码都只是「查 index 的键」；RTOS 只收 index。**

---

## 7. 门控清单

| # | 门 | 地址/对象 |  behavior | 等级 |
|---|---|---|---|---|
| G1 | 型号→菜单 XML | `NETUTIL_GetConfigModelNumber` 缓存 `0x4b94fc`；44 项跳转表 `0x46cd10`；`0x157`→MC8223，`0x160`→MC8223X | 决定 Web 看到哪份菜单；不直接改格式表 | 已知事实 |
| G2 | JSON `Type` 必须等于 `videoquality` | `0x42870c` 的 `strcmp` | 其他 type 不进 `0x427010` | 已验证 |
| G3 | JSON `Value` 必须是纯数字 | `0x4286f8` 的 `strtol` + 尾随字符检查 | 名字不能从这条入口进 | 已验证 |
| G4 | 格式码必须在 179 项表里 | `0x475200`，`0x427078` `cmp #0xb3` | 找不到→返回 2，不发送 | 已验证 |
| G5 | 格式码首个匹配 | `0x427070` 从 i=0 递增 | 重复码时取**最小 i**；实验 3 制造了重复 | 已验证 |
| G6 | 名字必须能在某个 `videoquality` 值列表里找到 | `0x4b51b8` 起，`0x42b9f0` | 首列表不命中会 fallback 到后续列表；全部不命中→失败→不发送 | 已验证 |
| G7 | 值列表以 NULL 结尾 | `0x4b51b8` 4 个名字 + NULL（记录 `count=5`） | 只有 4 个有效 index；没有 60p 槽位；查找不读 count | 已验证（静态） |
| G8 | `videoquality` 首匹配固定为 mp4lite 列表 | `0x42bfa8` 从 `0x47d078` 向下扫 | 值不在首列表时会继续 fallback 到后续列表；但实验 1/2 的 query 仍是 30p，fallback 也不命中 | 已验证（静态） |
| G9 | 事件过滤器必须存在 | `0x422330` / `0x456e90` | 没有匹配的 event type/fd → 包被丢弃 | 已验证 |
| G10 | socket 对端必须活着 | `send()` 返回值检查 `0x45809c` | 非 512 → 打日志；对端断开则事件丢失 | 已验证 |
| G11 | D-cache 一致性 | `.rodata` 页 | 可能让 psm 读到旧字符串；但三条路径下实验 1/2 的结果都不变，cache 不是必要条件 | 推测/非主因 |

**G7 是真正的「格式白名单」**：`0x4b51b8` 只有 4 项。179 项格式表只是「码→名字」的字典，
不是可用格式列表；XML 的 `videoquality_filter` 是 UI 过滤，也不是运行时白名单。

**关于 G1**：它只决定「哪份菜单 XML 被服务」。`0x427010` 和 `0x42bfa8` 内没有型号比较，
也没有 `NETUTIL_GetConfigModelNumber` 调用；同一份 psm 的格式表/值列表对两个型号是共享的。
如果 S5M2X 真有更多格式，差异应在**另一份 psm 二进制**或运行期对 `.data` 列表的重排，
而不是这两个函数里的型号分支。

---

## 8. 三次失败实验的重新解释

### 8.1 实验对照

| # | 改动 | 实际改了什么 | 为什么录出来还是 30p |
|---|---|---|---|
| 1 | `0x4_0794D410` 处 `30p`→`60p` | 字符串 `0x479410`（30p 的 `30p` 三个字节） | 路径 A：query 与 `0x4b51b8[0]` 别名 → index 0；路径 B：query 仍是 XML 的 30p，而 list[0] 已被改成 60p，30p 失配 → 不发送。两条都仍是 30p |
| 2 | `0x4_0794D408` 整 32 B 换成 `mp4_60p_100mbps_4k_10bit` | 字符串 `0x479408` 整串 | 路径 A：query 与 `0x4b51b8[0]` 别名 → index 0；路径 B：query 仍是 XML 的 30p，`0x4b51b8[0]` 已变成 60p → 30p 失配→不发送。两条都仍是 30p |
| 3 | `0x4_07949210` 的 `0x348`→`0x1af` | **第 1 项 25p 的格式码**，不是 30p；且 `0x1af` 是 4K50p | 客户端若发 `0x347`（30p），完全不受影响；若发 `0x348`，179 项里已无该项→不发送；若发 `0x1af`，会先命中第 1 项 25p；都不会变成 60p |

### 8.2 关键：表项名字和列表第 0 项是**同一个地址**

先看一个容易忽略的别名关系：

```
格式表 entry[0].name = 0x479408
值列表 0x4b51b8[0]   = 0x479408     ← 同一个地址
```

复现：

```bash
python3 - <<'PY'
import struct
b = open('artifacts/ram/psm.bin','rb').read()
def off(va): return va - 0x400000 if va < 0x4b2d48 else va - 0x410000
name0 = struct.unpack_from('<Q', b, off(0x475208))[0]
list0 = struct.unpack_from('<Q', b, off(0x4b51b8))[0]
print('table[0].name =', hex(name0))
print('list[0]       =', hex(list0))
for i in range(62):
    p = struct.unpack_from('<Q', b, off(0x4b7430 + i*8))[0]
    if p == 0x479448:
        print('0x4b7430 index', i, '= mp4_60p_100mbps_4k_10bit')
PY
```

实验 1 和实验 2 都是**覆写 `0x479408` 上的字节**（不是改指针）。于是：

**路径 A：数字码入口（`0x427010`）**

- `0x427010` 用 `entry[0].name`（地址 `0x479408`）拼 query；
- `0x42bfa8` 拿 query 的 `value` 去和 `0x4b51b8[0]` 比较；
- 两者是**同一个地址**，所以不管 `0x479408` 上是
  `mp4lite_30p...`、`mp4lite_60p...` 还是 `mp4_60p...`，`strcmp` 永远相等；
- 结果永远是 **index 0**。

**路径 B：名字入口（浏览器回传 XML `cmd_value`）**

- query 的 `value` 是 XML 里的名字 `mp4lite_30p_50mbps_3_8k_10bit`，
  它在另一块内存，**不别名** `0x479408`；
- `0x4b51b8[0]` 仍指向 `0x479408`，但它现在的内容被改成了新名字；
- 于是 `strcmp(30p, 新名字)` 失配；
- `0x42bfa8` 会继续往低地址扫其他 `videoquality` 列表（`0x42c0bc` 的 `b.eq 0x42c07c`），
  但那些列表里也没有 `mp4lite_30p...`（它们分别是 AVCHD/MP4/MOV/ProRes/HDMI RAW），
  所以**全部失配** → 返回 -1 → 不发送（或原样转发 30p，仍是 30p）。

**两条路的结果都是 30p 不变**，而且都不需要 cache 解释：

| 路径 | 实验 1（`mp4lite_60p...`） | 实验 2（`mp4_60p...`） |
|---|---|---|
| A（数字码） | query/list[0] 别名 → index 0 | query/list[0] 别名 → index 0 |
| B（XML 名字） | 30p 失配 → 不发送 | 30p 失配 → 不发送 |

> 注意：`0x42bfa8` 的 fallback **确实存在**，但要用它得让 query 变成 60p 名字、
> 同时 list[0] 仍是 30p。实验 1/2 覆写的是同一个地址，list[0] 跟着变了，
> 所以 fallback 路径根本没有被触发。

**结论**：覆写 `0x479408` 的字符串，不可能把 index 从 0 改成别的值。
要改 index，必须改**列表指针/顺序/长度**，或者直接让客户端请求一个不同的名字（且该名字
在列表里的下标不是 0）。实验 3 改的是码表，不涉及列表，所以也不可能改 index。

### 8.3 实验 3 的双重错误

1. **改错项**：`0x475210` 是第 1 项（25p）的 code 字段。30p 的 code 字段是 `0x475200`。
2. **改错目标**：`0x1af` 是 `mp4_50p_100mbps_4k_10bit`；4K60p 是 `0x1ae`。

即使把 `0x475200` 改成 `0x1ae`，也**不会**让「客户端发 `0x1ae`」命中 entry0：
硬编码的首次比较只认 `0x347`，循环从 `entry[1]` 开始，永远到不了 entry0。
而「客户端发 `0x347`」仍然命中 entry0 的 30p 名字，`index` 仍是 0。
**不改列表顺序，就改不了 RTOS 的 index。**

这是编译器对 `const` 表的**常量传播**：`entry[0].code` 被折叠进 `0x42703c` 的立即数，
`entry[1..178].code` 仍是运行时 `ldr`。它解释了为什么「改 `.rodata` 的码」有时生效、
有时不生效——取决于改的是哪一项：改 entry0 的码字段（`0x475200`）不会生效，
改 entry1+ 的码字段（`0x475210` 起）才会被运行时读到。实验 3 改的是 entry1，
所以它**确实会被读到**；只是改错了项（25p）和目标码（`0x1af` 是 50p）。
如果实际走的是名字路径，码表根本不参与，实验 3 更不可能有效。

### 8.4 「堆拷贝」假设的评估

`docs/45` 的结论是「psm 启动时把格式表和字符串复制进堆，运行期只认副本」。
静态代码**不支持**这个结论：

- 静态交叉引用只找到 `0x427010` 一个直接读者，它直接读 `0x475200`，没有中间副本；
- 名字列表 `0x4b51b8` 在 `.data`，元素是**指向 `.rodata` 的指针**，不是字符串拷贝；
- 没有发现以 `0x475200` 为源、`0xb30`（179×16）为长度的 `memcpy`；
  179 这个常量出现在菜单/值处理代码里（如 `0x425ba8`），但不是复制格式表；
- `0x42bfa8` 的 `strcmp` 直接读列表指针指向的 `.rodata` 字符串。

**能观察到的「副本」只有 `.data` 里的指针数组**，它复制的是**指针**，不是字符串内容。
改 `.rodata` 字符串，指针仍指向同一地址；在数字码路径下 `strcmp` 仍命中。

真正可能存在的是**运行期对 `.data` 列表的重排/改写**（例如按型号或模式调整顺序），
这才会改变 index；但这需要 dump `0x4b51b8` 所在页来确认，而不是靠改 `.rodata`。

### 8.5 D-cache 假设的评估

D-cache 不一致**可以**解释「写进去、回读一致、psm 仍读旧值」，但在这三次实验里它不是必要条件：

- **路径 A（数字码）**：query 和 `0x4b51b8[0]` 是同一个地址 `0x479408`。
  不管 cache 是否刷新，`strcmp` 都相等 → `index=0`。
- **路径 B（XML 名字）**：
  - cache 命中新值：list[0] = 新名字，query = 旧 30p → 失配 → 不发送；
  - cache 仍是旧值：list[0] = 旧 30p，query = 旧 30p → 命中 index 0。
  - 两种子情况都仍是 30p。
- **实验 3**：改错项/改错码，与 cache 无关。

所以 cache **不能**解释「为什么改名字没变」，因为即使完全一致也不会变。
只有当实验改成「改列表指针/顺序，期待 index 变化」时，cache 才会成为需要排除的干扰项。

### 8.6 真正可能改变格式的实验（按代价排序）

| 方案 | 做法 | 需要什么 | 风险 |
|---|---|---|---|
| **0（零改动）** | 直接构造请求 `mode=setsetting&type=videoquality&value=mp4_60p_100mbps_4k_10bit`；`0x42bfa8` 会 fallback 到 `0x47c0b8` 的 `0x4b7430[53]`，得到 `NetType=95/index=53` | 只要能发自定义 CGI/JSON 请求；**不改 psm** | 若 handler 先按 XML 白名单过滤，会被拦；若 RTOS 不接受 95/53，无效果 |
| A | 在可写内存里构造新列表 `[30p, 25p, 30p4:3, 25p4:3, 60p, NULL]`，把 `0x47cff0` 的 list 指针改成它，`0x47cff8` 的 count 改 6；用自定义请求把 `value` 设成该 60p 名字（从而得到 index 4） | 改 `.data`（列表指针）+ 新列表缓冲区；RTOS 必须认识 index 4 | RTOS 可能忽略/拒绝；`0x42b9f0` 只认 NULL 结尾，count 不参与查找 |
| B | 改 `0x42bfa8` 的首匹配逻辑，让 `videoquality` 命中一个含 60p 的列表（如 MOV 列表） | 改代码或表顺序；需知道目标 NetType | RTOS 的 NetType 语义未知 |
| C | 直接构造 512 B 事件，向 nwa/ICC 注入 `(NetType, index)` | 需要本地 socket/ICC 写权限；需要知道正确字段 | 可能触发 RTOS 异常 |
| D | 改 RTOS 侧格式表/编码器参数 | 需要 RTOS 内存写 + 符号/表定位 | 风险最高，但这是唯一能真正改编码参数的路 |

**第 0 步是零改动、信息量最大的实验**：它直接测试「RTOS 是否接受另一个
`videoquality` 列表里的合法 index」。注意它用的名字是 **MP4 容器**的 4K60，
不一定是 MP4 Lite 4K60；它的目的是验证 `NetType=95/index=53` 这条 fallback 是否被 RTOS 接受。
如果成功，说明 RTOS 侧有 60p 能力，问题只在 Lite 列表；如果失败，再考虑 A/B/C/D。

**A0（一字补丁，比 A 更轻）**：如果不想发自定义请求，可以只改 `0x475208` 的 8 B name 指针：
`0x479408` → `0x479448`（4K60 名字），**不要动 `0x479408` 的字符串**。
这样客户端发 `0x347` 时 query 变成 60p，而 `0x4b51b8[0]` 仍是 30p，
`0x42bfa8` 失配后 fallback 到 `0x4b7430[53]` → `95/53`。它只改一个指针，
比 A 轻，且能复用真实 UI 的 30p 入口。它还能顺带验证 D-cache：
`0x475208` 的指针是运行时 `ldr`，如果改了没效果，cache 就是嫌疑。

**A 是最小的 psm 侧改动实验**：它第一次真正改变 index，能回答「RTOS 是否接受列表外的 index」。
注意 `0x42b9f0` 是**扫到 NULL 为止**，不读 count；所以不能只改 count 或只覆写 NULL 槽位，
必须换一条带 NULL 结尾的新列表，并改 `0x47cff0` 的指针。
在做之前，必须先 dump 事件包确认 `+0x210/+0x214` 的语义。

---

## 9. 还需要 dump 什么

> 物理地址以 `docs/45` 的已知页为锚点：表基址 `0x4_07949200`
> （`docs/45` 记的是 `0x4_07949208`，即 entry0 的 name 字段）、字符串页 `0x4_0794D408`。
> 这两个地址满足 `phys = VA + 0x4_074D4000`，所以同一映射下的邻近页可以按这个偏移推算。
> 但 `docs/45` 里 ELF 头的物理地址与这个偏移不一致，说明进程页是分散的；
> `.data` 页**不能**假设同一偏移，必须先按签名定位。

### P0：确认 RTOS 实际收到的 512 B（最重要）

| 目标 | 物理范围 | 长度 | 理由 |
|---|---|---|---|
| psm → nwa/nws 的 socket 事件 | 无法直接给物理地址；优先用 `strace -f -e trace=sendto,send,write` 抓 psm 的 `send(fd, ..., 512, 0)` | 512 B/次 | 直接看 `payload+0x10/+0x14` 是不是 `257/0`，验证本文的核心推断 |
| IPCU 消息环 | `0x4_AC100000` | `0xC0000`（768 KB） | 若 nwa 走 ICC，格式命令会出现在这里；设置前后各 dump 一次做差分 |
| nwa 的 ICC 事件 | `/dev/icc*` 无法离线 dump；可在 nwa 侧抓 512 B | 512 B | 确认 body 首 u32 是否为 2，以及 RTOS 事件类型 |

**判据**：设置 30p 前后，`payload[0x10..0x13]` 应出现 `01 01 00 00`（257，u32 LE），
`payload[0x14..0x17]` 应为 `00 00 00 00`（index 0，30p）。如果看到的是别的值，
说明本文的偏移/语义需要修正。

### P1：运行期 `.data` 列表

| 目标 | 物理范围 | 长度 | 理由 |
|---|---|---|---|
| `0x4b51b8` 所在页（mp4lite 列表） | 先按 `phys = VA + 0x4_074D4000` 试 `0x4_079891B8` 所在页 `0x4_07989000` | 4 KB | 确认列表是否被运行期重排、count 是否仍为 5、指针是否仍指向 `0x479408` |
| `0x4b7620` 所在页（AVCHD 列表） | 同偏移试 `0x4_0798B000` | 4 KB | 对比其他列表是否被改写 |
| 整个 psm `.data` | `0x4b2000..0x4b87e8`（VA），按页找物理地址 | 约 26 KB | 找出所有被运行期改写的列表/指针 |

**定位方法**：在候选物理页里搜 8 字节序列 `08 94 47 00 00 00 00 00`（`0x479408`）
或 `98 e6 46 00 00 00 00 00`（`0x46e698`，"videoquality"）。命中页就是目标页。

### P2：RTOS 侧格式表/处理器

| 目标 | 物理范围 | 长度 | 理由 |
|---|---|---|---|
| RTOS 主 RAM | `0x4_1EE00000` | `0x200000`（2 MB） | 现有 `rtos_1ee00000.bin` 只有 256 KB；扩大到 2 MB，搜 512 B 事件结构、`257`、4 个 mp4lite 名字 |
| RTOS 备选区 | `0x4_1CB00000` | `0x10000`（64 KB） | 已有候选 dump；确认是否含事件/格式表 |
| RTOS 堆/消息区 | `0x4_1EE00000 + 0x100000` 起 | 1 MB | 事件包/队列通常在高地址 |

**判据**：搜到 `0x101`（257）后跟 `0`/`1`/`2`/`3` 的结构，或搜到 `mp4lite_...` 字符串；
再反查谁读它，才能知道 RTOS 如何把 index 映射到编码器参数。

### P3：cache / 别名验证（可选，但能一锤定音）

| 目标 | 物理范围 | 长度 | 理由 |
|---|---|---|---|
| 格式表页 | `0x4_07949000` | 4 KB | 覆盖 `0x4_07949200..0x4_07949D30`；改后立刻 dump，确认物理页已是新值 |
| 字符串页 | `0x4_0794D000` | 8 KB | 179 个名字从 `0x479408` 延伸到约 `0x47AA10`；覆盖整段才能看全 |
| psm 进程内的同一页 | 通过 `/proc/<pid>/mem` 读 VA `0x475200` / `0x479408` | 4 KB | 对比「物理页新值」vs「进程读到旧值」，若有差异才是 D-cache 别名问题 |

**注意**：这一组只能证明 cache 是否存在，**不能**解释三次实验的失败；
即使 cache 完全一致，index 仍是 0。

### P4：入口确认（Web/XML 路径）

| 目标 | 方法 | 理由 |
|---|---|---|
| 浏览器实际请求 | 在相机 Web 上抓 `setsetting` 请求的 `type/value` | 确认 XML 的 `cmd_value` 是否原样回传，还是被 JS 转成数字码 |
| psm 的 `type` 表命中 | 抓 psm 日志 `PSM:%08u ... NetType[...]` | 确认 `videoquality` 是否真的走 `0x42bfa8`，以及命中的 NetType 是不是 257 |
| nwa/nws 的 socket | `ls -l /tmp/unix_sockstream_*` + `strace` | 确认 512 B 事件走 `_nwa` 还是 `_nws_psm` |

---

## 10. 附录：关键地址速查

### 10.1 代码

| VA | 作用 |
|---|---|
| `0x427010` | 格式码 → 名字 → query → packet；唯一使用 `0x475200` 这张表的函数 |
| `0x427398` | 通用 setsetting 打包（focal/shtrspeed 等），可对照 packet 布局 |
| `0x4275d0` | 数值 → 151 项阈值表 → packet，另一条 setsetting 路径 |
| `0x428380` | JSON setsetting 分发（Type/Value/Value2） |
| `0x4288b4` | `type=="videoquality"` 时调用 `0x427010` |
| `0x42bfa8` | `PsmCom_CgiQuery2NetTypeValue`：query → (NetType, index) |
| `0x42b9f0` | 值列表线性查找，返回下标 |
| `0x469188` | 建 0x420 B 命令对象 |
| `0x468e58` | 取序列号，从 `+0x200` 建事件并入队 |
| `0x422230` | 事件包 = type + 512 B body |
| `0x456e90` | 事件过滤器分发 |
| `0x458070` | `send(fd, body, 512, 0)` |
| `0x458488` | TCP connect 辅助（端口 `0x3d40`），与本链关系未确认 |

### 10.2 数据

| VA | 作用 |
|---|---|
| `0x475200` | 格式表基址，179 × 16 B，`[code][name]` |
| `0x475d30` | 表尾 / 下一条字符串 |
| `0x479408` | `mp4lite_30p_50mbps_3_8k_10bit` |
| `0x479428` | `mp4lite_25p_50mbps_3_8k_10bit` |
| `0x479448` | `mp4_60p_100mbps_4k_10bit` |
| `0x479468` | `mp4_50p_100mbps_4k_10bit` |
| `0x47cfe8` | `videoquality` 首个匹配：`[type ptr][list ptr][count=5]` |
| `0x4b51b8` | mp4lite 值列表（4 个名字 + NULL） |
| `0x4b7620` | AVCHD 值列表（21 个名字 + NULL） |
| `0x478218` | `mode=setsetting&type=videoquality&value=%s` |
| `0x4b94fc` | 型号缓存（已知事实） |
| `0x46cd10` | 44 项型号→XML 跳转表（已知事实） |

### 10.3 完整表 dump 命令

```bash
python3 - <<'PY'
import struct
b = open('artifacts/ram/psm.bin','rb').read()
def off(va): return va - 0x400000 if va < 0x4b2d48 else va - 0x410000
def cstr(va):
    o = off(va); e = b.index(b'\0', o)
    return b[o:e].decode('latin1')

print('# id  code   name')
for i in range(179):
    va = 0x475200 + i*16
    code, namep = struct.unpack_from('<QQ', b, off(va))
    print(f'{i:3d}  0x{code:03x}  {cstr(namep)}')
PY
```

---

## 11. 结论

1. `0x475200` 是格式表真实基址，`[code][name]`；旧文档的 `0x475208` 整体错位一项，
   导致 `0x348` 被误认为 30p、`0x1af` 被误认为 4K60p。
2. `0x427010` 是静态唯一直接读者，只做「码→名字」；名字只用于 `0x42bfa8` 求 index。
3. **名字没有发给 RTOS**；512 B 事件体从 `+0x200` 开始，query 字符串在 `+0x000`，不在发送范围。
4. RTOS 收到的是 `class/seq/NetType/index`；这份 psm 的 `videoquality` 静态首匹配是
   `NetType=257` + 4 项 mp4lite 列表（index 0..3）。
5. 三次实验都不依赖 cache 解释：实验 1/2 覆写的字符串与列表第 0 项别名，
   数字码路径下 index 恒 0，名字路径下 30p 失配→不发送；实验 3 改错了项和码。
6. 「堆拷贝」假设没有静态证据；列表是指针数组，直接指向 `.rodata`。
7. 下一步必须 dump 512 B 事件体（P0）和运行期 `.data` 列表（P1），
   才能确认 `+0x210/+0x214` 的语义，并设计真正改变 index 的实验。
8. 在做任何 psm 补丁前，先做**零改动实验**：直接请求
   `value=mp4_60p_100mbps_4k_10bit`，看是否 fallback 到 `NetType=95/index=53`。
   这是区分「psm 列表门」和「RTOS 门」的最快方法。

---

## 12. cam.fcgi 协议在 psm 侧的另一半

> 本节是收到「cam.fcgi 通过 `/tmp/unix_sockstream_psm_cgi` 与 psm 交换 512 B 请求/回复」这一外部证据后补做的静态追踪。
> 结论先行：**psm 侧确实有一个 512 B 的 unix-socket 请求入口，handler 直接读原始字节、没有二次封装**；
> 但**没有找到「HTTP 参数 → 回复 +0x10 物理地址」的直接赋值链**，也**没有找到 `X-LIGHTTPD-send-file` 的构造点**。
> 我们找到了两个高价值候选：
> - `0x43e970`：`pvc_mmap(addr=[req+0x2c], len=[req+0x34])` → `memcpy` → `NFS_write`，是「物理地址读→写文件」的原语；
> - `0x420650`：把请求的 `+0x10`（u64）和 `+0x18`（u32）原样复制进转发的 `0xa01d` 事件。
> 两者是否由 cam.fcgi 的 512 B 请求直接可达，取决于请求 type/offset；见 12.8 的验证清单。

### 12.1 psm_cgi 监听与 512 B 收包【已验证】

`psm` 里的路径字符串：

```
0x4912a0  "/tmp/unix_sockstream_psm_cgi"
```

它在 `.data` 的 socket 描述符表 `0x4a8340` 中（字段：state、kind、path、create、…）：

```
0x4a8340: 0x4e8ef0                 ; state
0x4a8348: 5                        ; kind
0x4a8350: 0x4912a0  psm_cgi        ; path
0x4a8358: 0x457920                 ; create/listen
0x4a8370: 0x4574c8
0x4a8378: 0x457820
0x4a8380: 0x457368                 ; recv/dispatch
0x4a8388: 0x457290                 ; filter
0x4a8390: -1
```

调用链：

```
0x457920  PsmCom_UnixSocketCreate  (socket(AF_UNIX, SOCK_STREAM, 0))
  └─ 0x457b68  bind(path) + listen()
       └─ 0x457820  accept() 循环
            └─ 0x457368  对每个连接：
                 └─ 0x457df0  recv(fd, buf, 512, 0)      ★ 请求就是原始 512 B
                      └─ 0x43f9c8(fd, buf)                ★ 按 buf[0] 分发
```

复现命令：

```bash
$OBJDUMP -d --start-address=0x457920 --stop-address=0x457c00 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x457df0 --stop-address=0x457e20 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x43f9c8 --stop-address=0x43fc50 artifacts/ram/psm.bin
```

`0x457df0` 的关键指令：

```
457df0  stp x29,x30,...
457df8  mov x2,#0x200          ; 512
457e0c  bl  recv
457e10  cmp w0,#0x200
457e18  ldr w0,[x20]           ; ★ 第一个 u32 = request type
```

`0x4573e4` 把栈上的 512 B 缓冲区传给 `0x43f9c8`；**psm 没有在 recv 之后做长度/字段清洗**，
直接把原始字节交给 handler。

> 注意方向：psm 侧是 **listen/accept**（`0x457b68` 里是 `bind`+`listen`），
> 不是 psm 去 `connect`。所以 client 是 cam.fcgi，psm 是被连的一端；这与外部证据一致。

### 12.2 请求 type → handler 映射【已验证】

`0x43f9c8` 是一个大 switch（对 `buf[0]`）：

| request type | handler | 说明 |
|---|---|---|
| `0x6000` | `0x436bc8` | 通用 CGI/camcmd 字符串分发（`buf+0x10`、`buf+0xe8` 是字符串） |
| `0x601e` | `0x435588` | 取两个内部值，发 `0x6000` 事件，疑似状态/结果查询 |
| `0xa01a` | `0x4242b8` | Bearer/HTTP query 处理（`buf+0xe8` 当 query 字符串） |
| `0xa01c..0xa01e` | `0x4240d0` | 二级分发：`buf+0x4 == 1` → `0x4208c8`；`0xa026` 也走 `0x4240d0` → `0x420650` |
| `0xa01f` | `0x424bc0` | firmware/send 的 shm 交接 |
| `0x9001/0x9003/0x9005` | `0x407268/0x407420/0x4074c8` | NFS/文件类（分支语义未展开） |
| `0x6024` | `0x440228` | 另一条 512 B 通知 |

反汇编定位：

```bash
$OBJDUMP -d --start-address=0x43f9c8 --stop-address=0x43fc50 artifacts/ram/psm.bin
$OBJDUMP -d --start-address=0x43fc10 --stop-address=0x43fc40 artifacts/ram/psm.bin
```

`0x43fc2c` 的 `cmp w2,#0x6000` → `b 0x436bc8`；
`0x43fc1c` 比较的是 `0x601a`；更大的 `0x601e` 落到 `0x440000`，在那里 `cmp #0x601e` → `0x435588`；
`0x43fbe0` 的 `0xa01a` 比较 → `b 0x440080` → `0x4242b8`；
`0x43fbf0` 的 `0xa01f` 比较 → `b 0x424bc0`。

> 完整的 `0x43f9c8` type → handler 区间表见 §13.2；本节只列与 cam.fcgi 相关的项。

### 12.3 (a) `+0x10` 怎么来的？—— 目前只找到「透传」和「物理映射候选」【部分已验证】

**结论：没有找到 `atoi/strtoul` 直接写入 512 B 回复 `+0x10` 的代码。**
找到的是两条相关路径：

#### 路径 A：`0x420650` 把请求的 `+0x10/+0x18` 原样复制到转发事件

```
420650  sub sp,sp,#0x230
42067c  ldr w1,[x21,#0x7b4]
420680  mov w4,#0xa01d                 ; ★ 转发事件 type
420684  ldr w2,[x20,#0x8]
420688  ldr w0,[x20,#0x18]             ; ★ u32 长度
42068c  ldr x3,[x20,#0x10]             ; ★ u64 地址/偏移
420690  str w4,[x29,#0x30]             ; out+0x00 = 0xa01d
420694  str w2,[x29,#0x38]             ; out+0x08
420698  str x3,[x29,#0x40]             ; out+0x10 = 请求的 u64
42069c  str w0,[x29,#0x48]             ; out+0x18 = 请求的 u32
...
4206c4  cmp w1,#0xa01e
4206cc  b.eq 0x4208c0                 ; 长度/边界分支
...
420738  ldr w0,[x29,#0x38]
42073c  bl  0x41dcf8
420748  ldr w0,[x0,#0xd04]
42074c  bl  0x422230                  ; 把 out 包入队
```

- 输入 `x20` 是一个事件/请求结构；
- `x20+0x10`（u64）和 `x20+0x18`（u32）被**原样**写入 out+0x10/out+0x18；
- out 的 type 是 `0xa01d`；
- 这不是「回复 +0x10」，而是「转发 +0x10」。如果上游（cam.fcgi）能把地址放在 `x20+0x10`，
  那 psm 只是搬运工；如果上游只能控制 type/字符串，那地址不是它产生的。

**这与外部证据的字段布局完全对齐**：

```
out packet (0x208 B)          event body (0x200 B, 0x458070 发送)
+0x00  = 0xa01d        →      body+0x00 = 0xa01d
+0x08  = req+0x8        →      body+0x08 = req+0x8
+0x10  = req+0x10 (u64) →      body+0x10 = req+0x10
+0x18  = req+0x18 (u32) →      body+0x18 = req+0x18
```

`0x422230` 把 out 的 `+0x00..+0x1ff` 原样作为 body；`0x458070` 再 `send(fd, body, 0x200, 0)`。
所以 cam.fcgi 看到的 `body+0x10` 就是 psm 请求里的 `req+0x10`，`body+0x18` 就是 `req+0x18`。
**psm 在这里没有做任何地址转换/校验，只是把 64 位值和 32 位长度透传。**
如果 cam.fcgi 把 HTTP 参数打包进 `req+0x10/+0x18`，那么「HTTP 参数 → 物理地址」在 psm 侧是成立的；
如果 `req+0x10/+0x18` 来自 RTOS，则不是。12.8 的断点可以区分。

**候选利用链（待验证）**：

```
HTTP 参数
  → cam.fcgi 组 0xa026 请求：req+0x10 = u64 addr，req+0x18 = u32 len
  → psm 0x43f9c8 → 0x4240d0 → 0x420650
  → psm 原样回 0xa01d body：body+0x10 = addr，body+0x18 = len
  → cam.fcgi 用 body+0x10/+0x18 去 mmap(/dev/exmem, PROT_READ)
  → 物理内存流给 HTTP 客户端
```

psm 在这一步**只做透传，不做地址校验**；唯一的检查是 `0x420650` 里对
`current + len` 与环形缓冲上限的比较（`0x4206b8`），超过就改成 `0xa01e`。
如果 cam.fcgi 真的信任 `body+0x10/+0x18`，这条链的根因在 cam.fcgi 的信任边界，
psm 是「原样回声」的中间人。

> caveat：外部证据里的判定是 `*(u32*)(r+0x10) == 4`。它到底是在检查
> **type tag**，还是在检查地址的低 32 位，需要 cam.fcgi 的反汇编确认。
> 本链只对齐了「+0x10 是 u64、+0x18 是 u32」这两个数值字段；判定条件本身不在 psm 里。

#### 路径 B：`0x43e970` 用请求里的 u64 做 `pvc_mmap`，再 `NFS_write`【候选原语】

复现命令：

```bash
$OBJDUMP -d --start-address=0x43e970 --stop-address=0x43eb18 artifacts/ram/psm.bin
```

这是目前最像「物理地址读」的函数：

```
43e970  add x19,x20,#0x14            ; x19 = req + 0x14
43e984  mov w0,#0x1002
43e988  movk w0,#0x10,lsl#16         ; w0 = 0x00101002  (pvc_mem_open 的 type/id)
43e994  ldr w21,[x19,#0x20]          ; ★ length = req + 0x34
43e998  bl  pvc_mem_open(0x101002)
43e9a4  ldr x0,[x19,#0x18]           ; ★ addr = req + 0x2c (u64)
43e9ac  sxtw x23,w21
43e9b4  mov w2,#3                    ; prot
43e9b8  mov w1,x23                   ; len
43e9bc  bl  pvc_mmap(addr, len, 3, 1, fd)
43e9c0  cbz x0, error
43e9c4  cmp w21,#0x10000             ; 单块上限 64 KiB
43e9c8  b.le 0x43ea40
...
43ea40  memcpy(0x4d0640, mapped, len)
43ea64  ldr w2,[x19,#0x20]           ; len
43ea6c  ldr x0,[x19,#0x10]           ; NFS file handle
43ea78  bl  NFS_write
43ea88  bl  pvc_munmap
43ea90  bl  close
```

结构体偏移（相对于 `x20`）：

```
+0x14 .. +0x2b : 32 B，疑似 NFS file handle / 目标标识
+0x2c          : u64 物理地址（传给 pvc_mmap 的 addr）
+0x34          : u32 长度（上限 0x10000）
+0x24          : NFS 写目标（[x19+0x10] = x20+0x24）
```

**这确实是一个「任意地址 → 读 → 写文件」的原语**，前提是调用者能控制 `x20+0x2c` 和 `x20+0x34`。
`pvc_mmap` 的第一个参数是否真的是**物理地址**，需要对照 `librfs1/pvc/libpvc.so` 的实现；
但 psm 侧把它当 64 位基址直接 `memcpy`，语义上至少是「映射一段任意内存」。
但它的函数指针只出现在 `.data` 的 `0x4b7fb0`（id 9 的 func 字段；早先写的 `0x4a7fb0`
是 VA→文件偏移换算错误，见 §13.1），索引代码是 `0x43f394..0x43f3d4`（见 §13.3）。
它更像是 **NFS 文件操作 RPC 的 WRITE 处理器**，不一定是 cam.fcgi 的 512 B 请求。
`0x43f9c8` 里另有 `0x9001/0x9003/0x9005` 的 NFS/文件类分支（`0x4075e0`/`0x407688` 等）；
`0x43e970` 可能由这些分支的后续调用触达，需要用 LR/断点确认。

#### 路径 C：HTTP 参数被 `strtoul` 后去了哪里

`0x437b04` 是一个明确的「取 `value` 参数 → `strtoul`」handler：

```
437b04  mov w2,#0xc
437b08  add x1,x29,#0x150
437b0c  mov x0,x23
437b10  bl  0x435a08             ; cgi_get_param("value", ...)
437b28  add x0,x29,#0x150
437b30  bl  strtoul
...
4382f4  mov x2,x0
438300  bl  0x4510b8             ; 把数值写进事件
```

`0x4510b8` 把数值拆成两个 1-bit 字段，构造 `0x10009` 事件并入队：

```
4510e4  and w1,w19,#1
4510f0  ubfx w19,w19,#1,#1
4510f8  mov w0,#9
4510fc  movk w0,#1,lsl#16          ; 0x10009
451108  bfi x21,x19,#32,#32
45111c  str x21,[x19,#0x10]        ; ★ 数值被写进事件的 +0x10
451128  bl 0x422230
```

**注意**：这里确实有「HTTP value → u64 → 事件 +0x10」的赋值！但它是 **psm 内部事件** 0x10009，
不是 cam.fcgi 的 512 B 回复；而且只用了数值的最低 2 bit，不足以构成物理地址。
如果外部证据里的 `+0x10` 是同一个字段，那么它最多是 2 bit 的枚举，不是任意地址。

> **未定位的环节**：在 `0x457368` / `0x43f9c8` 及其 handler 内**没有**直接
> `send(fd, buf, 0x200, 0)`；512 B 回复很可能由另一个 consumer（事件队列/线程）发送。
> 因此 `+0x10` 到底是 psm 生成的，还是从请求透传的，静态无法定论；12.8 的断点是必须的。

### 12.4 (b) type 3 回复 `+0x18` 字符串路径【未找到】

在 `psm.bin` 中搜索：

```bash
grep -a -o 'X-LIGHTTPD[^"]*' artifacts/ram/psm.bin
# 无输出
python3 - <<'PY'
b=open('artifacts/ram/psm.bin','rb').read()
for kw in (b'X-LIGHTTPD', b'send-file', b'send_file', b'lighttpd'):
    print(kw, b.find(kw))
PY
```

结果全部为 `-1`。**`X-LIGHTTPD-send-file` 不是 psm 构造的**，更可能是 cam.fcgi 自己拼的 header；
psm 只负责把某个字符串/字段放进 512 B 回复。

psm 侧可能被当成「字符串字段」的来源：

| 字段 | 使用点 | 说明 |
|---|---|---|
| `buf+0x10` | `0x436bc8`（`0x6000` handler） | 作为 `strcmp/strstr` 的输入，命令名/模式名 |
| `buf+0xe8` | `0x4242b8`（`0xa01a`）、`0x436bc8` | query/path 字符串，长度约 0x112 B；`0xa01a` 里 `Bearer` 的 `%s` 来自全局缓冲，不是直接来自这里 |
| `buf+0x18` | `0x420650` | 被当作 **u32 长度**，不是字符串 |
| `buf+0x2c` | `0x43e970` | 被当作 u64 地址 |

**没有找到**任何一个 handler 把 `buf+0x10` 或 `buf+0xe8` 的字符串**复制到回复的 +0x18**。
`0x4242b8` 确实会 `asprintf("'Bearer %s'", ...)`，但 `%s` 来自全局缓冲区
（`0x447f58` 返回 `0x4e0ae0`），不是直接来自 `buf+0xe8`；结果用于 HTTP 请求头，
不是 512 B 回复的路径字段。

**结论**：如果 cam.fcgi 的 type 3 真的把 `r+0x18` 当文件路径，那这个字符串更可能是
**cam.fcgi 自己从请求参数里保存的**，或者 psm 在另一条未定位的回复构造路径里写入的；
静态 psm 里没有「路径 → +0x18」的直接赋值。需要一次真机 512 B 回复 dump 才能确认。

### 12.5 (c) `0xa01f`（firmware/send body）在 psm 里做什么【已验证到 handler 边界】

`0xa01f` handler = `0x424bc0`。它做的是：

```
424bc0  cbz x1, error
424bd4  ldrsb w0,[x1,#0xe8]        ; 请求 +0xe8 的字符串首字节
424be8  cbnz w0, 0x424c04          ; 空则走错误/通知
...
424c04  adrp x20,0x4d0000
424c0c  ldr w0,[x20,#0x15c]        ; 全局状态
424c10  cmp w0,#0
424c14  b.gt ...
424c18  ldr w0,[x21,#0xd0c]
424c1c  cmn w0,#-1
...
424c48  mov w1,#0xf014
424c4c  mov w0,#3
424c50  str w1,[x20,#0x15c]        ; 全局状态 = 0xf014
424c54  bl 0x41d168                ; shm 包装(type=3) → shm id
424c58  str w0,[x21,#0xd0c]        ; 保存 shm id
...
424c64  ldr w0,[x19]               ; 请求 type
424c68  mov w3,#0
424c6c  ldr w2,[x19,#0x8]          ; 请求 +0x8
424c70  mov w1,#1
424c74  bl 0x41d108                ; 分配 0x208 包
...
424c94  mov w2,#1
424c98  stp w0,w1,[x19,#0x18]      ; 包 +0x18 = 全局状态, +0x1c = shm id
424c9c  stp wzr,w2,[x19,#0xc]      ; 包 +0xc=0, +0x10=1
424ca0  mov x1,x19
424ca4  mov w0,w23                 ; cam.fcgi 的 fd
424ca8  bl 0x422230                ; 发包
```

**它没有**：

- 读取/写入 SysV shm 的 body；
- `open()` / `fopen()` 一个文件；
- `system()` / `execl()`；
- 打开 `/dev/icc*` 或 `/dev/exmem`（psm 里根本没有这些字符串）；
- 把 body 当固件镜像解析。

它只做三件事：

1. 把全局状态置为 `0xf014`；
2. `shmget(3)` 拿一个 System V shm id；
3. 回一个 `0x208` 包，包里带 `shm id` 和 `0xf014`，**body 本身留在 shm 里，由对端（cam.fcgi/RTOS）处理**。

所以：**POST body 在 psm 内部没有被当成命令执行**。真正的固件写入/校验在 psm 之外。
`0xa01f` 的 shm id 由 `0x41d168(3)` 创建，body 由 cam.fcgi 直接写进 shm；
psm 只是把 id 转交。要证明「body → 命令执行」，必须继续追 cam.fcgi 或 shm 的消费者，
而不是 psm。

**system/exec 可达性（负结果）**：在 `0x43f9c8` 的 handler 直接调用图里没有
`system`/`execl`。psm 的 `system`/`execl` 集中在网络初始化、overnat、dlna、ust、ptpip 等
（如 `0x4055e8`、`0x432d30`、`0x444b08`、`0x4590a8`、`0x4687bc`），参数是常量或
`NETUTIL_*` 取到的接口名；没有看到 512 B 请求字符串直接进入 `system`/`execl`。
这不能证明绝对不可达（handler 可能调用了未展开的间接函数），但在已展开的路径上是负结果。

### 12.6 (d) 常量引用点

| 常量 | psm 里的主要引用 | 语义（静态） |
|---|---|---|
| `0xa01a` | `0x421288`、`0x421d60`、`0x425b8c`、`0x426074`、`0x429dcc`、`0x430e20`、`0x43c4d0`、`0x465220`；handler `0x4242b8` | Bearer/HTTP query 事件 |
| `0xa01e` | `0x4206c4`、`0x420798`、`0x42081c`、`0x464a60`；handler `0x4240d0` → `0x4208c8`/`0x420650` | 分块/流式转发（疑似 exmem 流） |
| `0x601e` | `0x440000` → `0x435588`；`0x4404c4` 附近 | 状态/结果查询 |
| `0xa01f` | `0x43fbf0` → `0x424bc0`；`0x464a70` | firmware/send shm 交接 |
| `0x6000` | `0x419434`、`0x42bcf0`、`0x43fc2c` → `0x436bc8`；`0x449e48` 发包 | 通用 camcmd/CGI 事件 |

`0x464a00` 是「type → 字符串名」的 switch（用于日志），不是 handler 分发；
真正的 handler 分发在 `0x43f9c8`。

### 12.7 目前的判断

| 问题 | 结论 | 等级 |
|---|---|---|
| cam.fcgi 的 512 B 请求能进 psm 吗 | 能，`0x457df0` 直接 `recv` 512 B，`0x43f9c8` 按首 u32 分发 | 已验证 |
| `+0x10` 是 HTTP 参数直接变的吗 | 没有 `atoi/strtoul` 直接赋值；但 `0x420650` 把 `req+0x10`（u64）/`req+0x18`（u32）原样透传到 `body+0x10/+0x18`，布局与外部证据完全一致。若 cam.fcgi 把 HTTP 参数装入 req，则 psm 侧成立 | 强推断 |
| 有「物理地址 → mmap → 文件」原语吗 | 有，`0x43e970`：`pvc_mmap(req+0x2c, req+0x34)` → `NFS_write`；调用链已定位为 type `0x24`，但 cam.fcgi 不发 `0x24`（见 §13） | 已验证 / HTTP 不可达 |
| 512 B 回复的 `send` 在哪 | `0x457368`/`0x43f9c8` 内没有直接 send；最可能是 handler 入队后由 `0x456e90` → `0x458070` 统一发送 512 B | 强推断 |
| type 3 回复 `+0x18` 是 psm 写的路径吗 | psm 无 `X-LIGHTTPD`/`send-file` 字符串；没有找到「字符串→回复+0x18」赋值 | 未证明 |
| `0xa01f` body 会触发 system/exec 吗 | handler 只做 `shmget` + 回 id；不读 body、不 open、不 system | 已验证到 handler 边界 |
| psm 会写 `/dev/icc*` 或 `/dev/exmem` 吗 | psm 无这些字符串；imports 里也没有 ICC/exmem 符号 | 已验证（静态） |

### 12.8 下一步最小验证

1. **抓一次真实的 512 B 请求/回复**（psm_cgi socket）。重点看：
   - 请求 `+0x0` 的 type 是什么；
   - 请求 `+0x10` 是字符串还是数值；
   - 回复 `+0x10` 的 u64 是否等于请求里的某个字段；
   - 回复 `+0x18` 是否是路径字符串。
2. **在 `0x43e9bc`（`pvc_mmap` 调用）下断点**，看 `x0`（addr）和 `x1`（len）是否来自 cam.fcgi 的 512 B 请求；
   如果是，`0x43e970` 就是「HTTP 参数 → 物理地址」的完整链。
3. **在 `0x420650` 下断点**，看 `x20+0x10/+0x18` 的来源；如果来自 cam.fcgi，则 `+0x10/+0x18` 是透传，
   不是 psm 生成。
4. **追 `0x4b7f18` 表的索引代码**：已定位在 `0x43f394..0x43f3d4`；调用链见 §13.3。
5. **抓 `/firmware/send` 的 shm id**，然后在 cam.fcgi/RTOS 侧找消费者；psm 侧已排除命令执行。

> 结论：目前能证明的是「psm 有一个未清洗的 512 B 请求入口」、
> 「`0x420650` 会把请求的 `+0x10/+0x18` 原样透传到回复 body」、
> 以及「`0x43e970` 有一个物理映射→文件写原语」。
> 但**还不能证明 `0x420650` 的透传链就是 cam.fcgi 的 exmem 链**，也不能证明 `0x43e970`
> 由同一个 512 B 请求触达。在拿到一次真实请求/回复（或断点）之前，
> 不应把「HTTP 参数 → 任意物理地址读」写成已成立的结论。

---

## 13. 写原语可达性调查：`0x43e970` / `pvc_mmap` / `NFS_write`

> 本节回答一个具体问题：**`0x43e970` 的 `pvc_mmap(prot=3)` + `NFS_write` 能不能从 512 B CGI 请求触达？**
>
> 结论分两层：
>
> 1. **从 psm_cgi 的原始 512 B 请求：能。** 请求 type `0x24` → `0x4094f0` → `0x43f330`
>    → 函数表 `0x4b7f18` 的 id `9` → `0x43e970`。这是完整的静态调用链。
>    同一张表的 id `8`（`0x43eb18`）是它的反向原语：`NFS_read` 把文件内容写进
>    `pvc_mmap` 映射的物理内存。
> 2. **从 cam.fcgi 的 HTTP 请求：不能（静态）。** cam.fcgi 只会构造 4 种 type：
>    `0x6000`、`0xa01a`、`0x601e`、`0xa01f`；全文件没有任何 `0x24` 的 type 常量。
>    因此「HTTP → cam.fcgi → type 0x24 → 0x43e970」这条路是断的。
>
> 所以：**写原语本身是真的，但它不是 HTTP 可达的；它是 psm_cgi 本地 socket 上的
> 一条 root-only 路径。** 如果只关心远程 HTTP，这条路可以放下；如果关心本地 root
> 或 cam.fcgi 以外的客户端，它仍然是完整的任意物理读写原语。
>
> 证据等级：type `0x24` 调用链、表形状、`pvc_mmap`、cam.fcgi 的 4 种 type 均为
> 【已验证】；socket 权限 0755 和「没有第二个客户端」是【强推断/推测】，需运行期确认。

### 13.1 先修正一个地址：表在 `0x4b7f18`，不是 `0x4a7fb0`

上一轮把函数表读成了 `0x4a7fb0`，这是 **VA→文件偏移换算错误**：

- `psm.bin` 的第一个 LOAD：VA `0x400000`，文件偏移 0；
- 第二个 LOAD：VA `0x4b2d48`，文件偏移 `0xa2d48`；
- 对 VA ≥ `0x4b2d48`，文件偏移 = `VA - 0x410000`，不是 `VA - 0x400000`。

所以文件偏移 `0xa7fb0` 对应的运行期 VA 是 **`0x4b7fb0`**，不是 `0x4a7fb0`。
`0x4a7fb0` 落在两个 LOAD 之间的空洞里，运行期根本不可映射；上一轮把空洞里的字节
当成了函数表。真正的表在 `.data`：

```
0x4b7f18  id=0x00, func=0x43ef70
0x4b7f28  id=0x01, func=0x43eed8
...
0x4b7fa8  id=0x09, func=0x43e970   ★ 本节的主角
0x4b7fb8  id=0x0a, func=0x43e8f8
...
0x4b80a8  id=0x19, func=0x43e1f8
```

因此：**`0x43e970` 是 id `9`，不是 id `0xa`。**
`0x4b7fb0` 是 id 9 的 **func 字段**；id 9 本身在 `0x4b7fa8`。

### 13.2 `0x43f9c8` 完整 type → handler 映射

`0x43f9c8` 不是跳转表，而是编译出来的 **二分比较树**：
一系列 `cmp w2,#imm` / `mov w3,#imm; cmp w2,w3` + `b.eq` / `b.hi` / `b.ls`，
每个叶子是一条尾跳 `b handler`。所以没有「case 表」可以一次 dump；
下面的表是对整棵树逐值走一遍得到的（覆盖 `0x0..0x20000`，这一段之外只有
`0xffffffff` 一个特殊值）。

两个「默认」目标先说明：

- `0x43fc78`：函数中部的公共 `ret`，返回 `w0 = w20`（连接 id/fd），表示**未处理**；
- `0x468fb0`：错误/日志分发，表示**参数不合法或未实现**。

```
type range        handler
0x0000-0x0006 -> 0x468fb0
0x0007-0x0007 -> 0x43fc78
0x0008-0x000c -> 0x4341b0
0x000d-0x000d -> 0x468fb0
0x000e-0x0010 -> 0x46be28
0x0011-0x0011 -> 0x415e70
0x0012-0x0012 -> 0x416c30
0x0013-0x0014 -> 0x43fc78
0x0015-0x0023 -> 0x468fb0
0x0024-0x0024 -> 0x4094f0   ★ NFS 文件操作入口
0x0025-0x0025 -> 0x468fb0
0x0026-0x0026 -> 0x467c50
0x0027-0x0027 -> 0x422440
0x0028-0x0029 -> 0x468fb0
0x002a-0x002a -> 0x467c50
0x002b-0x002b -> 0x422440
0x002c-0x002c -> 0x43fc78
0x002d-0x002d -> 0x468fb0
0x002e-0x0030 -> 0x44ac90
0x0031-0x0031 -> 0x43fc78
0x0032-0x0035 -> 0x438808
0x0036-0x0038 -> 0x468fb0
0x0039-0x0039 -> 0x422440
0x003a-0x003a -> 0x466718
0x003b-0x003d -> 0x4591c0
0x003e-0x0040 -> 0x468fb0
0x0041-0x0042 -> 0x438808
0x0043-0x0043 -> 0x43fc78
0x0044-0x0044 -> 0x43d5c0
0x0045-0x0045 -> 0x447f80
0x0046-0x0046 -> 0x433548
0x0047-0x0047 -> 0x43fc78
0x0048-0x0048 -> 0x438808
0x0049-0x004a -> 0x468fb0
0x004b-0x0fff -> 0x43fc78
0x1000-0x1000 -> 0x468fb0
0x1001-0x1001 -> 0x43fc78
0x1002-0x1002 -> 0x438808
0x1003-0x1fff -> 0x43fc78
0x2000-0x2000 -> 0x416108
0x2001-0x2001 -> 0x43d548
0x2002-0x2003 -> 0x4341b0
0x2004-0x2004 -> 0x441218
0x2005-0x2005 -> 0x42f860
0x2006-0x2006 -> 0x43fc78
0x2007-0x2008 -> 0x438808
0x2009-0x5fff -> 0x43fc78
0x6000-0x6000 -> 0x436bc8   ★ cam.fcgi 的通用 CGI
0x6001-0x6019 -> 0x43fc78
0x601a-0x601a -> 0x413b78
0x601b-0x601d -> 0x43fc78
0x601e-0x601e -> 0x435588   ★ cam.fcgi 的 firmware 请求
0x601f-0x6020 -> 0x468fb0
0x6021-0x6023 -> 0x43fc78
0x6024-0x6024 -> 0x404e98
0x6025-0x6025 -> 0x43fc78
0x6026-0x6026 -> 0x4169d8
0x6027-0x602b -> 0x43fc78
0x602c-0x602c -> 0x405b30
0x602d-0x602d -> 0x468fb0
0x602e-0x602e -> 0x407b90
0x602f-0x6034 -> 0x43fc78
0x6035-0x6035 -> 0x438808
0x6036-0x603a -> 0x43fc78
0x603b-0x603b -> 0x4409b8
0x603c-0x603f -> 0x43fc78
0x6040-0x6040 -> 0x438808
0x6041-0x6043 -> 0x43fc78
0x6044-0x6044 -> 0x416da0
0x6045-0x8fff -> 0x43fc78
0x9000-0x9000 -> 0x468fb0
0x9001-0x9001 -> 0x407268
0x9002-0x9002 -> 0x407378
0x9003-0x9003 -> 0x407420
0x9004-0x9004 -> 0x407688
0x9005-0x9005 -> 0x4074c8
0x9006-0x9006 -> 0x4075e0
0x9007-0xa007 -> 0x43fc78
0xa008-0xa010 -> 0x4341b0
0xa011-0xa015 -> 0x43fc78
0xa016-0xa019 -> 0x4341b0
0xa01a-0xa01a -> 0x4242b8   ★ cam.fcgi 的 Bearer/HTTP 请求
0xa01b-0xa01b -> 0x468fb0
0xa01c-0xa01e -> 0x4240d0
0xa01f-0xa01f -> 0x424bc0   ★ cam.fcgi 的 firmware/shm 请求
0xa020-0xa020 -> 0x468fb0
0xa021-0xa022 -> 0x4240d0
0xa023-0xa025 -> 0x468fb0
0xa026-0xa027 -> 0x4240d0   ★ §12 的 +0x10/+0x18 透传链
0xa028-0xa02a -> 0x468fb0
0xa02b-0xbfff -> 0x43fc78
0xc000-0xc00c -> 0x451798
0xc00d-0xc00d -> 0x43fc78
0xc00e-0xc014 -> 0x451798
0xc015-0xe006 -> 0x43fc78
0xe007-0xe007 -> 0x468fb0
0xe008-0xe008 -> 0x43fc78
0xe009-0xe009 -> 0x432bb0
0xe00a-0xe00e -> 0x43fc78
0xe00f-0xe00f -> 0x409080
0xe010-0xe011 -> 0x43fc78
0xe012-0xe012 -> 0x46be28
0xe013-0xefff -> 0x43fc78
0xf000-0xf000 -> 0x405640
0xf001-0xf001 -> 0x406720
0xf002-0xf002 -> 0x405fb8
0xf003-0xf004 -> 0x43fc78
0xf005-0xf005 -> 0x416788
0xf006-0xf006 -> 0x416970
0xf007-0xf007 -> 0x405908
0xf008-0xf008 -> 0x43fc78
0xf009-0xf009 -> 0x416880
0xf00a-0xffff -> 0x43fc78
0x10000-0x10000 -> 0x416a50
0x10001-0x10001 -> 0x416ab8
0x10002-0x10002 -> 0x43fc78
0x10003-0x1000b -> 0x453800
0x1000c-0x14fff -> 0x43fc78
0x15000-0x1500c -> 0x4523c0
0x1500d-0x1500d -> 0x468610
0x1500e-0x1500e -> 0x468728
0x1500f-0x1500f -> 0x468b58
0x15010-0x1ffff -> 0x43fc78
0x20000 以上: 均落 0x43fc78（含 0xffffffff）
```

> 这张表来自对 `0x43f9c8` 的逐值符号执行（`cmp` 树 + 尾跳）。`0x43fc78` 和
> `0x468fb0` 是默认/错误路径，不是真正的业务 handler。`0x24` 是唯一进入 NFS
> 文件操作表的分支。低地址段的一些默认分支可能因间接跳转被折叠；关键 type
> （`0x24`、`0x6000`、`0x601e`、`0xa01a`、`0xa01c..0xa01e`、`0xa01f`、`0xa026`）
> 已逐条手工核对。

### 13.3 type `0x24`：从 512 B 到 NFS 表的完整链

```
0x43f9c8  ldr w2,[x1]              ; request[0]
0x43fb54  cmp w2,#0x24
0x43fb58  b.eq 0x440060
0x440060  b 0x4094f0               ; 尾跳

0x4094f0  ldr w0,[x19,#0x4]
0x409510  cbnz w0, 0x4095a0        ; [req+4] 必须为 0
0x409518  ldr w0,[x19]
0x40951c  cmp w0,#0x24
0x409520  b.eq 0x409558
0x409558  mov w1,w20               ; fd/连接 id
0x40955c  mov x0,x19               ; 512 B request
0x409560  bl 0x43f330              ; NFS 分发

0x43f330  ldr w1,[x0]
0x43f348  cmp w1,#0x24
0x43f388  ldr w4,[x0,#0x10]        ; procedure id
0x43f38c  cmp w4,#0x19             ; 0..25
0x43f394  adrp x5,0x4b7000
0x43f39c  add x2,x5,#0xf18         ; table = 0x4b7f18
0x43f3b4  ldr w3,[x2]              ; entry.id at +0
0x43f3b8  add x2,x2,#0x10
0x43f3bc  cmp w3,w4
0x43f3c0  b.ne 0x43f3a8
0x43f3c4  add x5,x5,#0xf18
0x43f3c8  ubfiz x1,x1,#4,#32
0x43f3cc  add x1,x5,x1
0x43f3d0  ldr x1,[x1,#0x8]         ; entry.func at +8
0x43f3d4  blr x1                   ; ★ 间接调用，x0 仍是 request
```

关键点：

- `0x43f330` **不复制 request**，`x0` 原样传给 handler；
- procedure id 在 `request+0x10`，范围 `0..0x19`；
- 表项 16 B，`{u32 id, u32 pad, u64 func}`；
- 只有 `request[0] == 0x24` 且 `request[4] == 0` 才会走到这里。

### 13.4 `0x4b7f18` 表：形状、项、语义

表基址 `0x4b7f18`，26 项，每项 16 B。
静态没有 `adrp 0x4a7000 / add #0xfb0` 的引用；真实的索引代码是：

```
43f394  adrp x5,0x4b7000
43f39c  add  x2,x5,#0xf18      ; x2 = 0x4b7f18
43f3c4  add  x5,x5,#0xf18      ; 匹配后重算基址
```


```
+0x0  u32 id
+0x4  u32 padding (0)
+0x8  u64 func
```

完整表（按 id 排序；id `0x12`/`0x13` 在内存里是反序存放的）：

| id | func | 首个 NFS 调用 | 语义 |
|---|---|---|---|
| 0 | `0x43ef70` | `NFS_init` | init/mount 初始化 |
| 1 | `0x43eed8` | `NFS_term` | term |
| 2 | `0x43f150` | `NFS_mount`（先 `pvc_mem_open`/`pvc_mmap`） | mount，带共享缓冲 |
| 3 | `0x43ee68` | `NFS_umount` | umount |
| 4 | `0x43ede0` | `NFS_statfs` | statfs |
| 5 | `0x43ed60` | `NFS_open` | open |
| 6 | `0x43ecf0` | `NFS_close` | close |
| 7 | `0x43ec70` | `NFS_fstat` | fstat |
| 8 | `0x43eb18` | `NFS_read` | ★ 文件 → `pvc_mmap` 物理内存（任意物理写） |
| 9 | `0x43e970` | `NFS_write` | ★ `pvc_mmap` 物理内存 → 文件（任意物理读/外带） |
| 10 | `0x43e8f8` | `NFS_seek64` | seek |
| 11 | `0x43e888` | `NFS_tell64` | tell |
| 12 | `0x43e808` | `NFS_stat` | stat |
| 13 | `0x43e798` | `NFS_unlink` | unlink |
| 14 | `0x43e728` | `NFS_truncate64` | truncate |
| 15 | `0x43e6b8` | `NFS_chmod` | chmod |
| 16 | `0x43e648` | `NFS_rename` | rename |
| 17 | `0x43e5d8` | `NFS_mkdir` | mkdir |
| 18 | `0x43e4f8` | `NFS_rmdir` | rmdir |
| 19 | `0x43e568` | `NFS_chdir` | chdir |
| 20 | `0x43e480` | `NFS_opendir` | opendir |
| 21 | `0x43e410` | `NFS_closedir` | closedir |
| 22 | `0x43e358` | `NFS_readdir` | readdir |
| 23 | `0x43e2e8` | `NFS_seekdir` | seekdir |
| 24 | `0x43e268` | `NFS_telldir` | telldir |
| 25 | `0x43e1f8` | `NFS_utime` | utime |

所以这不是一张「NFS 网络协议」表，而是 psm 对外暴露的 **文件操作 RPC 表**；
`NFS_*` 是厂商的 VFS 抽象层，底下可能是 CFS/CIFS/FTP/NFS 中的任一种挂载。

### 13.5 id 9 = `0x43e970`：物理读 → 文件

```
43e970  add x19,x20,#0x14
43e984  mov w0,#0x1002
43e988  movk w0,#0x10,lsl#16        ; 0x101002
43e994  ldr w21,[x19,#0x20]         ; len = req + 0x34
43e998  bl  pvc_mem_open(0x101002)  ; 打开 /dev/exmem (libpvc 内部)
43e9a4  ldr x0,[x19,#0x18]          ; addr = req + 0x2c (u64)
43e9ac  sxtw x23,w21
43e9b4  mov w2,#3                   ; PROT_READ|PROT_WRITE
43e9b8  mov w1,x23                  ; len
43e9bc  bl  pvc_mmap(addr,len,3,1,fd)
43e9c4  cmp w21,#0x10000            ; 单次上限 64 KiB
43e9c8  b.le 0x43ea40
...
43ea40  memcpy(0x4d0640, mapped, len)
43ea6c  ldr x0,[x19,#0x10]          ; file fd = req + 0x24
43ea78  bl  NFS_write
43ea88  bl  pvc_munmap
43ea90  bl  close
```

请求字段（相对 512 B 基址）：

```
+0x24  u64  NFS file fd / handle
+0x2c  u64  /dev/exmem 的映射偏移 = 物理地址
+0x34  u32  长度（id 9 强制 <= 0x10000）
```

### 13.6 id 8 = `0x43eb18`：文件 → 物理写

```
43eb18  add x20,x19,#0x14
43eb38  ldr w21,[x20,#0x20]         ; len = req + 0x34
43eb40  bl  pvc_mem_open(0x101002)
43eb4c  ldr x0,[x20,#0x18]          ; addr = req + 0x2c
43eb64  bl  pvc_mmap(addr,len,3,1,fd)
43eb6c  ldr w2,[x20,#0x20]          ; len
43eb7c  ldr x0,[x20,#0x10]          ; file fd = req + 0x24
43eb8c  bl  NFS_read(fd,mapped,len) ; ★ 文件内容写入物理内存
43eb9c  bl  pvc_munmap
43eba4  bl  close
```

**注意不对称**：id 9（物理→文件）检查 `len <= 0x10000`；id 8（文件→物理）**没有这个检查**，
直接把 `len` 传给 `pvc_mmap`/`NFS_read`。

### 13.7 `pvc_mmap` 到底做了什么（libpvc 反汇编）

`libpvc.so` 导出 `pvc_mmap` / `pvc_mem_open` / `pvc_exmem_cache_flush_dcache`，
并且 `.rodata` 里有 `/dev/exmem`。

```asm
; libpvc.so:0x1058  pvc_mmap(addr, len, prot, flags, fd)
105c  and x5, x0, #~0xfff     ; offset = addr & ~0xfff
1068  and x19, x0, #0xfff     ; page offset
106c  add x1, x19, x1         ; mmap len = len + page offset
1070  mov x0, #0              ; addr hint = NULL
1074  bl  mmap                ; mmap(NULL, len+off, prot, flags, fd, offset)
1078  add x19, x0, x19
1080  csel x0, x19, x0, ne
```

`pvc_mem_open`：

```asm
; libpvc.so:0x10a8
10a8  mov w1,#0x1000
10ac  adrp x2,0x1000
10b0  movk w1,#0x10,lsl#16    ; 0x101000 = O_SYNC
10b4  orr w1,w0,w1            ; flags = 0x101000 | type
10b8  add x0,x2,#0x598        ; "/dev/exmem"
10bc  b  open
```

所以 id 8/9 的语义是：

- `open("/dev/exmem", O_RDWR|O_SYNC)`；
- `mmap(NULL, len+off, PROT_READ|PROT_WRITE, MAP_SHARED, fd, addr&~0xfff)`；
- 直接 `memcpy`/`NFS_read`/`NFS_write`。

这确实是 **/dev/exmem 的物理地址映射**，`prot=3` 是读写，`MAP_SHARED` 让写回驱动可见。
`pvc_exmem_cache_flush_dcache` 在 libpvc 里存在，但 **psm 没有 import 它**，id 8/9 也没有调用；
缓存一致性完全依赖 `/dev/exmem` 驱动的 mmap 属性。

### 13.8 `NFS_write` 是什么

`libnfs.so` 的 `NFS_write`（0x5710）不是直接 `send()` 到网络，而是一个 **VFS 分发器**：

```asm
; libnfs.so:0x5710
5710  ...
5748  adrp x0,0x18000
574c  ldr  x0,[x0,#0xfd0]     ; 全局 mount/VFS op 表指针
5750  ldr  x3,[x0,#0x48]      ; volume->write op
5754  cbz  x3, 0x57a0         ; 没有挂载 -> -ENOSYS
5758  mov  x0,x20             ; fd
575c  mov  w2,w22             ; len
5760  mov  x1,x21             ; buf
5764  blr  x3
```

`libnfs.so` 同时有 `cfs_vol_op`、`cifs_vol_op`、`ftpfs_vol_op`、`nfs_fs_function`，
说明它是 CFS/CIFS/FTP/NFS 的统一文件系统层。`NFS_write` 最终写的是 **当前挂载卷的
write op**，可能是本地 CFS，也可能是网络共享；不是 psm 直接发网络包。

对原语来说，这不影响结论：`NFS_write(fd, buf, len)` 把 `buf` 写进 `fd` 对应的文件；
`NFS_read(fd, buf, len)` 从文件读进 `buf`。文件位置由 fd 的当前 offset 决定，
客户端可以先用 id 10（`NFS_seek64`）设置。

### 13.9 直接调用者：0 个 `bl`，只有 1 个 `blr`

对 `.text` 全表扫描 `bl` 的相对偏移，目标等于 `0x43e970` 的指令：**0 条**。
`0x43e970` 只出现在：

- `.data` 表项 `0x4b7fb0`（id 9 的 func 字段）；
- `0x43f3d4` 的 `blr x1`（间接调用）。

`0x43f330` 的直接调用者也只有一个：

```
0x409560  bl 0x43f330
```

`0x4094f0` 的直接调用者也只有一个：

```
0x44006c  b 0x4094f0
```

所以从 512 B 请求到 `0x43e970` 的路径是 **唯一** 的：

```
0x43f9c8 (type 0x24)
  → 0x440060
  → 0x4094f0
  → 0x43f330
  → table[0x4b7f18 + 9*16]
  → 0x43e970
```

### 13.10 关键问题：cam.fcgi 会不会发 type `0x24`？

**不会。** cam.fcgi 的全部 512 B 请求类型常量只有 4 个：

| cam.fcgi 地址 | type | psm handler | 用途 |
|---|---|---|---|
| `0x402554` | `0x6000` | `0x436bc8` | 通用 CGI/camcmd |
| `0x402620` | `0xa01a` | `0x4242b8` | Bearer/HTTP query |
| `0x402284` | `0x601e` | `0x435588` | firmware 请求 |
| `0x4023fc` | `0xa01f` | `0x424bc0` | firmware/shm 请求 |

- cam.fcgi 里没有任何 `mov w?,#0x24` 来设置 `buf[0]`；
- 4 个请求构造点（`0x402504`、`0x4025d0`、`0x402214`、`0x40238c`）分别写
  `0x6000`、`0xa01a`、`0x601e`、`0xa01f`；
- 其余 send 调用只是把这些 buffer 原样/分片发送，不会改 `buf[0]`。

所以 **HTTP → cam.fcgi → type 0x24 → 0x43e970 这条路在静态上不存在**。
`0xa026` 那条 `0x4240d0` 的路也不会到 `0x43f330`：`0x4240d0` 只处理
`0xa01c..0xa02a` 的事件，分支是 `0x4208c8`/`0x420650`/`0x4205a0`/`0x420b28`/`0x421920`，
没有一处调用 `0x43f330` 或 `0x43e970`。

> **连带修正 §12**：`0xa026` 也不在 cam.fcgi 的 4 种 type 里。§12 的
>「`0xa026` → `0x4240d0` → `0x420650` → `body+0x10/+0x18`」是一条**原始 psm_cgi
> 请求可达、但 cam.fcgi 不发**的链。cam.fcgi 的 exmem 路径实际走的是 **`0xa01a`**
>（`0x401e38` 调 `0x4025d0` 构造，`0x401f4c` 进入 `0x402bc0` 的 `/dev/exmem` mmap 流）。
> 因此 §12 的 +0x10/+0x18 透传结论不能直接套到 HTTP 上；需要把 cam.fcgi 的
> `0x6000` 请求/回复单独抓一次。

### 13.11 psm 的 imports / `/dev` / `open`

`nm -D --undefined-only artifacts/ram/psm.bin`：

```
pvc_mem_open
pvc_mmap
pvc_munmap
pvc_memcpy_from_be
pvc_memcpy_to_be
pvc_convaddr_be2nw
NFS_* (open/read/write/seek/stat/...)
open@GLIBC
fopen@GLIBC
popen@GLIBC
shmget/shmat/shmdt/shmctl
```

**没有**：

- `mmap`（直接系统调用）——只有 `pvc_mmap`；
- `pvc_exmem_cache_flush_dcache`；
- `pvc_mem_open_no_sync`。

psm 的 `.rodata` 里 **没有以 `/dev/` 开头的字符串**（全文件扫描，0 条）。
psm 只有 2 个 `open@plt` 调用点：

- `0x46881c`：`open(x29+0x48, O_RDONLY)`，路径来自 `0x4a0a10` 的字符串（诊断/日志）；
- `0x469888`：`open(x29+0x48, O_RDONLY)`，路径来自调用者的 `stat` 结构（文件读取）。

两者都不是 `/dev/exmem`；`/dev/exmem` 完全由 libpvc 的 `pvc_mem_open` 打开。

### 13.12 结论与利用面

| 问题 | 结论 | 等级 |
|---|---|---|
| `0x43e970` 能从 512 B psm_cgi 请求触达吗 | 能：type `0x24` → `0x4094f0` → `0x43f330` → 表 id 9 | 已验证 |
| `0x43e970` 能从 cam.fcgi/HTTP 触达吗 | 不能：cam.fcgi 只发 `0x6000/0xa01a/0x601e/0xa01f` | 已验证（静态） |
| `0xa026 → 0x4240d0` 能到 `0x43e970` 吗 | 不能：两条独立分支 | 已验证 |
| id 9 是任意物理读吗 | 是：`pvc_mmap(/dev/exmem, addr=req+0x2c, len=req+0x34, RW)` → `NFS_write` | 已验证（libpvc + psm） |
| id 8 是任意物理写吗 | 是：`NFS_read` → `pvc_mmap` 物理内存；且无 64 KiB 检查 | 已验证（libpvc + psm） |
| 有 cache flush 吗 | psm 没 import `pvc_exmem_cache_flush_dcache`；依赖驱动 mmap | 已验证 |
| 远程 HTTP 可利用吗 | 否，除非 cam.fcgi 被改/有隐藏 type 0x24 路径 | 静态负结果 |

**利用面判断**：

1. **远程 HTTP**：这条路是断的。cam.fcgi 的 4 个 type 都是 psm 的「高层 CGI」分支，
   不会进 NFS 文件操作表；`0xa026` 也不到 `0x43e970`。可以彻底放下。
2. **本地 psm_cgi**：`/tmp/unix_sockstream_psm_cgi` 是 psm 用 `bind()` 创建的，
   默认 umask 下通常是 `0755`（root 可读写，其他用户只能读/不能 connect）。
   cam.fcgi 以 root 运行，所以它能连；普通本地进程大概率不能。
   如果运行期 socket 是 `0777`，则任何本地进程都能发 type `0x24`，
   直接获得 root 的任意物理读写；这需要在设备上 `ls -l` 确认。
3. **cam.fcgi 以外的客户端**：目前 rfs1/rfs2 里只有 cam.fcgi 引用了
   `/tmp/unix_sockstream_psm_cgi` 字符串；没有发现第二个客户端。
   所以 type `0x24` 更像是 **遗留/内部调试路径**，不是现网 HTTP 链路。

### 13.13 下一步（如果还要继续）

1. 在设备上 `ls -l /tmp/unix_sockstream_psm_cgi`，确认 socket 权限；
   如果非 `0777`，本地非 root 路径也可放下。
2. 如果仍想确认 cam.fcgi 是否有动态 type，抓一次 cam.fcgi 的 512 B 请求，
   看 `buf[0]` 是否只出现 4 种值；静态上已经是否定。
3. 如果关注本地 root 原语，构造 type `0x24` + proc `8/9` 的 512 B 请求：
   - proc 8：`+0x24` 填一个可读文件 fd，`+0x2c` 填目标物理地址，`+0x34` 填长度；
   - proc 9：`+0x24` 填一个可写文件 fd，`+0x2c` 填源物理地址，`+0x34` 填长度（<=64 KiB）；
   - 先用 proc 5 open、proc 10 seek 设置文件位置。
   这需要 root 或 socket 可写权限；没有这些权限，原语不可用。

> 最终一句话：**`0x43e970` 的 `pvc_mmap` + `NFS_write` 是真的任意物理读写原语，
> 但它只挂在 psm_cgi 的 type `0x24` 下；cam.fcgi 不发 `0x24`，所以 HTTP 不可达。
> 这是一条本地 root-only 的遗留路径，不是远程利用链。**

---

## 14. type `0x6000` handler `0x436bc8`：HTTP 可控，但不是地址回复

> 本节回答：**`0x436bc8` 能不能被 HTTP 控制？它是不是 exmem 物理地址回复的来源？**
>
> 结论：
>
> 1. **`0x436bc8` 能被 HTTP 控制**：cam.fcgi 的 `0x6000` 请求来自普通
>    `/cam.cgi` GET/POST，字段是 `REMOTE_ADDR`、`HTTP_X_SESSION_ID`、`QUERY_STRING`。
> 2. **但 `0x436bc8` 不写回复的 `+0x10/+0x18`**。它只读请求、做字符串/IP/命令白名单
>    判断，然后调用 `0x42bc48` 发一个 **字符串状态事件**；整个函数没有
>    `pvc_mmap`、`NFS_*`、`/dev/exmem`，也没有任何 64 位地址写入。
> 3. **所以「`0x6000` → `0x436bc8` → 回复 +0x10 物理地址」不成立。**
> 4. **更重要的更正**：cam.fcgi 的 exmem 路径不是 `0x6000`，而是 **`0xa01a`**
>    （`0x401e38` 调 `0x4025d0` 构造，`0x401f4c` 进 `0x402bc0` 的 `/dev/exmem` mmap 流）。
>    `0x6000` 是普通 `/cam.cgi` 分支（`0x402504` 构造，`0x401c40`）。
>    因此 +0x10/+0x18 的来源要去 `0xa01a` / `0x4242b8` 找，不在 `0x436bc8`。

### 14.1 先更正 cam.fcgi 的两条分支

cam.fcgi 里两个构造点紧挨着，但类型不同：

| 构造点 | type | 触发分支 | 用途 |
|---|---|---|---|
| `0x402504` | `0x6000` | `0x401c24`（普通 `/cam.cgi`） | `REMOTE_ADDR` + `HTTP_X_SESSION_ID` + `QUERY_STRING` |
| `0x4025d0` | `0xa01a` | `0x401e38`（`0x401df4` 分支） | `REMOTE_ADDR` + `HTTP_AUTHORIZATION` + `HTTP_RANGE` + `SCRIPT_NAME` |

`0x4025d0` 的指令：

```
40261c  ldr x0,[x29,#0x18]
402620  mov w1,#0xa01a
402624  str w1,[x0]
402628  str wzr,[x0,#0x4]
402630  ... strlen(REMOTE_ADDR) <= 0xf
402648  add x0,x0,#0x10
402650  strcpy(buf+0x10, REMOTE_ADDR)
402658  ... strlen(SCRIPT_NAME) <= 0x120
40267c  add x0,x0,#0xe8
402688  strcpy(buf+0xe8, SCRIPT_NAME)
```

而 `0x402504` 是：

```
402550  mov w1,#0x6000
402558  str w1,[x0]
40255c  str wzr,[x0,#0x4]
402564  ... strlen(REMOTE_ADDR) <= 0xf
402580  strcpy(buf+0x10, REMOTE_ADDR)
40258c  ... strlen(QUERY_STRING) <= 0x120
4025b0  strcpy(buf+0xe8, QUERY_STRING)
```

`0x401e38` 调用的是 `0x4025d0`，所以 exmem 路径是 **`0xa01a`**。
`0x401c24` 调用的是 `0x402504`，这才是 `0x6000`。

### 14.2 `0x436bc8` 读哪些请求偏移

`0x436bc8` 的入口到主分支：

```
436bc8  stp x29,x30,[sp,#-0x1d0]!
436bd4  cbz x1, error
436be8  bl  0x447f58              ; 返回全局字符串缓冲 0x4e0ae0
436bf0  ldrsb w0,[x19,#0xe8]      ; ★ 请求 +0xe8 首字节
436bf4  cbnz w0, 0x436c30
...
436c3c  ldr w0,[x22,#0x7b4]       ; 日志开关
436c40  strb wzr,[x19,#0x1fa]     ; ★ 请求 +0x1fa = 0（强制截断）
436c48  ldrsb w0,[x19,#0x10]      ; ★ 请求 +0x10 首字节
436c4c  cbz w0, 0x436d2c
436c50  add x23,x19,#0xe8         ; x23 = 请求 +0xe8
436c54  add x24,x19,#0x10         ; x24 = 请求 +0x10
436c58  strb wzr,[x19,#0x37]      ; ★ 请求 +0x37 = 0
436c5c  strcmp(x24, "127.0.0.1")  ; 0x474528
```

读取的请求偏移：

| 偏移 | 用途 |
|---|---|
| `+0x08` | `seq`/请求 id，传给 `0x42bc48` |
| `+0x10` | 字符串，最大 15 B；cam.fcgi 填 `REMOTE_ADDR`；与 `"127.0.0.1"` 比较 |
| `+0x37` | **写 0**（字符串截断） |
| `+0xb8` | 字符串，最大 31 B；cam.fcgi 填 `HTTP_X_SESSION_ID` |
| `+0xe8` | 字符串，最大 0x121 B；cam.fcgi 填 `QUERY_STRING` |
| `+0x1fa` | **写 0**（强制截断） |

它**没有**读 `+0x18`、`+0xd8`、`+0xe0`，也没有读 `+0x2c/+0x34` 之类的地址/长度字段。

### 14.3 `0x436bc8` 写哪些回复偏移

**直接写：0 个回复字段。** 整个 `0x436bc8..0x437a00` 范围内，除了栈保存
（`[sp,#0x18]`、`[x29,#0x10]`）和请求内的 `+0x1fa/+0x37`，没有任何
`str x?, [reply,#0x10]` 或 `str w?, [reply,#0x18]`。

它的返回路径是：

```
436ca8  mov w2,w21          ; fd/连接 id
436cac  mov w0,#1           ; status = 1
436cb0  ldr w1,[x19,#8]     ; seq
436cb4  b 0x436d38
436d38  mov w20,#0
436d3c  bl 0x42bc48         ; ★ 只发状态事件
436d40  ...
436d58  ret
```

`0x42bc48` 做的是：

```
42bc48  ...
42bcdc  bl 0x45a570          ; w0=status, &string, &len
42bcf0  mov w0,#0x6000
42bcf4  bl 0x449e48          ; 发 type 0x6000 事件，x3=string, w4=len
```

`0x45a570` 是 `asprintf("%s", 0x4392d8(status))`，生成的是**字符串**（错误/状态文本）。
`0x449e48` 再走 `0x449d38` 的 512 B 事件构造：

```
449dac  stp w23,w24,[x19]     ; +0x00 type, +0x04 1
449db0  str w22,[x19,#0x8]    ; +0x08 seq
...
449e20  str wzr,[x19,#0x10]   ; +0x10 = 0（inline 标志）
449e30  str w20,[x19,#0x18]   ; +0x18 = 字符串长度
449e38  add x0,x19,#0x1c
449e44  b memcpy              ; 字符串放在 +0x1c
```

所以在 `0x6000` 的回复里：

- `+0x10` 是 **0**（inline 标志），不是地址；
- `+0x18` 是**字符串长度**，不是物理长度；
- `+0x1c` 起才是字符串内容。

如果事件长度 > 0x1c0，`0x449d38` 会改成 `+0x10=1`、`+0x18=len`、`+0x1c=shm id`；
仍然不是物理地址。

**结论：`0x436bc8` 及其直接回复路径不产生 `+0x10=4`、也不产生 `+0x10=u64` 地址。**

### 14.4 有没有地址校验

`0x436bc8` 没有任何地址/长度/对齐校验，因为它根本不处理地址。它做的检查只有：

1. `+0xe8` 非空、`+0x10` 非空；
2. `strcmp(req+0x10, "127.0.0.1")`；
3. `0x448028(req+0x10)`：网络模式/MAC 检查（`NETUTIL_GetMacAddrFromIp`）；
4. `0x435490(req+0xe8)`：把查询字符串映射到命令 id（表 `0x4840f8`，最多 0x1d 项）；
5. 命令 id 的 jump table（`0x436ee0` + `0x4840b8` 的 16 位偏移）。

这些都是**字符串白名单/IP 检查**，不是地址校验。它们只能限制“允许哪些命令”，
不能把一个地址限制在安全范围。

### 14.5 cam.fcgi 的 `0x6000` 请求填了什么

`0x402504` + `0x4029a8` 构造的 512 B：

| 偏移 | 值 | 来源 | HTTP 可控？ |
|---|---|---|---|
| `+0x00` | `0x6000` | 常量 | 否 |
| `+0x04` | `0` | 常量 | 否 |
| `+0x08` | `0` | `memset` | 否 |
| `+0x10` | `REMOTE_ADDR`（≤15 B） | CGI 环境变量，TCP 对端地址 | 否（服务端填充） |
| `+0xb8` | `HTTP_X_SESSION_ID`（≤31 B） | HTTP 头 | 是 |
| `+0xe8` | `QUERY_STRING`（≤0x120 B） | URL query | 是 |

触发方式：普通 `GET /cam.cgi?<query>`（或 POST），例如 `mode=getstate`。
`0x436bc8` 会把 `QUERY_STRING` 用 `0x435490` 映射成命令 id；未识别的命令返回状态 1/2。
**它不会把 query 字符串解释成地址。**

### 14.6 `0x6000` 是不是像 `0xa01f` 一样只回固定地址？

**不是。** `0xa01f`（`0x424bc0`）至少会：
- 设全局状态 `0xf014`；
- `shmget` 拿 shm id；
- 回一个带 `shm id` 的 0x208 包。

`0x6000`（`0x436bc8`）连“地址”这个概念都没有：
- 它回的是**状态字符串**（JSON/错误文本），`+0x10` 是 inline 标志，`+0x18` 是字符串长度；
- 没有 `pvc_mmap`、没有 `NFS_*`、没有 `/dev/exmem`、没有 `shmget`；
- 没有固定的物理地址常量。

所以 `0x6000` 不是“固定地址回复”，而是**字符串命令路由器**。

### 14.7 那真正的 exmem `+0x10/+0x18` 从哪来？

cam.fcgi 的 exmem 路径是 `0xa01a`，请求字段是：

| 偏移 | 值 | 来源 |
|---|---|---|
| `+0x00` | `0xa01a` | 常量 |
| `+0x04` | `0` | 常量 |
| `+0x08` | `0` | `memset` |
| `+0x10` | `REMOTE_ADDR`（≤15 B） | TCP 对端 |
| `+0xb8` | `HTTP_AUTHORIZATION`（≤31 B） | HTTP 头 |
| `+0xd8` | `HTTP_RANGE` 的第一个数（u64） | `Range: bytes=start-end` 的 `start` |
| `+0xe0` | `HTTP_RANGE` 的第二个数（u64） | `Range: bytes=start-end` 的 `end` |
| `+0xe8` | `SCRIPT_NAME`（≤0x120 B） | URL path |

psm 的 `0xa01a` handler `0x4242b8`：

- 直接读 `+0xe8`（`SCRIPT_NAME`）、`+0x10`（`REMOTE_ADDR`）、`+0xb8`（`HTTP_AUTHORIZATION`）；
- **没有直接读 `+0xd8/+0xe0`**；
- 不直接调用 `pvc_mmap`/`NFS_*`；
- 按 `SCRIPT_NAME` 的命令 id 走一个巨大的子 handler 表（`0x4246f4..0x424ac8` 等）。

目前找到的唯一直接读 `+0xd8/+0xe0` 的函数是 **`0x41fa00`**：

```
41fa70  ldr x0,[x19,#0xe0]     ; end
41fa7c  ldr x22,[x19,#0xd8]    ; start
41fa80  cmp x0,x22
41fa90  sub x22,x0,x22         ; length = end - start + 1
41fabc  str x22,[x0,#0x18]     ; 写入全局 0x4ba9e8+0x18
```

它把 `(start,end)` 变成**长度**，写进全局 `0x4ba9e8` 的 `+0x18`。
这很像 exmem 的“范围描述”，但 **`0x41fa00` 不在 `0x4242b8` 的直接 `bl` 列表里**；
它是否由 `0xa01a` 的某个子命令/函数指针触达，静态还没证明。

**因此对真正的 exmem 路径，目前只能写：**

- `HTTP_RANGE` 是唯一进入 512 B 请求的 HTTP 数值（`+0xd8/+0xe0`）；
- psm 的 `0x4242b8` 顶层不直接把它复制到回复 `+0x10/+0x18`；
- `0x41fa00` 会把它变成长度，但是否被 `0xa01a` 触达未证明；
- 回复 `+0x10/+0x18` 的最终构造点还没有静态定位。

补充一个关键线索：cam.fcgi 在 `0x402dc8` 检查的是 **回复 type == `0xa01e`**：

```
402dc8  ldr  w1,[x0]        ; reply[0]
402dcc  mov  w0,#0xa01e
402dd0  cmp  w1,w0
402dd4  b.ne 0x402de4
402dd8  mov  w0,#1
402ddc  str  w0,[x29,#0x48] ; success
```

psm 侧 `0xa01e` 的路径是 `0x4240d0` → `0x4208c8`/`0x420650`。
`0x420650` 正是把上游事件的 `+0x10`（u64）和 `+0x18`（u32）**原样复制**到
转发包的那段代码（§12.3 路径 A）：

```
42068c  ldr x3,[x20,#0x10]   ; 上游 +0x10
420698  str x3,[x29,#0x40]   ; 回复 +0x10
420688  ldr w0,[x20,#0x18]   ; 上游 +0x18
42069c  str w0,[x29,#0x48]   ; 回复 +0x18
```

如果 `x20` 是 **RTOS/共享内存**给的事件，那么地址来自 RTOS，不是 HTTP；
如果 `x20` 是 cam.fcgi 的 `0xa01a` 请求，那才是 HTTP 透传。
`0x420650` 的调用者是 `0x4240d0` 的 `0xa026` 分支，不是 `0xa01a`；
所以更可能是 **cam.fcgi 0xa01a → psm 内部 → RTOS 0xa01e → 回复**，
地址由 RTOS 填，HTTP 只决定范围/长度。这个推断需要抓 `0xa01a→0xa01e`
的转换点才能定案。

**不能据此写「HTTP → 任意物理内存读成立」。**

### 14.8 结论表

| 问题 | 结论 | 等级 |
|---|---|---|
| `0x436bc8` 能被 HTTP 控制吗 | 能，普通 `/cam.cgi` 的 `0x6000` 请求 | 已验证 |
| 它读请求哪些偏移 | `+0x08/+0x10/+0xb8/+0xe8`，并写 `+0x37/+0x1fa=0` | 已验证 |
| 它写回复 `+0x10/+0x18` 吗 | **不写**；回复 `+0x10` 是 inline 标志，`+0x18` 是字符串长度 | 已验证 |
| 它有地址校验吗 | 没有地址处理；只有字符串/IP/命令白名单检查 | 已验证 |
| `0x6000` 是固定地址回复吗 | **不是**；是字符串命令路由器 | 已验证 |
| cam.fcgi exmem 路径是 `0x6000` 吗 | **不是**；是 `0xa01a`（`0x4025d0`） | 已验证 |
| `0xa01a` 的 `+0x10/+0x18` 来自 HTTP 吗 | 未证明；唯一 HTTP 数值是 `HTTP_RANGE` 的 `+0xd8/+0xe0`，复制点未定位 | 未证明 |
| HTTP → 任意物理内存读成立吗 | **不成立（至少目前不能写成立）** | 负结果 |

### 14.9 如果还要确认 `0xa01a` 的回复

最小抓取方法（psm 是 ET_EXEC，地址固定）：

1. 在 psm 里下断：
   ```
   gdb -p <psm_pid>
   b *0x4242b8 if *(unsigned int*)$x1 == 0xa01a
   commands
     x/64wx $x1
     continue
   end
   ```
   这会打印 `0xa01a` 请求的 512 B，重点看 `+0xd8/+0xe0` 是否等于 HTTP `Range` 的 start/end。
2. 在回复发送点下断：
   ```
   b *0x458070
   commands
     x/64wx $x1
     continue
   end
   ```
   `0x458070(fd, body)` 的 `body` 是 512 B 事件体；看 `+0x10/+0x18` 是否等于请求的
   `+0xd8/+0xe0`，还是固定常量。
3. HTTP 侧发：
   ```
   GET /media/gallery/info HTTP/1.1
   Range: bytes=<A>-<B>
   ```
   （或 `/media/transfer/info`、`/media/transfer/notify`；以 cam.fcgi `0x401e50` 的分支为准）
4. 如果回复 `+0x10` 等于固定值/全局变量，而不是 `A`/`B` → 这条 HTTP 任意物理读关闭；
   如果等于 `A`（或 `A` 的某种变换） → 才能写「HTTP Range → 物理地址」。

> 最终一句话：**`0x436bc8` 确实是 HTTP 可达的，但它只是字符串命令路由器，
> 不产生 `+0x10/+0x18` 地址回复；把它当成 exmem 泄露点是把 `0x6000` 和 `0xa01a`
> 搞混了。真正的 exmem 回复在 `0xa01a`，其地址来源目前静态未证明，
> 需要一次 `0xa01a` 请求/回复的真机 dump。**
