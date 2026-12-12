# 148 · `PS_MGR` 与 A2 / LogC3 深度 ISP 审计及修复记录

> **审计基准**：`codex exec -s read-only -m gpt-6.2-astra -c 'model_reasoning_effort="max"'` 对照 S1M2E V1.5 (`work/dec_s1m2e_full/06_compress_pr_raw.bin`, `sha256[:16]=f740fec0febba3ae`, 基址 `0x11D3D6000`) 与 S5M2 V3.7 (`work/dec_v37_full/06_compress_pr_raw.bin`, `sha256[:16]=ab9e862d6f1010f7`, 基址 `0x11CA36000`) 逐指令核验
> **关联代码**：[`mods/photo_style_mgr/`](../../mods/photo_style_mgr)、[`mods/cinelike_a2/`](../../mods/plugins/cinelike_a2)、[`mods/arri_logc3/`](../../mods/plugins/arri_logc3)、[`mods/sd_loader/test_plugin_arch.py`](../../mods/sd_loader/tests/test_plugin_arch.py)、[`mods/verify_qemu.py`](../../mods/verify_qemu.py)
> **关联文档**：[docs/138](138-CineLikeA2插件化-CINEA2_LMD与纯L1双插件闭环验证.md)、[docs/143](143-S1M2E-ARRI-LogC3色彩管线与S5M2插件移植.md)、[docs/144](144-S5M2插件基础设施ABI7与PS_MGR照片格调服务重构.md)

---

## 1. 经独立核验确认安全 / 无误的项（PASS）

1. **已上卡的 LogC3 `06+0x80E430` Full-Range `mode=2` + 黑电平 `95`（`0x5F`）补丁**：
   - S1 `0x8B6588` 比较 `color_idx == 0x10` 后实跳 `0x8B717C`（先置 `w0=2`，写 3 组 `[-128, 1023]` clip、清第二控制字段，并在 `0x8B71A8..0x8B71AC` 写 `0x5F`）。
   - S5 原字 `0x39473A60`（`ldrb w0, [x19, #0x1CE]`）由 `ps_mgr_caves.h` 洞接管，保留原 Full-Range `x23/x24/x28/x30` 赋值与 `[x19+0x18]` 优先分支，写 `[x25+0x13E0]=2`、`[x25+0x14CC]=0`、6 个 clip 端点及 `0xB913E730`（`str w16, [x25, #0x13E4]`）；合流点 `0x80E488` 后 `x0/x1/x16/x17`/NZCV 均在使用前重写，`x30` 于 `0x80DB10` 保存、`0x80F458` 恢复，无活跃寄存器副作用。
2. **`0x424` 色彩记录布局与 `[0x0A0, 0x2F0)` 中段消费**：
   - 四组消费者在 S5 与 S1 上偏移 100% 同构（`+0/+0x002/+0x014`、`+0x026/+0x02C`、`+0x032/+0x044/+0x064/+0x08C/+0x164/+0x23C/+0x314/+0x3EC/+0x3F6`、`+0x3FE/+0x400/+0x412`）。
   - S5 `0x80E098..0x80E120` 明确遍历 4 块系数各 `0xD8` 字节（12×9 半字），A2 在 `[0x0A0, 0x2F0)` 比 S5 D2 多 173 个非零字节、LogC3 多 193 个，整条 `0x424` 搬运合理且有效。
3. **Arena 64 KiB 边界与 Seg 1 溢出装载**：
   - LMOD v2 默认分配器（[`s5m2_code_arena.h`](../../mods/sd_loader/s5m2_code_arena.h) / [`core_main.c`](../../mods/sd_loader/core_main.c)）按整块连续空闲空间分配；`CINEA2` 扩容 `0x424` 后（`0x11000`）若超出 Seg 0 剩余空间，后置插件整块干净溢出至 Seg 1（`VA 0x102AE0000`），实算 `R_AARCH64_ABS64` 重定位与 Path A `ADRP+ADD` 均在可达范围内。
4. **Tone 曲线资产完整性**：
   - S1 A2 `0x518A98` 四档引用 `0x67..0x6A` 共 8 条曲线，已完整提取；S1 Log `0x518FFC..0x519018` 引用 `0x65`（相邻 `0x66` 与之逐字节一致，`sha256[:12]=7c0845dd803e`），无需另补。

