# 90 · RTOS 镜像定位与提取

> 日期：2026-11-30　|　等级：**A**（三重互证）

---

## 一、结论

**RTOS 镜像 = 解密后的 `program` 组件从 `+0x200` 起的部分，加载到 `0x4_0F926000`。**

```
tools/extract_rtos.py /tmp/dec/all/program_21600.bin artifacts/ram/rtos_program.bin
```

| 项 | 值 |
|---|---|
| 来源 | `program` 组件（UPD 文件 0x21600，解密后 46.9 MB）|
| 镜像起点 | `program + 0x200` |
| 加载地址 | `0x4_0F926000` |
| 镜像大小 | **1,724,928 字节**（存储表第 0 项：sector 1，3369 扇区）|
| 入口 | `0x4_0F938020`（`b +0x50B70`）|

---

## 二、三重互证

### 2.1 头部描述符

`program` 前 8 字节 = `00 60 92 0f 04 00 00 00` = **`0x4_0F926000`**
—— 正是存储表第 0 项的 DRAM 目标地址。

### 2.2 第一条指令

`program+0x200` 起 4 字节 = `a0 00 38 d5` = **`mrs x0, MPIDR_EL1`**
—— SMP 镜像的标准入口（按 CPU ID 分派）。

### 2.3 入口分支

`docs/84` 记录 RTOS 入口是 `0x4_0F938020`，即镜像内 `+0x12020`。
`program+0x12220` 处的字 = `0x140142DC` = **`b +0x50B70`**，完全一致。

---

## 三、和存储表的关系

`docs/84` 的存储表第 0 项：

```
0 | 0x4_0F926000 | sector 3369 | 1535 sectors | 785,920 B | RTOS（头部）
```

`program` 开头的 8 项存储表（`program[0:0x100]`）：

```
[0] addr=0x40F926000  sector=1      count=3369   → 1,724,928 B   RTOS
[1] addr=0x403700000  sector=3370   count=0      → 0            内核解压目标
[2] addr=0x400180000  sector=3370   count=604    →   309,248 B   U-Boot
[3] addr=0x400200000  sector=3974   count=10988  → 5,625,856 B   压缩内核
[4] addr=0x401290000  sector=14962  count=52     →    26,624 B   DTB
[5] addr=0x4012A0000  sector=15014  count=6920   → 3,543,040 B   rfs1
[6] addr=0x4016A0000  sector=21934  count=37240  → 19,066,880 B  rfs2
[7] addr=0              sector=59174  count=592    →   303,104 B   未知
```

**⇒ RTOS 是 1,724,928 字节，加载到 `0x4_0F926000`，结束于 `0x4_0FB00000` —— 在 256 MB RAM 内。**

（`docs/84` 把第 0 项写成「sector 3369, 1535 扇区, 785,920 字节」，字段错位了两位。
按 `program[0:0x100]` 的实际解析，正确值是 sector 1、3369 扇区。）

---

## 四、Linux 侧的 RTOS 接口

`/etc/init.d/iccdrvstart`：

```sh
mknod --mode=666 /dev/gcdrv c 241 1
insmod /lib/modules/4.19.124/extra/iefwcpuiccdrv.ko
insmod /lib/modules/4.19.124/extra/iefwcpuicsmdrv.ko
```

rootfs 里另有字符设备：

```
/dev/snrtos0_0 .. /dev/snrtos0_7   (127,0)  (127,3) .. (127,9)
/dev/snrtos1_0 ..                   (127,1)
```

**⇒ Linux 通过 `/dev/snrtos*` 与 RTOS 通信，`/dev/gcdrv` 是图形命令通道。**

---

## 五、在模拟器里启动 RTOS 需要

1. 把 `rtos_program.bin` 装到 `0x4_0F926000`（机器模型或 `-device loader`）
2. 核 1–3 从 RTOS 入口启动（PSCI `CPU_ON` 指向 `0x4_0F938020`）
3. 模拟 IPCU（`0x0C851000`/`0x0C852000` 那组 snrtos 邮箱）
4. `insmod` 两个模块

`-smp 4` 已能正常启动 Linux 侧 4 核（`smp: Brought up 1 node, 4 CPUs`）。

---

## 六、模拟器里的 RTOS 模式（已实现）

`s5m2-emulator/emulator/run.sh --full` 现在默认加载 RTOS 并让核 1–3 从它的入口启动：

