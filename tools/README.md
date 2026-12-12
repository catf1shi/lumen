# tools · 通用离线与研究工具集（跨平台，macOS / Linux 均可）

本目录只放**通用基础设施与逆向/打包/验证工具**（不绑具体相机功能）；按职责分为 6 个子包：

```text
tools/
├── packaging/   # UPD 容器解析/加解密/打包/写卡/LMOD 构建/Release 管理
├── guards/      # 引导链闸门（boot_guard / nand_boot_guard / build_optA_loader1）
├── recovery/    # 两文件 SD 救砖卡（/SD.DAT + .BIN）、双基线跳签与 ACM 调试工具
├── re/          # 固件全工作流图谱、Ghidra 反编译封装、SquashFS/RTOS 离线分析与密钥扫测
├── probes/      # 早期实机 USB 服务模式 / RAM / PTP / RTOS 探针脚本
└── tests/       # 全量单元测试与开源安全防泄露门禁（test_opensource_hygiene.py）
```

所有针对特定相机功能的固件修改脚本统一收拢在根目录 [`mods/`](../mods/README.md)。

> ⚠️ 边界：**不收录**任何密钥材料。本地密钥存放在 `.gitignore` 屏蔽的 `research/keys/*.txt`。

## 环境准备

```bash
git clone <repo> && cd lumix-firmware-research
python3 -m venv .venv && source .venv/bin/activate
pip install cryptography            # 强烈建议：AES 快 4 个数量级
```

`cryptography` 现在是**可选**的：装不上（没网/没 pip）时，`key_sweep.py` /
`key_hypothesis.py` 会自动退回纯标准库的 `aes_pure.py`，功能一样、速度慢很多。
四个带 `--selftest` 的工具在**完全无第三方依赖**的机器上也能跑通自检。

Python ≥ 3.9，无平台特定代码。

---

## 0. 一页速查

| 工具 | 干什么 | 需要相机？ | 需要密钥？ |
|---|---|---|---|
| `packaging/upd_oracle.py` | 解析 UPD 目录、核对 `h1`/`aux16` | ❌ | ❌ |
| `re/key_sweep.py` | 在 RAM 明文镜像里遍历候选密钥 | ❌（要转储文件） | ❌（它负责找） |
| `packaging/upd_extract.py` | 拿到密钥后：逐分区并行解密 + h1 校验 + 落盘 | ❌ | 需要（自己给） |
| `re/ram_locate.py` | 用 `h1` 在未知布局的转储里定位分区明文 | ❌（要转储文件） | ❌ |
| `re/key_hypothesis.py` | 已知密钥的派生/参数矩阵试探 | ❌ | 需要一把**已知**密钥 |
| `packaging/aes_pure.py` | 纯标准库 AES 后端（兜底） | ❌ | — |

---

## 1. `upd_oracle.py` —— UPD 分区目录检查器

把「分区表 / h1 判据 / aux16 字段」一次打印清楚。纯标准库。

```bash
python3 tools/packaging/upd_oracle.py S5___V29.bin
python3 tools/packaging/upd_oracle.py firmware/S5m2_V37.bin --json out.json
python3 tools/packaging/upd_oracle.py firmware/S5m2_V37.bin --targets program,compress_pr,loader1
```

输出包含：

| 小节 | 内容 |
|---|---|
| 头部 | magic / block / model_id（`MC801`=DC-S5，`MC8223`=S5M2） / img_size / crc32 |
| 分区表 | `count@0x2E8`、表起偏移、项长 92 B |
| 计数 | 加密(flags=3) / 明文(flags=2 且 size>0) / 空项(size=0) |
| aux16 | 加密分区 aux 字段非零字节区间分布（实测恒为 `[0,15]` ⇒ 每分区 16 B IV） |
| h1 语义 | `content` / `zeros` / `0xFF` / `empty` 四类分布 |
| 逐项表 | offset / size / **addrB** / 熵 / aux16 / h1 前缀 |