---

## 2. 修复前的 P0/P1 缺陷与待核项

1. **【P0 致命】Path B 3D LUT 缓存键 `0x1000C` 与 S5M2 原厂路径撞键**：
   - S5 `0x8147CC/810/834` 将完整记录 `+0x110` 写入 `[x25+0x30]`，`0x812108..0x812138` 对比 `record[+0x110]` 与 `cache[channel].id`；当 **ID 相同且 `ctx.u32[+0x10] != 0`** 时，`0x812204 → 0x7ECDF0 → 0x811C54` 保留旧 bank 并把更新标志清零（**不比对三个 LUT 平面指针或内容**）。
   - S5 原厂在 `[in+0x2C]==0x0B && [in+0x13]==0` 时经 `0x80FBD8 → 0x80FF70 → 0x81126C → 0x811298` 已占用 **`0x1000C`**（对应原厂 cube `0x1F4A430`，`sha256[:12]=e11aac1c7186`，而 LogC3 cube 为 `3d8d19f52733`）；S1 的 `0x10007/0x10009` 亦已被 S5 原厂 `0x811560/0x8116C8` 占用，且 `0x80FE84..0x80FEA4` 会构造 `0x10012 | (byte<<24)`。
   - **修法**：按不同 LUT 资产分配与加载顺序无关、且避开 S5M2 原厂占用（`0x10000..0x10012`）的唯一缓存键（例如 A2=`0x10013`、LogC3=`0x10014`）。
2. **【P0 高】LogC3 第一个 ISP Builder（`06+0x984708`）丢失活跃 `w2`**：
   - S5 原厂 `0x984708..0x984714` 同时计算 `w2 = (style - 10) & 0xFF` 与 `w0 = is_vlog`。当前 stub 命中仅置 `w0=1` 并跳 `0x984718`，导致下游 `0x98474C/754` 测试陈旧 `w2` 决定是否在 `0x984BF0/4BFC` 对 `+0x16/+0x18` 调用 `0x983490`（S1 `0xA4F7AC..0xA4F7B8 → 0xA4FDD0` 明确让 LogC3 走映射）。
   - **修法**：在 `0x984708` 命中路径同时设置 `w0 = 1` 与合法的 Log 家族 `w2 = 0`（满足 `<= 1`）。
3. **【P0 高】A2 漏失 `06+0x7FC0A4..0x7FC0B8` 17 半字 B2B 标定块**：
   - S1 `0x89E164..0x89E17C` 明列 A2/D2/V2 并写 17 个半字到输出 `+0x7C..+0x9C`；S5 同构点 `0x7FC0A4..0x7FC0B8` 只认 D2/V2（命中后 `0x7FC0BC..0x7FC148` 读取本机 tuning `+0x125D0..+0x125E0`），未在原有 8 处 Cinelike DR hook 中覆盖。
   - **修法**：将 `06+0x7FC0A4..0x7FC0B8` 纳入 `PS_MGR` Cinelike 家族 hook，沿用 S5 本机 17 项 B2B 标定。
4. **【P1 架构】`PS_MGR` 子插件独立热重载悬空指针缺陷（`ps_mgr_plugin.c:429`）**：
   - 当 `PS_MGR` 常驻、仅子插件尺寸或 CRC 变更触发热重载时，Core 释放并重新分配子插件 Arena（可能迁移到 Seg 1），但 `PS_MGR` 在 `existing >= 0` 时仅重建 guarded settings 后直接 `return 0`，残留旧曲线/Cube 指针，且未重保相关补丁。
   - **修法**：检测到同一 `style_id` 的描述符地址、owner 或关键资产指针变化时注销并全量重绑定该风格及其资源/补丁状态。
