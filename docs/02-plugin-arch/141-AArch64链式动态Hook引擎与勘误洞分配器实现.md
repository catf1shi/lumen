# 141 · S5M2 V3.7 AArch64 链式动态 Hook 引擎与 `06` 勘误洞分配器（P1.2）

> **日期**：2026-12-09  
> **状态**：**✅ Host 65/65 单测 + QEMU 7 插件全功能回归（A2 + 4K60 + HEAPTS + HOOKA/HOOKB + ONESH + FPBAD）+ `--test-poweroff` 关机自清理全链路验证通过（免重刷 L1 NAND）**  
> **关联文件**：[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)、[`mods/sd_loader/s5m2_hook.h`](../../mods/sd_loader/s5m2_hook.h)、[`mods/sd_loader/core_main.c`](../../mods/sd_loader/core_main.c)、[`mods/sd_loader/lmod_api.h`](../../mods/sd_loader/lmod_api.h)、[`mods/sd_loader/lmod_check.h`](../../mods/sd_loader/lmod_check.h)、[`tools/build_lmod.py`](../../tools/packaging/build_lmod.py)、[`mods/sd_loader/test_plugin_arch.py`](../../mods/sd_loader/tests/test_plugin_arch.py)、[`mods/verify_qemu.py`](../../mods/verify_qemu.py)、[`mods/sd_loader/ROADMAP.md`](../../mods/sd_loader/ROADMAP.md)

---

## 1. 目标与边界

在不修改、不重刷 Stage-1 L1（[`mods/sd_loader/loader.c`](../../mods/sd_loader/loader.c) 与 [`mods/sd_loader/__init__.py`](../../mods/sd_loader/__init__.py) 保持零字节变更）的前提下，落地演进路线图 **P1.2**，彻底解决多插件挂钩同一地址的冲突与 `06` 代码洞手工抢址问题：

1. **两级远跳板链式动态 Hook 引擎（`S5M2_CORE_API_VER = 5`）**：支持 `hook_inline`（函数入口/指令原地劫持）与 `hook_bl`（调用点 `BL` 拦截），按 `LIST.TXT` 加载顺序以双向链表尾插叠加（`Target -> Mod A -> Mod B -> 原厂`），支持 O(1) 任意节点卸载与按 `owner_slot` 自动回滚。
2. **AArch64 序言安全解码器 + 红线联动**：在装钩前自动审计目标指令，硬拒 `ADR`/`ADRP`/`B`/`BL`/`B.cond`/`CBZ`/`CBNZ`/`TBZ`/`TBNZ`/`LDR(literal)`/`BR`/`RET`/`SVC` 等 PC 相对或控制流异常指令（返 `S5M2_HOOK_ERR_UNSAFE = -5`），并与 `core_guarded_target()` 及 `rb[]` 防冲突联动（返 `S5M2_HOOK_ERR_GUARDED = -2`）。
3. **`06_compress_pr` 勘误洞统一分配器（Cave Allocator）**：纳管 32 个已验证与现有补丁零冲突的 Cortex-A53 erratum 843419 `4 KiB` 零区洞，运行时校验 `0x14000400`（`b +0x1000`）守卫字与全零空闲段，按与 `near_va` 最近距离分配并在 ±128 MiB 内就近放置 16 B 远跳桩，释放/关机时全部清零刷 Cache。
4. **One-Shot 即时回收（`LMOD_FLAG_ONESHOT` / `--oneshot`）**：对只改表/打补丁、无常驻回调与 Hook 的插件，`mod_main()` 返回 0 后立即清零并归还 Tier-2 RWX 代码池页（Phase-2 热重入直接跳过重放），同时保留全部 `rb[]` 回滚记录供暖关机恢复原厂。
5. **前置组件范围 & 多点指令指纹校验（`get_component_range` / `verify_fingerprints`）**：在插件写入任何字节前只读批量校验组件基址锚点与 `(va, expected_insn, mask)` 指纹；并透明穿透已被当前 Hook 引擎改写的站点（返回原始 `orig_insn`），确保后继插件的指纹检查与链式叠加兼容。

---

## 2. Tier-2 内存布局与 ABI v5 扩展

沿用已实机验证 Normal WB 可写可执行（无 `PXN`/只读阻断）的 Tier-2 `2 MiB` 连续空间 `0x102A00000..0x102BFFFFF` 顶端未用的 `128 KiB`：

