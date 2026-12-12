# 134 · RTOS 持久微加载器：SD 卡 `.LMOD` 热加载方案设计（方案 A）

> **状态**：**P0–P2 全四道 QEMU 验证门通过（含官方安装器刷入 + `nand_boot_guard` + 冷启动全功能矩阵）**（见 [docs/135](135-RTOS微加载器-sd_loader落地与QEMU验证.md)）；P3 真机待用户确认　|　**日期**：2026-12-07（2026-12-08 更新）  
> **目标机型与基线**：Panasonic LUMIX DC-S5M2 V3.7（`MC8223`，`0x0374`）  
> **关联文档**：
> - [docs/133](../01-specs/133-固件可用空间账本与rfs2安全扩容规范.md)（146×4 KiB `.text` 代码洞与 314 KiB 数据区账本）
> - [docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)（两文件救砖卡兜底）
> - [docs/128](../07-references/128-外部项目Lightbulb评估与可借鉴点.md)（写安全分级、`eep` 永不写区、`ic ialluis` 经验）
> - [docs/130](../03-features/130-融合固件-CineLikeA2与MP4Lite4K60.md) & [mods/README.md](../../mods/README.md)（`mods/` 融合构建与防回归硬约束）

> **落地修正（务必先读 [docs/135 §1.2](135-RTOS微加载器-sd_loader落地与QEMU验证.md)）**：
> 1. DFS 路径只接受 **8.3** 文件名，卡上实际文件名是 `/LUMIX/AUTO.LMD`（`.LMOD` 返回 `0xA402`）；
> 2. 不能在 DFS 函数内部再调 DFS（互等死锁），挂钩点改为「挂载调用返回之后」`06+0x41E2A4`；
> 3. `05_program` 原厂 `rtos.bin +0x220..+0x3a8` 已静态实证 RTOS 将 `VA 0x1_0000_0000..0x3_FFFF_FFFF`（含 `06` 与档 2 候选区）映射为 EL1 可读写可执行（`0x721`，`AP=00, PXN=0`），并将 `VA 0x4_0000_0000+` 映射为非缓存别名（`guarded_target` 已限制写入仅在 `[0x1_0000_0000, 0x2_0000_0000)` 以防别名绕过）。

---

## 0. 一句话目标

向 `06_compress_pr` 一次性刷入一个**极简、零业务耦合的 RTOS 微加载器（≤ 2 KiB，仅占 1 块 4 KiB 勘误空洞）**；此后所有 RTOS 侧自定义代码、补丁与实验功能均以 `.LMOD` 模块形式放在 SD 卡 `/LUMIX/MODS/` 目录，**正常开机自动校验并热加载到安全内存执行，拔掉 SD 卡或按住安全键重启即 100% 退回纯净固件**。

---

## 1. 设计原则与安全底线

| 原则 | 具体要求 | 目的 |
|---|---|---|
| **微加载器永不膨胀** | 常驻刷入固件的部分严格 ≤ 2 KiB，只做「熔断检查 → 读 SD → 验头/CRC32 → 装入槽位 → 刷多核缓存 → 传 `lmod_api` 调入口」，不含任何业务功能 | 固件侧改动极小且稳定，无需反复刷 NAND |
| **复用原厂 DFS，严禁抢 SDHCI** | RTOS 运行期通过原厂原生文件系统接口（`DFS_Open` / `DFS_Read` / `DFS_Close`）读卡，**绝不直接读写 `0x19820000` SDHCI 寄存器** | 避免与原厂 SD DMA/中断驱动冲突导致死锁或卡文件系统损坏 |
| **三重熔断防死循环** | ① 拔掉卡槽 1 SD 卡自动静默跳过；② 冷启动按住物理安全键（如 `DISP` 或 `垃圾桶`）跳过；③ 文件头 `magic / target_fw / load_va / size / crc32` 任一不符直接放弃加载 | 杜绝坏插件把相机锁死在开机重启环里 |
| **永不写黑名单硬编码** | 宿主 `lmod_api->patch_*` 内置拒绝区间：`eep` 持久化副本 `0x1_0F81_0000..0x1_0F91_63FF`（[docs/128 §7.1](../07-references/128-外部项目Lightbulb评估与可借鉴点.md)）、NAND/NFC、DDR 控制器、GIC、strap 等 MMIO | 防止插件误写持久化设置或硬件控制器 |
| **拍摄期零内存冲突** | **禁止**在正常拍摄/录像常驻插件中使用 `0x1_C27E_0000`（180 MiB `shared_commem.video` 视频环）；只使用全生命周期空闲且经核验的内存槽 | 防止一按录像键插件代码被视频编码器踩毁 |

