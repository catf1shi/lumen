# RTOS 世界固件分析：`0x4_1EE00000` 1 MiB 窗口

> 建立日期：2026-11-29　|　分析者：离线静态分析（未接触相机、未做任何网络/串口操作）
> 对象：`artifacts/ram/rtos_1ee00000.bin`（1,048,576 B，PA `0x4_1EE00000`）
> 旁证：`rtos_tail.bin`、`rtos_cand_1cb00000_64k.bin`、`bootrom.bin`、`dram_snap_A/B.bin`
> 结论摘要：**这是 ARM64（AArch64）应用/中间件层代码，不是启动代码、不是中断/驱动入口，也不是像素处理内核。** 它运行在单一地址空间内（所有内核服务都是普通 `bl` 调用，全窗口 0 条 `svc`），代码里出现的绝对指针一律等于「物理地址 − `0x3_00000000`」，这强烈指向执行核看到的 DRAM 位于 VA `0x1_00000000`。

证据等级沿用本仓库 `docs/61` 的定义：**A** = 可由现有二进制逐字节复核；**B** = 多条静态证据支持但无运行态闭环；**C** = 候选假设。

---

## 〇、一页速览

| 问题 | 结论 | 等级 |
|---|---|---|
| 是 ARM64 吗 | 是。1 MiB 内 241,933/262,144 字（**92.29 %**）被 LLVM 解码为合法 A64 指令，所有 `b`/`bl` 目标 4 字节对齐，函数边界干净 | A |
| 代码连贯吗 | 连贯。91.8 % 的 `bl` 目标前一个字是零填充或字面量池；只有 11 例（0.7 %）落在别的函数体内 | A |
| 是镜像起点吗 | **不是**。文件偏移 0 处是函数中段（`mov w0,#6` → `b 0x41EDFFEA4`，且函数序言 `sub sp,sp,#0x420` 在窗口之外） | A |
| 入口在哪 | 不在本窗口。全窗口 **0** 条 `mrs`/`msr`/`dsb`/`isb`/`wfi`/`eret`/`svc`（含原始编码校验），G9M2 的 `mrs x0, mpidr_el1`（`0xD53800A0`）**0 命中** | A |
| 有向量表吗 | 无。2 KiB 对齐 × 16 槽 × 128 B 扫描，最大命中 7/16（显然不是向量表） | A |
| 有字符串吗 | 无。921 个 ASCII 串全是指令字节误判（形如 `@y` + `B` + `yy.@` 的操作码字节），无 `%s`/`%d`/`RTOS`/`task` 等真串 | A |
| 有镜像头吗 | 窗口内没有任何头部特征；窗口本身也不是镜像基址 | A |
| 内部结构 | 大量字面量池（**6,311** 个 64 位绝对指针，占 4.8 %），含 618 项的矩形指针大表、116 项的「数据指针+代码指针」混合表、32 字节周期的 accessor 记录表、多条 `adrp+ldr+b` 远跳 thunk | A（结构）/B（语义） |
| 是什么 | 相机控制/参数层的 C 代码：按 ID 分派、查表、结构体读写、标量浮点算参数，**644 处带源码行号的日志调用**（行号 39–16466） | B |
| 有 MMU 吗 | **必须存在某种 VA→PA 平移**（否则 6,311 个绝对指针全部不可解引用）；是 MMU 还是 SoC 硬件别名，离线无法区分，需一次读实验 | B |
| 代码/数据边界 | 本窗口几乎全是 `.text` + 内嵌字面量池；`.data/.rodata` 在**别处**（`0x4_212xxxxx` 等） | A |

---

## 一、工具链与可复现基线

### 1.1 为什么不用 `llvm-objdump -b binary`

README 式的 `objdump -b binary -m aarch64` 是 **GNU binutils** 的语法；Xcode 自带的是 LLVM 版，不接受 `-b`/`-m`，也不接受裸二进制。本仓库机器上也没有 `binutils`/`aarch64-linux-gnu-objdump`，且不允许联网安装。

解决办法：把裸 dump 包一层最小 ELF64（1 个 `PT_LOAD` + 1 个 `.text`，`sh_addr` = dump 的物理地址），`llvm-objdump -d` 就会输出带正确地址的反汇编，`b`/`bl`/`adrp` 的立即数直接就是物理地址，可以跨 dump 对比。

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump

python3 analysis/tools/raw2elf.py artifacts/ram/rtos_1ee00000.bin work/rtos/rtos_1ee.elf 0x41EE00000
$OJ -d --print-imm-hex --disassemble-zeroes work/rtos/rtos_1ee.elf > work/rtos/rtos_1ee.dis
wc -l work/rtos/rtos_1ee.dis      # 262150 = 262144 条指令 + 6 行表头

# 任意范围反汇编（示例：窗口头部 0x80 字节）
$OJ -d --print-imm-hex --no-show-raw-insn \
    --start-address=0x41EE00000 --stop-address=0x41EE00080 work/rtos/rtos_1ee.elf
```

`analysis/tools/raw2elf.py` 的输出示例：

```
work/rtos/rtos_1ee.elf: 1048576 bytes @ 0x41ee00000
```

### 1.2 分析工具（本仓库新增，全部可离线重跑）

| 文件 | 作用 |
|---|---|
| `analysis/tools/raw2elf.py` | 裸二进制 → 最小 ELF64（给定 vaddr） |
| `analysis/tools/a64.py` | 库：驱动 objdump、解析成 `Insn`、分支目标/立即数/类别分类、编码级判定 |
| `analysis/tools/structure.py` | 4 KiB 密度图、零区、代码↔非代码跳变点 |
| `analysis/tools/flow.py` | `bl`/`b` 目标分布、函数边界质量、序言普查、间接分支 |
| `analysis/tools/ptrs.py` | 64 位绝对指针普查、连续指针段（表）、目标分桶 |
| `analysis/tools/xref.py` | 用「指针+`0x3_00000000`」落到本窗口，检验是否命中函数入口 |
| `analysis/tools/dataref.py` | 还原 `adrp+ldr` 字面量池槽位，并反查「谁引用了 X」 |
| `analysis/tools/consts.py` | 常量搜索（原始 u16/u32/u64 **且** 指令立即数两条路） |

`a64.py` 的关键设计：**不自己写解码器**，而是把 LLVM 当"合法性判决器"——它解不出的字打 `<unknown>`，零字打 `udf #0x0`。于是每个 4 字节字都有一个可信的「是不是真指令」的判定，统计才有意义。

### 1.3 语料与校验和

```bash
shasum -a 256 artifacts/ram/rtos_1ee00000.bin artifacts/ram/rtos_tail.bin \
                artifacts/ram/rtos_cand_1cb00000_64k.bin artifacts/ram/bootrom.bin
```

| 文件 | 大小 | SHA-256（前 16） | 起始 PA |
|---|---|---|---|
| `rtos_1ee00000.bin` | 1,048,576 | `032ee115dba61bb4…` | `0x4_1EE00000` |
| `rtos_tail.bin` | 262,144 | `706da9cd756f3cdd…` | `0x4_20D00000` |
| `rtos_cand_1cb00000_64k.bin` | 65,536 | `c469846302e0a43f…` | `0x4_1CB00000` |
| `rtos_cand_1ee00000_256k.bin` | 262,144 | `0c3a2fd22b2d54b6…` | `0x4_1EE00000`（1 MiB 的前 256 KiB，内容为子集） |
| `bootrom.bin` | 65,536 | `cb299e90bb264b7c…` | `0x0` |

**先纠正一条流传的数字**：任务描述里的「1 MB 内 `bl`=4372、`ret`=1190、`nop`=332」实际是**前 256 KiB** 的计数，不是 1 MB。整 1 MiB 的真值是 `bl`=20418、`ret`=3538、`nop`=1243，逐块（256 KiB 一块）统计刚好复现旧数字：

```bash
python3 - <<'EOF'
import struct
w = struct.unpack_from('<262144I', open('artifacts/ram/rtos_1ee00000.bin','rb').read(), 0)
for k in range(4):
    seg = w[k*65536:(k+1)*65536]
    print(k, sum(1 for x in seg if x>>24==0x94),
              sum(1 for x in seg if x==0xD65F03C0),
              sum(1 for x in seg if x==0xD503201F))
# 0 4372 1190 332   <- 与旧「已知事实」完全一致
# 1 4605  834 375
# 2 5077  988 354
# 3 6364  526 182
EOF
```

后续所有结论按 1 MiB 全窗口重新统计。

---

## 二、反汇编质量、代码连贯性、函数边界

### 2.1 1 MiB 的字节预算：几乎全是 `.text` + 内嵌字面量池

```bash
python3 - <<'EOF'
import struct, sys; sys.path.insert(0,'analysis/tools'); import a64
blob = open('artifacts/ram/rtos_1ee00000.bin','rb').read()
ins  = a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000)
words = struct.unpack_from('<262144I', blob, 0); n = len(words)
code = sum(i.code for i in ins)
print(f"总字 {n}")
print(f"  可解码指令            {code:7d}  {100*code/n:5.2f}%")
print(f"  零字 0x00000000       {sum(1 for w in words if w==0):7d}  {100*sum(1 for w in words if w==0)/n:5.2f}%")
print(f"  字 == 0x00000001      {sum(1 for w in words if w==1):7d}  {100*sum(1 for w in words if w==1)/n:5.2f}%   <- 64 位指针的高半")
print(f"  <unknown>             {sum(1 for i in ins if i.mn=='<unknown>'):7d}  {100*sum(1 for i in ins if i.mn=='<unknown>')/n:5.2f}%   <- 多半是指针低半")
EOF
```

实测：

| 类别 | 字数 | 占比 |
|---|---|---|
| 可解码 A64 指令 | 241,933 | **92.29 %** |
| 全零字（填充/`.bss` 洞） | 8,585 | 3.27 % |
| 字面量 `0x00000001`（64 位指针的高半） | 6,341 | 2.42 % |
| `<unknown>`（不能解码，绝大多数是指针低半） | 5,037 | 1.92 % |
| 其它 udf/小整数 | 248 | 0.09 % |

**含义（A 级）**：这 1 MiB 里**没有独立的 `.rodata`/`.data` 段**。数据以「字面量池」形式**嵌在代码之间**（每个函数后面跟几个 8 字节槽）。真正的 `.data/.bss` 在别处（见 §4.2、§十 #2）。

补充判据：90.1 % 的指令「前后两个相邻字也都是指令」（`236,239/262,144`），说明线性反汇编是准的、没有整体错位。

### 2.2 函数边界质量：干净

```bash
python3 analysis/tools/flow.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 --top 15
```

关键输出（节选）：

```
bl=20418  b=8142  b.cc=12724  cbz/tbz=5779  misaligned targets=0

-- bl target location --
  inside window :  12836 ( 62.9%)
  below  window :   4874 ( 23.9%)   min 0x41cb1edc0
  above  window :   2708 ( 13.3%)   max 0x41fc50f50

-- 1569 distinct in-window bl targets (function candidates) --
-- is the word before each bl target a plausible function boundary? --
    zero filler                 1015  ( 64.7%)
    udf (data)                   425  ( 27.1%)
    ret                           80  (  5.1%)
    b (tail-call/gap)             38  (  2.4%)
    inside another function       11  (  0.7%)
-- spawn between consecutive bl targets (n=1568) --
  median 192  p10 32  p90 1472  max 28064
  distinct targets per KiB: 1.53
```

- **0 例非 4 字节对齐的分支目标**（若反汇编错位，这个数会立刻爆掉）。
- **91.8 %** 的被调用函数前一个字是零填充或字面量池 → 边界干净；只有 **11 例（0.7 %）** 落在别的函数中间（多半是我的「前一个字」判据太弱，而不是真错位）。
- 1 KiB 内 1.53 个被调用函数、函数间距中位数 192 B → 典型的「中等粒度 C 函数」密度（GCC/Clang `-O2` 的常规形态）。
- 调用频率极不均衡：最热的 `0x41EEA52D0` 被调用 **2784 次**，第二 `0x41EEC85E0` 617 次，然后 326/322/242/219……典型的「utilities + 业务」分布。

### 2.3 序言与 ABI 指纹

```bash
python3 - <<'EOF'
import sys; sys.path.insert(0,'analysis/tools'); import a64
ins = a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000)
print("stp x29,x30,[sp,#-N]! (frame pointer) :", sum(1 for i in ins if i.mn=='stp' and 'x29, x30' in i.ops))
print("stp ... [sp,#-N]! (pre-index)         :", sum(1 for i in ins if i.mn=='stp' and '[sp, #-' in i.ops))
print("str x30,[sp,#-N]!                     :", sum(1 for i in ins if i.mn=='str' and i.ops.startswith('x30, [sp, #-')))
print("sub sp,sp,#N                          :", sum(1 for i in ins if i.mn=='sub' and i.ops.startswith('sp, sp, #')))
print("paciasp / bti                         :", sum(1 for i in ins if i.mn in ('paciasp','bti')))
print("blr / br                              :", sum(1 for i in ins if i.mn=='blr'), "/", sum(1 for i in ins if i.mn=='br'))
EOF
```

- **`stp x29, x30, [sp, #-N]!` = 0**：完全省略帧指针（`-fomit-frame-pointer`，`-O2` 默认）。
- 帧内省：`stp ...,[sp,#-N]!` 1161、`str x30,[sp,#-N]!` 328、`sub sp,sp,#N` 275，最大栈帧 `0xfd0`（4032 B）。
- **无 PAC/BTI**（`paciasp`/`bti` = 0）→ 老工具链或未开分支保护，对 detour 是利好。
- 间接调用：`blr` 279、`br` 30（共 309 处），占 `bl` 的 1.5 % → 以直接调用为主，函数指针用得克制。

