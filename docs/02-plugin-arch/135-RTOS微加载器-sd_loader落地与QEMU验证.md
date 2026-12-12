# 135 · RTOS 微加载器 `sd_loader` 落地与 QEMU 验证

> **状态**：**P0–P2 完成（AGENTS.md 四道 QEMU 验证门全通过：官方安装器刷入 + `nand_boot_guard` + 冷启动 A2/4K60/LMOD 六组矩阵 + 截图自证）**；P3 真机待用户确认　|　**日期**：2026-12-08（二次审查修复并闭环）
> **目标机型与基线**：Panasonic LUMIX DC-S5M2 V3.7（`MC8223`，`0x0374`）
> **上游设计**：[docs/134](134-RTOS微加载器-SD卡LMOD热加载方案设计.md)（方案 A）
> **关联**：[docs/133](../01-specs/133-固件可用空间账本与rfs2安全扩容规范.md)、[docs/130](../03-features/130-融合固件-CineLikeA2与MP4Lite4K60.md)、[mods/README.md](../../mods/README.md)

---

## 0. 一句话结论

向 `06_compress_pr` 一次性写入 **1 条分支指令 + 3.7 KiB（3,808 B）代码 + 一个清零的状态区**，
相机每次**成功挂载 SD 卡槽 1** 后（未按住 `Playback` 安全键时）都会从卡上读 `/LUMIX/AUTO.LMD`、校验 64 B 头与 CRC32、
拷进 `06` 的 4 KiB 勘误空洞、刷 I-cache 并调用 `mod_main()`。
**同一条安装器刷出的 NAND、只换卡上的模块文件，模块行为与写卡日志就变**（QEMU 实测 tag 从 `0xA1B2C3D4` + `HELLO.LMOD OK\n` 变为
`0x5E5F6061` + `HELLO2.LMOD OK\n`）；无卡 / 无文件 / CRC 坏 / 模块自报失败 / 按住 `Playback` 安全键都**不影响相机正常进菜单与取景器**。

---

## 1. P0 前置逆向结论（与 docs/134 §8 的对应）

### 1.1 DFS API（全部 `[PROVEN]`，静态交叉引用 + QEMU 实跑双证）

| 语义 | VA | 参数 | 返回 |
|---|---|---|---|
| `DFS_GetMountHandle` | `0x11CF342C0` | `w0 = drive`（**0 = A: / 卡槽 1**），`x1 = &handle(u64)` | `w0` 低 16 位状态，0 成功 |
| `DFS_Open` | `0x11CF325D0` | `x0 = M`，`x1 = &F`，`x2 = path`，`w3 = access`，`w4 = disposition`，`x5 = 0` | 同上 |
| `DFS_Read` | `0x11CF32880` | `x0 = F`，`x1 = dst`，`w2 = len`，`x3 = &got`，`w4 = 0`，`x5 = 0` | 同上 |
| `DFS_Close` | `0x11CF32750` | `x0 = F`，`x1 = 0` | 同上 |
| `DFS_GetSize` | `0x11CF33E90` | `x0 = F`，`x1 = &size(u64)` | 同上 |

