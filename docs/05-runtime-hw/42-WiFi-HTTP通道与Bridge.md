# 41 · 相机 Wi-Fi HTTP 控制通道（ESP32 桥接）

> 建立日期：2026-11-28　|　证据等级：**A**（真机连通 + 反编译 API 全表）
> 相关：`bridge/`（ESP32 固件）、`scratch/lumix_ble_wifi.py`

---

## 一、链路

```
Mac ──USB 串口(一行一 JSON)── ESP32-S3 ──BLE── 相机（问 SSID/密码）
                                      └──Wi-Fi── 相机热点 192.168.54.0/24
```

- 相机热点网关：**`192.168.54.1`**，ESP 入网后拿 `192.168.54.10`
- **BLE 下发 Wi-Fi 凭据**：SSID 明文；密码用 `INITIAL_INFORM` 前 4 字节逆置换异或解密
- 两代 GATT profile：`--profile a`（Lab 3.1.0）/ `b`（Flow 1.7.0）
- 频段语义：**`1` = 2.4 GHz，`2` = 5 GHz**；`SET_WIFI_FREQUENCY_BAND` 写入**不生效**，只能相机菜单改
  （ESP32 只有 2.4 GHz 射频，相机默认 5 GHz 时连不上）

## 二、鉴权（必须）

```http
POST https://192.168.54.1/auth
Content-Type: application/json

{"AppInfo":"LUMIX Flow APP 1.0.0","Uuid":"<32位hex>","FriendlyName":"<机型>"}
```
```json
{"Header":{"ResponseCode":200,"Messages":"ok"},"Data":{"AuthToken":"bc8a84cc"}}
```

后续请求头必须是（**单引号是数据的一部分**，源码 `a90.i()` 只是字符串拼接）：

```
Authorization: 'Bearer <token>'     → 200
Authorization: Bearer <token>       → 401 err_critical
```

## 三、API 全表（`ApiService.java`）

| 端点 | 用途 |
|---|---|
| `auth` | 取 token |
| `remote/get-state` | 相机状态（`cammode`/`syncromode`/`sdcardstatus`…）|
| `remote/get-setting` / `remote/set-setting` | 拍摄参数，请求体 `{"Type":"<名>"}` |
| `remote/camcmd` | `{"command":"lcd_on"}`（仅 `lcd_on`/`touchafaerelease`）|
| `remote/camctrl` | 录制控制 |
| `remote/get-lvport` / `start-stream` / `stop-stream` | 实时取景（DTLS）|
| `flow/record/info` | 影片信息（等价 PTP `0x9408`）|
| `flow/device/number` | 机身序列号 |
| `flow/sdCard/status` | SD 卡状态 |
| `flow/lens/information` | 镜头信息 |
| `flow/xml/{start,send,control}` | **FCP XML 剪辑工程**上传（非设置文件）|
| `flow/playback/{ready,start,ctrl,position}` | 回放控制 |
| `flow/liveView/control`、`flow/status/setValue`、`flow/assist/setSwitch` | 取景辅助 |
| `frame/{start-edit,ctrl-edit}` | 帧编辑 |

**`remote/set-setting` 的 Type 词表**（全部）：
`exposure` `focal` `frame_mask` `frame1/2/3_aspect_ratio` `frame1/2/3_color`
`head_phone_volume` `iso` `lut_arrilog` `lut_vlog` `pinch` `sensitivity_db`
`shtrspeed` `shtrspeed_angle` `touch` `whitebalance`

⇒ **只有拍摄参数，没有视频格式/录制档位。**

## 四、实测结论

| 探测 | 结果 |
|---|---|
| `GET /` | 403（lighttpd 在跑）|
| `GET /index.html`、`/cam.fcgi` | 404 / 403 |
| 路径穿越 `/../etc/passwd`、`/%2e%2e/...`、`/..%2f...` | ❌ 均 404，无漏洞 |
| `TCP 15740`（PTP/IP）| 关闭 |

**结论：HTTP API 是「遥控 + 剪辑」接口，不提供文件或内存访问，也不含视频档位控制。**


## 四点五、`remote/get-setting` 的 Type 词表实测（2026-11-28）

用有效 token 对 ~60 个候选名做了爆破（`{"Type":"<名>"}`，看是否返回 200 而非 `400 err_param`）。

**相机接受的类型**（比 Flow App 实际使用的更多）：