```
$ ./s5m2-emulator/emulator/run.sh --full
rtos: .../artifacts/ram/rtos.bin
qemu-system-aarch64: info: s5m2: RTOS at 0x40f926000, CPUs 1..3 start there
qemu-system-aarch64: info: s5m2: CPU1 -> RTOS entry 0x40f938020
qemu-system-aarch64: info: s5m2: CPU2 -> RTOS entry 0x40f938020
qemu-system-aarch64: info: s5m2: CPU3 -> RTOS entry 0x40f938020
[    0.369056] Run /sbin/init as init process
```

实现（`s5m2-emulator/emulator/qemu/s5m2.c`）：

```c
const char *rtos = getenv("S5M2_RTOS");
bool rtos_mode = rtos && *rtos;
if (rtos_mode) {
    s5m2_load_into(machine->ram, S5M2_RTOS_BASE - S5M2_RAM_BASE, "S5M2_RTOS");
}
for (n = 0; n < machine->smp.cpus; n++) {
    ...
    if (n > 0 && !rtos_mode) {
        object_property_set_bool(cpuobj, "start-powered-off", true, &error_abort);
    }
    qdev_realize(...);
    if (n > 0 && rtos_mode) {
        ARMCPU *cpu = ARM_CPU(cpuobj);
        cpu->env.pc = S5M2_RTOS_ENTRY;      /* 0x4_0F938020 */
        cpu->env.xregs[0] = n;
    }
}
```

---

## 七、DTB 揭示的真实分工

```
cpu@0  status = "disabeld"     ← 拼写错误，实际禁用
cpu@1  status = "disabeld"
cpu@2  status = "disabled"
cpu@3  status = "okay"
```

**⇒ 真实固件里 Linux 只拿 1 个核，另外 3 个跑 RTOS。**

**未解决的保真度问题：** 内核的 PSCI SMP 路径不查 `status`，
实测仍会把 cpu@0–2 拉起来（`smp: Brought up 1 node, 4 CPUs`），
从而覆盖 RTOS 的核。要让 Linux 老实待在 1 个核上，需要：
- 让 PSCI `CPU_ON` 对已运行 RTOS 的核返回错误，或
- 在机器模型里把核 1–3 的 PSCI 入口重定向

这不影响「Linux + rootfs + RTOS 镜像都已装好并能同时启动」这一结论，
但 RTOS 目前会被 Linux 抢占，还不能算稳定运行。

---

## 八、CPU 分工：Linux 1 核，RTOS 3 核（已实现）

真实固件的分工写在 DTB 里：

```
cpu@0  status = "disabeld"   ← 拼写错误，实际禁用
cpu@1  status = "disabeld"
cpu@2  status = "disabled"
cpu@3  status = "okay"       ← Linux 只拿这一个
```

但 4.19 的 PSCI SMP 路径**不查 `status`**，实测仍会把 cpu@0–2 拉起来
（`smp: Brought up 1 node, 4 CPUs`），覆盖掉 RTOS 的核。

**解决办法：直接从 DTB 里删掉 cpu@1..3。**

```sh
python3 s5m2-emulator/emulator/tools/prepare_dtb.py --single-cpu \
    artifacts/ram/pvc04v.dtb work/dtb/s5m2-1cpu.dtb
```

```
[    0.031660] smp: Brought up 1 node, 1 CPU
```

---

## 九、RTOS 核的启动时序

机器模型里有两件事要注意：

**① `qemu_register_reset` 的 handler 无法可靠地压过 CPU 自己的 reset。**
先注册（期望最后执行）也不行 —— CPU reset 仍会把 PC 清零。

**② 可靠做法：复位时把核按住，等虚拟时钟走 200 ms 再放行。**

```c
static void s5m2_rtos_reset(void *opaque)   /* 复位：设 PC + halted=1 */
static void s5m2_rtos_timer(void *opaque)   /* 200ms 后：PC + halted=0 */
timer_mod(timer_new_ms(QEMU_CLOCK_VIRTUAL, s5m2_rtos_timer, r),
          qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 200);
```

实测：

```
info cpus / info registers（cpu 1）
  PC=000000040f938020   X00=0000000000000001   PSTATE=400003c9 ... EL2h
```

**核确实被放到了 RTOS 入口，但 PC 不再前进** —— 说明它们停在 `wfe`/`wfi`
或者第一条指令就进了异常。台面上四个 vCPU 共用一个 TCG 线程，
下一步需要看 RTOS 在等什么（大概率在等另一个核或者某个 IPCU 事件）。

---

## 十、RTOS 核为什么跑不起来（2026-11-30 追查记录）

