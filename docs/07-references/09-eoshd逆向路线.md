# 09 · EOSHD（Andrew Reid）逆向路线全梳理

> 整理日期：2026-11-17　|　**回看更新：2026-11-19**（新增第九节，时间线补 11-17 / 11-18）　|　来源：EOSHD 论坛帖 + EOSHD 博客文章（全部公开内容）
> 用途：对标我方路线，判断"哪些能抄、哪些抄不了、哪些是他没说"
> 边界：本文件只记录**他自己的公开自述**，不含任何未公开技术、不含代码

---

## 一句话

他的路线核心不是"改固件参数"，而是**让相机在 boot 时从 SD 卡自动执行自己编译的 C / ARM64 代码**（Canon `autoexec.bin` 那种模式），用 LLM 把固件 ROM 静态反编译成 C，再在上面写应用。他明确不走"解密固件包 → 改 → 重刷签名"这条路。

---

## 一、四条战线（他自己公开的进度）

| 品牌 | 入口/机制 | 进度（自述） | 关键引证 |
|---|---|---|---|
| **Canon**（R8/R5） | 不走固件更新器，不解密、不签名；代码从卡跑，拔卡即恢复 | R8 跑通 Mario 64 @30fps；R5 跑通并已用相机内 **GPU/OpenGL** 渲染；5D2 的胶片模拟 app 已移植到 R5 | 博客《EOSHD BACKROM hack: Mario 64 on the Canon EOS R8》；论坛 10-29 / 11-04 |
| **Sony**（RX10 IV） | `bootin.elf` —— "Sony 版的 autoexec.bin"；工具 `ma1co/sony-pmca-re` | 11-05：已能跑脚本（测试 C 脚本）；下一步"开机自动跑，不用 service mode、不用 USB 连接" | 论坛《Sony hacking live updates》11-04 / 11-05 |
| **Panasonic**（S9 / GX80 / GF1 / GM5 / GX9） | 制造一个"从卡自动执行"的入口；老机型靠未加密固件，新机型靠未公开手段 | 11-08：**GF1 world first**，开机自动跑卡上 `autoexec.bin`；11-09：宣布 **S9 + GX80** 已破解；GM5/GX9 排队 | 论坛《Looking for Gh2 patches》11-07/11-08；《Magic Lumix》11-09~11-15 |
| **Sigma fp** | （他人主导 fpSup，他跟进） | 提过自己在做 Sigma FP hack | 论坛 10-09 |

---

## 二、通用方法论（这是他真正的"路线"）

### 1. 静态重编译：LLM 把 ROM 翻成 C

> "For a human to do a static recompile of a binary app to C, you are talking something in the region of 48,000 functions… the recompile produces upward of 8 million lines of C code. That's around 6 years work for an expert team. **Claude compressed that work down to a single weekend.**"

- R8 的 ROM/OS（DryOS）= 约 4.8 万个函数 → 反编译出约 800 万行 C
- 用过的模型：Claude（主力）、Codex、GPT-6 Astra（他说"Astra 对逆向的护栏比 Claude 松得多"）、Mistral 大模型（"Le Chonk"）
- 他自己的评价：DeepSeek 4.1 Flash "还行"，但"不能拿钝刀去参加枪战，相机的小命悬在这儿"

### 2. 先写 C 原型，在 Mac 的 ARM 模拟器上测，再上机

> "I worked through a number of more simple app prototypes all in C and **tested Mac-side on an ARM emulator** until being in the position to do Mario 64."

升级路径固定：**彩色方块 → 带贴图的旋转 3D 立方体 → 移植完整游戏**。
刷固件前先做模拟器的原因他自己写了：怕变砖（"flash buggy firmware still in development to test it in-camera does risk a bricking moment. That's why it might be necessary to make an emulator first"）。

### 3. 用"跑游戏"做端到端能力验收

这是整套方法里最值得学的一招。他的原话：

> "Quake on the S9 is a proof of concept, a way to understand all the CPU and camera systems… it's now understood **how to draw on screen**, **how to disable default key actions and override them with our own control scheme**, **how to manage DMA memory and read/writes to the card**. That's why a complex game is better than taking baby steps with 'hello world' stuff or menu tweaks."

