# 37 · 官方内存地图 × 首次"有依据"的 RAM 读取

> 建立日期：2026-11-28　|　证据等级：**A**（官方 GPL 源码 + 真机读取）
> 前置：docs/35（USB FWUP 逆向）、docs/27（服务模式读原语）、platform/socionext-pvc04v/（官方源码）

---

## 一、官方内存地图（三个独立来源互相印证）

### 1.1 u-boot 的 MMU 表

`arch/arm/mach-milbeaut/milbeaut.c`：

```c
static struct mm_region sc2006a_mem_map[] = {
#if 0   /* 低端 0x0–0x0C000000 被整段关闭：访问即 fault */
#endif
    { .virt = 0x0c000000, .phys = 0x0c000000, .size = 0x3f400000, DEVICE },
    { .virt = 0x400000000, .phys = 0x400000000, .size = 0x100000000, NORMAL },  // 4 GB DRAM
};
```

### 1.2 DTS 的 bootargs

```dts
memory@4,03700000 { reg = <4 0x03700000 0 0xA000000>; };          // 160 MB
bootargs = "… slram=slram0,0x4012A0000,+0x00400000,\
                     slram1,0x4016A0000,+0x02060000 … console=null";
```

### 1.3 双核共享内存描述符（`pvc04v-MC8223X-rtos.h`）

```
SHMEM_TOP = 0x4_AC000000（512 B）
```

**真机读出的实际内容**（2026-11-28）：

| 描述符字段 | 值 | 含义 |
|---|---|---|
| +0x08 | `0x4_ac100000` | IPCU 缓冲区地址 |
| +0x10 | `0x000c0000`（768 KB）| IPCU 缓冲大小 |
| +0x18 | `0x4_ac1c0000` | IPCU 同步地址 |
| +0x20 | `0x60`（96 B）| 同步区大小 |
| +0x28 | `0x4_c27e0000` | **视频缓冲区** |
| +0x30 | `0x0b400000`（180 MB）| 视频缓冲大小 |
| +0x38 | **`0x4_acf08000`** | **音频缓冲区** |
| +0x40 | `0x00180000`（1.5 MB）| 音频缓冲大小 |

## 二、`0x75` 索引换算与验证

```
物理地址 = 0x4_00000000 + (2 × index mod 2^32)
```

| 目标 | 物理地址 | 索引 | 实读值 | 判定 |
|---|---|---|---|---|
| Linux 内存起点 | `0x4_0370_0000` | `0x01B80000` | `0xE380` | ✅ 与 docs/27 一致 |
| **slram0（rootfs）** | **`0x4_012A_0000`** | **`0x00950000`** | **`0x7368`** | ✅ **`"hs"` = squashfs 魔数** |
| slram1 | `0x4_016A_0000` | `0x00B50000` | `0x7368` | ✅ 同为 squashfs |
| 共享内存描述符 | `0x4_AC00_0000` | `0x56000000` | `0x0004`（后随 64 位地址）| ✅ |

**⇒ 基址 `0x4_00000000` 首次被独立证实**（不再是假设）。

## 三、rootfs 是明文 squashfs

读 `idx 0x00950000` 起 256 B，解析超级块：

```
magic       = "hsqs"
inodes      = 982
block_size  = 131072 (128 KB)
bytes_used  = 3,541,669  (3.5 MB)
version     = 4.0
compression = 3
```

⇒ **整份 Linux rootfs 在 RAM 里是明文**，可直接 dump（3.5 MB，按 680 B/s 约 86 分钟，
用 `tools/ram_read.py dump … --resume` 可断点续读）。

## 四、对既有目标的意义

| 目标 | 之前 | 现在 |
|---|---|---|
| 确认 `0x75` 基址 | 假设 `0x4_00000000` | ✅ **实测确认** |
| 解释"撞洞挂死" | 现象 | ✅ 根因：`0x0–0x0C000000` 在 u-boot MMU 里被 `#if 0` 关掉 |
| 找音效数据 | 无方向 | 🟡 拿到**音频 DMA 缓冲区** `0x4_acf08000`（1.5 MB），但空闲时全零——它是播放缓冲，不是音效表 |
| 拿明文固件 | 无方向 | ✅ **rootfs 明文可 dump** |
| 改机 | 缺写原语 | ❌ 仍缺（本轮全是读）|

## 五、下一步

1. **dump rootfs 元数据**（前 64 KB）→ 列出文件树，找与固件更新/服务模式相关的程序；
2. 音频缓冲区若在播放时有内容，可反推音效数据格式（需触发播放）；
3. 仍要解决的问题：**DRAM 写**。目前所有写命令（`0x9C`/`0x34`/`0x4A`/`0x5D`/`0x5E`/`0x71/72/76`）均已实测无效或仅限 32 位。

## 六、复现

```bash
# 读 squashfs 头
python3 tools/ram_read.py dump 0x00950000 128 --out artifacts/ram/rootfs_head.bin
# 读共享内存描述符
python3 tools/ram_read.py dump 0x56000000 64 --out artifacts/ram/shmem_desc.bin
# 后台 dump 元数据（可断点续读）
python3 tools/ram_read.py dump 0x00950000 32768 --out artifacts/ram/rootfs_meta.bin
```

产物已入库：`artifacts/ram/rootfs_head.bin`、`shmem_desc.bin`。
