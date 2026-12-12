# 外设寄存器快照与 ICC 控制窗：硬件状态事实

> 建立日期：2026-11-29　|　分析者：离线静态分析（**未接触相机**，相机当前需复位）
> 对象：`artifacts/periph/*.bin`（11 块 × 1 KiB）、`artifacts/ram/icc_ctrl.bin`（32 KiB @ `0x4_00100000`）、`artifacts/ram/spl_08000000_128k.bin`（前 64 KiB 是 SPL）
> 旁证（本次首次启用，**改变了本报告的可靠性等级**）：仓库里躺着一套**厂商内核源码**——
> `firmware/ospo/linux-src/linux-4.19.124/`（含 DTS/DTSI）与
> `external/lumix-s1m2-research/analysis/sources/kernel_selected/linux-4.19.124/`
> （含 `clk-milbeaut.c`、`sni_dsp_drv_m20v.c`、`sni_dsp_reg_m20v.h`、`i2c-milbeaut.c`、`reset-milbeaut.c`、
> `include/dt-bindings/clock/milbeaut,m20v-clock.h`、`.../reset/milbeaut,m20v-reset.h`）。
> 因此**时钟门控、DSP/CNN、I2C、复位**四节不再是"按常见布局猜"，而是按厂商驱动的寄存器定义逐位解码。
>
> 证据等级沿用本仓库约定：**A** = 可由现有 dump 逐字节复核；**B** = 多条静态证据支持但无运行态闭环；**C** = 候选假设。

---

## 〇、一页速览

| 问题 | 结论 | 等级 |
|---|---|---|
| ICC 窗 `+0x4` 的 `03 03 03 03` 是不是 4 核启动标志 | **是。** 与 `libiefwcpu.so:CPU_Initialize` 写的 `0x400100004+n`（n=核号）**地址逐字节对应**；且 `+0x2003 == 0x03` 又精确对上它写的第二个地址 `0x400102003`。两个独立地址同时命中 ⇒ 不是巧合 | A（地址/值）/ B（语义=启动标志） |
| ICC 窗是 4 个 8 KiB 环形队列吗 | **不是**（至少本快照不是）。`+0x0 / +0x2000 / +0x4000 / +0x6000` 四个"窗口头"内容完全不同，没有 8 KiB 周期；只有 CPU0 窗口的 `+0x18` 恰好符合 `.ko` 的环头（`len=0x200`、`r=w=0`） | A |
| `+0x3000 / +0x4000` 的表是什么 | **7 条 512 字节帧，`u32[0]=0x00012000`**，与 `dfs:0x41e6e8` 的帧格式（`cmd=0x12000`、`sub=0`、总长 512 B）完全一致。4 条 `sub=0`（dfs 合法）、3 条 `sub=1` | A（格式）/ B（归属 dfs） |
| `+0x429A / +0x449A` 的 `"SDSD128"` | 512 B 记录**载荷内**的字符串（记录 `+0x9A`），同一记录 `+0x38` 是 `"LUMIX"`。二者是**成对出现的 SD/卷标识**，不是头部魔数 | A（位置）/ B（语义） |
| `+0x20..0x2000` 那片"单比特字" | **40 字节步长的记录数组，204 条**（自相关在 lag=40 上峰值 264，且 `0x20 + 204×0x28 == 0x2000` 精确闭合）；71 % 的非零字只含 1 个 bit ⇒ 位图性质 | A（结构）/ C（语义） |
| 4 个核都在 GIC 里注册吗 | **GIC 侧：是。** `TYPER.CPUNumber=3` → 4 核；GICR 区 `0x80000 = 4×0x20000`（4 个 redistributor）；SPL 里 `SGI_base = GICR+0x10000` 也印证了 redistributor 的 frame 布局。**但 DTB 只让 CPU3 跑**（`cpu@0/1/2 status="disabeld"/"disabled"`，`cpu@3="okay"`） | A |
| 中断怎么分组 | 52 个 INTID 在 **Group 0**（安全组），其中 44 个**不被任何 DTB 节点认领**；IPCU 邮箱中断（38–41、51–52）全在 Group 0。`ISENABLER == ISPENDR` 逐字相等、`ISACTIVER=0` ⇒ 已使能但从未被取走 | A（数据）/ B（含义） |
| SD 卡控制器时钟 | **关**（`sdioclk` bit16=1、`hclk_sdio` bit18=1）；配合 `sdhci_19830000.bin` 全零 ⇒ Linux 侧 SDHCI **未上电未启用**（SD 卡归 RTOS） | A |
| NAND / eMMC / PCIe 时钟 | **全关**（NAND bit24/26、eMMC bit28/30、PCIe bit20/24/28 均为 1） | A |
| DSP 时钟 | **DSP0/DSP1 核时钟关**（bit0/bit2=1），但 `hclk_dsp`/`dsptimclk` 开 | A |
| CNN 时钟 | **开**（`aclk_cnn` bit26=0、`cnnclk` bit24=0） | A |
| USB3 时钟 | **开**（`aclk_usb` bit14=0） | A |
| `usb3_19880000.bin` 首 4 字节 `0x01100020` | **不是 dwc3 的 ID**：这是 **xHCI 能力寄存器**——`CAPLENGTH=0x20`、`HCIVERSION=0x0110`（xHCI 1.10）。控制器 `USBCMD=0`、`USBSTS.HCHalted=1` ⇒ **已上电但停住** | A |
| `misc_top 0x0D150000` 是复位状态寄存器吗 | **不是。** DTB 里它是 `socionext,misctop-m20v`（**status=disabled**，RAM 掉电控制）；真正的复位控制器是 `socionext,milbeaut-m20v-reset` @ **`0x1BA00200`**(0xE00) + **`0x1BB00E00`**(0x80) | A |
| `misc_top` 里能看到什么 | `+0x1AC` 有 `0x00008100`，其中 **bit15 = `EMMEINTS`**（`reset-milbeaut.c` 里 `RESSIGT0_BASE 0x0d1501ac` + `EMMEINTS BIT(15)`）⇒ 这个块确实含"芯片顶"信号寄存器，但**没有复位状态位** | A |
| DSP/CNN 窗（29 字节非零） | 按厂商头文件逐位解码：`DSPCTRL0.SDD0=SDD1=1`（两核 shutdown）、`PSUMON0.LPACK0/1=LPACT0/1=1`（低功耗已应答）、`PSUCTRL0.LPREQ0/1=1`、`CNN_CTRL1.CSYSACK=1,CACTIVE=1`、10 个 AXI 口控制全为 `0x0202` | A（位域）/ B（极性=停机） |
| UART0 为什么 954/1024 非零 | **不是 FIFO 未初始化、也不是读错映射。** DTB 里 8 个 `usio_uart` 每个只有 **0x10 字节**；`0x00–0x7F` 是 8 个端口的寄存器组，**`0x80–0x3FF` 是未译码空间，读回全 `0xFF`**（896 B）。另每个 16 B 块内 `+0x08` 本身就是 `0xFFFFFFFF` 寄存器 | A |
| SPL 干了什么 | EL3 初始化 → 拷 `.data`(768 B)/清 `.bss`/设栈 → GICv3 初始化（GICD `0x0D000000`、GICR `0x0D080000`）→ 安全定时器 `CNTPS_TVAL=0x5DC0` → **读 `0x15FF4000` 低 4 位当启动模式** → 经 RAM 里的函数指针表分派到 NOR/NAND/SD 等引导设备 | A（流程）/ B（地址含 `+0x08000000` 别名） |
| SPL 从 `0x20000000` 读什么 | 读的是**下一级镜像头**：`[0x20000004]`、`[0x20000008]`、`[0x2000000C]`、`[0x20000010]` 四个字（DTB：`/nor_mem@20000000/flash@20000000` = CFI NOR，256 MB） | A（读偏移）/ B（=NOR） |
| SPL "存储控制器初始化" | **本 SPL 里没有 DDR 初始化代码**：全部 `adrp` 目标只有 22 个页（去掉自身代码/数据段后仅 6 组），没有 DDR 控制器寄存器块（见 §9.5）。它是**引导介质加载器**，不是 DDR init | A（负结果） |

**一句话**：这颗 SoC 的 Linux 世界只驱动极少数外设（USB3 + 1 个 UART + GPIO + SD 卡经 IPC），
SD/eMMC/NAND/PCIe 的时钟被显式关断、SDHCI 寄存器全零、DSP 双核 shutdown、CNN 却仍在时钟上；
GIC 里 4 个核都注册了但只有 CPU3 被 DTB 放开，52 个安全组中断基本无人认领；
ICC 窗里留着 7 条 512 B 的 dfs 帧和 4 个核的 `0x03` 标志字节。

---

## 一、方法与可复现基线

### 1.1 校验和

```bash
cd /Users/zhaowenchao/work_space/lumix-firmware-research
shasum -a 256 artifacts/periph/*.bin artifacts/ram/icc_ctrl.bin artifacts/ram/spl_08000000_128k.bin
```

| 文件 | 大小 | SHA-256（前 16） |
|---|---|---|
| `clock_ctrl_0d152000.bin` | 1024 | `78e3e1a6e5d29a2a` |
| `GIC-v3_0d000000.bin` | 1024 | `acf4fb133b155822` |
| `misc_top_0d150000.bin` | 1024 | `75d3a46bfb67f5a9` |
| `DSP_CNN_peri_1d000000.bin` | 1024 | `4a0ca39ce68f0d69` |
| `UART0_0e700000.bin` | 1024 | `b6585c06b180ba53` |
| `I2C0_0e005000.bin` | 1024 | `4d8660ca334103ea` |
| `usb3_19880000.bin` | 1024 | `c204747a63199d8c` |
| `sdhci_19830000.bin` | 1024 | `5f70bf18a0860070` = **空文件的 SHA-256**（全零） |
| `snrtos0/1/2_0c85{1,2,3}000.bin` | 1024 | 同上（全零） |
| `icc_ctrl.bin` | 32768 | `f08000ca6f04e3d8` |
| `spl_08000000_128k.bin` | 131072 | `5f915cfc5eac0f98` |

### 1.2 三件套工具（本报告新增，均可离线重跑）

| 文件 | 作用 |
|---|---|
| `analysis/tools/fdt.py` | 纯 Python FDT(DTB) 解析器（无 `dtc` 也能跑）——本报告所有"地址/属性"结论的来源 |
| `analysis/tools/ccu.py` | 从厂商 `clk-milbeaut.c` **正则解析**门控表，再逐位解码 `clock_ctrl_0d152000.bin` |
| `analysis/tools/raw2elf.py` | 既有工具：裸二进制 → 最小 ELF64，供 `llvm-objdump` 反汇编 SPL |

```bash
python3 analysis/tools/fdt.py artifacts/ram/pvc04v.dtb /soc          # 看 /soc 全树
python3 analysis/tools/fdt.py artifacts/ram/pvc04v.dtb misc_top      # 单节点
python3 analysis/tools/ccu.py                                        # 时钟门控全解码
```