**探 S5M2 时多看一列**：逐项表里的 `addrB`（表项第 5 个 u32，JSON 里叫 `ram_hint`）
在 S5 上语义未定。若 DC-S5 的 `program` 在这一列正好是 `0x86280000`（已知主核镜像基址），
那它就是**装载地址**，S5M2 的镜像基址可以直接读出来（见 docs/22 §4.2a）。

判据提示：h1 是**明文内容哈希**。验真务必挑有结构判据的分区——
`rootfs*` 应以 `hsqs` 开头、`dtb` 应以 `D00DFEED` 开头、`program` 首字应为分支指令。

## 2. `key_sweep.py` —— 候选密钥遍历比对（以 h1 为判据）

输入「主核明文镜像（RAM 转储）」+「官方升级包」，输出可能的载荷密钥。

```bash
# 自检：合成假包 + 假镜像（CBC+预筛 / CTR+无预筛 两条链路），不需要真实文件
python3 tools/re/key_sweep.py --selftest

# 先看会拿哪些分区当判据
python3 tools/re/key_sweep.py --upd firmware/S5m2_V37.bin --list-targets

# DC-S5：全量遍历，4 字节步进、16/24/32 三种窗长、8 进程
python3 tools/re/key_sweep.py --upd S5___V29.bin --image program_0x86280000.bin \
    --step 4 --lengths 16,24,32 --jobs 8

# DC-S5M2 首选：512 B 分区当判据，关掉预筛（零假设，见 docs/22 §3.2）
python3 tools/re/key_sweep.py --upd firmware/S5m2_V37.bin --image ram.bin \
    --targets eep_act_a --no-prefilter --step 4 --lengths 16,24,32 --jobs 8

# 想顺带验模式：--mode cbc,ctr 各跑一遍（成本翻倍）
python3 tools/re/key_sweep.py --upd firmware/S5m2_V37.bin --image ram.bin \
    --targets eep_act_a --no-prefilter --mode cbc,ctr
```

判定流程：

```
候选窗口（镜像内滑窗，步进 4，去重，流式）
   └─ 单分区结构预筛（--no-prefilter 可关）
        └─ 目标分区 AES-CBC/CTR(key, IV=该分区 aux16) 解密 → SHA-256 == h1 ?
             └─ 命中：打印 key + 镜像内偏移
```

