# 139 · S5M2 V3.7 RTOS 官方 DRAM 批发堆（SMU 逆向与托管堆实现）

> **日期**：2026-12-09  
> **状态**：**✅ Host 单测 + Pure-L1 QEMU 实机全链路双用例闭环通过（免重刷 L1 NAND）**  
> **关联文件**：[`mods/sd_loader/s5m2_heap.h`](../../mods/sd_loader/s5m2_heap.h)、[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)、[`mods/sd_loader/core_main.c`](../../mods/sd_loader/core_main.c)、[`mods/sd_loader/ROADMAP.md`](../../mods/sd_loader/ROADMAP.md)

---

## 1. 核心目标

在不修改、不重刷 L1 NAND 底座的前提下，逆向定位 S5M2 V3.7 `06_compress_pr` 官方全局 DRAM 管理器（**SMU**, Shared Memory Unit），并借鉴 `LumiMod/Luminol` 的批发堆治理范式（外部元数据、64 B 对齐 Best-Fit 合并、`owner_slot` 自动记账回收、`"S5HP"` 热启/重入防泄漏守卫），向 L3 插件暴露通用、可回收的多 MiB 级大内存接口（Core ABI v3）：

- **`api->heap_alloc(u64 size, u32 flags)`**
- **`api->heap_free(void *ptr)`**
- **`api->heap_free_owner(u32 owner_slot)`**
- **`api->heap_get_stats(struct s5m2_heap_stats *out)`**

---

## 2. S5M2 V3.7 `06_compress_pr` 官方 SMU 符号与机制

通过反汇编 `work/dec_v37_full/06_compress_pr_raw.bin`（加载基址 `BASE06 = 0x11CA36000`）与 `05_program.bin`（`rtos.bin @ 0x10F926000`），确认了完整调用链与全局符号：

| 符号 / 数据 | VA（`06_compress_pr`） | 签名 / 作用 |
|---|---|---|
| `g_smu_ready` | `0x11728D660`（`const volatile u32 *`） | SMU 初始化完成标志（由 `SMU_Initialize @ 0x11D3318E0` 在 `0x11D16168C` 初始化，早于 `DFS_Initialize @ 0x11CF31DA0`） |
| `SMU_AllocMemory` | `0x11D331930` | `u64 (u32 size, u32 attr, u32 loc)`；失败返回高 16 位为 `0xFFFF` 的负错误码（如 `0xFFFF0000000000FE`），成功返回 64 位句柄 `smu_id` |
| `SMU_ReleaseMemory` | `0x11D331AC0` | `i64 (u64 smu_id)`；按引用计数释放 |
| `SMU_GetAddress` | `0x11D331E20` | `u64 (u64 smu_id)`；返回真实物理地址 `PA` |
| `SMU_GetSize` | `0x11D331F00` | `u64 (u64 smu_id)`；返回实际分配字节数 |
| `SMU_IsValidHandle` | `0x11D337870` | `u32 (u64 smu_id)`；纯只读静默句柄校验（无日志/断言，返回 1 有效 / 0 无效） |
| `OS_PA_To_CachedVA` | `0x11D1E87C0` | `u64 (u64 pa, u32 warn)`；经 `0x10F93CD00 -> 0x10F93C6E0` 查域表将物理地址转为 Cached Normal-WB 虚拟地址（`VA = PA - 0x3_0000_0000`） |
| `OS_SpinLock` | `0x11CA376F4` | `u32 (u32 lock_id)`，SMU 使用 `lock_id = 0xF`（注意：**严禁**在持锁期间调用 `SMU_AllocMemory` 等函数，避免自锁） |
| `OS_SpinUnlock` | `0x11CA36C0C` | `void (u32 lock_id, u32 irq_token)` |

关键参数选择：
- `attr = 1`（`eSMU_ATR_NORMAL`，枚举表位于 `06+0x2095EE0` / `0x20968F0`）
- `loc = 0x400`（`SMU_AllocMemory` 内部由 `0x11D333DB0` 解析：Chunk 0 起点 `PA 0x4_2D0E_0000` 前向低端分配，避开录像/拍摄临时反向块）

---

## 3. 托管批发堆设计（[`mods/sd_loader/s5m2_heap.h`](../../mods/sd_loader/s5m2_heap.h)）

1. **外部元数据隔离（`S5M2_HEAP_META_VA = 0x102A50000`, 64 KiB）**：
   - 将控制块 `struct s5m2_heap_state`（含最多 512 个 32 B 块描述符 `struct s5m2_heap_block`，总计 `16,592` B）独立放在 Tier-2 连续受保护区间 `0x102A50000..0x102A5FFFF`（处于 `S5M2_PERSIST_VA` 与 `S5M2_PSLOT_BASE` 之间的原预留空洞）。
   - 插件载荷越界写穿 16 MiB SMU 数据板时**不可能**破坏分配器链表头与归属表。
