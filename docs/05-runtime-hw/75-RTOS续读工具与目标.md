# 75 · RTOS 续读：严格可恢复 0x75 工具与目标

> 建立日期：2026-11-29　|　证据等级：**A**（工具离线测试 + 现有 dump 字节检查）与 **B**（目标选择）

---

## 一、当前状态

- **服务模式当前不在线**：`python3 tools/svc_strict.py --device probe 0x0F800000`
  返回 `0x2370 不在（需服务模式）`。要续读必须先让相机进入服务模式（`04DA:2370`）。
- **`0x4_1ED00000` 不要续**：`artifacts/ram/rtos_1ed00000.bin`
  265,216 B 中只有 46 种字节值，开头 `ff ff ff ff ff 7f ff…`，
  与 docs/74 的“全 0xFF 缓冲”一致。该区域不是代码，续读 1 MB 没有意义。
- 现有队列停在 `rtos_1ed00000` 的 25.3%，没有“结束”行；队列进程已不在。

## 二、现有 RTOS dump 清单

| 文件 | 地址 | 大小 | 说明 |
|---|---|---|---|
| `rtos_1ee00000.bin` | `0x4_1EE00000` | 1 MB | ARM64 代码模块（92% 合法 A64） |
| `rtos_ipu.bin` | `0x4_1EB00000` | 1 MB | IPU/编码器模块（开头 `ipu%_task_int()`） |
| `rtos_data.bin` | `0x4_21200000` | 512 KB | 数据区（文件记录表/LUT 名） |
| `rtos_tail.bin` | `0x4_20D00000` | 256 KB | 尾部样本 |
| `rtos_1ed00000.bin` | `0x4_1ED00000` | 259 KB | **全 0xFF，不续** |
| `rtos_cand_1cb00000_64k.bin` | `0x4_1CB00000` | 64 KB | 浮点内核样本 |
| `rtos_cand_1ee00000_256k.bin` | `0x4_1EE00000` | 256 KB | 代码模块前 256 KB |
| `rtos_logfn.bin` | `0x4_1EBxxxxx` | 8 KB | 日志函数样本 |

## 三、续读目标（按优先级）

`0x75` 每半字一次 USB 往返，实测约 **1.1 KB/s**；1 MB 约 15 分钟。

| 优先级 | 区域 | PA | 半字 base | count | 预计 |
|---|---|---|---|---|---|
| P0 | 1F 段 | `0x4_1F000000` | `0x0F800000` | 131072（256 KB）| ~4 分钟 |
| P1 | 内核（代码）| `0x4_1CB00000` | `0x0E580000` | 524288（1 MB）| ~15 分钟 |
| P2 | IS/RSZ（数据，非代码）| `0x4_1EC00000` | `0x0F600000` | 524288（1 MB）| ~15 分钟 |

- 全 66 MB 在 1.1 KB/s 下约 **16 小时**，不现实；只能按模块读。
- `0x4_1ED00000` 已确认 0xFF，跳过。
- `0x4_1F000000` 尚未 dump，先读 256 KB 看是否代码/数据，再决定是否扩展。

## 四、工具

`tools/rtos_resume.py`：严格、可恢复的 0x75 半字 dump。

严格语义（复用 `svc_strict.py`）：

- 每次读前实际 `sleep(--delay)`，默认 2 ms；
- 应答必须 16 B / `08 00 FF 36` / 校验和 / 终止符全对；
- 任何失败立即停止，不重试、不自动重启、只发 `0x75`；
- 输出文件存在时按 `len(file)//2` 续读；每 `--chunk` 个半字 flush+fsync 并写 `<out>.json`。

用法：

```bash
# P0：1F 段 256 KB
python3 tools/rtos_resume.py --device \
    --base 0x0F800000 --count 131072 \
    --out artifacts/ram/rtos_1f000000.bin

# P1：1CB 内核 1 MB（代码）
python3 tools/rtos_resume.py --device \
    --base 0x0E580000 --count 524288 \
    --out artifacts/ram/rtos_1cb00000.bin

# P2：1EC RSZ 1 MB（数据）
python3 tools/rtos_resume.py --device \
    --base 0x0F600000 --count 524288 \
    --out artifacts/ram/rtos_1ec00000.bin

# 冒烟：只跑 30 秒，之后自动续
python3 tools/rtos_resume.py --device --max-seconds 30 \
    --base 0x0F800000 --count 131072 \
    --out artifacts/ram/rtos_1f000000.bin
```

离线测试：`python3 tools/test_rtos_resume.py -v` → **5 tests OK**。

## 五、为什么不能直接用 0x5C 加速

- `0x5C` 是 1 KiB 块读（约 537 KB/s），但地址字段是 **32 位**；
- RTOS 在 **36 位**物理空间（`0x4_1Exxxxxx`），32 位别名 `0x1Exxxxxx` 实测全零（docs/68）；
- 所以 `0x5C` 读不到这块；`0x75` 是唯一已证实的 36 位读原语。

## 六、可选快路径（需授权，默认不做）

如果确实要 dump 几十 MB，唯一现实快路径是 **RTOS 侧 copy stub**：

1. 在 RTOS cave（Stage A 已验证 4080 B 全零）写一段 stub：把 36 位 RTOS 区间拷到一块 32 位可寻址的 DRAM 缓冲，然后返回；
2. 用 `0x5C` 以 537 KB/s 读缓冲；
3. 风险：写 RTOS 代码 + I-cache 一致性未验证；属于 Stage C，**需要明确授权**，且单机无备用。

在获得授权前，只做 0x75 只读续读。

## 七、下一步

1. 相机进入服务模式（`04DA:2370` 在线）；
2. 先跑 P0 1F 段，建议 `--max-seconds 30` 冒烟（~33 KB），检查是否 0xFF/代码；
3. 若不是 0xFF，续满 256 KB（~4 分钟）；
4. 再跑 P1 1CB 内核（~15 分钟）；1EC 是 RSZ 数据，最后再决定；
5. 若 P0/P1 有价值，再决定是否扩展或走快路径。