> ⚠️ DTB 的 `struct` 起点比头部字段 `off_dt_struct` 早 4 字节（`0x3c` vs `0x38`），
> `fdt.py` 用"跳过前导 0 字"容错。这是这份 dump 的特点，不是解析器 bug。

### 1.3 DTB 里被本报告反复引用的地址

| 块 | 地址 | 大小 | DTB 节点 / compatible |
|---|---|---|---|
| GICD | `0x0D000000` | `0x10000` | `arm,gic-v3` |
| GICR | `0x0D080000` | `0x80000` | `#redistributor-regions=1` |
| misc_top | `0x0D150000` | `0x800` | `socionext,misctop-m20v`（**disabled**） |
| pinctrl | `0x0D151000` | `0x1000` | `socionext,milbeaut-m20v-pinctrl` |
| CCU | `0x0D152000` | `0x3000` | `socionext,milbeaut-m20v-2-ccu` |
| UART0..7 | `0x0E700000 + n*0x10` | **`0x10`/个** | `socionext,milbeaut-usio-uart` |
| I2C0..2 | `0x0E005000 + n*0x400` | `0x400` | `socionext,m20v-i2c` |
| SDHCI | `0x19830000` | `0x4000` | `socionext,milbeaut-m20v-sdhci-3.0` |
| NAND | `0x19800000` | `0x10000` | `cdns,hp-nfc` |
| eMMC | `0x19810000` | `0x200` | `socionext,mlb01-emmc-5.0` |
| USB3 dwc3 | `0x19880000` | `0x10000` | `snps,dwc3` |
| DSP/CNN peri | `0x1D000000` | **`0xCC`** | `socionext,dsp-peri-device` |
| DSP IPCU | `0x1D001000` | `0x904` | `socionext,dsp-ipcu-device` |
| 复位控制器 | `0x1BA00200`(0xE00)+`0x1BB00E00`(0x80) | — | `socionext,milbeaut-m20v-reset` |
| **NOR flash** | `0x20000000` | `0x10000000` | `cfi-flash`（`/nor_mem@20000000`） |
| ICC 窗 | `0x4_00100000` | `0x8000` | 无 DTB 节点（驱动硬编码） |

---

## 二、`icc_ctrl.bin`（32 KiB @ `0x4_00100000`）结构解析

### 2.1 全窗非零分布：前 0x5000 才有人，后 0x3000 几乎全空

```bash
python3 - <<'EOF'
d=open('artifacts/ram/icc_ctrl.bin','rb').read()
for i in range(0,len(d),0x200):
    c=sum(1 for b in d[i:i+0x200] if b)
    if c: print(f"+0x{i:04x}: {c:3d} nonzero bytes")
EOF
```

结果（按 512 B 块统计，只列非零块）：

```
+0x0000 39   +0x0200 24   +0x0400 46   +0x0600 61   +0x0800 19   +0x0a00 30
+0x0c00 18   +0x0e00 47   +0x1000 89   +0x1200 42   +0x1400 12   +0x1600 135
+0x1800 33   +0x1a00 22   +0x1c00 32   +0x1e00 60   +0x2000 35
+0x2600 7    +0x2800 7    +0x2a00 10   +0x2c00 10   +0x2e00 8
+0x3000 219  +0x3200 167  +0x3400 194  +0x3600 134  +0x3800 8  +0x3a00 7  +0x3c00 3  +0x3e00 9
+0x4000 135  +0x4200 144  +0x4400 184  +0x4600 3
+0x4e00 5    +0x5000 2    +0x6600 11   +0x7200 3    +0x7c00 2
```

⇒ 有效内容集中在 **`0x0000–0x2100`** 与 **`0x3000–0x4600`**；
`0x3800–0x4000`、`0x4600–0x8000` 基本是空的（"槽位存在但未使用"）。

### 2.2 头部 `+0x00..0x20`【已验证 + 推测】

```bash
xxd -l 0x40 artifacts/ram/icc_ctrl.bin
# 00000000: c010 0000 0303 0303 0200 0000 0000 0000
# 00000010: 0200 0000 0e00 0000 0002 0000 0000 0000
```

| 偏移 | 值 | 推测含义 | 等级 |
|---|---|---|---|
| `+0x00` | `0x000010C0` (4288) | 魔数/结构长度/版本号；**跨会话稳定**（见 2.3） | A（值）/ C（含义） |
| `+0x04` | `0x03030303` | **4 个核的标志字节，每个 = 3** | A（地址/值）/ B（语义） |
| `+0x08` | `0x00000002` | 状态/版本 = 2 | C |
| `+0x0C` | 0 | — | A |
| `+0x10` | `0x00000002` | 可能是"CPU 数 = 2"或"协议版本 2" | C |
| `+0x14` | `0x0000000E` (14) | **通道数 = 14**（与 dfs/ICC 的通道规模同量级） | C |
| `+0x18` | `0x00000200` (512) | **消息长度 = 512**（下文 2.5 证实记录正好 512 B） | B |
| `+0x1C` | 0 | — | A |

**关于 `03 03 03 03` 的确认**（任务要求重点确认/证伪）：

`libiefwcpu.so:CPU_Initialize`（`0x1d98`，见 `analysis/binaries.md` §2.4）做三件事：
`mmap(/dev/mem, 0x400100000, 24)` → 若 `byte[0x400100004+idx] == 2` 则写 3；再 `mmap(0x400102000, 8)` →
若 `byte[0x400102003] == 2` 则写 3。本 dump：

```python
d=open('artifacts/ram/icc_ctrl.bin','rb').read()
print(d[0x04:0x08].hex())   # 03030303   <- 0x400100004..7 四个核标志
print(d[0x2003])            # 3          <- 0x400102003
```

两个地址**同时**命中且值都等于库写入的 `3`。
**结论：`+0x4..+0x7` 就是 4 个核的启动标志字节（`0x400100004+n`），已被确认，不是巧合。**
`+0x2003` 是同一套机制的第二个标志（在"第二控制块"里，见 2.4）。

> 附带推论（**推测 C**）：4 个字节全为 3，说明 4 个核都被标记成"已初始化"，
> 但 DTB 只放开 CPU3（§3.2）。可能的解释：①标志由 **RTOS/安全侧**在开机时统一置位，
> 与 Linux 是否跑该核无关；②`3` 不是"我起来了"，而是"该核已被登记/可唤醒"。
> 这一条**用一次读实验就能定**：让 `nwa` 在 CPU3 上跑一次 `CPU_Initialize`，
> 看是哪一字节从 2 变 3（需要相机可用，见 §11）。

### 2.3 独立旁证：`dram_snap_A/B` 里同一个头

`dram_snap_A/B.bin` 是"4 GB / 1 MB 步长、每点 8 字节"的抽样（`docs/56`）。第 0 个样本是
`0x4_00000000`，第 1 个样本就是 `0x4_00100000`：

```bash
xxd -l 0x10 artifacts/ram/dram_snap_A.bin
# 00000000: 0000 0000 0000 0000 c010 0000 0303 0303
```

即 `[0x4_00100000] = 0x03030303_000010C0`，**与本次 `icc_ctrl.bin` 前 8 字节逐字节一致**，
而这两个文件来自**不同的会话/不同的开机**。⇒ 头部不是瞬时数据，是持久结构。

### 2.4 `+0x2000..0x2100`：第二个控制块 + 两个 512 B 缓冲描述符【已验证结构】

```bash
xxd -s 0x2000 -l 0x60 artifacts/ram/icc_ctrl.bin
# 00002000: 0000 0003 3800 0000 0030 1000 0400 0000
# 00002010: 0002 0000 0800 0000 00ff ffff ffff ffff
# 00002020: 0040 1000 0400 0000 0002 0000 0800 0000
# 00002030: 00ff ffff ffff ffff
```

按 6×u32（0x18 B）分组，`0x2008` 起是**两个只差首字的同构描述符**：

| 组 | 字段 |
|---|---|
| `0x2000` | `0x03000000`（**字节 +0x2003 = 0x03**）、`0x00000038`(56) |
| 描述符 1 @`0x2008` | `0x00103000`、`4`、`0x200`(**512**)、`8`、`0xFFFFFF00`、`0xFFFFFFFF` |
| 描述符 2 @`0x2020` | `0x00104000`、`4`、`0x200`(**512**)、`8`、`0xFFFFFF00`、`0xFFFFFFFF` |

读法（**推测 B**）：`{地址, 4, 长度=512, 8, 掩码, 掩码}` = 两个 **512 字节 ping-pong 缓冲**，
位于 32 位空间 `0x00103000` / `0x00104000`（1 MB + 12/16 KB）。
长度 `0x200` 与头部 `+0x18` 的 512、与 2.5 的 512 B 帧**三处自洽**。

### 2.5 `+0x3000` / `+0x4000`：7 条 512 B 帧，魔数 `0x00012000`

```bash
python3 - <<'EOF'
import struct
d=open('artifacts/ram/icc_ctrl.bin','rb').read()
i=0
while (j:=d.find(b'\x00\x20\x01\x00',i))>=0:
    print(f"@0x{j:04x} u32[0]=0x{struct.unpack_from('<I',d,j)[0]:08X} "
          f"u32[1]={struct.unpack_from('<I',d,j+4)[0]} "
          f"u64[2]=0x{struct.unpack_from('<Q',d,j+8)[0]:X}")
    i=j+1
EOF
```

```
@0x3000 u32[0]=0x00012000 u32[1]=0 u64[2]=0x118244990
@0x3200 u32[0]=0x00012000 u32[1]=0 u64[2]=0xFFFFFFFFFFFFFFFF
@0x3400 u32[0]=0x00012000 u32[1]=0 u64[2]=0x0
@0x3600 u32[0]=0x00012000 u32[1]=0 u64[2]=0x40000002000
@0x4000 u32[0]=0x00012000 u32[1]=1 u64[2]=0x118244990
@0x4200 u32[0]=0x00012000 u32[1]=1 u64[2]=0x11D5E9E40
@0x4400 u32[0]=0x00012000 u32[1]=1 u64[2]=0x10F95CD30   (+ "LUMIX"/"SDSD128")
```

**步长恰为 `0x200`（512 B）**，首字 `0x00012000` 与 `dfs:0x41e6e8` 的收帧校验**完全一致**
（`analysis/binaries.md` §4.2：`recv(fd, buf, 0x200)`；`*(u32*)buf != 0x12000` → 打
`"Unknown type event received."`；`*(u32*)(buf+4)` 必须为 0；请求体在 `+0x30`，208 B）。

⇒ **`0x3000` 起的 4 条（`sub=0`）是 dfs 合法帧；`0x4000` 起的 3 条 `sub=1` 是 dfs 会拒收的变体**
（推测：RTOS→Linux 方向的应答/事件帧，或另一版本头）。