- 读已有文件用 `(access, disposition) = (0, 2)`；路径是**以 `\` 开头的卷内路径**，盘符不进路径。
- 证据：`avio_g711` 测试工具（`0x3CD690..0x3CD7F4`）完整演示 mount→open→read→write→close；
  升级器（`0x97Axxx`）用同样的 opcode 序列。逐条反汇编见 `work/codex-lmod/DELIVERABLE.md`。

### 1.2 两条**推翻设计假设**的新事实（P0 的最大收获）

1. **DFS 路径只接受 8.3 文件名**。`\LUMIX\AUTO.LMOD`（4 字符扩展名）在 `DFS_Open` 处直接
   返回 **`0xA402`（路径语法错误）**，与文件是否存在无关；把同一个文件改名成
   `AUTO.LMD` 后立刻 `rc = 0`。所以卡上文件名是 **`/LUMIX/AUTO.LMD`**，
   `.LMOD` 只作为文件格式名（头里 magic 仍是 `LMOD`）。代码里保留
   `\LUMIX\AUTO.LMOD` 作为**次选路径**，未来 FS 若支持 4 字符扩展名即可直接生效。
2. **不能在 DFS 自己的函数里调 DFS**。最初按 docs/134 把钩子放在 `DFS_GetMountHandle`
   入口，并在钩子里再次调用 `DFS_GetMountHandle`：调用方持有 DFS 锁 ⇒ **互等死锁**，
   表现为另一个线程在超时断言处 `b .` 自旋。QEMU 实测（GDB 单步 + PC 采样）确认后改为
   在「挂载返回之后」挂钩。

### 1.3 挂钩点（`[PROVEN]`，QEMU 实测）

**`06+0x41E2A4`**：紧跟在挂载调用 `bl 0x11CF346A0`（`DFS Mount`，opcode `0x29`）之后的
那条指令 `and w3, w0, #0xffff`（编码 `0x12003C03`）。

| 性质 | 实测值 |
|---|---|
| 触发时机 | 卷挂载调用**返回之后**，`w0` = 挂载状态（`0` = 成功） |
| 频率 | 每次成功挂载 **1 次**（冷启动带卡：约 34.6 s；拔插卡会再次触发） |
| 上下文 | 挂载线程，普通 EL1h，**DFS 锁已释放**（`GetMountHandle`→`Open`→`Read` 全部一次通过） |

同一函数的另一处挂载调用在 `06+0x41DCBC` 之后，本次未使用（保留为备选）。

---

## 2. 实现

### 2.1 内存布局（写死在代码与自检里）

| 区域 | 06 偏移 | 大小 | 用途 |
|---|---|---|---|
| 挂钩 | `0x41E2A4` | 4 B | `b 0x11CBAA040`（原 `and w3, w0, #0xffff`） |
| 加载器代码洞 | `0x174040` | 4032 B（实用 **3808 B**，余 224 B） | 勘误跳板页零区，入口固定 |
| 状态/栈/缓冲/模块数据 | `0x21A7550` | `0x17000`（92 KiB） | 打包时整段清零；运行时填充 |
| 模块槽 0..3 | `0x1690B0` / `0x1801A0` / `0x1A7170` / `0x1E40C0` | 3920 / 3680 / 3728 / 3904 B | 模块代码，运行时写入 |

与 `cinelike_a2`（`0x818000` 页、`0x21ED360+`）和 `mp4lite_4k60`（`0x550108`）**零字节重叠**，
`mods/registry.py` 的 `compose_mods()` 与 `verify_static()` 双向断言。

状态块字段（host 可从 PA 直接读）：

```
+0x0000 magic 'LDST'   +0x0004 ver      +0x0008 done      +0x000c busy
+0x0010 calls          +0x0014 attempts +0x0018 last_rc   +0x001c flags
+0x0020 loaded_count   +0x0024 rollback +0x0028 mod_tag   +0x002c load_size
+0x0030 log[240]       +0x0130 rollback[32]×24B
+0x1000 sentinel[16]   +0x1100 lmod_api
```
`last_rc`：`0` OK、`1` 无介质、`2` 无模块文件、`3` 打开失败、`4` 尺寸/读失败、`5` 头校验失败、
`6` CRC32 失败、`7` 模块返回非 0、`8` 槽位占用、`10` 按住安全键跳过。

### 2.2 挂在 `0x41E2A4` 的入口时序