5. **【P1 中高】LogC3 专属 3DNR / CNR / B2B `+0x80` 有符号插值偏移**：
   - S1 在 `0xA50A00/1C/24` 写 `+9`（V-Log）、`+0xB`（LogC3 标志）、`+0xC`（原始 style），并在 3DNR（`0x8818C8..DC`、`0x884CAC..B8`）、CNR（`0x88BC38..70`）及 B2B（`0x89CEE0→0x89E9B4`）为 LogC3 单独给有符号插值输入加 `0x80`。
   - **关键陷阱**：S5 `0x984E90/94` 已将 **`+0xB` 用于原始 style 字节**，严禁照搬 S1 `tst #0xFF00FF00`；必须在 S5 对应点（`0x7E13B0`、`0x7E48C0/0x7E4D1C`、`0x7EBEB4→0x7EBF44`、`0x7FB528..48`）核实寄存器安全性后用 S5 原始风格 `0x1F` 精确门控。
6. **待观察保留项（跨机标定未完全等价，不盲搬常量）**：
   - S1 `pq_pro_sro` `0x8A37C4..F0`（V-Log vs LogC3 双阈值组合 vs S5 `0x8034D8..EC` / `0x803DB0..C4`）；
   - S1 `0x34473C/54`、`0x366878`、`0x38DD24` 原始风格家族分支。

---

## 3. 修复前已证实的五项 A2 / 公共 ISP 漏点

| # | 漏点 | 固件证据与根因 | 修法 |
|---|---|---|---|
| **G1** | **A2 缺专属 `0x424` 色彩记录**（高） | S1 `0x1E948A8[0x26] → case 0x23 → 0x51A240` 使用 `color_idx=0x13`（`06+0x1E9330C`, 450 非零字节, `sha256[:12]=103f83fe6c57`）；当前 S5 A2 在 `ps_mgr_plugin.c:495` 四档 tone case 硬编码 `color_idx=0x10`（D2 `0x1CF7FB0` 仅 268 非零字节） | 提取 `06+0x1E9330C` 到 `CINEA2`，设置 `.color_rec_424`，并将四档 tone case 改为写入动态分配的 `color_idx` |
| **G2** | **A2 缺 Path B 3D LUT**（高） | S1 `0x8B7378 → 0x8B7EC4` 切到 A2 3 平面与 `0x10007`（而 `0x8B5340`/`0x8B69FC` 仅匹配 `{7,0x0F,0x10}`，不含 `0x13`）；当前 S5 A2 用 D2 `0x1E80A20`（`0x10005`） | 将 `06+0x8104E4`（自定义 Path B cube + 唯一缓存 ID）与 `06+0x80DF00`（Log 参数路径）解耦，A2 仅注册前者（`0x10013`），LogC3 两者都注册（`0x10014`）；保留实时用户 LUT `0x80DEDC..0x80DEFC` |
| **G3** | **A2 缺 Full-Range `mode=2` + 黑电平 `16`（`0x10`）**（高） | S1 `0x8B6590 → 0x8B6CD0` 写 `2/0` 与 `0x10`；当前 S5 D2 落入 `0x80F834` 写 `0/0/0` | A2 获得专属 `color_idx` 与四档 tone 输出后，设 `.r2y_blk_offset = 0x0010u` 复用 `06+0x80E430` stub |
| **G4** | **A2 普通曝光返回缺 `+1.0 EV`（`0x100`）**（中高） | S1 `0x30BF00..0x30BF20` 将 A2/D2/V2 均映到 `0x100`；当前 S5 A2 在 `0x2F7210` 未命中落入 HLG 返回 `0`（注：此为历史遗漏而非 `debc673` 重构退化） | 设 A2 `.exp_shift_ev = 0x0100u`；4 处 V-Log DR 均受 PQ `+9` 门控（`0x7E7394`, `0x7F678C`, `0x802F48→0x803EAC`, `0x8037B0→0x803EB8`），A2 `+9=0` 不受影响；特殊模式 `5 -> 0x200` 保持优先 |
| **G5** | **共享 `06+0x984060` 位掩码漏 `0x1D` & `0x1F`**（中，条件触发） | S5 `0x984064..0x9840AC` 仅认 `{0x0A,0x0C,0x0F,0x10,0x22}`，导致 AE/YCP 同步字段（`0x115CA5BC0+0x25C` 与 `0x313D90→0x987270→0x984060→0x4E6EC4`）在应返回 `0` 的条件下返回 `3` | 启用 `0x1D/0x1F` 时目标掩码为 `0x00000004_A0019400`（`<= 0x22` 上界不变）；**关键红线**：`0x98655C → 0x986580` 跨调用复用 `x4`，stub 必须严格保护 `x4` |

