# 25 · 官方 GPL u-boot 树本地编译实证

> 建立日期：2026-11-27
> 触发：问「能编译吗」
> **证据等级声明**
> * ✅ **实测**：本机（Debian 12 / x86_64 / GCC 12.2.0）从空目录完整跑通两遍（一次手工、一次用脚本从零复跑），产物与符号均已核。
> * 🟡 **推理**：§五 关于「loader1 里必然是压缩载荷」的推断。
> * ❌ **未知**：编出来的镜像与相机内实际镜像是否**逐字节同构**（缺 loader1 明文，无法比对）。

---

## 一、一句话结论

**能。** 官方 `u-boot-v2019.07.tar.gz`（18 MB，解包 125 MB / 15,224 文件）在本机完整编译通过，
产物 `u-boot.bin` = **306,631 B**，`u-boot` = **ELF 64-bit ARM aarch64**，版本串
`vendor=socionext / soc=milbeaut / default-arm-milbeaut-sc2006a-evb`。

复现：`bash tools/build_uboot.sh`

---

## 二、命令（照着敲就能过）

```bash
sudo apt-get install -y gcc-aarch64-linux-gnu bison flex libssl-dev swig python3-dev bc

tar -xzf firmware/ospo/u-boot-v2019.07.tar.gz -C /tmp/ub && cd /tmp/ub/u-boot

# 厂商改过的 GNUmakefile 靠这三个变量拼 defconfig 名，缺了直接报错
export PVCPF_MTYPE=pvc04v PVCPF_SUBMODEL=MC8223X PVCPF_HW_VERSION=
export PVCPF_LINARO_CROSS_COMPILE=aarch64-linux-gnu-

make -f Makefile pvc04v_MC8223X_defconfig
make -f Makefile ARCH=arm CROSS_COMPILE=aarch64-linux-gnu- -j$(nproc)
```

---

## 三、三个坑（都已写进脚本自动处理）

| # | 现象 | 原因 | 解法 |
|---|---|---|---|
| 1 | `GNUmakefile:17: *** recipe commences before first target. Stop.` | 松下把顶层 `GNUmakefile` 改成用 `PVCPF_MTYPE/PVCPF_SUBMODEL/PVCPF_HW_VERSION` 拼 defconfig 名（`pvc04v_$(...)defconfig`），缺变量时 `$(error …)` 在 recipe 前触发 | 导出那三个变量（`HW_VERSION` 留空即得 `pvc04v_MC8223X_defconfig`） |
| 2 | `multiple definition of 'yylloc'`（`scripts/dtc`） | GCC ≥ 10 默认 `-fno-common`，自带 dtc 的 lexer/parser 各定义一份全局 | 给两个 host 目标加 `-fcommon`。**必须 `+=`，不能 `:=`** —— 用 `:=` 会覆盖原有的 `-I$(src) -I$(src)/libfdt`，接着报 `libfdt_env.h: No such file or directory` |
| 3 | 用 `arm-linux-gnueabihf-` 编不过 | defconfig 写 `CONFIG_ARM=y`，但 SoC Kconfig 同时选中 **`CONFIG_ARM64=y` + `ARM64_SUPPORT_AARCH32`** ⇒ 实际是 **aarch64** 构建（A53 跑 64 位） | 用 `aarch64-linux-gnu-` |

非致命：`/bin/sh: 1: bc: not found`（体积检查脚本用，不影响产物）。

---

## 四、产物事实