```
b <cave>              ; 替换 and w3, w0, #0xffff
cave:
  保存 x0..x18 / x29 / x30 → 传 (w0 & 0xffff, w20=drive) → 切到专用栈 (0x11EBE3550) → bl lmod_try_load
  恢复全部寄存器 → and w3, w0, #0xffff → br 0x11CE542A8
```
`x0..x18`、`x29`、`x30` 全程原样保存/恢复（跳转使用临时寄存器 `x16`），对原函数完全透明。
`lmod_try_load(u32 mount_rc, u32 drive)`：仅处理 `drive == 0`（卡槽 1）；`(mount_rc & 0xffff) != 0` ⇒ 记 `last_rc=1` 返回；
若按下物理 `Playback` 安全键（`0x0D15101C` bit 7 active low 且寄存器值非 0）⇒ 记 `last_rc=10`、`flags |= 0x10000`、`done=1` 直接跳过；
否则 `GetMountHandle(0)` → `Open("\LUMIX\AUTO.LMD")` → `GetSize` → `Read` →
头/CRC/flags(`LMOD_FLAG_AUTO_RUN`) 校验 → 拷贝 → 零 `.bss` → `dc cvau` + `ic ialluis` → `mod_main(&lmod_api)`；
返回非 0 时 `rollback_all()` 并将回滚条数写入 `flags & 0xff`。

> **代码审计修复记录（2026-12-08 二次复查）**：
> 1. **修复致命汇编跳转与栈地址错位**：初版 `loader.c` 把返回地址 `BASE06 + 0x41E2A8 = 0x11CE542A8` 错算并拆成 `0x1E53A3AA8`、把栈顶 `0x11EBE3550` 错写成 `0x1EBE13550`；现已改用预处理宏算式生成正确地址，并在 `mods/sd_loader/__init__.py::decode_entry_targets()` 通过 Capstone 反汇编做静态回归强断言；
> 2. **补全寄存器现场**：初版只保存 `x0..x5/x29/x30`，现已保存全部 `x0..x18/x29/x30`；
> 3. **收紧写护栏**：`guarded_target()` 将目标限定在缓存 4 GiB DRAM `[0x1_0000_0000, 0x2_0000_0000)` 并做区间重叠判断，堵死跨边界写入 `eep`（`0x10F810000..0x10F9163FF`）及 `0x4_0000_0000+` 非缓存别名绕过；
> 4. **补齐 DFS 16 位掩码、驱动器过滤、写文件与安全键**：全部 DFS 返回值按 `& 0xffff` 判定；仅在 `drive == 0` 时加载；实现 `api_file_write()`（验证写出 `/LUMIX/LOADER.LOG`）与 `api_get_gpio_keys()`。

### 2.3 卡的文件系统：FAT32 还是 exFAT？（64 GiB SDXC 实测闭环）

**结论：FAT32 与 64 GiB SDXC exFAT 均已在 QEMU 完成端到端读写闭环；跨格式最稳写法仍是 8.3 大写 `/LUMIX/AUTO.LMD`。**

1. **RTOS 的 FAT 层确实支持 exFAT**：`06_compress_pr` 含 `EXFAT / FAT12 / FAT16 / FAT32`（`06+0x1D350C8..0x1D35118`）。
2. **8.3 与 `.LMOD` 扩展名实测差异**：
   - 在 **FAT32** 上，`\LUMIX\AUTO.LMOD`（4 字符扩展名）被路径解析器拒绝并返回 `0xA402`；
   - 在 **64 GiB SDXC exFAT** 上实测：仅放 `/LUMIX/AUTO.LMOD` 时，候选 1 命中（`flags=0x00000100`、`last_rc=0`）且成功加载并写出 `/LUMIX/LOADER.LOG`（说明 exFAT 后端走长文件名查找）。但为统一兼容 FAT32 与 exFAT，主路径仍固定 **`/LUMIX/AUTO.LMD`**（候选顺序：`\LUMIX\AUTO.LMD` → `\LUMIX\AUTO.LMOD` → `\AUTO.LMD`）。
3. **原厂 exFAT Up-case Table 加载器 16 位偏移限制（新发现）**：
   - 反汇编 `06+0x6c96d0..0x6c99f0` 证实，原厂 exFAT Up-case Table 校验函数用 16 位变量追踪字节偏移（`06+0x6c98fc`: `and w25, w25, #0xffff`）。若表长 ≥ 64 KiB（如未压缩 128 KiB BMP 全表）会回绕死循环；真机标准格式化与 `tools/exfat_image.py` 使用标准 `0xFFFF` 游程压缩 Up-case Table（260 B << 64 KiB），64 GiB SDXC 即可一次挂载成功。