---

## 4. 本轮修复台账（S5M2 V3.7，L3）

| ID | 范围 | 状态 | 实现与验证依据 |
|---|---|---|---|
| P0-1 / G2 | Path B 与 Log 参数 | 已修复（`qemu_verified`） | 独立的 cube 指针、32 位缓存键、Log 参数标志三张表，以动态颜色索引查询。A2 固定键 `0x10013`，LogC3 固定键 `0x10014`。两种加载顺序均检查表值和整份 LUT 哈希。 |
| P0-2 | LogC3 ISP builder | 已修复（`qemu_verified`） | 第一个 builder 命中写 `w0=1,w2=0`，回到 `0x984718`。未命中重放原减法。第二个 builder 保留原有 `w2`。 |
| P0-3 | A2 的 17 项 B2B | 已修复（`qemu_verified`） | `0x7FC0A4` 原字 `0x394022A0`。洞只将已注册 Cinelike 成员映到 D2，续接 `0x7FC0A8`。S5 的 17 次标定读取和 17 次半字写入全部沿用原指令。 |
| G1 | A2 颜色与四档 tone | 已修复（`qemu_verified`） | 构建器校验 S1 偏移 `0x1E9330C` 起的完整 `0x424` 字节，SHA-256 为 `103f83fe6c57c840ff9423c52700093a93a43fef69c9de26264f70f009cb7857`。四档 tone 查同一条动态颜色记录，缺省颜色索引保留 `0x10`。 |
| G3 | A2 黑电平 | 已修复（`qemu_verified`） | A2 和 LogC3 各自登记 Full Range 的黑电平 16、95。`0x80E430` 回到 `0x80E488`。D2 槽 `0x10` 的插件覆盖表项为零。 |
| G4 | A2 曝光 | 已修复（`qemu_verified`） | A2 普通偏移为 `0x100`，特殊模式 5 的原厂早返回保留。A2 未设置 V-Log 家族位。Host 核验四处 DR 分派均先读 PQ `+9`，QEMU 回读曝光表和家族掩码。 |
| G5 | 公共 AE/YCP 同步字段 | 已修复（`qemu_verified`） | `0x984060` 仅替换掩码来源。两个风格注册后值为 `0x4A0019400`。洞写寄存器仅限原函数所用的 `w1/x2/w3`，Capstone 检查每条指令对 `x4/w4` 零写入。 |
| P1-1 | 子插件热重载 | 已修复（跨代重绑定由 Host 验证；QEMU 常驻再入通过） | 新代次重新发布标题、图标、Tone、Cube、颜色和能力表。Host 实际调用注册、卸载、重新注册，移动全部资产、变更 owner、覆写旧资产并模拟 Core 回滚，检查另一常驻风格、跳表、D-cache 调用和资源计数。 |
| P1-2 | LogC3 插值输入 | 四处已修复（`qemu_verified`）；`0x7E48C0` 保留原厂 | 已实现和保留的逐点依据见 §5。 |
| VAL | 全矩阵 | `qemu_verified` | 最终实物 Host 89/89，QEMU 四组通过，实测见 §6.1。 |

### 4.1 描述符和热重载边界

L3 服务 `ps_mgr` 版本为 2。两个子插件检查服务版本（及 Core `api_ver >= 7`）后注册，直接兼容当前更名后的主入口 L2 Core **`LUMEN.LMD`**（`\LUMIX\LUMEN.LMD`，ABI v8，`66,640 B`）。`r2y_pathb_cache_id` 复用原结构的 32 位保留字段。请求 Path B 时需有独立颜色记录和完整三平面 cube。省略键时按风格 ID 得到确定值，并执行同样的原厂范围、保留键和跨风格重复检查。Log 参数由独立标志声明。原厂实时 LUT 在 `0x80DEDC..0x80DEFC` 写完三个指针和键后直接进入参数路径，保留原厂特例优先级。

