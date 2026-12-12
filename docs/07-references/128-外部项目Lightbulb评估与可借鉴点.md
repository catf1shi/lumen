# 128 · 外部项目 Lightbulb 评估：哪些工程方法值得借鉴

> 评估对象：<https://github.com/LoredCast/lightbulb>（Panasonic DC-S5M2 / FW 3.7）
> 评估日期：2026-12-06　|　方式：**只读**仓库源码、文档与 CI 配置，未运行其代码、未接触设备
> 证据等级：**B**（对其公开文本/代码的解读；未在本仓库复测）
> 相关：[docs/100](../04-firmware-crypto/100-RAM-only功能补丁路线.md)（我们的 RAM 路线）、[docs/103](../01-specs/103-可刷入固件包制作与验证规范.md)（刷写规范）、[docs/110](../04-firmware-crypto/110-真机免拆机跳签与方案A防砖手册-外部记录.md)（真机防砖）
> 后续追踪（2026-12-10）：已基于 Lightbulb **OS 1.8 / Studio 2.5.0** 完成增量复评，并将所有经筛选的高价值可借鉴项（CLUT8 叠层与热键学习、运行期 `write_guard` 与 CI、`ISP_CLEAN`/`REC_MGR`、`T-Kernel/DFS` 约束及长期 `RAWREC.LMD` 探索）正式融入演进路线图 [mods/sd_loader/ROADMAP.md](../../mods/sd_loader/ROADMAP.md)；本文保留为 2026-12-06 首轮评估记录。

---

## 一、结论先行

**它是什么**：一个只针对 S5M2（MC8223）**固件 3.7** 的「RAM-only 运行时改造」项目，
由四部分组成：跑在相机上的 **Lightbulb OS**（AArch64 裸机程序）、跨平台控制端 **Studio**、
编号 B1–B25 的 **research 日志**、以及 USB/PTP **工具链**。

**强在哪**：

1. **把「失败免费」做成了工程体系**：所有改动只写 DRAM，拔电池 5 秒回原厂；
   并且有 write-class 分级、永不写区间、patch manifest、dry-run、自动回滚、回读校验。
2. **构建期静态审计 + 主机仿真 + HIL 验收门**：`make all` 会跑内存布局审计、
   host 测试和 13 道 HIL gate；CI 还检查「仓库里没有私货/版权物」。
3. **研究记录非常可复用**：`[PROVEN] / [INFERRED] / [UNKNOWN]` 三档、明确
   「哪些面没审计」「什么实验能证伪」、失败与更正都留在库里。

**弱在哪 / 不能照搬什么**：

1. 它的**固件容器/加密结论与我们的实测冲突**（见 §八），以我们 docs/98/112 为准。
2. 只做 RAM、**不做持久化与救砖**；我们做的 optA + loader1 是它没有覆盖的面。
3. 版本和机型锁死 3.7，地址不能平移到 S9 / S1M2E。
4. 仓库很新（2026-12-03 建，3 天内到 B25）、单人维护，部分结论带 AI 评审痕迹，
   **必须按我们自己的证据门复核**。

**最值得借的三件事**：

| 优先级 | 借什么 | 直接收益 |
|---|---|---|
| **P0** | 运行期**写安全模型**（write-class + never-write + manifest + dry-run + 自动回滚） | 把 RAM 实验的「误写持久化区」风险变成不可能 |
| **P0** | **构建期静态审计**（布局/地址/字节/产物哈希） | 我们的 patch 工具也有同样的「地址错一位就完蛋」问题 |
| **P0** | **RAM-only 实验回路**（512 B cave loader → SD 载入 payload → 执行 → 还原） | 功能先在 RAM 里验证，再决定要不要刷包，缩短迭代、降低变砖风险 |

另外两个值得单独记住的结论：

- **它怎么防砖**：只写 DRAM，并在工具层把 flash/EEPROM/引导链写**彻底禁用**；
  最坏情况是死机，拔电池 5 秒回原厂，不是「操作更小心」。
- **它把代码放在哪**：720 B 的 zero cave（`0x1_1FCF_0000`）+ 180 MiB 服务模式
  空闲视频环（`0x1_C27E_0000–0x1_CDBE_0000`），全部易失；**没有**持久化代码位置。

---

## 二、项目画像

| 维度 | 内容 |
|---|---|
| 定位 | S5M2 3.7 的自定义软件 + 开放研究 |
| 路线 | **只写 DRAM**；服务模式 `04DA:2370` + USB 触发；不写 flash/EEPROM/引导链 |
| 组成 | `s5ii_os/`（相机端 OS）、`studio/`（Qt/C++ 控制端）、`research/`（B1–B25）、`docs/`（启动链/内存图/关键地址）、`tools/`（USB/PTP） |
| 当前规模 | OS v1.7：**23 个 patch、30 个额外录制模式**；B10 修正出 **98 条 0x3C 步长的 descriptor 表**（ID `0x3B1–0x412`）与 **459 条 master quality 记录** |
| 成熟度 | 能跑 Doom、菜单、按键、声音、SD；4K120 / 6K Open Gate / 3K60 等已实测；**RAW 视频尚未成功** |
| 许可 | **GPL-2.0-or-later**（因为内含 Doom）；明确不发布固件、dump、反汇编清单 |
| 活跃度 | 2026-12-03 创建，2026-12-06 仍在推送；10 stars / 2 forks（评估时） |