---

## 2. 系统总体架构与冷启动流程

```mermaid
flowchart TD
    A["相机正常开机 -> RTOS Core0/1/2 初始化完成<br/>SD 卡槽 1 挂载完成回调 / 服务就绪"] --> B{"熔断 1: 安全键是否按下?<br/>(读 0x0D15xxxx GPIO 常量域)"}
    B -->|"是 (紧急跳过)"| Z["返回原厂流程<br/>0 补丁正常进入取景器"]
    B -->|"否"| C["调用 RTOS 原生 DFS 接口<br/>检查 SD1:/LUMIX/LOADER.CFG 或 AUTO.LMOD"]
    C -->|"无卡 / 无文件"| Z
    C -->|"存在模块"| D["读 64B lmod_hdr 并逐项强校验:<br/>1. magic == 'LMOD'<br/>2. target_fw == 0x0374<br/>3. load_va..end 落在白名单安全槽<br/>4. code_size + bss_size 不越界"]
    D -->|"失败 (记录错误码)"| Z
    D -->|"通过"| E["DFS_Read 载荷直接读入 load_va<br/>计算 CRC32 与 hdr.crc32 比对"]
    E -->|"CRC32 不符 (清零该槽)"| Z
    E -->|"校验通过"| F["清零 .bss 区间<br/>dc cvau -> dsb ish -> ic ialluis -> dsb ish -> isb"]
    F --> G["调用 int mod_main(const struct lmod_api *api)<br/>x0 = &g_lmod_api"]
    G --> H{"返回值 rc == 0 ?"}
    H -->|"是"| I["模块保持常驻或完成初始化返回<br/>相机进入正常取景器"]
    H -->|"非 0 (插件自报失败)"| J["宿主按回滚日志自动恢复该模块已打补丁<br/>再执行 ic ialluis 后返回正常取景器"]
```

---

## 3. 内存槽位规划（两档可选，严格分级）

依据 [docs/133](../01-specs/133-固件可用空间账本与rfs2安全扩容规范.md) 的实测空间账本，为 `.LMOD` 规划两档互不干扰的加载槽：

### 档 1：零 MMU 风险原生槽（P1/P2 首期优先落地，状态：`[PROVEN]`）
直接划定 `06_compress_pr` 原生已映射区域内未占用的洞（与 `mods/cinelike_a2/`、`mods/mp4lite_4k60/` 零重叠）：

| 区域 | 06 相对偏移（VA = `0x11CA36000 + off`） | 容量 | 用途 |
|---|---|---|---|
| 微加载器自身 `.text` | 选取 1 块独立 4 KiB 勘误洞（如 `06+0x0132384..0x0133364`，避开 A2 的 `0x818040`） | ~4,064 B（实际用 ≤ 2 KiB） | 常驻微加载器 + `g_lmod_api` 实现 |
| 插件代码槽（单模块 ≤ 4 KiB 或多模块每块 1 槽） | 从剩余 144 块 4 KiB 勘误洞中顺序划出 **16 块**（`SLOT_0..SLOT_15`，每块 `4,064 B`） | **64 KiB**（16 × 4 KiB） | 放短小精悍的 RTOS 补丁、Hook 逻辑、实验插件 |
| 插件数据 / `.bss` / 回滚表槽 | `06+0x21A7550..0x21BF268`（`dump_PAS_LNR` 调试字符串区，未被 A2 使用） | **97 KiB 连续 RW** | 放加载器状态、回滚日志、插件全局数据与大表 |

- **优点**：完全落在 `06_compress_pr` 原厂已建好的页表与可执行段内，**0 MMU 未知风险、100% 不与录像/ISP/Linux 冲突**。
- **局限**：单块代码槽上限 4 KiB，适合功能补丁与中小插件。

### 档 2：大块连续常驻槽（中大型插件，状态：`[INFERRED / 待 P0 核验 MMU]`）
- **候选物理地址**：`PA 0x4_02A0_0000..0x4_0360_0000`（RTOS 1:1 映射 `VA 0x1_02A0_0000`，共 **12 MiB**，建议先划 **4 MiB**：`0x1_02A0_0000..0x1_02E0_0000`）。
- **为什么干净**：
  - `slram1`（`rfs2`）起于 `0x4_016A_0000`，原厂实占 `18.18 MiB` 至 `0x4_028C_F000`（即使未来按 [docs/133](../01-specs/133-固件可用空间账本与rfs2安全扩容规范.md) 扩容 `rfs2` 到 20 MiB 也只到 `0x4_02AA_0000`）；
  - Linux 内核与物理内存始于 `0x4_0370_0000`；
  - 中间区间既不在 Linux `memory` 节点内，也不在 `rfs2` 有效内容内，更不在视频环 `0x4_C27E_0000` 内。