管理器保留已分配的颜色槽、tone case 和菜单行。子插件的卸载回调在 Core 释放 Arena 前，以原描述符地址和 owner 双重匹配撤下资产引用。重注册重写 Path A 地址、Path B 三表、tone 曲线指针、颜色记录和图标；已回滚的固件入口重新登记，仍有效的相同入口复用。当 LIST 换序导致新 owner 先到、旧 owner 尚未卸载时，单风格专用 owner 先回滚旧补丁，随后用新 owner 重装；稍后旧回调不能撤销新绑定。Host 覆盖该时序、错误 owner 的卸载、重复注册、有效键碰撞与保留键拒绝。热重载覆盖同一风格、同一资源布局下的地址与内容重绑定，改变 tone 模式、是否占独立颜色槽或 EXIF 身份会返回错误。

### 4.2 最终构建产物

`work/plugin-psmgr/` 中三份实物均为 LMOD v2 可重定位模块，经 `tools/build_lmod.py` Capstone 可执行段审计通过。LMOD 头的 CRC32 校验载荷和重定位尾部，整文件 CRC32 包含头部。

| 文件 | 文件字节 | code / bss 字节 | 重定位项 | LMOD CRC32 | 整文件 CRC32 |
|---|---:|---:|---:|---|---|
| PS_MGR.LMD | 26,476 | 26,280 / 87,888 | 33 | `35D82632` | `5DC7F4EA` |
| CINEA2.LMD | 66,544 | 66,424 / 12 | 14 | `696EAD57` | `839601C2` |
| LOGC3.LMD | 65,300 | 65,200 / 12 | 9 | `0C5CED31` | `270BA11B` |

主入口 L2 Core 已全面更名为 **`LUMEN.LMD`**（`\LUMIX\LUMEN.LMD`，当前版本 `work/plugin-osd-isp/bins/LUMEN.LMD`，`66,640 B`，`sha256=4f8cee74e06f939a...`，提供 ABI v8 接口），本轮未改动 Core 或 `LITE60.LMD`。复跑 Host 单测时通过 `S5M2_FROZEN_CORE` 对冻结 Core 与 `LITE60.LMD`（`7,536 B`，`sha256=26c3b73752f5c6b712c5155a6469b831365be81b3cef4f372b06923f069a315b`）执行 SHA-256、容器 CRC、slot 和大小断言；注：§6.1 所记录的 2026-12-12 QEMU 四组回归运行于历史 ABI v7 Core 基准镜像（`work/plugin-psmgr/S5M2DK.LMD`，`31,768 B`，`sha256=2002ac0ca606bf57f6580a78a63df0c98dbcf3e2069a5e715dd89f588e922153`）。

## 5. LogC3 的有符号插值输入

S5 `0x984E68..94` 把原风格写入 PQ `+8` 和 `+0xB`，V-Log 家族位写入 `+9`。四处新洞先比较原风格是否为 `0x1F`，再核对已注册的 LogC3 掩码位；命中才对局部工作寄存器执行 `add #0x80; sxth`。比较采用不改 NZCV 的 `eor/cbnz`。临时寄存器取自被替换 load 的目的寄存器，返回前重放 load，不写公共 PQ 输入。具体落点如下。