它的安装/使用链路（对我们最有参考价值的一条）：

```
服务模式 04DA:2370
  → USB 把 ≤512 B stage-1 loader 写进 cave 0x1_1FCF_0000
  → 触发 op 0x66
  → loader 用 DFS 从 SD 读 \BULB.TXT（≤3 MiB）到 0x1_C440_0000
  → 清 D-cache / I-cache，切 4 MiB 栈，调用 payload
  → payload 返回后恢复 op 0x66 handler，相机继续正常跑
```

来源：`s5ii_os/loader/lantern_loader_payload.s`、`docs/S5II_BOOT_AND_SERVICE_STUDY.md`。

---

## 三、与我们仓库的对照

| 维度 | Lightbulb | 我们（lumix-firmware-research） | 判断 |
|---|---|---|---|
| 主路线 | RAM-only，零持久化 | 官方包最小替换 + policy=1 刷入；RAM 路线为辅助 | 互补，不是替代 |
| 目标 | 功能/玩法（NR、码率、Open Gate、RAW） | 格式逆向 + 可刷包 + 防砖 + 功能移植 | 我们更偏「落地与可恢复」 |
| 防砖 | 拔电池回原厂 | loader1-optA 持久救砖 + 启动链闸门 | 我们更强 |
| 覆盖 | S5M2 3.7 | S5M2 / S9 / S1M2E，多版本 | 我们更广 |
| 证据 | B1–B25 + 50 项 verifier + HIL | docs 98–127 + NAND 回读 + 冷启动截图 | 各有侧重；他们流程更产品化 |
| 容器/加密 | §3 结论与实测不符 | 58/58 h1 + 真机刷入验证 | **以我们为准** |
| 工具形态 | 相机端 OS + GUI + 一键安装 | Python 脚本 + QEMU | 他们体验好；我们可验证性强 |

---

## 四、值得借鉴（按优先级）

### P0-1　运行期写安全模型（最该抄的一张表）

**他们的做法**（`s5ii_os/tools/instruments/write_ladder.py`、`patch_lab.py`）：

5 级 write-class：

| 级 | 含义 | 约束 |
|---:|---|---|
| 1 | 只读 | 默认 |
| 2 | 易失 scratch，自动回滚 | 需 manifest |
| 3 | 只写可丢弃介质（SD/USB-SSD） | 持久介质另议 |
| 4 | 运行中结构体的易失写 | **必须 `approved=True`** |
| 5 | sensor 控制写 | 必须 `approved=True` + watchdog |

配套硬规则：

- **永不写**：flash / EEPROM / 校准 / 引导链；`op 0x9C`；`0x1_1FCF_0400+`；
  以及 **`0x1_0F81_0000 – 0x1_0F91_63FF`**（相机可保存的 settings 内存副本，
  见 B24）。
- 每个 patch 必须有 manifest：`target / expected_stock_bytes / proposed_bytes /
  context / restore / evidence / risk / approval`。
- **默认 dry-run**；真执行要 `--approve-volatile` **且** `approval=explicit-volatile-ok`。
- 一次只打一个 patch；先校验 stock 字节，失败即停；自动回滚并回读确认。

**我们怎么落地**：新增 `tools/write_guard.py`，作为所有 RAM/服务模式写工具的公共前置：

1. 内置 never-write 表：我们的 boot/NAND 约束 + 他们的 settings 区间；
2. 唯一白名单例外：`0x1_0F88801A`（policy 位），必须走 `PERSISTENT_POLICY`
   类、显式审批、写后回读——这是**故意持久化**，不是普通 patch；
3. manifest schema 与 `--dry-run` 默认；
4. 接进 `tools/rampatch.py`、`tools/patch_psm_*`、`tools/route50_recmode.py`
   等现有工具；
5. 回滚后 `ic iallu`（他们的已知坑：只写回不刷 I-cache，旧指令会继续跑）。

> 这一条与刚加的 `tools/boot_guard.py`（打包期）正好互补：
> boot_guard 管「刷进去的东西」，write_guard 管「运行期写的东西」。

### P0-2　构建期静态审计

**他们的做法**（`s5ii_os/tools/verify_layout.py`）：

- 解析 `lantern_mem.h`，断言所有内存区**落在已证明的空闲视频环内**且两两不重叠；
- 断言产物尺寸上限、栈/音频环对齐、DMA 不跨 64 MiB 窗口；
- `llvm-nm` 检查 0 个未定义符号；`llvm-objdump` 检查 **0 条 FP/NEON、0 条 LSE 原子指令**；
- 对比 golden 产物的 SHA-256，防止「悄悄改坏」。

**我们怎么落地**：新增 `tools/patch_guard.py`，对每个待执行的 patch/payload 做：

- 目标地址在允许的易失窗口内（不落在 boot/NAND/EEPROM/settings）；
- `expected_stock_bytes` 与 `work/dec` 的明文逐字节一致；
- 指令 4 字节对齐、长度一致；
- payload 无未定义符号；按目标核约束禁用 FP/SIMD；
- 产物 SHA-256 写进 manifest，回读时复核。

### P0-3　RAM-only 实验回路（功能先验证，再决定刷不刷）