4. **4 GiB exFAT vs 64 GiB SDXC exFAT 对照**：
   - 4 GiB 小卡格式化为 exFAT 时，VBR 后即被固件拒绝（`last_rc=1`）；64 GiB SDXC（`cluster_size=128 KiB`）挂载、加载与 `DFS_Write` 写卡全部正常。
5. **QEMU 64 GiB SDXC exFAT 实测已闭环**（`tools/exfat_image.py` 生成稀疏 64 GiB 镜像，详见 §3.3 ③）；仅真机物理实体卡（128 GB）留待 P3 真机阶段复核。
6. 失败是安全的：无论介质或文件名不匹配，只会置 `last_rc=1/2/3`、`done=1`，相机照常进菜单。

### 2.4 宿主接口 `lmod_api`（v1）

`api_ver=1`、`fw_ver=0x0374`、`scratch_va/size`（52 KiB）、
`patch_u32` / `patch_bytes` / `rollback_all` / `flush_icache` /
`file_read` / `file_write`（使用原厂 `DFS_Open(access=1, disp=1)` + `DFS_Write`）/ `log_line` / `get_gpio_keys`（读 `0x0D15101C`/`0x0D151030`）。

写入护栏（逐条实现并测试）：
- `va` 必须 4 B 对齐、`len in 1..8`，且 `[va, va+len)` 完全落在 `[0x1_0000_0000, 0x2_0000_0000)`（拒绝低地址外设与 `0x4_0000_0000+` 非缓存别名）⇒ `-1`；
- `[va, va+len)` 与 `0x1_0F81_0000..0x1_0F91_63FF`（设置区内存副本）有任意字节重叠 ⇒ `-1`（`fail_mod.c` 实测返回 `0xffffffff`）；
- 锚点不符 ⇒ `-2`，**不写**；回滚表满（32 条）⇒ `-3`；
- 成功写入前记录 `(va, len, 原字节)`，`rollback_all()` 逆序还原并刷 I-cache，且 `lmod_try_load` 在模块返回非 0 时把回滚条数写入 `state.flags & 0xff`。

### 2.5 工具与模块

| 文件 | 作用 |
|---|---|
| `tools/build_lmod.py` | C → 扁平代码 → `.LMOD`（64 B 头 + CRC32）；指令审计（禁 FP/NEON/LSE/原子）；`info` / `slots`；导出 `compile_link()` 给 `mods/` 复用 |
| `tools/fat32_image.py` | 纯 Python FAT32 卡镜像读写（`ls/mkdir/put/get/rm/info`，写入后回读校验） |
| `tools/exfat_image.py` | 纯 Python 稀疏 MBR/exFAT SDXC 镜像格式化与读写（`mkfs/info/ls/mkdir/put/get`，含压缩 Up-case Table 与 FAT 链兼容读） |
| `mods/sd_loader/loader.c` | 微加载器本体（3808 B，无 `.bss`） |
| `mods/sd_loader/lmod_api.h` / `lmod_check.h` | 模块 ABI（含 `LMOD_KEY_*`）；纯函数头/标志/CRC 校验（含 `LMOD_E_FLAGS`，可被宿主单测编译） |
| `mods/sd_loader/hello_mod.c` / `hello_mod_v2.c` / `fail_mod.c` | 正例（写哨兵 + 写 `/LUMIX/LOADER.LOG`）/ 负例（`patch_u32` 回滚 + `eep` 防写验证） |

---

## 3. QEMU 验证（P2）

### 3.1 快速闭环（`--rtos-lz4`，同一 NAND 不刷机）