| 消费者 | S1 路径 | S5 原厂数据流、落点及寄存器 |
|---|---|---|
| 3DNR 第一段 | `0x880D00..24 → 0x8818C8..DC` | `0x7E13B0` 从 `+0x1FA` 取有符号输入，Cinelike 原调整在 `0x7E13CC` 选定。接管 `0x7E13D0 = 39402721`，检查 `[x25,+0xB]`，调整 `w2`，重放 `ldrb w1,[x25,#9]`。 |
| 3DNR 调用后第一轮 | `0x88482C → 0x884830..854` | **保留原厂**。S5 从 `0x7E48BC` 返回后，在 `0x7E48C0..E8` 重新读 `+9/+A/+0x1FA/+8` 并选出 `w2`。S1 同一次调用返回后直接按 `[x25,+0xAB4]` 分派，未找到这一轮对应的 `+0x80`。把后一轮的偏移照搬过来会改变缺乏 S1 对照的输入。 |
| 3DNR 第二轮 | `0x884A60..78 → 0x884C9C..B8` | S5 `0x7E4D1C..40` 独立重取输入并选择 `w2`。接管 `0x7E4D44 = B94A7701`，检查 `[x24,+0xB]`，调整 `w2`，重放模式读入 `w1`。 |
| CNR | `0x88BC38..70` | 接管 `0x7EBEB4 = 394026C0`，检查 `[x22,+0xB]`，调整 `w20`。重放 load 到 `w0` 后，原块 `0x7EBEC0` 拷贝至参数 `w2`，`0x7EBEC8` 保留家族分支，`0x7EBF44` 调用原插值函数。 |
| B2B | `0x89CED0..E4 → 0x89E9B4..B8` | `0x7FB520..53C` 从 `[x21,+0x1FA]` 取值再选择 Cinelike 偏移。接管 `0x7FB540 = 394026A1`，检查 `[x21,+0xB]`，调整 `w22`，重放家族读入 `w1`。 |

## 6. 回归环境与证据索引

基线为 `work/p31-heap/out-pass/nand-cold.raw`，`S5M2_RTOS_DELAY_MS=1000`。正序和反序分别使用离线 FAT32 镜像副本。运行前逐字节回读卡内五个 LMD。Boot 2A 和 2B 分别复制 Boot 1 写回的同一份 NAND，前者沿用 Boot 1 的卡与 KV。QMP 和 GDB 使用继承的本地 socket pair。关机验证由同一个原厂电源流程完成。

从仓库根目录复跑 Host 检查可用以下命令：

```bash
export TMPDIR="$PWD/work/plugin-psmgr"
export S5M2_FROZEN_CORE="$PWD/work/plugin-osd-isp/bins/LUMEN.LMD"
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest mods/test_mods.py tools/test_boot_guard.py \
  tools/test_build_lmod.py tools/test_lmod_check.py tools/test_release_manager.py \
  mods.sd_loader.test_sd_loader mods.sd_loader.test_plugin_arch
```

冷启动入口为 `python3 mods/verify_qemu.py coldboot`。每组使用新的 `--out-dir`。正序 Boot 1 使用 `--ps-order forward --verify-logc3 --test-poweroff --nand-writeback --expect-style-id 0x1f --heap-meta-pa 0x402a50000 --lmod-state-pa 0x402900000`。Boot 2A 使用 `--ps-order forward --verify-auto-restore --expect-restored --expect-style-id 0x1f`，Boot 2B 使用 `--no-card --verify-auto-restore --expect-stock`。反序用基线 NAND、逆序卡及 `--lmod-only --ps-order reverse --lmod-state-pa 0x402900000`。

`--ps-order` 校验逐插件 Ledger 名称、CRC32、代码长度、段分布，以及完整 LUT 的运行地址和内容。另从 ISP 生产者和消费者共用的环形记录区取快照。原厂 `0x7ED4B4..CC` 和 `0x7ED4E8..510` 给出记录地址 `0x110C83000 + slot × 0x9A00 + 0x6898`，有效槽范围为 `0..0x108`。对有效记录读取三平面 `+0x70/+0x78/+0x80`、键 `+0x110`、模式与黑电平 `+0x14C0/+0x14C4`，另存更新位与 bank 字节 `+0x68/+0x69`。快照中的三平面需相隔 `0x4CC4`，且其内存内容须与源资产哈希一致。

### 6.1 四组实测（2026-12-12）