其余字段（**C**）：`+0x08` 是 `0x1_1824_4990`、`0x1_0F95_CD30` 这类 **>4 GB 的 36 位量**，
`+0x28` 常在 `0x7F9C_xxxxxx`（这是**典型的 aarch64 用户态 VA 形状**）。
前者既不在 `0x4_` DRAM 窗内、也不是典型用户态地址，含义未定；后者强烈提示
**这些帧里搬运了 Linux 侧的指针值**。若如此，RTOS 无法直接解引用它们（只是透传/回显）。

### 2.6 `"LUMIX"` / `"SDSD128"` 是什么【已验证位置 + 推测语义】

```bash
strings -a -t x artifacts/ram/icc_ctrl.bin
# 4238 LUMIX
# 429a SDSD128
# 4438 LUMIX
# 449a SDSD128
```

- 相对各自 512 B 记录（`0x4200`/`0x4400`）的偏移：**`+0x38` = `"LUMIX"`（8 B 定长字段）、
  `+0x9A` = `"SDSD128"`（8 B）**；两条记录各一份，**成对出现**。
- `"SDSD128"` 在 **rfs1/rfs2 的任何二进制里都不存在**（`grep -r` 全树无命中），
  而 `"LUMIX"` 在 `rfs2/bin/psm`、`picm` 里只作为 `-n "LUMIX %s %s"` 格式串出现（不是这个结构）。
  ⇒ **`"SDSD128"` 只能来自 SD 卡本体（CID/CSD/卷标）或运行时拼装**，不是编译期常量。
- `"LUMIX"` 是松下相机给 SD 卡写的**标准卷标**。

**结论（B）**：这两条 512 B 帧是**与 SD 卡/卷相关**的 ICC 帧
（`dfs` 正是拥有 `/dev/sdd0` 的那个服务——见 `analysis/binaries.md` §4.4）。
`LUMIX` = 卷标，`SDSD128` = 卡/型号标识；**它们是载荷字段，不是魔数**，所以"表头相同、内容不同"是正常的。

### 2.7 `+0x20..0x2000` 的 40 字节记录数组【结构已验证，语义未知】

```bash
python3 - <<'EOF'
d=open('artifacts/ram/icc_ctrl.bin','rb').read()
nb=[1 if b else 0 for b in d[:0x2000]]
best=sorted(((sum(1 for i in range(len(nb)-l) if nb[i] and nb[i+l]), l)
             for l in range(4,1025,4)), reverse=True)[:5]
print("top autocorr (coincidences, lag):", best)     # [(264,40),(254,80),(236,120),(227,160),(204,200)]
print("0x20 + 204*0x28 =", hex(0x20+204*0x28))      # 0x2000  <- 精确闭合
EOF
```

- **lag=40（0x28）是压倒性的主周期**，且 `0x20 + 204×0x28 == 0x2000` **精确闭合**
  ⇒ `0x20..0x2000` = **204 条 × 40 字节**记录（头部正好占 `0x00..0x1F`）。
- 该区 559 个非零字里 **396 个只含 1 个 bit（71 %）**，字节值以 `01/02/04/08/10/20/40/80` 为主
  （709 个非零字节里 555 个是 2 的幂）⇒ **这是位图/位标志数组，不是指针表**。
- 位位置分布偏向 bit 8–15 与 24–31，bit 16–23 明显偏少（bit 21/22/23 各 ≤18 次）。

**语义（C，未解）**：单比特 + 40 B 步长 + 204 条，最像"每项 320 bit 的状态/事件位图"。
但**注意**：把每个 u32 按**大端**读，会得到 `0x00010000`、`0x00080000`、`0x00400000`、`0x00800000` 这类
"256 K/512 K/4 M/8 M"的**尺寸值**——所以"这区是小端位图"与"这区是大端尺寸表"两种读法
在统计上**无法区分**（两种读法的 popcount 相同）。这一条我**没有**定论，给出可判别实验（§11 #5）。

### 2.8 与 `iefwcpuiccdrv.ko` 的 4×8 KiB 环模型对不上（重要负结果）

`analysis/binaries.md` §2.3 记录 `.ko` 硬编码 4 个窗口：`0x4_00100000/2000/4000/6000`，每窗 8 KiB，
环头 `len@+0x18`、`r@+0x1c`、`w@+0x1e`。本 dump 按该模型检验：

```python
import struct
d=open('artifacts/ram/icc_ctrl.bin','rb').read()
for w in (0,0x2000,0x4000,0x6000):
    ln,r,ww=struct.unpack_from('<IHH',d,w+0x18)
    print(f"窗口 0x{w:04x}: len={ln:#x} r={r} w={ww}   首字={struct.unpack_from('<I',d,w)[0]:#010x}")
```

```
窗口 0x0000: len=0x200        r=0      w=0       首字=0x000010c0   <- 恰好符合：512 容量、空队列
窗口 0x2000: len=0xffffff00   r=65535  w=65535   首字=0x03000000   <- 荒谬值（且落进 §2.4 的描述符里）
窗口 0x4000: len=0x1f         r=9      w=0       首字=0x00012000   <- 容量 31、r>w，不可能
窗口 0x6000: len=0x0          r=0      w=0       首字=0x0          <- 全空
```

⇒ **本快照不是"4 个同构 8 KiB 环"**：只有 CPU0 窗口的 `+0x18` 自洽；
`0x2000` 的 `+0x18` 干脆落在 §2.4 那个 512 B 缓冲描述符的掩码字段上（`0xFFFFFF00`），
`0x4000` 的 `len=0x1F`、`r=9 > w=0` 也自相矛盾。**4 个同构环的模型被证伪。**
两种解释（**均 C**）：
1. `.ko` 的布局来自**另一版固件/另一机型**（rfs1 是别的机型，见 `docs/50`）；
2. RTOS 在初始化后**改用了另一种布局**（例如把窗口整体当消息池，见 2.5 的 512 B 帧）。

**这条对后续很重要**：不要把 `.ko` 里的 `+0x18` 环头当成 ICC 窗的唯一真理解析器。

---

## 三、GIC 解码（`0x0D000000`，1 KiB = GICD 前 `0x400`）

### 3.1 头部三个寄存器

```bash
xxd -l 16 artifacts/periph/GIC-v3_0d000000.bin
# 00000000: 3600 0000 6d04 7900 3b14 0100 0000 0000
```

| 寄存器 | 值 | 解码 |
|---|---|---|
| `GICD_CTLR @0x000` | `0x00000036` | bits 1,2,4,5 = 1，bit0 = 0。`ARE_NS(bit4)=1` ⇒ **已进 GICv3 affinity-routing 模式**；`DS(bit5)=1`；bit0=0。⚠️ 见下方注 |
| `GICD_TYPER @0x004` | `0x0079046D` | `ITLinesNumber=0x0D` → **(13+1)×32 = 448** 条中断；`CPUNumber=(0x6D>>5)&7=3` → **4 个核**；`SecurityExtn(bit10)=1`；`LSPI(bit11)=0`；`IDbits[23:19]=0x0F` → **16 位 INTID**；`MBIS(bit16)=1` |
| `GICD_IIDR @0x008` | `0x0001143B` | Implementer(`[31:24]`)=`0x00`(ARM)；ProductID(`[11:0]`)=**`0x43B`**（ARM 的 GIC 产品号）；Variant/Revision(`[19:12]`/`[23:20]`) = `0x1`/`0x0` |

> **`CTLR=0x36` 的注（不建议过度解读）**：`DS=1` 时 `bit0/bit1` 应读作 `EnableGrp1`/`EnableGrp1A`、
> `bit2` 为 RES0；实测 `bit2=1` 与 `DS=1` 并存，说明厂商实现的位定义与主线条目不完全一致。
> 能确定的是：**ARE 已开（GICv3 模式）、亲和路由生效、Group0 相关使能位为 0**；其余按 B/C 处理。
> 判别方法：`GICD_CTLR` 的 `RWP(bit31)` 写后自清 + 回读 `DS` 位（需要写实验，§11 #3）。
>
> `0x43B` 是 ARM 给 GIC-400/GIC-500 共用的产品号，单看 IIDR 分不出型号；
> 但 DTB 写的是 `arm,gic-v3` 且 SPL 用 `ICC_SRE_EL3`/`ICC_IGRPEN*` 系统寄存器编程，
> ⇒ **是 GICv3（GIC-500 级）**，`0x43B` 只是沿用的产品号。**等级 B**。

**`CPUNumber=3 → 4` 与 `#redistributor-regions=1`、GICR 区 `0x80000` 自洽**：
GICv3 每个 redistributor 占 `0x20000`（RD 64 KiB + SGI 64 KiB），`0x80000 / 0x20000 = 4`。
SPL 的 GICR 初始化代码里也是 `add x0, x0, #0x10, lsl #12`（`+0x10000`）——**4 个核在 GIC 里都有位置（已验证）**。

### 3.2 但 DTB 只让 1 个核跑

```bash
python3 analysis/tools/fdt.py artifacts/ram/pvc04v.dtb cpu@
```

```
/cpus/cpu@0  reg=0x0  status='disabeld'   <- 注意是拼写错误 "disabeld"（不是 disabled）
/cpus/cpu@1  reg=0x1  status='disabeld'
/cpus/cpu@2  reg=0x2  status='disabled'
/cpus/cpu@3  reg=0x3  status='okay'
```

⇒ **Linux 只启 CPU3**（`nr_cpu=1` 的直接原因）。`cpu@0/1` 的 `disabeld` 是**厂商 DTB 里的真实拼写错误**，
Linux arm64 枚举 CPU 时用 `of_device_is_available()`，它只把 `"okay"`/缺省当可用，
`"disabeld"` 既不是 `"okay"` 也不是 `"disabled"`，一律按**不可用**处理——所以这个 typo **不影响结果**，

但说明这份 DTB 是手改过的（也解释了 §3.3 的 black-list 与源码 dtsi 不一致）。

### 3.3 中断分组：52 个 INTID 在 Group 0，其中 44 个无人认领

```bash
python3 - <<'EOF'
import struct
d=open('artifacts/periph/GIC-v3_0d000000.bin','rb').read()
u=lambda o: struct.unpack_from('<I',d,o)[0]
def bits(v): return [i for i in range(32) if v>>i&1]
g0=[]
for w in range(14):
    v=u(0x80+w*4)
    if v: g0 += [w*32+i for i in bits(v)]
print("Group0 INTIDs:", len(g0), g0)
en=[];pd=[]
for w in range(14):
    en += [w*32+i for i in bits(u(0x100+w*4))]
    pd += [w*32+i for i in bits(u(0x180+w*4))]
print("ISENABLER:", len(en), "ISPENDR:", len(pd), "identical:", en==pd)
print("ISACTIVER nonzero:", any(u(0x300+i*4) for i in range(14)))
EOF
```

```
Group0 INTIDs: 52
  [38,39,40,41, 51..58, 67..74, 77..84, 211,212, 217..221, 224,226,229, 242,
   257,258, 273, 338,344,347, 353, 417..422]
ISENABLER: 235   ISPENDR: 235   identical: True
ISACTIVER nonzero: False
```