参数含义与推荐值：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--step` | `4` | 候选步进。**4 与实测「770 万候选 / 30.9 MB」吻合**（30,932,992 ÷ 4 = 7,733,248） |
| `--lengths` | `16,24,32` | 三种 AES 密钥长度都试；已知是 AES-128 时可只留 `16`，速度 ×3 |
| `--mode` | `cbc` | `cbc,ctr` 两种都试。S5 已确认的组合是「单密钥 + aux16 作 IV」，但 S5M2 未验证 |
| `--no-prefilter` | 关 | **S5M2 必看**：预筛只认结构签名，签不中会让正确密钥被静默丢弃 |
| `--jobs` | `1` | 并行进程数；macOS 用 spawn，注意内存（每个 worker 各自 mmap 一份 UPD） |
| `--targets` | 全部加密分区 | 判据分区越少越快；`loader1` 只有 128 KiB，适合在 `--no-prefilter` 时当快速判据 |
| `--prefilter` | 排序第一个 | 预筛分区 |

结构签名族（`--no-prefilter` 之外都靠它提速）：

| 族 | 签名 | 说明 |
|---|---|---|
| `dtb` | `D00DFEED` | DC-S5 有，**S5M2 包里没有这个分区名** |
| `squashfs` | `hsqs` | 同上 |
| `compressed` | gzip / xz / zstd / lz4 / bzip2 / 7z / lzma / uImage 头 | 给 `compress_pr` 这类分区用 |
| `arm` | 32 位向量表、AArch64 向量表（连续 `b`）、arm64 Image 头（`ARM\x64`@0x38）、Thumb push | 覆盖 AArch32 / AArch64 两种可能 |
| `data` | **无签名**（`eep_*`/`history`/`music`/`lut*`/`wifi*`…） | 明文是参数/媒体数据，**不能当预筛**，只能当 `--no-prefilter` 的判据 |

性能实测（单核 `cryptography`）：**约 6.7 万候选/秒**；7.7M 候选 ≈ 116 s 单核。
S5M2 的 `program` 是 46.9 MB（S5 的 1.5 倍）⇒ 1173 万候选起算，8 进程 <1 min。
纯 Python 后端约慢 4 个数量级，只适合小分区与自检。

> 去重集合会吃掉内存：46.9 MB × 3 种窗长 ≈ 3500 万窗口。先跑 `--lengths 16` 探路，
> 或直接用 `--no-prefilter --targets eep_act_a`（512 B）跑——S5M2 上这是首选。
>
> 判据分区大小决定单候选成本：`eep_act_a` 512 B ≪ `loader1` 128 KiB ≪ `program` 46.9 MB。
> 有 512 B 的分区可用时，**不要**为了"省时间"去用结构预筛——预筛省下的那点时间不值得冒误杀风险。

## 3. `upd_decrypt.py` —— 拿到密钥后的最后一段

`key_sweep.py` 负责"找密钥"，这个负责"用密钥"：逐分区解密 → `SHA-256(明文) == h1` 校验 → 落盘 + 清单。

```bash
python3 tools/packaging/upd_decrypt.py --upd firmware/S5m2_V37.bin --key <hex> --list        # 只列，不解
python3 tools/packaging/upd_decrypt.py --upd firmware/S5m2_V37.bin --key <hex> --targets eep_act_a   # 冒烟
python3 tools/packaging/upd_decrypt.py --upd firmware/S5m2_V37.bin --key <hex> --out work/decrypted
python3 tools/packaging/upd_decrypt.py --selftest
```

它解决三个容易卡住的细节：

| 细节 | 处理 |
|---|---|
| **明文前缀** | S5M2 的 `loader1` 区域从 `0x1600` 起、而目录末在 `0x17C4` ⇒ 前 `0x200` B 是明文。工具按 `表末 − 分区起点` 自动算前缀，并同时试"整分区解密"与"前缀原样 + 后缀解密"，以 h1 命中的为准 |
| **模式未定** | `--mode` 默认 `cbc,ctr` 两种都试；某分区命中后优先用该模式——这本身就是"S5M2 到底 CBC 还是 CTR"的判定实验 |
| **链式 vs 重开** | 明文前缀之后，后缀可以重新用 `aux16` 起一条流（CBC）或接着链（前缀末块 / 计数器前移 `prefix/16`），两种都试 |

输出：每个分区的 `名称 / 大小 / 命中配方 / 明文首 16 字节`，最后汇总 `n/N 命中 h1`。
`--out` 只写校验通过的分区，并生成 `MANIFEST.json`（逐项 sha256、配方、前缀长度）——未通过的一个都不写。

⚠️ 解出的镜像是厂商版权物：只用于自己的分析，不要分发。

## 4. `ram_locate.py` —— 用 h1 在转储里定位明文镜像

S5M2 的镜像基址不能从 S5 抄。与其猜地址，不如把「一段 RAM」和「包内 h1」直接对上：
只要这段明文真在转储里，哈希一比就中，**不需要密钥、不需要看懂代码**。

```bash
# 看哪些分区适合做定位
python3 tools/re/ram_locate.py --upd firmware/S5m2_V37.bin --list

# 在转储里找 program（默认 64 KiB 对齐）
python3 tools/re/ram_locate.py --upd firmware/S5m2_V37.bin --image dump.bin --partition program --align 0x10000