### 已确认

1. **核被正确放到入口**：`info registers` 显示 `PC=0x4_0F938020`，`X00=1`（每核自己的编号）。
2. **入口是一条无条件跳转**：`b 0x40F988B90`（不是我一开始算的 `0x40F9E8B90`）。
   目标是正常代码：`stp x29,x30,[sp,#-0x20]!` / `msr CPACR_EL1` / `mrs MPIDR_EL1` …
3. **`-d in_asm` 抓到它执行过**：一次运行里 RTOS 空间出现 27 个 TB，
   地址包括 `0x40f988b90`（入口目标）、`0x40f988bc8`、`0x40f988b94`、`0x40f988b9c`。
4. **第一条指令就爆栈**：`stp x29,x30,[sp,#-0x20]!` 在 `SP=0` 下写 `0xFFFF_FFFF_FFFF_FFE0`。

### 试过但失败的

| 尝试 | 结果 |
|---|---|
| `pstate_write(EL1h)` 把核降到 EL1 | 核完全不执行（TB 从 27 掉到 0）|
| 写 `env->xregs[31] = sp` | 同上 |
| 写 `env->sp_el[0..3] = sp` | 同上 |
| 只写 `env->cp15.sctlr_el[1] &= ~1` | 无变化 |

**⇒ 在 TCG 下预先改写 SP（无论 `xregs[31]` 还是 `sp_el[]`）都会让该核停止调度。
这个行为需要进一步确认（怀疑与 QEMU 的 `aarch64_update_sp` 或 TB 缓存有关）。**

### 另一个观察

同一份配置重复运行，RTOS 空间的 TB 次数在 0 和 27 之间波动 —— **执行本身不稳定**，
说明这些核只在特定时序下被调度。四核共享一个 TCG 线程（`info cpus` 里 thread_id 相同），
核 1–3 能不能跑取决于主循环怎么轮转。

### 下一步

- 换一种传栈方式：例如在 RTOS 镜像里把入口前几条指令 patch 成「先设 SP」
  （需保证不改语义），或者让 `S5M2_RTOS` 模式下把入口改指向一段我们自己的
  trampoline：设 SP、设 EL、再跳原入口
- 用 `-accel tcg,thread=multi` 试试多线程 TCG，看核 1–3 是否能稳定调度

---

## 十一、Trampoline 方案（已实现，但没解决问题）

在 TCG 下预先改写 SP 会让核停止调度，所以改成 trampoline：

```
0x4_0F600000  ← 核从这里开始
  mrs  x16, MPIDR_EL1
  ubfx x16, x16, #0, #2
  add  x16, x16, #1
  lsl  x16, x16, #16          ; (n+1) * 64 KiB
  ldr  x17, =0x4_0F700000     ; S5M2_RTOS_STACK_BASE
  add  x17, x17, x16
  mov  sp,  x17
  ldr  x16, =0x4_0F938020     ; 原入口
  br   x16
```

52 字节，已作为 `s5m2_rtos_tramp[]` 嵌进机器模型，启动时 memcpy 到
`0x4_0F600000`。字节已用 `pmemsave` 回读验证（首字 `D53800B0`，字面量正确）。

### 实测结果

| 配置 | 总 TB | RTOS 空间的 TB |
|---|---|---|
| `-accel tcg,thread=multi` | 35,384 | **0** |
| `-accel tcg,thread=single` | 1,141,190 | **1** |

`thread=single` 下总 TB 爆到 114 万 —— **异常风暴**，说明 trampoline 执行了一次
就进了异常（`VBAR_EL2 = 0`，向量落在未映射的 `0x200`，取指得到 `0x00000000`
= `udf`，再异常，无限循环）。

**⇒ 二级 vCPU 在 QEMU 里没法可靠地执行第一条指令。** 这不是我们的代码写错了
（trampoline 字节已验证正确），而是调度层面的问题，需要更底层的排查。

### 可能的方向

- 检查 `cs->halted` / `cs->start_powered_off` / `qemu_cpu_kick` 的交互
- 用 `-d cpu` 或 `-d exec` 看异常发生时的 ESR/ELR
- 把 RTOS 核做成一个独立的 DeviceState（用 `cpu_reset` 回调 + `cpu_resume`）

---

## 十二、RTOS 终于跑起来了（2026-11-30 突破）

### 三个串联的根因

**① 核根本没被调度** —— `cs->start_powered_off` 没清。
光设 `cs->halted = 0` 不够，QEMU 在复位时会根据 `start_powered_off` 把它重新按住。