翻译成验收清单：**屏幕绘制 → 按键劫持 → DMA 内存管理 → 卡读写**，四件都通了，才有资格谈"加功能"。

### 4. 最后才做真正的功能

- Panasonic：raw video、open gate、V-LOG（目标 GX80）
- Canon：胶片模拟、halation、颗粒、自定义 LUT、open gate、未压缩 Cinema DNG 4K RAW
- Panasonic 老机型：LUT → Custom Photo Style（GH2）
- 尾声才谈"相机当开发平台 / app 商店"（他反复拿 M-Vave FM-1、Behringer 开源举例）

---

## 三、Panasonic 这一段的具体路线（三阶段）

### 阶段 1：复活旧工具链（10 月）

- GH2 是"最后一批未加密固件的松下"
- 即使后来加密，"Vitaliy 找到了解密办法"（即 PTool 时代）
- 他的动作：**把 PTool 移植到 macOS**，复活 GH1/GH2/GF1 项目
- 目标：`LUT → Custom Photo Style` 之类，比改码率更实用

### 阶段 2：验证"能不能从卡执行代码"

> "I also want find out if apps and code can run off the SD card like it does on Canon's cameras with autoexec.bin. **If so, we can go far beyond just patching firmware parameters for bitrates!**"

这一步是他路线的分水岭：**参数 patch（PTool 路线）→ 代码执行（Magic Lantern 路线）**。

### 阶段 3：没有官方入口就自己造一个

他 11-07 列了三条备选，并按风险排序（原文四档，见下节）：
1. 若固件里已有"从卡执行"路径 → 只改一个标志位（最安全）
2. 改固件机器码，重编译后刷入，打开一个入口（service mode 或卡自启）→ 中风险
3. 全自定义固件，app 全刷进 ROM → 高风险，只在旧机器上试

### 中途的转向记录（重要）

- **11-04**：「The Panasonic hacking is hitting a bit of a dead end」→ 转去 Sony RX10 IV
- **11-07**：目标仍是"从卡跑代码"，GX80 service mode 能进但比 GH1 锁死得多；**"After the GH2, Panasonic went ape shit and tightened everything up — much more so than Canon and Sony did."**
- **11-08**：GF1 打通（老机型，未加密固件）
- **11-09**：宣布 S9 + GX80 打通（新机型）
- 从"撞墙"到"新机型打通"= **5 天**

---

## 四、他给的四档风险分级（11-07 原文，值得原样保留）

| 档位 | 做法 | 他的原话要点 |
|---|---|---|
| 🟢 **无警报（最低风险）** | Canon 模式：官方固件本就有"从卡跑代码"的功能，只改一个参数让它生效 | "就像给 Lumix 用键组合进 service mode，只不过是通过固件更新器写一个标志位。**这更像手机的应用商店，而不是非法破解**" |
| 🟡 **消防演习（稍吓人但罕见）** | EPROM 写入瞬间崩溃 → ROM 数据损坏；**"还有通过 USB 探测那类东西"** | 15 年没遇到过；"探 USB 的时候要当心" |
| 🟠 **轻微警报** | 改固件机器码 + 重编译二进制刷入，用来打开一个入口 | "**必须刷自定义固件，所以要非常小心**" |
| 🔴 **震耳警报** | 全自定义固件，app 全刷进 ROM | "可能永久锁死，只能返厂重刷或换主板。**我不会在贵的机器上试，只会在被打残的旧机器上实验**" |

> 注意 🟡 档里那句"probing shit via USB" —— 说的是 usb 层探测（PTP 等）。他对这条路的评价是"有风险但可控"。

---

## 五、明确"他没说"的部分（这才是关键）

| 问题 | 他的回应 | 证据 |
|---|---|---|
| **S9 的首次注入怎么做的？** | 「Installing / enabling it for first time however is **not a neat package yet**」—— 只承认"不干净"，不说是什么 | 11-11 |
| **是只分析公开固件包，还是从硬件 dump ROM？** | **回避**。有人（symbolicexchange）11-12 直接问了，他回了一段嘲讽式"配方"（下载 Claude、买 S9、"真正的秘密是 Le Chonk"），没有回答 | 11-12 |
| **源码/二进制** | 「闭源几个月，之后再看」。理由是法律风险 + 不想被砖机索赔 | 11-11 |
| **是否拆机** | 从未提及硬件介入；但他也从未否认 | — |