### 2.4 窗口起点确实是函数中段

```
41ee00000: 528000c0  mov  w0, #0x6
41ee00004: f94013f7  ldr  x23, [sp, #0x20]
41ee00008: b903d3e0  str  w0, [sp, #0x3d0]     ; 帧内偏移 0x3d0
41ee0000c: 17ffffa6  b    0x41EDFFEA4           ; ← 向上跳出窗口 0x15C 字节
...
41ee00030: 911083ff  add  sp, sp, #0x420
41ee00034: d65f03c0  ret
41ee00038: 000000011e7d1170                     ; ← 8 字节字面量（指针槽）
41ee00040: d10d83ff  sub  sp, sp, #0x360         ; ← 下一个函数开始
```

判据链（A 级）：
1. `add sp,sp,#0x420` 出现在 0x30，但对应 `sub sp,sp,#0x420` **不在**窗口内 → 函数头在 `0x4_1EE00000` 以下；
2. 0x0C 的 `b 0x41EDFFEA4` 直接往上跳 0x15C 字节 → 该函数体跨越窗口边界；
3. 独立的旁证：`docs/62` 已实测 `0x4_1EDFF6B0` 是一段合法函数序言（`stp x19,x20,[sp,#-0x20]!`），且它的 `bl 0x4_1EE2A2A0` 落在本窗口内、目标合法。

⇒ **`0x4_1EE00000` 不是任何镜像/模块的起点，只是抓取窗口的边界。** 这是本次分析最重要的负面结论之一：想找入口，必须往前 dump。

---

## 三、指令分布与代码性质

### 3.1 类别直方图

```bash
python3 - <<'EOF'
import sys, collections; sys.path.insert(0,'analysis/tools'); import a64
ins = a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000)
c = collections.Counter(a64.category(i.mn) for i in ins)
for k,v in c.most_common(): print(f"{k:9} {v:7d} {100*v/len(ins):5.2f}%")
print(a64.fmt_hist(collections.Counter(i.mn for i in ins if i.code), sum(i.code for i in ins), 20))
EOF
```

| 类别 | 数量 | 占比 |
|---|---|---|
| logic（mov/orr/and/tst…） | 54,110 | 20.64 % |
| load | 48,732 | 18.59 % |
| arith（add/sub/cmp） | 33,906 | 12.93 % |
| store | 29,184 | 11.13 % |
| **bl** | 20,418 | 7.79 % |
| b.cond | 12,724 | 4.85 % |
| adrp/adr | 8,845 | 3.37 % |
| b | 8,142 | 3.11 % |
| simd/fp 类 | 6,321 | 2.41 % |
| cbz/tbz | 5,779 | 2.20 % |
| **ret** | 3,538 | 1.35 % |
| muldiv | 2,430 | 0.93 % |
| csel | 2,998 | 1.14 % |
| nop | 1,243 | 0.47 % |
| blr / br | 279 / 30 | 0.12 % |

Top 助记符：`mov=45780, ldr=31565, bl=20418, str=17560, add=17118, cmp=12424, adrp=8815, b=8142, ldp=6955, b.eq=5584, and=5547, stp=5353`。

**读法（B 级）**：
- `bl/1k = 77.9`，比通常的编译产物（30–50）高很多，且 `bl:ret = 5.8:1` → **调用非常密集**：大量短小的封装函数、getter/setter、逐层转发的 API。这是「业务/控制层」而不是「算法内核」的指纹。
- 访存占比 `load 18.6 % + store 11.1 % = 29.7 %`，`ldp/stp` 合计 12,308 → 结构体拷贝/字段读写多。
- `adrp 8,815`（每 30 条指令一次）→ 频繁访问全局量；配合 §4.1 的 6,311 个字面量指针，说明**全局状态极多**。
- `csel 2,998`、`cmp 12,424`、`b.eq 5,584` → 大量条件判断/状态机。

### 3.2 浮点是真的，但是**标量、参数级**的，不是 NEON 像素流水

先要注意陷阱：**指针低半会伪装成 FP 指令**。例如 `0x41EE279C8: fdiv d24, d14, d29` 前后全是 `<unknown>`/`udf #0x1` 的指针槽——它是数据，不是代码。

```bash
python3 - <<'EOF'
import sys, re, collections; sys.path.insert(0,'analysis/tools'); import a64
ins = a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000)
by = {i.addr:i for i in ins}
data = lambda i: i is None or i.mn in ('<unknown>','udf') or i.word == 0
FP = lambda i: i.code and (i.mn[0]=='f' or i.mn.startswith(('scvt','ucvt')) or re.search(r'\bv\d+\.', i.ops))
fp = [i for i in ins if FP(i)]
clean = [i for i in fp if not any(data(by.get(i.addr+d)) for d in (-8,-4,4,8))]
print("匹配 FP/SIMD 的字:", len(fp), " 其中四邻无数据字的:", len(clean))
print(collections.Counter(i.mn for i in clean).most_common(18))
EOF
```

结果：6,536 个字「像 FP/SIMD」，剔除紧邻数据字的之后剩 **5,109**（约 2 %）。
（与 §3.1 表里的 6,321 差 215：§3.1 是**按助记符分类**，`ldr d0,…`/`str s1,…` 被算进了 load/store；本节**按操作数正则**，把带 `v/s/d/q` 寄存器的都算进来。两个口径都说明「FP 相关 < 3 %」。）

分布为

`fmov=1076, scvtf=886, fdiv=494, fmul=484, fcmpe=323, movi=288, fcvtzs=227, fadd=204, fcvtzu=190, fsub=175, ucvtf=112, dup=85, fneg=83, fmadd=74, fmsub=36, fcvt=59, fcsel=35`

**读法（B 级）**：`fmov + scvtf + fcvtzs + fcvtzu`（约 2,300）远多于 `fmadd`（74），且几乎全是单精度标量（`s`）。这是「整数↔浮点换算 + 除法比值」的参数运算形态（增益、比例、曝光/对焦系数），**不是**图像卷积/滤波（那会是 `fmadd`/`fmla` 与 NEON 指令占绝对多数）。

代码实例（**真代码**，参数比值）：

```
41ee3da90: b94006e0  ldr   w0, [x23, #0x4]
41ee3da94: 1e220008  scvtf s8, w0
41ee3da98: b94002e0  ldr   w0, [x23]
41ee3da9c: 1e220009  scvtf s9, w0
41ee3daa0: 2a1403e1  mov   w1, w20
41ee3daa4: aa1303e0  mov   x0, x19
41ee3daa8: 940025d6  bl    0x41EE47200
41ee3daac: 1e291900  fdiv  s0, s8, s9
41ee3dab0: bd002800  str   s0, [x0, #0x28]
```

### 3.3 「系统级指令」普查：全窗口 0 命中

这条必须用**原始编码**判定，不能只 grep 助记符（`ret`/`nop` 没有操作数，grep 会漏）。

```bash
python3 - <<'EOF'
import struct
w = struct.unpack_from('<262144I', open('artifacts/ram/rtos_1ee00000.bin','rb').read(), 0)
def cnt(n,p): print(f"  {n:<28}{sum(1 for x in w if p(x))}")
cnt("MRS            ", lambda x:(x>>20)==0xD53)
cnt("MSR (reg)      ", lambda x:(x>>20)==0xD51)
cnt("SYS/SYSL       ", lambda x:(x>>20)==0xD50 and x!=0xD503201F)  # 排除 NOP
cnt("DSB/DMB/ISB    ", lambda x:(x & 0xFFFFF09F)==0xD503309F or (x & 0xFFFFF0DF)==0xD50330BF or x==0xD5033FDF)
cnt("WFI/WFE/SEV    ", lambda x:x in (0xD503207F,0xD503205F,0xD503209F))
cnt("ERET           ", lambda x:x==0xD69F03E0)
cnt("SVC/HVC/SMC    ", lambda x:(x & 0xFFE0001F) in (0xD4000001,0xD4000002,0xD4000003))
cnt("TLBI           ", lambda x:(x>>20)==0xD508)
cnt("DC / IC        ", lambda x:(x>>12) in (0xD50B7,0xD5087))
cnt("CLREX / LDXR   ", lambda x:x==0xD5033F5F or (x & 0x3FE00000)==0x08400000)
cnt("NOP            ", lambda x:x==0xD503201F)
cnt("RET            ", lambda x:x==0xD65F03C0)
EOF
```

| 指令族 | 命中 |
|---|---|
| MRS / MSR(reg) / SYS(非 NOP) | **0 / 0 / 0** |
| DSB / DMB / ISB | **0** |
| WFI / WFE / SEV | **0** |
| ERET / SVC / HVC / SMC | **0** |
| TLBI / DC / IC / CLREX | **0** |
| LDXR/STXR（独占访问） | **0** |
| NOP / RET | 1,243 / 3,538 |

**这是本次分析的第二条硬结论（A 级）**：1 MiB、20,418 次调用、3,538 个函数里，**没有任何一条直接访问系统寄存器、缓存维护、内存屏障、等待事件、异常返回或 syscall 的指令**。

推论（B 级）：
1. 这段代码**不负责建立 MMU、不装向量表、不开缓存、不管中断**——这些都在别处（BootROM 或别的模块）。
2. **没有 `svc`** ⇒ 不通过 syscall 陷入内核；所有 OS 服务都是**直接 `bl` 到同一地址空间里的函数**。这是「单地址空间、全部 EL1、unikernel 风格」的形态，与 `docs/50` 里 `libiefwcpu.so` = Linux↔RTOS API 的分层模型一致。
3. 没有 `dsb/isb` 也说明这层代码**不直接碰外设寄存器**（写 MMIO 后必须屏障），只操作内存对象。真正的驱动在别的区域。

---

## 四、内部结构：镜像头、跳转表、函数指针表

### 4.1 没有镜像头、没有字符串、没有向量表、没有 G9M2 的启动习惯

**(a) 字符串：无。** 921 个 ≥5 字符的 ASCII run 全部是指令字节误判：

```bash
python3 - <<'EOF'
import re
b = open('artifacts/ram/rtos_1ee00000.bin','rb').read()
for n in (5,8,12):
    h = [(0x41EE00000+m.start(), m.group()) for m in re.finditer(rb'[\x20-\x7e]{%d,}'%n, b)]
    print(n, len(h), h[:4])
for tok in (b'%s', b'%d', b'RTOS', b'task', b'assert', b'LUMIX', b'ver'):
    print(tok, b.count(tok))
EOF
# 12 字符的“串”长这样： b'TdG@ycC@yb{@9'  b'n<@-b4A-l,B-h$C-j @'  → A64 操作码字节区间
# %s / %d 各 1 次，是 and/orr 立即数巧合
```

**(b) 向量表：无。** 2 KiB 对齐、16 槽 × 128 B、每槽首字是 `b`（`0x14xxxxxx`）：

```bash
python3 - <<'EOF'
import struct
b = open('artifacts/ram/rtos_1ee00000.bin','rb').read(); base=0x41EE00000
best=[]
for p in range(0, len(b)-2048, 0x800):
    n = sum(1 for i in range(16) if (struct.unpack_from('<I', b, p+0x80*i)[0] & 0xFC000000)==0x14000000)
    best.append((n,p))
best.sort(reverse=True)
print("max b-slots:", best[:3])   # 7 个 @0x41EE0F000，其次 4 个 —— 全窗口无 16/16
EOF
```

**(c) G9M2 的启动指纹：无。** G9M2 的 RTOS 开头 `a0 00 38 d5` 就是 `0xD53800A0` = `mrs x0, mpidr_el1`（用 `llvm-objdump` 单字反汇编确认）：

```bash
python3 - <<'EOF'
import struct
for f, base in [('rtos_1ee00000.bin',0x41EE00000),('rtos_tail.bin',0x420D00000),
                ('rtos_cand_1cb00000_64k.bin',0x41CB00000),('bootrom.bin',0)]:
    b = open('artifacts/ram/'+f,'rb').read()
    n  = sum(1 for i in range(0,len(b)-4,4) if struct.unpack_from('<I',b,i)[0]==0xD53800A0)
    m  = sum(1 for i in range(0,len(b)-4,4) if (struct.unpack_from('<I',b,i)[0]>>20)==0xD53)
    print(f"{f:36} mpidr={n}  任意MRS={m}")
EOF
# rtos_1ee00000.bin : mpidr=0 任意MRS=0
# rtos_tail.bin     : mpidr=0 任意MRS=3（数据噪声）
# rtos_cand_1cb...  : mpidr=0 任意MRS=0
# bootrom.bin       : mpidr=2 任意MRS=7
```

⇒ 本窗口**不是**按 CPU 号分流的启动代码。（BootROM 里有 2 处，可作为「正确启动代码长什么样」的对照。）

### 4.2 真正的结构：6,311 个 64 位绝对指针 + 大量表

```bash
python3 analysis/tools/ptrs.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000
```

输出（**节选**，省略了若干 <300 引用的桶）：

```
64-bit words: 131072; in VA window 0x100000000..0x140000000: 6311 (4.8%)
pointer runs (>=2 consecutive 8-byte slots): 915
  0x41eed6a80  618 slots  -> 0x1212d7490..0x1212d65e0
  0x41ee38ed8  117 slots  -> 0x121240da8..0x121240d0c
  0x41eeced00   73 slots
  0x41eee8bf8   57 slots
  0x41ee8a140   45 slots
  ...
-- target ranges of all 64-bit constants (1 MiB pages) --
   VA 0x121200000 (PA 0x421200000)  4160 refs   ← 主数据段
   VA 0x11f000000 (PA 0x41f000000)   618
   VA 0x11f100000 (PA 0x41f100000)   469
   VA 0x121100000 (PA 0x421100000)   458
   VA 0x11ee00000 (PA 0x41ee00000)   262   ← 指回本窗口（可验证！）
   VA 0x11e700000                    154
   ...
```