| 用例 | 卡上内容 | 实测 state | sentinel[0..5] | 相机 |
|---|---|---|---|---|
| 正例 | `AUTO.LMD` = HELLO | magic `LDST`、done=1、last_rc=**0**、log `HELLO.LMOD runningmodule ok` | `4c4d4f44 a1b2c3d4 00000001 48454c50 0 0` | 正常 |
| **热加载对照** | 同一镜像，只把文件换成 HELLO2 | last_rc=0 | `4c4d4f44 **5e5f6061** 00000001 48454c50 0 0` | 正常 |
| 坏包负例 | 载荷末字节翻转 | last_rc=**6**、log `header/crc rejected` | 全 0 | 正常 |
| 回滚负例 | `AUTO.LMD` = FAILMOD | last_rc=**7**、log `module returned nonzero` | `4c4d4f44 deadbeef 00000001 4641494c 0 12345678` | 正常 |
| 无卡 | — | last_rc=**1** | 全 0 | 正常 |

> 哨兵 `sentinel[4]=0` 说明 `patch_u32` 成功（锚点匹配），`sentinel[5]=0x12345678`
> 是模块返回前读到的值；宿主随后 `rollback_all()` 把它还原（`rollback` 计数归零）。

### 3.2 官方安装器 + `nand_boot_guard` + 冷启动（AGENTS.md 验证门 1–4 全通过）

```sh
# 1) 融合打包（A2 + 4K60 + sd_loader）
python3 mods/build.py --features all --key <docs/79 密钥> \
  --work-dir work/build/lmod/fused \
  --out work/build/lmod/pkg-all-lmod.bin
#    -> 179,207,168 B, CRC32 0x4dcb6676, SHA-256 1929c5cd938b1a6504c7fdde9a7362d0c5001685658a7ae645744ace04e42d89

# 2) 原厂菜单刷入（QEMU，原厂英文基准 NAND nandA.raw + policy=1，--nand-writeback + nand_boot_guard）
python3 mods/verify_qemu.py install --stock firmware/S5m2_V37.bin \
  --package work/build/lmod/pkg-all-lmod.bin \
  --card work/build/lmod/install-card.raw \
  --base-nand work/evals/verify-bypass/v36/nandA.raw \
  --out-dir work/build/lmod/install-v3

# 3) 冷启动 + A2/4K60 全功能回归 + LMOD 哨兵与 LOADER.LOG 写卡回读（同一次启动）
python3 mods/verify_qemu.py coldboot \
  --nand work/build/lmod/install-v3/work/nand.raw \
  --card work/build/lmod/cards/card-hello.raw \
  --out-dir work/build/lmod/coldboot-case1-full3 \
  --lmod-state-pa 0x41EBDD550 --lmod-expect-rc 0 --lmod-expect-tag 0xA1B2C3D4 \
  --lmod-expect-sent 0x4C4D4F44 0xA1B2C3D4 1 0x48454C50 0 0
```

### 3.3 实测结果（同一份官方安装器写出的 `install-v3/work/nand.raw`）

**① 融合打包与安装器刷入（门 1–3）**

| 验证门 | 结果 |
|---|---|
| 融合打包（门 1） | `mods/build.py --features all` → 179,207,168 B，`CRC32 0x4dcb6676`，`SHA-256 1929c5cd…`；三功能静态自检逐个 PASS（0 B 冲突）；`tools/boot_guard.py` 通过（6 个分区改动，`program` 引导头未动，版本 `0x0380`，`eep_fix+0x1821A=1`） |
| 官方安装器刷入（门 2） | 用原厂英文基准 `work/evals/verify-bypass/v36/nandA.raw`（`06` SHA-256 = 原厂 `7ffe8dfc4e61`）+ `card374.raw` 底卡写入 `/S5m2_V37.bin`（`卡上==本地: True`），走首启向导与 `Firmware Version → Firmware Update` 菜单，33.1 s 完成写入并触发 `power cycle after NAND update` |
| 刷后引导链复核（门 3） | `tools/nand_boot_guard.py` 通过：`loader1` 4 份冗余一致（`f2fd6cd3d04f30e4…`）、MBR 逻辑块 0（LBA 256）未变、`program` 存储表/U-Boot/内核/DTB 逐字节未变，6 个包内改动分区全部落盘 |

