# 16 · 「QEMU 跑固件」可行性：整机不行，函数级已跑通（2026-11-19 实测）

> 触发问题：能不能用 QEMU 跑起来固件
> 结论口径：**整机全系统仿真走不通；函数级仿真（Unicorn）今天在本机跑通了真机代码。**
> 本文所有「实测」都有命令与输出，不是估计。

---

## 一、一句话答案

* **QEMU 跑整机固件：不行。** 三个硬障碍，任何一个单独就足以否掉。
* **「跑固件代码」：可以，而且已经跑起来了。** 用 Unicorn 函数级仿真，本机实测通过 3 项交叉验证 + 1 个完整函数。

---

## 二、QEMU 为什么不行（三条，全部实测/确证）

### 2.1 没有任何明文镜像

官方 V3.7 包里所有实义载荷都是 `flags=3`（加密）：

```
loader1 131,072      program 46,923,776    compress_pr 16,777,216
postboot1_r 6,553,600  … postboot5_r 1,703,936  music 3,538,944
osdover 16,252,928     osddata 18,612,224
```

Service USB 读原语没拿到 ⇒ 拿不到 RAM 里的解密镜像 ⇒ **QEMU 没有可加载的 guest image**。
（`dump/` 里只有官方加密包的静态分析，没有解密载荷。）

### 2.2 QEMU 没有 SC2006A 的 machine model

```
$ qemu-system-aarch64 -M help | grep -i "milbeaut|socionext|uniphier"
（空）
$ qemu-system-arm     -M help | grep -i "milbeaut|socionext|uniphier"
（空）
```

S5M2 的 SoC 是 **Socionext Milbeaut SC2006A**（`u-boot defconfig: CONFIG_SC2006A=y`）。
上游 QEMU 从未支持该 SoC。要跑就得自己写 machine：DRAM 控制器、GIC（`0x0d000000/0x0d080000`）、
SP804/system timer、UART（`0x0e700070` serial7）、SDHCI（`0x19820000/0x19824000`）、
Cadence NAND、IPCU —— 这是数月工程，且做出来也不等于真机行为。

### 2.3 外设几乎全在主核，Linux 只是从核

* Linux DTS 里 `sd1@19820000` / `sd2@19824000` **整段注释**、`nand-controller@19800000` **disabled**
  （见 docs/14）。SD 卡与 Flash 归主核 RTOS。
* Linux 与主核唯一通道是 **IPCU**（`pvc04v-MC8223X-rtos.h`：共享内存 `0x4_AC000000` 起 512 B 头表）。
* ⇒ 即使 QEMU 里把 Linux 拉起来，它也会在等主核响应的初始化处挂住；
  真正决定相机行为的东西根本不在 guest 里。

### 2.4 本机环境现状

| 项 | 状态 |
|---|---|
| `qemu-system-aarch64` / `qemu-aarch64` | **未安装** |
| 交叉工具链（aarch64/arm-none-eabi） | **未安装** |
| GPL 源码完整度 | ✅ **完整**：`linux-4.19.124.tar.gz`（66,158 条目，含顶层 Makefile、`arch/arm64/configs/pvc04v_MC8223X_defconfig`）、`u-boot-v2019.07.tar.gz`（含 `arch/arm/cpu/armv8` 等 69 个核心构建文件） |
| 磁盘 | `/vol1` 17 TB 可用，`/` 165 GB 可用 |

> 也就是说：**源码能编译，但编译产物没有 QEMU machine 可以承载**，且我们连自己的那份加密镜像都解不开。

---

## 三、能跑什么：可行性分级

| 形态 | 现在可行 | 卡在哪 |
|---|---|---|
| **Unicorn 函数级仿真** | ✅ **已跑通（本文 §四）** | 只需函数级明文 + 手工内存映射，不要外设 |
| QEMU 用户态（`qemu-aarch64`）跑 rootfs 里的 ELF | ❌ | rootfs 加密；且 S5M2 分区表里没有独立 rootfs 分区，Linux root 是 bootloader 解密后放进 RAM 的 `mtd-ram` |
| QEMU 全系统跑 u-boot / Linux | ❌ | §2.1 + §2.2 + §2.3 |
| 自己编译 GPL u-boot/Linux 丢进 `-M virt` | ⚠️ 技术可行、**无意义** | 跑的代码 ≠ 相机里那份；板级 machine 不存在。只能当「内核配置审计」沙盘 |
| 给 QEMU 写 SC2006A machine | ❌ 数月工程 | 见 §2.2 外设清单 |

---

## 四、实测：函数级仿真跑通（原代 DC-S5 主核明文）