| Type | 说明 | App 是否使用 |
|---|---|---|
| `exposure` `iso` `shtrspeed` `shtrspeed_angle` `whitebalance` `focal` | 拍摄参数 | ✅ |
| `head_phone_volume` `sensitivity_db` `touch` `pinch` | 交互/音频 | ✅ |
| `frame_mask` `frame1/2/3_aspect_ratio` `frame1/2/3_color` | 构图框（Lab 用）| ✅ |
| `lut_arrilog` `lut_vlog` | LUT | ✅ |
| **`quality`** | **静态图像画质**（返回 `0x0000/0x0001/0x0004/0x0005/0x0003` 五项）| ❌ **App 未使用** |

**被拒绝的**（`400 err_param`）：`movie` `video` `record_mode` `rec_format` `movie_format`
`video_format` `resolution` `frame_rate` `fps` `bitrate` `aspect` `hdr` `hlg` `log` `lut`
`crop` `stabilization` `af_mode` `metering` `flash` `shutter` `aperture` `wb` `audio` `card` `sd` …

⇒ **不存在任何视频格式/档位相关的 Type。** 这条通道无法改变录像规格。

> 两点工程细节：
> 1. 固件 `cmdPost` 的响应上限是 **4096 字节**，长响应会被截断，解析时要用正则取 `ResponseCode` 而不是整段 JSON 反序列化。
> 2. 响应 JSON 在串口协议里是**转义过的字符串**，模式要写成 `ResponseCode\\?":` 才能匹配。


## 四点六、Web 面漏洞评估（2026-11-28，全部负结果）

用有效 token 实测了 20+ 条路径，结论：**相机的 lighttpd 只暴露 API 路由，没有任何文件服务。**

### 静态文件 / CGI

| 路径 | 结果 |
|---|---|
| `/` | 403 |
| `/cam.fcgi`（GET / POST / 带 query）| **403**（存在但被配置禁止）|
| `/cam.cgi`、`/cgi-bin/cam.fcgi`、`/www/cam.fcgi` | 404 |
| `/index.html`、`/index.htm`、`/app_version.json`、`/version.json`、`/favicon.ico`、`/logo.png` | 404 |
| `/server-status`、`/.git/config` | 404 |

⇒ **没有任何静态文件可读**，`/cam.fcgi`（老机型 API）被配置层封死。

### 路径穿越（15 种变体全部失败）

| 变体 | 结果 |
|---|---|
| `/../etc/passwd`、`/..%2fetc/passwd` | 404 |
| `/%252e%252e/etc/passwd`（双重编码）| 404 |
| `/%c0%ae%c0%ae/etc/passwd`（overlong UTF-8）| 400 |
| `/..%5cetc/passwd`（反斜杠）| 404 |
| `/....//etc/passwd`、`//etc/passwd`、`/etc/passwd` | 404 |
| `/cam.fcgi/../etc/passwd`、`/cam.fcgi%00.txt`、`/cam.fcgi;` | 404 / 400 / 404 |
| `/CAM.FCGI`（大小写）| 404 |

### 结论

**Web 面没有可利用漏洞。** 唯一的功能面是那 20 个 POST API 端点，
参数结构固定（JSON + 固定 Type 词表），无字符串拼接、无文件路径参数、无命令执行点。

`lighttpd` 的版本无法从 GPL 发布获取（BSD 许可，不在松下 OSPO 范围内），
但其配置明显是最小化定制（只有 API 路由），因此也谈不到利用已知 CVE。

## 五、对既有目标的意义

| 目标 | HTTP API 能帮上吗 |
|---|---|
| MP4(Lite) 4K60 | ❌ 无视频格式控制 |
| 换快门声 | ❌ |
| 文件读取（/usr/pvc）| ❌ 无文件接口 |
| 命令执行 | ❌ 无注入点（静态服务被禁，API 全是固定 JSON）|

⇒ 这条通道**不能替代**「读内存找质量表」那条主线，但它是一条稳定的**状态/参数读取通道**，
可用于后续验证相机行为。

## 六、复现

```bash
pip install pyserial
python3 bridge/tools/bridge_cli.py --list
python3 bridge/tools/bridge_cli.py auto          # BLE 握手 + 入网
python3 bridge/tools/bridge_cli.py status
python3 bridge/tools/bridge_cli.py '{"cmd":"cam.auth"}'
python3 bridge/tools/bridge_cli.py '{"cmd":"cam.post","path":"remote/get-state","body":"{}"}'
```

固件编译烧录：

```bash
.venv-bridge/bin/pio run -d bridge
.venv-bridge/bin/pio run -d bridge -t upload --upload-port /dev/cu.usbserial-11120
```