三个可复核的事实：

1. **`IGROUPR` 只有 8 个非零字**（`+0x84/0x88/0x98/0x9c/0xa0/0xa8/0xac/0xb4`），
   `IGROUPR0`（INTID 0–31，即 SGI/PPI）**全 0 ⇒ 全部 Group 1**。
2. **`ISENABLER` 与 `ISPENDR` 逐字相等**（14/14 字），`ISACTIVER` 全 0。
   ⇒ 235 条已使能中断**同时全部 pending、且从未被取走**。
3. Group 0 的 52 条里，**44 条不出现在任何 DTB 节点的 `interrupts` 里**；
   出现在 DTB 的 8 条中，**6 条是 IPCU 邮箱**（`snrtos1@3..6`=38–41、`snrtos2@0/1`=51/52），
   另 2 条是 `updown@e004000`(242) 和 `hdmac@e110000`(273)——而这两个节点在 DTB 里都是 **disabled**。

⇒ **Group 0（安全组）基本就是"另一个世界"的专属中断**：IPCU 邮箱 + 一堆未公开源。
**等级 A（数据）/ B（含义）**。

### 3.4 `ISENABLER == ISPENDR` 的两种解释（必须真机区分）

- **(a) 真有 235 条 level 中断同时挂着**：所有外设被复位/停钟后 IRQ 线浮高，GIC 使能了它们却没人取
  （与"相机需要复位"完全吻合）。**B**
- **(b) `0x180` 读回是 `0x100` 的镜像**（地址译码忽略某位）：UART 那节（§7）刚证明这颗 SoC **确实存在
  这种页内镜像**，所以不能排除。**C**
- **判别方法（4 次访存，比清 pending 更硬）**：向 `GICD_ISPENDR`（`+0x200`）写一个**只在 pending 语义下有意义**的
  单 bit（选一个当前 `ISENABLER` 里为 0 的 INTID，例如 300），再回读 `+0x100` 与 `+0x180`：
  - 若 `+0x180` 出现该 bit、`+0x100` **不变** ⇒ 不是镜像，之前 `ISENABLER==ISPENDR` 是真实的"全挂起"；
  - 若 `+0x100` 也出现该 bit ⇒ `0x180` 就是 `0x100` 的镜像，(b) 成立。
  （对 level 中断清 pending 会立刻被重新置位，所以"清 pending"不能区分，**别用那个方法**。）

### 3.5 SPL 里的 GIC 初始化代码（补一个"谁配的 GIC"）

`llvm-objdump` 看到 `0x800e960`（**只有启动模式 == 4 才走**）：

```asm
800e960: adrp x0, 0x15ff4000 ; ldr w0,[x0] ; and w0,w0,#0xf ; cmp w0,#4 ; b.ne ret
800e97c: mov w1,#0xd000000 ; str w1,[x19,#0xca0]      ; 记下 GICD 基址
800e988: mov w1,#0xd080000 ; str w1,[x19,#0xca4]      ; 记下 GICR 基址
800e994: bl 0x800e818        ; GICD 初始化
800e998: bl 0x800e86c        ; GICR 初始化
800e99c: bl 0x800e910        ; CPU interface (ICC_*)
800e9a0: msr DAIFClr, #0x1   ; 开 IRQ
```

- **GICD 初始化**（`0x800e818`）：`CTLR |= 0x11`（bit0 EnableGrp0 + bit4 ARE_NS），然后
  **轮询 `CTLR` bit31（RWP）直到清零**（`tbnz w0,#0x1f` 自旋）。
- **GICR 初始化**（`0x800e86c`，只操作**当前核**那一个 RD）：
  `GICR_WAKER(+0x14)=0`（唤醒）→ `SGI_base=+0x10000` →
  `+0x80 IGROUPR0=0`、`+0xD00`=0、`+0x180 ICENABLER0=0xFFFFFFFF`（**关掉所有 SGI/PPI**）、
  `+0x280 ICPENDR0=0xFFFFFFFF`、`+0x400..0x41C IPRIORITYR=0`、`+0xC00 ICFGR0=0`、
  `+0xC04 ICFGR1=0x55555555`（**32 条 SGI/PPI 全设成边沿触发**）。

⇒ 两个"已验证"的旁证：**①GICD/GICR 基址确为 `0x0D000000`/`0x0D080000`；②SPL 只唤醒 1 个 redistributor
（`+0x10000` 硬编码），其余 3 个由后续阶段（PSCI/Linux）唤醒。**
而 `GICD_CTLR` 现在是 `0x36`（不是 SPL 写的 `|=0x11` 的结果）⇒ **后来被 Linux/安全侧重写过**。

---

## 四、时钟控制器 `0x0D152000`（CCU）：逐位解码

### 4.1 先把"寄存器语义"钉死（关键）

`clk-milbeaut.c`：

```c
#define M20V_CLKSTOP1   0xa0
#define M20V_CLKSTOP(n) ((n - 1) * 4 + M20V_CLKSTOP1)
...
gate->flags = clk_gate_flags | CLK_GATE_SET_TO_DISABLE;   // ← 行 912
static void mlb_clk_gate_endisable(struct clk_hw *hw, int enable) {
    int set = gate->flags & CLK_GATE_SET_TO_DISABLE ? 1 : 0;
    set ^= enable;                       // enable=1 -> set=0 -> 清 bit
    ... reg |= BIT(bit_idx + 1);         // 相邻位是"写入生效"选通（自清零）
}
```

⇒ **`CLKSTOPn` 里 bit = 1 表示"时钟已停"，bit = 0 表示"时钟在跑"**；
每个门控位的 `bit+1` 是写选通（读回应为 0，本 dump 全部为 0 ✓）。

### 4.2 可复现解码

```bash
python3 analysis/tools/ccu.py     # 自动从 clk-milbeaut.c 解析 57 个门控并逐位解码
```

| 寄存器 | 值 | 结果 |
|---|---|---|
| `CLKSTOP(1) @0xA0` | `0x11150000` | **停：** `aclk_pcie1`(28)、`aclk_pcie0`(24)、`pcieauxclk`(20)、`hclk_sdio`(18)、`sdioclk`(16)。**跑：** `aclk_uhs21`(14)、`hclk_uhs11`(12)、`sd4clk1`(10)、`sdbclk1`(8)、`aclk_uhs20`(6)、`hclk_uhs10`(4)、`sd4clk0`(2)、`sdbclk0`(0) |
| `CLKSTOP(2) @0xA4` | `0x55551000` | **停：** `aclk_emmc`(30)、`emmcclk`(28)、`aclk_nf`(26)、`nfclk`(24)、`aclk_nsec`(22)、`pclk_nsec`(20)、`netsecclk`(18)、`netrclk`(16)、`tmr64clk`(12)。**跑：** `hclk_peri_dma`(10)、`hclk_peri_bm`(8)、`hclk_peri_main`(6)、`hclk_peri`(4)、`pclk_peri_gt`(2)、`pclk_peri`(0) |
| `CLKSTOP(4) @0xAC` | `0x05001000` | **停：** `peri2i3cclk1`(26)、`i3cclk0`(24)、`netauclk`(12)。**跑：** `aclk_usb`(14)❗、`hclk_peri_spi2/1/0`(10/6/2)、`spiclk2/1/0`(8/4/0) |
| `CLKSTOP(7) @0xB8` | `0x15010540` | `pm100mclk`(14) **跑** |
| `CLKSTOP(8) @0xBC` | `0x55550100` | `aclk_gpu2d`(6)、`hclk_gpu2d`(4)、`gpu2dclk`(0) **全跑** |
| `CLKSTOP(11) @0xC8` | `0x00000005` | **停：** `dspclk1`(2)、`dspclk0`(0)❗。**跑：** `aclk_cnn`(26)❗、`cnnclk`(24)❗、`tl4timclk`(18)、`tl4clk`(16)、`hclk_dsp`(6)、`dsptimclk`(4) |
| `CLKSTOP(13) @0xD0` | `0x05550555` | `pclkts`(30)、`pclksys`(28)、`aclkap`(14)、`atclk`(12) **全跑** |
| `CLKSTOP(14) @0xD4` | `0x00005555` | `aclk_imem`(30)、`aclk_xdmac`(28) **全跑** |

### 4.3 任务点名的 7 个模块

```python
# 一行校验（结论的来源就是上表）
d=open('artifacts/periph/clock_ctrl_0d152000.bin','rb').read()
import struct; w=lambda o: struct.unpack_from('<I',d,o)[0]
for name,off,bit in [("SD  sdioclk",0xa0,16),("SD  hclk_sdio",0xa0,18),
                     ("NAND aclk_nf",0xa4,26),("NAND nfclk",0xa4,24),
                     ("eMMC aclk_emmc",0xa4,30),("eMMC emmcclk",0xa4,28),
                     ("DSP dspclk0",0xc8,0),("DSP dspclk1",0xc8,2),
                     ("CNN aclk_cnn",0xc8,26),("CNN cnnclk",0xc8,24),
                     ("USB3 aclk_usb",0xac,14),("PCIe aclk_pcie0",0xa0,24),
                     ("PCIe aclk_pcie1",0xa0,28),("PCIe pcieauxclk",0xa0,20)]:
    print(f"{name:18s} bit{bit:2d} = {(w(off)>>bit)&1}  -> {'STOP' if (w(off)>>bit)&1 else 'RUN'}")
```

| 模块 | 时钟状态 | 交叉印证 |
|---|---|---|
| **SD 卡控制器** | **关**（`sdioclk`=1、`hclk_sdio`=1） | `sdhci_19830000.bin` 1024 B **全零**（SHA-256 = 空文件）⇒ 控制器没被使能。**SD 卡归 RTOS**（`/dev/sdd0` 在 dfs 里） |
| **NAND** | **关**（`aclk_nf`=1、`nfclk`=1） | DTB `nand-controller` **disabled** |
| **eMMC** | **关**（`aclk_emmc`=1、`emmcclk`=1） | DTB `emmc@19810000` **disabled** |
| **DSP** | **核时钟关**（`dspclk0/1`=1），总线时钟 `hclk_dsp`/`dsptimclk` **开** | §6：`DSPCTRL0.SDD0=SDD1=1`（shutdown）、`PSUMON0.LPACK=1`（低功耗已应答） |
| **CNN** | **开**（`aclk_cnn`=0、`cnnclk`=0） | §6：`CNN_CTRL1.CSYSACK=1, CACTIVE=1` |
| **USB3** | **开**（`aclk_usb`=0） | §8.2：xHCI 寄存器可读、`HCSPARAMS1.MaxPorts=2` |
| **PCIe** | **关**（三路全 1） | DTB `pcie@1b000000/1b400000` 两个节点都 **disabled** |

