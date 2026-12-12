# S5M2 固件解密密钥

## 密钥

```
<S5M2_AES_KEY_HEX>  (16 bytes / 32 hex chars, stored locally in research/keys/KEY_DC-S5M2.txt)
```

十六进制（无空格）存放在本地忽略文件 `research/keys/KEY_DC-S5M2.txt`（请勿提交到 Git）。

SHA-256（密钥本身）：`6a813558a40be762e944b72e86bacc1aab51c8260068d04b8f3cfc20c1849d92`

## 来源

从相机 DRAM 物理地址 `0x4_0F9E6B90` 读出，以明文 16 字节存放，
前后各有 16 字节全零隔开，是 320 字节范围内唯一的高熵块。

该偏移与 `lumix-s5iix-research-main` 记录的 S5IIX 密钥偏移（RTOS 镜像 +0xC0B90）完全相同。

## 验证

对 `firmware/S5m2_V37.bin`（UPD 容器，179,207,168 字节，58 个组件）验证：

- **已知明文检验**：`program` 组件前 48 字节解密后，与相机 `0x0840C990` 读出的 storage 扇区 0–3 完全一致
- **摘要级检验**：21 个 ≤256 KB 的加密组件，解密后的 SHA-256 **全部**等于目录记录里的摘要（21/21，0 失败）
- **轮数确认**：Nr=5 匹配，Nr=10 完全不匹配（0/48）—— 证实是 5 轮变体

## 密码参数

| 项目 | 值 |
|---|---|
| 密钥长度 | 128 位（16 字节）|
| 轮数 | **5**（密钥扩展按标准 AES-128 生成 11 个 round key，只用前 6 个；4 轮带 MixColumns + 1 轮不带）|
| 模式 | CBC |
| IV | 目录记录 `+0x3C` 起 16 字节，每组件不同 |
| 密文位置 | 文件偏移 `0x200 + addr` |
| 摘要字段 | 记录 `+0x1C` 起 32 字节 = **明文**的 SHA-256（不是密文的）|

## 容器格式（UPD）

```
0x000  64 字节头：magic "UPD\0"，含型号字符串（本文件是 "MC8223"）
0x200  "panasonic" + 32 字节（整包哈希/签名）
0x2A0  头部的前 64 字节副本
0x2EC  记录区起点，每条 92 字节：
        +0    12  名字（ASCII，NUL 填充）
        +12    4  u32 地址
        +16    4  u32 存储长度
        +20    4  u32 次地址
        +24    4  u32 标志（2=明文，3=加密）
        +28   32  摘要（明文 SHA-256）
        +60   32  IV（16 字节）+ 16 字节零
```

## 工具

- `aesr.py` —— 可选轮数的参考 AES 实现（来自 `lumix-s5iix-research-main`）
- `verify-digest-20261105/upd_parse.py` —— UPD 目录解析器（同上）

## 注意事项

**这是 Panasonic 的密钥。私有，不要公开。**
固件文件本身（`firmware/S5m2_V37.bin`）是 Panasonic 的签名固件，不要提交到仓库或分发。

---

## S5M2X 的密钥不在此仓库

S5M2X（DC-S5M2X / S5IIX）使用的是**另一把**按机型独立的密钥，不能解 S5M2 包，
S5M2 的密钥也不能解 S5M2X 包（两侧交叉测试均摘要不符）。

它的位置（上游私有仓库，未复制到本仓库）：

```
/Users/zhaowenchao/work_space/lumix-s5iix-research-main/
  analysis/key-recovery/key-oracle-20261125/KEY_DC-S5M2X.txt
```

密钥 SHA-256 前缀：`1948cf9f9517602f…`。上游记录其适用于 S5IIX FW 1.02 / 1.2 / 1.3 / 2.7，
43/43 组件摘要匹配；本仓库复测 2.7 也为 43/43（X 的 `loader1` 是全密文，没有 S5M2 那种明文前缀）。

> 密钥只用于解密升级包，不是功能解锁器。S5M2 与 S5M2X 的硬件/软件差异见
> [docs/03-features/97-S5M2X对比与USB-C外录解锁评估.md](../../docs/03-features/97-S5M2X对比与USB-C外录解锁评估.md)。