| 区域 | VA 范围 | 容量 | 用途 |
|---|---|---|---|
| **Hook State & Cave Allocator (`'S5HK'`)** | `0x102BE0000 .. 0x102BEFFFF` | `64 KiB` | 常驻控制块 `struct s5m2_hook_state`（128 站点 / 256 节点 / 32 洞区域 / 256 洞切片），Phase-2 `DFS_Mount` 重入不丢失 |
| **Tier-2 Trampoline Pool** | `0x102BF0000 .. 0x102BFFFFF` | `64 KiB` | 每站点 `64 B` 对齐槽位（128 站共占用 `8 KiB`），存放 Level-2 链表头分发跳板与 `orig_replay_tramp` |

- `core_guarded_target()` 保护红线由 `0x102BE0000` 扩展至 **`0x102C00000`**，并动态拦截一切活跃 `cave` 切片；`core_patch_internal()` 同时拒绝覆盖活跃 Hook 站点。
- 修正 `S5M2_PERSIST_VA`（`0x102A44000`, `48 KiB`）仅在冷启动初始化（`s_rt->magic != S5M2_CORE_RT_MAGIC`）时清零，确保 Phase-2 热重入不抹除运行期共享观测区。
- `struct s5m2_core_ledger` 尾部（`+0x478`）追加 ABI v5 遥测字段：`hook_active_sites`、`hook_active_nodes`、`cave_chunks_used`、`cave_bytes_used`、`oneshot_reclaimed`、`pwroff_hooks_removed`；`CORE.LOG` 同步追加 `hooks=<nodes> oneshot=<reclaimed>`。

---

## 3. 两级远跳板与链式机制设计（[`mods/sd_loader/s5m2_hook.h`](../../mods/sd_loader/s5m2_hook.h)）

Tier-2（`0x102BF0000`）与 `06_compress_pr`（`0x11CA36000`）/ `07_postboot1`（`0x11EDB6000`）相距约 `416–450 MiB`，超出单条 AArch64 `B`/`BL` ±128 MiB 跳程。引擎仅使用 AAPCS64 过程内临时寄存器 `x16`，保持 `x0..x15`、`x18..x30`、`sp` 与 `NZCV` 完整不变：

1. **Target Patch（4 B）**：原地写为 `b cave_stub`（`hook_inline`）或 `bl cave_stub`（`hook_bl`）。
2. **Level-1 Stub（`06` 勘误洞内 16 B）**：
   ```asm
   ldr x16, [pc, #8]   // 0x58000050 -> 加载 Level-2 entry_tramp_va
   br  x16             // 0xD61F0200
   .quad entry_tramp_va
   ```
3. **Level-2a Entry Trampoline（Tier-2 `tramp_pool + site*64 + 0x00`，24 B）**：
   ```asm
   ldr x16, [pc, #16]  // 0x58000090 -> &site->head_handler_va
   ldr x16, [x16]      // 0xF9400210 -> 原子读取当前链表头函数指针
   br  x16             // 0xD61F0200
   nop                 // 0xD503201F
   .quad &site->head_handler_va
   ```
4. **Level-2b Orig Replay Trampoline（Tier-2 `tramp_pool + site*64 + 0x20`，24 B，供 `hook_inline` 尾节点调用原厂）**：
   ```asm
   <orig_insn>         // 经序言安全解码器放行的 4 B 原指令
   ldr x16, [pc, #12]  // 0x58000070 -> target_va + 4
   br  x16             // 0xD61F0200
   nop                 // 0xD503201F
   .quad target_va + 4
   ```

- **尾插与 O(1) 卸载顺序**：安装新节点时先写 `*out_next = orig_callee_va` 并刷 `D-Cache`，再原子更新前驱 `*prev->next_out_ptr = handler_va`；卸载首节点仅原子替换 `site->head_handler_va`，卸载中间/尾节点仅更新前驱 `next_out_ptr`，卸载末节点则先恢复 `orig_insn` + `ic ialluis` 再抹除 `16 B` 洞桩与 `64 B` Tier-2 跳板槽。
- **暖关机还原（`core_on_poweroff_c`）**：在逆序 `on_deinit(S5M2_DEINIT_POWER_OFF)` 之后、`rb[]` 补丁回滚之前执行 `s5m2_hook_remove_all()` + `s5m2_cave_free_all()` + 清零 `0x102BF0000` 跳板池与 `s_hook->magic`，全程零 SD I/O。

---

## 4. 全量验证结果（均零重刷 L1 NAND）

