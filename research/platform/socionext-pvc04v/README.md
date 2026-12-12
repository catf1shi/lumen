# 相机平台源码（官方 GPL 发布，DC-S5M2 Ver2）

来源：<https://ospo.panasonic.com/oss/source/dsc/DC-S5M2_Ver2/>（2026-11-28 实测可下载）

| 包 | 大小 | 用途 |
|---|---|---|
| `u-boot-v2019.07.tar.gz` | 18 MB | MMU 内存映射、启动链 |
| `linux-4.19.124.tar.gz` | 158 MB | 设备树、pvc 私有驱动 |
| `FreeRTOS.tar.gz` | 65 MB | **上游通用版**（不含相机业务代码）|
| `copyright.tar.gz` | — | 许可证清单 |

本目录只收录**与相机直接相关**的小文件（大包在 `firmware/ospo/`，已 gitignore）：

```
pvc04v-MC8223X.dts / .dtsi   相机设备树（内存、外设、IPCU、USB）
pvc04v-MC8223X-rtos.h        双核共享内存布局（关键！）
pvc04v-MC8223X-gpio.h        GPIO 定义
pvc04v_MC8223X_defconfig     内核配置
drivers/pvc/                 松下私有 buffer 驱动
```

## 一、DRAM 映射（u-boot `arch/arm/mach-milbeaut/milbeaut.c`）

```c
static struct mm_region sc2006a_mem_map[] = {
#if 0   /* 低端 0x0-0x0C000000 被关掉：访问即 fault！ */
#endif
    { .virt = 0x0c000000, .phys = 0x0c000000, .size = 0x3f400000, DEVICE },
    { .virt = 0x400000000, .phys = 0x400000000, .size = 0x100000000, NORMAL }, // 4 GB
};
```

| 事实 | 值 |
|---|---|
| DRAM 物理范围 | `0x4_00000000` – `0x5_00000000`（**4 GB**）|
| 低端 `0x0`–`0x0C000000` | **未映射** ⇒ 读到就 fault（解释了我们 `idx 0x38800` 的挂死）|
| 设备区 | `0x0C000000` – `0x4B400000` |

## 二、Linux 视角（`pvc04v-MC8223X.dts`）

```dts
memory@4,03700000 { reg = <4 0x03700000 0 0xA000000>; };   // 160 MB @ 0x4_03700000

bootargs = "rdinit=/sbin/finit root=/dev/mtdblock0 \
  slram=slram0,0x4012A0000,+0x00400000,\
        slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr console=null";
```

## 三、双核共享内存（`pvc04v-MC8223X-rtos.h`）

```
SHMEM_TOP = 0x4_AC000000（512 B 描述符）
  +0x08 IPCU buffer 地址 / +0x10 大小
  +0x18 IPCU sync  地址 / +0x20 大小
  +0x28 视频缓冲区  地址 / +0x30 大小
  +0x38 音频缓冲区  地址 / +0x40 大小
```

## 四、映射到服务模式 `0x75` 索引（`idx = 低32位地址 ÷ 2`）

| 区域 | 物理地址 | 索引 | 期望内容 |
|---|---|---|---|
| `slram0` rootfs | `0x4_012A_0000` | **`0x00950000`** | `hsqs`（squashfs 明文）|
| `slram1` | `0x4_016A_0000` | `0x00B50000` | 共享 RAM |
| Linux 内存起点 | `0x4_0370_0000` | `0x01B80000` | ✅ 实测可读（`0xE380`）|
| 共享内存描述符 | `0x4_AC_0000` | **`0x56000000`** | 音频/视频缓冲区地址 |

⚠️ 索引是 32 位：`idx ≥ 0x80000000` 会回绕（实测 `0x81B80000` 与 `0x01B80000` 同值）。

## 五、复现下载

```bash
BASE=https://ospo.panasonic.com/oss/source/dsc/DC-S5M2_Ver2
curl -O $BASE/u-boot-v2019.07.tar.gz
curl -O $BASE/linux-4.19.124.tar.gz
```

（模型页：<https://ospo.panasonic.com/oss/dsc/DC-S5M2%28Ver2%29.html>）

## 六、本地已下载（2026-11-28）

```
firmware/ospo/            49 个官方源码包，903 MB（gitignore）
external/                 克隆的第三方研究仓库（gitignore）
  lumix-fullframe-reverse/     2.3 MB  S5M2X/S5M2 静态逆向
  lumix-firmware-research/      27 MB  GM1/GX9 解密与 dispatcher 表
  lumix-s1m2-research/         966 MB  S1M2 资源（含固件样本）
  s5-unlocker/                 344 KB  DC-S5 免密钥改机实现
  Lumix_Tool/                   11 MB  DC-S5 服务协议与音效方案
```

重下：`bash tools/fetch_ospo.sh`