2. **惰性按需批发（16 MiB 单板）与零开销回退**：
   - 仅当某个插件首次调用 `api->heap_alloc()` 时才向 `SMU_AllocMemory(16 MiB, 1, 0x400)` 批发一整块连续 DRAM；无堆插件运行时 SMU 零消耗。
   - 若没有任何已启用且成功初始化的插件持有块，Core 自动调用 `s5m2_heap_release_if_empty()` 将整块 16 MiB 归还 SMU（`smu_id = 0`）。
3. **Fail-Closed 地址与句柄校验**：
   - 校验 `g_smu_ready != 0`、`smu_id` 高 16 位非 `0xFFFF`、`SMU_IsValidHandle(smu_id) != 0`、`PA` 落在 `0x4_2D0E_0000..0x6_0000_0000`、且 `VA == PA - 0x3_0000_0000` 且 64 B 对齐；任何异常立即释放句柄并返回 `NULL`。
4. **Best-Fit 切片 + 左右合并 + Owner 自动回收**：
   - 按 64 B 缓存行对齐切片；`S5M2_HEAP_ZERO` 在锁外清零并刷新 D-Cache。
   - 任一插件 `mod_main()` 返回非 0、被从 `LIST.TXT` 移出或加载失败时，Core 调用 `s5m2_heap_free_owner()` 回收其全部内存块。
5. **`"S5HP"` 热重启/二次挂载防泄漏守卫**：
   - `s5m2_heap_attach()` 在二次 `DFS_Mount` 或暖重启重入时校验 `magic == 0x50483553 ("S5HP")` 且 SMU 仍认可同一 `(smu_id, pa, va, size)`：命中则自增 `reused_count` 并完好保留活跃块；若底层 SMU 已冷重置则自动清零状态并重新从零接管。

---

## 4. ABI 与账本兼容（[`mods/sd_loader/core_api.h`](../../mods/sd_loader/core_api.h)）

- `S5M2_CORE_API_VER` 升级为 `3u`，新字段与函数指针全部**严格追加**至 `struct s5m2_core_ledger` 与 `struct s5m2_core_api` 末尾：
  - v2 旧版插件（`LITE60.LMD`、`CINEA2.LMD`）无需重编即可直接运行在 v3 `S5M2DK.LMD` 上。
  - v3 插件通过检查 `api->api_ver >= 3u` 使用批发堆。

---

## 5. 验证结果（全通过）

### 5.1 Host 单元测试
- `python3 -m unittest mods/test_mods.py tools/test_boot_guard.py tools/test_build_lmod.py tools/test_lmod_check.py mods/sd_loader/test_sd_loader.py mods/sd_loader/test_plugin_arch.py -v` → **61/61 PASS**
- 新增 `HeapHostTests::test_smu_managed_heap_lifecycle_and_s5hp_guard`：覆盖 SMU 未就绪/错误句柄/非法 PA 的 fail-closed 拒收、懒分配、64 B 对齐与零填充、外部元数据防写穿、Best-Fit 复复用与左右合并、重复释放/未对齐/跨 Owner 拒绝、`"S5HP"` 守卫复复用与冷复位重建、`free_owner` + `release_if_empty`。

### 5.2 QEMU 实机全链路验证（使用现有 Pure-L1 NAND，零重刷 L1）
- **Test A（`CINEA2.LMD` + `LITE60.LMD` + `HEAPTS.LMD` 三插件全回归）**：
  - `HEAPTS.LMD` 懒批发 `16 MiB`（`smu_id=0x100000111e5ed58`, `pa=0x47cbfbf00`, `va=0x17cbfbf00`），依次验证 `4 MiB + 2 MiB + 128 KiB`（`peak=6,422,528` B）跨页 Cached 读写与 D-Cache 刷新、释放 `2 MiB` 后拆分两次 `1 MiB` 复用同一空洞、重复释放拒收、全部合并恢复 `16 MiB` 单空闲块、保留 `1 MiB`（`used=1,048,576`）校验跨二次 `DFS_Mount` `"S5HP"` 守卫（`reused=1`，魔数完整）。
  - `[CORE] ledger`：`listed=3 loaded=3 failed=0 kv_slot=1 kv_gen=3`，`CINEA2` 与 `LITE60` 全套取景器与菜单回归通过，截图见 `work/p31-heap/out-pass/06-mp4lite-rec-quality-4k60.png` 与 `work/p31-heap/out-pass/08-liveview-cnea2-mp4lite-4k60.png`，`uart.log` 零 Oops/Panic。
- **Test B（`HEAPFL.LMD` 失败自动回收与归还 SMU）**：
  - `HEAPFL.LMD` 申请 `2 MiB`（`peak=2,097,152` B）后故意返回 `-77`；Core 自动回收其全部内存块并将空板归还 SMU：
  - `[HEAP]`: `magic=0x50483553 smu_id=0x0 pa=0x0 va=0x0 slab=0 used=0 peak=2097152 active=0 blocks=0 reused=0`，`uart.log` 零 Oops/Panic。