| 项 | 值 |
|---|---|
| `u-boot`（ELF，含 debug） | 2,288,664 B，**ELF 64-bit LSB, ARM aarch64**，未 strip |
| `u-boot.bin` / `u-boot-dtb.bin` | **306,631 B** |
| `u-boot-nodtb.bin` | 303,920 B |
| 链接基址 | `CONFIG_SYS_TEXT_BASE = 0x400180000` |
| 符号样例 | `mmc_initialize` @ `0x40019ba9c`、`do_fat_fsload` @ `0x40018332c`、`sc2006a_mem_map` @ `0x4001be520` |
| 二进制内确认存在的命令串 | `bootcmd=unzip 0x400200000 0x403700000; booti 0x403700000 - 0x401290000`、`legacyboot=fatload mmc 0 $kernel_addr_r KERNEL.BIN && …`、`distro_bootcmd=for target in ${boot_targets}; do run bootcmd_${target}; done`、`boot_extlinux=sysboot …` |
| 关键宏 | `CONFIG_BOOTDELAY=-2`、`CONFIG_BOOTCOMMAND` 为编译期常量、**无任何 `CONFIG_ENV_IS_IN_*`** |

⇒ **docs/14 的三条结论在「自己编译出来的镜像」上再次复现**：卡启动命令（`legacyboot`/`distro_bootcmd`/`extlinux`）
**确实被编进了镜像**，但 `bootcmd` 是写死的常量、`BOOTDELAY=-2` 不给 console、且没有环境变量存储后端
⇒ 没有任何「改个变量就能开卡自启」的入口。

---

## 五、新推断：loader1 里装不下未压缩的这份 u-boot 🟡

| 事实 | 数值 |
|---|---|
| `u-boot.bin`（压缩前的裸镜像） | 306,631 B |
| `loader1` 分区 | **131,072 B** |
| 差值 | **+175,559 B（超出 133.9%）** |

所以只有三种可能，必须用 loader1 明文判死：

| 假设 | 判别方法（拿到 loader1 明文后 1 分钟） |
|---|---|
| **A. loader1 里是压缩的 u-boot** | 看主体首字节：gzip `1f 8b` / LZMA `5d 00 00` / zstd `28 b5 2f fd` / lz4 `04 22 4d 18` |
| B. u-boot 不在 loader1，而在别处（如 `program` 或 boot 分区） | 找 ARM 异常向量表 / ELF 头 / 上述字符串 |
| C. 相机内那份 u-boot 与本 GPL 树的配置差异很大（裁剪过） | 若首字节就是裸 ARM 代码，则比对本树同偏移字节 |

**这条推断的价值**：`loader1` 只有 128 KB，而官方树默认编出 306 KB，说明「改 loader1 塞自制 u-boot」
即便过了签名，还多一道**体积/压缩格式**的坎。docs/19 P1/P2 的成本评估里应加上这一项。

---

## 六、编译成功买到了什么 / 买不到什么

| ✅ 买到 | ❌ 买不到 |
|---|---|
| 确认 GPL 树**完整可构建**（不是残缺快照） | 相机内**实际**镜像的逐字节同构（缺 loader1 明文） |
| 真实符号表（`u-boot.sym` 119,673 B）→ 可用于 `tools/emu_fwarm.py` 的函数级仿真定位 | 任何**录像/编码**相关能力 —— 那些在**主核 RTOS**（`program` 分区 46.9 MB），u-boot 里没有 |
| 独立复核 docs/14 的每一条源码结论（这次是在**产物**上复核，不只是源码） | 绕过 ECDSA 签名：改 loader1 仍要私钥 |
| 一份可复现构建脚本 `tools/build_uboot.sh`（含三个坑） | 卡自启的入口（`BOOTCOMMAND`/`BOOTDELAY`/无 env，三闸全关） |

---

## 七、来源

| 类型 | 位置 |
|---|---|
| 源码 | `firmware/ospo/u-boot-v2019.07.tar.gz`（18 MB，Panasonic 2020-10-06/10-19 修改） |
| 复现脚本 | `tools/build_uboot.sh` |
| 相关文档 | [14](14-SD卡加载路径源码证据.md)（源码结论）、[16](../06-emulator/16-QEMU与函数级仿真可行性.md)（SoC/仿真）、[19](19-SD卡启动六条件分解.md)（C1–C6）、[02](02-固件格式与加密.md)（容器与加密） |