# 大区域 + 多进程
python3 tools/re/ram_locate.py --upd ... --image dump.bin --align 0x100000 --jobs 8

# 自检
python3 tools/re/ram_locate.py --selftest
```

成本 = 窗口数 × 分区大小。4 GB 区域、1 MB 对齐、46.9 MB 分区 ≈ 4096 窗 ≈ 192 GB 哈希 ≈ 2 分钟。

- ✅ 适用：`program` / `loader*` / `postboot*` / `osd*` 这类「解密后直接装载」的镜像
- ❌ 不适用：`compress_pr` 这类压缩态分区（装载后会被解压，哈希必然对不上）

## 5. `key_hypothesis.py` —— 已知密钥的派生/参数矩阵

假设手上有一把**同族密钥**（如 DC-S5 的载荷密钥），想知道它能不能用简单变换推出 S5M2 的。
9 族约 42 个候选 × 8 组参数（CBC/CTR × aux16/零/FF/密文首块），全部用包内 h1 判定。
**这不是密钥搜索**，候选空间只有几百个；负结果只证伪枚举到的族。

```bash
python3 tools/re/key_hypothesis.py --list-candidates --base-key <hex> --model MC8223
python3 tools/re/key_hypothesis.py --upd firmware/S5m2_V37.bin --base-key <hex> --model MC8223
python3 tools/re/key_hypothesis.py --upd ... --base-key <hex> --model MC8223 --only sha256
python3 tools/re/key_hypothesis.py --selftest
```

候选族：原样/截断/补零/重复/反转/字序、hex-ASCII、机型 ID 直接充当、哈希派生、
HMAC、XOR 机型 ID、AES 包裹（含「每分区用 aux16 包裹」）、PBKDF2、拼接。

## 6. `aes_pure.py` —— 纯标准库 AES 后端

没有 `cryptography` 时的兜底；`key_sweep.py` / `key_hypothesis.py` 会自动使用它。

```bash
python3 tools/packaging/aes_pure.py --selftest   # FIPS-197 C.1/C.2/C.3 + NIST SP800-38A F.2.1/F.5.1 + openssl 交叉
```

支持 AES-128/192/256 与 CBC/CTR/CFB/OFB，逐块实现，约 40–80 KiB/s。

## 7. 上游参考工具（不随本仓库分发）

下列脚本来自外部公开仓库 `yis2014/Lumix_S5`，**本仓库只引用思路，不转载代码**：

| 文件 | 作用 |
|---|---|
| `lumix_ml/usb_link.py` | Windows/WinUSB 服务模式通道（`04DA:2370`，`0x5c` 1 KiB 读、`0x9c` halfword 写） |
| `lumix_ml/dump_ram.py` | 按 1 MiB 分块搬物理内存 |
| `lumix_ml/fast_read.py` | 任意地址任意长度读 |
| `lumix_ml/key_material_hunt.py` | Thumb `ldr rX,[pc,#imm]` → rodata 指针 → 熵评分（**引导式**候选定位；迁 S5M2 需补 AArch64 的 `adrp/add` 配对） |
| `lumix_ml/hash_oracle_full.py` | 用目录 h1 扫描 RAM dump（就是本仓库 `key_sweep.py` 的判据来源） |

⚠️ 该仓库中出现的 16 字节字符串 / `keyregion.bin` 片段**不是**已验证密钥：
本仓库实测用其中之一去解 DC-S5 V2.9 `program`，三种 IV 均不命中包内 h1（见 `docs/21` §2.6 与 §六）。

## 8. 既有工具

| 文件 | 作用 |
|---|---|
| `upd_inspect.py` | UPD 容器只读检查（表探测 + 明文分区导出 + 双机型 diff） |
| `camset_parse.py` | `CAMSET01.DAT` 设置备份只读解析 |
| `emu_fwarm.py` | 函数级 Unicorn 仿真（验签核心复现） |
| `ptp_probe.py` | PTP/USB 探针（只读） |
