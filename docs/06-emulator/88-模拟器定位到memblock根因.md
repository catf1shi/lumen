# 88 · 模拟器：内核启动失败根因锁定为 `memblock.current_limit == 0`

> 日期：2026-11-30　|　等级：**A**（真内核 + QEMU monitor 实测）

---

## 一、进展

修正两个机器模型 bug 后，**真实内核已经在 QEMU 里跑到 `paging_init`**：

```
Booting Linux on physical CPU 0x0 [0x410fd034]
Linux version 4.19.124 ... #1 SMP Thu Jan 22 11:25:10 JST 2026
Machine model: Socionext pvc04v MC8223
earlycon: mlb_usio0 at MMIO 0xe700070
cma: Reserved 16 MiB at 0x412800000
```

---

## 二、精确定位的 BUG

oops 里的 `Code: d5033a9f d5033fdf f9400260 37080060 (d4210000)`
在镜像里**唯一命中**文件偏移 `0x162C4`，反汇编：

```asm
ffffff80080962b4:  ldr   x0, [x29, #0xa0]   ; early_pgtable_alloc
ffffff80080962b8:  blr   x0                  ; 分配一页页表
ffffff80080962bc:  orr   x0, x0, #0x3        ; | 0b11
ffffff80080962c0:  str   x0, [x19]           ; 写进 pgd
ffffff80080962c4:  dsb   ishst
ffffff80080962c8:  isb
ffffff80080962cc:  ldr   x0, [x19]           ; 读回
ffffff80080962d0:  tbnz  w0, #0x1, ...
ffffff80080962d4:  brk   #0x800          ←   ; BUG_ON(!(pgd_val & PTE_TABLE_BIT))
```

**语义：刚写进去的页表描述符，读回来 bit 1 是 0。**

---

## 三、把 BUG 改成 nop，暴露真正原因

把 `0x162D4` 的 `brk #0x800` 改成 `nop` 后：

```
Kernel panic - not syncing: ERROR: Failed to allocate 0x0000000000001000 bytes below 0x0
CPU: 0 PID: 0 Comm: swapper Not tainted 4.19.124 #1
 memblock_alloc_base+0x28/0x30
 memblock_alloc+0x10/0x18
 early_pgtable_alloc+0x18/0xb4
 __create_pgd_mapping+0x98/0x4e8
 map_kernel_segment+0x74/0xa8
 paging_init+0xf4/0x7a0
 setup_arch+0x1b0/0x518
 start_kernel+0x84/0x3f4
```

**⇒ `memblock_alloc_base(size, align, 0)`：**
4.19 里 `MEMBLOCK_ALLOC_ACCESSIBLE == 0`，所以 `end = memblock.current_limit`。
报错写「below 0x0」⇒ **`memblock.current_limit == 0`**。

**⇒ 分配器认为可用内存上限是 0，所以一页页表都分不出来。**

补充证据：用 monitor 的 `gva2gpa` 翻译那个 fixmap 槽
`0xffffffbefe638000` 得到 `gpa: 0x41387f000` —— 在 RAM 末尾 `0x413700000` 之外，
正好解释「写进去读回来 bit 1 是 0」。

---

## 四、下一步

`memblock.current_limit` 由 `arm64_memblock_init()` 里的
`memblock_set_current_limit(arm64_dma_phys_limit)` 设置。
需要确认 `arm64_dma_phys_limit` 为什么是 0（与 `CONFIG_ZONE_DMA`、
`dma-ranges`、以及 `zone_sizes_init` 的调用顺序有关）。

可选路径：
1. 给 DTB 补 `dma-ranges` / `linux,dma-default`，让 `arm64_dma_phys_limit` 有合理值
2. 在模拟器侧把内核镜像里的 `memblock_set_current_limit(0)` 调用点定位出来做实验
3. 换 `-m` 大小 / 换内存基址做对照实验

---

## 五、已修正的机器模型 bug

| bug | 现象 | 修复 |
|---|---|---|
| PPI 接线 | `assert(irq >= GIC_NR_SGIS)` | GPIO 编号用 `16 + PPI号`（`GIC_NR_SGIS`）|
| `-m` 限制 | 拒绝超过 160 MiB，而内核行为与 DTB 的 160 MiB 不符 | 放宽到 1 GiB 并告警 |