> 之前卡住 `complete_first_setup()` 的根因已查明：上次误用含日文配置与改版 `06` 的 `work/photostyle/nand-reset.raw`，且 `verify_qemu.py install` 提前预按 `ret` 抢跑。改回原厂英文 `nandA.raw` 后全流程一次走通。另发现 QEMU 冷启动在默认 `S5M2_RTOS_DELAY_MS=4000` 时偶发 RTOS 晚于 Linux `psm` 完成 RTC 同步导致 `"Please turn camera off"`，在 `verify_qemu.py coldboot` 中设默认 `S5M2_RTOS_DELAY_MS=1500` 后稳定通过。

**② 安装器刷出 NAND 的冷启动全功能 + LMOD 矩阵（门 4）**

| 用例 | 卡上内容 | 实测 state / 写卡 / 截屏 | 结果 |
|---|---|---|---|
| **Case 1 全功能回归** | `HELLO.LMOD`（`/LUMIX/AUTO.LMD`）+ `P1000001.JPG` | `last_rc=0`、`sentinel=[0x4c4d4f44, 0xa1b2c3d4, 1, 0x48454c50, 0, 0]`；卡上 `/LUMIX/LOADER.LOG` 回读精确等于 **`HELLO.LMOD OK\n`**；同次启动通过 **A2 照片/视频/`CNEA2` + MP4 Lite 4K60 / 3.8K30** 全部 9 张截图回归 | ✅ PASS（[A2选择器](../evidence/lmod/coldboot-photo-a2-selector.png)、[4K60列表](../evidence/lmod/coldboot-mp4lite-4k60.png)、[4K60取景](../evidence/lmod/coldboot-liveview-cnea2-4k60.png)、[3.8K30对照](../evidence/lmod/coldboot-liveview-cnea2-38k30.png)） |
| **Case 2 热加载对照** | 同一 NAND，只换 `HELLO2.LMOD` | `last_rc=0`、`sentinel[1]=0x5e5f6061`；`/LUMIX/LOADER.LOG` 回读等于 **`HELLO2.LMOD OK\n`**；正常进取景器 | ✅ PASS |
| **Case 3a 无卡** | `--no-card` | 未触发挂载，状态块全 0，正常进菜单 | ✅ PASS |
| **Case 3b 空卡无模块** | 仅含 `P1000001.JPG` | `last_rc=2`（`no module file on card`），`done=1`，sentinel 全 0，正常进菜单 | ✅ PASS |
| **Case 4 坏 CRC 负例** | 末字节翻转 `CORRUPT.LMOD` | `last_rc=6`（`header/crc rejected`），`done=1`，sentinel 全 0，正常进菜单 | ✅ PASS |
| **Case 5 回滚 + `eep` 护栏** | `FAILMOD.LMOD`（改 `scratch+0x100`、测 `0x10F810000` 写拦截、返回 `-1`） | `last_rc=7`、`flags=0x1`（回滚 1 条）、`rollback=0`、`sentinel=[0x4c4d4f44, 0xdeadbeef, 1, 0x4641494c, 0, 0x12345678, 1, 0xffffffff]`，且 `pmemsave` 证实 **`scratch+0x100 == 0`** | ✅ PASS |
| **Case 6 物理安全键熔断** | `HELLO.LMOD` + 开机按住 `Playback`（`backspace`） | `last_rc=10`（`safe key held`）、`flags=0x10000`、sentinel 全 0、**未创建 `/LUMIX/LOADER.LOG`**，正常进菜单 | ✅ PASS（[安全键菜单](../evidence/lmod/coldboot-safekey-menu.png)） |

**③ 64 GiB SDXC exFAT 冷启动闭环（同一份 `install-v3/work/nand.raw`）**