### 我方推算（不是他的说法）

1. 他 11-04 说 S9 **连 ROM dump 的 service mode 键组合都不响应**（G9II 响应但只导元数据/设置，不导固件）。
2. 松下 UPD 固件包的加密层，社区（含本仓库）已穷举无解 → **静态解析公开固件包不可能拿到视频模式清单**。
3. 但他 11-15 说「On the Lumix S9, finding all sorts of extra video modes that they're not using」——**能列出 S9 固件里的视频模式，说明他手里有 S9 的明文数据**。
4. 明文只有三条来源：① 硬件只读 dump（拆机/UART/SPI）② 内存读原语（PTP/FunctionFS 类漏洞）③ 某条未公开的未签名加载路径直接把卡上文件读进 RAM 再看。

→ **结论：他必然掌握了其中至少一条，而这正是他拒绝回答的那个问题。**

---

## 六、对我方（S5M2）的取舍

| 他的做法 | 我方能否复用 | 说明 |
|---|---|---|
| LLM 静态重编译 ROM → C | ⚠️ **卡在前置条件**：我们没有 S5M2 明文 ROM | 他能做是因为他有明文；我们缺的就是这一步 |
| Mac ARM 模拟器写原型再上机 | ✅ 可复用 | 前提是先有目标地址/外设定义 |
| "跑游戏"做端到端验收 | ✅ 思路可复用 | 我方目前不需要，因为目标只是参数层 |
| 从卡自启代码 | ❌ 抄不了 | 入口未公开，且 S5M2 是工作机，不宜冒险 |
| PTP 只读探测 | ✅ **已有**（`tools/ptp_probe.py`） | 零风险，且能直接回答 4K60 档位是否存在 |
| 官方 GPL 索取 | ✅ **他完全没走这条路** | 松下有 OSPO 公开内核/U-Boot 源码，是可合法拿到的最大块信息 |

**我方优先级结论**：S5M2 的目标（MP4(Lite) 4K60）本质是**参数档位缺失**，不是"需要跑自定义代码"。所以正确顺序是
**① PTP 读运行时质量表（零风险）→ ② 官方 GPL 源码补全认知 → ③ 才考虑代码执行层**，而他现在卡在 ③ 且不肯公开。

---

## 七、时间线（全部有帖可查）

| 日期 | 事件 |
|---|---|
| 2026-03-11 | 在论坛找 GH2 patch（personal-view 已下线） |
| 2026-10-06 | 「GH2 是最后一批未加密固件」「Vitaliy 找到过解密办法」；开始用 Claude 研究 GH2 |
| 2026-10-09 | 「Claude Code 和 Codex 让相机侧很多事情成为可能」 |
| 2026-10-29 | R8 BACKROM 博客文章 + 视频（Mario 64 @30fps，软件渲染） |
| 2026-11-04 | R5 上用**相机内 GPU/OpenGL** 跑 Mario 64；同日称**松下撞墙**，转 Sony |
| 2026-11-05 | Sony RX10 IV 能跑 C 脚本；下一步做开机自启 |
| 2026-11-07 | 复活 GH1/GH2/GF1 + PTool 移植 macOS；给出四档风险分级；GX80 进行中 |
| 2026-11-08 | **GF1 world first**：开机自动跑卡上 autoexec.bin |
| 2026-11-09 | **宣布 S9 + GX80 已破解**（"第一次自 GH2 以来的松下破解"） |
| 2026-11-11 | S9 是 64bit CPU；卡自启不需要 service mode；首次安装不干净；闭源数月 |
| 2026-11-12 | 解释能力边界：屏幕绘制 / 按键劫持 / DMA / 卡读写已打通；回避"是否硬件 dump" |
| 2026-11-13 | **发布条件公开挂牌**：至少 $100,000 捐款 + 至少 5 个 YouTuber 共 100 万播放量 credits |
| 2026-11-15 | GM5 固件里有未接菜单的 4K 模式；S9 固件里有大量未启用的视频模式 |
| 2026-11-16 | 与另一名 R6 开发者（做 shutter angle / ML 式菜单）交流方法，对方走 Canon BASIC 路线 |
| 2026-11-18 | **S9 上解锁 XPAN 宽幅全画幅 6K 48fps**（约 6048×2240，用满 6K 全宽、不裁左右、不加黑边）；称全宽 50p/60p 模式本来就在固件里；安装方式改为「Mac/Windows 应用经 USB 改机、不刷固件、目标风险 ~0.1%」；明确「自制固件不可能，签名密钥只在松下手里」，且**故意不公开原理** |