**这些确实是「指针」而不是巧合（A 级验证）**：把落在本窗口的 262 个常量按 `+0x3_00000000` 换成 PA，看落点是什么：

```bash
python3 analysis/tools/xref.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000
```

```
64-bit constants in VA window: 6311; pointing into this window: 262
classification of the targets:   # ← 行尾注释是我加的
  starts with prologue                   193  ( 73.7%)
  decodable, mid-function                 54  ( 20.6%)   <- 见下
  exact bl target (function pointer)      15  (  5.7%)
```

- 73.7 % 精确落在函数的第一条序言指令上，另 5.7 % 是 `bl` 直接目标（同样是函数入口）⇒ **79.4 % 精确命中函数入口**。
- 剩下 20.6 % 举例如 `0x41EE0A250: ldr w0,[x1]`、`0x41EE11380: adrp x0,...`、`0x41EE2A3E0: ret`——都是**没有序言的叶子函数入口**，也是合法函数起点。
- 换句话说：**这 262 个常量 100 % 可用「VA = PA − 0x3_00000000」解释**，这是目前对 `docs/61` 那条映射假设最强的静态证据。

### 4.3 三张具体表（结构 A 级，语义 B 级）

**(1) 618 项矩形指针大表** — `0x4_1EED6A80`

```
41eed6a80: 00000001212d7490   ┐
41eed6a88: 00000001212d6ec0   │ 618 个连续 8 字节槽，全是 VA
41eed6a90: 00000001212d6fc0   │ 目标集中在 PA 0x4_212D6500..0x4_212D7900
...                          │ 间隔 0x100 / 0x8 混合
41eeda628: 000000011ef48170   ┘
41eeda630: a9bc53f3  stp x19,x20,[sp,#-0x40]!   ← 表后紧跟函数
```

消费函数在 `0x41EED1900` 一带（唯一的槽位读者是 `0x41EED1A00`）：

```
41eed1a00: b0000020  adrp x0, 0x41EED6000
41eed1a04: f9454000  ldr  x0, [x0, #0xa80]      ; 取表中某一项（本例取表首）
41eed1a08: 17fffff6  b    0x41EED19E0
...
41eed1a44: 79c00801  ldrsh w1, [x0, #0x4]       ; 读 4 个 u16
41eed1a48: 79000a61  strh  w1, [x19, #0x4]
41eed1a4c: 79400c02  ldrh  w2, [x0, #0x6]
41eed1a50: 0b020062  add   w2, w3, w2
41eed1a54: 79000e62  strh  w2, [x19, #0x6]
41eed1a58: 79400001  ldrh  w1, [x0]
41eed1a5c: 0b010081  add   w1, w4, w1            ; x += dx
41eed1a60: 79000261  strh  w1, [x19]
41eed1a64: 79400400  ldrh  w0, [x0, #0x2]
41eed1a68: 0b0000a0  add   w0, w5, w0             ; y += dy
41eed1a6c: 79000660  strh  w0, [x19, #0x2]
```

调用点按 16 位 ID 分派：`cmp w20, #0x100 / #0x200 / #0x300 / #0x600 / #0x900 / #0xa00`。

**解释（B 级）**：一个 **618 项的「区域矩形表」**——每项 8 字节 `{u16 x, u16 y, u16 w, u16 h}`，按模式 ID（0x100/0x200/0x300…）选择并做 `x+dx / y+dy` 平移后输出。矩形 + 4K 尺寸钳制（见 §5.1）说明它服务于**取景/测光/对焦区域或裁切几何**，不是通用数据。

**(2) 约 116 项「数据指针 + 代码指针」混合表** — `0x4_1EE38ED8..0x4_1EE39278`

```bash
python3 - <<'EOF'
import struct
b=open('artifacts/ram/rtos_1ee00000.bin','rb').read(); base=0x41EE00000
for off in range(0x38ed0, 0x38f60, 8):
    v=struct.unpack_from('<Q', b, off)[0]
    cls = ("code→PA %#x"%(v+0x300000000)) if 0x1_1EE00000<=v<0x1_1EF00000 else \
          ("data→PA %#x"%(v+0x300000000)) if 0x1_21000000<=v<0x1_21400000 else "other"
    print(f"{base+off:#x}: {v:016x}  {cls}")
EOF
```

```
41ee38ed8: 0000000121240da8  data→PA 0x421240da8
41ee38ef0: 00000001212404a0  data
41ee38f10: 000000011ee2d4e0  code→PA 0x41ee2d4e0
41ee38f28: 000000011f0ce8f0  other
41ee38f38: 000000011ee34570  code→PA 0x41ee34570
...
```

数据指针与代码指针**交替出现**，共 `(0x4_1EE39278 − 0x4_1EE38ED8)/8 = 116` 项 —— 典型的「**{对象指针, 处理函数指针} 注册表**」（命令表 / 驱动注册表 / 回调表）。对本仓库的 detour 目标，这类表是天然的函数指针劫持点（同 `docs/51` 里 S5 的思路）。

**(3) 32 字节周期的 accessor 记录** — `0x4_1EE392D0..`

```
41ee392d0: 00000001212405c0      ; +0  数据对象指针
41ee392d8: 0000000000000000      ; +8  0（掩码/保留）
41ee392e0: 90000000  adrp x0, 0x41EE39000
41ee392e4: f9417800  ldr  x0, [x0, #0x2f0]   ; +0x10 getter（4 条指令）
41ee392e8: b9400000  ldr  w0, [x0]
41ee392ec: d65f03c0  ret
41ee392f0: 00000001212405c0      ; 下一项，同一对象
41ee392f8: 0000000000000000
41ee39300: 90000001  adrp x1, 0x41EE39000
41ee39304: f9418821  ldr  x1, [x1, #0x310]   ; +0x10 setter（4 条指令）
41ee39308: 39000020  strb w0, [x1]
41ee3930c: d65f03c0  ret
```

**解释（B 级）**：属性/字段描述表 `{void *obj; u32 flags; getter; setter}`，32 字节一项，getter/setter 是编译器内联出来的 16 字节小函数。

**(4) 远跳 thunk**（不是函数指针表，但同样是「导入口」）：

```
41ee39350: 90000000  adrp x0, 0x41EE39000
41ee39354: f941b000  ldr  x0, [x0, #0x360]
41ee39358: f9400000  ldr  x0, [x0]             ; 取全局指针的目标
41ee3935c: 14288939  b    0x41F85B840        ; ← 尾跳到窗口上方 ~10.4 MB 的 0x4_1F85xxxxx
```

### 4.4 32 位指针表：不存在（结构性原因）

`VA 0x1_00000000` 需要 33 位，**放不进 32 位**。所以若 RTOS 用 32 位指针，值域应是 `0x10000000..0x20000000`（丢掉最高位）。实测 1 MiB 内该值域的 32 位字有 26,612 个（10.15 %），但**没有 ≥4 个连续**的指针样段：

```bash
python3 analysis/tools/ptrs.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 | tail -6
# 32-bit VA-lookalike runs (>=4 consecutive): 0, total slots 0
```

⇒ 这套代码只用 **64 位指针**（标准 LP64 ABI）。

---

## 五、常量搜索：分辨率、帧率、格式码

### 5.1 命中：3840×2160（4K UHD）—— 一个真实的几何钳制

单纯在字节流里搜 `0x00000F00` 会漏掉 `mov` 立即数，所以必须同时解析指令立即数（`a64.imm_operands`）。

```bash
python3 analysis/tools/consts.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 | sed -n '/3840 =/,/2160 =/p'
```

在 `0x41EE074E8` 找到**打包形式**的 4K 尺寸：

```
41ee074c8: 7940ebe0  ldrh  w0, [sp, #0x74]     ; 当前 w
41ee074cc: 7940efe1  ldrh  w1, [sp, #0x76]     ; 当前 h
41ee074d0: b9406be2  ldr   w2, [sp, #0x68]
41ee074d4: 6b00005f  cmp   w2, w0
41ee074d8: 54fff5e2  b.hs  0x41EE07394          ; x >= w → 越界分支
41ee074dc: b9406fe2  ldr   w2, [sp, #0x6c]
41ee074e0: 6b01005f  cmp   w2, w1
41ee074e4: 54fff582  b.hs  0x41EE07394          ; y >= h → 越界分支
41ee074e8: 5281e000  mov   w0, #0xf00           ; 3840
41ee074ec: 72a10e00  movk  w0, #0x870, lsl #16  ; (2160<<16)|3840
41ee074f0: 52810e01  mov   w1, #0x870           ; 2160
41ee074f4: b90077e0  str   w0, [sp, #0x74]      ; 把 w/h 写回去
41ee074f8: 5281e000  mov   w0, #0xf00
41ee074fc: 17ffffa6  b     0x41EE07394
```

这是个**坐标越界时回退到 3840×2160 的钳制逻辑**（`sp+0x74/0x76` 就是那对 u16 宽高）。

把 `mov/movk` 系列按 256 B 聚类，3840/2160 一共出现在**三处**，其中两处是同一个打包常量 `0x08700F00`：

```bash
python3 - <<'EOF'
import sys; sys.path.insert(0,'analysis/tools'); import a64
ins = a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000)
for i in ins:
    if i.mn in ('mov','movk','movz','movn') and any(v in (0xf00,0x870) for v in a64.imm_operands(i)):
        print(f"  {i.addr:#x}: {i.mn} {i.ops}")
EOF
#   0x41ee074e8: mov  w0, #0xf00        ← 钳制函数
#   0x41ee074ec: movk w0, #0x870, lsl #16
#   0x41ee074f0: mov  w1, #0x870
#   0x41ee074f8: mov  w0, #0xf00
#   0x41ee1c32c: mov  w2, #0x870        ← 下面 §5.2 的分辨率解码函数
#   0x41ee1c330: mov  x1, #0xf00
#   0x41ee58e64: mov  w0, #0xf00        ← 写进结构体（stp w0, w2, [x1, #8]，w2=0x20002）
#   0x41ee58e68: movk w0, #0x870, lsl #16
```

第二处不是钳制，而是一个**真正的「码 → 分辨率」查表函数**，见下节。

### 5.2 新发现：`码 → 分辨率` 与 `码 → 画幅` 两个解码函数

`0x41EE1C280` 是一个纯函数：输入 `w0` = 一个 16 位模式码，输出 `x0 = (height << 32) | width`（由 `0x41EE1C2B0` 的 `orr x0, x1, x2, lsl #32` 拼装，`x1`=宽、`x2`=高）。

```bash
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump
$OJ -d --print-imm-hex --no-show-raw-insn \
    --start-address=0x41EE1C280 --stop-address=0x41EE1C360 work/rtos/rtos_1ee.elf
```

```
41ee1c280: cmp   w0, #0x26e
41ee1c284: b.hi  0x41EE1C308
41ee1c288: cmp   w0, #0x26c
41ee1c28c: b.hs  0x41EE1C32C          ; 0x26c..0x26e → 3840x2160
41ee1c290: cmp   w0, #0x79
41ee1c294: b.ls  0x41EE1C2B8
41ee1c298: cmp   w0, #0x81
41ee1c29c: b.eq  0x41EE1C35C          ; 0x81 → 1280x720
41ee1c2a8: cmp   w0, #0x85
41ee1c2ac: b.ne  0x41EE1C2D8          ; 其它 → 默认（打日志后回 1280x720）
41ee1c2b0: orr   x0, x1, x2, lsl #32  ; ← 统一出口：返回 (h<<32)|w
41ee1c2b4: ret
41ee1c2b8: cmp   w0, #0x78
41ee1c2bc: b.hs  0x41EE1C32C          ; 0x78/0x79 → 3840x2160
41ee1c2c0: cmp   w0, #0x6f
41ee1c2c4: b.eq  0x41EE1C350          ; 0x6f → 1920x1080
41ee1c2c8: cmp   w0, #0x77
41ee1c2cc: b.eq  0x41EE1C350          ; 0x77 → 1920x1080
41ee1c2d0: cmp   w0, #0x6d
41ee1c2d4: b.eq  0x41EE1C350          ; 0x6d → 1920x1080
41ee1c308: cmp   w0, #0x38e
41ee1c30c: b.ls  0x41EE1C338
41ee1c310: sub   w1, w0, #0x43c
41ee1c314: cmp   w1, #0x1
41ee1c318: b.hi  0x41EE1C2D8
41ee1c31c: mov   w2, #0x10e0          ; 4320
41ee1c320: mov   x1, #0x1e00          ; 7680   ← 8K!
41ee1c324: orr   x0, x1, x2, lsl #32
41ee1c328: ret
41ee1c32c: mov   w2, #0x870           ; 2160
41ee1c330: mov   x1, #0xf00           ; 3840
41ee1c338: cmp   w0, #0x38a
41ee1c33c: b.hs  0x41EE1C32C          ; 0x38a..0x38e → 3840x2160
41ee1c340: cmp   w0, #0x283
41ee1c344: b.eq  0x41EE1C32C          ; 0x283 → 3840x2160
41ee1c348: cmp   w0, #0x28a
41ee1c34c: b.ne  0x41EE1C2D8
41ee1c350: mov   w2, #0x438           ; 1080
41ee1c354: mov   x1, #0x780           ; 1920
41ee1c35c: mov   w2, #0x2d0           ; 720
41ee1c360: mov   x1, #0x500           ; 1280
```