**他们的做法**：≤512 B stage-1 loader + `\BULB.TXT` + op 0x66，把「跑自己的程序」
变成一次 USB 触发；程序返回后相机照常工作，拔电池即清零。配置和 patch 列表放 SD，
每次启动重新加载。

**我们怎么落地**（建议先在 QEMU 做，再上真机）：

1. 在 `s5m2-emulator` 里模拟「服务模式收到 cave 写入 + 跳转」；
2. 用我们已有的 `0x76` 写原语把 512 B loader 送进 cave；
3. loader 从 SD 读一个 payload（先做最小：读一个寄存器、写日志到 SD、返回）；
4. 验证「返回后相机不死、下次冷启动无残留」；
5. 再用它跑 4K60 MP4 Lite 的**表/门控 A/B**：同一份 RTOS 明文，RAM 里试表，
   截图确认菜单/取景器/录制，再决定是否打进包。

**收益**：现在一次「打包含 → 写卡 → 刷入 → 冷启动 → 截图」是小时级；RAM 回路是分钟级，
而且失败免费。**风险**：执行任意代码可能把 RTOS 跑飞（丢录制、需拔电池），
所以必须配 P0-1 的 watchdog + 自动回滚；地址只对 3.7 有效。

### P1-1　研究记录规范

他们的每条日志都有：

- 日期、来源（dump / 源码 / 实测）、`[PROVEN] / [INFERRED] / [UNKNOWN]`；
- **「哪些面没审计」** 与 **「什么实验能证伪」**（B10 的 §6、启动链报告的 §6）；
- 失败与更正都保留（B9 的 20 字节解析错、B10 更正；B24 公开「三个 patch 误写
  eep_fix，已移除」）。

**我们怎么落地**：给 `docs/` 加一个模板 `docs/TEMPLATE-研究记录.md`，并在
`AGENTS.md` 的文档约定里写「新结论至少要有：证据等级、证伪方法、未覆盖范围」。
我们已有证据等级，但「证伪方法」这一栏经常缺。

### P1-2　主机仿真 + 独立校验

- **host 版内核**：同一份 C 代码编到 x86_64 跑测试，跑通了再上相机。
- **Mock 相机**：`--mock` + 注入 USB 超时，回归「超时→indeterminate→去重」。
- **独立消费者**：`artifact_consumer.py` 不 import 主工具，只按 SHA-256 校验产物；
  篡改一个 CSV 就报错。
- **C 与 Python 逐字节 parity**：manifest 两边生成，比 SHA。

**我们怎么落地**：给 `tools/put_package_on_card.py`、`nand_boot_guard.py` 加
`--mock`（用一份小 NAND fixture）；把「卡上==本地」「NAND 回读」的报告做成
带 SHA-256 的 JSON，再用一个**不 import 主工具**的 `verify_report.py` 复核。

### P1-3　CI

他们的 CI 做四件事，成本不高但很值：

1. `scripts/check_public.sh`：**仓库里不能有私有/版权物**（我们没有固件入库，正好需要）；
2. build + **safety audit** + host 测试；
3. `s5ii_os/tools/test_*.py` 全跑；
4. `cmp` 检查「Studio 里带的 loader 和 OS 构建出来的一致」。

**我们怎么落地**：加一个最小 workflow：`python3 tools/test_boot_guard.py`
+ 合成 UPD 的 boot_guard 用例 + `check_public.sh`（禁止 `*.bin`、dump、密钥）
+ 文档死链检查。不需要 179 MB 官方包。

### P1-4　失败模式与恢复文档

他们公开列「known problems」：USB 超时、旧备份不复检、restore 不刷 cache、
相机接受 60 MB 地址且中途才报错、restore 静默跳过被 blocked 的格子……
并配 `docs/status/RECOVERY.md` 与「拔电池 5 秒」规则。

**我们怎么落地**：每个会写设备的工具（`rampatch`、`nand_inject`、`put_package_on_card`）
文档末尾加「已知失败模式 / 恢复步骤 / 判定是否回原厂」。这比只写 happy path 有用得多。

### P2　其他

- **模式依赖矩阵**：他们的 30 个模式之间有互斥（6K XPan 与 3K Open Gate 等），
  在 UI/Studio 里互相禁用。我们的 4K60 档位也会和原厂档位抢同一张表，值得做一个
  `modes_dep.py` 生成冲突矩阵。
- **demo mode**：Studio 不接相机也能演示；我们的 QEMU 截图已经承担这个角色，
  但如果要给别人用，一个 `--demo` 很有价值。
- **文档站**：他们用 GitHub Pages 发布安装指南/怪癖；我们 docs 已是 Markdown，
  加一个静态生成即可。

---

## 五、它怎么防砖：把不可逆操作从系统里删掉

它的防砖不是「操作小心」，而是**只写 DRAM，并把持久化写入在工具层彻底禁用**；
最坏情况是死机，拔电池 5 秒回原厂。

### 5.1 根本前提：不碰什么

| 不碰的东西 | 避免的后果 |
|---|---|
| NAND / flash（`program`、`loader1`、`.UPD`） | 不会半写、不会掉桩、不会破坏引导链 |
| EEPROM / 校准分区 | 不会写坏机身参数 |
| 引导链（Mask ROM → loader1 → RTOS） | 不参与、不修改 |
| 签名 / CRC / 目录 | 完全不碰，所以不需要跳签 |