---

## 八、来源清单

| 类型 | 链接 |
|---|---|
| 博客（Canon 方法论全文） | https://www.eoshd.com/news/eoshd-backrom-hack-mario-64-on-the-canon-eos-r8/ |
| 论坛 · Magic Lumix | https://www.eoshd.com/comments/topic/90652-magic-lumix-panasonic-s9-and-gx80-officially-hacked/ |
| 论坛 · GH2 patches（11-07/11-08 方法论+风险分级） | https://www.eoshd.com/comments/topic/90433-looking-for-gh2-patches/page/2/ |
| 论坛 · Sony hacking live updates | https://www.eoshd.com/comments/topic/90646-sony-hacking-live-updates/ |
| 论坛 · R8 过程帖 | https://www.eoshd.com/comments/topic/90641-a-little-something-ive-been-working-on-for-eos-r8/ |
| 论坛 · G80/G81 无限录制（11-04 ROM dump 讨论） | https://www.eoshd.com/comments/topic/25492-panasonic-lumix-g80-g81-unlimited-recording/ |
| 论坛 · 2013 vs 2026（mod 分类讨论） | https://www.eoshd.com/comments/topic/90648-2013-vs-2026-in-camera-mods-and-software/ |
| 第三方工具（Sony 路线公开工具） | https://github.com/ma1co/sony-pmca-re |

---

## 九、2026-11-19 回看：11-17 之后的更新

回看方式：EOSHD 帖 `topic/90652` 全 3 页 52 楼逐条取 `time[datetime]`（最新 11-18T15:49Z）；L-Rumors 破解项目列表页；GitHub 两仓库 `ls-remote` + `refs/pull/*/head`。

### 1. 新事实（帖内原文口径）

| 时间（UTC+8） | 内容 | 性质 |
|---|---|---|
| 2026-11-13 19:33 | 发布条件：「至少 $100,000 捐款 + 至少 5 个 YouTuber 共 100 万播放量的 credits」 | 商业条件，非技术 |
| 2026-11-15 20:14 | GM5 固件里有未挂菜单的 4K 模式；S9 里「finding all sorts of extra video modes that they're not using」 | 已在时间线 |
| 2026-11-18 07:08 | **XPAN 宽幅全画幅 6K 48fps 在 S9 上解锁**；用满 6K sensor 全宽、左右不裁；「full width 50p 和 60p 模式本来就在固件里」 | **首个功能级成果**（此前只有 Quake） |
| 2026-11-18 21:41 | 已连续多个片段零掉帧；屏幕仍显示 6K 23.98p（字形未改）；liveview 流畅无需遮幅 | 实机验证 |
| 2026-11-18 23:31 | 输出约 **6048×2240**，不加黑边（回答 Anaconda_ 关于是否只是黑边的问题） | 实机验证 |
| 2026-11-18 21:41 | 安装方式定调：**不刷固件**，做 Mac/Windows 应用经 USB 改机，目标风险「~0.1%」；已有「Magic Lumix」启动器（按 Q 选功能 / 玩 Quake） | 分发方式 |
| 2026-11-18 23:31 | 「不能自制固件，安全签名，只有松下握密钥」；且**故意不公开原理**，担心松下在后续更新里 nerf | 与 doc10 结论一致 |

### 2. 对 S5M2 的判断（本轮回看不改变原结论，但加强其中一条）