解码后的映射（A 级，逐条对照控制流）：

| 模式码 | 返回 (w, h) |
|---|---|
| `0x26c`–`0x26e` | **3840 × 2160** |
| `0x78`, `0x79` | **3840 × 2160** |
| `0x283` | **3840 × 2160** |
| `0x38a`–`0x38e` | **3840 × 2160** |
| `0x43c`, `0x43d` | **7680 × 4320**（8K） |
| `0x6d`, `0x6f`, `0x77` | 1920 × 1080 |
| `0x28a` | 1920 × 1080 |
| `0x81` | 1280 × 720 |
| `0x85` | 640 × 480 |
| 其它 | 打日志（行号 `0x206`=518）后返回 1280 × 720 |

紧随其后的 `0x41EE1C370` 是**同一组模式码的兄弟函数**，用同一套 `cmp` 树，但把结果写进 `[x1]` / `[x1, #4]` 两个 int：

```
41ee1c398: mov w0, #0x4 ; str w0, [x1]
41ee1c3a0: mov w0, #0x3 ; str w0, [x1, #0x4]     ; 仅 0x85（640x480）→ (4, 3)
41ee1c40c: mov w0, #0x10 ; str w0, [x1]
41ee1c414: mov w0, #0x9  ; str w0, [x1, #0x4]    ; 其余全部 → (16, 9)
```

**读法（B 级）**：`(16,9)` / `(4,3)` 正好是 16:9 与 4:3 两种画幅，而 640×480 是表中唯一的 4:3 项——所以这对函数是**「录制模式码 → (分辨率, 画幅)」**的解码器。

这条对本仓库直接有用：
1. 它证明 RTOS 侧**确实持有一套视频模式枚举**（值与 `docs/44` 的 PSM 格式码不同，是 RTOS 自己的编号）；
2. 它给出了「哪些码对应 4K / 8K」的**静态对照表**——`0x43c/0x43d` 是唯一 8K 分支，`0x26c-0x26e/0x283/0x38a-0x38e` 是 4K 分支；
3. 三个调用点：`0x41EE48DC4`、`0x41EE496D8`、`0x41EE4A054`（`grep -E "bl\s+0x41ee1c280" work/rtos/rtos_1ee.dis`）——想追「谁决定了录制分辨率」，从这里往上走比在全表里搜常量有效得多。

### 5.2b 同一套几何还有一个「模式 → 帧尺寸」设置函数

`0x41EE58DA0` 一带是另一个按模式码（`w0` 是小整数 1/2/8/9/…）写帧尺寸的函数，把 `(h<<16)|w` 打包进 `[x1]` 或 `[x1, #8]`：

```
41ee58e54: cmp  w0, #0x8
41ee58e58: b.eq 0x41EE58EF4          ; case 8 → 1920x1080
41ee58e5c: cmp  w0, #0x9
41ee58e60: b.ne 0x41EE58EA0
41ee58e64: mov  w0, #0xf00           ; 3840
41ee58e68: movk w0, #0x870, lsl #16  ; 2160
41ee58e6c: mov  w2, #0x20002         ; =(2, 2)
41ee58e70: stp  w0, w2, [x1, #0x8]   ; case 9 → (3840,2160) + (2,2)
...
41ee58ec4: mov  w0, #0x1e00          ; 7680
41ee58ec8: movk w0, #0x10e0, lsl #16 ; 4320
41ee58ecc: mov  w2, #0x40004         ; =(4, 4)
41ee58ed0: stp  w0, w2, [x1, #0x8]   ; 8K → (7680,4320) + (4,4)
...
41ee58ef4: mov  w0, #0x780           ; 1920
41ee58ef8: movk w0, #0x438, lsl #16  ; 1080
41ee58efc: str  w0, [x1, #0x8]       ; case 8 → (1920,1080) + (1,1)
41ee58f00: mov  w0, #0x10001         ; =(1, 1)
```

小尺寸分支还有 `(360,240)`、`(720,240)`、`(720,480)`、`(1280,960)`、`(1280,720)`。

**读法（C→B）**：附加值 `(1,1)/(2,2)/(4,4)` 与 1080p/4K/8K 精确对应，即 **8K = 4×4 个 1920×1080 分块、4K = 2×2 个**——很像「按 1080p tile 切帧、分给多个核/多个编码器」的参数。若成立，这条对「为什么 4K60 被锁」的追问有用（`docs/32`/`docs/08` 的 MP4Lite 4K60 议题）。**这只是推测，尚未交叉验证**。

### 5.3 陷阱：`ldr/str [x, #imm]` 的立即数不是常量，是结构体偏移

`1920` 作为指令立即数出现 75 次、`1080` 70 次，但绝大多数是 `ldr x0, [x0, #0x780]`、`str x1, [x20, #0x438]` 这种**字段偏移**。所以「1920/1080 命中有意义」是错误结论；必须在报告里把 `mov/cmp/movk` 与 `ldr/str` 分开看：

| 值 | 作为指令立即数 | 其中 `mov*`/`cmp` 形态 | 作为 u32 数据字 | 有意义的结论 |
|---|---|---|---|---|
| 1920 `0x780` | 75 | `mov w28,#0x780`、`mov x1,#0x780` 等少量 | 5 | 无成组出现 → 不构成分辨率表 |
| 1080 `0x438` | 70 | `mov w19,#0x438`、`cmp w0,#0x438` | 3 | 同上 |
| 3840 `0xf00` | 33 | 含 §5.1 的组合 | 0 | ✅ 4K 钳制 |
| 2160 `0x870` | 32 | 含 `movk w0,#0x870,lsl#16` | 0 | ✅ 4K 钳制 |
| 4096 `0x1000` | 6 | 全是 `mov`/`tst`，无成组 | 0 | 无 |
| 7680 `0x1e00` | **5** | `mov x1,#0x1e00`（8K 分支）、`mov w0,#0x1e00`（几何设置 + 一处当作行宽/缓冲区偏移） | 0 | ✅ 8K 尺寸在本窗口**存在**（见 §5.2） |
| 2997 / 3000 / 60000 | 0 / 0 / 0 | — | 0 | 无帧率表 |
| 3840×2160 相邻 u16 | — | — | **0** | 数据段里没有 `{u16 w,u16 h}` 表 |
| 4096×2160 / 7680×4320 相邻 u16 | — | — | 0 | 无 |

### 5.4 PSM 内部格式码（`docs/44` 的 `0x348`/`0x1af`/…）：**不在本窗口**

```bash
python3 - <<'EOF'
import struct
b=open('artifacts/ram/rtos_1ee00000.bin','rb').read()
w32=struct.unpack_from('<262144I',b,0); w16=struct.unpack_from('<524288H',b,0)
for v in (0x348,0x1af,0x1ae,0x0b1,0x0b2,0x16e,0x184,0x2de,0x19b):
    print(f"0x{v:03x}: u32={sum(1 for x in w32 if x==v)}  u16={sum(1 for x in w16 if x==v)}")
EOF
```

| 码 | 名称（`docs/44`） | 作为 u32 数据 | 作为 u16 | 结论 |
|---|---|---|---|---|
| `0x348` | mp4lite_30p_3.8k_10bit | 0 | 10（全是指令字节误判） | ❌ |
| `0x1af` | mp4_60p_100mbps_4k_10bit | 0 | 0 | ❌ |
| `0x1ae` | mp4lite_25p | 0 | 0 | ❌ |
| `0x2de` | mov_30p_20mbps | 0 | 0 | ❌ |
| `0x184` | mp4_30p_72mbps | 0 | 13（误判） | ❌ |

⇒ **本 1 MiB 里没有编码格式门控表**。结合 `docs/53`（型号值源在 RTOS）与 `docs/44`（格式表在 Linux 侧 `0x475208`），合理推断：格式码表在**另一块** RTOS 区域或全在 Linux 世界，这一层只处理几何/参数。

如果要继续追「`0x1af` 为什么被拒」，正确的搜索对象是 `0x4_212xxxxx` 数据段（§十 #2），而不是再在这 1 MiB 里翻。

---

## 六、代码/数据边界：`rtos_tail.bin` 与 `0x4_1CB00000` 的对照

### 6.1 `rtos_tail.bin`（`0x4_20D00000`, 256 KiB）**不是代码**

```bash
python3 - <<'EOF'
import struct, collections, math
def prof(name, b, base):
    n=len(b); c=collections.Counter(b)
    ent=-sum((v/n)*math.log2(v/n) for v in c.values())
    w=struct.unpack_from(f'<{len(b)//4}I', b, 0)
    bl =sum(1 for x in w if (x & 0xFC000000)==0x94000000)
    ret=sum(1 for x in w if x==0xD65F03C0)
    ptr=sum(1 for i in range(0,len(b)//8*8,8)
            if 0x1_00000000 <= struct.unpack_from('<Q',b,i)[0] < 0x2_00000000)
    print(f"{name:22} entropy={ent:4.2f} bl={bl:5d} ret={ret:4d} VAptr={ptr:4d} zeros={b.count(0)}")
prof('rtos_1ee00000.bin', open('artifacts/ram/rtos_1ee00000.bin','rb').read(), 0)
prof('rtos_tail.bin',     open('artifacts/ram/rtos_tail.bin','rb').read(), 0)
EOF
```

| 指标 | `0x4_1EE00000` (1 MiB) | `0x4_20D00000` (256 KiB) |
|---|---|---|
| 熵 | 6.33 bit/B | **6.99 bit/B** |
| 可解码指令率 | **92.3 %** | **≈7.7 %**（且各字节偏移 0/1/2/3 都只有 6–8 %，不是对齐问题） |
| `ret` 数 | 3,538 | **0** |
| `bl` 数 | 20,418（7.79 %） | 674 / 65,536 字 = **1.03 %**（随机字节命中 `bl` 编码的概率是 1/64 = 1.56 %，同量级） |
| 64 位 VA 指针 | 6,311（4.8 %） | 15–36 / 32 KiB（≈0.3 %，噪声） |
| 零区 | 5 处 ~4 KiB | 无 ≥64 B 零区 |

8 个 32 KiB 窗口全部同质（熵 6.49–6.96、`ret=0`），所以整块 256 KiB 都不是代码。

**内容特征（B 级）**：不是纯随机，而是有强结构：

```bash
xxd -l 128 artifacts/ram/rtos_tail.bin
# 54 80 0e 01 3c 80 25 01 3e 80 0a 01 70 80 3f 01   ← 4 字节周期：[x][80][y][01]
xxd -s $((262144-64)) artifacts/ram/rtos_tail.bin        # 注意：不能写 262144-64，xxd 不会算
# 末尾： 90 ff ab d6  8d ff aa d6  8b ff a9 d6 ...  ← 两条 16 位递减斜坡交错
```

- 头部大量 `[任意][0x80][任意][0x01]` 的 4 字节节奏；
- **末尾 64 字节是两条严格递减的 16 位序列**（`0xFF90→0xFF8D→…` 与 `0xD6AB→0xD6AA→…`，步长 ~2.4），这是**算术斜坡**，不可能是压缩流，也不可能是代码。

推论（C 级）：`0x4_20D00000` 一带是**结构化的表格/缓冲**（渐变表、标定表、帧缓冲索引之类），不是任何模块的代码段。⇒ **`docs/56` 的「固化区」表是按「A64 指令密度」采样的，只能当线索，不能当代码段边界**；真正确定代码/数据边界必须按段 dump 后逐段验证（本节方法即可）。

### 6.2 `0x4_1CB00000` 前 64 KiB：纯计算内核，和 1 MiB 完全两种风格

```bash
python3 - <<'EOF'
import sys, collections, struct; sys.path.insert(0,'analysis/tools'); import a64
for f,base,nm in [('rtos_cand_1cb00000_64k.bin',0x41CB00000,'1CB 64K'),
                  ('rtos_1ee00000.bin',0x41EE00000,'1EE 1M')]:
    ins=a64.disasm_file('artifacts/ram/'+f, base); n=len(ins)
    mn=collections.Counter(i.mn for i in ins if i.code)
    cat=collections.Counter(a64.category(i.mn) for i in ins)
    print(nm, f"decodable={100*sum(i.code for i in ins)/n:.1f}%",
          f"bl/1k={1000*cat['bl']/n:.1f}", f"ret/1k={1000*cat['ret']/n:.1f}",
          f"fp={100*cat['simd']/n:.1f}%", "top:", mn.most_common(6))
EOF
```

| 区域 | 可解码 | `bl/1k` | `ret/1k` | FP/SIMD 类 | 64 位指针 | 特征 |
|---|---|---|---|---|---|---|
| `0x4_1CB00000` 64 KiB | **99.9 %** | 14.4 | 10.7 | **18.9 %**（`fmul=946, fadd=466, fmov=293`） | **0** | 稠密浮点计算，无字面量池 |
| `0x4_1EE00000` 1 MiB | 92.3 % | **77.9** | 13.5 | 2.4 % | **6,311** | 调用密集、全局状态多、查表/分派 |
| `0x0` BootROM 64 KiB | 8.9 % | 1.9 | 0.2 | 1.1 % | 少量 | 极小启动桩 + 大量空白 |

**读法（B 级）**：`0x4_1CB00000` 是**浮点计算内核**（`fmul/fadd/fmov` 占近 1/5，`blr=0`、`br=0`、无指针表），`0x4_1EE00000` 是**控制/中间件层**。两者不是同一编译单元的风格 ⇒ 这 66 MB 的「RTOS 世界」是**多个模块的拼接**，不是单一 `vmlinux` 式镜像。