### 4.1 Host 单元测试与工具链静态回归
```sh
python3 -m unittest mods/test_mods.py tools/test_boot_guard.py tools/test_build_lmod.py tools/test_lmod_check.py mods.sd_loader.test_sd_loader mods.sd_loader.test_plugin_arch
```
- 结果：**Ran 65 tests — OK**，`S5M2DK.LMD` 编出 **`27,480 B`**（`< 32 KiB` 上限，通过全部 Capstone 禁 FP/SIMD/LSE 审计）。
- `HookEngineHostTests`（[`mods/sd_loader/test_plugin_arch.py`](../../mods/sd_loader/tests/test_plugin_arch.py)）覆盖：9 类不安全 AArch64 序言全拒绝与安全序言放行；洞分配器 `0x14000400` 守卫校验、非零字节跳过、±128 MiB 范围校验与释放清零复用；3 节点链式 `hook_inline`/`hook_bl`、中间/头部/尾部/末节点 O(1) 卸载、句柄代际防重放、重复/类型/红线拒绝；组件指纹偏移/VA/掩码校验与穿透活跃 Hook 查原指令；`LMOD_FLAG_ONESHOT` 头校验。

### 4.2 QEMU 7 插件端到端全功能回归 + `--test-p12-hooks --test-poweroff`
- **测试介质**：当前 Pure-L1 NAND（`work/p31-heap/out-pass/nand-cold.raw`）+ FAT32 卡 `work/p12-hook/card-p12-full.raw`（`S5M2DK.LMD` + 7 项 `LIST.TXT` 插件：`CINEA2.LMD`、`LITE60.LMD`、`HEAPTS.LMD`、`HOOKA.LMD`、`HOOKB.LMD`、`ONESH.LMD`、`FPBAD.LMD`）。
- **UI 与既有功能回归**：`ALL QEMU REGRESSION CHECKS PASSED!`（照片模式 `Cinelike A2`、主菜单、视频 `MP4 Lite 4K 59.94p` / `3.8K 30p` 取景器截图 `01..09` 全过）。
- **核心账本与 P1.2 实测**：
  - `CORE.LOG`：`S5M2_CORE_V1 listed=7 loaded=6 failed=1 kv_slot=2 kv_gen=14 arena=122880 pwroff=1 hooks=4 oneshot=1`
  - **`HOOKA` + `HOOKB` 双插件链式挂钩**：
    - `neg=0xff`（8 项负例全拒：`ADRP`/`CBZ`/`BL` 进 `hook_inline` 返 `-5`，非 `BL` 进 `hook_bl` 返 `-5`，`0x10F810000`/`0x11CF3E7F0`/`0x102A00000`/`0x102BE0000` 红线返 `-2`）；
    - 同步 3 节点链 + O(1) 中间/头部/末节点卸载自检 `st=1 (seq=0x1231303)`（在 `FN_SMU_IS_VALID` `0x11D337870` 实测并复原 `0x9240DC01`）；
    - `HOOKB` 穿透 `HOOKA` 活跃 Hook 指纹核验通过（`fp_b=1`），同步触发 `gpio_read_pin(0x89)` 实证链序 `sync=0x1234`（`A_pre -> B_pre -> orig -> B_post -> A_post`）；
    - 活体持续运行统计：`a_in=209613 b_in=209611`（`hook_inline @ 0x11D212970`）、`a_bl=170420 b_bl=170418`（`hook_bl @ 0x11D212AF8`），两级远跳桩落于 `06` 勘误洞 `0x11D1CA0F0` / `0x11D1CA100`；
    - `S5HK`: `magic=0x4b483553 ver=1 sites=2 nodes=4 installs=7 removes=3 rej_unsafe=4 rej_guard=4`。
  - **`ONESH.LMD` One-Shot 回收**：`load_va=0x0 status=0 patches=1`，`06+0x19AC60` (`PA 0x41CBD0C60`) 写入 `0x4F4E4553 ('SENO')`，代码池页立即清零释放且 Phase-2 重入缓存跳过（`oneshot=1`）。
  - **`FPBAD.LMD` 指纹拒收**：`init_rc=-78 status=6 patches=0`（0 字节写入）。
- **暖关机全量自清理（`--test-poweroff`）**：
  - `post-shutdown stock fallback`: `eep_qid=0x01f8 live_qid=0x01f8 style=0x0a`；
  - `ledger`: `loaded=0 rb=0 backup=0 hook=0 calls=1 mode=0 deinit_ran=5 rolled=221 heap_freed=1 arena_used=0`；
  - `[PWROFF-P1.2]`: `ext5=(0, 0, 0, 0, 1, 4)`、`s0=0xa9ba53f3`（`0x11D212970` 恢复）、`s1=0x9420228a`（`0x11D212AF8` 恢复）、`onesh=0x00000000`（One-Shot 补丁回滚）、两处 `06` 洞 `16 B` 跳桩全零抹除、`S5HK=0x0`、`0x102BF0000` 跳板池全零、`deinit=(1,1)`。
  - `uart.log` 零 `Kernel panic` / `Oops` / `Data Abort` / `Synchronous Exception`。