| 用例 | 卡镜像（`tools/exfat_image.py` 64 GiB 稀疏 SDXC） | 实测 state / 写卡 / 截屏 | 结果 |
|---|---|---|---|
| **exFAT Case 1 正例** | `/LUMIX/AUTO.LMD = HELLO.LMOD` | `last_rc=0`、`flags=0`、`sentinel=[0x4c4d4f44, 0xa1b2c3d4, 1, 0x48454c50, 0, 0]`；exFAT 上 `/LUMIX/LOADER.LOG`（14 B）回读精确等于 **`HELLO.LMOD OK\n`**（[截图](../evidence/lmod/coldboot-exfat-hello.png)） | ✅ PASS |
| **exFAT Case 2 热加载对照** | 同 64 GiB exFAT，仅换 `/LUMIX/AUTO.LMD = HELLO2.LMOD` | `last_rc=0`、`sentinel[1]=0x5e5f6061`；exFAT 上 `/LUMIX/LOADER.LOG` 回读精确等于 **`HELLO2.LMOD OK\n`** | ✅ PASS |
| **exFAT Case 3 `.LMOD` 扩展名实测** | 仅放 `/LUMIX/AUTO.LMOD = HELLO.LMOD`（无 `.LMD`） | 命中候选 1（**`flags=0x100`**）、`last_rc=0`、写出 `HELLO.LMOD OK\n`（证明 exFAT 后端支持 4 字符扩展名；FAT32 仍需 8.3 `.LMD`） | ✅ PASS |

---

## 4. 与 docs/134 的差异（诚实清单）

| docs/134 原设计 | 落地实现 | 原因 |
|---|---|---|
| 卡上文件 `/LUMIX/AUTO.LMOD` | `/LUMIX/AUTO.LMD`（次选仍试 `.LMOD`） | DFS 路径解析只接受 8.3，`.LMOD` 直接 `0xA402` |
| 钩子挂在 `DFS_GetMountHandle` 入口 | 挂在「挂载调用返回之后」`06+0x41E2A4` | 在 DFS 函数内调 DFS 会死锁（QEMU 实测） |
| 熔断：按住 DISP/垃圾桶跳过 | **已实现按住 `Playback` 键（`0x0D15101C` bit 7 active low）跳过**，并在 QEMU 实测闭环（`last_rc=10`） | `Playback` 按键 GPIO 在模拟器与真机记录均为已知锚点 |
| 宿主机写卡与黑名单 | 补全 `api_file_write` + 限制写护栏仅允许缓存 4 GiB DRAM 且阻断 `eep` 重叠 | 初版 `file_write` 桩与宽范围边界存在绕过风险 |
| 多模块 `LOADER.CFG` + 16 槽 | v1 单模块 + 4 槽（`AUTO.LMD` 落槽 0） | 单模块全验证门已闭环；多模块留待 P3 之后 |
| 档 2（`0x1_02A0_0000` 4 MiB 大槽） | 未启用 | 档 1 已满足 ≤4 KiB 模块；大槽需先核页表 |
| 模块大小上限 | 每个槽 3.6–3.9 KiB | 勘误跳板页可用零区实测值 |

---

## 5. 真机（P3）前置条件

1. 真机包必须 `--loader1-optA` + `--real-hardware`，版本 ≥ `0x0380`，`eep_fix` 策略位
   `+0x1821A=1`（见 docs/103 / docs/110）。
2. 先跑**无卡冷启动**确认零回归；再插含 `/LUMIX/AUTO.LMD` 的卡，读状态块/哨兵
   （真机无 QMP，用可见行为验证：模块可写 `/LUMIX/LOADER.LOG` 或点亮 OSD 文本）。
3. **风险未消除**：`06` 的 `.text` 在真机 EL1 页表里是否可写仍未在真机复核
   （QEMU 的 RTOS 页表由板级模型预置为 RWX）。若真机为只读页，加载器写槽会触发
   Data Abort。**建议 P3 前先在真机用 `0x76` 读一次槽页并做一次 4 B 写入-回读探针**；
   或等 `nand_boot_guard` + 两文件救砖卡就位后再评估。
4. 回滚兜底：拔卡即回纯净态；真机异常用 [docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md) 两文件卡。
