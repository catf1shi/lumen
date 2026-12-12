# 41 · 蓝牙配对与 Wi-Fi 凭据下发协议

> 建立日期：2026-11-28　|　证据等级：**A**（反编译源码逐行核对 + 已跑通的 ESP32 实现对照）
> 外部参照：[lumix-esp32-gps](https://git.ironz.cn:8443/fyved24/lumix-esp32-gps)（本地克隆在 `external/lumix-esp32-gps/`）
> 源码：`external/decompiled/lumixflow-1.7.0/`（权威）· `external/decompiled/lumixlab-3.1.0/`（部分 jadx 残缺）

---

## 〇、结论摘要

1. **相机先用 BLE 把 Wi-Fi 的 SSID 和密码直接给你**，不需要猜、不需要扫二维码、不需要看机身标签。
2. **SSID 是明文**（UTF-8，需 `trim()`）；**密码是加密的**，用 BLE 握手拿到的 4 字节密钥做「逆置换异或」解出来，解出来是 `[长度][ASCII 密码]`。
3. 拿到这两样之后，Wi-Fi 这一段**就是普通的 WPA2/WPA3 入网**，跟 LUMIX 无关。
4. 所以你这套「ESP 中转」的方案在协议上是**完全正确**的——它精确替换了 Android 上 `WifiNetworkSpecifier` 那一步。Mac 之所以直连失败，见第六节。

**最短可行路径**：BLE 连上 → 读 `INITIAL_INFORM` 取前 4 字节当密钥 → 读 `WIFI_SSID`（明文）→ 读 `WIFI_PASSWORD`（用密钥解）→ Mac 按普通 WPA2 加入该 SSID。

---

## 一、两代 GATT profile（重点，容易踩坑）

松下换过一次 BLE 特征值。**Lab 3.1.0 与 esp32 项目用的是 A 代，Flow 1.7.0 用的是 B 代**。服务 UUID 与握手/凭据类特征值**完全不同**，但广播 UUID 与部分镜头类特征值**两代共用**：

| 用途 | A 代（Lab 3.1.0 / esp32 项目） | B 代（Flow 1.7.0） |
|---|---|---|
| 广播过滤 Service | `054ac620-3214-11e6-ac0d-0002a5d5c51b` | 同（未变）|
| GATT Service | `1fe71b85-8344-4e6a-bf1a-ac7acdb3f8af` | `c45be1ff-0fbb-4371-8504-388a677d3f9b` |
| `INITIAL_INFORM` (R) | `239c7203-922f-43e9-bdf1-6d1fedf6f43f` | `7fcfac79-3680-4f9a-9ba3-cd815097b09e` |
| `APP_UUID` (RW) | `bff12e7f-5944-4eb6-a90f-48d8786157ea` | `590c62be-4cf4-46bd-ab2e-9952806a7241` |
| `APP_INFO` (W) | `ed8b1352-5aa7-4155-b7c9-521292dd1932` | `7afc0b33-e1c0-4e6d-8d33-ee3708dc4d61` |
| `FRIENDLY_NAME` (RW) | `05a797b6-9c2f-4d18-99a7-fa61a3880bfe` | `b0e6a62d-cbf4-4598-be0d-5039acdd3279` |
| **`WIFI_SSID`** (R) | `657edba2-5bc8-42dd-974f-21871d7dbcd1` | `1a74c82e-590c-4816-b8e3-b7b5f3edd1b8` |
| **`WIFI_PASSWORD`** (R) | `42d509f7-f122-4816-92d1-5e402d9453cb` | `86531f96-e692-46d3-9df9-b14a9675b490` |
| `AP_STATE` (N) | `dcba3a74-80bc-4919-8ef4-0c9f99cc20dd` | `e9bfd033-f38e-4739-bd2c-3c6039ebae0f` |
| `ACTION_MODE` (W) | `7644371c-1ddc-4b16-832f-f07c322e311b` | `93df901e-9006-401e-8951-cd76698929ee` |
| `ACTION_MODE_RESULT` (N) | `6c875728-7636-425e-818a-f1d93a39e075` | `52a10a01-8a6a-4856-a46c-f826bb02afe1` |
| `CAMERA_DESTINATION` | `e08508ea-b4f8-4a22-8025-b1f22748e8e4` | `ee7288de-29f2-4829-8609-010862878124` |
| `CER_FINGER_PRINT` | `1be8a9e3-178b-46c4-b6b3-43d4a5311fc1` | `2c048b1a-6e22-47a2-8293-47ceb583c829` |
| `SET_WIFI_PROTECTED_ACCESS` | — | `84d38fa4-6911-4ebb-98f7-2231c8a5a43d` |
| `CURRENT_SSID` | `ad390b65-5607-4c01-9a9f-73e9006f9635` | — |
| `READ/SET_WIFI_FREQUENCY_BAND` | `419010c2-…` / `e1e91dde-…` | `3112bd96-7a93-4811-a9cc-fd91bbc48011` / `f0bb880b-3507-439c-bc6f-65027f342895` |

出处：A 代 = `lumixlab-3.1.0/sources/H5/a.java:8-55` + `H5/d.java:1560-1600`；B 代 = `lumixflow-1.7.0/sources/com/panasonic/jp/flow/wireless/model/blecentral/WLConstants.java:5-25`。

> **实机行为**：esp32 项目在 DC-S5II 上用 A 代跑通，说明 A 代在较新机身上仍然存在。**先连 A 代服务，失败再试 B 代**，是稳妥策略。
>
> 两代**共用的特征值**（B 代沿用 A 代 UUID，说明是后加的语义而非重排）：
> `LENS_NAME` = `e416bfbd-2716-4976-be32-1bc28c5b6192`、
> `LENS_FM_VERSION` = `799b5d87-e680-4ddf-bfd7-7b075830aff3`。
> 而 `LENS_SERIAL_NUMBER`（`d4684037-…`）、GPS 全组、时钟全组**只出现在 A 代**的 UUID 表里；B 代表里没有 GPS/时钟类特征值，但多出 `SET_WIFI_PROTECTED_ACCESS`（推测与 WPA 模式切换有关，未验证）。
> 广播 Service `054ac620…` 两代共用（Flow 侧常量见 `ConstantManager.java:50` 的 `COMMON_SERVICE_UUID`）。

---

## 二、BLE 连接流程（Flow 权威实现）

### 2.1 扫描
```java
// H5/j.java:475-484（Lab）
ScanSettings s = new ScanSettings.Builder()
        .setCallbackType(1).setScanMode(1).setMatchMode(2).build();
ScanFilter.Builder b = new ScanFilter.Builder();
b.setServiceUuid(ParcelUuid.fromString("054ac620-3214-11e6-ac0d-0002a5d5c51b"));
scanner.startScan(Collections.singletonList(b.build()), s, callback);
```
只按 **Service UUID `054ac620-…`** 过滤。相机**不在广播里带凭据**，所以别指望从 advertisement 里抠 SSID。

### 2.2 连接与会话建立
| 步骤 | 动作 | 备注 |
|---|---|---|
| 1 | `connectGatt(..., TRANSPORT_LE)` | Flow `LLCBleCentral.java:759` |
| 2 | 等 `onConnectionStateChange` | |
| 3 | `requestMtu(57)` | Lab `H5/d.java:1315`；这是 LUMIX 的固定 MTU 值 |
| 4 | `discoverServices()` | 只处理 `SERVICE_UUID` 匹配的那个服务 |
| 5 | 对**所有** `properties & 0x10`（NOTIFY）的特征值 `setCharacteristicNotification(true)` | `H5/d.java:1555-1556` |
| 6 | 进入握手链 | |

> esp32 项目在「连上 → discover」之间加了 **1000 ms 延迟**，实测必需（`lumix_ble.cpp:274`）。这是 NimBLE/相机侧的时序要求，Mac 上用 CoreBluetooth 同样建议保留。

### 2.3 握手时序（严格串行，前一步回调成功才进下一步）

`CameraViewModel.pairCameraSequence()`（`lumixflow-1.7.0/.../vm/CameraViewModel.java:972-990`）给的顺序是**权威顺序**：

```
ReadInitialInform → WriteAppUuid → WriteAppInfo → WriteFriendlyName
                  → ReadCameraFMVersion → ReadCameraSerialNumber → ReadCameraModelName
```

esp32 项目用的顺序是 `ReadInitialInform → WriteAppUuid → WriteAppInfo → WriteFriendlyName`（`lumix_ble.cpp:470-556`），一致。

**每一步之间 esp32 实测要 `delay(100)`**，否则相机会丢包。

---

## 三、打包与加密（两个纯函数，全部协议共用）

### 3.1 打包 `pack()`

Lab：`p281z5/C2538k2.java:351-365`　Flow：`CameraViewModel.java:759-787`（`buildByteDataForEncrypt(byte[])` 与 `buildDataForEncrypt(String)` 两个重载，逻辑相同）。两者**逐字节相同**。

```java
int pad  = (len % 4 == 0) ? 0 : 4 - (len % 4);
int len2 = len + pad + 1;
int pad2 = (len2 % 4 == 0) ? 0 : 4 - (len2 % 4);
byte[] out = new byte[len2 + pad2];
Arrays.fill(out, (byte) -1);      // 先全部 0xFF
out[0] = (byte) len;              // 首字节 = 原始长度
System.arraycopy(data, 0, out, 1, len);
Arrays.fill(out, len + 1, len + 1 + pad, (byte) 0);   // 中间补 0x00
```

输出布局：
```
[ len ][ payload ][ 0x00 × pad ][ 0xFF × pad2 ]
```
- **16 字节 UUID** → `10 || 16B || FF FF FF` = **20 字节**（pad=0, pad2=3）
- **8 字符名字** → `08 || 8B || FF FF FF` = **12 字节**

### 3.2 加密 `permuteXor()`（写入方向）

Lab：`C2538k2.java:366-390`（方法 `e`）　Flow：`CameraViewModel.java:789-806`（`encrypt`）。相同。

```java
for (int i = 0; i < len / 4; i++) {
    int b = i * 4;
    out[b+0] = (byte)(in[b+3] ^ key[0]);
    out[b+1] = (byte)(in[b+2] ^ key[1]);
    out[b+2] = (byte)(in[b+1] ^ key[2]);
    out[b+3] = (byte)(in[b+0] ^ key[3]);
}
```
即：**组内字节倒序，再逐位异或 key[0..3]**。长度不是 4 的倍数时，尾部余数原样（本项目里打包后恒为 4 的倍数，不需要处理）。

### 3.3 解密 `decryptWifiPassword()`（读取方向）

`CameraBlue.java:117-131`。注意 key 下标**也是倒序的**，这正是 3.2 的严格逆运算：

```java
for (int i = 0; i < len / 4; i++) {
    int b = i * 4;
    out[b+0] = (byte)(in[b+3] ^ key[3]);   // ← key[3]
    out[b+1] = (byte)(in[b+2] ^ key[2]);
    out[b+2] = (byte)(in[b+1] ^ key[1]);
    out[b+3] = (byte)(in[b+0] ^ key[0]);   // ← key[0]
}
```

> ⚠️ **最容易写错的地方**：加密用 `key[0]` 对第 0 位，解密却要用 `key[3]` 对第 0 位。两者不对称，别想当然复用同一个函数。

### 3.4 密钥来源
`ReadInitialInform` 的**整个响应**通过 `setKey(bArr)` 存下（`CameraViewModel.java:541`），但只有 **`bArr[0..3]`** 被用于加解密。所以「读 INITIAL_INFORM 取前 4 字节」是对的。

### 3.5 App UUID（身份标识，必须持久化）
`CameraViewModel.java:636-679`：

```java
String hex = SharedPreferencesUtils.getStringParam("DATA_STORE_UUID", "");
byte[] raw = TypeConversion.hexString2Bytes(hex);      // 16 字节
byte[] pkt = buildByteDataForEncrypt(raw);             // → 20 字节
llcBleCentral.writeAppUuid(encrypt(key, pkt), ...);
// 首次为空 → 用 AppUtilManager.getUUid() 生成并写回 SharedPreferences
```

- 是 **32 位十六进制字符串 → 16 字节**（无连字符的 UUID）。
- **必须持久化**：相机会记住登记过的 UUID，换一个就断开（esp32 实测 `reason=531`，见 `lumix_ble.cpp:417` 与 `:604` 的注释）。

---

## 四、Wi-Fi 凭据读取（本问题的核心）

### 4.1 读取顺序
`CameraViewModel.readWifiInfoSequence()`（`CameraViewModel.java:993-1004`）：

```
ReadWifiSsid → ReadWifiPassword → ReadCameraDestination → ReadCerFingerPrint
```

### 4.2 SSID：明文
`LLCBleCentral.readWifiSsid()` = 对 `WIFI_SSID` 特征值做一次普通 GATT Read（`LLCBleCentral.java:912-918`）。

处理（`CameraBlue.java:279-281`）：
```java
this.wifiSsid = new String(bArr, StandardCharsets.UTF_8).trim();
```
→ **不加密**，UTF-8，**要 trim**（相机可能补空白/`\0`）。

### 4.3 密码：加密 + 带长度前缀
`CameraBlue.java:268-277`：
```java
byte[] d = decryptWifiPassword(getKey(), bArr);   // 3.3 的逆运算
int n = d[0];                                     // 首字节 = 密码长度
byte[] p = new byte[n];
System.arraycopy(d, 1, p, 0, n);
this.wifiPW = TypeConversion.asciiBytes2String(p); // ASCII，不是 UTF-8
```

解密后的布局：
```
[ len ][ ASCII password × len ][ 0x00/0xFF 填充 ]
```
- 密码是 **ASCII**（`asciiBytes2String`），不是 UTF-8。
- 长度字节在 `[0]`，真实密码是 `[1 .. 1+len)`。

### 4.4 落库与复用
读到的 `(SSID, 密码)` 写进 Room 的 `CameraInfoEntity.camWifiSsid / camWifiPwd`（`CameraViewModel.java:975-980`），下次直连直接用 DB，不必再走 BLE。

---

## 五、Wi-Fi 入网（Android 侧实现，Mac 的替代目标）

### 5.1 Flow（干净版）
`com/panasonic/jp/flow/wireless/model/blecentral/CameraWifiManager.java:104-160`：

```java
NetworkRequest req = new NetworkRequest.Builder()
        .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)   // 1
        .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)  // 12 ← 关键
        .setNetworkSpecifier(
            saeSupported
              ? new WifiNetworkSpecifier.Builder().setSsid(ssid).setWpa3Passphrase(pwd).build()
              : new WifiNetworkSpecifier.Builder().setSsid(ssid).setWpa2Passphrase(pwd).build())
        .build();
connectivityManager.requestNetwork(req, callback);
```

### 5.2 Lab（同逻辑，混淆版）
`lumixlab-3.1.0/sources/I5/c.java:87-94` 是同一套：
```java
NetworkRequest networkRequestBuild = new NetworkRequest.Builder()
        .addTransportType(1).removeCapability(12)
        .setNetworkSpecifier(wifiNetworkSpecifierBuild).build();
f7221a.requestNetwork(networkRequestBuild, f7222b);
```

### 5.3 三个必须照抄的细节

| 细节 | 值 | 为什么 |
|---|---|---|
| `addTransportType` | `TRANSPORT_WIFI` = `1` | |
| **`removeCapability`** | **`NET_CAPABILITY_INTERNET` = `12`** | 相机热点**没有外网**。不摘掉这个能力位，系统会认为该网络「不可用」而反复断开。**这是 Android 上能连、Mac 上连不上的头号原因**（见六）|
| 安全类型 | `isWpa3SaeSupported()` ? WPA3-SAE : WPA2-PSK | 相机同时支持，按客户端能力协商 |

另外还会先 `addNetworkSuggestions(...)` 登记（`CameraWifiManager.java:148-152`），作用是**下次自动重连**，非必需。

### 5.4 连上之后
网关地址从 DHCP 取，**不是硬编码**：
```java
// I5/c.java:119-128  d()
byte[] b = BigInteger.valueOf(wifiManager.getDhcpInfo().gateway).toByteArray();
return InetAddress.getByAddress(new byte[]{b[3], b[2], b[1], b[0]}).getHostAddress();
```
然后以 **HTTPS** 访问该 IP（`CameraWifiConnectFragment.java:329`：`"https://" + strD + "/"`）。证书校验走 `CER_FINGER_PRINT` / `HTTPS_CA_CONTENTS` 特征值取回的 CA。

---

## 六、为什么 Mac 直连不行，ESP 中转却行

你的现象（Mac 蓝牙 + Wi-Fi 都连不上，ESP 中转成功）与下表高度吻合，不是操作问题。

> 证据等级：第 **1、2** 条有平台 API 与反编译代码直接依据（A 级）；第 **3–6** 条是基于射频/系统行为的**推断**（B/C 级），**未逐条实测**，请当作排查方向而非定论。

| # | 原因 | 说明 |
|---|---|---|
| 1 | **macOS 没有 `WifiNetworkSpecifier` 的等价物** | Android 可以「只为本进程请求一个 WiFi 网络、在不改变系统默认路由的前提下使用它」。macOS 只能整机切换网络，无法按进程绑定，也无法同时保持「BLE 在 A 网、业务流量走相机热点」|
| 2 | **相机热点无外网** | macOS 的 `NSURLSession` / 系统网络栈会持续探测连通性，判定该 SSID 无 Internet 后**自动回切到原网络**，业务连接立刻断。Android 靠 `removeCapability(12)` 明确豁免，macOS 没有这个开关 |
| 3 | **BLE 与 Wi-Fi 抢同一颗 2.4G 射频**（推断）| Mac 的 Wi-Fi/BT 若是同一 combo 芯片，关联相机热点会触发共存调度，BLE 链路可能被挤掉 → 握手中断 → 已登记的 `APP_UUID` 会话失效（表现为相机侧主动断开）|
| 4 | **GATT 缓存无法刷新** | Android 有 `BluetoothGatt.refresh()`（Flow `LLCBleCentral` 里也用反射调用，见 `j.java` 的 `g()`），macOS 无对应 API。改过服务/句柄后旧缓存会让读写全部失败，只能重启蓝牙栈 |
| 5 | **WPA3/WPA2 协商**（推断）| 相机按客户端 SAE 能力在 WPA3/WPA2 间选择；若两端判断不一致，四次握手失败，现象就是「密码对但连不上」|
| 6 | **MAC 地址随机化**（推断）| macOS 对每个 SSID 用随机 MAC；若相机侧有 MAC 绑定/会话校验，会被拒绝 |

**ESP 中转为什么能绕过**：它把职责拆开了——
- ESP32 **独占 BLE**，射频调度、GATT 缓存、`APP_UUID` 持久化全部由固件掌握，没有 OS 层干扰；
- 凭据由 ESP32 读出后**经 HTTP 控制页交给你**，Mac 侧只做一件最普通的事：用已知 WPA2 密码加入一个 SSID；
- 入网阶段**完全不需要 BLE**，也就没有第 3、4 条问题；
- 第 1、2 条通过「人肉看一眼网页、手动切网络」自然规避；第 6 条可以通过固定 MAC / 关随机化规避。

> 这也解释了为什么 esp32 项目只做 BLE 不做 Wi-Fi：**BLE 是它唯一需要的能力，Wi-Fi 交给宿主**。这个分工是对的。

---

## 七、可复现流程（Mac 版，替代 ESP 中转）

`scratch/lumix_ble_wifi.py` 已实现第 1–4 步：

```bash
pip install bleak
python3 scratch/lumix_ble_wifi.py --profile a      # 先试 A 代
python3 scratch/lumix_ble_wifi.py --profile b      # 不通再试 B 代
python3 scratch/lumix_ble_wifi.py --app-uuid 0f1e...   # 固定身份，避免 531 断开
```

输出即 `SSID / 密码`，随后：

```bash
networksetup -setairportnetwork en0 "<SSID>" "<密码>"
ipconfig getifaddr en0      # 确认拿到相机分配的地址
netstat -rn | head -5       # 确认默认路由已经走相机热点
```
切到相机热点后本机只有这一条默认路由，**不需要手工加路由**。业务地址就是上面 `ipconfig` 那个网段的网关（相机侧），用 HTTPS 访问。

**操作要点（按重要性排序）**：
1. **先做 BLE 握手，再去连 Wi-Fi**。顺序反了相机会拒绝读取凭据。
2. 把 `--app-uuid` 存下来复用。每次换 UUID 都要重新在相机菜单里做一次配对登记。
3. 读 `WIFI_PASSWORD` 前**必须**先读到 `INITIAL_INFORM`，密钥只在那里面。
4. SSID 记得 `trim()`，密码按 **ASCII** 解，别用 UTF-8。
5. 若 Mac 连上后秒断，先关「Wi-Fi 随机 MAC 地址」再试。

---

## 八、与 esp32 项目的差异

| 项 | esp32 项目 | 本文补充 |
|---|---|---|
| 用途 | 只做 GPS/时钟同步 | 补上 Wi-Fi 凭据读取与入网 |
| profile | 仅 A 代 | 补 B 代 UUID（Flow 1.7.0）|
| `pack()` | ✅ 一致 | 用 Flow 源码二次确认 |
| `permuteXor` | ✅ 仅写入方向 | 补**解密方向**，key 下标倒序 |
| Wi-Fi | ❌ 未涉及 | `WIFI_SSID` 明文 / `WIFI_PASSWORD` 加密 |
| 参考源码 | Lab 3.1.0 | **Flow 1.7.0 更可靠**（见下）|

> ⚠️ **关于 Lab 3.1.0 反编译的可靠性**：它的 jadx 输出里存在大量**空方法体**——`synchronized (G0.class) { }` 这种块实际是 jadx 反混淆失败后丢掉的原始逻辑（见 `H5/d.java` 全文、`C2538k2.java:390-420` 等）。因此在 Lab 里「搜不到某次读写调用」**不能证明它不存在**。
> 本文所有关键结论都以 **Flow 1.7.0** 为准（该版本未混淆，`CameraBlue` / `LLCBleCentral` / `CameraWifiManager` 类名语义完整），Lab 仅用于确认 A 代 UUID 表。

---

## 九、真机实测记录（2026-11-28，DC-S5M2 固件 3.74）

用 `bridge/`（ESP32-S3 中转）在真机上验证，**以下为实测、非推断**：

| 项目 | 结果 |
|---|---|
| 广播过滤 `054ac620-…` | ✅ 相机以 `S5M2-F8431A` 广播，**服务 UUID 完全匹配** |
| 使用哪代 profile | ✅ **A 代**（`1fe71b85-…`）在 S5M2 上存在且可用 |
| 四步握手 | ✅ 全部成功（读密钥 → 写 UUID/INFO/FRIENDLY_NAME） |
| `CAMERA_MODEL_NAME` | ✅ `DC-S5M2` |
| `CAMERA_FM_VERSION` | ✅ `3.74` |
| `CAMERA_SERIAL_NUMBER` | ✅ `00000WJ5CC001247` |
| **`WIFI_SSID`** | ✅ `S5M2-F8431A`（明文，与 BLE 广播名一致）|
| **`WIFI_PASSWORD`** | ✅ `23e87d2f64d2f`（**13 位 ASCII**，解密算法正确）|
| `ACTION_MODE` 写 `0x01` | ✅ 被接受；随后 `AP_STATE` 通知返回 **1**（"热点已就绪"）|

### 9.1 新增确认：相机的 Wi-Fi 默认在 5 GHz

写出 `ACTION_MODE=1`、`AP_STATE` 回报 1 之后，**ESP32 的 2.4 GHz 扫描里依然找不到 `S5M2-F8431A`**：

```
附近 2.4G 热点 12 个，无 S5M2-F8431A
READ_WIFI_FREQUENCY_BAND → 2
```

⇒ `band = 2` 对应 **5 GHz**（或至少不是 2.4 GHz）。ESP32 只有 2.4 GHz 射频，因此**必须先把相机切到 2.4 GHz 才能入网**。

### 9.2 `SET_WIFI_FREQUENCY_BAND` 写入未生效

```
wifi.band 读         → bandBefore = 2
写 1（SET_WIFI_FREQUENCY_BAND, 1 字节, with response）
                       → 写入被接受
wifi.band 读（500ms）→ bandAfter  = 2   ← 没变
```

**结论：单纯写 1 字节不足以切换频段。** 可能原因（未验证）：
- 只接受文档规定的枚举值（可能是 0/1 而非 1/2）
- 需要先关热点、或写后重启相机/重启 AP
- 或者必须通过 B 代的 `SET_WIFI_PROTECTED_ACCESS` 一起改

> ✅ **已解决**：不要靠写特征值，直接在相机菜单里改频段即可。改完 `band` 读回 `1`。

### 9.3 相机的 BLE 会话会过期

连续操作约 20 分钟后，相机主动断开 BLE，此后 `wifi.creds` 读回空值。**BLE 配对/连接是有时间窗的**，长时间调试需要重新在相机菜单里进一次蓝牙模式。

> 这也解释了为什么相机广播的 BLE 地址每次都不同（`61:06:11:…` → `69:5d:29:…`）：用的是随机可解析私有地址，**每次都要重新扫描，不能缓存地址**。


### 9.5 ✅ 全链路打通（相机切到 2.4 GHz 后）

在相机菜单把 Wi-Fi 频段改到 2.4 GHz 后，**整条链路一次成功**：

```
READ_WIFI_FREQUENCY_BAND  → 1          （1 = 2.4 GHz，2 = 5 GHz，已确认）
WIFI_SSID                 → S5M2-F8431A
WIFI_PASSWORD             → 23e87d2f64d2f（13 位）
ACTION_MODE=1 → AP_STATE  → 1
2.4G 扫描                 → S5M2-F8431A  ch=11  rssi=-63  WPA2/WPA3
wifi.join                 → IP 192.168.54.10  网关 192.168.54.1  rssi -69
```

**相机热点网段确认是 `192.168.54.0/24`，网关（相机自己）`192.168.54.1`。**

### 9.6 相机本地服务的端口探测

入网后从 ESP32 直连相机：

| 目标 | 结果 |
|---|---|
| `192.168.54.1:80` | ✅ 开放 |
| `192.168.54.1:443` | ✅ 开放 |
| `192.168.54.1:15740`（PTP/IP）| ❌ 关闭 —— 该端口在 App 完成鉴权前不会监听 |
| `GET /` | 403（有响应体，是真实 HTML）|
| `GET /cam.cgi` | 404（老款 LUMIX 的 HTTP API 路径，S5M2 不用）|

⇒ **80/443 都活着，但控制接口的具体路径仍需继续挖**（Lab 里走的是 `LlcService`，
其 URL 在混淆代码中没有以字面量形式出现，下一步需要跟进 `AuthRequestBean` 的调用点）。


### 9.7 ✅ 应用层鉴权与控制接口（相机转圈的真正原因）

**Wi-Fi 关联成功 ≠ 相机认为你接上了。** 相机屏幕会一直转圈，直到 App 完成一次
`POST /auth`。这一步在 Flow 的 `CameraWifiConnectFragment.startBusinessWhenWifiReady()`
→ `NetworkManager.getToken()` → `ApiService.getToken()` 里。

**接口**：`POST https://192.168.54.1/auth`，`Content-Type: application/json`

```json
{"AppInfo":"LUMIX Flow APP 1.0.0","Uuid":"<32位hex App UUID>","FriendlyName":"<机型>"}
```

**响应**（实测）：

```json
{"Header":{"ResponseCode":200,"Messages":"ok"},"Data":{"AuthToken":"c6eb7c6f"}}
```

**⚠️ 最容易踩的坑：`Authorization` 头必须带单引号。**

```
Authorization: 'Bearer c6eb7c6f'   →  200 ok          ✅
Authorization: Bearer c6eb7c6f     →  401 err_critical ❌
```

Flow 里写的是 `a90.i("'Bearer ", token, "'")`，而 `a90.i(a,b,c)` 就是 `a+b+c`
（`defpackage/a90.java:75-77`），所以单引号**是真的数据的一部分**，不是反编译噪声。

### 9.8 相机控制 API 全表（Flow `ApiService`）

Base URL：`https://192.168.54.1/`（`ApiUrlManager.BASE_URL`）

| 端点 | 用途 |
|---|---|
| `auth` | 取 token（唯一不需要鉴权的）|
| `remote/get-state` | 相机状态（`cammode`、`syncromode` 等）|
| `remote/get-setting` / `remote/set-setting` | 读写设置 |
| `remote/camctrl` / `remote/camcmd` | 相机控制 / 命令 |
| `remote/start-stream` / `remote/stop-stream` / `remote/get-lvport` | 实时取景 |
| `flow/record/info` | 录制信息 |
| `flow/playback/{ready,start,ctrl,position}` | 回放控制 |
| `flow/sdCard/status` | SD 卡状态 |
| `flow/liveView/control` | 实时取景控制 |
| `flow/lens/information` | 镜头信息 |
| `flow/device/number` | 设备编号 |
| `flow/xml/{start,send,control}` | XML 命令通道 |
| `lut/info` | LUT 信息 |
| `flow/assist/setSwitch` | 辅助功能开关 |
| `frame/{start-edit,ctrl-edit}` | 机内编辑 |
| `app_version.json` | 版本（GET）|

实测 `remote/get-state` 返回：

```json
{"Header":{"ResponseCode":200,"Messages":"ok"},
 "Data":{"cammode":"play","syncromode":"off", ...}}
```

> ⚠️ 路径必须带前导 `/`，否则 lighttpd 返回 **400 Bad Request**（这个坑我踩过一次）。


### 9.8b ✅ 应用层鉴权的前置条件：相机必须在配对模式

实测于 2026-11-28 17:10 恢复：相机进入**蓝牙配对模式**（屏幕显示"等待连接"）后，
同一个固件、同一个流程，`/auth` 直接返回 200 并拿到 token：

```
BLE 四步握手  ✅   Wi-Fi 入网 192.168.54.10  ✅   POST /auth → 200 token=12b0328f
remote/get-state     → 200  cammode=play / sdcardstatus=write_enable
flow/sdCard/status   → 200  sdCardList 双卡槽
```

**关键教训**：`BLE 握手成功 + 读 Wi-Fi 凭据成功` **不等价于**应用层受信任。
前者只要 UUID 在相机估册里就能做，后者要求这一轮配对是在**配对模式**下完成的。
中间一度误判为"登记槽位耗尽"，实际是相机退出了配对模式。

### 9.9 ⚠️ 531 的真实含义：App UUID 登记会失效

擦除 flash 后 NVS 里的 App UUID 会重新随机生成。换了 UUID 之后出现：

| App UUID | 握手 | 读 Wi-Fi 凭据 | 断开码 |
|---|---|---|---|
| `15abca5a…`（旧，曾成功过）| ✅ | ❌ | **531**（连试 3 次都断）|
| `7c1f4a93…`（全新）| ✅ | ✅ | 无 |

⇒ **`531` = "这个 UUID 我这儿没登记"**。
**登记是会失效的**（擦 flash、换设备、或相机侧状态变化都可能导致），
一旦失效，即使握手成功，相机也会在读完凭据前主动断开。

**解决办法**：用 `{"cmd":"set.uuid","hex":"<32位随机hex>"}` 换一个新 UUID，
相机会把它当成新设备重新登记。不需要在相机菜单里重新配对。

> 这也意味着 `docs/41` 第三节说的「必须持久化 UUID」是对的，但要补一句：
> **持久化之后仍要处理"登记失效"**，否则会卡在一个永远 531 的死循环里。

### 9.10 POST 接口实测结果（token 有效时）

| 端点 | 结果 |
|---|---|
| `remote/get-state` | ✅ 200，返回 `cammode`/`syncromode`/`sdcardstatus` |
| `flow/sdCard/status` | ✅ 200，返回 `sdCardList` |
| `remote/get-setting` | ⚠️ 400 `err_param`（需要具体参数，不能传 `{}`）|
| `flow/lens/information` | ⚠️ 400 `err_param` |
| `flow/record/info` | ⚠️ 400 `err_critical`（同为 err_critical，但与鉴权失败不同——同一次会话里其它端点都 200）|

### 9.11 烧录与恢复（ESP32-S3 + CH340 实测）

- `upload_speed = 460800` 能跑，但**偶发中途断流**（`No more data to read`）。
- 断流会**把 app 分区写坏**，板子进入启动循环：`OTA app partition slot 0 is not bootable`。
- 恢复：`pio run -t erase` 擦除成功后再 `pio run -t upload`，一次通过。
- 稳妥配置是 `upload_speed = 115200`（约 90 秒，换来不返工）。

### 9.4 对 `bridge/` 的影响（待办）

1. ~~加入相机断链检测~~ → **已完成**：`NimBLE::onDisconnect` 里清句柄，并在 `status` 里暴露 `discReason`（正是靠它查出 531）。
2. `wifi.start` 之后应自动重试 `wifi.scan` 若干次，确认 AP 出现再 `join`。
3. 频段切换需要实验出正确值/时序，否则 ESP32 永远连不上 5 GHz 热点。

---

## 十、未确认项

1. **A / B 两代服务是否同时存在**于同一台相机上，还是按固件版本二选一。需在 S5M2 上做 service 枚举实测。
2. ~~`AP_STATE` 语义~~ → **已实测确认**：写 `ACTION_MODE=1` 后 `AP_STATE` 返回 `1` 表示热点已就绪（见第九节）。
3. ~~`SET_WIFI_FREQUENCY_BAND` 取值~~ → 部分解决：`band` 读值语义已确认（**1=2.4G, 2=5G**），但写入仍不生效，需在相机菜单改。
4. `SET_WIFI_PROTECTED_ACCESS`（B 代 `84d38fa4-…`）的作用——推测与 WPA 模式切换有关，未验证。
5. ~~热点网段~~ → **已确认 `192.168.54.0/24`，网关 `192.168.54.1`**。
6. `INITIAL_INFORM` **第 5 字节之后**的内容用途未知（前 4 字节已确认是加解密密钥）。