---

## 七、运行环境判断：裸机 / RTOS / 有没有 MMU

### 7.1 已验证的事实

| # | 事实 | 判据 |
|---|---|---|
| 1 | 单一地址空间、无 syscall、无特权切换 | 0 条 `svc/hvc/smc`；所有服务都是 `bl` 到同空间的函数 |
| 2 | 本窗口不建 MMU、不装向量、不开缓存 | 0 条 `mrs/msr/tlbi/dc/ic/dsb/isb`；无向量表 |
| 3 | 使用标准 LP64 ABI | `x0–x7` 传参、`w0` 返回、`stp/ldp [sp,#-N]!` 序言、无帧指针 |
| 4 | 代码用 33 位绝对地址常量 | 6,311 个 `0x1_xxxxxxxx` 常量 |
| 5 | 这些常量按 `+0x3_00000000` 后 **79.4 % 精确命中函数入口** | `xref.py` |
| 6 | 有日志服务 | 644 处 `bl 0x4_1D3B3A20`，每处带不同 `mov w2,#行号`（39–16466，530 个不同值） |
| 7 | 至少有一个源文件 ≥ 16.5k 行 | 行号最大值 16,466（同一日志函数看到的行号必然来自同一/少数几个文件） |
| 8 | 无 PAC/BTI | 0 条 |
| 9 | 无独占访问/无锁原语 | 0 条 `ldxr/stxr/clrex`（互斥应在别处实现或本层不用） |

日志证据复现：

```bash
python3 - <<'EOF'
import sys, collections; sys.path.insert(0,'analysis/tools'); import a64
ins=a64.disasm_file('artifacts/ram/rtos_1ee00000.bin', 0x41EE00000); by={i.addr:i for i in ins}
T=0x41D3B3A20
sites=[i.addr for i in ins if i.mn=='bl' and a64.branch_target(i)==T]
vals=[]
for a in sites:
    for k in range(1,7):
        p=by.get(a-4*k)
        if p and p.mn=='mov' and p.ops.startswith('w2,'):
            v=a64.imm_operands(p)
            if v: vals.append(v[0])
            break
print(f"bl 0x{T:x}: {len(sites)} 处；行号 min={min(vals)} max={max(vals)} distinct={len(set(vals))}")
EOF
# bl 0x41d3b3a20: 644 处；行号 min=39 max=16466 distinct=530
```

### 7.2 MMU 问题：现在的答案比 `docs/56` §五 强得多

`docs/56` 曾假设「RTOS 通常不开 MMU」，`docs/61` §2.7 已把它降级为「只是旧假设」。本次给出**机制性论据**：

- 代码把全局对象地址**以 33 位绝对值**写进字面量池（`0x1_2128_35b8` 这种）。若执行核在 PA 空间取指、且没有平移，那么 `ldr x0, [x0]` 里的 `x0 = 0x1_212835B8` 会被当作物理地址送进总线：绝对地址 4.53 GiB，**落在 DRAM 窗口 `0x4_00000000..0x5_00000000` 之外**，只可能是未映射或完全不同的设备空间——不可能与 `0x4_212835B8` 的内容一致。
- 而实测这 262 个指回窗口的常量有 79.4 % 精确命中函数入口 ⇒ **`VA 0x1_1EExxxxx` 与 `PA 0x4_1EExxxxx` 指向同一段字节**。

两种可能，离线无法区分：

| 假设 | 含义 | 对写入实验的影响 |
|---|---|---|
| **H1：MMU 开，线性映射 VA = PA − `0x3_00000000`** | 4 GB DRAM 在 VA `0x1_00000000..0x2_00000000` 线性映射 | 外部写 PA 后**必须**处理 D-cache/I-cache 一致性（`docs/61` §六 的担忧成立） |
| **H2：SoC 硬件别名**（DRAM 同时出现在 `0x1_00000000` 与 `0x4_00000000`） | 无 MMU，别名由总线译码 | 外部写 PA 会立刻被核看到（缓存策略仍未知） |

**判别实验（只读，一次即可，见 §十 #6）**：用 32 位绝对地址读原语（`0x5C`/`0x9B`）读 `0x1EE00000`，与 `0x4_1EE00000` 的已知字节比对。
- 相同 ⇒ **H2 成立**（硬件别名，`VA` 是物理上等价的），detour 的缓存一致性模型可以按「无 MMU」乐观处理；
- 不同/读不到 ⇒ **H1 成立**，必须按 MMU + cache 的模型做写入后同步。

### 7.3 定性结论（推测，C→B 之间）

> 这 1 MiB 是**相机控制/参数层的 C 代码**：调度 id、查表、读写全局对象、算标量参数、出错时打带行号的日志；它调用（`bl`）到 0x4_1CB0…0x4_1FC5…（52 MB 跨度）的其它模块，并把可变数据放在 `0x4_212xxxxx`。它既不建页表也不碰外设寄存器，因此**在它之上/之下一定还有一层**：负责 MMU/中断/时钟/DMA 的内核，以及负责像素处理的 ISP/编码器代码。
>
> 具体身份（哪个模块、对应哪个源码文件）**仍未确定**——没有字符串，也没有可用的版本号字段。最接近的抓手是 §十 #3 的日志函数。

---

## 八、对仓库既有结论的修正 / 补充

| 既有说法 | 本次结果 | 影响 |
|---|---|---|
| 「1 MB 内 `bl`=4372、`ret`=1190、`nop`=332」 | 那是**前 256 KiB**；全 1 MiB 是 20418 / 3538 / 1243 | 所有基于此的「密度」表述需按 256 KiB 标注 |
| `docs/56` §2.1「固化区」表（1 MB × 8 B 采样） | 该表按「指令密度」筛，**会漏掉代码**：`0x4_1EDFF6B0` 是合法函数但不在表里；本窗口内还有 5 处 ~4 KiB 零洞 | 表只能当线索；判代码段要按段 dump 验证 |
| `docs/56` §四「镜像基址 ❌ 起始处是函数中段」 | 确认。并给出证据链：帧 `sub sp,#0x420` 在窗口外、`b 0x41EDFFEA4`、`0x4_1EDFF6B0` 已验证 | 需要往前 dump（§十 #1） |
| `docs/56` §五「RTOS 通常不开 MMU」 | 已有机制性反证：6,311 个绝对 VA 常量，79.4 % 可解析到函数入口 | 见 §7.2，做一次判别读实验 |
| `docs/61` §4.2 的 cave `0x4_1EE5C0C0`、hook `0x4_1EE890C0` | 全部复核通过（字节、12 个 `bl` 调用点与 `docs/62` 一致） | 但见下条：cave 其实是一个 4 KiB 零洞的一部分 |
| `docs/62` §3.1「5 个候选零区全部全零」 | 确认，且**它们都是「长度恰好 4096−k 字节」的零洞**，紧跟在一条 `b` 之后 | 属性未定，见下 |

### 8.1 5 个 4 KiB 零洞（本窗口最反常的结构）

```bash
python3 analysis/tools/structure.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 | sed -n '/all-zero runs/,/transitions/p'
```

| 起点 | 终点 | 长度 | 前一条指令 | 洞后第一条 |
|---|---|---|---|---|
| `0x4_1EE5C0BC` | `0x4_1EE5D0B0` | 4084 | `b 0x41EE5C004` | `cbnz w0, …` + `ret` |
| `0x4_1EE65084` | `0x4_1EE66080` | 4092 | `b 0x41EE65008` | `str x30,[sp,#-0x40]!` |
| `0x4_1EE7E48C` | `0x4_1EE7F480` | 4084 | `b 0x41EE7E004` | `stp x19,x20,[sp,#-0x70]!` |
| `0x4_1EE880C4` | `0x4_1EE890C0` | 4092 | `b 0x41EE88008` | `mov w0,#0` / `ret`（就是 `docs/61` 的 hook H） |
| `0x4_1EE94338` | `0x4_1EE95330` | 4088 | `b 0x41EE94004` | `str x30,[sp,#-0x10]!` |

合计 20,440 B = 1.95 %。三个可验证的观察：

1. **长度都 = 4096 − {4,8,12}**，不是巧合（5/5）；但起点/终点**都不是 4 KiB 对齐**（残差 `0xBC/0x84/0x48C/0xC4/0x338`，互不相同）⇒ 也不是「按页对齐的分段填充」。
2. 每个洞前都是**一条无条件 `b`**，且 `b` 的目标都在**同一页的前部**（`page+4`/`page+8`），不是「跨过这个洞」。
3. 洞后紧跟的代码都是**正常函数序言**（或 `mov w0,#0; ret` 这种桩）。

成因（**全部是推测，C 级**，按可能性排）：
- **C1**：镜像按「4096 字节块」组织（压缩/搬运单元），某些块内容全零而未被写入 → 洞长 4096−k 反映块边界在别的基线上；
- **C2**：模块级 `.bss`/零初始化段被夹在代码中间（非常规 linker script）；
- **C3**：运行期被清零/擦除的代码区（但这无法解释为什么下一段代码紧接着就恢复）。

无论成因如何，这 5 个洞是**静态的**（`docs/62` 阶段 A 用严格读工具复读过，仍全零），所以作为「现成的可写 scratch」是可用候选——但**不要**把它们当成「已证明可执行」。若要用，仍需一次「写入→观察是否被重置」的实验（`docs/61` 阶段 B 的门控不变）。

---

## 九、已验证 vs 推测

| # | 结论 | 等级 | 证据位置 |
|---|---|---|---|
| 1 | 是 AArch64 代码，1 MiB 中 92.29 % 可解码，无错位（分支目标 0 例未对齐） | **A** | §2.1, §2.2 |
| 2 | 窗口起点是函数中段，不是镜像基址 | **A** | §2.4 |
| 3 | 91.8 % 的 `bl` 目标前有干净边界 | **A** | §2.2 |
| 4 | 全窗口 0 条 `mrs/msr/dsb/isb/wfi/eret/svc/tlbi/ic/dc/ldxr` | **A** | §3.3 |
| 5 | 无字符串、无向量表、无 G9M2 的 `mpidr` 启动指纹 | **A** | §4.1 |
| 6 | 6,311 个 64 位绝对 VA 常量；本窗口内 262 个，79.4 % 精确命中函数入口 | **A** | §4.2 |
| 7 | 存在 618 项矩形指针表 / 116 项「数据+代码指针」混合表 / 32 B accessor 表 / `adrp+ldr+b` thunk | **A**（结构） | §4.3 |
| 8 | `0x4_1EE074E8` 有 3840×2160 打包常量 + 越界钳制 | **A** | §5.1 |
| 8b | `0x4_1EE1C280` 是「模式码 → (w,h)」解码器（含 7680×4320 与 3840×2160 分支）；兄弟函数 `0x4_1EE1C370` 给画幅 (16,9)/(4,3) | **A**（结构）/B（语义） | §5.2 |
| 9 | 本窗口没有 PSM 格式码表（`0x348/0x1af/0x2de` 数据 0 命中） | **A** | §5.4 |
| 10 | `0x4_20D00000` 起 256 KiB 不是代码；末尾是两条 16 位递减斜坡 | **A**（非代码）/B（内容性质） | §6.1 |
| 11 | `0x4_1CB00000` 前 64 KiB 是稠密浮点内核、无字面量池 | **A** | §6.2 |
| 12 | 单地址空间、无 syscall、服务皆 `bl` | **B** | §3.3, §7.1 |
| 13 | 有 MMU 或硬件别名，且 VA = PA − `0x3_00000000` | **B**（H1/H2 未分） | §7.2 |
| 14 | 644 处 `mov w2,#行号` + `bl 0x4_1D3B3A20` = 带行号的日志/断言 | **B** | §7.1 |
| 15 | 本窗口是「控制/参数层」，不是内核/驱动/像素内核 | **B** | §3.2, §7.3 |
| 16 | 5 个 4 KiB 零洞的成因 | **C** | §8.1 |

---

## 十、**还需要 dump 什么**

按「每字节带来的信息量 / 对当前阻塞点的决定性」排序。地址都是**物理地址**，全部落在 Linux 不可见区，可用 `0x75`（半字）或现有 `dump` 流程；建议一律用 `tools/svc_strict.py`（严格读、零重试、fail-closed）。

