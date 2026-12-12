# 24 · 第三方索引复核：L-Rumors「Sigma 与 Panasonic 项目全表」

> 建立日期：2026-11-27
> 来源：https://www.l-rumors.com/here-is-the-full-list-of-all-sigma-and-panasonic-hack-projects/
> 页面自述 **Updated: 11 November 2026**（比本文晚 16 天，**已过时**）
> **证据等级声明**
> * ✅ **本机可复现**：`web_extract` 被网络策略拦（报 private/internal address），改用浏览器直读；
>   正文 innerText 共 12,209 字符，全部行逐条读过；表格为站方自述，按**站方口径**转述。
> * 🟡 **推理**：§四「对本仓库的影响」。
> * ❌ **未验证**：站方各条目的状态判定（我们未逐条复跑）；文章 5 条评论未能取到（不在 DOM 内）。
> * 术语约定：站方原文含 `hack / unlock` 等词，引用处标**原文**；我方叙述用「功能档位开放 / 运行时 RAM 补丁」。

---

## 一、这张表对我们最有用的一点：它给了独立第三方判定

站方对 Magic Lumix 的判定栏（原文）：

> `Developer claim` / `No verified public release`
> `Required firmware unspecified` … `A public build, source package and independently verified
> shooting-feature unlock have not been established. RAW recording and other suggested additions
> remain prospective.`

这**与本仓库 [09](09-eoshd逆向路线.md) §九 的结论逐字同向**（源真实 ✅ / 方法自洽 ✅ / 可核验制品 ❌）。
区别只在于：他们写于 11-11，我们记到 11-27。**结论没变，只是他们的版本更旧。**

---

## 二、站方全表（11-11 口径，逐行）

### Sigma fp（表里最详细的一块，全部要求**固件恰好 5.02**、不支持 fp L）

| 项目 | 内容 | 状态 |
|---|---|---|
| `fpSup` | CinemaDNG 开放画幅：OG2K / OG3K（3008×2000）/ OG3.5K（3456×2304）/ OG4K（3840×2560）/ 裁切 S16 | 真机演示过格式 |
| 无损压缩 | CinemaDNG 硬件无损（3K 12-bit 到 SD/SSD 实测）；部分帧仍非压缩 | 部分配置真机测过 |
| `Gyro2` | 把运动/时码/镜头数据写进 CinemaDNG 帧，配 Resolve 插件做增稳 | 后期流程演示过 |
| RAW-View 等 | RAW 监看曲线、变形宽银幕去挤压预览、录制中点按变焦、屏幕旋转/镜像 | 公开实验工具，部分已测 |
| Sensor Lab / 14-bit | 自定义读出实验；开发者自报 6048×4040 拍了 41 帧压缩 RAW | 短时捕获，**长时间录制未成立** |
| `sigma-fp-supmod` R168 | 独立的 CinemaDNG 配置器（3:2 / 16:9 / 2:1、可选裁切、带宽目标、帧内陀螺数据） | 单机单创作者验证，各档位验证程度不一 |
| Jose Hurtado 分支 | fpSup 另一套卡构造器：2:1 3552×1776、OK 键/方向键变焦、可配去挤压系数 | 部分组件真机测过，Loader v4 移植未全测 |

**加载方式**（站方 compatibility 段原文要点）：`They load patches into memory from the card`
—— 从卡把补丁加载进内存，属实验性质，会冻结或录失败；必须配对应 Loader/模块/后期插件。

### Panasonic

| 机型 | 项目 | 状态 |
|---|---|---|
| LUMIX S9 | Andrew Reid「Magic Lumix」，声称开机从 SD 卡执行自制代码 | **Developer claim / 无已验证公开发布** |
| S1 II / S1R II / S1 IIE / S5 II / S5 IIX / S9 | **V-Log Alchemy**：把富士等机型观感转到 V-Log/V-Gamut，含 .cube 与 DCTL | 已发布的 LUT/软件流程，**无固件修改** |
| 同上 | **Sosang**：浏览器端胶片/印刷观感工作室，33 点 .cube 导出 | 公开 LUT 工具，样片来自 S1 II |
| 初代 S5 | **LUMIX Remote**：浏览器/命令行 Wi-Fi 控制、实时取景、触摸对焦、间隔拍摄、自动导入 | 开发者验证，**无固件修改** |
| 初代 S5 | **lux-lat-long-log**：ESP32 + GNSS 经 BLE 给照片写真实 GPS 到 EXIF | DIY 外设，**无固件刷写** |
| S5 IIX | **liblumix**：早期 C++ Wi-Fi 驱动（遥控曝光、RAW/JPEG 下载，面向 Linux/树莓派/INDI） | 早期开发库 |
| S1R II + S5 IIX | 经 USB-C 网卡（AXAGON ADE-TXCA）走有线以太网联机 | 单人兼容性报告，**无固件修改** |
| Leica SL 系列 | — | **未找到任何已验证的公开固件功能开放** |

---

## 三、这张表 16 天里漏掉的东西（我们的增量）