### 5.2 六道具体防线

| # | 防线 | 做法 | 证据 |
|---:|---|---|---|
| 1 | **入口用代码洞** | ≤512 B stage-1 loader 放进 `0x1_1FCF_0000` cave；进入即恢复 op `0x66` handler 原厂字 `0xAA0003E4`，跑完跳回 `0x1_1FCF_02D4` | `lantern_loader_payload.s` |
| 2 | **写权限分级** | write-class 1–5：只读 → 易失 scratch（自动回滚）→ 只写可丢弃介质 → 运行中结构（需 `approved=True`）→ sensor 控制（需审批 + watchdog） | `write_ladder.py` |
| 3 | **永不写表 + 禁用操作** | `persistent_camera_write=True` 直接 `PermissionError`；禁 `op 0x9C`、高环 `op 0x48`、旧机型 VA、`0x1_1FCF_0400+`、`0x1_1FCF_2230` | `write_ladder.py` |
| 4 | **先验货、再动手、能回滚** | manifest 必填 `target / expected_stock_bytes / proposed_bytes / context / restore / evidence / risk / approval`；默认 dry-run；先比对原厂字节；一次一个 patch；写后回读；自动 restore；`ic iallu` | `patch_lab.py` |
| 5 | **构建期审计 + 负例** | 内存区必须在已证明空闲窗口内且互不重叠；尺寸/对齐/符号/指令检查；HIL 用例专门断言「违规写会被拒绝」 | `verify_layout.py`、`hil_test.py` |
| 6 | **版本锁死 + 恢复** | `fw_id != MC8223-FW3.7` 直接拒绝；出问题拔电池 5 秒（关机不够） | `write_ladder.py`、README |

### 5.3 它自己承认的边界

- 防的是**持久砖**，不是「绝不宕机」：写运行中的 RTOS 代码可能卡死，只是拔电池能恢复。
- 相机对 USB 写地址很宽容（约 60 MB 范围都收，写到坏地址才中途停）——
  安全靠**工具层**，不是硬件。
- **B24 发现过一次假设被打破**：3 个 NR patch 写进了 `0x1_0F88_xxxx`
  （eep_fix 的内存副本），而相机有保存这段内存的代码，理论上可能持久化。
  他们随后删除这 3 个 patch，并把 `0x1_0F81_0000–0x1_0F91_63FF` 整段拉黑。
- 因此官方措辞也只是「should never do anything that can't be undone with a
  battery pull」，不是「绝对不可能损坏」。

### 5.4 对我们的启示

- 我们的 RAM 工具（`0x76` / `0x9B` / `0x5C`）目前没有这层写权限/manifest/回滚，
  应补 `tools/write_guard.py`（见 §四 P0-1）。
- 我们的刷机路线是**故意持久化**（policy=1 + loader1-optA），不能套「永不写持久区」；
  正确做法是两套风险模型分开：
  - `boot_guard.py` / `nand_boot_guard.py` 管「刷进去的东西」；
  - `write_guard.py` 管「运行期写的东西」，`0x1_0F88801A` 作为唯一显式白名单的
    持久化例外（审批 + 回读）。

---

## 六、它把代码放在哪：720 B cave + 180 MiB 空闲视频环

它找到了**两级**可执行区域，都是 DRAM，拔电即清；**没有**找到持久化代码位置
（README 明确把「Stays installed after a battery pull」列为 Later）。

### 6.1 第一级：720 B 的 zero cave（小引导）

位置：`0x1_1FCF_0000 – 0x1_1FCF_02CF`（非缓存别名 `0x4_1FCF_...`），
正好 **720 B**，紧贴服务模式 `op 0x66` handler（`0x1_1FCF_02D0`）之前。

| 偏移 | 用途 |
|---|---|
| `+0x000–0x1EF` | stage-1 loader（≤512 B，当前约 496 B） |
| `+0x200` | `param0` |
| `+0x210` | `\BULB.TXT` 路径 |
| `+0x220` | DFS 文件句柄 |
| `+0x240–0x298` | 保存寄存器 / 返回地址 / 状态面包屑 |
| `+0x2A0–0x2CF` | 栈指针、返回 PC、状态字 |

`0x1_1FCF_0400` 往后是**活着的 service handler / USB dispatcher**
（`0x1_1FCF_2230`），他们明确列为「绝不写」。

### 6.2 第二级：180 MiB 空闲视频环（大载荷）

位置：`0x1_C27E_0000 – 0x1_CDBE_0000`（PA `0x4_C27E_0000`，大小 `0xB40_0000`）。
他们的判据是：**服务模式下 Linux 录像管线不工作，整段读回 `0xFF`**；
MMU 的 `L2[14]`（缓存）与 `L2[38]`（非缓存）都映射为 RWX。

当前 v1.7 的划分（`lantern_mem.h`，`_Static_assert` + `verify_layout.py` 双重断言）：