| # | 起始 PA | 长度 | 理由 | 能决定什么 |
|---|---|---|---|---|
| **1** | `0x4_1ED00000` | **1 MiB** | 紧邻本窗口之下。已知 `0x4_1EDFF6B0` 是合法函数；本窗口偏移 0 那条 `b` 落到 `0x4_1EDFFEA4`（说明该函数体继续往下），函数头还要更靠前；同段内 `0x4_1EDFF6B0` 已被证实是另一个合法函数；`docs/56` 表里 `0x4_1ED00000–0x4_1EDFFFFF` 是 1 MB 采样漏掉的「空洞」 | **找到本模块的真正起点**：是否有段边界/模块头；`0x4_1EE00000` 相对模块基址的偏移；为「镜像头」假设定性 |
| **2** | `0x4_21200000` | **512 KiB** | 6,311 个指针里 **4,653 个**指向 `0x4_212xxxxx`（全部指针共 3,020 个不同值）；618 个矩形对象在 `0x4_212D6500` | **本层操作的数据本体**：618 个 `{x,y,w,h}` 矩形、256 B 步长的对象数组 → 直接回答「这是取景/测光/裁切/OSD 中的哪一个」；也是唯一可能藏 **格式/分辨率表** 的地方（§5.4 的负结果要在这里复核） |
| **3** | `0x4_1D3B2000` | **8 KiB** | 644 处调用都进 `0x4_1D3B3A20`（日志/断言），行号参数 39–16466 | 该函数极可能持有/引用**格式串表**→ 一旦拿到字符串，模块身份、源码文件名、错误文案一次性到位。**单字节信息量最高的一块** |
| **4** | `0x4_1CB00000` 已给 64 KiB；再补 `0x4_1CB00000`–`0x4_1CB40000` 的剩余 192 KiB（或直接 1 MiB） | 256 KiB–1 MiB | `bl` 最低目标 = `0x4_1CB1EDC0`；`0x4_1C000000–0x4_1CFFFFFF` 还有 **626 次** `bl` | 找**镜像低端**与入口。G9M2 的 RTOS 以 `mrs x0,mpidr_el1`（`0xD53800A0`）开场，本窗口 0 命中 ⇒ 该指纹若存在，只能在这种「低端/模块头」位置 |
| **5** | `0x4_0F810000` | **128 KiB**（`0x4_0F810000`+`0x4_0F870000` 各 64 KiB） | 34 个指针常量只指向这两个**固定地址**（`+0x60000` 相距），是全窗口唯二「非镜像区」的绝对地址 | 判定它们是 **MMIO 寄存器块**还是**固定 DMA 缓冲**。若是寄存器块，就能反推 RTOS 掌管哪些硬件（与 `docs/52` 的 SD 归属问题直接相关） |
| **6** | 不是 dump，是**一次读**（`0x5C`/`0x9B` 32 位绝对读） | 64 B @ `0x1EE00000` | §7.2 的 H1/H2 判别 | **MMU vs 硬件别名**：与 `0x4_1EE00000` 比对即可；决定 detour 是否必须处理 cache 一致性 |
| **7**（可选） | `0x4_1F000000` | 1 MiB | 618 + 469 个指针指向 `0x4_1F0xxxxx/0x4_1F1xxxxx`；`bl` 最高目标 `0x4_1FC50F50` | 补齐本模块的代码版图，顺便验证 §6 的「多模块拼接」判断 |

**不建议**再 dump 的：`0x4_20D00000` 一带（已证非代码）、`0x4_1EE00000` 的其他 1 MiB 切片（风格已知，边际收益低）。

**一次最小可执行的组合**：先做 #6（一次读，64 B）+ #3（8 KiB）——前者决定实验模型，后者最可能直接给出「这是什么」的字符串答案。

---

## 十一、命令速查（全部离线）

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump

# 0) 裸二进制 -> ELF，供任何 objdump 使用
python3 analysis/tools/raw2elf.py artifacts/ram/rtos_1ee00000.bin work/rtos/rtos_1ee.elf 0x41EE00000
$OJ -d --print-imm-hex --disassemble-zeroes work/rtos/rtos_1ee.elf > work/rtos/rtos_1ee.dis

# 1) 结构与零区
python3 analysis/tools/structure.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000

# 2) 控制流 / 函数边界 / 间接分支
python3 analysis/tools/flow.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 --top 15

# 3) 指针普查（表 + 目标分布）
python3 analysis/tools/ptrs.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000

# 4) 用 VA=PA-0x3_00000000 验证指针假设
python3 analysis/tools/xref.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000

# 5) 字面量池 -> 谁引用某地址
python3 analysis/tools/dataref.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000 --slot 0x41EED6A80 --list-top 10

# 6) 常量（分辨率/帧率/格式码，双路搜索）
python3 analysis/tools/consts.py artifacts/ram/rtos_1ee00000.bin 0x41EE00000

# 7) 同法分析其它 dump
python3 analysis/tools/raw2elf.py artifacts/ram/rtos_tail.bin work/rtos/rtos_tail.elf 0x420D00000
python3 analysis/tools/raw2elf.py artifacts/ram/rtos_cand_1cb00000_64k.bin work/rtos/rtos_1cb.elf 0x41CB00000
python3 analysis/tools/raw2elf.py artifacts/ram/bootrom.bin work/rtos/bootrom.elf 0x0
```

产物（均已生成，可删除重跑）：`work/rtos/rtos_1ee.elf`、`work/rtos/rtos_1ee.dis`、`work/rtos/structure_1ee.txt`。

---

## 十二、一句话交接

> 这 1 MiB **不是入口，也不是内核**：它是 RTOS 世界里的**控制/参数层**（查表 + 分派 + 标量浮点 + 带行号日志），几乎全是 `.text` 加内嵌字面量池，数据本体在 `0x4_212xxxxx`。它证明执行核看到的是 `VA = PA − 0x3_00000000` 的 DRAM 视图（79.4 % 的指针精确命中函数入口），但**无法从现有 dump 判定是 MMU 还是硬件别名**——这是一个 64 字节的读实验就能定死的问题，也是下一步性价比最高的动作。

---

## 十三、格式解码器的立即数定位（供 patch 实验）

> 追加日期：2026-11-29（第二次任务）　|　目标：把 `0x4_1EE1C280` / `0x4_1EE1C370` 的每一个常量定位到**字节**，供 `0x76` 写入实验
> 本节所有数字都由 `analysis/tools/gendoc_section.py` 从 dump 现场生成，**没有任何手抄**；生成时每个候选新编码都用独立解码器回读校验（`analysis/tools/patchplan.py`）。
> 只读分析，未接触相机。

### 13.0 先回答任务里的 5 个问题（结论先行）

| 问题 | 答案 |
|---|---|
| 1. 要反汇编的地址范围 | 用 `--start-address=0x4_1EE1C280 --stop-address=0x4_1EE1C400`。注意：**`llvm-objdump -b binary -m aarch64` 仍然是 GNU binutils 语法，Xcode 版不认**；必须先用 `analysis/tools/raw2elf.py` 包一层 ELF（见 §1.1）。等价且更可靠的替代是 `analysis/tools/patchmap.py`——它按 A64 位域手写解码，不依赖 objdump，输出带文件偏移 |
| 2. 分辨率常量是 `movz/movk` 拼的，还是字面量池 `ldr` 的？ | **全部是单条 `movz` 32 位立即数，没有任何 `movk`，也没有任何字面量池 `ldr`**。`(h<<32) \| w` 的拼接是 `orr x0, x1, x2, lsl #32`（不是 `bfi`） |
| 3. 物理地址 / 原始编码 / 当前值 | 见 §13.3（常量清单）与 §13.4（patch 候选），每条都带文件偏移、`0x76` index、半字拆分 |
| 4. 8K 分支的常量与选中逻辑 | 常量在 `0x4_1EE1C31C`（4320）与 `0x4_1EE1C320`（7680）；选中条件是 `sub w1,w0,#0x43c; cmp w1,#1; b.hi 默认` ⇒ **只有码 `0x43c`/`0x43d` 走 8K**。让 4K 返回 8K 只需改 2 个半字（P1a+P1b），或改 1 个半字让 `0x26c..0x26e` 直接跳到 8K 块（P4） |
| 5. 兄弟函数 `0x4_1EE1C370` | 见 §13.3 末尾：它把 `(16,9)` 或 `(4,3)` 两段**写进调用者给的缓冲区**（`str w0,[x1]` / `str w0,[x1,#4]`），不返回值；常量在 `0x4_1EE1C398/0x41EE1C3A0`（4,3）与 `0x4_1EE1C40C/0x414`（16,9） |

### 13.1 一个必须先说的发现：调用点只拿返回值当「是不是 4K」用

`0x4_1EE1C280` 全 1 MiB 只有 **3 个调用点**，其中两处紧跟着：

```text
0x41ee48dc4: bl    0x41ee1c280      ; x0 = (h<<32)|w
0x41ee48dc8: cmp   w0, #0xeff       ; ← 只比较低 32 位 = 宽度，阈值 3839 = 3840-1
0x41ee48dd8: str   x0, [sp, #0x98]  ; 完整 8 字节也存了一份
0x41ee48ddc: cset  w0, ls           ; w0 = (width <= 3839)
0x41ee48de0: lsl   w0, w0, #1       ; → 0 或 2
0x41ee48de8: str   w0, [sp, #0x8c]  ; 这个 0/2 标志后面当参数用
```

第二处（`0x41ee4a068`）用同样的 `cmp w1,#0xeff` 在 700 与 130 之间选一个乘数，再乘上面那个 0/2 标志。

**这条事实对实验设计很关键**：把 3840 改成 7680（P1）**不会**改变 `width <= 3839` 的判定（7680 仍然 > 3839），所以「4K→8K」在某些消费者眼里可能完全看不出变化。**要让运行时「明显地」走进另一条分支，应该改阈值附近的那一格（P3）或直接改跳转（P4）。**

### 13.2 完整反汇编（机械解码，逐字节对照）

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
python3 analysis/tools/patchmap.py artifacts/ram/rtos_1ee00000.bin \
        0x4_1EE00000 0x4_1EE1C280 0x4_1EE1C438
