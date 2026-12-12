# 01 · GitHub 研究生态

> 调研方式：GitHub Repo Search API 多轮关键词（`lumix firmware` / `S5M2` / `S1M2` / `S1R2` / `S1RM2` / `lumix ptool` 等）+ `q=lumix` 全量按星数排序过滤 + 两个主仓库全量 clone（含 `refs/pull/*/head`）

---

## 重要发现：成果藏在 PR 里

两个主仓库的 **main 分支只有"此路不通"和阶段性汇总**，真正的一手成果（漏洞 POC、实机数据、EEPROM 导出格式）在**未合并的 Pull Request** 里。只看 README 会得出"什么都没做出来"的错误结论。

```bash
# 拉全部 PR 分支（关键操作）
git clone --depth 1 https://github.com/Siegfried82/lumix-s1m2-research.git
cd lumix-s1m2-research
git fetch origin 'refs/pull/*/head:refs/heads/pr/*'
git branch --list 'pr/*'
```

---

## 核心仓库

### 1. ShaoCI-Hz/lumix-fullframe-reverse　★9

- 语言 Python　|　最后提交 2026-10-14　|　License CC BY-NC 4.0
- 覆盖：**S5M2X / S5M2 / S9 / S1 / S1H / S5**（六机型横向对比）+ L 卡口镜头
- 特点：**格式解析最彻底**。UPD 容器、58 分区、加密判定、签名布局、MTP 私有 opcode、镜头固件明文分析
- 结构：`docs/zh/` 9 篇研究笔记 + `tools/fwscan.py`（熵分析/签名扫描）+ `tools/pana_unpack.py`（UPD 解包）+ `analysis/` 102 个可复现脚本
- 可直接用的工具：

```bash
pip install pycryptodome zstandard
python tools/fwscan.py firmware/S5m2XV27.bin --window 65536 --strings
python tools/pana_unpack.py firmware/S5m2XV27.bin --list
python tools/pana_unpack.py firmware/S5m2XV27.bin --extract program --out-dir out/
```

### 2. Siegfried82/lumix-s1m2-research　★15

- 语言 C　|　最后提交 2026-10-09（状态文档更新至 10-14）
- 主样本：**DC-S1M2 V1.4** + 旧 GH2 阳性对照 + Leica SL3 封装对比
- 特点：**证据标准最严**。每条结论标注输入哈希、方法、输出、判定边界；有专门的 `DEAD_ENDS.md`（走不通的路线）和「已撤回的说法」章节 —— 这份自我纠错的诚实度在同类仓库里罕见
- 结构：`analysis/`（分实验目录）+ `s1m2_firmware_project/`（UPD 工具）+ `evidence/`（来源与散列）+ `docs/`
- 必读入口：

| 文件 | 内容 |
|---|---|
| `S1M2研究当前状态.md` | 当前进度、字节事实表、缺口 |
| `docs/DEAD_ENDS.md` | 确定走不通的路线 + 重新打开的条件 |
| `docs/CURRENT_STATUS_20261013.md` | 覆盖矩阵（哪条链走到哪） |
| `docs/RESEARCH_MAP_20261013.md` | 研究地图 |
| `s1m2_firmware_project/README.md` | UPD 提取/校验/重打包工具 |

---

## PR 索引（Siegfried82 仓库，最重要的部分）

| PR | 标题 | 价值 |
|---|---|---|
| #2 | S1M2 ROM BACKUP 实机验证（服务模式入口 Single 前置、菜单 8 项、DSC→SD 导出 6 区 EEPROM 格式） | ★★★ **最实用**，见文档 05 |
| #3 | LUMIX Flow APK v1.6.0 TLS 信任体系与相机 HTTP API 协议 | ★★ 客户端协议面 |
| #4 | LUMIX Lab S5M2 APK analysis | ★★ S5M2 客户端侧 |
| #5 | **S1RM2 (S1R2) FunctionFS 内核越界读写漏洞报告** | ★★★ **唯一 S1R2 实机 POC**，见文档 04 |
| #7 | S1M2 私有 exFAT 驱动实测（12 张卡盲测 + CVE-2023-4273 排除） | ★ 存储面 |
| #8 | S1M2 V1.4 FunctionFS 越界读实机验证：230 个稳定内核字节泄露点 | ★★★ 实机数据最全 |
| #9 | S5 evidence + S5M2 research gap audit | ★ 缺口审计 |
| #10 | verified S5M2 baseline and bounded AES replay | ★★ S5M2 侧基线 |
| #11 | Audit S5M2 Ver1/Ver2 OSS boot consumers | ★★ S5M2 启动消费者 |
| #12 | S5M2 full-corpus A+B corrections and compact handoff | ★ 勘误与交接 |

---

## 辅助项目（协议/控制层，不含固件逆向）

| 仓库 | ★ | 用途 |
|---|---|---|
| `Rambalac/GMaster` | 110 | Windows UWP 遥控 |
| `palmdalian/python_lumix_control` | 71 | Python Wi-Fi 控制 |
| `cleverfox/lumixproto` | 52 | GX80 Wi-Fi 协议逆向 |
| `njfdev/liblumix` | 34 | C++ 逆向驱动 |
| `Angelnable/LumaLink` | 12 | 安卓文件传输（明确支持 G100D / **S5M2**） |
| `sapoepsilon/lumix-remote` | 7 | macOS Wi-Fi/BT 遥控（web + CLI） |
| `totoantibes/LumixCameraAscomDriver` | 35 | 天文摄影 ASCOM 驱动 |
| `TomaszBojanowski/gpxcam-t1000e` | 13 | 蓝牙 GPS 注入（S5 协议逆向） |
| `flickering-star/lumix-firmware-research` | 0 | GM1/GM5 老机型（作者已标 Unmaintained） |
| `Rzbck/OpenGH5` | 2 | GH5 遥控工具 |

---

## S1R2 / S1RM2 的空缺说明

- `q=S1RM2` → **0 结果**
- `q=lumix s1r2` / `q=lumix s1rii` → **0 结果**
- `q=S1R2` → 6 结果，全部无关（随机个人项目）

**唯一与 S1R2 相关的实质性工作是 PR #5 那份内核漏洞报告**（未单独成库）。另在 Siegfried82 的 `analysis/s1r2_crypto_review_20261013/` 有对一份外部 S1R2 加密报告的逻辑审查，结论：CBC 首块公式代数正确，但**充要性、OTP 位置、"唯一 RAM 路线"均未被证明**，且报告未附 v1.1/v1.5 固件与运行日志。

> 换句话说：S1R2 在"固件逆向"维度是荒地，在"内核漏洞"维度是已开垦的。想动手的话，S1R2 的性价比最高 —— 有现成 POC，没有重复劳动。
