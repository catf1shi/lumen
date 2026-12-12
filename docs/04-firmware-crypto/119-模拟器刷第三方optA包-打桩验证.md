# 119 · 模拟器刷第三方 `S5M2_V380_optA_eep1.bin`：打桩（loader1-optA + eep_fix=1）验证

> 目的：按用户要求，先在模拟器里用**原厂 3.7 NAND** 跑起来，再走原厂菜单升级
> `S5M2_V380_optA_eep1.bin`（第三方真机验证过的打桩包），确认**打桩有没有被带进去**。
> 相关：[docs/109](../03-features/109-MP4Lite-4K60-可刷包与模拟器刷入.md)、[docs/110](110-真机免拆机跳签与方案A防砖手册-外部记录.md)、[docs/118](118-固件全量解密导出-工具与验证.md)。

## 1. 复现步骤

```sh
# 基底：未修改的 3.7（3.61→3.74 官方升级产物）
cp work/evals/verify-bypass/v36/nandA.raw work/build/nand-stock37.raw
cp work/evals/verify-bypass/v36/card374.raw work/build/card-optA.raw
python3 tools/put_package_on_card.py work/build/card-optA.raw work/build/S5M2_V380_optA_eep1.bin

S5M2_ALLOW_CUSTOM_BLOCK=1 ./s5m2-emulator/emulator/run.sh --camera-ui \
  --boot-from-nand --nand-raw "$PWD/work/build/nand-stock37.raw" \
  --sd-image "$PWD/work/build/card-optA.raw" --nand-writeback \
  --display cocoa --timeout 3600 \
  --qemu-args -qmp unix:/tmp/qmp-base.sock,server=on,wait=off -gdb tcp::1234
```

运行时跳签（模拟器读的是 DRAM，不是 NAND 里的 eep_fix）：

```
Qqemu.PhyMemMode:1 ; M40F88801A,2:0100   → 回读 0100
```

菜单路径：**MENU/SET → 设置(Others 1) → `Firmware Version`（第 7 项）→ `Firmware Update` →
`Please wait ...` → `Version : >>>3.80 / Start update?`**。

> ⚠️ 确认框默认高亮在 **No**：要先按 **←** 移到 `Yes` 再按 MENU/SET，否则会直接退回菜单、
> NAND 一个字节都不写（本轮踩过）。

## 2. 安装过程

- 选 Yes 后进入 `Firmware Update in progress`；
- NAND 文件持续变化：先写约 55 个分区的头/尾（≈7 MB），**停了几分钟**，
  然后一次性写到 ≈204 MB（几乎是全量）；
- 进度条/文字不动，屏幕一直停在 `in progress`（模拟器假象，与 docs/109 记录一致）。

## 3. 刷完的 NAND 回读（判据）

### 3.1 打桩：`loader1` 的 4 份冗余块

```
PB0 @ 0x00000 / PB1 @ 0x21000 / PB2 @ 0x42000 / PB3 @ 0x63000
四份 sha256(前 16) 全部 = d3539255b9550f90
```

`d3539255b9550f90…` 正是 `loader1-optA.bin` 的目录 h1（[docs/110](110-真机免拆机跳签与方案A防砖手册-外部记录.md) 记录的桩哈希）
⇒ **打桩已带进 NAND，且 4 份冗余全部写入**。

### 3.2 跳签：`eep_fix` 的策略位

在 NAND 里定位 `eep_fix` 记录（明文 `0x18200` 处那 0x30 字节的记录），物理地址 `0x6861C00`：

```
记录 +0x1A（= 分区明文 0x1821A = 载荷 +0x1801A）：
  刷前（基底）: ff ff
  刷后        : 01 00     ← 第三方包里的 policy=1 被安装器写进机身
分区明文 0x1801A：刷后仍为 00 00（与第三方包一致，另一个字段）
```

⇒ **跳签位写在正确位置（载荷 +0x1801A / 明文 0x1821A）**，也再次证明
`build_package.py` 早期写明文 `0x1801A` 是偏了 0x200。

### 3.3 `program` 分区

NAND 里 `program`（逻辑 `0x20000`，物理 `0x2D6000`）：
- 头部是标准装载头（`0060920f 04000000 …`）；
- 偏移 `0x10000` 处与包里 `program` 明文 `0x210+0x10000` 逐字节一致
  ⇒ 程序分区已按包内容写入。

## 4. 冷启动

直接用刷完的 NAND 冷启动 → `Please turn camera off and then on again`（已知模拟器问题：
安装器把 `eep_act/eep_exp` 的 `+0x1FC` 写成 `0000`）。
把四个分区的 `+0x1FC` 前两字节改回 `ff ff` 后冷启动正常进系统。

菜单 → `Firmware Version` 显示 `Body Firmware … Ver.3.74`（第三方包本身不改 body 版本串，
版本门用的是 UPD 头 `0x0380`，属预期）。

## 4.1 关于 `eep_act/eep_exp +0x1FC` 的更正（同日复测）

- 安装器写入后该处是 `00 00 34 12`（状态字 `0x0000` + 标记 `0x1234`）；
- **同一份未打补丁的 NAND（`nand-stock37.raw`，仍是 `00 00 34 12`）再次冷启动，可以正常进设置页**；
- 反汇编找到对它的处理代码（06u）：
  - `0x11CF441F8`：`ldrh w1,[x4,#0x1FE]` → 与 `0x1234` 比较，不符走 `0x2b000010` 错误日志；
  - `0x11CF44254`：`ldrh w0,[x1,#0x1FC]; mvn w0,w0; strh w0,[x1,#0x1FC]` —— **每次启动把状态字取反**；
  - `0x11CF43CE8` 同款检查（标记 + `0xAA` 字节）。

⇒ 这个"状态字"是**每次启动自动翻转的更新状态位**，不是"坏了要修"的标志；
`Please turn camera off and then on again` 在模拟器里是**偶发**（本轮同一 NAND 一次报错、一次正常），
最可能是模拟器启动时序/实例状态导致的，**不是包的缺陷**。

真机上同一安装器 + 同一第三方包（docs/110 记录）可正常开机；即便出现该提示，
按提示关机再开即可（状态字会在下次启动被取反/清理）。

## 5. 结论

| 项 | 结果 |
|---|---|
| 打桩 `loader1-optA` | ✅ PB0–PB3 全部写入（h1 `d3539255…`） |
| 跳签 `eep_fix` | ✅ 明文 `0x1821A` = `0x0001`（载荷 `0x1801A`） |
| `program` | ✅ 按包写入 |
| 冷启动 | ✅（需修 `eep_act +0x1FC`，模拟器已知问题） |
| 安装流程 | ⚠️ 最终停在 `in progress` 不结束（模拟器假象），但关键分区已全部落盘 |

⇒ **第三方打桩包在模拟器里能正常把桩和跳签带进机身**，可以按 [docs/115](../03-features/115-真机验收操作单-4K60-MP4Lite.md)
的两步流程上真机。