| 用途 | 起始 | 大小 |
|---|---:|---:|
| Doom WAD 窗口 | `0x1_C27E_0000` | 28 MiB |
| **可执行 payload 槽** | **`0x1_C440_0000`** | **4 MiB（loader 上限 3 MiB）** |
| 专用栈 | `0x1_C480_0000` | 4 MiB（SP `0x1_C4BFFF0`） |
| 内核堆 | `0x1_C4C00000` | 8 MiB |
| 数据集 | `0x1_C5400000` | 16 MiB |
| 采样环 | `0x1_C6400000` | 4 MiB |
| 导出缓冲 | `0x1_C6800000` | 8 MiB |
| Doom arena | `0x1_C7000000` | 28 MiB |
| 日志 / 状态 / 命令 / IPC（非缓存） | `0x1_C8C00000` | ~256 KiB |
| 显示后台缓冲 | `0x1_C8C50000` | 1 MiB |
| 帧池 | `0x1_C8D60000` | 36 MiB |

其中 `0x1_C8C0_F000` 是 152 B 状态页、`0x1_C8C0_F100` 是 3840 B 命令页：
**host 用 `0x75` 读、`0x76` 写**，相机端用非缓存别名 `0x4_...` 访问。

### 6.3 怎么证明这块地是空的

1. 服务模式下整段读回 `0xFF`；
2. MMU 表确认 `L2[14]` / `L2[38]` 映射且 RWX；
3. 踩过 `op 0x48` 的 `sxtw` bug（`0x1_1FCE_E5C8`）：bit31=1 的地址（正好包括
   `0x1_C...`）会被符号扩展成 `0xFFFFFFFFC27E0000` 直接崩；修掉后才敢用
   `0x75`/`0x76` 访问高环；
4. 在 Freedoom / EVTSCAN 实测里，DFS 载入到 `0x1_C440_0000`、栈到
   `0x1_C4BFFFF0`、堆到 `0x1_C8BFFFFF` 全部稳定。

### 6.4 限制与对我们的用法

- 两块都是 DRAM：拔电池就没，**不是持久化改装**。
- 180 MiB 环的「空闲」前提是**服务模式/录像管线不工作**；正常录制时它是视频环。
- 地址只对 **3.7** 成立。
- 对我们的 [docs/100](../04-firmware-crypto/100-RAM-only功能补丁路线.md) 来说，这份内存图正好是
  「`0x76` 往空闲 DRAM 写」的具体候选：`0x4_C27E_0000–0x4_CDBE_0000`
  可先在 QEMU 复核，再做真机 RAM lab；720 B cave + `op 0x66` 是最省事的入口。
- 他们踩的 `op 0x48` bit31、`0x75/0x76` 缓存一致性规则（`dc ivac` /
  `ic ialluis`、`0x4_...` 上不要用 `stp`），应直接进我们的工具防坑清单。

---

## 七、可直接交叉验证的技术情报

这些是「事实/地址」，不是代码，价值最高，但都要在我们自己的 dump 上复核。

### 7.1 B24：eep 内存副本与保存路径（解释我们的 policy 地址）

| 内存 VA | 大小 | flash（相对 boot 分区） | 保存 option |
|---|---:|---:|---|
| `0x1_0F81_0000`（ow） | `0x20000` | `0x61A0000` / `0x61C0000` | 0,1 |
| `0x1_0F85_0000`（adj） | `0x20000` | `0x61E0000` | 2 |
| `0x1_0F87_0000`（fix） | `0x20000` | `0x6200000` | 3 |
| `0x1_0F89_0000` | `0x200` | `0x6220000` / `0x6240000` | 4,5 |
| `0x1_0F89_0400` | `0x3000` | `0x6260000` / `0x6280000` | 6,7 |
| `0x1_0F89_6400` | `0x30000` | `0x62A0000` | 8 |
| `0x1_0F8C_6400` | `0x50000` | `0x62E0000` | 9 |

**交叉验证**：把上表加上 `0x20000`（boot 分区在 NAND 的起点）后，与我们的
包内布局逐项吻合：

```
eep_ow_a 0x61C0000 / eep_ow_b 0x61E0000 / eep_adj 0x6200000
eep_fix  0x6220000 / eep_act 0x6240000 / eep_exp 0x6260000 ...
```

⇒ 两个独立来源对 eep 布局一致；**他们的 “flash” 地址是相对 boot 分区起点的**，
不能直接和我们的 NAND 逻辑偏移比较。

**对我们的意义**：

- `0x1_0F87_0000 + 0x1801A = 0x1_0F88801A` 正是我们 policy 位所在的 eep_fix
  内存副本；他们的「保存路径」清单（`0x1_1CF4_4630`、`0x1_1CF4_46E0`、
  `0x1_1CFA_BEB0`、`0x1_1D02_3C10`、`0x1_1CE7_4E30`）给了我们解释
  「为什么这个地址敏感」的反汇编入口。
- 他们把所有 `0x1_0F81_0000–0x1_0F91_63FF` 列为**永不写**，是因为三个 NR patch
  误写这里、可能被相机保存。我们的 policy 写是**故意**的，必须走显式白名单，
  不能滥用成「反正能写」。

### 7.2 B10 / KEY_ADDRESSES：录制档位的三张表

| 表 | 地址 | 规模 |
|---|---|---:|
| Quality 选择函数 | `0x1_1CF7DD90` | — |
| Quality 选择表 | `0x1_1E7480EC` | — |
| Descriptor 表（R 组） | `0x1_1E6CA8D8`，`0x3C` 步长 | **98 条，ID `0x3B1–0x412`** |
| Master quality 表 | `0x1_1FA4ECE0`，`0x28` 步长 | **459 条** |
| Encoder mode 表 | `0x1_1DC30000` / `0x1_1DC3D000` 附近，`0x60` 步长 | — |