- **加强了「模式门是产品层」这条**：S9 与 S5M2 同代同 24MP sensor。S9 能跑 6048×2240@48fps，且他明说这些全宽 50p/60p 模式**本来就在固件里**——说明读出/编码带宽远高于产品定位给的上限，缺的是记录+菜单链路而不是硬件。
- **但杠杆不变**：他做的是**代码执行层的解锁**（RAM 内改质量表/驱动调用），不是 PTP 参数设置。我们要的 MP4(Lite) 4K60（S9 官方 V2.1 就有，S5M2 只写「格式兼容」）仍然是先用只读 PTP 读 `0x0600001A` 详情表确认记录在不在——在，就试设 id（零风险）；不在，才轮到代码执行层。
- **不能把他当依赖**：源码不公开、原理不公开、还挂了 10 万美元 + 百万播放的门槛；支持的机型列表（S9/GX80/GM5/GX9）里**没有 S5M2**。任何以「等他发」为前提的排期都不成立。

### 3. 第三方索引仍是滞后状态（别被标题骗）

| 来源 | 状态 | 核验 |
|---|---|---|
| L-Rumors 破解项目列表 | 最后更新 **2026-11-11**，S9 条目仍是「Developer claim / No verified public release」 | 未收录 11-18 的 XPAN 成果 |
| EOSHD 博客 | 最新仍是 10-28《BACKROM: Mario 64 on EOS R8》，XPAN 文章/YouTube 均未发 | 他 11-12 就说过「video coming soon」 |
| GitHub `Siegfried82/lumix-s1m2-research` | HEAD 仍 2026-10-14，PR refs 到 **#12**，无新增 | `ls-remote` 实测 |
| GitHub `ShaoCI-Hz/lumix-fullframe-reverse` | HEAD 仍 2026-10-14，无新提交 | `ls-remote` 实测 |

> 结论口径：**技术面确有新进展（11-18 首次拿到功能级解锁 + 实机数据），发布面零进展（无包、无源码、无原理，且明确要钱要流量）**。按 skill 的三分法：源真实 ✅、方法自洽 ✅（他自己承认签名墙，与容器分析一致）、可核验制品 ❌。

---

## 十、2026-11-19 二次回看（补 11-18 后半天的 8 条新帖）

回看方式：`topic/90652` 全 3 页共 60 帖，用浏览器取每帖 `time[datetime]` 原始属性（不读渲染出的 "x hours ago"），按 UTC 排序后转 CST。
上一轮记到 `2026-11-18T15:49Z`；**本轮新增区间 `2026-11-18T18:07Z → 23:14Z`（CST 11-19 02:07 → 07:14），共 8 帖**，其中 3 帖来自 Andrew 本人。

### 10.1 新事实（按时间，CST）

| 时间（UTC+8） | 作者 | 内容 | 性质 |
|---|---|---|---|
| 11-19 02:07 | Andrew | 回应"Lumix 会不会管"：估计不会（类比 Nikon） | 观点 |
| 11-19 02:55 | murder（自称 S5 用户） | 长提问 + 附带 S5 容器的实测细节（见 10.3） | **技术情报** |
| 11-19 05:22 | **Andrew** | **「S5M2 is on the road map, but I don't currently have the camera」**；「I have the G9M2 and that seems to use the same setup as S9, so pretty confident the hack has legs on other modern gen Lumix bodies」；顺序：**S9 先 → GX80 → GM5 → G9M2 与 S5M2 → 可能 S1H**；GF1/GH1/GH2 也会做 | **路线图首次点名 S5M2** |
| 11-19 05:31 | **Andrew** | **激活机制明确**：「once a camera has been supported, it is activated via my Magic Lumix app over USB. **Then after that, everything runs off the card**」 | **两段式：USB 一次性激活 + 之后卡自启** |
| 11-19 05:41 | 网友 | 请求支持 S9 **v2.1**；并提到「The addition of 4K 60p in MP4 Lite」；希望解锁 MP4 Lite 24p | — |
| 11-19 06:51 | **Andrew** | 「It's likely 2.1 will be ok but it needs me to support it, check it, hack it again」；**他停在 v2.0**，不希望更新 | **版本强绑定** |
| 11-19 06:58 | 网友 | 表达理解，愿为 Patreon 付费 | — |
| 11-19 07:14 | **Andrew** | 「A Patreon would allow me to get more cameras, support more firmwares, release stuff for free. **I'll set one up tonight!**」 | 众筹模式落地 |