> **为什么 SPI/GPU2D/TL4 也在跑？** 这些门的驱动标志是 `CLK_IGNORE_UNUSED`——内核**永远不会去关它们**。
> CCU 复位默认值是 0（在跑），所以"跑着"= **没人显式关过**，不代表有人在用。
> 真正被**显式关断**的只有：PCIe / SD / eMMC / NAND / netsec+ethernet / tmr64 / i3c / netau / DSP 核。
> 这份"谁被显式关掉"的清单，比"谁在跑"更有信息量。**等级 A（位值）/ B（谁关的）**。

---

## 五、`misc_top 0x0D150000`：**它不是复位控制器**（重要纠正）

### 5.1 DTB 说得很清楚

```bash
python3 analysis/tools/fdt.py artifacts/ram/pvc04v.dtb misc_top
python3 analysis/tools/fdt.py artifacts/ram/pvc04v.dtb reset
```

```
/soc/misc_top@d150000
    compatible = 'socionext,misctop-m20v'
    reg        = ['0x0','0xd150000','0x0','0x800']
    status     = 'disabled'                     ← Linux 根本不碰它

/soc/reset
    compatible = 'socionext,milbeaut-m20v-reset'
    reg        = ['0x0','0x1ba00200','0x0','0xe00', '0x0','0x1bb00e00','0x0','0x80']
    reg-names  = 'exstop\0pcie_apb\0'
```

**复位控制器在 `0x1BA00200`（exstop，0xE00）和 `0x1BB00E00`（pcie_apb，0x80），不在 `0x0D150000`。**
`0x0D150000` 是 `misctop`（厂商驱动只做 RAM 掉电/保持控制）。

### 5.2 这个块里到底有什么（1024 B 全扫）

```bash
python3 - <<'EOF'
import struct
d=open('artifacts/periph/misc_top_0d150000.bin','rb').read()
for o in range(0,len(d),4):
    v=struct.unpack_from('<I',d,o)[0]
    if v: print(f"  +0x{o:03x} = 0x{v:08X}")
EOF
```

```
+0x124 = 0x00003F00      +0x138 = 0x00001000      +0x18c = 0x00000001
+0x1a0 = 0x0D0D0303      +0x1a4 = 0x00000D0D      +0x1a8 = 0x80018FFF
+0x1ac = 0x00008100      +0x214..0x264, 0x280 = 0x5555/0xAAAA 交错图案（25 个非零寄存器）
```

- **`+0x1AC` 有官方定义**：`reset-milbeaut.c` 顶上有
  ```c
  #define RESSIGT0_BASE 0x0d1501ac
  #define  EMMEINTS     BIT(15)
  ```
  本 dump `+0x1AC = 0x00008100` ⇒ **`EMMEINTS`(bit15) = 1**，另有 bit8 = 1（未定义）。
  所以这个块确实是"CHIPTOP 信号寄存器"（eMMC 相关中断/信号），**但不含复位状态**。
- **`+0x1A0..0x1AF` 是 4 bit/字段的**（`0x0D0D0303` / `0x0D0D`），很像**焊盘/驱动能力或测试寄存器**。
- **`+0x214..0x264`（及 `+0x280`）的 `0x5555`/`0xAAAA` 交错**是典型的**边界扫描/测试模式或焊盘配置默认值**——
  **别把它当业务状态**（这是本报告最容易被误读的一处）。
- 驱动真正操作的 `RAMSLP3 = 0x70C`、`RAMSD3 = 0x71C` **不在本 1 KiB dump 里**（1 KiB 只到 0x3FF）。
  这两个寄存器带 `func_flag` 位：`NETSEC 0x100 / NF 0x800 / USB 0x1000 / PCIE1 0x2000 / PCIE0 0x4000`，
  **bit16 起是写选通**（`WE_BIT_SHIFT 16`）——即"哪些模块的 RAM 被掉电/保持"。
  **这是 §11 要补的 dump 之一。**

### 5.3 那么"哪些模块在复位态"怎么答

现有 dump **答不了**（复位控制器没 dump）。但可以从侧面给出**已经确定的**几条：

| 模块 | 判断 | 依据 | 等级 |
|---|---|---|---|
| SDHCI | 未使能（不是"在复位"，是**时钟关 + 寄存器全零**） | §4.3 + `sdhci` 全零 | A |
| eMMC/NAND/PCIe | 时钟关 + DTB disabled + 复位线存在（reset ID 11/10/0–6） | §4.3、DTB `resets` | A（时钟）/ B（复位态） |
| USB3 | **不在复位**（xHCI 寄存器可读、`HCHalted=1` 只是没启动） | §8.2 | B |
| DSP0/1 | **shutdown**（`SDD=1` + 时钟关 + LPACK） | §6 | B |
| CNN | **不在复位**（`CACTIVE=1`，时钟开） | §6 | B |

复位线编号（`milbeaut,m20v-reset.h`，共 12 条）：
`0 PCIE_PWR / 1 PCIS_SOFT0 / 2 PCIE_SOFT1 / 3 PCIE_BIFU0 / 4 PCIE_BIFU1 / 5 PCIE_CNT0 / 6 PCIE_CNT1 /
7 NETSEC / 8 USB / 9 USB_HIF / 10 NAND / 11 EMMC`。
DTB 里的用法：`usb31 → resets=<8,9>`、`nand → <10>`、`emmc → <11>`、`ethernet → <7>`、两个 pcie → `<0..6>`。
**SDHCI 没有复位线**（它不在复位控制器里）。

---

## 六、`DSP_CNN_peri 0x1D000000`：29 字节非零，但能逐位解读

### 6.1 厂商头文件给了完整 0xCC 布局

`external/.../drivers/snidsp/sni_dsp_reg_m20v.h` 里的 `struct io_sni_dsp` 就是这块窗
（DTB `xm6_peri`/`cnn_peri` 的 `reg=<0x1d000000 0xcc>` 正好等于它的长度）。

```bash
python3 - <<'EOF'
import struct
d=open('artifacts/periph/DSP_CNN_peri_1d000000.bin','rb').read()
names={0x00:'DSPCTRL0',0x0C:'DSPCTRLSR0',0x50:'PSUCTRL0',0x54:'PSUMON0',0x58:'PSUMON1',
       0x84:'EDP0AXIRCTL',0x88:'EDP0AXIWCTL',0x8C:'EDP1AXIRCTL',0x90:'EDP1AXIWCTL',
       0x94:'EPP0AXIRCTL',0x98:'EPP0AXIWCTL',0x9C:'EPP1AXIRCTL',0xA0:'EPP1AXIWCTL',
       0xA4:'CNNAXIRCTL',0xA8:'CNNAXIWCTL',0xC0:'CNN_CTRL0',0xC4:'CNN_CTRL1',
       0xC8:'DSP_GPOUT_CTRL'}
for o in range(0,0xCC,4):
    v=struct.unpack_from('<I',d,o)[0]
    if v: print(f"  1D00_{o:04X}  {names.get(o,'?'):14s} = 0x{v:08X}")
EOF
```

```
  1D00_0000  DSPCTRL0     = 0x00003000
  1D00_000C  DSPCTRLSR0   = 0x00010101
  1D00_0050  PSUCTRL0     = 0x00010001
  1D00_0054  PSUMON0      = 0x00030003
  1D00_0084  EDP0AXIRCTL  = 0x00000202     ← 往下 10 个 AXI 口控制
  1D00_0088  EDP0AXIWCTL  = 0x00000202
  1D00_008C  EDP1AXIRCTL  = 0x00000202
  1D00_0090  EDP1AXIWCTL  = 0x00000202
  1D00_0094  EPP0AXIRCTL  = 0x00000202
  1D00_0098  EPP0AXIWCTL  = 0x00000202
  1D00_009C  EPP1AXIRCTL  = 0x00000202
  1D00_00A0  EPP1AXIWCTL  = 0x00000202
  1D00_00A4  CNNAXIRCTL   = 0x00000202
  1D00_00A8  CNNAXIWCTL   = 0x00000202
  1D00_00C4  CNN_CTRL1    = 0x00000011
```

### 6.2 逐位含义（位域全来自厂商头文件）

| 寄存器 | 值 | 位域解码 | 含义（推测 B） |
|---|---|---|---|
| `DSPCTRL0` | `0x3000` | `SDD0`(bit12)=1、`SDD1`(bit13)=1；其余 `ACSLPD0/1`(0,1)、`CTRLPSVMD0/1`(4,5)、`SLPD0/1`(8,9) 全 0 | **两个 DSP 核都在 SHUTDOWN**，且不在 sleep/preserve 模式 |
| `DSPCTRLSR0` | `0x00010101` | `SRD0`(bit0)=1、`SRD1`(bit8)=1、`SRCNN`(bit16)=1 | 三个"状态就绪"位都=1；与 shutdown 一致（若 1=停机确认） |
| `PSUCTRL0` | `0x00010001` | `LPREQ0`(bit0)=1、`LPREQ1`(bit16)=1；`RECOV0/1`=0 | **两个 DSP 都被请求进低功耗** |
| `PSUMON0` | `0x00030003` | `LPACK0`(bit0)=1、`LPACT0`(bit1)=1、`DSPIDLE0`(bit2)=0、`CORIDLE0`(bit3)=0；高位同 `LPACK1/LPACT1` | **请求已应答（LPACK=1）** ⇒ 硬件确实进了低功耗 |
| `EDP0..EPP1 + CNN` 的 10 个 AXI CTL | 全 `0x0202` | `[1:0]=0b10`、`[9:8]=0b10` | **10 个 AXI 主口配置完全一致**，是复位默认值（没人改过） |
| `CNN_CTRL1` | `0x11` | `CSYSACK`(bit0)=1、`CACTIVE`(bit4)=1、`DEBUG_OUT`(15:8)=0 | **CNN 时钟握手已应答且处于 ACTIVE**（与 §4 的 `cnnclk`/`aclk_cnn` 在跑一致） |
| `CNN_CTRL0` | `0` | `CSYSREQ`(bit0)=0 | 没有"请求停时钟" ⇒ CNN 保持上电 |

**一句话**：**视觉加速器里"CNN 醒着、两个 DSP 核睡着了"**。
配合 CCU（`dspclk0/1` 关、`cnnclk` 开）与 DTB（`dsp_32bus` 全 `disabled`），
可以下一个 **B 级**结论：**Linux 没有驱动这块，是另一个世界（RTOS/ISP 固件）在管；它把 DSP 关了，把 CNN 留在时钟上**。

> 注意：`cnn_peri` 的第二个 `reg = <0x1d04042c 0x04>`（4 字节）**不在本次 1 KiB dump 里**
> （`0x1D04042C` 距基址 `0x4042C`）。要判 CNN 的整体状态，这个 4 字节值得单独读（§11 #6）。

---

## 七、UART0 为什么有 954/1024 非零字节

### 7.1 现象