已知映射：`0x0158→0x3B1`、`0x0159→0x3B3`、`0x015B→0x3B7`、`0x0167→0x409`、
`0x01EF→0x40F`、`0x01E4→0x3DD`；3.8K MP4 Lite 的 stock quality 是
`0x0347 = mp4lite_30p_50mbps_3_8k_10bit`。

**对我们的意义**：这正是我们加 4K60 MP4 Lite 时要动的「格式门控」上游。
我们的 docs/107/121 走的是 psm NetType + RTOS 模式表；他们给出的 descriptor /
master quality 表可以**交叉核对**：4K60 50M 是否被 descriptor 的 profile/bitrate
字段挡住、`0x01F9` 类 ID 在 98 条表里对应哪一条。建议做一次只读对照，
把结论补进 docs/107。

### 7.3 B25 / B23：噪声与锐度 patch 目录（23 个）

给了每条 patch 的**原厂指令字 → 目标指令字**，例如：

```
0x1_1DA61254  39400022 -> 52800002   （空间降噪）
0x1_1DAC1698  33000062 -> D503201F   （高光/阴影彩色抑制）
0x1_1DAC4F44  B9330002 -> B933001F   （肤色平滑）
0x1_1CF7F9B4  1A801294 -> D503201F   （5.9K/6K 30 分钟限制）
```

**对我们的意义**：这是一份现成的「功能候选清单」。如果我们想做
「全禁用降噪/锐度」或「6K 不限时」的可刷包，可以逐条在我们的
`program` 明文上复核原厂字，再按 docs/103 打包装箱；注意其中有 3 条
（`tdnr_bldof`、`raw_elf`、`tdnr_wght`）**会写持久化区**，他们已经删除，
我们更不能要。

### 7.4 Sensor timing / Open Gate

他们把 sensor timing 表 `0x1_1EADAC00` 的 **3 行未使用项**复用，派生出
3K Open Gate 60p、2K Open Gate 120p、6K XPan 等模式；这与我们 docs/107
「加档位要同时动 sensor 时序」的判断一致，可作为 4K60 全幅读出的参考。

### 7.5 它怎么解锁录制格式（机制链）

**一句话**：不碰编码器实现，改的是「菜单表 + 白名单 + QID 描述符 + 传感器/ISP/
编码器参数表」，让相机自己认为这个档位合法；全部是 RAM 写，拔电即回原厂。

```
Rec File Format 列表
  → MOV 菜单表 + 白名单
    → QID
      → descriptor（98 条 × 0x3C）
        → encoder mode record（0x60 B）
          → HEVC TILE / HDR+bitrate / sensor drv / timing row
            → ISP crop / LV aspect / VCL sizes
```

**两类做法**：

1. **固件里本来就有，只是被菜单/白名单挡住**（All-Intra 44 条、ProRes 行）
   → 复制原厂表到 `0xFF` 填充区，追加 QID，改指针：
   - MOV 菜单表：`0x1_0FA00338`（76 行，59.94 Hz）/ `0x1_0FA00808`（42 行，50 Hz）/
     `0x1_0FA000C8`（38 行，24 Hz）；
     副本放 `0x1_028CF000` / `0x1_028D0000` / `0x1_028D1000`（slram1 的 `0xFF` 填充），
     指针 `0x1_1CB4AA68` / `AA30` / `A9F8`。
   - 白名单：`0x1_1E7570E0` / `7230` / `7060` →
     `0x1_028CFA00` / `0x1_028D0A00` / `0x1_028D1A00`；
     指针 `0x1_1D001B00/1D50`、`0x1_1D001AF0/1D40`、`0x1_1D001AF8/1D48`。
   - 旧的副本位置 `0x1_C8C0C000` 落在图像缓冲里，录制会覆盖 → 已迁走。
   - 相机在 `0x1_0F9FF098` 重建实时列表（上限 215 行）；刷完要切一次
     Rec File Format（MOV↔MP4）让菜单刷新。
2. **固件里没有这个几何**（3K Open Gate、6K XPan 60p、2K Open Gate 120p、
   FF 12-bit 4K）→ **复用 IMX410 已有读出行**，再补参数：
   - sensor drv 由 `0x1_1EAB4C30` 的 LUT 槽决定：6K XPan=`0x0B`、3K OG 60p=`0x07`、
     2K OG 120p=`0x05`、FF 12-bit 4K=`0x12`。
   - timing 表 `0x1_1EADAC00`，16 B 一行 `{drv, fps×100, 0, ptr}`，查表
     `0x1_1D3A99B0`；**没有对应行就静默回落 59.94p**。他们用 mode `0x02`
     的 3 个空闲行补了 2K100 / XPan24 / 3KOG24；3K CinemaScope 120p 一开始黑屏 2 s，
     就是因为 `0x14` 没有 119.88p 行，改用 `0x16`。
   - 还要补：ISP crop（`0x1_1EABEFE0 + grp*0x38 + asp*8`）、
     LV aspect 表（`0x1_1EAC99F0` 等）、VCL 宽高常量（`0x1_1F537130…`）、
     HEVC TILE 表（`0x50` B/条，必要时在 66 B 未引用 `.rodata` 槽里生成新
     rects/rows 再改指针）。