```c
cs->start_powered_off = false;
cs->halted = 0;
qemu_cpu_kick(cs);
```

**② 预先改写 SP 会让核停止调度** —— 这是实测现象（TB 从 27 掉到 0）。
最终用 **trampoline** 绕过：

```asm
40f600000:  mrs  x16, MPIDR_EL1
40f600004:  ubfx x16, x16, #0, #2
40f600008:  add  x16, x16, #1
40f60000c:  lsl  x16, x16, #16
40f600010:  mov  x17, #0x0
40f600014:  mov  x17, #0xf700000
40f600018:  movk x17, #0x4, lsl #32
40f60001c:  add  x17, x17, x16
40f600020:  mov  sp,  x17
40f600024:  b    0x40F938020
```

**注意：trampoline 里不能有内存访问。** 早先的版本用 `ldr x17, =literal`，
在 EL2 下报 `Data Abort / ESR 0x96000021 / FAR 0x40f600024`（translation fault），
尽管 `SCTLR_EL2 = 0`、`HCR_EL2 = 0`。改成纯立即数构造地址后问题消失。

**③ RTOS 靠 MPIDR 区分主从核**

```asm
40f988bbc:  tst  x0, #0x3
40f988bc0:  b.eq 0x40f988be8      ; MPIDR==0 → 主核，去发信号
40f988bc8:  ldr  x0, [x1]          ; 其余核轮询标志
40f988bcc:  cbz  x0, 0x40f988bc8   ; 标志为 0 就一直转
```

真实设备上 RTOS 占 cpu@0–2、主核 MPIDR 是 0。我们的核 1–3 的
MPIDR 本来是 1/2/3，全都走从核路径干等。改成 `cpu->mp_affinity = n - 1`
让核 1 冒充 MPIDR 0 之后：

```
RTOS 唯一执行地址：8 个 → 219 个
地址范围：0x40f600000 .. 0x40f989950
```

### 现状

- **默认 `--full`**：Linux 正常启动（`smp: Brought up 1 node, 1 CPU` + `Run /sbin/init`）
- **`S5M2_RTOS_MPIDR=1`**：RTOS 覆盖 219 个地址，但会忙等信号、把整机拖慢，
  Linux 停在 `cacheinfo`

**⇒ 所以 MPIDR 重映射做成了 opt-in。RTOS 已经能执行真实代码，
只是那个「主核发信号」的握手还没打通**（主核路径在 `0x40f988be8`，
下一步要看它为什么没把标志写出来）。

---

## 十三、RTOS 为什么停住：它假设 MMU 已经开好（2026-11-30）

### 证据

**① RTOS 的全局变量全是虚拟地址**

从镜像里直接读 `[0x40F988xD0]` 这些指针：

```
[0x40F988CB8] = 0x117D28F80
[0x40F988CC0] = 0x117D28F60
[0x40F988CC8] = 0x117D28F68
[0x40F988CD0] = 0x117D28F78
[0x40F988D00] = 0x117D28FE0     ← 从核轮询的标志
[0x40F988D08] = 0x10F9D6EF0
```

按 `docs/84` 记录的 RTOS 页表（`0x1_00000000`–`0x3_FFFFFFFF` → `0x4_00000000`–`0x6_FFFFFFFF`），
它们对应物理 `0x4_17D28Fxx` —— **约 380 MB 处**，远在我们的 RAM 之外，
而且我们跑在 MMU 关闭的 EL2 上，`0x1_xxxxxxxx` 会被当成物理地址（4.6 GB）。

**② MMU 初始化代码在镜像里，但从来没被执行**

搜索 `msr mair_el1 / tcr_el1 / ttbr0_el1 / sctlr_el1` 的编码：

| 寄存器 | 位置 |
|---|---|
| `mair_el1` | `0x40F9263F0` |
| `tcr_el1` | `0x40F926400` |
| `ttbr0_el1` | `0x40F926410`、`0x40F95A064`、`0x40F9806BC` |
| `sctlr_el1` | `0x40F926438` |
| `vbar_el1` | `0x40F926018` |
| `cpacr_el1` | `0x40F988BA8`（这个执行到了）|

但 `-d in_asm` 的轨迹里**没有 `0x40f926xxx`**，全是 `0x40f988xxx` / `0x40f989xxx`。

**⇒ RTOS 从 `0x40F938020` 进 `0x40F988B90`，走的是「已经被别人初始化好」的那条路径。
真实设备上，是 boot monitor 在跳过来之前把页表和 MMU 都配好了。**

