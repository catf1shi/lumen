# 双卡格式化回读 · 2026-12-13

[实现、范围和复测命令](../../02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md) · [确认画面](dual-confirm.png) · [完成画面](dual-complete.png) · [同名目录保护](dual-stopped.png)

以下为写回 NAND 后运行 `dual-format` 的最终卡 1。两次独立运行的目录和每个文件内容完全一致。卡 2 预置同名目录时中止的对照组，卡 1 内容也与下表逐字节一致。共 5 个目录、20 个文件、436,945 字节。

插件管理回归会在重新启用后给 LIST.TXT 补齐注释行，因此卡上为 94 字节，分发包默认清单为 92 字节。格式化保留了卡上的 94 字节原文。UD 的 CRC32 列覆盖整个文件（含末尾校验字），两份分别按正文重新计算并与各自的末尾校验字核对，A/B 代数为 35/36。开机正常同步后代数可以继续增长。

| 路径 | 字节 | CRC32 |
|---|---:|---|
| `/LUMIX/` | 目录 | — |
| `/LUMIX/CORE.LOG` | 122 | `76a264f8` |
| `/LUMIX/EXTRA/` | 目录 | — |
| `/LUMIX/EXTRA/BLANK` | 0 | `00000000` |
| `/LUMIX/EXTRA/CHUNKS.DAT` | 65,792 | `6d4d0c00` |
| `/LUMIX/EXTRA/EMPTY/` | 目录 | — |
| `/LUMIX/LUMEN.LMD` | 91,528 | `4c2ced29` |
| `/LUMIX/MODS/` | 目录 | — |
| `/LUMIX/MODS/CINEA2.LMD` | 66,544 | `839601c2` |
| `/LUMIX/MODS/DUALFMT.LMD` | 8,400 | `57081347` |
| `/LUMIX/MODS/FLSHFST.LMD` | 14,600 | `a9e3e40a` |
| `/LUMIX/MODS/ISPCLEAN.LMD` | 13,656 | `d7a59c7f` |
| `/LUMIX/MODS/LIST.TXT` | 94 | `c745daf9` |
| `/LUMIX/MODS/LITE60.LMD` | 7,536 | `952d1fa4` |
| `/LUMIX/MODS/LOGC3.LMD` | 65,300 | `270ba11b` |
| `/LUMIX/MODS/PS_MGR.LMD` | 26,476 | `5dc7f4ea` |
| `/LUMIX/MODS/SHUTTER.LMD` | 6,520 | `f9ede066` |
| `/LUMIX/SHUTTER/` | 目录 | — |
| `/LUMIX/SHUTTER/FIRST.RAW` | 692 | `bacb01f1` |
| `/LUMIX/SHUTTER/HEADER.RAW` | 8 | `38c27f82` |
| `/LUMIX/SHUTTER/ODD.RAW` | 3 | `822b39fb` |
| `/LUMIX/SHUTTER/OVER.RAW` | 65,540 | `ed267405` |
| `/LUMIX/SHUTTER/SECOND.RAW` | 3,036 | `9da84fe2` |
| `/LUMIX/UD_A.BIN` | 549 | `2144df1c` |
| `/LUMIX/UD_B.BIN` | 549 | `2144df1c` |

## exFAT 复测

以下是 2026-12-13 新增的 QEMU 介质矩阵。每行的 JSON 均来自该次运行退出后的 `dual/report.json`。镜像和指令原始记录仅保留在本机。双 exFAT 截图见[校验卡 2](exfat/backup.png)、[完成](exfat/complete.png)、[恢复卡冷启动](exfat/boot.png)。

| 卡 1 / 卡 2 | 原厂提交 / 回执 / 校验 | 卡 1 回读 | 证据 |
|---|---|---|---|
| 64 GiB exFAT / 64 GiB exFAT | 2 / 2 / 2 | 26 项原文保留 | [双 SDXC](exfat/xx.json) |
| 64 GiB exFAT / 4 GiB FAT32 | 2 / 2 / 2 | 26 项原文保留 | [SDXC → SDHC](exfat/xf.json) |
| 4 GiB FAT32 / 64 GiB exFAT | 2 / 2 / 2 | 26 项原文保留 | [SDHC → SDXC](exfat/fx.json) |
| 4 GiB FAT32 / 4 GiB FAT32 | 2 / 2 / 2 | 25 项原文保留 | [对照](exfat/ff.json) |
| 双 exFAT，卡 2 已有 LUMIX | 0 / 0 / 0 | 26 项保留，卡 2 的 KEEP.TXT 保留 | [错误 4](exfat/xxconf.json) · [截图](exfat/existing.png) |
| exFAT / FAT32，卡 1 有 TOOLONGNAME.DAT | 0 / 0 / 0 | 27 项保留，未开始复制 | [错误 3](exfat/long.json) · [截图](exfat/longname.png) |

三组涉及 exFAT 的正向场景，均为上表 FAT32 基线加 `/LUMIX/EXTRA/CROSS.DAT`（262,401 B，CRC32 `a179e2df`），共 5 个目录、21 个文件、699,346 字节。三次最终卡 1 的文件内容相互逐字节一致。LUMEN.LMD 与八个插件还分别与本地构建结果逐字节比较通过。

- `before` 和 `after` 按卡 1、卡 2 排列。格式化前的 SDXC 卷标为 TESTONE 或 TESTTWO，Up-case 表为 260 B。格式化后的 SDXC 均为 exFAT，LBA 32768、簇 131072 B、卷标 LUMIX、Up-case 表 5836 B。SDHC 保持 FAT32，LBA 8192、簇 32768 B、卷标 LUMIX。四组正向结果均为卡 1 根目录 DCIM、PRIVATE、LUMIX，卡 2 根目录 DCIM、PRIVATE。原厂管理文件的完整相对路径见 `after[].native`。
- `confirmed`、`backup`、`final` 分别表示确认前的卡 1、卡 2 临时备份和退出后卡 1。正向三份清单相同，主机同时直接比较文件内容。负向没有 `backup`，两卡根标记仍在。状态数组 `status[1:3]` 为阶段与错误，`status[5:8]` 为提交、回执、校验计数。`translated` 为 QEMU 捕获到的入口地址，格式化两入口只在正向出现。
- `input` 为开机前快照。UD 在开机时会更新。确认前、备份和恢复后三个时间点的 A/B 代数均为 35/36，正文 CRC32 分别为 `e1891cde` 和 `24fbdd53`，校验字及文件内容均匹配。再次从卡 1 副本冷启动后，代数更新为 39/38，正文 CRC32 分别为 `a68f21f3` 和 `1a51264c`。此时另核对全部非运行时文件未改变。

### 主线 L1 复测

使用 [151 的 L1](../../02-plugin-arch/151-L1挂载互斥与Phase-2重入.md) 与同一套 SD 文件复测双 exFAT。输出与 [xx.json](exfat/xx.json) 逐字节一致。两次格式化之后及恢复卡冷启动的 `last_rc` 均为 0，插件加载均为 8/8。两轮 L1 的状态字段含义和命令差异见 [152](../../02-plugin-arch/152-S5M2双卡安全格式化与DFS任务验证.md#主线-l1-重入修复后的复测)。