```bash
python3 - <<'EOF'
d=open('artifacts/periph/UART0_0e700000.bin','rb').read()
print("0xFF bytes:", sum(1 for b in d if b==0xff))
for blk in range(0,0x80,0x10):
    print(f"  0x{blk:02x}: {d[blk:blk+16].hex(' ')}")
print("  0x80..0x3ff: all 0xFF ?", all(b==0xff for b in d[0x80:]))
EOF
```

```
0xFF bytes: 928
  0x00: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x10: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x20: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x30: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x40: 01 13 00 03 00 00 7f 25 ff ff ff ff 03 0c 00 00   ← 有真值
  0x50: 01 13 10 03 00 00 31 00 ff ff ff ff 03 0c 00 00   ← 有真值
  0x60: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x70: 00 00 00 03 00 00 00 00 ff ff ff ff 00 04 00 00
  0x80..0x3ff: all 0xFF ? True
```

### 7.2 原因（已验证）

1. **DTB：每个 `usio_uart` 只有 `0x10` 字节**
   （`/soc/usio_uart@e700000` … `@e700070`，8 个，`reg = <0xe7000n0 0x10>`）。
   所以 `0x00–0x7F` 正好是 **8 个 UART 的 16 字节寄存器组**，`0x80` 以后**没有任何设备**。
2. `0x80–0x3FF` = **896 字节的 `0xFF`** = 未译码地址的"开总线"读回（不是 FIFO）。
3. 剩余的 `0xFF` 来自**每个 16 B 块内部的 `+0x08` 字段本身读回 `0xFFFFFFFF`**——这是
   **真实寄存器值**（8 块 × 4 B = 32 B），不是未初始化。
   `896 + 32 = 928`，与统计值精确吻合。
4. 因此 `954` 个"非零"里，绝大部分是这两类 `0xFF`，**没有异常**。

> **结论：不是 FIFO 未初始化，也不是读错映射；是"1 KiB 窗口 > 0x80 B 的寄存器组"这一常见现象。**
> **副作用警告**：以后 dump 这类块要么只读 DTB 声明的长度（`0x10`），要么把 `0x80+` 的 `0xFF` 当"未映射"处理，
> 否则会误判"外设活着"。

### 7.3 顺带得到的事实：哪两个 UART 口是活的

`0x40`/`0x50` 两个块里有**疑似分频/格式**的真实配置
（`+0x1` = `0x13`，`+0x4..+0x7` = `0x00007F25` / `0x00003100`，`+0x0C` = `0x00000C03`），
而 `0x00/0x10/0x20/0x30/0x60/0x70` 都是同一个"空闲默认"`0x03000000 …`。

⇒ **端口 4（`0x0E700040`）和端口 5（`0x0E700050`）被配置过，其余 6 个没有。**（**A**）
这与 DTB 的 `status` 不一致（DTB 只把 `@e700010` 标 `okay`）——说明**实际运行的固件/内核与这份 DTB 不同源**，
或者端口在 bootloader 阶段被改过。**这条值得用 `dmesg | grep tty` 落实**（但相机要能用）。

---

## 八、其余四个块（简短，但都有确定结论）

### 8.1 `sdhci_19830000.bin`：全零 = 未使能（A）

1024 B 全 0，SHA-256 等于空文件。SDHCI 的 `SDHCI_PRESENT_STATE`/`CAPABILITIES` 不可能是 0
（capabilities 是只读常量），所以**不是"控制器空闲"，而是"时钟/电源没给"**。
与 §4 的 `sdioclk`/`hclk_sdio` 停、DTB `mmc0` 的 IRQ `186` 在 GIC 白名单里（但 `ISENABLER` 里 186 是使能的……见 §3.4）
三者互相印证：**Linux 侧 SDHCI 没被 probe/使能，SD 卡由 RTOS 侧驱动。**

### 8.2 `usb3_19880000.bin`：xHCI 1.10，已上电但 Halted（A）

```bash
xxd -l 0x30 artifacts/periph/usb3_19880000.bin
# 00000000: 2000 1001 4001 0002 f100 0014 0a00 5204
# 00000010: edff 2002 8004 0000 4004 0000 3f00 0000
# 00000020: 0000 0000 0100 0000 0100 0000
```

这是 **xHCI 能力寄存器组**（不是 dwc3 的 ID）：

| 偏移 | xHCI 寄存器 | 值 | 解码 |
|---|---|---|---|
| `+0x00` | `CAPLENGTH`(u8) / `HCIVERSION`(u16@+2) | `0x20` / `0x0110` | **xHCI 1.10**，操作寄存器从 `+0x20` 开始 |
| `+0x04` | `HCSPARAMS1` | `0x02000140` | `MaxPorts=2`（USB3+USB2）、`MaxIntrs=1`、`MaxSlots=0x40`(64) |
| `+0x08` | `HCSPARAMS2` | `0x140000F1` | `IST=1`、`ERST_Max=15`、scratchpad 见后 |
| `+0x0C` | `HCSPARAMS3` | `0x0452000A` | U1 退出延迟 `0x0A`，U2 `0x0452` |
| `+0x10` | `HCCPARAMS1` | `0x0220FFED` | AC64=1、CSZ=1、PPC=1 … |
| `+0x14` | `DBOFF` | `0x480` | doorbell 偏移 |
| `+0x18` | `RTSOFF` | `0x440` | runtime 偏移 |
| `+0x1C` | `HCCPARAMS2` | `0x3F` | — |
| `+0x20` | `USBCMD` | `0x00000000` | **Run/Stop=0 ⇒ 控制器停止** |
| `+0x24` | `USBSTS` | `0x00000001` | **`HCHalted`=1** |
| `+0x28` | `PAGESIZE` | `0x00000001` | 4 KiB |

⇒ **USB3 控制器已上电（CCU 里 `aclk_usb` 在跑），但从未被启动**（xHCI 没 run）。
"前 4 字节 `0x01100020` 是活标志"这个说法要修正：**`0x20`/`0x0110` 是两个相邻的只读能力字段**，
真正说明"活"的是寄存器可读 + `USBSTS.HCHalted=1`。

### 8.3 `I2C0_0e005000.bin`：停在一次 master-read 中间（B）

用 `i2c-milbeaut.c` 的寄存器表解码：

```python
d=open('artifacts/periph/I2C0_0e005000.bin','rb').read()
import struct; u=lambda o: struct.unpack_from('<I',d,o)[0]
print("CR  =0x%08X  DEV_B=%d RW=%d MS=%d NEA=%d ACKEN=%d"%(
      u(0), (u(0)>>8)&0x3f, u(0)&1, (u(0)>>1)&1, (u(0)>>2)&1, (u(0)>>3)&1))
print("SR  =0x%08X AR=0x%08X DR=0x%08X"%(u(4),u(8),u(0xC)))
print("ISR =0x%08X (RXUNF=%d) SMPR=0x%X IMR=0x%08X"%(
      u(0x10), (u(0x10)>>7)&1, u(0x18), u(0x20)))
```

```
CR  = 0x00000A07  DEV_B=10 (0x0A)  RW=1  MS=1(master)  NEA=1  ACKEN=0
SR  = 0x00000000  AR=0x00000053  DR=0x00000000
ISR = 0x00000080  RXUNF=1          SMPR=0x0A  IMR=0x000002FF
```

⇒ 控制器停在**"master、读、从地址 0x0A、期望收数据"**的状态，且 `ISR.RXUNF`（接收下溢）挂起；
`IMR = 0x2FF` = 把 ISR 已定义的 bit0–9（`COMP/DATA/NACK/TO/SLVRDY/RXOVF/TXOVF/RXUNF` + bit8/`ARBLOST`）**全部屏蔽**
⇒ 中断是关的，只能轮询。**推断（B）：I2C 侧有一次没收尾的传输，
是"相机卡住/需要复位"的一条可疑线索**，但**没有证据说是它导致启动失败**（别过度解读）。

### 8.4 `snrtos0/1/2_0c85?000.bin`：IPCU 邮箱全零（A）

三个 1 KiB 全零 ⇒ **邮箱控制/状态寄存器没有任何待处理消息**，也没有被初始化过的痕迹。
DTB 里三个 `snrtosN@0` 都是 `status="disabled"`、`direction="send"`、`src-int-ch=8`
（`snrtos1@3..6` / `snrtos2@0..7` 的 IRQ 38–41/45–52 都在 **Group 0**，见 §3.3）。
⇒ **Linux 侧没开 IPCU 节点；邮箱是安全侧/RTOS 自己在用。**

---

## 九、SPL：`spl_08000000_128k.bin` 前 64 KiB

### 9.1 反汇编方法（`llvm-objdump -b binary` 不可用，必须包 ELF）

```bash
OJ=/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump
dd if=artifacts/ram/spl_08000000_128k.bin of=work/periph/spl.bin bs=1024 count=64
python3 analysis/tools/raw2elf.py work/periph/spl.bin work/periph/spl.elf 0x08000000
$OJ -d --print-imm-hex work/periph/spl.elf > work/periph/spl.dis   # 16390 行
```

### 9.2 启动流程（**A**，逐条可复核）

```asm
08000000: mov x0..x30, xzr                    ; 清 31 个通用寄存器
0800007c: msr SP_EL0/1/2, xzr ; msr ELR_EL1/2/3, xzr
08000094: mrs x0, S3_1_C15_C2_1 ; orr #0x40 ; msr   ; A53 errata 类 workaround
080000a0: SCTLR_EL3 &= ~(M|C|I|0x1000) ; tlbi alle3 ; ic iallu ; dsb/isb
080000c8: SCTLR_EL3 |= 0x1000 (I) ; isb
080000d8: bl 0x8001050                        ; 按 CLIDR/CCSIDR 做 dc cisw 整 cache 无效
080000e4: CPTR_EL3/EL2 = 0 ; CPACR_EL1 = 0x300000
080000f4: VBAR_EL3 = 0x08000800               ; 向量表在 0x8000800
080000fc: b 0x8000f88                         ; 主流程
```

主流程 `0x8000f88`：

```asm
; 1) 关 MMU 后做静态重定位：.data 从 0x00015380 拷到 0x08400000（768 B）
08000fa0: ldr w0,=0x00015380 ; ldr w1,=0x08400000 ; ldr w2,=0x00000300
08000fb4: ldp x4,x5,[x0],#16 ; stp x4,x5,[x1],#16 ; subs/b.ne
; 2) 清 .bss: 0x08400400 .. 0x08408478 写 0
08000fc8: ldr w1,=0x08400400 ; ldr w2,=0x08408478
; 3) SP_EL1 = 0x08410000
08000ff4: msr SPSel,#1 ; ldr w0,=0x08410000 ; mov sp,x0
; 4) 四个初始化 + 安全定时器
08001004: bl 0x800eba4 ; bl 0x800ebd4 ; bl 0x800e960 ; bl 0x800eac8
08001014: ldr x0,=0x00005dc0 ; ldr x1,=1 ; bl 0x800eaf4   ; CNTPS_TVAL_EL1=24000, CNTPS_CTL.EN=1
; 5) 跳到引导介质分派器
08001020: adr x0, 0x800e384 ; br x0
```