```

（`0x4_1EE1C400`–`0x4_1EE1C438` 是兄弟函数的尾部 + 第二个字面量池，任务只要到 `0x400`，这里一并给出以免断章。）

```text
物理地址    | 文件偏移 | 原始编码 | 反汇编（机械解码）                        | 说明
--------------------------------------------------------------------------------------------------------------------
0x41ee1c280 | 0x1C280 | 7109b81f | cmp w0, #0x26e                           | 码上限判定（无符号）
0x41ee1c284 | 0x1C284 | 54000428 | b.hi 0x41ee1c308                         | 码 > 0x26e → 另一支
0x41ee1c288 | 0x1C288 | 7109b01f | cmp w0, #0x26c                           | 
0x41ee1c28c | 0x1C28C | 54000502 | b.hs 0x41ee1c32c                         | **0x26c..0x26e → 4K 块**（P4 改这里）
0x41ee1c290 | 0x1C290 | 7101e41f | cmp w0, #0x79                            | 
0x41ee1c294 | 0x1C294 | 54000129 | b.ls 0x41ee1c2b8                         | <= 0x79 → 第二层
0x41ee1c298 | 0x1C298 | 7102041f | cmp w0, #0x81                            | 
0x41ee1c29c | 0x1C29C | 54000600 | b.eq 0x41ee1c35c                         | 0x81 → 1280x720
0x41ee1c2a0 | 0x1C2A0 | 52803c02 | movz w2, #0x1e0, lsl #0   => 0x1e0 (480) | 高=480
0x41ee1c2a4 | 0x1C2A4 | d2805001 | movz x1, #0x280, lsl #0   => 0x280 (640) | 宽=640
0x41ee1c2a8 | 0x1C2A8 | 7102141f | cmp w0, #0x85                            | 
0x41ee1c2ac | 0x1C2AC | 54000161 | b.ne 0x41ee1c2d8                         | !=0x85 → 默认/未知码路径
0x41ee1c2b0 | 0x1C2B0 | aa028020 | orr x0, x1, x2, lsl #32   => (x2 << 32) | x1 | **统一出口：x0 = (h<<32) | w**
0x41ee1c2b4 | 0x1C2B4 | d65f03c0 | ret                                      | 
0x41ee1c2b8 | 0x1C2B8 | 7101e01f | cmp w0, #0x78                            | 
0x41ee1c2bc | 0x1C2BC | 54000382 | b.hs 0x41ee1c32c                         | 0x78/0x79 → 4K 块
0x41ee1c2c0 | 0x1C2C0 | 7101bc1f | cmp w0, #0x6f                            | 
0x41ee1c2c4 | 0x1C2C4 | 54000460 | b.eq 0x41ee1c350                         | 0x6f → 1080p
0x41ee1c2c8 | 0x1C2C8 | 7101dc1f | cmp w0, #0x77                            | 
0x41ee1c2cc | 0x1C2CC | 54000420 | b.eq 0x41ee1c350                         | 0x77 → 1080p
0x41ee1c2d0 | 0x1C2D0 | 7101b41f | cmp w0, #0x6d                            | 
0x41ee1c2d4 | 0x1C2D4 | 540003e0 | b.eq 0x41ee1c350                         | 0x6d → 1080p
0x41ee1c2d8 | 0x1C2D8 | f81e0ffe | str x30, [sp, #-0x20]!   (pre-index)     | **默认路径**（未知码）：保存 lr、打日志
0x41ee1c2dc | 0x1C2DC | 528040c3 | movz w3, #0x206, lsl #0   => 0x206 (518) | 日志行号 = 518
0x41ee1c2e0 | 0x1C2E0 | 90000001 | adrp x1, 0x41ee1c000                     | 
0x41ee1c2e4 | 0x1C2E4 | f941b422 | ldr x2, [x1, #0x368]   -> 槽 0x41ee1c368 = 0x11f0ce690 | 本函数**唯一的字面量池引用**（日志上下文，不是分辨率）
0x41ee1c2e8 | 0x1C2E8 | 2a0003e1 | mov w1, w0                               | 把入参码当第 2 个日志参数
0x41ee1c2ec | 0x1C2EC | 52800000 | movz w0, #0x0, lsl #0   => 0x0 (0)       | 日志级别 0
0x41ee1c2f0 | 0x1C2F0 | 97965dd4 | bl 0x41d3b3a40                           | 日志/断言函数（在 0x4_1D3xxxxx 区）
0x41ee1c2f4 | 0x1C2F4 | 52805a02 | movz w2, #0x2d0, lsl #0   => 0x2d0 (720) | 默认返回值 高=720（P2' 可改）
0x41ee1c2f8 | 0x1C2F8 | d280a001 | movz x1, #0x500, lsl #0   => 0x500 (1280) | 默认返回值 宽=1280
0x41ee1c2fc | 0x1C2FC | aa028020 | orr x0, x1, x2, lsl #32   => (x2 << 32) | x1 | 返回 1280x720
0x41ee1c300 | 0x1C300 | f84207fe | ldr x30, [sp], #0x20   (post-index)      | 恢复 lr
0x41ee1c304 | 0x1C304 | d65f03c0 | ret                                      | 
0x41ee1c308 | 0x1C308 | 710e381f | cmp w0, #0x38e                           | 码 > 0x26e 后的分层
0x41ee1c30c | 0x1C30C | 54000169 | b.ls 0x41ee1c338                         | <= 0x38e → 第三层
0x41ee1c310 | 0x1C310 | 5110f001 | sub w1, w0, #0x43c                       | w1 = code - 0x43c
0x41ee1c314 | 0x1C314 | 7100043f | cmp w1, #0x1                             | 
0x41ee1c318 | 0x1C318 | 54fffe08 | b.hi 0x41ee1c2d8                         | 不在 {0x43c,0x43d} → 默认
0x41ee1c31c | 0x1C31C | 52821c02 | movz w2, #0x10e0, lsl #0   => 0x10e0 (4320) | **8K 高=4320**
0x41ee1c320 | 0x1C320 | d283c001 | movz x1, #0x1e00, lsl #0   => 0x1e00 (7680) | **8K 宽=7680**
0x41ee1c324 | 0x1C324 | aa028020 | orr x0, x1, x2, lsl #32   => (x2 << 32) | x1 | 返回 (4320<<32)|7680
0x41ee1c328 | 0x1C328 | d65f03c0 | ret                                      | 
0x41ee1c32c | 0x1C32C | 52810e02 | movz w2, #0x870, lsl #0   => 0x870 (2160) | **4K 高=2160**（P1/P2 改这里）
0x41ee1c330 | 0x1C330 | d281e001 | movz x1, #0xf00, lsl #0   => 0xf00 (3840) | **4K 宽=3840**（P1/P2/P3 改这里）
0x41ee1c334 | 0x1C334 | 17ffffdf | b 0x41ee1c2b0                            | 汇合到统一出口
0x41ee1c338 | 0x1C338 | 710e281f | cmp w0, #0x38a                           | 
0x41ee1c33c | 0x1C33C | 54ffff82 | b.hs 0x41ee1c32c                         | 0x38a..0x38e → 4K
0x41ee1c340 | 0x1C340 | 710a0c1f | cmp w0, #0x283                           | 
0x41ee1c344 | 0x1C344 | 54ffff40 | b.eq 0x41ee1c32c                         | 0x283 → 4K
0x41ee1c348 | 0x1C348 | 710a281f | cmp w0, #0x28a                           | 
0x41ee1c34c | 0x1C34C | 54fffc61 | b.ne 0x41ee1c2d8                         | 其它 → 默认
0x41ee1c350 | 0x1C350 | 52808702 | movz w2, #0x438, lsl #0   => 0x438 (1080) | **1080p 高=1080**
0x41ee1c354 | 0x1C354 | d280f001 | movz x1, #0x780, lsl #0   => 0x780 (1920) | **1080p 宽=1920**
0x41ee1c358 | 0x1C358 | 17ffffd6 | b 0x41ee1c2b0                            | 
0x41ee1c35c | 0x1C35C | 52805a02 | movz w2, #0x2d0, lsl #0   => 0x2d0 (720) | **720p 高=720**
0x41ee1c360 | 0x1C360 | d280a001 | movz x1, #0x500, lsl #0   => 0x500 (1280) | **720p 宽=1280**
0x41ee1c364 | 0x1C364 | 17ffffd3 | b 0x41ee1c2b0                            | 
0x41ee1c368 | 0x1C368 | 1f0ce690 | <数据 0x1f0ce690>                          | 字面量槽 = 0x000000011F0CE690 → PA 0x4_1F0CE690
0x41ee1c36c | 0x1C36C | 00000001 | <数据 0x00000001>                          | （上面这个 64 位常量的高半）
0x41ee1c370 | 0x1C370 | 7109b81f | cmp w0, #0x26e                           | ═══ 兄弟函数 0x4_1EE1C370：码 → 画幅 ═══
0x41ee1c374 | 0x1C374 | 540003c8 | b.hi 0x41ee1c3ec                         | 
0x41ee1c378 | 0x1C378 | 7109b01f | cmp w0, #0x26c                           | 
0x41ee1c37c | 0x1C37C | 54000482 | b.hs 0x41ee1c40c                         | 0x26c..0x26e → (16,9)
0x41ee1c380 | 0x1C380 | 7101e41f | cmp w0, #0x79                            | 
0x41ee1c384 | 0x1C384 | 54000149 | b.ls 0x41ee1c3ac                         | 
0x41ee1c388 | 0x1C388 | 7102041f | cmp w0, #0x81                            | 
0x41ee1c38c | 0x1C38C | 54000400 | b.eq 0x41ee1c40c                         | 0x81 → (16,9)
0x41ee1c390 | 0x1C390 | 7102141f | cmp w0, #0x85                            | 
0x41ee1c394 | 0x1C394 | 54000181 | b.ne 0x41ee1c3c4                         | !=0x85 → (16,9)+日志
0x41ee1c398 | 0x1C398 | 52800080 | movz w0, #0x4, lsl #0   => 0x4 (4)       | **(4,3) 分子 = 4**
0x41ee1c39c | 0x1C39C | b9000020 | str w0, [x1, #0x0]                       | 写 [x1] = 4
0x41ee1c3a0 | 0x1C3A0 | 52800060 | movz w0, #0x3, lsl #0   => 0x3 (3)       | **(4,3) 分母 = 3**
0x41ee1c3a4 | 0x1C3A4 | b9000420 | str w0, [x1, #0x4]                       | 写 [x1+4] = 3
0x41ee1c3a8 | 0x1C3A8 | d65f03c0 | ret                                      | 
0x41ee1c3ac | 0x1C3AC | 7101dc1f | cmp w0, #0x77                            | 
0x41ee1c3b0 | 0x1C3B0 | 540002e2 | b.hs 0x41ee1c40c                         | 0x77 → (16,9)
0x41ee1c3b4 | 0x1C3B4 | 7101b41f | cmp w0, #0x6d                            | 
0x41ee1c3b8 | 0x1C3B8 | 540002a0 | b.eq 0x41ee1c40c                         | 0x6d → (16,9)
0x41ee1c3bc | 0x1C3BC | 7101bc1f | cmp w0, #0x6f                            | 
0x41ee1c3c0 | 0x1C3C0 | 54000260 | b.eq 0x41ee1c40c                         | 0x6f → (16,9)
0x41ee1c3c4 | 0x1C3C4 | 52800202 | movz w2, #0x10, lsl #0   => 0x10 (16)    | 未知码：先写 (16,9) 再打日志
0x41ee1c3c8 | 0x1C3C8 | 52804583 | movz w3, #0x22c, lsl #0   => 0x22c (556) | 日志行号 = 556
0x41ee1c3cc | 0x1C3CC | b9000022 | str w2, [x1, #0x0]                       | 
0x41ee1c3d0 | 0x1C3D0 | 52800122 | movz w2, #0x9, lsl #0   => 0x9 (9)       | 
0x41ee1c3d4 | 0x1C3D4 | b9000422 | str w2, [x1, #0x4]                       | 
0x41ee1c3d8 | 0x1C3D8 | 90000001 | adrp x1, 0x41ee1c000                     | 
0x41ee1c3dc | 0x1C3DC | f9421822 | ldr x2, [x1, #0x430]   -> 槽 0x41ee1c430 = 0x11f0ce690 | 第二个字面量池引用（同一个上下文指针）
0x41ee1c3e0 | 0x1C3E0 | 2a0003e1 | mov w1, w0                               | 
0x41ee1c3e4 | 0x1C3E4 | 52800000 | movz w0, #0x0, lsl #0   => 0x0 (0)       | 
0x41ee1c3e8 | 0x1C3E8 | 17965d96 | b 0x41d3b3a40                            | 尾调用日志（省一个 ret）
0x41ee1c3ec | 0x1C3EC | 710e381f | cmp w0, #0x38e                           | 
0x41ee1c3f0 | 0x1C3F0 | 54000188 | b.hi 0x41ee1c420                         | 
0x41ee1c3f4 | 0x1C3F4 | 710e281f | cmp w0, #0x38a                           | 
0x41ee1c3f8 | 0x1C3F8 | 540000a2 | b.hs 0x41ee1c40c                         | 0x38a..0x38e → (16,9)
0x41ee1c3fc | 0x1C3FC | 710a0c1f | cmp w0, #0x283                           | 
0x41ee1c400 | 0x1C400 | 54000060 | b.eq 0x41ee1c40c                         | 0x283 → (16,9)
0x41ee1c404 | 0x1C404 | 710a281f | cmp w0, #0x28a                           | 
0x41ee1c408 | 0x1C408 | 54fffde1 | b.ne 0x41ee1c3c4                         | 
0x41ee1c40c | 0x1C40C | 52800200 | movz w0, #0x10, lsl #0   => 0x10 (16)    | **(16,9) 分子 = 16**（P5 改这里）
0x41ee1c410 | 0x1C410 | b9000020 | str w0, [x1, #0x0]                       | 
0x41ee1c414 | 0x1C414 | 52800120 | movz w0, #0x9, lsl #0   => 0x9 (9)       | **(16,9) 分母 = 9**（P5 改这里）
0x41ee1c418 | 0x1C418 | b9000420 | str w0, [x1, #0x4]                       | 
0x41ee1c41c | 0x1C41C | d65f03c0 | ret                                      | 
0x41ee1c420 | 0x1C420 | 5110f002 | sub w2, w0, #0x43c                       | 8K 码 0x43c/0x43d 也走 (16,9)
0x41ee1c424 | 0x1C424 | 7100045f | cmp w2, #0x1                             | 
0x41ee1c428 | 0x1C428 | 54fffce8 | b.hi 0x41ee1c3c4                         | 
0x41ee1c42c | 0x1C42C | 17fffff8 | b 0x41ee1c40c                            | 
0x41ee1c430 | 0x1C430 | 1f0ce690 | <数据 0x1f0ce690>                          | 字面量槽（与 0x41EE1C368 同值）
0x41ee1c434 | 0x1C434 | 00000001 | <数据 0x00000001>                          |
```
**读法**：
- 三个分辨率常量块各是「两条 `movz` + 一条 `orr` + `ret`/`b`」；`w2` 存高、`x1` 存宽，`orr x0,x1,x2,lsl#32` 把高搬到高 32 位。因为 `movz w2` 是 32 位写、会零扩展到 `x2`，所以移位后不会带脏高位。
- `0x4_1EE1C2D8` 起的**默认路径**是唯一带栈帧和 `bl` 的分支（未知码 → 打日志 518 → 返回 1280×720）。
- 本函数**只有一个字面量池引用**：`0x4_1EE1C2E4` 的 `ldr x2,[x1,#0x368]` → 槽 `0x4_1EE1C368` = `0x1_1F0CE690`（日志上下文指针，**不是分辨率**）。兄弟函数在 `0x4_1EE1C3DC` 引用 `0x4_1EE1C430`，同一个值。

### 13.3 常量清单（每一条都可 `0x75` 读回校验）

| 物理地址 | 文件偏移 | 原始 4 字节 | 当前值 | 含义 | 谁走到这里 |
|---|---|---|---|---|---|
| `0x41ee1c31c` | 0x1C31C | `02 1c 82 52` | **4320** | 8K 块：高 | 码 == 0x43c 或 0x43d（`sub w1,w0,#0x43c; cmp w1,#1` + `b.hi` 默认） |
| `0x41ee1c320` | 0x1C320 | `01 c0 83 d2` | **7680** | 8K 块：宽 | 同上 |
| `0x41ee1c32c` | 0x1C32C | `02 0e 81 52` | **2160** | 4K 块：高 | 码 0x26c..0x26e / 0x78..0x79 / 0x38a..0x38e / 0x283 |
| `0x41ee1c330` | 0x1C330 | `01 e0 81 d2` | **3840** | 4K 块：宽 | 同上（**四个入口都汇到这里**） |
| `0x41ee1c350` | 0x1C350 | `02 87 80 52` | **1080** | 1080p 块：高 | 码 0x6d / 0x6f / 0x77 / 0x28a |
| `0x41ee1c354` | 0x1C354 | `01 f0 80 d2` | **1920** | 1080p 块：宽 | 同上 |
| `0x41ee1c35c` | 0x1C35C | `02 5a 80 52` | **720** | 720p 块：高 | 码 0x81 |
| `0x41ee1c360` | 0x1C360 | `01 a0 80 d2` | **1280** | 720p 块：宽 | 码 0x81 |
| `0x41ee1c2f4` | 0x1C2F4 | `02 5a 80 52` | **720** | 默认返回值：高 | 所有未识别码（先打日志 518） |
| `0x41ee1c2f8` | 0x1C2F8 | `01 a0 80 d2` | **1280** | 默认返回值：宽 | 同上 |
| `0x41ee1c2a0` | 0x1C2A0 | `02 3c 80 52` | **480** | 640x480 块：高 | 码 0x85 |
| `0x41ee1c2a4` | 0x1C2A4 | `01 50 80 d2` | **640** | 640x480 块：宽 | 码 0x85 |

（画幅常量不在这张表里——它们属于兄弟函数 `0x4_1EE1C370`，见下表。）

兄弟函数 `0x4_1EE1C370`（码 → 画幅，写 `[x1]`/`[x1+4]`，无返回值）：

| 物理地址 | 文件偏移 | 原始 4 字节 | 当前值 | 含义 | 谁走到这里 |
|---|---|---|---|---|---|
| `0x41ee1c398` | 0x1C398 | `80 00 80 52` | **4** | 画幅分子 | 仅码 `0x85`（640×480） |
| `0x41ee1c3a0` | 0x1C3A0 | `60 00 80 52` | **3** | 画幅分母 | 仅码 `0x85` |
| `0x41ee1c3c4` | 0x1C3C4 | `02 02 80 52` | 16 | 未知码先写 16 | 未识别码（然后打日志 556） |
| `0x41ee1c3d0` | 0x1C3D0 | `22 01 80 52` | 9 | 未知码再写 9 | 同上 |
| `0x41ee1c40c` | 0x1C40C | `00 02 80 52` | **16** | (16,9) 分子（共享尾） | 0x26c..0x26e / 0x78..0x79 / 0x6d / 0x6f / 0x77 / 0x81 / 0x38a..0x38e / 0x283 / 0x28a / 0x43c / 0x43d |
| `0x41ee1c414` | 0x1C414 | `20 01 80 52` | **9** | (16,9) 分母 | 同上 |

⇒ 画幅只有两种取值：**640×480 → (4,3)，其余全部 (16,9)**（8K 也是 16:9，正确）。

### 13.4 patch 候选表（可直接照做）

地址均为**物理地址**，`0x76` index 按仓库已证的 `PA = 0x4_00000000 + 2 × index` 换算（例如 `0x4_1EE890C0 → 0xF744860`，与 `docs/62` 的 `0x0F744860` 一致；本节 `0x4_1EE1C330 → 0xF70E198`）。

| # | 物理地址 | 原始编码（当前值） | 改成（编码） | 0x76 写什么 | 效果 |
|---|---|---|---|---|---|
| P3 | `0x41ee1c330` | `d281e001` = 4K 宽 3840 | `d281dfe1` = movz x1, #0xeff | **1 个半字**：idx `0xF70E198` ← `0xDFE1` | 几何几乎不变（-1 像素），但两个调用点的 `cmp w0,#0xeff` 由 false 翻成 true，`cset ls` 由 0 变 2，下游 700/130 的选择翻转。**最小风险、语义翻转** |
| P4 | `0x41ee1c28c` | `54000502` = b.hs 0x4_1EE1C32C | `54000482` = b.hs 0x41ee1c31c | **1 个半字**：idx `0xF70E146` ← `0x0482` | 只有码 0x26c..0x26e 改走 8K 块（返回 7680x4320）；其它 4K 入口不变。同时是「哪一族码在跑」的探针 |
| P1a | `0x41ee1c32c` | `52810e02` = 4K 高 2160 | `52821c02` = movz w2, #0x10e0 | 2 个半字：idx `0xF70E196` ← `0x1C02`；idx `0xF70E197` ← `0x5282` | 配合 P1b，4K 分支整体返回 8K；`cmp w0,#0xeff` 不变 |
| P1b | `0x41ee1c330` | `d281e001` = 4K 宽 3840 | `d283c001` = movz x1, #0x1e00 | 2 个半字：idx `0xF70E198` ← `0xC001`；idx `0xF70E199` ← `0xD283` | 同上 |
| P2a | `0x41ee1c32c` | `52810e02` = 4K 高 2160 | `52808702` = movz w2, #0x438 | 2 个半字：idx `0xF70E196` ← `0x8702`；idx `0xF70E197` ← `0x5280` | 配合 P2b，4K 分支掉到 1080p；`cmp w0,#0xeff` 翻转 |
| P2b | `0x41ee1c330` | `d281e001` = 4K 宽 3840 | `d280f001` = movz x1, #0x780 | 2 个半字：idx `0xF70E198` ← `0xF001`；idx `0xF70E199` ← `0xD280` | 同上；两条调用点的 4K 标志都会变 |
| P5a | `0x41ee1c40c` | `52800200` = 画幅 16 | `52800080` = movz w0, #0x4 | **1 个半字**：idx `0xF70E206` ← `0x0080` | 配合 P5b，所有已知模式的画幅变 (4,3)；与分辨率解耦，缓冲区尺寸基本不变 |
| P5b | `0x41ee1c414` | `52800120` = 画幅 9 | `52800060` = movz w0, #0x3 | **1 个半字**：idx `0xF70E20A` ← `0x0060` | 同上 |
| P6a | `0x41ee1c31c` | `52821c02` = 8K 高 4320 | `52810e02` = movz w2, #0x870 | 2 个半字：idx `0xF70E18E` ← `0x0E02`；idx `0xF70E18F` ← `0x5281` | 反方向：把 8K 码族降成 4K，探「0x43c/0x43d 是否被用到」 |
| P6b | `0x41ee1c320` | `d283c001` = 8K 宽 7680 | `d281e001` = movz x1, #0xf00 | 2 个半字：idx `0xF70E190` ← `0xE001`；idx `0xF70E191` ← `0xD281` | 同上 |

**「1 个半字」意味着什么**：`0x76` 一次写 2 字节，所以标注「1 个半字」的 P3/P4/P5a/P5b 是**单次写入、不存在指令撕裂**——高低半字里只有低半字变化，写下去立即就是完整的合法指令。标注「2 个半字」的（P1/P2/P6）需要两次写，中间那一刻是「合法指令 + 错误立即数」（已逐条验算，见 §13.6），不会变成非法指令。

**写入前的 anchor 校验表**（用 `0x75` 读回，逐条对上才准写；「唯一性」= 这 4 字节在整 1 MiB 里出现几次）：

| 物理地址 | 期望 4 字节 | 读回半字（低/高） | 0x75 index | 4 字节唯一性 |
|---|---|---|---|---|
| `0x41ee1c330` | `01 e0 81 d2` | `0xE001` / `0xD281` | `0xF70E198` / `0xF70E199` | 1 次 |
| `0x41ee1c28c` | `02 05 00 54` | `0x0502` / `0x5400` | `0xF70E146` / `0xF70E147` | 1 次 |
| `0x41ee1c32c` | `02 0e 81 52` | `0x0E02` / `0x5281` | `0xF70E196` / `0xF70E197` | 1 次 |
| `0x41ee1c40c` | `00 02 80 52` | `0x0200` / `0x5280` | `0xF70E206` / `0xF70E207` | 26 次 |
| `0x41ee1c414` | `20 01 80 52` | `0x0120` / `0x5280` | `0xF70E20A` / `0xF70E20B` | 32 次 |
| `0x41ee1c31c` | `02 1c 82 52` | `0x1C02` / `0x5282` | `0xF70E18E` / `0xF70E18F` | 1 次 |
| `0x41ee1c320` | `01 c0 83 d2` | `0xC001` / `0xD283` | `0xF70E190` / `0xF70E191` | 1 次 |

（唯一性 1 次的 entry 可以当作 S5 式「值锚点」：即使不知道地址，也能靠这 4 字节把位置找出来；P5 的两条只有 26/32 次，只能靠绝对地址定位。）

### 13.5 建议的实验顺序（从最省到最有信息量）

| 步 | 做什么 | 判读 |
|---|---|---|
| 0 | 用 `0x75` 把 §13.4 的 anchor 全部读回比对 | 任一条不符 → **停止**，布局与 dump 不同，禁止写 |
| 1 | **P3**（1 个半字，idx `0xF70E198` ← `0xDFE1`）：把 4K 宽压到 3839 | 选一个 4K 录制模式，录一段。如果画幅/码率/时长限制/码流参数有任何变化 → **写入已被 RTOS 看见**，而且就命中在这个函数 |
| 2 | 回滚 P3（写回 `0xE001`），确认恢复 | 恢复不了就是**缓存/一致性**问题，不是写入失败 |
| 3 | **P4**（1 个半字，idx `0xF70E146` ← `0x0482`）：码 `0x26c..0x26e` 改走 8K | 换用另一个 4K 模式再录。若只有某个模式变了 → 说明**码族**定位成功（这一步同时告诉你当前模式用的是哪一族码） |
| 4 | **P1a+P1b**（4 个半字）：4K 分支返回 7680×4320 | 若录像变成 8K 或直接失败/花屏 → 强证据；若毫无变化，见 §13.7 的三选一 |
| 5 | **P5a+P5b**：画幅 (16,9) → (4,3) | 独立于分辨率的第二条可见性通道（但 anchor 不唯一，必须靠绝对地址） |

### 13.6 撕裂分析（针对需要 2 次写的候选）

`0x76` 每次只写 2 字节，所以一个 4 字节指令会有一瞬间处于「旧高半 + 新低半」或「新高半 + 旧低半」。逐条验算结果：

| 候选 | 旧 → 新 | 只写低半之后 | 只写高半之后 | 结论 |
|---|---|---|---|---|
| P1a `0x1C32C` | `52810e02` → `52821c02` | `52811c02` = `movz w2,#0x8e0`(2272) | `52820e02` = `movz w2,#0x1070`(4208) | 中间态都是合法 `movz`，只是高度错一次 |
| P1b `0x1C330` | `d281e001` → `d283c001` | `d281c001` = `movz x1,#0xe00`(3584) | `d283e001` = `movz x1,#0x1f00`(7936) | 同上，宽度错一次 |
| P2a `0x1C32C` | `52810e02` → `52808702` | `52818702` = `movz w2,#0xc38`(3128) | `52800e02` = `movz w2,#0x70`(112) | 同上 |
| P2b `0x1C330` | `d281e001` → `d280f001` | `d281f001` = `movz x1,#0xf80`(3968) | `d280e001` = `movz x1,#0x700`(1792) | 同上 |
| P3 / P4 / P5 | 只有低半字变化 | — | — | **无撕裂** |

实践含义：2 次写的候选即使被打断，最坏结果是**某一次调用返回一个错误但合法的分辨率**（不是崩溃）；1 次写的候选根本没有这个窗口。

### 13.7 风险与前提（必须一起看）

1. **I-cache 是最大不确定性**。`0x76` 是外部总线写，直通 DRAM，**不经过核的 D-cache/I-cache**。DRAM 一定被改了（`0x75` 回读可证），但执行核可能仍在用旧的 I-cache 行。A53 的 L1I 只有 32–64 KiB，正常操作（开菜单、切模式）几乎必然把它挤掉，但**不能保证**。
   - 因此「读回正确 + 行为不变」有三解释：**(a)** 核没重新取指（I-cache 陈旧）；**(b)** 这个函数不在当前模式的实际路径上；**(c)** 值确实变了但下游不看它。
   - 降低 (a) 的办法：写完**先做一轮不相关的操作**（开关菜单、切几个模式、回放一次）再去录，给 L1I 足够的压力。
   - 注意 P3/P4 的「翻转分支」设计，就是为了让 (c) 尽可能不成立——它改的是控制流，不是可能被乘 0 的数值。
2. **PA vs VA**：`0x76` 写的是物理地址，本层代码在 `VA = PA − 0x3_00000000` 下运行（§7.2）。两者指向同一物理字节，与 MMU/别名之争无关，所以 patch 的**落点**是确定的。
3. **缓冲区尺寸**：如果这个返回值最终被当作 stride/尺寸，4K→8K（P1）有越界风险；P2（降到 1080p）和 P3（3840→3839）都是**只减不增**，相对安全。**首次实验请用 P3。**
4. **不是「格式门控」**：本函数只做「码 → 几何」，没有码表校验，也不碰 PSM 格式码（§5.4 已证本窗口没有 `0x348/0x1af` 表）。所以这些 patch **不会**解锁 4K60 之类的功能，只能用来验证「写入是否被 RTOS 看见」。
5. **回滚**：每个候选都给了原值（§13.4 的「原始编码」列）。P3/P4/P5 的回滚就是再写一次原半字，同样是单次写。
6. **为什么这个函数适合当探针**：`0x4_1EE1C280` 是 228 字节的**纯函数**——无锁、无 I/O、无全局写、无间接调用，只有「未知码」那一条分支会打日志。改它的常量最坏结果是**某次配置拿到一个错误的分辨率/画幅**，不会破坏控制流或写坏 flash；而且它有两个独立的可见性通道（返回值里的宽高、以及 `width<=3839` 这个布尔），比改一个只被存起来、可能再也不用的字段要可靠得多。

### 13.8 复现命令

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
# 1) 逐字节反汇编（不依赖 objdump）
python3 analysis/tools/patchmap.py artifacts/ram/rtos_1ee00000.bin \
        0x4_1EE00000 0x4_1EE1C280 0x4_1EE1C438
# 2) 生成/校验所有 patch 候选（含撕裂态与 anchor 唯一性）
python3 analysis/tools/patchplan.py artifacts/ram/rtos_1ee00000.bin 0x4_1EE00000
# 3) 生成本节所有表格（与上面同源）
python3 analysis/tools/gendoc_section.py artifacts/ram/rtos_1ee00000.bin 0x4_1EE00000
```

### 13.9 一句话

> 4 个分辨率常量、2 个画幅常量、1 个阈值比较，**全部是 `movz` 立即数**（无 `movk`、无字面量池），地址与字节见 §13.3/§13.4；其中 **P3 只需一次半字写（idx `0xF70E198` ← `0xDFE1`）**，无撕裂、几何只减 1 像素、但会让调用点的 `width <= 3839` 判定翻转——这是目前最干净的「`0x76` 写入是否被 RTOS 看见」探针。

---
