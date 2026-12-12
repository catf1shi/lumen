# 86 · stage 2c stager 在 S5M2 上验证成功

> 日期：2026-11-30　|　等级：**A**（真机逐项验证）

---

## 一、结论

**S5IIX 的 stage 2c stager 在 S5M2 上逐字节可用，无需任何修改。**

```
stager     0x0820C680  376 字节（从 S5IIX 源码逐字节照抄）
BL         0x0820CC2C  0xFC64 ↔ 0xFE95
邮箱 MB2   0x08400740  （全零，空闲）
窗口       0x0FBC0000  256 KB
计数器     0x084024D0  （0x0000）
```

**三个地址常量在 S5M2 上和 S5IIX 完全一致** —— 所以 stub 可以原样使用。

---

## 二、窗口为什么存在（静态证据）

S5M2 的 RTOS 页表构建代码（`program` 偏移 `0x4C0`，VA `0x40f926320`）：

```asm
40f926320: mov  x0, #0x0
40f926328: mov  x4, #0x707
40f92632c: movk x4, #0x40, lsl #48
40f926330: mov  x3, #0xfbc0000          ; ← 边界就是 0x0FBC0000
40f926338: orr  x2, x0, x4
40f92633c: add  x0, x0, #0x10000
40f926340: cmp  x0, x3
40f926344: str  x2, [x1]

; 然后单独给这 4 个 64 KB 块赋 Normal-cached：
40f926354: mov  x0, #0x723              ; AttrIndx=0 → Normal cached
40f926358: movk x0, #0xfbc, lsl #16     ; 0x0FBC0723
40f926368: str  x0, [x2, #0x7de0]       ; 0x0FBC0000
40f926370: str  x0, [x2, #0x7de8]       ; 0x0FBD0000
40f926378: str  x0, [x2, #0x7df0]       ; 0x0FBE0000
40f926380: str  x0, [x2, #0x7df8]       ; 0x0FBF0000
```

配套的 MMU 配置：

```
MAIR_EL1 = 0x004400FF   （0=Normal cached, 1=Device, 2=Normal uncached）
TCR_EL1  = 0xB0197519   （39 位 VA，64 KB 页）
```

**和 S5IIX 完全一致。**

---

## 三、关键教训：这个窗口必须用 `0x9B` 读，不能用 `0x5C`

> ⚠️ **2026-12-01 复核：本节结论已被 `docs/87` 推翻。**
> 当时"用 `0x5C` 读窗口会打死 dispatcher"的真实原因是**回复读取的超时
> 只给了 60 ms**（`docs/87` 记录的 bug #2），而不是 `0x5C` 不能读这个窗口；
> `0x5C` 和 `0x9B` 寻址同一个 32 位空间，把超时放到 4 s 之后两者都能读。
> 下面内容保留作为历史记录。

曾经用 `0x5C` 读 `0x0FBC0000`，**dispatcher 立即死掉，必须拔电池**。

原因：窗口是 **Normal cached** 映射。S5IIX 的文档原文：

> "with cache maintenance so the **0x9B** service read (which goes through the
> RTOS's **cached** mapping of that window) sees the new data"

`0x9B` 走 RTOS 的 cached 映射；`0x5C` 不走。**用错原语就会打死 dispatcher。**

---

## 四、实测结果（一块 64 KB）

```
① 安装 stager 188 个半字，校验 0/188 不匹配   ✅
② MB2: src=0x4_00200000, total=1, op=1, req=1 ✅
③ 换入 BL → 0xFE95                            ✅
④ 拍一张照片
⑤ MB2: done=1, progress=1, status=0x0000     ✅
   src_done=0x400200000                       ✅
⑥ 窗口前 32 字节：
   1f 8b 08 08 d0 8a 71 69 00 03 49 6d 61 67 65 00
   → gzip 魔数 + "Image" 文件名                ✅
⑦ 还原 BL → 0xFC64                            ✅
```

**⇒ EL3 直读 36 位 DRAM、搬进 32 位窗口、`0x9B` 读回 —— 整条链路在 S5M2 上成立。**

---

## 五、读速与总时间

```
0x9B 实测    约 0.4–0.77 KB/s（和 S5IIX 记录的 770 B/s 一致）
5,625,856 字节 → 约 2–3.5 小时
每轮 256 KB（4 × 64 KB）→ 22 轮 → 22 次快门
```

**读取必须留 ≥2 ms 间隔** —— 0 ms 会在第 500 个半字左右打死 dispatcher。

---

## 六、安全要点

| 项 | 说明 |
|---|---|
| 写入范围 | 只有 stager 半字、BL 半字、MB2 的 src/total/op/req |
| 读 0x5C | **禁止**读取窗口，只允许 `0x9B` |
| 恢复 | BL 还原 `0xFC64`；断电也会清空一切 |
| 震动事故 | 已确认由「写未验证的 SRAM 区」导致，与本方案无关 |

---

## 七、补充实验：`0x5C` 读窗口，与窗口内容无关

窗口里已经搬好 64 KB 数据后，再用 `0x5C` 读同一地址：

```
① BL = 0xFC64                      ✅ 活着
② 0x9B 读窗口 → 1f 8b 08 08 …      ✅ 数据在
③ 0x5C 读 0x0FBC0000 的 1 KB       ❌ 失败
④ BL 半字 → 读不到                  💀 dispatcher 已死
```

**⇒ 结论：`0x5C` 到不了这块 Normal RAM，和里面有没有数据、是不是刚写完缓存无关。**

`docs/52` 说 `0x9B`/`0x9C`/`0x5C` 都寻址同一个 32 位空间 —— 这仍然成立。
差异不在**地址空间**，而在**访问路径**：

```
0x9B  →  能到  →  走 RTOS 的 Normal cached 映射（读回 0x0FBC0000 正常）
0x5C  →  到不了 →  访问触发总线错误，dispatcher 死
```

`0x5C` 在 `0x08200000`（boot monitor SRAM）和 `0x19880000`（USB 寄存器）上都正常，
所以不是 `0x5C` 本身坏了，而是它走的路径覆盖不到 RTOS 的 Normal RAM。

**⇒ 内核 dump 只能走 `0x9B`，实测 0.4–0.77 KB/s，5.6 MB 约 2.5–3.5 小时。**