- **P0 必做核验**：在 QEMU 4 核 Loader1 启动后，通过 QMP 读取 RTOS `TTBR0_EL1` 页表中覆盖 `0x1_02A0_0000` 的 L2 描述符，核实其**是否已映射、缓存属性（Normal WB）及 `PXN/UXN` 执行权限位**；若默认置了 `PXN`，需确认 EL1 是否可改该 L2 项 + `tlbi vmalle1is` 或仅将此区作数据区。

---

## 4. `.LMOD` 二进制格式规范（64 字节固定头）

不引入复杂 ELF 动态链接器，复用 [tools/sd_recovery/build_sddat.py](file:///Users/zhaowenchao/work_space/lumix-firmware-research/tools/sd_recovery/build_sddat.py) 已经验证成熟的 Python ELF64 AArch64 静态链接器，由主机端工具 `tools/build_lmod.py` 直接生成 `.LMOD` 文件。

```c
#define LMOD_MAGIC      0x444F4D4CU /* "LMOD" */
#define LMOD_ABI_VER    1U
#define LMOD_FW_S5M2_37 0x0374U

#define LMOD_FLAG_AUTO_RUN      (1U << 0) /* 开机自动执行 mod_main */
#define LMOD_FLAG_KEEP_RESIDENT (1U << 1) /* 返回后保留槽位供 Hook 回调 */

struct lmod_hdr {
    uint32_t magic;         /* +0x00: 必须为 LMOD_MAGIC */
    uint16_t abi_ver;       /* +0x04: 必须 == LMOD_ABI_VER */
    uint16_t flags;         /* +0x06: LMOD_FLAG_* */
    uint32_t target_fw;     /* +0x08: 0x0374 (S5M2 V3.7)，不符即拒绝 */
    uint32_t min_api_ver;   /* +0x0C: 要求的宿主 API 最低版本 */
    uint64_t load_va;       /* +0x10: 链接基址（必须命中微加载器白名单槽） */
    uint32_t entry_off;     /* +0x18: mod_main 相对 load_va 偏移（4 B 对齐） */
    uint32_t code_size;     /* +0x1C: 紧跟在头后的载荷字节数（4 B 对齐） */
    uint32_t bss_size;      /* +0x20: 载荷后需清零的 .bss 字节数 */
    uint32_t crc32;         /* +0x24: IEEE CRC32(payload[0..code_size]) */
    char     name[16];      /* +0x28: ASCII 模块名（NUL 结尾，供日志记录） */
    uint64_t reserved;      /* +0x38: 必须为 0 */
}; /* 严格 64 字节 */
```

### 多模块配置文件（可选扩展）
- **极简模式**：卡槽 1 存在 `/LUMIX/AUTO.LMOD` 即直接加载单个模块；
- **多模块模式**：存在 `/LUMIX/LOADER.CFG`（纯 ASCII 文本，每行一个路径如 `/LUMIX/MODS/01_HELLO.LMOD`，`#` 开头为注释，最多 16 行），微加载器按顺序加载，且记录各模块占用的 `[load_va, load_va + code_size + bss_size)` 区间，**运行期同样执行零重叠检测**，重叠直接跳过并记错误日志。

---

## 5. 宿主 `lmod_api` 接口规范（版本解耦 + 内置写护栏）

插件入口签名固定为：
```c
int mod_main(const struct lmod_api *api);
```

宿主在 `06` 数据区导出只读跳板表：

```c
struct lmod_api {
    uint32_t api_ver;          /* 当前为 1 */
    uint32_t fw_ver;           /* 0x0374 */
    uint64_t scratch_va;       /* 可用临时数据缓冲 VA（如 64 KiB） */
    uint32_t scratch_size;
    uint32_t reserved0;

    /* 1. 安全运行期补丁原语（内置锚点比对 + 永不写黑名单 + 自动刷 I-cache + 记录回滚） */
    int  (*patch_u32)(uint64_t va, uint32_t expect_orig, uint32_t new_val);
    int  (*patch_bytes)(uint64_t va, const void *expect_orig, const void *new_bytes, uint32_t len);
    int  (*rollback_all)(void);

    /* 2. 多核缓存维护（dc cvau + dsb ish + ic ialluis + dsb ish + isb） */
    void (*flush_icache)(const void *va, uint32_t len);

    /* 3. SD 卡文件 I/O（封装 RTOS 原生 DFS） */
    int  (*file_read)(const char *path, void *dst, uint32_t max_len, uint32_t *out_len);
    int  (*file_write)(const char *path, const void *src, uint32_t len);

    /* 4. 观测与状态 */
    void (*log_line)(const char *msg);  /* 写入内存环形日志，可选落盘 /LUMIX/LOADER.LOG */
    uint32_t (*get_gpio_keys)(void);    /* 读取常电域物理按键快照 */
};
```

### `patch_u32` / `patch_bytes` 强制护栏（代码级写死在微加载器内）
1. **黑名单拒绝**：任何落在 `0x1_0F81_0000..0x1_0F91_63FF`（`eep` 内存副本）或 `< 0x1_0000_0000`（MMIO/低地址外设）的写请求直接返回 `-EPERM`；
2. **锚点 fail-closed**：写入前先读 `*va`，若不等于 `expect_orig` 立即返回 `-EAGAIN`，绝不盲写；
3. **回滚日志**：成功写入前把 `(va, orig_bytes, len)` 记入宿主回滚表（存 `06+0x21A7550` 数据区）；若 `mod_main()` 返回非 0 错误码，宿主自动逆序还原并刷 `ic ialluis`。

---

## 6. ARM64 编译与多核缓存红线

1. **插件与微加载器统一编译参数**（已在 [tools/sd_recovery/build_sddat.py](file:///Users/zhaowenchao/work_space/lumix-firmware-research/tools/sd_recovery/build_sddat.py) 验证）：
   ```bash
   clang -target aarch64-none-elf -ffreestanding -fno-builtin -fno-stack-protector \
         -mgeneral-regs-only -mstrict-align -mno-outline-atomics -fno-jump-tables \
         -Os -Wall -Wextra -c mod.c -o mod.o
   ```
   - `-mgeneral-regs-only`：禁止任何 FP/NEON 寄存器，防止破坏 RTOS 中断上下文；
   - `-mno-outline-atomics`：禁止 Cortex-A53 不支持的 ARMv8.1 LSE 原子指令；
   - `-mstrict-align`：禁止编译器合成非对齐访存。
2. **静态构建审计**（`tools/build_lmod.py` 自动执行）：
   - 0 个未定义外部符号；
   - 扫描 `.text` 确认 0 条 FP/NEON/LSE 指令；
   - `code_size + bss_size` 严格不超过所选槽位容量；
   - 自动写入 CRC32 与 `target_fw = 0x0374`。
3. **多核 I-cache 同步顺序**（Core 0/1/2 同跑 RTOS，**必须广播全核**）：
   ```asm
   // 按 64 字节步进清数据缓存到 PoU
   1: dc cvau, x0
      add x0, x0, #64
      cmp x0, x1
      b.lo 1b
      dsb ish
      ic ialluis       // Inner Shareable 广播清全部核 I-cache
      dsb ish
      isb
   ```

---

## 7. 与本仓库 `mods/` 架构及防回归门的对接

微加载器本身作为标准功能模块接入本仓库现有架构（[AGENTS.md](../../AGENTS.md)、[mods/README.md](../../mods/README.md)）：

- **代码组织**：
  - `mods/sd_loader/`：实现 `FirmwareMod`（`name = "sd_loader"`），注册到 `mods/registry.py` 的 `get_registered_mods()`；
    - 仅改动 `06_compress_pr` 的 **1 处挂钩指令（4 B）+ 1 块独立 4 KiB 勘误洞（如 `06+0x0132384`）+ 极小数据区头**；
    - 与 `mods/cinelike_a2/`（`06+0x818040`、`06+0x21ED360..0x21FEA80`）和 `mods/mp4lite_4k60/` **零字节重叠**，`compose_mods()` 自动保证全功能融合无冲突。
  - `tools/build_lmod.py`：通用 `.LMOD` 编译/链接/审计/打包工具（与具体相机功能无关，归属 `tools/`）。
- **静态回归（`verify_static()`）**：
  - 断言微加载器 4 KiB 洞首尾边界未越界、挂钩点原指令与跳转目标正确、`g_lmod_api` 表结构版本号与黑名单地址正确；
  - 运行 `python3 -m unittest mods/test_mods.py tools/test_boot_guard.py` 必须与 CineLike A2、MP4 Lite 4K60 全绿。
- **QEMU 端到端回归（追加到 `mods/verify_qemu.py`）**：
  - 全功能融合包（`A2 + 4K60 + sd_loader`）走原厂菜单 `Firmware Update` 刷入 NAND → `nand_boot_guard.py` 复核 → 冷启动跑完四组用例：
    1. **无卡 / 无 `.LMOD` 对照**：正常进取景器，A2 与 4K60 全部正常（零回归）；
    2. **最小正例 `HELLO.LMOD`**：SD1 放测试模块，写入 `/LUMIX/LOADER.LOG`（或内存哨兵字）并返回 `0`，确认模块真的执行且相机正常进取景器截图；
    3. **坏包负测试**：故意篡改 `HELLO.LMOD` 1 字节破坏 CRC32（或把 `target_fw` 改成 `0x0360`），确认加载器静默拒绝、相机仍正常进取景器；
    4. **回滚与熔断负测试**：测试模块打 1 条补丁后返回 `-1`，确认宿主自动还原原指令并正常开机；以及按住安全键跳过加载。

---

## 8. 分阶段实施路线与证伪标准

| 阶段 | 核心工作 | 产出与验收判据 | 证伪 / 止损条件 |
|---|---|---|---|
| **P0 前置逆向** | ① 在 `06_compress_pr` 反编译定位原厂 `DFS_Open / DFS_Read / DFS_Write / DFS_Close` 的准确 VA 与调用约定（参考 [docs/128](../07-references/128-外部项目Lightbulb评估与可借鉴点.md) 的 DFS 路径，**须在本仓库 `06_compress_pr_raw.bin` 独立复核**）；<br>② 定位 SD 卡槽 1 挂载完成后且主线程安全可重入的单一挂钩点；<br>③ 用 QEMU QMP 核实档 1（4 KiB 洞）在运行期的可写性（MMU 是否为 RWX 还是只读 RX）以及档 2（`0x1_02A0_0000`）的页表属性 | 产出地址与调用约定复核记录（全部标 `[PROVEN]`） | 若 `06` `.text` 在运行期是只读 RX（不可写），微加载器需先确认对应 L2/L3 页表项能否临时切写，或改由方案 C（EL3 `/SD.DAT`）预加载进 RWX 区 |
| **P1 离线工具与微加载器** | 实现 `tools/build_lmod.py`（复用 ELF64 链接器 + CRC32 + 指令审计）与 `mods/sd_loader/`；用宿主机 C 单测跑通头校验、CRC32、黑名单拦截、回滚表逻辑 | `unittest` 全绿，微加载器二进制 ≤ 2 KiB | 编译产出含 FP/NEON/LSE 或超 4 KiB 立即重构 |
| **P2 QEMU 全功能闭环** | 融合打包 `A2 + 4K60 + sd_loader` → 原厂升级器刷入 → `nand_boot_guard` → 冷启动跑通 4 组正/负用例 + 截图 | 日志/内存哨兵命中 + 4 组全绿 + A2/4K60 无回归 | 任一用例挂起或出现 SD 卡挂载报错，严禁进入 P3 |
| **P3 真机验证（需用户确认）** | 先用带 `loader1-optA` + `eep_fix=1` + `--real-hardware` 打包，提前确认手头已有活机演练通过的两文件救砖卡（[docs/131](../01-specs/131-两文件SD救砖卡-SD_DAT加固件BIN实现与验证.md)）；实机先跑无卡冷启动，再插含 `HELLO.LMOD` 的 SD 卡验证 `/LUMIX/LOADER.LOG` 生成与拍摄/录像正常 | 真机正常读写 SD 卡、拍照片与录视频无异常、拔卡即回纯净态 | 若真机与 QEMU 存在 DFS 栈深或缓存时序差异，立即拔卡恢复并用两文件卡/串口日志排查 |

---

## 9. 当前未覆盖边界（诚实声明）

1. **DFS 函数精确地址与调用约定尚未在本仓库完成独立复核**：[docs/128](../07-references/128-外部项目Lightbulb评估与可借鉴点.md) 仅确认了 Lightbulb 在服务模式下通过 DFS 读 `\BULB.TXT` 可行，但未在本仓库 `06_compress_pr_raw.bin` 上实测验证每个参数寄存器与返回码，这是 **P0 的第一优先级任务**。
2. **`.text` 洞在 RTOS 运行期是否为可写（RWX vs RX）尚未在真实 4 核 Loader1 下用 QMP 复核**：如果 RTOS 对 `06` 代码段设了 `AP[2]=1`（只读），则档 1 插件代码槽写入前需要 EL1 页表权限确认（或在 `06` 启动早期切权限），否则优先启用档 2 或 RWX 槽。
3. **跨官方大版本（如未来 V3.8 / V4.0）不通用**：`.LMOD` 头部强绑定 `target_fw = 0x0374`，跨官方固件版本必须重新定位并验证后才能提升 `target_fw`。