| # | 遗漏项 | 发生时间 | 为什么重要 |
|---|---|---|---|
| 1 | **`rileydeacon/s5-unlocker`（S5 Unlocker）** | 11-24 | 首个**公开、MIT、真机验证**的现代代际 LUMIX 功能档位开放（初代 DC-S5 FW2.9）：服务模式 USB 改 RAM，6K open gate / 5.9K / 时长解除挂进原厂菜单。站方整张表**没有它**，如果补上，Panasonic 一栏的定性会从「只有开发者声称」变成「已有开源已发布工具」→ 见 [23](23-S5-Unlocker公开实现对照与S5M2迁移评估.md)（本仓库已按主人判定关闭该路线，**此处只是索引更正，不代表重启**） |
| 2 | **Andrew 11-18 的 XPAN 6K 48p** | 11-17 / 11-18 | 首个自称的**功能级**成果（6048×2240、零掉帧、约 200 Mbps），站方仍写成「RAW 等仍是前瞻」 |
| 3 | Andrew 11-24 / 11-25 进展 | 11-24 / 11-25 | 自带无损 RAW（3K 全画幅从 6K 降采样）、又发现 2 个 sensor mode（open gate 48p）、**免费安装器「本周」发**、目标固件改为 2.1 —— 截至 11-27 09:26 **仍未发布** |
| 4 | **`yis2014/Lumix_S5`** | 持续 | 初代 DC-S5 的系统性研究：`HANDOFF` / `ADDRESS_TABLE` / 服务模式 USB / 自定义快门音，且已把 S5 Unlocker 吸收为 `integrations/s5-unlocker/` |
| 5 | **`flickering-star/lumix-firmware-research`** | 11-26 仍在更新 | **GM1/GM5 桌面端更新器 v0.2.12**：能通过服务模式做**真实 Flash 写入**（与 S5 的纯 RAM 补丁不同类）、支持 **32 MiB 全片 Flash 备份 + 中断续传**、26 种原厂语言开放、GM1S 的 SD/AHX 更新路径。站方完全没收录 |
| 6 | `nevercinema` 的 S5 时长解除 | 11-23 | 初代 S5 上解除 10-bit 30 分钟限制，需服务模式 USB 连接、非永久 |

### 3.1 一条必须记下的新负结果（来自第 5 项）

`flickering-star` 仓库首页顶部自我撤回：

> 「原文」`**Recording-limit removal is withdrawn.** The owner reports corrupt SD video files after
> recording beyond 30 minutes.`

**含义**：把「时长限制解除」做成**持久化 Flash 补丁**的那一批做法，在 GM1/GM5 上被机主自己发现
**超过 30 分钟后 SD 视频文件损坏**。对任何「解除时长/提高码率」的计划，这是一条跨机型的警告：
**能录 ≠ 文件可用**。若我们要碰 S5M2 的时长/码率类档位，验收标准必须包含「长片完整性回读」，
不能只看录制没中断。（同族证据：S5 Unlocker 的 `0x0098` 400M ALL-I「表里有但拒录」，
见 [23](23-S5-Unlocker公开实现对照与S5M2迁移评估.md) §四。）

---

## 四、对本仓库结论的影响

| 问题 | 这张表之前 | 这张表之后 |
|---|---|---|
| Magic Lumix 是否有可核验制品 | 我方判定 ❌ | **独立第三方同判定 ❌**（可信度提高，结论不变） |
| S5M2 有没有公开的代码执行路线 | 无 | **仍无**。表里 S5 II/S5 IIX 只出现在 LUT 类工具里，全表没有一条 S5 II 侧的代码执行项目 |
| 有没有别的机型可作同构先例 | DC-S5（RAM 补丁）/ GM1·GM5（Flash 补丁） | **Sigma fp**：从卡加载补丁进内存、**固件版本必须精确匹配**、由多个独立分支维护 —— 与 EOSHD 的卡自启主张同构，且是**真机演示过**的成熟案例 |
| 是否重启已关闭的 S5 路线 | — | **否**。主人 2026-11-27 判定不变；本文只做索引更正 |
| 是否改变 MP4(Lite) 4K60 的可行判断 | — | **不变**。公开生态里没有任何 S5M2 代码执行路线；剩下的仍是 PTP 只读读表 / 官方 GPL / 等他方支持 |

### 4.1 一个可借鉴的方法论（来自 Sigma fp 一节）

fpSup 生态的做法值得抄：**主构建器 + 多个独立分支 + 每档位单独标注验证程度 + 明确「必须固件 5.02 精确匹配、
不支持 fp L」+ 后期插件配套**。这正好是本仓库 [06](06-路线评估与风险.md) 使用边界与
[13](13-dc-s5成果对照.md) 五条纪律的同类写法 —— 说明「按制品分档 + 按版本锁死」是这个领域的通行证据标准。

---

## 五、来源

| 类型 | 链接 |
|---|---|
| 本文主体（站方全表，Updated 11-11，正文 12,209 字符） | https://www.l-rumors.com/here-is-the-full-list-of-all-sigma-and-panasonic-hack-projects/ |
| 遗漏项 1 | https://github.com/rileydeacon/s5-unlocker @ `0294208` |
| 遗漏项 4 | https://github.com/yis2014/Lumix_S5 @ `224d85e` |
| 遗漏项 5 | https://github.com/flickering-star/lumix-firmware-research @ `3f1f05e`（2026-11-26） |
| 遗漏项 2/3 现场 | EOSHD `topic/90652`，见 [22](22-EOSHD帖子回看-2026-11-27.md) |