### 因此

- 加内存（`-m 512M` / `1024M`）没有用 —— 219 个唯一地址不变
- 需要的是**在把核放进 RTOS 之前，先建立 `0x1_00000000` → `0x4_00000000` 的映射**

### 下一步方案

在 trampoline 里建一张最小页表：

```
4 KB L1 表（4 KB granule，39-bit VA，512 项）
  项 [4] = 0x4_00000000 | attrs      ; 1 GB block，覆盖 0x1_00000000
  项 [5] = 0x4_40000000 | attrs      ; 覆盖 0x1_40000000
然后  TTBR0_EL2 = 表物理地址
      TCR_EL2   = 39-bit / 4 KB granule
      SCTLR_EL2.M = 1
最后 b 到 RTOS 入口
```

注意核目前在 EL2，所以用的是 `TTBR0_EL2` / `TCR_EL2` / `SCTLR_EL2`，不是 EL1 那一套。

---

## 十四、RTOS 在 MMU 下跑起来了（2026-11-30 最终突破）

### 做法

在 trampoline 里建最小页表并开 MMU：

```
机器模型预建 4 KB L1 表 @ 0x4_0F500000
  项 [4..7]   = 0x4_00000000 + k*1G | 0x405   ; 0x1_xxxxxxxx → 0x4_xxxxxxxx
  项 [16..19] = 0x4_00000000 + k*1G | 0x405   ; 恒等映射（trampoline 自己要在
                                                0x4_0F600xxx 继续跑）

trampoline @ 0x4_0F600000（104 字节）
  mov  x0, #0xFF           ; MAIR_EL2：index 0 = Normal WB
  msr  MAIR_EL2, x0
  mov  x0, #0x3519         ; TCR_EL2：T0SZ=25（39 位 VA）、4 KB 页、
  movk x0, #0x2, lsl #16   ;          IRGN0/OGN0=WB、SH0=inner、PS=40 位
  msr  TCR_EL2, x0
  mov  x0, #0x0
  movk x0, #0xf50, lsl #16
  movk x0, #0x4, lsl #32   ; TTBR0_EL2 = 0x4_0F500000
  msr  TTBR0_EL2, x0
  mrs  x0, SCTLR_EL2
  orr  x0, x0, #1          ; SCTLR_EL2.M = 1
  msr  SCTLR_EL2, x0
  isb
  mrs  x16, MPIDR_EL1
  ubfx x16, x16, #0, #2
  add  x16, x16, #1
  lsl  x16, x16, #16
  mov  x17, #0x0
  movk x17, #0xf70, lsl #16
  movk x17, #0x1, lsl #32  ; 栈 = 0x1_0F700000 + (n+1)*64K
  add  x17, x17, x16
  mov  sp,  x17
  ldr  x16, =0x1_0F938020  ; RTOS 入口的虚拟地址
  br   x16
```

### 踩的坑

| 现象 | 原因 | 修法 |
|---|---|---|
| `Prefetch Abort FAR=0x40f600030 DFSC=0x04` | `TCR_EL2` 的 `T0SZ` 写成 0x25（37）→ VA 只有 27 位 | 改成 0x19（25）→ `TCR_EL2 = 0x23519` |
| MMU 开后 PC 继续取 `0x4_0F60xxxx` 失败 | 只映射了 `0x1_xxx` | 加恒等映射项 16..19 |
| `orr x0, x0, #3` 而不是 `#1` | `ORR` 立即数的 `imms` 编码错 | 用 `0xB2400000`（N=1,imms=0,immr=0）|

### 结果

```
RTOS 在虚拟地址上执行：
  VA 唯一 163 个，范围 0x10f938020 .. 0x10f989cdc
  最热：0x10f938020 / 0x10f988bb0 / 0x10f988d10 / 0x10f9859a0 / 0x10f985a20
```

RTOS 现在真的在跑它自己的代码了。

### 一个权衡

`-m 512M` 让 RTOS 跑得最远（163 个地址，因为它的全局变量在物理 `0x4_17D28F80`），
但它的忙等循环会吃掉 QEMU 单线程 TCG 的时间片，把 Linux 卡在 `cacheinfo`。

`-m 256M`（`run.sh --full` 的默认）下 RTOS 早期就停下来，Linux 反而能完整启动到
`Run /sbin/init`。

**⇒ 两者都是「能跑」，只是共享一个 TCG 线程时不能同时跑满。**