**必须同时松开的门**：

| 门 | 地址 | 改法 |
|---|---|---|
| All-Intra >799 Mbps | `0x1_1D064F08` `cmp w0,#799` | → 4095 |
| ProRes 格式项 | `0x1_0F9FEF48` 首项 `0x0B`(MP4 Lite) | → `0x09`(ProRes) |
| ProRes 尺寸门 | `0x1_1D064EC8` `cmp w0,#4` | → 8（C4K/3.3K 过，5.8K 不过） |
| 600 Mbps 卡速门 | `0x1_1CF8546C` | 不动（仍需 V90） |
| 5.9K/6K 30 分钟 | `0x1_1CF7F9B4` | → NOP |

**执行方式**：不是逐条 `0x76`，而是把最多 1800 条写操作放进 staging
（`0x1_C8C04000`），由 cave 里的 496 B **guarded commit stub** 一次性提交；
提交前整段回读校验，提交后 `dc cvac` + `ic ialluis` 刷所有核；stub 在片上
硬性限制可写范围（排除 EEPROM `0x0F80..0x0F90` 和 cave `0x1FCF..0x1FD0`）。
仍需备份/restore，且预检 `model=0x0157 / fw=0x0374 / NR10=0xA680`。

**已验证 / 未验证**：

- ✅ 6K XPan 48/60p、3K Open Gate 48/60p、FF 12-bit 4K 48p、2K Open Gate 120p、
  full-height 4:3 48p、All-Intra C4K 29.97p 400M、FHD ProRes 422/HQ。
- ❌/未测：3K CinemaScope 120p（时序错→黑屏 2 s）、full-height 4:3 中心接缝、
  全传感器模式 live view 拉伸（录制正常）、>FHD ProRes。

**对我们的意义**：这正是 docs/107/121 那条「档位 = 菜单 + 门控 + 模式表 + 时序」
链路的运行时版本。可直接对照的三点：① 哪些 QID 是「本来就有、只差菜单」；
② timing 缺失会静默回落 59.94p（解释很多“为什么帧率不对”）；③ 高分辨率/高帧率
必须同时改 HEVC TILE（多 slice），否则编码器会 watchdog。

### 7.6 与我们 4K60 MP4 Lite 路径的对照

我们的 4K60 是 **APS-C / 3840×2160 / 59.94p / 50 Mbps / 10-bit / 4:2:0**；
路径见 [docs/107](../03-features/107-MP4Lite-4K60-50M-S9规格实现.md)、[docs/121](../03-features/121-新增录制规格入口-五层表与包层.md)。

| 维度 | 我们（docs/107/121） | Lightbulb |
|---|---|---|
| 载体 | 官方包静态改，刷入后持久 | RAM 动态改，拔电还原 |
| 菜单入口 | **复用 `01F9` 键**：`0x81F8→0x01F9` + 改行字段 | 复制 MOV 菜单表/白名单，**追加 QID**，改指针 |
| 模式定义 | **新增 `RecMode 0x391`** + 私有 `RCP 0x11BD`（06u `0x1C98028` / `0x132418`） | 优先复用已有 QID/encoder record；没有才合成 |
| 分派 | 12 张 RCP 分派表 + 5 个分类入口指向 `0x11BD`；`06u:0x550108` `CBNZ→NOP` | 菜单/白名单指针 + descriptor/encoder 表 |
| 传感器/时序 | **不动**：APS-C 4K59.94 本来就有读出行 | 新增几何才动 drv LUT / timing / crop / LV / TILE |
| 显示 | `postboot1_r#7` 三条资源 + `osddata` 图元 | UI 列表 RAM 副本 + LV aspect 表 |
| 验证 | QEMU 冷启动 + 截图 + NAND 回读 | 实机录像 + ffprobe + 回读 |

**结论：目标链相同，路线不同。**

- 相同的是层：都要过「菜单/白名单 → QID → 描述符 → 编码器/传感器」。
- 不同的是实现：我们是**新造一个 RecMode、复用旧菜单键**；他们是**把已有 QID
  放进菜单/白名单**，只有固件里没有的几何才去合成传感器/编码器表。
- 我们的 4K60 不需要 timing/TILE，是因为 APS-C 4K59.94 是原厂已有读出行；
  他们的 3K Open Gate / 2K 120p / 6K XPan 60p 才需要那套合成工作。
- 反过来说：如果我们要做 **4K60 全幅 / 4K120 / 6K60**，就会撞上他们的
  timing / TILE / crop / LV 问题，那时应先用 RAM lab A/B，再打包。

**可借的四点**：

1. 先用 B10 的 98 条 descriptor 表确认是否存在「4K60 50M MP4 Lite」的现成
   QID/encoder record；若有，可能有一条比「新造 `0x391`」更短的路线。
2. 验收加 **ffprobe**：确认 `3840×2160 / 59.94 / 50 Mbps / 10-bit / 4:2:0`，
   而不是只看菜单出现（我们已有 docs/115 的验收单，可补这一项）。