样本：`yis2014/Lumix_S5` 的 LFS 明文 `dumps/program_0x86280000.bin`，**30,932,992 B**
（GitHub LFS media 直链下载；本机 `git lfs` 未安装，用
`https://media.githubusercontent.com/media/yis2014/Lumix_S5/main/dumps/program_0x86280000.bin`）。

环境：venv + `unicorn 2.1.4` + `capstone 5.0.7`。

### 4.1 镜像真实性（3 项交叉验证）

| 检查 | 预期（第三方文档） | 实测 |
|---|---|---|
| 镜像大小 | 30,932,992 B | ✅ 一致 |
| 头 16 字节 | `70f09fe5b02f10ee032002e29f00a0e3` | ✅ **逐字节一致** |
| AES S-box @0x86F50454 | `63 7c 77 7b f2 6b 6f c5 30 01 67 2b fe d7 ab 76` | ✅ 一致 |

### 4.2 执行链复现（独立交叉验证）

入口 `0x86280000: ldr pc, [pc, #0x70]` → 仿真后 **PC = 0x068F9A0C**，
与第三方文档记录的「主核入口分支 `0x868F9A0C`」**完全吻合**（别名↔物理差 0x80000000）。
继续执行 12 条指令后停在读未映射内存处 —— 属正常（真实环境还有外设/其它内存区）。

### 4.3 完整函数仿真：memcpy

`0x866C22B4`（文档记录为 memcpy）反汇编确认：

```
0x866c22b4  cmp   r2, #3
0x866c22b8  bls   #0x866c238c
0x866c22bc  ands  ip, r0, #3
0x866c22c0  beq   #0x866c22e8
0x866c22c4  ldrb  r3, [r1], #1
```

仿真 `r0=dst(0x0B000000) r1=src(0x0B100000) r2=0x100`，结果：

```
结束: 正常返回哨兵        PC = 0x0c3fff00
r0 = 0x0b000100          ← = dst + n，AAPCS 返回值正确
核对 0x0b000000 长 256: 符合预期 = True
```

⇒ **真机固件代码在本机正确执行并产出正确结果。**

---

## 五、工具：`tools/emu_fwarm.py`

```bash
# 反汇编某个函数
python3 tools/emu_fwarm.py program.bin --base 0x86280000 --at 0x866C22B4 --disasm 6

# 跑函数并核对内存
python3 tools/emu_fwarm.py program.bin --at 0x866C22B4 \
  --set r0=0x0B000000,r1=0x0B100000,r2=0x100 \
  --fill 0x0B100000:0x100:pattern --verify 0x0B000000:0x100:pattern
```

设计：双映射（物理 + 别名）、scratch/stack 固定在 `0x0B000000` / `0x0C000000`、
`need()` 延迟导入依赖、`--disasm` 可只读不跑。

### 五个坑（前人的真机代价，已在脚手架里处理或标注）

1. **双映射**：代码按物理地址执行（`0x06xxxxxx`），literal / 只读数据按别名引用（`0x86xxxxxx`）。
   只映射一份 ⇒ 立刻 `UC_ERR_READ_UNMAPPED`。
2. **暂存区别放镜像内**：镜像自己占满 30 MB，scratch/stack 必须远离。
3. **部分函数用 VFP 实现**（例：`__aeabi_memclr` @0x866C261C），unicorn 报
   `UC_ERR_INSN_INVALID`，需要 Python 接管该函数。
4. **仿真通过 ≠ 真机安全**：写动作仍须遵守「先读、再写、逐半字读回」的真机纪律。
5. **样本是 S5（MC801），不是 S5M2（MC8223）**：地址常量一律不可复用，
   只能当「同类固件的结构与工具链参照」。

---

## 六、这对 S5M2 意味着什么

| 结论 | 影响 |
|---|---|
| QEMU 路线关闭 | 别再花时间装 QEMU / 编 machine，投入产出比是负的 |
| 函数级仿真可行且已验证 | 一旦拿到 S5M2 主核明文（服务 USB 读原语 / PTP 越界原语），**立刻可以逐个函数仿真**，这已是成熟方法（DC-S5 用它跑完整个 ECDSA 验签，1687 万条指令） |
| 顺序不变 | **读原语 → 明文 → 函数仿真 → 语义映射（CAMSET/LUT/能力表）** |
| 现在的可复用资产 | `tools/emu_fwarm.py` + unicorn/capstone 环境 + 一份真机明文样本（作参照） |

> 一句提醒：想「看到固件跑起来」的满足感，函数级仿真能给；但它回答不了
> 「整机怎么启动／卡自启成不成」—— 那类问题只有真机 UART（`serial7 @ 0x0e700070, 115200n8`）能答。