`0x800e960` 是 **GICv3 初始化**（详见 §3.5），且**只在启动模式 == 4 时执行**：

```asm
08000e960: adrp x0,0x15ff4000 ; ldr w0,[x0] ; and w0,w0,#0xf ; cmp w0,#4 ; b.ne ret
```

### 9.3 `0x800e384`：读启动模式 → 查表分派（**A**）

```asm
08000e38c: adrp x0,0x15ff4000 ; ldr w0,[x0] ; and w0,w0,#0xf   ; 启动模式 = 引脚/strap 低 4 位
08000e398: adrp x1,0x10407000 ; str w0,[x1,#0xc68]            ; 存到 0x10407C68
08000e3a0: cmp w0,#4  -> b.eq 0x800e518
08000e3a8: b.ls     -> 0x800e3f0
08000e3ac: cmp w0,#0xc -> b.eq 0x800e548
08000e3c4: ...  // 否则：最多 4 次尝试
08000e40c: adrp x20,0x20000000 ; add x20,x20,#0        ; ← 引导镜像基址
08000e414: mov w2,#0x40 ; mov w1,#0 ; mov w0,w20 ; bl 0x800ecfc   ; memset(0x20000000, 0, 64)
08000e424: ldr w1,[x19] ; lsl w1,w1,#2
08000e42c: adrp x0,0x10400000 ; add x0,x0,#0x228
08000e434: ldr w1,[x0,w1,sxtw]       ; ← 函数指针表 @0x10400228 + mode*4
08000e438: mov w0,w20 ; blr x1       ; 调"该介质的初始化"
08000e448: adrp x0,0x20000000        ; ← 读下一级镜像头
08000e450: ldr w2,[x0,#0xc] ; ldr w1,[x0,#0x4] ; ldr w0,[x0,#0x10]
08000e458: adrp x1,0x10400000 ; add x1,x1,#0x268 ; ldr w3,[x1,w2,sxtw] ; blr x3
08000e47c: adrp x0,0x10400000 ; add x0,x0,#0x1e8 ; ldr w0,[x0,mode*4] ; blr x0
08000e494: adrp x0,0x20000000 ; ldr w0,[x0,#0x8] ; bl 0x800e320
```

**从 `0x20000000` 读的头**：`+0x04`、`+0x08`、`+0x0C`、`+0x10`（四个字）——
下一级镜像的头（长度/加载地址/入口/校验之类）。
注意 `0x20000000` 先被 `memset(…, 0, 64)` **写过**，然后才由"介质相关函数"（`table[mode]`）填充/解析，
再读这四个字 ⇒ **它是"下一级镜像的装载/头部缓冲"，不是被直接顺序读的裸 flash**（若它是 NOR，
那 8 次写只是未解锁的无效命令周期；两种读法都自洽，**标 B**）。

另外还有**成块读**（`0x800e190`，循环 2 次），用一组描述符：

```asm
08000e1ec: adrp x21,0x10200000 ; add w21,w21,#0x0      ; 目的缓冲 = 0x10200000
08000e1f4: adrp x0,0x20004000  ; +0x0                  ; 源 A = 0x20004000, 长度 0x200 (512)
08000e208: adrp x0,0x20003000  ; +0x0                  ; 源 B = 0x20003000, 长度 0x600 (1536)
08000e21c: adrp x0,0x8020000   ; +0x0                  ; 第三个参数 = 0x08020000（SPL 自身 +0x20000）
08000e240: bl 0x800d89c        ; (1, mode, dst=0x10200000, &srcB, &srcA, &0x08020000)
```

⇒ SPL 对引导介质一共读了 **3 段**：`+0x00..0x3F`（头，先清后填）、`0x20003000+0x600`、`0x20004000+0x200`，
汇到 `0x10200000`。DTB 里 `0x20000000` 是 `cfi-flash` 的 NOR 窗口（256 MB），所以这三段都是 **NOR 偏移**。**等级 A（地址/长度）。**

失败路径 `0x800e508` 是 **`b .` 死循环**；`0x800e570` 更明确：

```asm
08000e570: adrp x0,0x15150000 ; add x0,x0,#0x4000      ; = 0x15154000
08000e57c: mov w1,#0xe ; str w1,[x0,#0x244]            ; 写 0xE 到 +0x244（复位/停机请求）
08000e584: b 0x800e584                                 ; 自旋等复位
```

### 9.4 SPL 与 Boot ROM 的关系（本次新证据，**B**）

这一段修正/加强任务书的前提。三个可复核事实：

```bash
dd if=artifacts/ram/spl_08000000_128k.bin of=work/periph/spl.bin  bs=1024 count=64
dd if=artifacts/ram/spl_08000000_128k.bin of=work/periph/spl2.bin bs=1024 skip=64 count=64
cmp -s work/periph/spl2.bin artifacts/ram/bootrom_0x10000.bin && echo SAME   # -> SAME
cmp -s work/periph/spl.bin  artifacts/ram/bootrom.bin          && echo SAME   # -> 不同（91.5% 字节不同）
```

| 区段 | 内容 | 证据 |
|---|---|---|
| `0x08000000–0x0800FFFF` | **SPL（真的是另一个镜像）** | 与 `bootrom.bin`（ROM `0x0` 起）**91.5 % 字节不同** ⇒ 不是同一份东西 |
| `0x08010000–0x0801FFFF` | **Boot ROM 别名** | 与 `bootrom_0x10000.bin`（ROM `0x10000` 起）**逐字节相同**（`cmp` 无输出） |

⇒ **任务书的前提成立**：前 64 KiB 是 SPL、`0x08010000` 起是 ROM 别名；且 **SPL 不超过 64 KiB**
（否则 `0x08010000` 会读到 SPL 的后半段，而不是 ROM）。

**但 SPL 的 `.data` 是从 ROM 里搬的**（这是本节最反直觉的一条）：
§9.2 第 1 步的 `ldr w0,=0x00015380` 就是 **ROM 地址 `0x15380`**（ROM 有效内容到 `0x1566C`，
见 `docs/58`），而 `0x08015380` 那个别名读回的也是同一段 ROM。也就是说 SPL 的 768 B `.data`
**来自 Boot ROM 的尾部表区**。把 `bootrom_content.bin` 的 `0x15380` 起 768 B 当 `.data` 解出来：

```bash
python3 - <<'EOF'
import struct
b=open('artifacts/ram/bootrom_content.bin','rb').read()
base=0x15380
for o in range(0x1E0,0x2A0,4):
    v=struct.unpack_from('<I',b,base+o)[0]
    if v: print(f"  .data+0x{o:03x} (ROM 0x{base+o:05x}) = 0x{v:08X}")
EOF
```

```
  .data+0x1e8 = 0x00001DDC      .data+0x1ec = 0x00014180
  .data+0x228 = 0x000019F8      .data+0x22c = 0x00013ED4
  .data+0x268 = 0x00001B04      .data+0x26c = 0x00014088
  （另有 0x1DDC/0x19F8/0x1B04 在 +0x200/+0x240/+0x280 等位置重复出现）
```

三张表（`+0x1E8` / `+0x228` / `+0x268`，彼此相隔 `0x40`）里的值全是 **ROM 低地址**
（`0x19F8/0x1B04/0x1DDC/0x13ED4/0x14088/0x14180`）——即 **SPL 通过指针表调用 Boot ROM 里的函数**。
这解释了为什么 §9.3 的 `blr x1` 目标是"看起来不存在的地址"：**它们是 ROM 函数，不是 SPL 自己的**。

> 影响：**要读懂 SPL 的引导介质驱动，必须同时读 Boot ROM**。好消息是
> `artifacts/ram/bootrom_content.bin`（`0x0–0x1566C`）已经覆盖了这些表，
> 坏消息是我们只 dump 了 ROM 的**内容**，没有它的**符号/函数边界**——
> 0x19F8 / 0x1B04 / 0x1DDC 这三个"入口"值得单独反汇编确认（§11 #13）。

### 9.5 "存储控制器初始化"：**本 SPL 里没有**（A，负结果）

把整个 64 KiB 的 `adrp` 目标页全部列出（14 个页）：

```bash
python3 - <<'EOF'
import re
from collections import Counter
c=Counter()
for ln in open('work/periph/spl.dis'):
    m=re.match(r'\s*[0-9a-f]+:\s+[0-9a-f]+\s+adrp\s+x\d+, (0x[0-9a-f]+)', ln)
    if m: c[int(m.group(1),16)]+=1
for p,n in sorted(c.items()): print(f"  0x{p:08x}  x{n}")
EOF
```

```
0x0800c000/0x0800d000/0x08015000/0x08020000   ← 自己的代码/字面量池
0x10200000  x1
0x10400000  x583  0x10401000 x5  0x10403000 x2  0x10405000 x3  0x10407000 x170  0x10408000 x63
0x15150000  x6    0x15ff4000 x4
0x20000000  x3    0x20003000 x2  0x20004000 x3  0x20005000 x1
0x21800000  x12   0x21820000 x1  0x21824000 x1
0x23a00000  x1    0x23a60000 x1
```

**没有 DDR 控制器/DDR PHY 的页**。SPL 只碰：自己的数据段（`0x1040_xxxx`）、启动 strap（`0x15FF4000`）、
引导镜像头（`0x2000_0xxx`）、以及三个外设块（`0x15150000`、`0x21800000`、`0x23A00000/0x23A60000`）。
⇒ **DDR 初始化在 BootROM 或下一级（u-boot proper）里**，不是这 64 KiB。
（这也解释了为什么 SPL 把 `.data` 放 `0x0840_0000`：它只需要一小块 SRAM。）

### 9.6 一个跨全篇的发现：**`+0x08000000` 别名**（B，但证据很硬）

SPL 用的外设地址，与 DTB 的地址**系统性相差 `0x08000000`**：

| SPL 里用的地址 | 减去 `0x08000000` | DTB 里是什么 |
|---|---|---|
| `0x21800000`（12 次，轮询 `+0x118` bit9） | `0x19800000` | **NAND 控制器** `cdns,hp-nfc` |
| `0x21824000`（写 `+0x200`/`+0x1E0`） | `0x19824000` | DTB 未命名（夹在 eMMC `0x1981_0000` 与 SDHCI `0x1983_0000` 之间的空档）|
| `0x23A00000`（读 `+0x308`） | `0x1BA00000` | **复位控制器 exstop 区**（`0x1BA00308` 落在 `0x1BA00200+0xE00` 内）|
| `0x23A60000` | `0x1BA60000` | **USB3 subsys** `socionext,f_usb31drd_m20v` |
| `0x15150000`（`+0x2000`/`+0x20A0`/`+0x4244`） | `0x0D150000` | **misc_top** |
| `0x15FF4000`（启动 strap，低 4 位） | `0x0DFF4000` | （未在 DTB 描述） |
| `0x10400000`（583+170+63 次数据访问） | `0x08400000` | **SPL 自己 `.data` 的装载地址**（§9.2 第 1 步） |