### 10.2 由此产生的三条判断

1. **S5M2 不是「能不能」的问题，是「他什么时候买机器」的问题。**
   他缺的只是硬件（"I don't currently have the camera"），而 Patreon 的直接用途就是买机器。
   但顺序上 G9M2 与 S5M2 排在 GM5 之后 ⇒ **不应把任何排期挂在这条线上**（他至今 11 天没有交付任何包）。

2. **「G9M2 与 S9 用同一套 setup」是他自己给的同族押注理由。**
   S5M2 与 G9M2 同为现代代际机身，这与本仓库 docs/11 的容器同构结论（`program`/`compress_pr` 尺寸完全一致）方向一致。

3. **卡自启不是纯卡侧，需要一次性 USB 激活** ⇒ **他必然完成过一次对机身的持久化写入**。
   这正是 DC-S5 研究撞死的那一步（「持久化跳过验签：很低」，见 docs/13 §二 L5）。
   → 这条是目前**最有价值的新情报**：它证明「持久化 flag 写入」在松下现代机身上是可行的，
   且是通过 **USB** 完成的（不是拆机、不是服务模式）。

### 10.3 murder 给出的 S5 容器实测（与本仓库 docs/02 高度吻合）

原话要点：
* 「the 'Firmware Update' menu item is only selectable for **roughly the first 10 seconds after power-on**, then it greys out」
* 「Inside that window it compares the **header version field at 0x1C** against the body version — 2.91 gives 'Start update', 2.90 gives 'already installed'」
* 「The directory also looks editable: **I retargeted a zero-length partition's flash address, recomputed the CRC32 at 0x40, and the update ran and booted normally afterwards**」

对照本仓库：

| 他的说法 | 我们的记录 | 关系 |
|---|---|---|
| 版本字段 @ `0x1C` | docs/02：版本在 `0x1C`/`0x1E`，目录副本在 `0x2A0` | ✅ 一致 |
| `CRC32 @ 0x40` | docs/02 / docs/11：`CRC32 字段 @0x040` | ✅ 一致 |
| 零长分区可改且仍能刷 | DC-S5：`loader2/loader3/storage/boot` 为 `size=0` 的逻辑声明 | ✅ 独立复现 |
| 更新菜单有 10 秒窗口 | 我们记的是「服务模式置灰、正常模式可用」 | **新增细节**：还存在开机时间窗 |

> ⚠️ 口径：以上是**论坛用户自述**，非第三方验证；但他的字段位置与我们的独立分析逐项吻合，
> 这在该领域的可信度评分里属于「方法自洽性高」。不能由此推断他能破签名——他明确说的是
> **改目录 + 重算 CRC 后官方更新仍能跑**，不是刷自制载荷。

### 10.4 本轮「没变」的部分（避免误判为进展）

| 项 | 状态 |
|---|---|
| 发布包 / 源码 / 原理 | **仍然零**（他 11-18 明说要隐藏原理以防松下 nerf） |
| 支持机型 | 仍是 **S9（v2.0）+ GX80**，GM5 未发 |
| `Siegfried82/lumix-s1m2-research` | 零新提交，HEAD 仍 `8f625cf`（**2026-10-14 14:03 +0300**） |
| `ShaoCI-Hz/lumix-fullframe-reverse` | 零新提交，HEAD 仍 `62d77cb`（**2026-10-14 13:55 +0800**） |
| L-Rumors 索引 | 未检索到破解状态列表的更新版本（近期该站全是新 Cine 机型传闻） |

### 10.5 修正本仓库上一轮的一个推断

上一轮（docs/09 §九 + 对话）推断「他 11-18 的转向大概率就是放弃卡自启、改走 USB RAM 改机」——**这个推断不准确，本轮修正**：
他的原话是**两段式**（USB 一次性激活 → 之后一切从卡运行），不是二选一。
原推断错在把「安装方式」当成了「运行方式」；实际上 USB 是**激活**，卡是**运行载体**。正确表述见 10.2 第 3 条。

