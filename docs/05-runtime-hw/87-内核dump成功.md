# 87 · S5M2 内核 dump 成功（stage 2c + 0x5C）

> 日期：2026-11-30　|　等级：**A**（gzip CRC32 全校验通过）

---

## 一、成果

```
artifacts/ram/kernel_gz.bin      5,625,856 字节   gzip 内核
artifacts/ram/kernel_13.8mb.bin 13,834,248 字节   解压后的 ARM64 Image
```

| 项 | 值 |
|---|---|
| gz SHA-256 | `ac734618e42e88516fd6a6304d1a746ce3b90b1d14c11b27a67c75dfd0fbac98` |
| img SHA-256 | `72c20ee98d88b05c3935497224a3baa705ffc3c5f10e7e83221432359744ad4e` |
| 源地址 | `0x4_00200000` |
| 长度 | 5,625,856（`docs/84` 从存储表算出的精确值，一字节不差）|
| 版本 | `Linux 4.19.124 #1 SMP PREEMPT aarch64`，gcc 7.5.0，编译于 2026-01-22 |

**完整性证明：** gzip 尾部 CRC32 = `0x9404E615` = 重新计算的 CRC32，ISIZE = 13,834,248 = 实际解压长度。
CRC32 覆盖全部 13.8 MB 解压数据 —— 任何一个字节错都会失配。

> **复核备注（2026-12-01）**：`kernel_gz.bin` 的后 87 字节是**零填充**
> （dump 窗口比镜像长）。gzip 流真正结束于偏移 `0x55D7A9`，真正的尾部在
> `[0x55D7A9-8, 0x55D7A9)`。用 `tail -c 8` 直接读会读到 8 个 0，
> 别因此误判成"CRC 丢失"。用下面的方式复核：
>
> ```python
> d = zlib.decompressobj(31); out = d.decompress(gz) + d.flush()
> used = len(gz) - len(d.unused_data)          # 0x55D7A9
> # gz[used-8:used] = CRC32 + ISIZE
> ```

---

## 二、方法（S5IIX stage 2c，逐字节照抄）

```
stager     0x0820C680  376 字节（S5IIX 源码原样）
BL         0x0820CC2C  0xFC64 ↔ 0xFE95
邮箱 MB2   0x08400740
窗口       0x0FBC0000  256 KB（RTOS 的 Normal cached 映射）
计数器     0x084024D0
```

**三个地址常量与 S5IIX 完全一致，stager 无需任何修改。**

流程：布置 MB2 → 换入 BL → 拍一张照片（触发 SMC）→ stager 搬 4×64 KB → 还原 BL → `0x5C` 读出。

**22 轮 × 256 KB，读取 480 KB/s，全程约 15 分钟。**

---

## 三、调试过程中修掉的 6 个 bug

| # | 现象 | 原因 | 修复 |
|---|---|---|---|
| 1 | 相机莫名卡死 | `R.READ_DELAY = 0.0` | 改 2 ms（`ram_dump.py` 早有此结论）|
| 2 | `0x5C` 读窗口"打死相机" | 类型字节超时只给 60 ms | 改 4 s + 读最多 8192 |
| 3 | 装 188 个字要 37 分钟 | 把 4 s 超时用在 `0x9B/0x9C` 上 | 分开：`0x9B/0x9C` 250 ms |
| 4 | 读回复丢失 | 拿到 type 后又读了一次 | 去掉多余那次 |
| 5 | 写 stager 偶发失败 | `0x9C` 无重试 | 10 次重试 + 2 ms 节流 |
| 6 | 读 256 KB 到 90% 断 | `read1k` 无重试 | 8 次重试 + 整窗重读 3 轮 |

---

## 四、`0x5C` vs `0x9B` 的最终答案

`docs/86` 里「`0x5C` 读窗口必死」的结论**是错的**，那是 bug #2 造成的假象。

**真相：**
- `0x5C` 和 `0x9B` 都寻址同一个 32 位空间（`docs/52` 正确）
- 窗口 `0x0FBC0000` 是 Normal cached 映射，两者都能读
- `0x5C` 速率约 480–537 KB/s（本次 480，`docs/66/67/68/72` 记的是 537，同一量级），`0x9B` 约 0.77 KB/s
- **`0x5C` 的类型字节和回复都需要 4 秒超时** —— 这是唯一的关键差异

---

## 五、模拟器进展（**已被 `docs/96` 取代，仅存档**）

> 2026-12-01 复核：本节写的是当时的中间状态。现在内核已经完整启动到
> `/sbin/init`，RTOS 三核同时运行，`--camera` 一条命令就能起全套；
> 进度与当前卡点见 `docs/96-交接文档.md`。

修掉两个机器模型 bug 后，真实内核已经在 QEMU 里跑起来：

| bug | 现象 | 修复 |
|---|---|---|
| PPI 接线 | `assert(irq >= GIC_NR_SGIS)` | GPIO 编号用 `16 + PPI号` |
| `-m` 限制 | 拒绝超过 160 MiB | 放宽到 1 GiB（DTB 的 160 MiB 与内核行为不符）|

**当前状态：内核启动到 `paging_init` → `map_kernel_segment` → `__create_pgd_mapping` 里
`arch/arm64/mm/mmu.c:244` 的 `BUG()`（重复映射）。**

已确认能工作到：
```
Booting Linux on physical CPU 0x0 [0x410fd034]
Linux version 4.19.124 ... #1 SMP Thu Jan 22 11:25:10 JST 2026
Machine model: Socionext pvc04v MC8223
earlycon: mlb_usio0 at MMIO 0xe700070
```

**剩余问题：物理内存布局与内核期望的不一致**（崩溃地址随 `-m` 线性移动，
`0x4_1387F000` 超出 RAM 末尾 `0x4_13700000`）。下一步需要核对 `memstart_addr`
与 `swapper_pg_dir` 的预置映射。