| 场景 | 运行时结果 | 证据 |
|---|---|---|
| 正序 Boot 1 | Check 1、2、3 全过。四插件 `loaded=4 failed=0`，`rb=219 backup=5340`，11 个 inline hook，44 个 cave chunk 共 2,176 B，Arena 共 270,336 B。A2 在 Seg 0 `0x102A81000`，LogC3 整块进入 Seg 1 `0x102AE0000`。两次 ISP 快照各有 9 条有效记录，8 条匹配所选自定义风格。关机 `deinit_ran=4 rolled=219 rb=0 backup=0 arena_used=0`。 | [Boot 1 日志](../evidence/plugin-psmgr/148/boot1.log) · [A2 + 4K60](../evidence/plugin-psmgr/148/boot1-08-liveview-cnea2-mp4lite-4k60.png) · [LogC3](../evidence/plugin-psmgr/148/boot1-14-video-logc3-liveview-ready.png) |
| Boot 2A 带卡 | EEPROM / live 均恢复 `qid=0x1F9`、风格 `0x1F`。`loaded=4 failed=0 rb=220 backup=5344`，21 项 guarded setting 中恢复 2 项。取景器为 LogC3、4K 59.94p、APS-C。8 条 LogC3 记录的 mode/black 均为 2/95。 | [日志](../evidence/plugin-psmgr/148/boot2a.log) · [视频取景器](../evidence/plugin-psmgr/148/boot2a-01-boot-video-liveview.png) · [ISP 记录](../evidence/plugin-psmgr/148/boot2a-isp-records-10014.csv) |
| Boot 2B 拔卡 | EEPROM / live 均回到 `qid=0x1F8`、风格 `0x00`。取景器为 STD.、3.8K 29.97p、FULL。12 个 ISP 入口逐条等于原厂。 | [日志](../evidence/plugin-psmgr/148/boot2b.log) · [视频取景器](../evidence/plugin-psmgr/148/boot2b-01-boot-video-liveview.png) |
| 逆序冷启动 | `loaded=4 failed=0 rb=219 backup=5340`。LogC3 在 Seg 0 `0x102A81000`、颜色槽 `0x14`，A2 在 Seg 1 `0x102AE0000`、颜色槽 `0x15`。两键、三平面内容、Log 参数标志、黑电平表、动态 tone case、曝光表及 12 个入口核验通过。 | [逆序日志](../evidence/plugin-psmgr/148/reverse.log) |

正序拍摄路径的固件输出记录见下表。逆序装载的颜色槽交换后，每个风格仍保留同一 LUT 身份。

| 选中风格 | `record+0x110` | 三个平面 VA | mode / black | LUT SHA-256 前缀 |
|---|---|---|---|---|
| A2 | `0x10013` | `0x102A81258 / 0x102A85F1C / 0x102A8ABE0` | 2 / 16 | [bfc347ad8343](../evidence/plugin-psmgr/148/boot1-isp-records-10013.csv) |
| LogC3 | `0x10014` | `0x102AE0258 / 0x102AE4F1C / 0x102AE9BE0` | 2 / 95 | [3d8d19f52733](../evidence/plugin-psmgr/148/boot1-isp-records-10014.csv) |

正反序均从 `PS_MGR @ 0x102A60000`、`LITE60 @ 0x102A7C000` 开始。A2 的 code+BSS 为 66,436 B，4 KiB 对齐后需要 `0x11000` 字节；LogC3 需要 `0x10000`。Core 的实际 Ledger CRC 与本地产物头一致。Host 全集耗时 14.485 秒，无跳过项。四组 UART 中 `Kernel panic`、`Oops`、`Data Abort`、`Synchronous Exception` 均为 0。

Boot 1 写回前后的 276,824,064 B NAND 经逻辑块回读，四份 loader1、MBR、整个 program（46,923,776 B）与包含 Stage-1 的整个 compress_pr（16,777,216 B）逐字节一致。仅逻辑块 `0x30F / 0x315 / 0x316 / 0x317 / 0x441 / 0x442` 出现运行期写回。两次冷启动复用写回 SHA-256 为 `26f62fbe5753eb288ffdf7e4c8b0687e965568aea2e8dc2fd35cc6354c7a93ba` 的 NAND。[NAND 回读记录](../evidence/plugin-psmgr/148/nand.log)

本轮验收最初在 Host（89/89）与 QEMU（四组全矩阵）完成 `qemu_verified` 回归，随后已在 **S5M2 V3.7 真机上卡完成实测验证**，已作为正式版 **`hw_verified`** 发布于 [v3.80-plugins-p13-r3](https://git.ironz.cn:8443/fyved24/lumix-firmware-research/releases/tag/v3.80-plugins-p13-r3)（参见 [docs/RELEASES.md](../RELEASES.md)）。
