# 第三方参考项目与本地依赖（`vendor/`）

为保证开源仓库版权边界清晰与体积精简，`vendor/local/` 下的第三方克隆仓库及本地二进制依赖均已在 `.gitignore` 中屏蔽、不进入 Git 跟踪。以下列出本研究所参考或本地复用的上游开源项目：

| 本地目录（`vendor/local/`） | 上游项目 | 用途说明 |
|---|---|---|
| `Lumix_Tool/` | [USER-HFC/Lumix_Tool](https://github.com/USER-HFC/Lumix_Tool) | Panasonic 服务模式 / 通信协议与固件工具参考 |
| `lumix-firmware-research/` | [flickering-star/lumix-firmware-research](https://github.com/flickering-star/lumix-firmware-research) | LUMIX 固件格式与逆向工具参考 |
| `lumix-fullframe-reverse/` | [ShaoCI-Hz/lumix-fullframe-reverse](https://github.com/ShaoCI-Hz/lumix-fullframe-reverse) | 全画幅 LUMIX 固件逆向分析参考 |
| `lumix-s1m2-research/` | [Siegfried82/lumix-s1m2-research](https://github.com/Siegfried82/lumix-s1m2-research) | S1M2/S1M2E 固件逆向、内核与色彩管线参考 |
| `s5-unlocker/` | [rileydeacon/s5-unlocker](https://github.com/rileydeacon/s5-unlocker) | DC-S5 菜单与区域解锁机制对照 |
| `libusb/` | [libusb/libusb](https://github.com/libusb/libusb) | macOS 本地 `libusb-1.0.0.dylib` 动态库（用于 `tools/probes/ram_read.py`） |
| `zero75-reader/` | （本地独立 0x75 只读工具） | 独立服务模式 0x75 DRAM 只读校验参考 |

相关社区架构参考（设计借鉴，详见对应文档）：
- **[LumiMod/Luminol](https://github.com/LumiMod/Luminol)** — 启发 S5M2 L2/L3 插件热加载与持久化架构（见 `docs/02-plugin-arch/137-*`）
- **[LoredCast/lightbulb](https://github.com/LoredCast/lightbulb)** — RAM-only 补丁安全检查、写保护与 CI 校验思路（见 `docs/07-references/128-*`）

## 本地恢复方式

```sh
git clone https://github.com/USER-HFC/Lumix_Tool.git vendor/local/Lumix_Tool
git clone https://github.com/flickering-star/lumix-firmware-research.git vendor/local/lumix-firmware-research
git clone https://github.com/ShaoCI-Hz/lumix-fullframe-reverse.git vendor/local/lumix-fullframe-reverse
git clone https://github.com/Siegfried82/lumix-s1m2-research.git vendor/local/lumix-s1m2-research
git clone https://github.com/rileydeacon/s5-unlocker.git vendor/local/s5-unlocker
```