3. 未来加变体时，把 **sensor timing 行、HEVC TILE、ISP crop、卡速门、时长门**
   补进 docs/121 的五层表，作为第六/七层检查。
4. 运行期 A/B：用 cave + commit stub 先试 `0x391`/RCP/bitrate 组合，再决定是否刷；
   这样一次表项错误不会变成一次刷机。

---

## 八、不能照搬 / 必须复核

| 项 | 他们 | 我们 | 处置 |
|---|---|---|---|
| 容器加密 | §3 写「AES-CTR 类、12 B nonce」 | **5 轮 AES-128-CBC、16 B IV、`off+0x200`**，58/58 h1 通过 | 以 docs/98/112 为准 |
| 签名 | 「modified packages fail the signature check」 | policy=1 已真机刷入无签名包（docs/110/119） | 他们的结论已过时 |
| SD 自启 | 「stock 未发现 body-code autoload」 | stock 确实没有；但我们用 **optA 主动加了** Boot ROM Mode 2/3 救砖路径 | 不冲突，别被「0 autoload」劝退 optA |
| flash 偏移 | 相对 boot 分区 | NAND 逻辑偏移 = 他们 + `0x20000` | 比较前先换算 |
| 永不写区间 | 含 `0x1_0F88801A` | 这是我们 policy 位的目标 | 加显式白名单，不能整体照抄 |
| 版本 | 只 3.7 | 3.7 + S9 + S1M2E | 地址表不可平移 |
| 许可 | GPL-2.0-or-later（含 Doom） | **本仓库暂无 LICENSE** | **不要直接拷代码/长段文字**；事实、地址、结论可引用并注明来源；如需复用代码，先补 LICENSE 并做 GPL 兼容评估 |

另：仓库 3 天做到 B25、文本里出现 Astra/Neon 评审，研究密度极高但**独立复现次数少**。
把它当「高质量线索库」，不要当「已验证结论库」。

---

## 九、建议的落地顺序（具体到本仓库）

| 顺序 | 动作 | 产出 | 成本 |
|---:|---|---|---|
| 1 | `tools/write_guard.py` + manifest schema，接进 `rampatch.py` | RAM 写操作全部先过 never-write/审批/回滚 | 1–2 天 |
| 2 | `tools/patch_guard.py`：地址窗口 + stock 字节 + 对齐 + SHA | patch 静态审计，可进 CI | 1 天 |
| 3 | CI：`test_boot_guard` + `check_public.sh` + 文档死链 | 每次提交自动跑 | 半天 |
| 4 | QEMU 内做 cave loader 原型（0x76 写 + 跳转 + 返回） | RAM 实验回路，先不碰真机 | 2–3 天 |
| 5 | 用 RAM 回路 A/B 一次 4K60 表/门控 | 减少一次「打包→刷入」大循环 | 1 天 |
| 6 | 只读对照 B10 的 98 条 descriptor 与 docs/107 | 补全 4K60 的格式门控解释 | 1 天 |
| 7 | `docs/TEMPLATE-研究记录.md` + AGENTS 约定 | 新文档带证伪方法/未覆盖范围 | 半天 |
| 8 | 失败模式/恢复段落补进各写设备工具 | 降低误操作 | 半天 |

> 不建议现在做的：直接移植他们的 Studio/OS 代码（GPL + 地址绑定 + 维护成本）；
> 也不建议把他们的「never-write」表原样抄进来（会挡掉我们的 policy 写）。

---

## 十、一句话总结

**Lightbulb 的价值不在「它改了哪些地址」，而在「它把危险的 RAM 改造做成了有分级、
有审计、有回滚、有 CI、有失败记录的工程」**。我们的刷写/防砖体系比它强，
但运行期写安全、静态审计和快速实验回路这三块，正好补上我们的短板。
把它当**方法论文档 + 线索库**，按我们自己的证据门逐条复核，收益最大、风险最低。

---

## 附：主要来源

- 仓库首页与 README：<https://github.com/LoredCast/lightbulb>
- 启动链/服务模式研究：<https://github.com/LoredCast/lightbulb/blob/main/docs/S5II_BOOT_AND_SERVICE_STUDY.md>
- 内存图（180 MiB 环 / cave / 访问规则）：<https://github.com/LoredCast/lightbulb/blob/main/docs/S5II_MEMORY_MAP.md>
- 内存布局头（各区边界 + `_Static_assert`）：<https://github.com/LoredCast/lightbulb/blob/main/s5ii_os/include/lantern_mem.h>
- 关键地址：<https://github.com/LoredCast/lightbulb/blob/main/docs/KEY_ADDRESSES.md>
- B24（安全写入 / eep 保存路径）：<https://github.com/LoredCast/lightbulb/blob/main/research/RESEARCH_LOG_B24.md>
- B10（descriptor 表 / 3.8K MP4 Lite）：<https://github.com/LoredCast/lightbulb/blob/main/research/camera/b10/README_B10_MP4LITE_DESCRIPTOR_R1.md>
- write-class / patch manifest：`s5ii_os/tools/instruments/write_ladder.py`、`patch_lab.py`
- 构建期审计：`s5ii_os/tools/verify_layout.py`
- HIL 验收：`s5ii_os/tools/hil_test.py`
- stage-1 loader：`s5ii_os/loader/lantern_loader_payload.s`
- CI：`.github/workflows/ci.yml`