⇒ **启动阶段整片低端地址空间在 `+0x08000000` 处有一份镜像**，所以 BootROM 把 SPL 放在 `0x08000000`
（= 低位空间的 `0x0`），SPL 里的绝对地址全部带 `+0x08000000` 偏移，`ldr/str` 仍然落到真外设上。
**等级 B**（7 条独立对应，其中 5 条对得上 DTB 里已命名的块；没有运行态闭环）。

> **这个发现直接影响"怎么 dump"**：如果哪天要 dump SPL 运行期的数据段，
> `0x1040_0000` 和 `0x0840_0000` 是**同一块内存**，别当成两块。

---

## 十、和既有结论的对照（哪些要改）

| 既有说法 | 本报告结论 |
|---|---|
| `analysis/binaries.md` §2.3：ICC 窗 = 4×8 KiB 环，环头 `+0x18` | **只对 CPU0 窗口成立**；`0x2000`/`0x4000` 两个窗口的 `+0x18` 分别是 `len=0xFFFFFF00` 和 `len=0x1F, r=9>w=0`，**证伪"4 个同构环"**（§2.8）。`.ko` 布局可能来自别的固件版本 |
| 任务书：`misc_top 0x0D150000` = 复位状态寄存器 | **不是**。它是 `misctop`（RAM 掉电控制），复位控制器在 `0x1BA00200`/`0x1BB00E00`（§5） |
| 任务书：`usb3` 前 4 字节 `0x01100020`（活） | 那是 xHCI 的 `CAPLENGTH=0x20` + `HCIVERSION=0x0110`；控制器其实 **`HCHalted=1`（停着）**（§8.2） |
| 任务书：UART0 954/1024 非零，疑 FIFO/映射问题 | **是"窗口比寄存器组大"**：`0x80+` 未译码读 `0xFF`（§7） |
| `docs/56`：`dram_snap_A/B` = 4 GB/1 MB 抽样 | 确认；且**第 1 个样本正好是 ICC 窗头**，成为 §2.2 的独立旁证 |
| 任务书：`icc_ctrl` 的 `03 03 03 03` 疑为 4 核启动标志 | **确认**（两个地址同时命中，§2.2） |
| 任务书：`0x3000/0x4000` 的 `0x12000` 是 dfs 命令码 | **确认**，且步长 512 B、`+0x04` 是 dfs 的子命令位（§2.5） |
| 任务书：SPL 前 64 KiB、`0x08010000` 起是 ROM 别名 | **成立**（`cmp` 逐字节：第 2 段 == `bootrom_0x10000.bin`，第 1 段 91.5 % 不同）**但新增一条**：SPL 的 `.data` 是从 **ROM `0x15380`** 搬的，其指针表调用的是 **ROM 函数**（§9.4） |
| — | **新发现**：启动阶段低端地址空间在 `+0x08000000` 有镜像（7 条地址互证，§9.6）。SPL 的所有外设地址都带这个偏移 |

---

## 十一、还需要 dump 什么（按性价比排序）

> 前提：相机要复位/可用。**全部是"读"，没有写**。每条都给"为什么值得读"和"预期能看到什么"。
> 分组：**1–8** = 硬件状态的直接缺口（不做就只能标"未知"）；**9–12** = 解码/佐证；**13–14** = 不需要真机、纯离线。

| # | 物理地址 | 长度 | 理由 / 预期 |
|---|---|---|---|
| **1** | `0x4_00100000` + `0x8000` | `0x100` | **低优先级**：已 dump 的 32 KiB 正好等于 `.ko` 的 4×8 KiB，所以 `+0x8000` 之后大概率是别的东西。先读 256 B 看有没有第二个魔数（`0x000010C0`/`0x00012000`），有再扩 |
| **2** | `0x0D150000 + 0x700` | `0x100`（至少含 `0x70C`/`0x71C`） | **`RAMSLP3`/`RAMSD3`**：`misctop` 驱动只操作这两个寄存器，位含义已知（NETSEC/NF/USB/PCIE0/PCIE1 + bit16 写选通）。**这是唯一能直接回答"哪些模块的 RAM 被掉电/保持"的寄存器**，本次 dump 完全没覆盖 |
| **3** | `0x0D000000 + 0x280` 写 `0xFFFFFFFF` 后回读 `+0x100`/`+0x180` | 8 B 写 + 8 B 读 | 区分 §3.4 的 (a)/(b)：`ISENABLER==ISPENDR` 是"真的 235 条挂着"还是"页内镜像"。**16 字节就能定死，性价比最高的一条** |
| **4** | `0x1BA00200` | `0xE00` | **复位控制器本体**（12 条复位线：PCIE 0–6 / NETSEC 7 / USB 8,9 / NAND 10 / EMMC 11）。里面有 `EM_SRSTX(+0x000)`、`NF_RSTX(+0x100)`、`EXS_NS_RSTX(+0x200)`、`EXS_UL_RSTX(+0x400)`、`EXS_P0X_RSTX(+0x500)`、`P0X_CNT0(+0x508)` 等。**这是"哪些模块在复位态"的直接答案** |
| **5** | `0x4_00100000` 的 `+0x20..0x2000` 用**大端**重读一次（或先写已知图案再读回） | 8 KiB | 判别 §2.7 的"小端位图 vs 大端尺寸表"。**最省事的做法**：读 `+0x2008` 一个 u32（`0x00103000`）——若真是地址，它在 32 位空间应可读；若是尺寸，则不是 |
| **6** | `0x1D04042C` | `0x04` | `cnn_peri` 的第二个 reg（DTB 明确声明），本次 dump 只有 `0x1D000000+0xCC`，缺这 4 字节。**4 字节判 CNN 的总状态位** |
| **7** | `0x1D001000` | `0x904` | `dsp_ipcu_0`（DSP 的邮箱）。本次只 dump 了 `0x1D000000`，**DSP 与 Linux 的通信窗完全没看**。`src-int-ch=0`、`dst-int-ch=4`、IRQ 91 |
| **8** | `0x20000000` | `0x100`（+ 头 4 KiB） | SPL 从这里读镜像头（`+4/+8/+0xC/+0x10`）。**读出来就能命名下一级引导程序**、验证 §9.3 的分派逻辑，也能确认 NOR 型号/CFI 表。注意 `0x20000000` 也可写（SPL 里有 memset），**只读别写** |
| **9** | `0x0E700040` / `0x0E700050` | `0x10` ×2 | §7.3 里"唯二被配置过"的 UART 口；配合 `dmesg` 可确认 console 到底挂在哪个口（现在 DTB 与实际不一致） |
| **10** | `0x0D152000 + 0x40` | `0x20`（PLLCNT1..8） | 本次已 dump 但**没解码**（`+0x40 = 0x001502AA`、`+0x44 = 0x001502AA`、`+0x4C = 0x00181700`）。配合 `clk-milbeaut.c` 的 PLL 表可反推**实际主频**，进而解释 UART 波特率/I2C 分频是否合理 |
| **11** | `0x4_00100000 + 0x2003` 前后各 16 B | `0x40` | 已知 `+0x2003 == 3`；但 `+0x2000` 的 `0x03000000` 里另外 3 个字节是 0。**想确认"第二个标志块"的边界**（是不是也是 4 个字节一组、对应 4 个核） |
| **12** | `0x1FF00000` 或 `0x1CB00000` 任选 | `0x1000` | 可选：`docs/56` 说这两块是 RTOS 代码区；若要验证"RTOS 是否在跑"，读它的向量表/栈指针比读外设更直接（但这属于 RTOS 组的事） |
| **13** | `0x0` + `0x19F8` / `0x1B04` / `0x1DDC` 各 `0x400` | 3 × 1 KiB | 这三个是 SPL 通过 `.data` 指针表调用的 **Boot ROM 函数入口**（§9.4）。`bootrom_content.bin` 已经覆盖了这些字节，**不需要新的真机 dump**，只需要在 `work/` 里把它们单独反汇编、认出"哪个是 NAND init / 哪个是 NOR read" |
| **14** | `0x08000000` 处 `+0x10200000` 与 `0x10200000` 的一致性 | 16 B ×2 | 验证 §9.6 的 `+0x08000000` 别名假设：分别读 `0x10200000` 和 `0x08200000`（以及 `0x10400000`/`0x08400000`），若内容相同则别名成立。**这是 4 次 16 字节读取，成本极低** |

**不建议现在做的**：

- 任何**写** ICC 窗（`0x400100004` 之类）——`CPU_Initialize` 的语义还没闭环，写错可能让 RTOS 卡死；
- dump `0x1D000000` 的 `0xCC` 之后的部分——DTB 说这块就 `0xCC`，后面大概率是别的块（`0x1D001000` 是 IPCU），
  多读只会得到 `0xFF`/垃圾，重演 §7 的误判；
- 用 `.ko` 的 `+0x18` 环头去解析 `0x4000`/`0x6000` 窗口——已被 §2.8 证伪。

---

## 十二、一句话交接

> **这 11 块 dump 里真正"活"的只有 4 个东西**：USB3（xHCI 1.10，上电但 Halted）、
> 一个 UART 口（`0x0E700040/50` 被配过）、CNN（时钟开 + `CACTIVE=1`）、以及 ICC 窗里那 7 条 dfs 帧；
> **SDHCI 全零 + SD 时钟关**证明 Linux 侧的 SD 控制器根本没被用（SD 卡在 RTOS 手里），
> **NAND/eMMC/PCIe 时钟全关**、**DSP 双核 shutdown 且核时钟关**；
> GIC 里 4 个核都有 redistributor，但 DTB 只放开 CPU3，52 条安全组中断里 44 条无人认领；
> `03 03 03 03` 与 `+0x2003=3` 两个地址**同时**对上 `libiefwcpu` 的写点，**4 核启动标志已确认**；
> `0x12000` 表就是 dfs 的 512 B 帧（步长精确 0x200）；
> 而 `misc_top 0x0D150000` **不是**复位状态寄存器——要回答"谁在复位态"，必须补 dump `0x1BA00200`（0xE00）
> 和 `0x0D150000+0x700`（`RAMSLP3/RAMSD3`），这是下一步最便宜的两个动作。
>
> 引导侧还有两条**会影响别人分析**的结论：**①SPL 的 `.data` 是从 Boot ROM `0x15380` 搬的，
> 它的三张指针表里全是 ROM 低地址（`0x19F8/0x1B04/0x1DDC`）——读 SPL 的介质驱动必须连 ROM 一起读；
> ②启动阶段低端地址空间在 `+0x08000000` 有镜像**（`0x19800000↔0x21800000`、`0x1BA00000↔0x23A00000`、
> `0x0D150000↔0x15150000`、`0x08400000↔0x10400000` 等 7 条互证），
> 所以 SPL 里那些"看起来不存在"的地址其实都落在真外设上。
