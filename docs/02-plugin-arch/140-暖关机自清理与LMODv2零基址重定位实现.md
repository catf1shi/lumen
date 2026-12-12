# 140 · S5M2 V3.7 暖关机自清理（P0.1）与 LMOD v2 零基址重定位代码池（P1.1）

> **日期**：2026-12-09  
> **状态**：**✅ Host 38/38 单测 + QEMU 双用例 + 真机 S5M2 V3.7 实机全链路验证通过（免重刷 L1 NAND）**  
> **关联文件**：[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)、[`mods/sd_loader/core_main.c`](../../mods/sd_loader/core_main.c)、[`mods/sd_loader/lmod_check.h`](../../mods/sd_loader/lmod_check.h)、[`mods/sd_loader/s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h)、[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py)、[`mods/cinelike_a2/build_plugin.py`](../../mods/plugins/cinelike_a2/build_plugin.py)、[`mods/sd_loader/ROADMAP.md`](../../mods/sd_loader/ROADMAP.md)

---

## 1. 目标与边界

在不修改、不重刷 Stage-1 L1（[`mods/sd_loader/loader.c`](../../mods/sd_loader/loader.c) 及其在 NAND 中的引导块）的前提下，一次完成演进路线图前两项核心能力：

1. **P0.1 · 暖关机 / 休眠自清理与 `on_deinit(reason)` 生命周期**：
   - 在 S5M2 V3.7 RTOS 的唯一关机/LPDDR4 自刷新总漏斗挂载幂等钩子；
   - 关机时**零 SD 卡 I/O** 逆序触发插件 `on_deinit(S5M2_DEINIT_POWER_OFF)`、按插件槽回滚全部固件字节补丁、释放全部 P3.1 SMU 托管堆内存并归还 `16 MiB` slab、恢复原厂关机序言与清理 16 B 跳板、清零 Tier-2 运行时区与 Arena，并将 Stage-1 `LMOD_STATE_VA` 的 `done` / `consecutive_fail` 复位，确保拔卡/换卡暖重启干净回归原厂或加载新插件。
2. **P1.1 · LMOD v2 零基址可重定位格式 + Tier-2 `1.25 MiB` 连续 RWX 代码池（瘦身版）**：
   - 取消手工分配 `--slot 5..12` 固定基址的负担，插件以 `0x0` 零基址重定位 ELF 链接；
   - 由 L2 Core 在已实机验证 RWX 的 Tier-2 DRAM 中统一按 **4 KiB 页对齐 Best-Fit + 仅严格相邻合并**管理两段连续空间（共 `1,280 KiB = 1.25 MiB`），跳过中间 `256 KiB` I/O 暂存区；大块运行期数据仍走 P3.1 SMU 托管堆。

---

## 2. P0.1：S5M2 V3.7 关机/休眠路径逆向与自清理实现

### 2.1 唯一关机总漏斗逆向定位

扫描 `work/dec_v37_full/06_compress_pr_raw.bin`（加载基址 `BASE06 = 0x11CA36000`）全部 `SMC #0` 指令，整个 36 MB RTOS 固件中仅存在 3 条 `SMC #0`：
- `0x11CF3EB7C`：`PSCI_CPU_OFF (0x84000002)`
- `0x11D3C9474`（位于 `0x11D3C9460`）：`PSCI_SYSTEM_OFF (0x84000008, x1 = mode)`，同时承担冷关机（`mode = 0`）与 LPDDR4 自刷新休眠（`mode = 1`）
- `0x11D3C94D4`：`PSCI_CPU_ON (0x84000003)`

进一步回溯调用图证实：`0x11D3C9460` 仅由 **`SysPowerOffFinal(u8 mode, u8 *param)`（`06+0x5087F0`，`VA 0x11CF3E7F0`）** 调用，而后者仅由 `SysPowerOffEntry`（`0x11CF3E9F0`）在以下所有前置工作完成之后进入：
1. Linux CPU3 关闭握手完成（`0x11CF3E920`）；
2. Micon 唤醒标志配置（`0x11D37AB20`）与 EEPROM 刷写（`0x11CF43E50`）完成；
3. 原厂入口首条指令为 `0xA9BB53F3`（`stp x19, x20, [sp, #-0x50]!`），且前方 `06+0x1690B0`（`VA 0x11CB9F0B0`）存在全零勘误洞，相对偏移 `-0x39F740` 完全落在 AArch64 `B` 指令 ±128 MiB 跳程内。

### 2.2 持久运行时控制块（`S5M2_CORE_RT_VA`）

在 `DFS_Mount` Phase-2 热重入时，Stage-1 会重新读取 `S5M2DK.LMD` 并清零 L2 Core 自身的 `.bss`。因此 [`core_api.h`](../../mods/sd_loader/core_api.h) 将原 `0x102A50000..0x102A5FFFF` 64 KiB 区间划分为：
- `0x102A50000..0x102A54FFF`（`20 KiB`）：托管堆元数据 `'S5HP'`（`S5M2_HEAP_META_SIZE = 20480`）
- `0x102A55000..0x102A5FFFF`（`44 KiB`）：常驻 Core 运行时控制块 `'S5CR'`（`struct s5m2_core_rt` in [`s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h)），承载：
  - 全部活跃补丁回滚记录（`rb[512]`）与 `28 KiB` 原厂字节备份池 `backup_pool`；
  - 已注册插件的 `deinit[16]` 回调表（上限同步扩至 `S5M2_CORE_MAX_PLUGINS = 16`）；
  - Tier-2 `1.25 MiB` 代码池元数据 `arena`；
  - 关机钩子状态与遥测字段（同步映射至账本 `ledger+0x458..0x478`）。

[`core_main.c`](../../mods/sd_loader/core_main.c) 在编译期通过 `_Static_assert` 强制约束 `sizeof(s5m2_heap_state) <= 20 KiB`、`sizeof(s5m2_core_rt) <= 44 KiB`、`sizeof(s5m2_core_ledger) <= 16 KiB`，并在 `core_guarded_target()` 红线防火墙中显式屏蔽 `PWROFF_HOOK_VA (0x11CF3E7F0..+4)` 与 `PWROFF_TRAMP_VA (0x11CB9F0B0..+16)`，防止插件意外覆写关机链。

### 2.3 `core_on_poweroff_asm` / `core_on_poweroff_c(mode)` 执行流

`core_install_poweroff_hook()` 在 `core_main()` 首次执行时将 `PWROFF_TRAMP_VA` 写入 16 B 绝对跳转跳板（`ldr x16, [pc, #8]; br x16; .quad core_on_poweroff_asm`），再将 `0x11CF3E7F0` 替换为单条直接分支 `b 0x11CB9F0B0`（同次启动热重入仅刷新跳板目标指针，保持幂等）。

当固件进入 `SysPowerOffFinal` 时，严格按顺序在纯内存态（**零 SD 卡读写**）执行：
1. 汇编码壳保存全部调用方易失寄存器（`x0..x18, x29, x30`），提取 `mode = w0 & 0xff`；
2. 逆序遍历 `s_rt->deinit[15..0]`，逐一清除激活位并调用 `fn(S5M2_DEINIT_POWER_OFF)`；
3. 逆序遍历 `s_rt->rb[rb_used-1..0]`，将全部内存补丁与零洞填充恢复为原厂字节，刷新多核 I/D-Cache；
4. 遍历全部 16 个 owner 释放 P3.1 SMU 托管堆切片并调用 `s5m2_heap_release_if_empty()` 归还 `16 MiB` SMU slab，清零 `s_heap->magic`；
5. 自恢复 `*(volatile u32 *)0x11CF3E7F0 = 0xA9BB53F3` 并清零 `0x11CB9F0B0..+16` 跳板；
6. 重置代码池 `arena`、更新账本关机遥测计数、清除 `s_rt->magic = 0`；
7. 复位 Stage-1 `LMOD_STATE_VA` 的 `st->done (+0x08) = 0` 与 `st->consecutive_fail (+0x120) = 0`（不改 L1 二进制，约定的固定偏移回写）；
8. 执行 `dsb sy; ic ialluis; dsb ish; isb`，恢复寄存器并 `br x16` 跳回 `0x11CF3E7F0` 继续原厂关机/休眠链路。

### 2.4 QEMU 物理电源开关触发机制定位

QEMU `s5m2-emulator/emulator/qemu/s5m2.c:7572` 将物理电源开关对应的 GPIO 寄存器 `0x0D151034` bit 5 硬编码为 `0`（导通 = ON），导致直接改写 `ioif_pwrsw_poll` 防抖状态字（`PA 0x416CFCB1E`）会在下一轮周期轮询中被 `0x11D1692C0..0x11D1692C8` 立刻刷回 `3`（ON）。

反汇编 `gpio_read(pin)`（`0x11D212AE4..0x11D212B18`）确认：引脚 `0x89`（`137`）的 active-low 极性反转字节位于 `gpio_inv_tbl[0x89]` = **`VA 0x11E8A16A9`（`PA 0x41E8A16A9`，原厂值为 `1`）**。QEMU 测试脚本在 `--test-poweroff` 中通过 GDB 将该单字节由 `1` 改为 `0` 后，所有 RTOS 电源开关查询（`ioif_pwrsw_poll`、`pwrsw_is_on_360`、`input_scan_poll` 及 `SysPowerOffFinal`）均一致读出关机电平 `0`，忠实触发真机关机状态机直达 `PSCI_SYSTEM_OFF`。

### 2.5 关机前 EEPROM 落盘自动回落原厂档位（`S5M2_DEINIT_PRE_FLUSH`）

真机首轮实测发现一个关键边界：若用户停在插件新增档位（如 `4K 60p` = `0x01F9`）直接拨开关关机再拔卡，即使 RAM 补丁全部还原，由于相机在关机前已把 `0x01F9` 写入掉电持久的 EEPROM（`eep_ow`），拔卡开机后原厂 `05_program` 查表找不到 `0x01F9` 会导致「录制质量」右栏消失。

反汇编确认：`PowerOff_FlushAndShutdown`（`06+0x5EDC10` / **`VA 0x11D023C10`**，原指令 `0xF81F0FFE`）总是在官方 `0x11CF44AE0`（调用 `0x11D19CC70` 重算官方 `eep_ow` 校验和并刷入 NAND `eep_ow_a/b`）之前执行，并在刷写后尾跳至 `0x11D023AD0` → `SysPowerOffEntry` → `SysPowerOffFinal`：
- **前置拦截钩子**：`core_install_poweroff_hook()` 同时在 `0x11D023C10` 挂载幂等跳板（经相邻全零洞 `06+0x1690C0` / **`VA 0x11CB9F0C0`**），进入刷盘流程前以 **`S5M2_DEINIT_PRE_FLUSH (2)`** 回调活跃插件，随后即刻自恢复 `0x11D023C10` 并抹除 16 B 跳板（`core_on_poweroff_c()` 亦会防御性复核清除）。
- **插件原厂回落**：
  - `LITE60`（[`mods/mp4lite_4k60/lite60_plugin.c`](../../mods/plugins/mp4lite_4k60/lite60_plugin.c)）：若 `eep_ow + 0x10268`（`0x10F820268`）或活跃设置 `0x116092C7C` 处于 `0x01F9`，保留 bit 15 自动写回 **`0x01F8`（`3.8K 30p`）** 并刷清 D-Cache；
  - `CINEA2`（[`mods/cinelike_a2/cinea2_plugin.c`](../../mods/plugins/cinelike_a2/cinea2_plugin.c)）：若 `0x11608D9F7`、`0x116090E08`、`0x10F8200EF`、`My Photo Style 1..10`（`0x10F81F2F5..+9`）或模式档位表 `0x11608CBE0 + 0x114C2 + mode*0x308`（`0..0x28`）处于 `0x1D`，自动回落为 **`0x0A`（标准 `Standard`）**；
- 官方紧随其后的 `0x11CF44AE0` 会用原厂算法自动重算校验和并把合法原厂 ID 持久写入 EEPROM，拔卡重启后菜单与右栏 100% 完整无异常。

---

## 3. P1.1：LMOD v2 零基址重定位与 Tier-2 `1.25 MiB` 代码池

### 3.1 LMOD v2 线格式与后向兼容

[`mods/sd_loader/lmod_check.h`](../../mods/sd_loader/lmod_check.h) 保留 v1 `lmod_parse_hdr()` 与 L1 `loader.c` 逐字节不变，同时提供供 L2 Core 使用的 `lmod_parse_hdr_any()`：

| 字段 | 偏移 | LMOD v1 | LMOD v2 (`--reloc`) |
|---|---|---|---|
| `abi_ver` | `0x04` (`u16`) | `1` | `2`（`LMOD_ABI_VER_V2`） |
| `flags` | `0x06` (`u16`) | 仅 `0x0..0x3` | 须含 `LMOD_FLAG_RELOC (1 << 2)` |
| `load_va` | `0x10` (`u64`) | 固定槽地址 | 必须为 `0` |
| `rsvd_hi / reloc_count` | `0x38` (`u64`) | 必须为 `0` | 低 32 位为 `reloc_count`，高 32 位必须为 `0` |
| 文件体 | `0x40..` | `Payload` | `Payload || u32 reloc_offsets[reloc_count]` |
| `crc32` | `0x24` (`u32`) | `CRC32(Payload)` | `CRC32(Payload || RelocOffsets)` |

### 3.2 4 KiB 页不变性证明与构建审计

[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py) 新增 `link_aarch64_elf_reloc()`（`-r` / `-Ttext=0x0` 零基址链接并保留完整重定位节）及 `--reloc` 开关：
- **外部符号拒绝**：发现任意未定义符号 `SHN_UNDEF` 立即报错退出；
- **重定位白名单审计**：仅允许 4 KiB 页对齐下严格位置无关的 AArch64 重定位类型（`261`/`274`/`275 ADRP`/`277`/`278`/`280`/`282`/`283`/`284`/`285`/`286`/`299`），与须补丁的 **`257 R_AARCH64_ABS64`**（校验必须落在映像边界且 8 B 对齐）；其余未知重定位类型一律拒绝打包；
- **加载期确定性**：由于代码池每一次分配都按 `4096 B`（`S5M2_ARENA_ALIGN`）对齐，所有 `ADRP` 页基址偏移与 `:lo12:` 偏移在任意动态 `load_va` 下天然严格不变，加载器只需在校验完 `CRC32` 后对每条 `reloc_offsets[i]` 执行一次 `*(u64*)(load_va + off) += load_va` 并刷清 D/I-Cache 即可。

### 3.3 Tier-2 `1.25 MiB` RWX 代码池（[`mods/sd_loader/s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h)）

- 将真机实测 RWX 的 Tier-2 空间管理为两段初始空闲块（总计 `1,310,720 B = 1.25 MiB`，最多 `16` 个同时驻留插件）：
  - `Seg 0`：`[0x102A60000, 0x102AA0000)`（`256 KiB`）
  - `Seg 1`：`[0x102AE0000, 0x102BE0000)`（`1024 KiB`）
- **跨隔离带保护**：`s5m2_arena_coalesce()` 仅在 `blocks[i].base + blocks[i].size == blocks[j].base` 时合并，因此**绝不会**跨越 `0x102AA0000..0x102AE0000` 的 `256 KiB` Core I/O 暂存区合并；
- **Best-Fit + 失败即释放复用**：任何插件验签失败、重定位越界或 `mod_main()` 返回非 0，Core 立即按顺序执行补丁回滚、SMU 堆按 owner 释放以及 `s5m2_arena_free_owner()`（自动合并相邻空闲块，后继插件可直接复用该 VA）；
- **v1 后向兼容**：未带 `--reloc` 的旧 v1 插件可通过 `s5m2_arena_reserve_fixed()` 与 v2 插件同池共存不撞址。

---

## 4. 全量验证结果（均零重刷 L1 NAND）

### 4.1 Host 单元测试
```bash
python3 -m unittest mods/test_mods.py tools/test_boot_guard.py mods.sd_loader.test_sd_loader mods.sd_loader.test_plugin_arch
```
- 结果：**Ran 38 tests in 8.365s — OK**。
- [`mods/sd_loader/test_plugin_arch.py`](../../mods/sd_loader/tests/test_plugin_arch.py) 新增覆盖：12+ 插件突破旧 8 槽上限、Best-Fit 分配与左右合并、禁止跨 `0x102AA0000` 暂存区合并、失败释放立即复用、v1/v2 混跑、Fail-Closed 拒绝越界 `ABS64`、逆序 `deinit` 生命周期、以及 LMOD v2 编译与 CRC 校验。

### 4.2 QEMU Case A：三插件全功能回归 + `--test-poweroff` 关机自清理审计
- **卡镜像**：`work/p01-p11/card-a-v2-poweroff.raw`（`S5M2DK.LMD` v1 Slot 4 + `CINEA2.LMD` v2 + `LITE60.LMD` v2 + `HEAPTS.LMD` v2 含 6 个 `R_AARCH64_ABS64` 重定位）。
- **加载与 UI 实证**：
  - `ALL QEMU REGRESSION CHECKS PASSED!`，`[LMOD] checks passed`，`[CORE] checks passed`，`[HEAP] checks passed`；
  - 实测 3 个 v2 插件自动装入紧凑低地址，总占用仅 `114,688 B`（对比旧静态槽占用 `384 KiB`）：
    - `rec0: CINEA2.LMD va=0x102a60000 size=75192 init_rc=0`
    - `rec1: LITE60.LMD va=0x102a76000 size=7088 init_rc=0`
    - `rec2: HEAPTS.LMD va=0x102a7b000 size=1664 init_rc=0`（6 条 `ABS64` 实机回查通过）
  - 账本与 SMU 堆：`listed=3 loaded=3 failed=0 kv_slot=2 kv_gen=30 rb=220 backup=5165 pwroff_hook=1 arena_used=114688 arena_blocks=3`；SMU `slab=16777216 used=1048576 peak=6422528 active=1 reused=1`。
  - 截屏实证（`work/p01-p11/out-a/`）：`01-photo-a2-selector.png`（照片模式 `Cinelike A2`）、`06-mp4lite-rec-quality-4k60.png`（`4K 10bit 50M 60p` 菜单）、`08-liveview-cnea2-mp4lite-4k60.png`（`CNEA2` + `MP4L 4K 420/10-L 59.94p` + `APS-C` 取景器状态行）。
- **暖关机 + Pre-Flush 回落与关机后 RAM 全量审计**（在 `Cinelike A2 + 4K 60p` 下翻转 `PA 0x41E8A16A9` `1 -> 0` 使 QEMU 干净到达 `shutdown`）：
  - 关机前：`eep_qid=0x01f9`、`live_qid=0x01f9`、`style=0x1d`，两处钩子 `0x41D023C10` / `0x41CF3E7F0` 均已挂装；
  - 关机后：`eep_qid=0x01f8`、`live_qid=0x01f8`、`style=0x0a`（Pre-Flush 确已在刷盘前切回原厂默认值）；
  - `persist` (`0x402A44000`)：`magic=0x4e494544 ('DEIN') reason=1 runs=2 pref=0x46455250 ('PREF')`；
  - `ledger`：`loaded=0 rb=0 backup=0 hook=0 calls=1 mode=0 deinit_ran=3 rolled=220 heap_freed=1 arena_used=0`；
  - 两处关机钩子 `0x41CF3E7F0 == 0xA9BB53F3`、`0x41D023C10 == 0xF81F0FFE` 均恢复原厂指令，双 16 B 跳板 `0x41CB9F0B0..+32` 全零抹除；
  - `05/06/07` 原厂字节全量还原（`0x40FA00AC8 == 0x81F8`、`0x41CFA1D70 == 0xA9BE53F3`、`0x41EEC69E8 == 0x7100283F`）；
  - SMU 堆 (`0x402A50000`)：`magic=0 smu_id=0 slab=0 used=0` 完全归还；
  - Stage-1 `LMOD_STATE_VA` (`0x402900000`)：`magic=0x5453444C done=0 busy=0 consecutive_fail=0` 复位完成；
  - `uart.log` 零 `Kernel panic` / `Oops` / `Data Abort`。

### 4.3 QEMU Case B：插件失败自动回收与 Arena 地址复用
- **卡镜像**：`work/p01-p11/card-b-fail-reuse.raw`（`LIST.TXT` 顺序 `HEAPFL.LMD`、`HEAPTS.LMD`）。
- **实证结果**（`work/p01-p11/out-b/`）：
  - `listed=2 loaded=1 failed=1 rb=0 backup=0`；
  - Call 1 中 `HEAPFL.LMD` 先获配 `0x102a60000` 并返回 `-77` 失败，Core 立即回滚并释放 Arena 与 SMU；紧接着 `HEAPTS.LMD` **精确复用同一基址 `va=0x102a60000`**（`init_rc=0 status=0`，`arena_used=4096 arena_blocks=1`）；
  - Call 2 中 `HEAPTS.LMD` 维持已加载于 `0x102a60000`，仅重跑失败项 `HEAPFL.LMD`（在相邻空闲页 `0x102a61000` 试载仍返回 `init_rc=-77` 并立即释放），SMU 堆维持 `slab=16777216 used=1048576 reused=1`，证明热重入与失败回收链路完全健壮。

### 4.4 真机 S5M2 V3.7 实机闭环验证（2026-12-09，免重刷 L1 NAND）
- **日志与 KV 回读**（Pure-L1 机身 + SD 卡 `S5M2DK.LMD` + 3 份 v2 插件 `CINEA2`/`LITE60`/`HEAPTS`）：
  - `CORE.LOG`：`S5M2_CORE_V1 listed=3 loaded=3 failed=0 kv_slot=2 kv_gen=26 arena=114688 pwroff=1`（3/3 v2 插件免槽号装池成功，总占 `114,688 B`）；
  - `UD_B.BIN`：`heapts.pass=1`、真机官方 SMU 实批发 `16 MiB` Cached 内存（`slab_va=0x1_5447_9200` / `PA 0x4_5447_9200`，`used=1,048,576`），跨页 Cached 读写、D-Cache 刷新与 Best-Fit 合并实机全过。
- **不抠电池物理开关暖关机 + Pre-Flush 回落验证**：
  - 插卡开机切换并停留在 **`Cinelike A2` + `MP4 (Lite) 4K 10bit 50M 60p`**，直接拨电源开关 **OFF** 关机 → **不抠电池、拔出 SD 卡** → 重新拨 **ON** 开机：
  - 确认取景器与菜单全面干净回归纯原厂：无 `Cinelike A2`、格调回落标准 `Standard`、MP4 (Lite) 只剩原厂 `3.8K 30p` 且**录制质量右栏显示完整无缺失**。
