# rfs1 / rfs2 全量盘点：配置注入点、执行入口、持久化路径

> 建立日期：2026-11-29　|　分析者：fs-analyst（离线静态分析，**未接触相机**）
> 输入：`artifacts/ram/rfs1.image`（3,541,669 B，984 条目）、`artifacts/ram/rfs2.image`（19,063,281 B，544 条目）
> 证据文件：`artifacts/rfs1_tree.lst`、`artifacts/rfs2_tree.lst`（本轮新生成的**带 mode/uid/gid/链接目标**的清单）
> （故意用 `.lst` 而不是 `.txt`：仓库 `.gitignore` 第 9 行是 `*.TXT`，在 macOS 大小写不敏感的匹配下会把 `.txt` 一起吃掉）
> 工具：`tools/rfs_audit.py`（本轮新增；见 §1）
>
> **证据等级约定**
> - **【V】已验证**：文件字节直读（`cat` / 清单 / 反汇编），可原样复现；
> - **【V-c】**：配置层已验证（配置文件原文）+ 由框架语义直接推出，但未在真机观察；
> - **【P】推测**：有静态线索（字符串/调用点/调用约定），但可达性或数据流未证实。
>
> 所有「已验证」结论都可以用本文件的命令在你的机器上重跑出来。所有「推测」都给了**判定方法**。

---

## 0. 一页结论

| # | 发现 | 类别 | 等级 |
|---|---|---|---|
| **F1** | lighttpd 以 **root** 运行（四份配置都没有 `server.username`/`server.groupname`），docroot=`/etc/www/`，`cgi.assign = {".cgi"=>"", "aw_cam"=>"", "aw_ptz"=>""}`（空解释器 = 直接 exec 该文件） | 执行入口 | 【V-c】 |
| **F2** | 但 `/etc/www` 在**只读 squashfs** 上（`drwxr-xr-x root:root`），固件里没有「可写目录被当 CGI 根」——**不存在上传即执行**链路 | 负结果 | 【V】 |
| **F3** | `cam.fcgi`（root）**打开并 mmap `/dev/exmem`**（`open("/dev/exmem", O_RDONLY)` @0x401b88），并把一个 `%s` 路径拼进 `X-LIGHTTPD-send-file: %s` 交给 lighttpd（该路径推测来自 psm 回复，未证实） | 原语/文件读 | 【V】（可达性【P】） |
| **F4** | `/etc/init.d/usbgadget start <cfg>` 会 **`. $2` 源任意文件**；调用方 `usbd` 传的是 `/tmp/usbgadget.conf`（**/tmp 是 1777 的 tmpfs**） | root 执行入口 | 【V】（路径可控性【P】） |
| **F5** | **没有任何持久化路径**：全部可写点都是 tmpfs（finit 挂载表 + `S02-mount`），两个镜像本身只读，脚本里**零** mtd 写操作 | 负结果 | 【V】 |
| **F6** | `/usr/pvc/etc` 在 rfs1 里**是空目录**，rfs2 里**根本没有** `/usr/pvc/etc`——任务书的「rfs2 的 /usr/pvc/etc」前提不成立 | 纠正 | 【V】 |
| **F7** | 536 条符号链接：269 条指向 `/mnt/rfs2`，257 条同目录相对链接；**没有**一条可执行路径指向可写目录 ⇒ 无可劫持执行链 | 负结果 | 【V】 |
| **F8** | busybox **174 个 applet**：无 `telnetd/ftpd/tftpd/httpd/inetd/crond/ntpd/mdev`；有 `nc/telnet/tftp/wget`（客户端）、`udhcpd`、`syslogd`、`getty/login/sulogin` | 服务面 | 【V】 |
| **F9** | 无 cron / at / ssh / sudoers / inetd / xinetd / udev / mdev（**文件不存在**），唯一启动钩子是 `rc.local` 的 `S??*` 循环（只有 3 个） | 负结果 | 【V】 |
| **F10** | 无 web UI：整机只有 `index.html`（45 B `It works!`）与 `cam.fcgi`，没有 HTML/JS/CSS 前端 | 负结果 | 【V】 |
| **F11** | 设备层原语：`/dev/exmem` **0644 全局可读**、`/dev/icc0..15` **0666 全局可写**（IPC 到 RTOS）、`/dev/sda*`/`sdb*` **0666** | 原语 | 【V】 |
| **F12** | 外部输入可达的写入点：DHCP → `resolv.conf`（dhcpcd hook / dhclient-script）、SSID → `/tmp/wpa_supplicant.conf` + `/tmp/hostapd.conf`、`/tmp/NETUTIL_Config_ServiceMode` → lighttpd 配置切换 | 配置注入 | 【V-c】（可利用性【P】） |
| **F13** | `finit` 无条件在 **`/dev/ttyUSI1`** 上 `exec /bin/sh`（不经 login/PAM）；DT `stdout-path = serial1:115200n8` | 执行入口 | 【V】（与 docs/47 一致） |
| **F14** | `/etc/shadow` 里 **root 无口令**；但没有 inittab getty 条目，且 `pam.d/login` 的 `include common-auth` **指向不存在的文件** ⇒ 常规 login 链不成立 | 认证 | 【V】 |

**一句话**：这两块文件系统里**没有**「外部输入 → 落盘 → 过一会儿被执行」的持久化链；真正值得打的只有三样东西——**(a) 串口 USI1 上现成的 root shell；(b) cam.fcgi 通往 psm 的请求通道（psm 里有 `system()` 和大量 `%s` 命令模板）；(c) `/dev/exmem` 这个从 root 进程映射出去的「外部存储窗口」**。

---

## 1. 方法与可复现性

### 1.1 仓库自带工具的一个 bug（已绕过）

`tools/rfs1_image.py` 与 `tools/rfs2_image.py` 的 `dump-all` **必然失败**：

```python
def cmd_dump_all(args) -> int:
    img = open_image(args.outdir)      # ← 把「输出目录」当 squashfs 打开
```

另外 `list` 只输出 `dir|file 大小 路径`，**丢掉 mode / uid / gid / 符号链接目标 / 设备号**——而本任务（谁可写、谁能执行、链接指向哪）全靠这几个字段。

### 1.2 新增 `tools/rfs_audit.py`

```bash
# 带 mode/uid/gid/类型/链接目标的富清单（本轮证据文件就是这么来的）
python3 tools/rfs_audit.py manifest artifacts/ram/rfs1.image artifacts/rfs1_tree.lst
python3 tools/rfs_audit.py manifest artifacts/ram/rfs2.image artifacts/rfs2_tree.lst

# 只查链接 / 只查可执行位 / 只查 setuid
python3 tools/rfs_audit.py symlinks artifacts/ram/rfs1.image
python3 tools/rfs_audit.py exec     artifacts/ram/rfs2.image
python3 tools/rfs_audit.py setuid   artifacts/ram/rfs1.image

# 保留 mode + 符号链接整树解包（设备节点自动跳过）
python3 tools/rfs_audit.py extract artifacts/ram/rfs1.image /tmp/lumix_fs/rfs1
python3 tools/rfs_audit.py extract artifacts/ram/rfs2.image /tmp/lumix_fs/rfs2
```

> 必须用系统 `python3`（PySquashfsImage + lzo 在 `/usr/bin/python3` 的 site-packages 里，见 `tools/rfs1_image.py` 头部说明）。

### 1.3 本轮解包结果

| | rfs1 | rfs2 |
|---|---|---|
| 目录项总数 | 984 | 544 |
| 目录 / 普通文件 / 符号链接 / 字符设备 / 块设备 | 88 / 239 / **536** / 112 / 9 | 74 / 470 / **0** / 0 / 0 |
| 文件字节合计 | 8,088,669 | 46,694,755 |
| 带可执行位的普通文件 | 150 | **394** |
| setuid/setgid | **0** | **0** |
| 全局可写（`o+w`）条目 | **0** | **0** |

```bash
python3 - <<'EOF'
import collections
for img,f in (("rfs1","artifacts/rfs1_tree.lst"),("rfs2","artifacts/rfs2_tree.lst")):
    lines=open(f).read().splitlines()
    print(img, len(lines), dict(collections.Counter(l[0] for l in lines)))
EOF
```

---

## 2. 结构：rfs1 ↔ rfs2 与启动链

### 2.1 内核命令行（**从 RAM 里 dump 出来的活 DTB** 读出，不是猜的）

`artifacts/ram/pvc04v.dtb` /chosen：

```
rdinit=/sbin/finit root=/dev/mtdblock0
slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000
rootwait nr_cpu=1 nokaslr loglevel=0 console=null
stdout-path = serial1:115200n8
```

```bash
python3 - <<'EOF'
import struct
d=open('artifacts/ram/pvc04v.dtb','rb').read()
off_struct,off_strings=struct.unpack('>II',d[8:16]); pos=off_struct; path=""
def s(o):
    e=d.index(b'\0',o); return d[o:e].decode('latin1')
while pos<len(d):
    t=struct.unpack('>I',d[pos:pos+4])[0]; pos+=4
    if t==1:
        n=s(pos); pos=(pos+len(n)+4)&~3; path+="/"+n
    elif t==2: path=path.rsplit("/",1)[0]
    elif t==3:
        ln,no=struct.unpack('>II',d[pos:pos+8]); pos+=8
        v=d[pos:pos+ln]; pos=(pos+ln+3)&~3
        k=s(off_strings+no)
        if k in ("bootargs","stdout-path"): print(path,k,v)
    elif t==9: break
EOF
```

要点：

* `root=/dev/mtdblock0` = **slram0**（`0x4_012A_0000`, 4 MB）→ rfs1；
* `slram1`（`0x4_016A_0000`, `0x02060000` = 33.9 MB）→ rfs2，**正好顶到 0x4_0370_0000**，也就是 DT memory 节点的起址（自洽，见 §13）；
* **`console=null`**：内核日志丢弃，但 `finit` 仍然自己往 `/dev/ttyUSI1` 写；
* `stdout-path=serial1` = `/soc/usio_uart@e700070`（`aliases: serial1`），波特率 115200 → 与 `/dev/ttyUSI1 [246,1]` 对应。

### 2.2 finit 的挂载表（反汇编解出，**这是「哪些目录可写」的唯一权威来源**）

```bash
objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/sbin/finit > /tmp/finit.asm
# 表在 .data @0x401250，8 项 × 0x30 字节，每项 {src,tgt,fstype,flags,mkdir,mode}
```

| # | 类型 | 挂载点 | mkdir + mode |
|---|---|---|---|
| 0 | proc | `/proc` | — |
| 1 | sysfs | `/sys` | — |
| 2 | devpts | `/dev/pts` | — |
| 3 | tmpfs | `/tmp` | — （tmpfs 默认 **1777**） |
| 4 | tmpfs | `/var/run` | `/var/run/dbus` 0777 |
| 5 | tmpfs | `/run` | 0777 |
| 6 | tmpfs | `/mnt` | 0777 |
| 7 | tmpfs | `/var/volatile` | `/var/volatile/log` **0777** |

配合 rfs1 的链接：`/var/log -> volatile/log`、`/var/tmp -> volatile/tmp`、`/var/run -> ../run`、`/var/lock -> ../run/lock` —— **所以 lighttpd 的 `/var/log/lighttpd/` 日志落在 tmpfs 上，重启即失**（这也解释了 `/etc/fstab` 里那行被注释的 `#tmpfs /var`：finit 已经用更细的粒度挂好了）。

> `/dev` **不是** devtmpfs，而是镜像里的**静态节点**（121 个：112 字符 + 9 块）——这决定了 `/dev/ttyUSI1`、`/dev/mtdblock2`、`/dev/exmem` 这些节点在任何情况下都存在。
> （严格说：内核若配了 `CONFIG_DEVTMPFS_MOUNT` 会在 `/dev` 上自动挂 devtmpfs、把静态节点盖掉；但驱动注册的 `246:1` 同样会被 devtmpfs 创建出来，
> 所以「`/dev/ttyUSI1` 存在」这个结论不依赖哪一种。**运行期到底是哪一种，需要 `mount | grep ' /dev '` 一条命令确认**。）

### 2.3 启动链（已核对，与任务书一致）

```
kernel(rdinit=/sbin/finit, root=/dev/mtdblock0)
 └─ /sbin/finit                       ← 反汇编：fork → 子进程 dup2 0/1/2 到 /dev/ttyUSI1
    │                                    setsid + ioctl(TIOCSCTTY) + execl("/bin/sh")   ★见 §11.2
    └─ 父进程 fork → execv("/etc/init.d/rc.local")
       └─ for i in /etc/init.d/S??*  → S02-mount / S03-modules / S10-ifup   （只有这 3 个）
          ├─ S02-mount   : mount -a（fstab 只有 tmpfs）+ **tmpfs 覆盖 /usr/pvc/etc**
          ├─ S03-modules : modprobe -r 读 /etc/modules（仅 iefwcpuiccdrv / iefwcpuicsmdrv）
          └─ S10-ifup    : cd /usr/pvc/bin; ./nwa &            ← 用户态总入口
               └─ nwa（rfs1 里唯一的真程序之一）
                  ├─ /etc/init.d/netstart     ← 含 mount -t squashfs /dev/mtdblock1 /mnt/rfs2
                  │    └─ wlan_setting / bt_setting / sysctl -p / ./net &
                  ├─ /etc/init.d/usbdevstart
                  │    └─ /etc/init.d/usbdevicestart → ua / ua_p2（PTP user agent，带 27 个参数）
                  ├─ /etc/init.d/mediastart → ./dfs &
                  └─ /etc/init.d/wifidonglestart %s
```

`psm`（服务管理器，`/mnt/rfs2/usr/pvc/bin/psm`）**不由任何脚本启动**——它是被 RTOS 侧的 IPCU 消息（`/dev/snrtos0_*`、`/dev/icc*`）拉起或被 `nwa` 之外的路径激活的，这与任务书「没有脚本启动 psm」一致。

```bash
# 谁调用了哪个 init 脚本（字符串级证据）
cd /tmp/lumix_fs && for b in rfs1/usr/pvc/bin/nwa rfs2/usr/pvc/bin/link rfs2/usr/pvc/bin/usbd rfs2/usr/pvc/bin/psm; do
  echo "== $b"; strings -a "$b" | grep -E '/etc/init\.d/' ; done
```

---

## 3. `/etc` 全量盘点（rfs1 共 149 条；rfs2 **没有 /etc**）

rfs2 的顶层只有 `/bin /lib /sbin /usr`，**不存在 `/etc`** ⇒ 所有配置都在 rfs1，`rfs2` 只是「二进制库 + 调试工具」分区。

```bash
python3 tools/rfs_audit.py manifest artifacts/ram/rfs1.image | grep -E ' /etc(/| )' > /tmp/etc.txt
wc -l /tmp/etc.txt      # 149
```

### 3.1 按「运行时可写性」分类（这是本节的核心）

#### A. 只读、且无外部影响（squashfs，644/755 root）——列全

| 文件 | 说明 |
|---|---|
| `/etc/passwd` (808) `/etc/group` (517) `/etc/shadow` (518, 0400) | 静态账户表；`root::…` 空口令（见 §3.2） |
| `/etc/hostname` = `mlb02`、`/etc/hosts`、`/etc/host.conf`、`/etc/nsswitch.conf`、`/etc/resolv.conf→tmpfs` | 名字解析 |
| `/etc/fstab`（仅 tmpfs）、`/etc/mtab→../proc/mounts`、`/etc/modules`（2 个 ICC 模块） | 挂载/模块 |
| `/etc/inittab`（只有 `fini::sysinit:/sbin/finit`，**无 getty 行**） | 由内核 rdinit 直接跑 finit，inittab 实际不生效 |
| `/etc/init.d/*`（49 个，全部 755） | 见 §5 |
| `/etc/network/interfaces`（`wlan0 dhcp` + `wpa-conf /etc/wpa_supplicant.conf`；`eth0/eth1 dhcp`；`usb0 static 192.168.7.2`） | ifupdown |
| `/etc/network/if-{up,down,pre-up,post-down,post-down}.d/` | **全空**（size 3）⇒ 没有 ifupdown 钩子 |
| `/etc/wpa_supplicant.conf` (0600) | `update_config=1`，单条 `key_mgmt=NONE` |
| `/etc/hostapd.conf` (77,287 B, 1885 行，其中仅 **42** 行生效) | **开放 AP**：`ssid=AP_SC2006`、`hw_mode=g`、`channel=1`、`auth_algs=3`、`macaddr_acl=0`，**无 `wpa=`/`wpa_passphrase=`** |
| `/etc/dhcpcd.conf`、`/etc/dhcp/dhclient.conf`、`/etc/dhcp/dhcpd.conf`、`/etc/udhcpd.conf` | DHCP 三套实现并存 |
| `/etc/lighttpd.conf`、`/etc/lighttpd/lighttpd.conf`、`/etc/lighttpd_ssl.conf`(755!)、`/etc/lighttpd_json_ssl.conf`(755!) | 见 §4 |
| `/etc/lighttpd.d/` | **空**（size 3）⇒ 未被使用的 `/etc/lighttpd/lighttpd.conf` 里那句 `include_shell "find /etc/lighttpd.d … -exec cat {} \;"` 即使生效也无输入 |
| `/etc/www/`（`cam.fcgi` 18,640 B，755） | 见 §4、§11.1 |
| `/etc/ssl/openssl.cnf`、`/etc/ssl/certs→tmpfs`、`/etc/ssl/private/`（空） | TLS |
| `/etc/pam.d/{login,other,su,su-l}` | **缺 `common-auth` 等 include 目标** ⇒ login 会失败（§3.2） |
| `/etc/security/{access,group,limits,namespace,pam_env,time}.conf`、`namespace.init`(755) | pam_* 配置；`namespace.init` 只在 pam_namespace 启用时才跑，而 `pam.d/*` 没有引用它 |
| `/etc/menuxml/MC8223_allmenu.xml`(394,696) / `MC8223X_allmenu.xml`(455,470) | 菜单定义，给 RTOS/UI 用，非 Web |
| `/etc/terminfo/*`、`/etc/libnl/*`、`/etc/iproute2/`(空)、`/etc/rtsp/rtsp_uri_{video,audio}`、`/etc/bluetooth_org/*.conf`、`/etc/prelink.conf`、`/etc/sysctl.conf`、`/etc/profile`、`/etc/issue`、`/etc/bash_completion` | 无害 |

#### B. 运行时被 tmpfs 覆盖 ⇒ **可写**

| 路径 | 覆盖者 | 默认权限 | 谁写 |
|---|---|---|---|
| `/usr/pvc/etc` | `S02-mount`: `mount -n -t tmpfs tmpfs /usr/pvc/etc`（**未给 mode=**） | tmpfs 默认 **1777**（【V-c】，§13 给了实测命令） | 任何进程（含非 root，如果存在的话） |
| `/etc/resolv.conf` | 符号链接 → `/usr/pvc/etc/resolv.conf` | 同上 1777 目录 | dhcpcd hook / dhclient-script / psm |
| `/etc/ssl/certs` | 符号链接 → `/usr/pvc/etc/ssl/certs` | 同上 | 【P】psm（相关素材：`/tmp/root_certs.cer`、`/usr/pvc/bin/frameio_root_certs.cer`） |
| `/etc/network/run` | 符号链接 → `/usr/pvc/etc/network/run` | 同上 | ifupdown/psm |
| `/tmp`、`/var/tmp`、`/var/log`、`/run`、`/mnt`、`/dev/shm`、`/dev/bus` | finit / fstab | 1777 / 0777 | 所有 daemon |
| `/etc/bluetooth` | 符号链接 → `/tmp/bluetooth` | 1777 父目录 | `bt_setting` 复制 `bluetooth_org/*.conf` |

> 结论：**能把「配置」写进去的地方，全部是 tmpfs**；写进去的东西**过不了重启**。

#### C. 运行时由 daemon 生成（真正的「活配置」，全部在 /tmp）

| 文件 | 生产者（证据） | 消费者 |
|---|---|---|
| `/tmp/NETUTIL_Config_ServiceMode` | `nwa`/`libnetutil.so`（`NETUTIL_*` 符号） | **`/etc/init.d/lighttpd`**（`ENABLE=$(cat …)`，=1 时切到 `/etc/lighttpd_servicemode.conf`——**该文件不存在**） |
| `/tmp/NETUTIL_Config_ModelNumber` | 同上 | 型号判定（任务书已知） |
| `/tmp/NETUTIL_Config_RSSI_LVL0..4` | `link` 读 | 信号强度分档 |
| `/tmp/wpa_supplicant.conf`、`/tmp/wpa_ctrl_%d-%d` | `link`（`strings` 里 `ssid=%s`、`wpa_psk=%s`、`sae_password=%s`） | `wpa_supplicant -D%s -i%s -c%s` |
| `/tmp/hostapd.conf`、`/tmp/hostapd.accept` | `link` | `/usr/pvc/bin/hostapd` |
| `/tmp/usbgadget.conf` | `usbd` | **`/etc/init.d/usbgadget` 用 `.` 源它**（§6.5） |
| `/tmp/cam.fcgi.socket`、`/tmp/unix_sockstream_*`（psm_cgi/psm_dlna/psm_frameio/ptpip/nwa/nws…） | psm 等 | cam.fcgi / dlna / ptpip |
| `/tmp/lighttpd/…`、`/tmp/server.pem`、`/tmp/root.pem`、`/tmp/rca.*`、`/tmp/devid`、`/tmp/cert_info.txt` | `make_cert_root` / `make_cert_server`（psm 调） | lighttpd SSL |
| `/tmp/wlan`、`/tmp/wlan_org` | `wlan_setting`（从 `/lib/firmware/wlan_org` 复制） | cfg80211/驱动（`/lib/firmware/wlan → /tmp/wlan`） |
| `/tmp/bluetooth` | `bt_setting` | bt stack |
| `/tmp/var` | `S02-mount`（`/var/lib/dhcp → /tmp/var`） | dhcp 客户端租约 |
| `/tmp/log` | `finit` 以 `O_TRUNC` 打开它（【P】用途 = rc.local 的输出落点） | 人 |
| `/tmp/camcgi1.lock`、`/tmp/camcgi2.lock` | `cam.fcgi` flock | 并发限制（max 2） |

### 3.2 认证相关的细节（两个「看起来能进去但其实进不去」的点）

* `/etc/shadow`：`root::20445:0:99999:7:::` —— **root 无口令**（【V】）。
* 但 `/etc/pam.d/login` 里 `auth include common-auth` / `account include common-account` / `password include common-password` / `session include common-session` —— **`/etc/pam.d/` 只有 login/other/su/su-l，四个 include 目标全部不存在**（【V】）。PAM 遇到缺失的 include 会返回 `PAM_AUTHINFO_UNAVAIL`/`PAM_ABORT` ⇒ `login` 走不通。
* `/etc/inittab` 没有 getty 行；`finit` 也不会 spawn agetty（反汇编里只有一次 `exec`，参数是 `/bin/sh`）⇒ **没有可登录的控制台**。
* 唯一「不需要口令的 root 通道」是 §11.2 的 `/dev/ttyUSI1` 直接 shell（不经 login/PAM）。

---

## 4. lighttpd 解剖

### 4.1 四份配置，谁在用

`/etc/init.d/lighttpd`（755，**只能由 psm 手动调用**，不在 `S??*` 里）里写死：

```sh
config=/etc/lighttpd.conf            # ← start 用的就是这份
config_json=/etc/lighttpd_json_ssl.conf   # start_json
config_ssl=/etc/lighttpd_ssl.conf         # start_ssl
check_servicemode()  # /tmp/NETUTIL_Config_ServiceMode == 1 → config=/etc/lighttpd_servicemode.conf
```

| 配置 | docroot | 模块 | 用途 |
|---|---|---|---|
| **`/etc/lighttpd.conf`**（11,848 B） | **`/etc/www/`** | rewrite, alias, access, **fastcgi**, **cgi** | **实际启用的 HTTP:80** |
| `/etc/lighttpd_ssl.conf`（12,644 B, 0755） | `/etc/www/` | 同上 + openssl，`:443`，`ssl.pemfile=/tmp/server.pem` | HTTPS |
| `/etc/lighttpd_json_ssl.conf`（28,536 B, 0755） | `/etc/www/` | 同上 + `server.stream-response-body=1` | HTTPS + 流式下载 |
| `/etc/lighttpd/lighttpd.conf`（11,595 B） | `/www/pages/` | **只有 access/accesslog** | **死配置**（没有脚本用它）；`/www/pages/` 里只有 45 B 的 `index.html` 和空目录 `dav/` |

> 注意 `lighttpd_ssl.conf` / `lighttpd_json_ssl.conf` **带可执行位**（0755）——不是脚本、没有 shebang，纯属打包时 `chmod` 过头，不构成执行入口。

### 4.2 关键配置项（`/etc/lighttpd.conf` 生效行）

```
server.modules   = ( mod_rewrite, mod_alias, mod_access, mod_fastcgi, mod_cgi )
server.document-root = "/etc/www/"
server.dir-listing   = "disable"
cgi.assign = ( ".cgi" => "", "aw_cam" => "", "aw_ptz" => "" )     ← 空解释器 = 直接 exec
server.errorlog  = "/var/log/lighttpd/error.log"                  ← tmpfs（§2.2）
accesslog.filename = "/var/log/lighttpd/access.log"               ← tmpfs
static-file.exclude-extensions = ( ".php",".pl",".fcgi",".cgi","aw_cam","aw_ptz" )
server.pid-file  = "/var/run/lighttpd.pid"                        ← tmpfs
fastcgi.server = ( "/cam.cgi" => ( "localhost" => (
      "socket" => "/tmp/cam.fcgi.socket",
      "check-local" => "disable",          ← 不检查 /cam.cgi 是否存在
      "bin-path" => "/etc/www/cam.fcgi",   ← FastCGI 进程 = cam.fcgi（root）
      "allow-x-send-file" => "enable",     ← 允许 cam.fcgi 让 lighttpd 发任意文件
      "min-procs" => 1, "max-procs" => 2 ) ) )
$HTTP["request-method"] == "OPTIONS" { access.deny-all = "enable"; url.access-deny = ("") }
server.tag = "Panasonic"
```

**没有**的：`server.username` / `server.groupname` / `server.chroot` / `mod_auth` / `auth.require` / `server.port` / `server.bind` / `server.upload-dirs` / `server.max-request-size` / `include`。

⇒ 【V-c】结论：

1. **lighttpd 以 root 运行，CGI/FastCGI 子进程也是 root**（`max-procs=2`）。
2. **监听 0.0.0.0:80**（无 bind/port 覆盖）。
3. **无 HTTP 层认证**：鉴权交给 `cam.fcgi` → psm（它把 `HTTP_AUTHORIZATION`、`HTTP_X_SESSION_ID` 透传下去）。
4. **上传目录 = 编译默认 `/var/tmp`**（未配置）→ `/var/tmp → volatile/tmp`（tmpfs）。
5. **`.cgi` 后缀 = 执行**，且 `aw_cam`/`aw_ptz` 也映射成「直接执行」（Panasonic AW 云台协议兼容命名）。

### 4.3 「有没有可写目录被当 CGI 根」——**没有**（负结果，但要说清为什么）

* docroot `/etc/www/`：`drwxr-xr-x root:root`，在 squashfs 上 ⇒ **只读**；目录里只有 `cam.fcgi`。`/etc/www` 下没有任何 tmpfs 挂载点、也没有符号链接。
* 另一份死配置的 docroot `/www/pages/`：`/www/logs→../var/log`、`/www/var→../var/tmp` 是**写日志/临时文件**用的链接；`/www/pages/` 本身在 squashfs 上。
* 唯一「可写 + 会被当 CGI 执行」的组合需要 `/etc/www` 或 `/www/pages` 落在 tmpfs/vfat 上——**没有这种挂载**。

⇒ 所以 **Web 侧不存在「上传一个 .cgi 然后执行」的链**。Web 侧的攻击面只剩 **cam.fcgi 自身的协议处理**（它把请求原样转发给 psm 的 unix socket）。

### 4.4 版本

`lighttpd/1.4.67`（`strings` 直读），是 2023-01 的版本；比它新的 1.4.x 修过若干 CVE。是否命中取决于具体模块组合（本机只开 rewrite/alias/access/fastcgi/cgi + openssl）。**这一条我没有做 CVE 比对，属于「待办」而不是结论。**

```bash
strings -a /tmp/lumix_fs/rfs2/usr/sbin/lighttpd | grep -m2 'lighttpd/1'
```

---

## 5. 可执行脚本全表 + 触发链

### 5.1 rfs1（54 个带 shebang 的脚本 + 2 个无 shebang；`/etc/init.d` 共 **49 个，全部 0755 root:root**）

| 脚本 | 触发者 | 外部输入 | 备注 |
|---|---|---|---|
| `S02-mount` | **rc.local** | 无 | `mount -a`；**tmpfs 覆盖 /usr/pvc/etc** |
| `S03-modules` | **rc.local** | `/etc/modules` | `modprobe` 2 个 ICC 模块 |
| `S10-ifup` | **rc.local** | 无 | `cd /usr/pvc/bin; ./nwa&` |
| `rc.local` / `rcS` | finit / sysvinit | — | `rcS` 指向 `/etc/default/rcS`（**不存在**）、`/etc/init.d/rc`（**不存在**）⇒ rcS 死路 |
| `netstart` | nwa | — | `mount -t squashfs /dev/mtdblock1 /mnt/rfs2`；起 `./net`；`sysctl -p` |
| `netdevstart` | psm/net | **`$1..$6`（country/ACS/带宽/sdio\|pcie/rst/clk）** | `modprobe`、`iw reg set $1`、`ln -s` 到 `/lib/firmware/wlan/qcom_cfg.ini` |
| `netdevstop` / `wifidevstart` / `wifidevstop` / `wifidevrestart` | psm/net | — | `sh -c "echo 1 > /dev/wmtWifi"` |
| `wlan_setting` | netstart | — | `cp -f /lib/firmware/wlan_org/* /tmp`；`modprobe cfg80211/mac80211` |
| `wlan_mod_restart` | link（`… normal` / `… mfg`） | `$1` | |
| `wifidonglestart` / `wifidonglestop` | **nwa、link**（`/etc/init.d/wifidonglestart %s`） | **`$1` 设备名（未加引号）** | `insmod $MODULEPATH/*.ko`、`ifconfig $1 up` |
| `usbdevstart` / `usbdevicestart` / `usbdevicestop` | nwa、usbd | 27 个位置参数 → `ua`/`ua_p2` | PTP agent 启动 |
| `usbgadget` | **usbd** | **`$2` = 配置路径（被 `.` 源！）** | §6.5 |
| `usbhoststart/stop/init/term` | usbd | — | USB host 模式；`usbhostinit` 起 `./uha&` |
| `usbvbus_on` / `usbvbus_off` | usbd | — | **没有 shebang**（纯 `echo N > /sys/class/gpio/gpioNNN/…`），只能由 shell 的 ENOEXEC 兜底或 `sh <file>` 执行 |
| `usbtethering_standard` / `usbtethering_iphone` | psm (link) | `$1 = add/del` | 写 `/tmp/*_result`；`ifconfig usb0 …` |
| `wait_if_up` / `wait_if_down` | link（`/usr/bin/wait_if_down %s`） | **`$1` 接口名（未加引号）** | `ifconfig $1 up` |
| `wait_supp_start` / `wait_supp_stop` | link | `$1` | wpa_supplicant 就绪等待 |
| `ifup` | 手动 | — | 旧 BCM 驱动（`insmod dhd.ko`，本机无此文件）——**死脚本** |
| `network` | wifidevstart（`/etc/init.d/network start`） | — | 只 `ifconfig lo 127.0.0.1`，lighttpd 启动段被注释掉 |
| `lighttpd` | **psm**（`/etc/init.d/lighttpd` 在 psm 字符串里） | `/tmp/NETUTIL_Config_ServiceMode` | §4.1 |
| `make_cert_root` / `make_cert_server` | psm | **`-p/-d/-c/-s/-o/-l/-n/-a`（psm 传）** | openssl 命令行；`${password}` 未加引号 |
| `mediastart` | nwa | — | `modprobe pvc_dfs_lock; ./dfs&` |
| `iccdrvstart` | 手动 | — | `mknod /dev/gcdrv c 241 1`；`insmod` 2 个 ICC 模块 |
| `bt_setting` / `btdevstart` / `btdevstop` / `btteststart` / `btteststop` | nwa/bt | — | 复制 `bluetooth_org/*.conf` → `/tmp/bluetooth` |
| `dhcp-server` | 手动 | `/etc/default/dhcp-server`（**不存在**） | `dhcpd` |
| `fuse` / `rng-tools` | 手动 | `/etc/default/rng-tools`（**不存在**） | 通用包脚本 |
| `arp_to_default_gateway` / `get_default_gateway` | 手动/psm | `$1` | 读 `/tmp/default_gateway.txt` |
| `/usr/libexec/dhcpcd-run-hooks`（0555） | dhcpcd | DHCP 环境变量 | **`eval`**！见 §6.2 |
| `/usr/libexec/dhcpcd-hooks/{01-test,02-dump,20-resolv.conf,30-hostname,50-ntp.conf}`（0444） | 上面这个 | DHCP 选项 | 写 resolv.conf / hostname / ntp.conf |
| `/usr/share/dhcpcd/hooks/{10-wpa_supplicant,15-timezone,29-lookup-hostname}`（0444） | 同上 | DHCP 选项 | 起/重配 wpa_supplicant |
| `/usr/lib/ssl/misc/{CA.sh,c_hash,c_info,c_issuer,c_name}` | 手动 | — | OpenSSL 示例脚本 |
| `/etc/security/namespace.init` | pam_namespace（未启用） | — | — |

### 5.2 rfs2（10 个脚本）

| 脚本 | 模式 | 说明 |
|---|---|---|
| `/sbin/dhclient-script` | 755 | Debian 版；`dbus-send … 'string:'"$(env\|grep…)"`（值在引号里，**不构成注入**）；会 `run_hook /etc/dhclient-{enter,exit}-hooks{,.d}`——**这些文件都不存在** |
| `/usr/pvc/bin/ICC_Test_Config.sh` | **644** | 工厂测试：`mknod /dev/gcdrv c 241 1`、`insmod iefw_cpu_gctestdrv.ko`、建 `~/CpuTest{1,2}.Key`；**不可执行**，只能被 `bash <file>` 调用 |
| `/usr/sbin/flash_eraseall.mtd-utils` | 755 | 1 行 wrapper → `flash_erase` |
| `/usr/bin/bzdiff,bzgrep,bzmore,strace-log-merge,usb-devices,/usr/sbin/update-pciids` | 755 | 通用发行版脚本 |
| `/bin/egrep.grep`,`/bin/fgrep.grep` | 755 | grep 的 wrapper |

### 5.3 触发机制盘点（**关键负结果**）

| 机制 | 存在？ | 证据 |
|---|---|---|
| cron / crontab / anacron / at | **无** | `/etc/crontab`、`/etc/cron*`、`/var/spool/cron` 均不存在；busybox 无 `crond` |
| udev / mdev / hotplug helper | **无** | `/etc/udev`、`/etc/mdev.conf`、`/lib/udev` 均不存在；`/proc/sys/kernel/hotplug` 无脚本设置 |
| inetd / xinetd | **无** | 配置文件不存在；二进制不存在 |
| init 脚本目录 | **只有 `/etc/init.d`，且 `S??*` 只有 3 个** | `ls /etc/init.d/S*` |
| `/etc/rc.local` | **无**（只有 `/etc/init.d/rc.local`） | 清单 |
| systemd / upstart | 无 | — |
| ifupdown 钩子 | **目录全空** | `/etc/network/if-*.d/` size 3 |
| `/etc/profile.d/*.sh` | 空目录 | — |
| PAM `namespace.init` | 未启用 | pam.d 未引用 pam_namespace |

⇒ **除了 `finit → rc.local → S[0-9][0-9]*` 这一条，没有任何「到点自动执行」的机制。**

---

## 6. 注入候选链（逐条给出入口/数据/汇点/等级/判定方法）

> 排序：按「离 root 代码执行的距离」从近到远。

### 6.1【链 A｜最硬】`finit` → `/dev/ttyUSI1` 上的 root shell

* **证据**：`finit` 反汇编 —— 主函数 AArch64 `0x400b28` `fork()`；子进程 `0x400b3c..0x400b94` 依次
  `dup2(…,0/1/2)`（helper `0x401148`）、`setsid()`、`ioctl(0, 0x540e=TIOCSCTTY, 1)`、`execl(0x401410, …)`；
  `0x401410` = `"/bin/sh"`。父进程继续 `open("/etc/early-modules")`、`open("/tmp/log", O_TRUNC|O_CREAT|O_RDWR)`、
  `mkfifo("/dev/initctl", 0600)`、`execv("/etc/init.d/rc.local")`、最后 `remount / ro`。
* **节点存在性**：`/dev/ttyUSI1` 是镜像里的**静态字符设备** `crw------- 0:0 [246,1]`（不是 devtmpfs），**一定存在**。
* **等级**：执行入口【V】。与 `docs/47-rfs1完整镜像分析.md` §5.2 一致，本轮只是独立复核。
* **唯一未知**：USI1（DT `serial1` = `usio_uart@e700070`，115200 8N1）**在机身外部是否可达**（测试点/排针）。
* **判定方法**：万用表/示波器找 UART TX 空闲高电平；或从 u-boot 的 `stdout-path` 反推板级走线。

### 6.2【链 B】DHCP 选项 → root 脚下的 shell 脚本（`eval`）

* **入口**：任何跑 DHCP 客户端的接口（`eth0/eth1/wlan0/usb0`，`/etc/network/interfaces`）。
* **汇点 1**：`/usr/libexec/dhcpcd-run-hooks` 里 `eval $_service_exists` / `eval $_service_cmd` / `eval $_service_status`（第 328/338/349 行）——变量来自 hook 脚本的 `service_*` 声明，不是 DHCP 数据 ⇒ **不是注入**。
* **汇点 2**：`dhcpcd-hooks/20-resolv.conf` 里 `eval ltime=\$nd${i}_rdnss${j}_lifetime` 等——`${i}/${j}` 是数字索引，DHCP 值只进入被赋值的变量 ⇒ **不是注入**。
* **汇点 3**：`30-hostname` 会 `hostname "$new_host_name"`（**带引号**）；`50-ntp.conf` 写 `ntp.conf`（本机没有 ntpd，无效果）。
* **汇点 4**：`/sbin/dhclient-script` 里 `echo "search ${new_domain_name}" >> $new_resolv_conf` —— **换行注入**：DHCP 服务器给一个含 `\n` 的 `domain-name`，就能往 `/usr/pvc/etc/resolv.conf`（**1777 tmpfs**）里塞任意行（例如再加 `nameserver 6.6.6.6`）。
* **等级**：【V-c】写入点确定；【P】影响有限（DNS 劫持，非 RCE）。
* **判定方法**：在隔离网段起一个假 DHCP，`domain-name` 带 `\nnameserver 1.2.3.4`，看相机 `/usr/pvc/etc/resolv.conf` 是否多出一行。

### 6.3【链 C】SSID → `/tmp/wpa_supplicant.conf` / `/tmp/hostapd.conf`（**换行注入**）

* **入口**：`link` 扫描 AP（`iwlist %s scan`）→ 用户选网 → 生成 `wpa_supplicant.conf`；或 SoftAP 模式生成 `hostapd.conf`。
* **证据**（`strings rfs2/usr/pvc/bin/link`）：`ssid=%s`、`wpa_psk=%s`、`wpa_passphrase=%s`、`sae_password=%s`、`interface=%s`、`driver=%s`、`country=%s`，
  以及 `wpa_supplicant -D%s -i%s -c%s`、`pkill %s`、`insmod %s`、`rmmod %s`、`/etc/init.d/wifidonglestart %s`。
* **等级**：【V-c】写入模板存在；【P】是否对 SSID 做换行/长度转义。若未转义，恶意 AP 的 SSID 里带 `\n` 即可往 `/tmp/wpa_supplicant.conf`
  注入 `network={…}` / `p2p_*` / `eap=…` 之类指令（**配置注入**）；`pkill %s`/`insmod %s` 若参数来自网络名则是**命令注入**。
* **判定方法**：手机上开热点，SSID 设成 `x\nnetwork={\nkey_mgmt=NONE\n}`（或带 `;id`），让相机扫到并连接后
  `strings /tmp/wpa_supplicant.conf` 看是否被拆成两行。

### 6.4【链 D】psm 的 `system()` 模板（Web/PTP 参数 → shell）

* **证据**：`psm` 同时 import `system`、`popen`、`execl`（动态符号），字符串里有一批**命令模板**：

```
iptables -%s INPUT -p tcp --dport %d -j DROP
ifconfig %s %s netmask %s
route add default gw %s
option domain-name-servers %s,%s;          ← 写 dhcpd.conf
/usr/pvc/bin/ipdiagDup %s %s
/tmp/%s                                     ← 拼临时文件路径
http://%d.%d.%d.%d:50001%s
mode=setsetting&type=%s&value=%s&value2=%s  ← 这是它自己解析的 Web 参数格式
```

* **等级**：【P】。`psm` 是 `cam.fcgi`（HTTP）和 `ptpip`（PTP/IP）共同的后端，`iptables` 那条尤其可疑（`-%s` 是动作位，
  `--dport %d` 是数字位）。若某个「客户端黑名单/端口」设置能从 Web 设置页写入且未校验，就是 **root 命令注入**。
* **判定方法**：① 逆 `psm` 找 `system` 的 xref，看 `%s` 的数据源头是不是 `mode=setsetting` 的 `value`；
  ② 若已能进 shell，直接 `strace -f -e trace=execve -p $(pidof psm)` 然后在 App 里改一遍设置，看有没有拼接异常的命令。

### 6.5【链 E】`/etc/init.d/usbgadget start <path>` 的 `. $2`

```sh
# /etc/init.d/usbgadget
'start')
    if [ $# -ne 2 ]; then ... fi
    . $2          # ← 加载配置文件（任意 shell 代码）
    start_device
```

* **调用方**：`usbd`（`strings` 有 `/etc/init.d/usbgadget`、`/tmp/usbgadget.conf`）。
* **等级**：【V】脚本层确有「源任意文件」；【P】`usbd` 传的路径是否恒为 `/tmp/usbgadget.conf`、以及**谁先创建这个文件**。
* **为什么值得记一笔**：`/tmp` 是 1777 的 tmpfs。若 `usbd` 是「先 `stat` 再 `.`」或者文件由别的组件写，
  一个已经拿到任意 root 进程执行（例如 cam.fcgi 子进程被玩坏）的攻击者可以预置 `/tmp/usbgadget.conf`
  让下一次 USB gadget start 变成**代打**；但这**不产生持久化**（tmpfs）。
* **判定方法**：`strings -t x usbd | grep usbgadget.conf` 定位后反汇编，确认路径是常量还是拼出来的；
  真机上 `ls -l /tmp/usbgadget.conf` 看属主/权限/内容。

### 6.6【链 F】`/tmp/NETUTIL_Config_ServiceMode` → lighttpd 配置切换

```sh
NETUTIL=/tmp/NETUTIL_Config_ServiceMode
if [ -e $NETUTIL ]; then
    ENABLE=`cat ${NETUTIL}`
    if [ ${ENABLE} == 1 ]; then config=/etc/lighttpd_servicemode.conf; fi
fi
```

* **等级**：【V】读逻辑；【P】可利用性。`[ ${ENABLE} == 1 ]` 未加引号，但 `test` 不会执行命令；
  文件内容即使写成 `1 ] || reboot` 也只是语法错误。**结论：只能造成「服务模式下 lighttpd 起不来」**（因为
  `/etc/lighttpd_servicemode.conf` **不存在**），是拒绝服务而不是提权。
* 顺带：【V】`/etc/lighttpd_servicemode.conf` 在镜像里**不存在** ⇒ 真机进服务模式后 Web 面应该整体消失，这一点可以拿来验证服务模式判定。

### 6.7【链 G】`cam.fcgi` → psm 的请求（Web 侧唯一入口）

见 §11.1 的反汇编分析。**这是唯一一条「外部网络 → root 进程」的完整通路**，psm 的解析质量决定一切。

---

## 7. `/usr/pvc/etc` 的初始内容 —— **空**（任务书前提需修正）

任务书 §5 说「从 rfs2 的 `/usr/pvc/etc` 看」。实际：

```
rfs1: /usr/pvc/etc   drwxr-xr-x 22:22  size 3   ← 空目录
      /usr/pvc/tmp   drwxr-xr-x 22:22  size 3   ← 空目录
rfs2: /usr/pvc 下只有 bin / lib / sbin —— **没有 etc，也没有 tmp**
```

```bash
python3 tools/rfs2_image.py list --match '^/usr/pvc'      # 无 /usr/pvc/etc
python3 tools/rfs1_image.py list --match '^/usr/pvc/(etc|tmp)'
```

⇒ `S02-mount` 的 tmpfs 覆盖**盖住的是一个空目录**，之后唯一被创建的是 `mkdir -p /usr/pvc/etc/network/run`。
所以：`/etc/network/run` 只在 `S02-mount` 之前是断链；**`/etc/resolv.conf` 与 `/etc/ssl/certs` 在启动后仍然是断链**，
要等 dhcpcd/dhclient（写 resolv.conf）或 psm（`make_cert_*`，写证书）第一次落笔才存在。

**副作用（值得记）**：`/etc/ssl/certs` → `/usr/pvc/etc/ssl/certs` 在启动时**不存在** ⇒ 任何在 `make_cert_*` 之前调用的
`openssl … -CAfile /etc/ssl/certs/…` 都会失败；而 lighttpd 的证书是现场用 `make_cert_root`+`make_cert_server`
生成到 `/tmp/server.pem` 的（自签 CA，RSA 2048），所以 TLS 链不依赖 `/etc/ssl/certs`。

---

## 8. 符号链接结构（536 条）

| 类别 | 条数 | 例子 | 可劫持？ |
|---|---|---|---|
| 指向 `/mnt/rfs2/...`（绝对） | **269** | `/bin/ls.coreutils -> /mnt/rfs2/bin/ls.coreutils`、`/lib/libc-2.27.so -> /mnt/rfs2/lib/…`、`/usr/pvc/bin/psm -> /mnt/rfs2/usr/pvc/bin/psm` | 否：`/mnt/rfs2` 是 **squashfs 只读**挂载；`/mnt` 虽是 tmpfs，但 `netstart` 会 `mkdir /mnt/rfs2` 后立刻挂载，**挂载前不存在同名可写目录**（`/mnt` tmpfs 是空的），除非有人抢在 `netstart` 之前 `mkdir /mnt/rfs2` + 塞文件——那只可能发生在「已经能 root 执行」之后 |
| 同目录相对链接 | 257 | `/bin/cat -> cat.coreutils`、`/lib/libfoo.so.1 -> libfoo.so.1.2.3`、`/bin/busybox -> busybox.nosuid` | 否：父目录只读 |
| 指向 `/tmp`（可写） | 6 | `/etc/bluetooth -> /tmp/bluetooth`、`/lib/firmware/wlan -> /tmp/wlan`、`/lib/firmware/regulatory.db{,.p7s} -> /tmp/wlan_org/…`、`/var/lib/{dhcp,lighttpd,lockdown} -> /tmp/var` | **是「数据」劫持，不是「执行」劫持**：`/tmp/wlan`、`/tmp/wlan_org`、`/tmp/var` 是 root 建的 755 目录（sticky `/tmp` 下删不掉），但 `/tmp/bluetooth` 的父目录 1777，且 `bt_setting` 只在启动时 `cp -f` 一次——**抢跑窗口 = bt_setting 之前**，且赢家只能改蓝牙配置 |
| 指向 `/usr/pvc/etc`（1777 tmpfs） | 3 | `/etc/resolv.conf`、`/etc/ssl/certs`、`/etc/network/run` | **是**：目录 1777 ⇒ 任何进程都能写/换 `resolv.conf`（DNS 劫持）、塞 CA 证书（TLS 中间人）。**前提**：得有一个非 root 进程存在（目前所有 daemon 都是 root，见 §11.3） |
| 其它绝对路径 | 10 | `/etc/mtab -> ../proc/mounts`、`/etc/terminfo/x/xterm -> xterm-color`、`/var/log -> volatile/log`、`/var/run -> ../run`、`/www/var -> ../var/tmp` | 否 |

```bash
python3 tools/rfs_audit.py symlinks artifacts/ram/rfs1.image | grep -E '/tmp|/usr/pvc/etc'
```

**负结果**：**没有任何可执行文件（`/bin/*`、`/sbin/*`、`/usr/bin/*`、`/usr/pvc/bin/*`）指向可写目录** ⇒ 不存在
「篡改 PATH 上的链接 → 下次 root 执行到我」的经典链。

---

## 9. busybox applet 列表（174 个，`busybox.nosuid`）

从二进制里的 applet 名表**结构化重建**（不是 grep 猜测：表是 NUL 分隔的字母序名字串，脚本按「相邻 + 字母序」切出来）：

```
addgroup adduser ash awk basename blkid bunzip2 bzcat cat chattr chgrp chmod chown chroot chvt
clear cmp cp cpio cut date dc dd deallocvt delgroup deluser depmod df diff dirname dmesg
dnsdomainname du dumpkmap dumpleases echo egrep env expr false fbset fdisk fgrep find flock free
fsck fstrim fuser getopt getty grep groups gunzip gzip halt head hexdump hostname hwclock id
ifconfig ifdown ifup insmod ip kill killall klogd less ln loadfont loadkmap logger logname
logread losetup ls lsmod lspci lsusb lzcat md5sum mesg microcom mkdir mkfifo mknod mkswap mktemp
modprobe more mount mv nc netstat nohup nproc nslookup od openvt patch pidof pivot_root poweroff
printf ps pwd rdate readlink realpath reboot renice reset resize rfkill rm rmdir rmmod route
run-parts sed seq setconsole sh sha1sum sha256sum shuf sleep sort start-stop-daemon stat strings
stty sulogin swapoff swapon switch_root sync sysctl syslogd tail tar tee telnet test tftp time
top touch tr true tty udhcpc udhcpd umount uname uniq unlink unzip uptime users usleep vi watch
wc wget which who whoami xargs xzcat yes zcat
```

```bash
python3 - <<'EOF'
import re
d=open('rfs2/bin/busybox.nosuid','rb').read()   # 解包后路径
pat=re.compile(rb'[a-z][a-z0-9_-]{1,24}\x00'); runs=[]; cur=[]; pe=None; pv=None
for m in pat.finditer(d):
    s=m.group()[:-1].decode()
    if cur and m.start()==pe and s>=pv: cur.append(s)
    else:
        if len(cur)>=15: runs.append(cur)
        cur=[s]
    pe=m.end(); pv=s
for r in runs: print(len(r), " ".join(r))
EOF
```

`busybox.suid`（52,104 B）的 applet 表只有 7 个：**`login passwd ping ping6 su traceroute vlock`**。
⚠️ 但 `/bin/busybox.suid` 的权限是 **`-rwxr-xr-x`（0755，没有 setuid 位）**，`/bin/ping` 指向 `ping.iputils`（也是 0555）——
⇒ 这 7 个「suid 专用」applet **全部失效**（`su`/`passwd` 无法改身份，`ping` 靠 `ping_group_range` 或 root 才行）。
镜像里 setuid/setgid 文件数 = **0**（§1.3），这是同一个事实的两种说法。

**结论（【V】）**：

| 关注点 | 结果 |
|---|---|
| `telnetd` / `ftpd` / `tftpd` / `httpd` / `inetd` / `sshd` / `dropbear` | **不存在** ⇒ busybox 没有藏网络服务端 |
| `crond` / `at` | **不存在** ⇒ 与 §5.3 的「无 cron」互证 |
| `mdev` | **不存在** ⇒ 无热插拔执行 |
| `ntpd` | **不存在** ⇒ §6.2 的 `50-ntp.conf` 写了也没人读 |
| 客户端类 | `nc`、`telnet`、`tftp`、`wget`、`nslookup`、`rdate` 有（能从相机往外连） |
| 服务端类 | `udhcpd`（DHCP 服务器）、`syslogd`/`klogd`（本地日志）、`getty`/`login`/`sulogin`（但没人启动它们） |
| 其它高危 applet | `devmem` **没有**（但 rfs2 里有独立的 `devmem2`，`/usr/pvc/bin` 里有 `devmem3`/`devmem3_ioctl`） |

---

## 10. Web UI 文件

```bash
grep -rlI -m1 -iE '<html|<script|<!DOCTYPE' /tmp/lumix_fs/rfs1 /tmp/lumix_fs/rfs2
find  /tmp/lumix_fs/rfs1 /tmp/lumix_fs/rfs2 -type f \( -name '*.html' -o -name '*.js' -o -name '*.css' -o -name '*.cgi' -o -name '*.fcgi' -o -name '*.php' \)
```

| 命中 | 内容 |
|---|---|
| `/www/pages/index.html`（45 B） | `<html><body><h1>It works!</h1></body></html>` —— lighttpd 默认页，**而且这份 docroot 是死配置** |
| `/etc/www/cam.fcgi`（18,640 B） | 唯一的动态端点（FastCGI，见 §11.1） |

* **没有任何 JS/CSS/HTML 前端**；`/www/pages/dav/`、`/etc/lighttpd.d/`、`/etc/network/if-*.d/` 都是空目录。
* 相机 UI 在**手机 App**（`docs/34` 从 APK 还原的 PTP 协议）与 RTOS 侧，不在这两个镜像里。
* 唯一像「接口定义」的数据是 `/etc/menuxml/*.xml`（菜单树），**是给 RTOS 菜单引擎用的**，不是 Web 资源。

---

## 11. 设备节点、内核模块与「读写原语」

### 11.1 `cam.fcgi` 反汇编（18 KB，AArch64，stripped，仅依赖 `libfcgi.so.0`）

```bash
objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/etc/www/cam.fcgi > /tmp/cam.asm
```

| 地址 | 行为 | 证据 |
|---|---|---|
| `0x401b88` | `int open_exmem(int flags) { return open("/dev/exmem", flags); }` | `adrp x0,0x403000; add x0,x0,#0xe0`（=`0x4030e0` = "/dev/exmem" 的 vaddr）；`bl open@plt` |
| `0x402bc0` | 一个处理函数：`open_exmem(0)`（**O_RDONLY**）→ 循环「取一块 → `FCGI_fwrite` 给客户端 → 解除映射 → 推进偏移」 | `0x402be8 bl 0x401b88`；`0x402d50 FCGI_fwrite`；`0x402d64 bl 0x401b3c` |
| `0x401a98` / `0x401b3c` | exmem 的「按偏移映射一块 / 映射完解除」助手（内部 `mmap`/`munmap`；页对齐在 `0x401b50`：`and x0,x0,#~0xfff`） | `0x401b04 mmap@plt`、`0x401b7c munmap@plt` |
| `0x403093` | 格式串 `"Content-Type: xml\nX-LIGHTTPD-send-file: %s\n\n"` | 被 `0x4020e0/0x4020f4/0x402160/0x4021f0/0x4021fc` 引用 |
| `0x403128` | `"mode=getstate"`、`"POST"`、`"/media/gallery/info"`、`"/firmware/send"`、`"/media/transfer/{notify,info}"` | 端点白名单/分派 |
| env | `SERVER_NAME`、`SERVER_PORT`、`HTTP_REFERER`、`REMOTE_ADDR`、`QUERY_STRING`、`CONTENT_LENGTH`、`CONTENT_TYPE`、`boundary=`、`HTTP_X_SESSION_ID`、`HTTP_AUTHORIZATION`、`HTTP_RANGE`、`SCRIPT_NAME` | `getenv` 参数表 |
| 常量 | `"http://%s/"`、`"http://%s:%s/"`、`"/admin/"`、`"/live/"`、`"127.0.0.1"` | 内部重定向/子应用 |
| 锁 | `/tmp/camcgi1.lock`、`/tmp/camcgi2.lock`（flock） | 并发 2 |
| 安全头 | `X-Frame-Options: deny`、`X-XSS-Protection: 1; mode=block`、`X-Content-Type-Options: nosniff` | 有基本防护 |
| 无 | `system`/`popen`/`execl`/`execve` —— **cam.fcgi 自己不执行外部命令** | 动态符号表 |

**要点**：

1. cam.fcgi 是**纯转发器**：把请求丢给 `/tmp/unix_sockstream_psm_cgi`（psm），把 psm 的回复回给浏览器；
2. **信任边界 = psm**。psm 返回什么，cam.fcgi 就回什么；其中 `X-LIGHTTPD-send-file: <path>` 会被 lighttpd 当作
   「去读这个文件并发给客户端」——**路径来自 psm 的回复**，于是「psm 是否会把请求参数反射进这个字段」就成了
   **任意文件读（root 权限）**的判定点【P】；
3. `/dev/exmem` 的 mmap 是**读**（`open` 的 flags=0）。它把某段「外部存储」按块读出、直接写进 HTTP 响应——
   对应 `/firmware/send` / `/media/transfer` 这类「流式取数据」端点【P，需 psm 侧确认】。

### 11.2 `/dev` 里有意思的节点（静态节点，权限即事实）

| 节点 | 权限 | 意义 |
|---|---|---|
| `/dev/ttyUSI1 [246,1]` | `crw-------` root | **finit 的 root shell**（§6.1） |
| `/dev/ttyUSI0 [246,0]`、`/dev/ttyAMA0 [204,64]` | 0600 root | 其它串口 |
| `/dev/exmem [1,12]` | **`crw-r--r--` 全局可读** | cam.fcgi 打开并 mmap 的「外部存储」窗口；镜像里**没有任何 .ko 提到 exmem** ⇒ 驱动在内核镜像里（见 §13） |
| `/dev/icc0..15 [123,0..15]` | **`crw-rw-rw-` 全局可写** | ICC 邮箱（Linux ↔ RTOS/DSP）；任何进程都能投递消息 |
| `/dev/snrtos0_0.._2 [127,0/3/4]` | 0600 root | IPCU 通道 |
| `/dev/g_ms [232,0]`、`/dev/g_ms_p2 [233,0]` | 0666 | 共享内存/消息 |
| `/dev/mbt_pcie_linkstat [230,0]`、`/dev/nvmd0 [125,0]`、`/dev/scullp0 [231,0]` | 0666 | 测试/调试驱动 |
| `/dev/mtd0..3 [90,0/2/4/6]`、`/dev/mtdblock0..3 [31,0..3]` | 0640 root | mtd0=slram0(rfs1)、mtd1=slram1(rfs2)、**mtd2/mtd3 用途未知（§13）** |
| `/dev/sda,sda1,sdb,sdb1 [8,0/1/16/17]` | **`brw-rw-rw-` 0666** | USB 大容量存储（SD 读卡器/U 盘）——**没有任何脚本挂载它** |
| `/dev/mem [1,1]` | 0640 root:kmem | 物理内存直读（本机 `kmem` 组为空） |
| `/dev/pvc_eeprom [260,0]`、`/dev/pvc_gpio [247,0]` | 0660 root | EEPROM / GPIO 驱动 |

### 11.3 进程权限模型（为什么「非 root 进程」几乎不存在）

* lighttpd 无 `server.username` ⇒ root；CGI/FastCGI 子进程 root；
* psm / nwa / link / usbd / dlna / ptpip / hostapd / wpa_supplicant 全部由 root 直接 exec，**没有任何 `setuid`/`setgid` 位**（§1.3：0 个）；
* `/etc/shadow` 里除 root 外全部 `*`/`!`，`www-data` 存在但没有服务以它身份运行。

⇒ 镜像里**没有任何「降权后的进程」**，所以 §8 里那些「可写配置被 root 读取」的点，实际上只有
「**已经拿到 root 执行**」之后才有意义——它们的价值在于**横向/维持**（例如让 lighttpd 用我的配置重启），而不是提权。

---

## 12. 持久化路径：**没有**（负结果，逐条排除）

| 可能的持久化载体 | 判定 | 证据 |
|---|---|---|
| 根文件系统 | **只读** | squashfs（`flags=0x00c1`），`finit` 最后 `remount / ro` |
| `/usr/pvc/etc`、`/tmp`、`/var/*`、`/run`、`/mnt`、`/dev/shm` | **tmpfs，断电即失** | §2.2 挂载表；`docs/56` 已实测「拔电池 60 s 后 DRAM 内容丢失」 |
| 任何脚本写 flash | **零处** | `grep -rniE 'mtd|flash_erase|nandwrite|dd of=' /tmp/lumix_fs/rfs1/{etc,usr,www}` 只命中 `netstart` 的 **只读** `mount -t squashfs /dev/mtdblock1` |
| 开机自启目录（SD/USB） | 无 | 无 `mmcblk` 引用（任务书已知）；无 `automount`/`udev`；`/mnt/CamShare` 只 `mkdir` 不 `mount` |
| u-boot 环境变量 | 用户态不可写 | 无 `fw_setenv` 二进制，无 `/dev/mtd` 写脚本 |
| `/dev/pvc_eeprom` | 用户态**可写**（0660 root），但只能通过驱动的 ioctl 写配置项；无脚本使用 | `strings pvc_eepromdrv.ko` 待做（§13） |
| EEPROM/设置备份（`docs/15`、`docs/40`） | 由 RTOS 侧处理，Linux 侧不参与 | 两个镜像里没有相关文件 |

**⇒ 这两块文件系统里不存在「配置注入了就能活过重启」的路径。** 唯一能跨重启的东西都在 Linux 够不到的地方
（NOR flash 的 mtd2/3、EEPROM、RTOS 侧设置区）。

---

## 13. 还需要 dump 什么（物理地址 / 长度 / 理由 / 代价）

> 读原语是 `0x5C`（每次 2 字节，一次插拔约 500–900 次读，见 `artifacts/ram/README_DUMP.md`），所以下面的
> **「长度」都按「值得花的读次数」来给，而不是「整段搬下来」**。

### 13.1 slram1 里 rfs2 之后的那 14.2 MB —— 【建议：稀疏扫，不做全量】

* 区间：**`0x4_028C_E1F1` → `0x4_0370_0000`**（rfs2 `bytes_used` = 19,063,281 B，`0x4_016A_0000 + 19,063,281 = 0x4_028C_E1F1`）
* 长度：`0xE3_1E0F` ≈ **14.2 MiB**
* 理由：`slram1` 声明 33.9 MB，只用了 19.06 MB，**尾巴 42% 未解释**；而 `0x4_0370_0000` 正好是 DT memory 节点起址
  （自洽），说明这段就是「留给 rootfs 的剩余空间」。里面可能是：**第三份 squashfs（rfs3）/ 恢复用 initramfs / 上一次固件的残留**。
* 做法（**不要整段读**）：按 4 KiB 步进，只在每个候选基址 +0x60 处读 4 字节，比对 squashfs 魔数 `68 73 71 73`（"hsqs"）：
  `⌈14.2 MiB / 4 KiB⌉ = 3,632` 个候选 × 2 次读 = **约 7,300 次读**（≈ 10–15 次插拔）。命中后再按镜像大小整段搬。

### 13.2 slram0 的尾巴 —— 【建议：先读头尾 4 KiB，不要整段】

* 区间：**`0x4_0160_0AA5` → `0x4_016A_0000`**（= `0x4_012A_0000 + 3,541,669`）
* 长度：`0x9_F55B` ≈ **637 KiB**
* 理由：rfs1 `bytes_used` = 3,541,669，slram0 声明 4 MB，尾巴 637 KB 未看。若打包时是「镜像 + 签名/校验块 + 第二副本」，
  这里能直接看到**刷写格式**（对 `docs/33` 的更新链路有用）；若全是 0 则排除。
* 代价：637 KB / 2 B ≈ 32 万次读 —— **整段读不可接受**；建议先读尾部 4 KiB（签名/魔数通常贴在镜像尾）与 `0x4_0160_0AA5` 起 4 KiB。

### 13.3 NOR flash 的 mtd2 / mtd3 —— 【建议：从 Linux 侧读，不要用 0x5C】

* 物理：NOR 在 **`0x2000_0000`，16 MiB**（DT `nor_mem@20000000`，`reg = 0x0 0x01000000`，`label = "nor-top"`，**status=disabled**）
* 但 `docs/55` 已实测：`0x5C` 读 `0x2000_0000` 得到的是 `16 ce 16 ce …`（**不是 flash 内容**）⇒ 这条路已经堵死。
* 镜像里有 **`/dev/mtd2 [90,4]`、`/dev/mtd3 [90,6]`、`/dev/mtdblock2/3`**，说明内核里注册了**至少 4 个 mtd 分区**，
  而 DT 只描述了 2 个 slram ⇒ mtd2/3 是**内核 cmdline/驱动硬编码**的 NOR 分区。
* 做法（拿到 shell 之后，**只读**）：
  ```sh
  cat /proc/mtd              # 分区名 + 大小 + erasesize   ← 一条命令解决 90% 疑问
  cat /proc/partitions
  dd if=/dev/mtdblock2 bs=4096 count=1 | hexdump -C      # 看头部
  ```
* 理由：**这是整机唯一的持久化候选**（u-boot env / 设置区 / RTOS 固件都可能在里面）。如果 mtd2 是「设置区」，
  那么「改配置 → 重启仍在」的链就在这里，而不在 rfs1/rfs2 里。

### 13.4 `/dev/exmem` 背后到底是哪段物理内存 —— 【建议：先静态，再决定 dump】

* 现状：`cam.fcgi`（root）`open("/dev/exmem", O_RDONLY)` + `mmap` 后把内容流给 HTTP 客户端；节点是 `1:12`。
* 静态已排除：**两个镜像里的所有 `.ko` 都没有 "exmem" 字符串**（`grep -l exmem *.ko` 空），
  `firmware/ospo/linux-4.19.124` 也没有 ⇒ 驱动**编译进内核**，源码在厂方 patch 里。
* 建议顺序：
  1. `firmware/ospo/` 里找 `uha`/`iccu`/`exs_mem` 相关驱动（`docs/50` 提到 PVC 平台库），确认 `mmap` 的偏移算法；
  2. 若有 shell：`cat /proc/iomem`、`cat /proc/devices`、`dd if=/dev/exmem bs=4096 count=1 | hexdump -C`，
     再用 `docs/52` 的读原语比对同一段内容，**用已知内容反推物理基址**（比盲猜安全）；
  3. 确认基址后再定 dump 区间（否则读未映射地址会让设备掉线，`docs/27` 有记录）。
* 理由：这是**唯一一条「外部 HTTP → root 进程 → 内存」的通路**，比 flash 更接近「读出主程序明文」的目标。

### 13.5（非 dump）两个必须实测的「配置事实」

| 待测 | 命令 | 为什么 |
|---|---|---|
| `/usr/pvc/etc` 的真实权限 | `ls -ld /usr/pvc/etc /tmp /var/volatile` | 本文 §3.1-B 的「1777」是由「`mount -t tmpfs` 未给 `mode=` ⇒ tmpfs 默认 1777」推出的【V-c】；真机一条 `ls` 就能定钉 |
| `/dev/ttyUSI1` 是否外部可达 | 示波器/排针 | 决定 §6.1 的 root shell 是「拆机可得」还是「插线可得」（`docs/47` §5 也把它列为待办） |

---

## 14. 附录：复现命令总表

```bash
# 0) 清单（本轮证据）
python3 tools/rfs_audit.py manifest artifacts/ram/rfs1.image artifacts/rfs1_tree.lst
python3 tools/rfs_audit.py manifest artifacts/ram/rfs2.image artifacts/rfs2_tree.lst

# 1) /etc 全表 + 权限
grep -E ' /etc(/| )' artifacts/rfs1_tree.lst

# 2) 整树解包（含 mode/链接）
python3 tools/rfs_audit.py extract artifacts/ram/rfs1.image /tmp/lumix_fs/rfs1
python3 tools/rfs_audit.py extract artifacts/ram/rfs2.image /tmp/lumix_fs/rfs2

# 3) lighttpd 四份配置的生效行
for f in /tmp/lumix_fs/rfs1/etc/lighttpd.conf /tmp/lumix_fs/rfs1/etc/lighttpd_ssl.conf \
         /tmp/lumix_fs/rfs1/etc/lighttpd_json_ssl.conf /tmp/lumix_fs/rfs1/etc/lighttpd/lighttpd.conf; do
  echo "## $f"; LC_ALL=C grep -vE '^\s*(#|$)' "$f"; done

# 4) 谁在 exec 脚本（字符串级）
cd /tmp/lumix_fs && for b in rfs1/usr/pvc/bin/nwa rfs2/usr/pvc/bin/{link,usbd,psm,ua,ua_p2}; do
  echo "== $b"; strings -a "$b" | grep -E '/etc/init\.d/|system|popen|execl' ; done

# 5) finit 挂载表 & ttyUSI1 shell（反汇编）
objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/sbin/finit | sed -n '/400b28/,/400ba8/p'

# 6) cam.fcgi 的 exmem / X-LIGHTTPD-send-file
objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/etc/www/cam.fcgi | sed -n '/401b88/,/401ba8/p'

# 7) busybox applet 表重建（脚本见 §9）

# 8) 负结果复核：cron/udev/inetd/ssh/sudoers/mdev 全不存在
for p in /etc/crontab /etc/cron.d /etc/ssh /etc/sudoers /etc/inetd.conf /etc/udev \
         /etc/mdev.conf /etc/default /etc/early-modules /etc/lighttpd_servicemode.conf; do
  grep -q " $p\( \|$\)" artifacts/rfs1_tree.lst && echo "PRESENT $p" || echo "absent  $p"; done

# 9) DTB bootargs / stdout-path（脚本见 §2.1）
```

### 证据文件

| 文件 | 内容 |
|---|---|
| `artifacts/rfs1_tree.lst` | 984 行，`mode uid:gid size path[ -> target]` |
| `artifacts/rfs2_tree.lst` | 544 行，同上 |
| `tools/rfs_audit.py` | 本轮新增的审计工具（manifest/symlinks/exec/setuid/json/extract） |

### 与既有文档的关系

* §2.3 启动链、§6.1 `ttyUSI1` shell：`docs/47-rfs1完整镜像分析.md` 的**§五（5.1/5.2）**已记录，本轮**独立反汇编复核**（给出 `fork@0x400b28` / `TIOCSCTTY@0x400b80` / `execl("/bin/sh")@0x400b94` 的地址级证据）。
* §3.1-A 里的 hostapd 开放 AP、`/dev/mem` 0640、setuid=0、`/dev/shm` 0777：`docs/47` **§六 安全面**已有同样结论，本轮只做交叉验证，不另立结论。
* §4 lighttpd docroot/CGI：`docs/47` §六 的「Web 根 / FastCGI」两行记过配置项；本轮补上**「docroot 只读 ⇒ 无上传即执行链」**的负结论、
  `cgi.assign` 空解释器的语义（= 直接 exec）、以及 **lighttpd 以 root 运行**（四份配置均无 `server.username`）。
* §6.4 psm 的 `system()` 命令模板、§11.1 cam.fcgi 的 `/dev/exmem`：**本轮新增**。`docs/47` §十二 第 5 条只把
  「`cam.fcgi` 正着核对端点，重点看 `/firmware/send` 与文件路径处理」列为待办——本轮把待办推进到「反汇编层面确认它 mmap `/dev/exmem`、并且用 `X-LIGHTTPD-send-file` 下发路径」。
* §5.3 / §12 的持久化负结论、§13 的 dump 建议（slram1 尾巴 / mtd2-3 / exmem）：**本轮新增**；其中 `docs/47` §十二 第 4 条
  「mtd0–3 的物理分区映射（mtd2/3 用途未知）」与本报告 §13.3 是同一个待办，本轮给出了**具体读法**（拿到 shell 后 `cat /proc/mtd`）。

---

## §19 cam.fcgi 深挖（第二轮，2026-11-29）

> 输入：`/etc/www/cam.fcgi`（18,640 B，ELF64 AArch64，stripped，`NEEDED libfcgi.so.0 libc.so.6`）
> 方法：全量反汇编 + 逐函数字符串/寄存器跟踪；本节所有代码片段都可复现：
> ```bash
> objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/etc/www/cam.fcgi > /tmp/cam_full.asm
> ```
> 行号/地址均指该反汇编。
>
> **先纠正两个前提**（见 19.1）：这个二进制只有 **2,122 条指令**、`.text = 0x401030–0x402eb4`，
> `open_exmem@0x401b88` **就在 `.text` 里**；`X-LIGHTTPD-send-file` 的完整格式串在 **0x403080**（0x403093 是它的子串）。

### 19.1 二进制事实修正

```
$ objdump -h /tmp/lumix_fs/rfs1/etc/www/cam.fcgi
 13 .text            00001e84 0000000000401030 TEXT      ← 0x401030 .. 0x402EB4（7,812 B = 0x1E84）
 15 .rodata          00000513 0000000000402ec8 DATA
 22 .data            00000028 0000000000414130 DATA
$ python3 -c "import struct;d=open('/tmp/lumix_fs/rfs1/etc/www/cam.fcgi','rb').read();print(hex(struct.unpack_from('<Q',d,0x18)[0]))"
0x401030
```

* 你的 `.text` 只到 `0x4019xx`，是 **objdump 输出被截断**（`head`/分页/`--stop-address`），不是"还有别的可执行段"：
  代码段只有一个 `LOAD ... r-x`（`0x400000–0x4033e0`），`0x401b88` 与 `0x402bc0` 都在其中。
* `open_exmem` 的 9 条指令（0x401b88，**全文唯一的 `/dev/exmem` 引用**）：

```
401b88: stp  x29, x30, [sp, #-0x20]!
401b8c: mov  x29, sp
401b90: str  w0, [x29, #0x1c]          ; flags
401b94: adrp x0, 0x403000
401b98: add  x0, x0, #0xe0             ; → 0x4030e0 = "/dev/exmem"
401b9c: ldr  w1, [x29, #0x1c]
401ba0: bl   0x400e40 <open@plt>       ; open("/dev/exmem", flags)
401ba4: ldp  x29, x30, [sp], #0x20
401ba8: ret
```

* 字符串表（权威，按 VA 直读）：`0x403080 = "Content-Type: xml\r\nX-LIGHTTPD-send-file: %s\r\n\r\n"`，
  `0x403093` 只是从第 19 字节开始的子串；**代码引用的是 0x403080**（`0x4016a8`）。
* 全二进制 **只有 2 处 `open()`**：`0x401a0c`（锁文件）、`0x401ba0`（exmem）。**没有任何 `O_RDWR`**。

### 19.2 一句话结论（先回答五个问题）

| 问题 | 答案 | 等级 |
|---|---|---|
| **exmem 的 offset / length 从哪来？** | **只来自 psm 的 512 字节 unix-socket 回复**：`u64 base @ r+0x10`、`u32 len @ r+0x18`。cam.fcgi **自己从不解析**任何 HTTP 参数当偏移；`QUERY_STRING` 只被 URL-decode 后塞进**发给** psm 的请求里 | 【V】 |
| **`X-LIGHTTPD-send-file` 的 %s 是用户可控吗？** | **在 cam.fcgi 内部不是**：`%s = (char*)(r+0x18)`，而 `r+0x18` 只被 `recv()` 写过。**但 cam.fcgi 不做任何路径校验/前缀检查**——只要 psm 把客户端给的路径回填到 `r+0x18`，就是 **root 任意文件读**（lighttpd 以 root `open()` 该路径） | 数据源【V】/ 可利用性【P，取决于 psm】 |
| **`/admin/` `/live/` 路由到哪？** | **不路由**。它们只出现在一个**从未被调用的死函数**（`check_origin` @0x401150）里做 `strstr(Referer)`。真正的路由只看 `SCRIPT_NAME`（见 19.6） | 【V】 |
| **`/firmware/send` 干什么？** | 和 `/media/gallery/info` 走**同一段代码**（只有 socket 超时 10 s 的区别）：GET → 把 `SCRIPT_NAME` 丢给 psm 拿回复；POST → 解析 `CONTENT_LENGTH` + `multipart boundary`，把 **HTTP body 原样分块写进 psm 分配的 SysV shm**（不改一个字节、不校验格式） | 【V】 |
| **有 handler 写 exmem / icc 吗？** | **没有**。exmem 只有 `open(O_RDONLY)` + `mmap(PROT_READ, MAP_SHARED)`；整个二进制**没有 `/dev/icc` 字符串**，也没有任何 `shmget`/`ioctl` 打开 ICC。唯一的写是「往 psm 给的 SysV shm 里灌 HTTP body」 | 【V】 |

### 19.3 程序骨架：`FCGI_Accept` 循环 + 512 字节定长协议

```
4020ac: bl   0x400e10 <FCGI_Accept>
4020b0: cmp  w0, #0
4020b4: b.ge 0x401bbc          ; 每条请求 → 调度器
4020c0: add  sp, sp, #0x470
4020c4: ret
```

调度器（0x401bb0）里，**唯一的分发键是 `SCRIPT_NAME`**：

```
401bbc: adrp x0, 0x403000 ; add x0, x0, #0xf0   ; "SCRIPT_NAME"
401bc4: bl   getenv
401bcc: adrp x0, 0x403000 ; add x0, x0, #0x100  ; "/cam.cgi"
401bd4: mov  x2, #8
401bdc: bl   strncmp                            ; 只看前 8 字节！
401be0: cmp  w0, #0
401be4: b.ne 0x401df4                           ; ≠ /cam.cgi → 走「媒体/固件」分支
```

两条分支各自把自己的参数塞进**同一个 512 字节缓冲区**，然后 `send()` 给 psm 的 unix socket
`/tmp/unix_sockstream_psm_cgi`，再 `recv()` 回 512 字节的回复，按回复里的「类型」输出。

**请求结构体（512 B，从 `0x402504`/`0x4025d0`/`0x4026d0`/`0x4029a8`/`0x402a18`/`0x402a88` 的写入点还原）**

| 偏移 | 宽度 | 内容 | 写入函数 |
|---|---|---|---|
| `+0x00` | u32 | 魔术：`0x6000`（/cam.cgi）或 `0xa01a`（其它路由） | 0x402504 / 0x4025d0 |
| `+0x04` | u32 | 0；**流式续传时被置 1** | 0x40269c（`set_flag`） |
| `+0x10` | char[16] | `REMOTE_ADDR`（**长度 >15 直接拒绝**） | 0x402504 / 0x4025d0 |
| `+0x64` | char[80] | multipart `boundary=` 值 | 0x4026d0（经 0x402878） |
| `+0xb0` | u32 | `atoi(CONTENT_LENGTH)` | 0x4026d0 |
| `+0xb8` | char[32] | `HTTP_X_SESSION_ID`（/cam.cgi）**或** `HTTP_AUTHORIZATION`（其它路由），两者写同一偏移、后写覆盖前写，`strlen > 0x1f` 则跳过 | 0x4029a8 / 0x402a18 |
| `+0xd8` | u64 | `Range: bytes=START-…` 的 START（`atof` 后截断！） | 0x402a88 |
| `+0xe0` | u64 | Range 的 END | 0x402a88 |
| `+0xe8` | char[] | **URL-decode 后的 `QUERY_STRING`（/cam.cgi）** 或 **`SCRIPT_NAME`（其它路由）**，上限 `0x121`(289) | 0x402504 / 0x4025d0 |

**回复结构体（同样是那 512 B，`recv()` 覆盖后按 +0x10 的「类型」解释）**

| `*(u32*)(r+0x10)` | 语义 | 后续字段 |
|---|---|---|
| `0` | 正文内联 | `len = *(u32*)(r+0x18)`，正文从 `r+0x1c` 起 |
| `1` | 正文在 SysV shm | `len @ r+0x18`，`shmid @ r+0x1c`（`shmat` 后 `FCGI_fwrite`） |
| `3` | **X-LIGHTTPD-send-file** | `path = *(char**)(r+0x18)`，直接 `FCGI_printf(fmt, path)` |
| `4` | shm 正文 + **转 exmem 流** | 同 type 1；函数返回 **1**，调用方据此进入 0x402bc0 |
| 其它 | 错误 | 返回 −1 |

### 19.4 `/dev/exmem` 的 mmap：offset / length 到底从哪来

#### 19.4.1 调用链

```
调度器 ──psm_request(0x4017a0)──> recv 512B
        └─ 若 rsp(0x4014ec) 返回 1（= type 4）──> stream_exmem(0x402bc0)
```

#### 19.4.2 `stream_exmem` 逐段（0x402bc0）

**① 打开 exmem（只读）+ 循环取「描述符」**

```
402be4: mov  w0, #0
402be8: bl   0x401b88               ; open("/dev/exmem", O_RDONLY)
402bec: str  w0, [x29, #0x44]       ; exmem_fd
402bf0: b    0x402de4               ; → 检查 status 后进入循环体
…
402bf4: ldr  x0, [x29, #0x38]       ; 5
402c08: bl   0x4012b8              ; socket(AF_UNIX, SOCK_STREAM, 0) + SO_RCVTIMEO/SNDTIMEO=5s
402c2c: bl   0x4013b4              ; connect() 到 "/tmp/unix_sockstream_psm_cgi"
402c48: bl   0x40269c              ; set_flag(r) → r->[4] = 1（续传标记）
402c7c: bl   send(sock, r, 512, 0)
402ca4: bl   recv(sock, r, 512, 0)
```

**② 从回复里取 base/len —— 这就是全部来源**

```
402cbc: ldr  x0, [x29, #0x18]       ; r
402cc0: add  x0, x0, #0x10          ; r + 0x10
402cc8: ldr  x0, [x0]
402cd0: str  x0, [x29, #0x50]       ; base  = *(u64*)(r+0x10)
402cd8: ldr  w0, [x0, #0x8]         ;        （r+0x10+8 = r+0x18）
402cdc: str  w0, [x29, #0x4c]       ; len   = *(u32*)(r+0x18)
402ce0: mov  w0, #0x80000           ; 单次 mmap 上限 512 KiB
```

**③ 单块映射：offset 被当 mmap(2) 的「文件偏移」用**

```
402d08: mov  w5, #1
402d0c: ldr  w4, [x29, #0x44]       ; fd = exmem_fd
402d10: mov  w3, #1                 ; flags = MAP_SHARED
402d14: mov  w2, #1                 ; prot  = PROT_READ
402d18: mov  x1, x0                 ; len  = min(len, 0x80000)
402d1c: ldr  x0, [x29, #0x50]       ; base
402d20: bl   0x401a98               ; map_exmem(base, len, 1, 1, fd, 1)
402d50: bl   0x400ff0 <FCGI_fwrite> ; 直接写给 HTTP 客户端
402d64: bl   0x401b3c               ; munmap
```

`map_exmem`（0x401a98）内部：

```
401ac4: and  x0, x0, #0xfffffffffffff000   ; page = base & ~0xFFF
401ad4: sub  x0, x1, x0                    ; off  = base & 0xFFF
401ae4: add  x0, x1, x0                    ; len' = len + off
401b00: mov  x0, #0                        ; addr = NULL
401b04: bl   mmap@plt                      ; mmap(NULL, len', PROT_READ, MAP_SHARED, fd, page)
401b20..401b2c: return ptr + off
```

**结论**

* **单位 = 字节**；`base` 不必页对齐（cam.fcgi 自己对齐，返回 `ptr+off`）。
* **上限**：`len` 是 32 位（≤ 4 GiB−1）；单次 mmap ≤ **0x80000 = 512 KiB**；块间 `usleep(20000)`（20 ms）→ 约 **25 MiB/s**。
* **它把 `base` 当作 /dev/exmem 的 `mmap` 文件偏移**（不是 `mmap` 的 addr hint），也就是说**偏移语义由驱动定义**（驱动不在任何 `.ko` 里、编译进内核，见 §13.4）。
* **HTTP 参数进不来**：`base/len` 只有 `recv()` 这一个写入点；`QUERY_STRING` 在 0x402504 里只被 decode 进**发出去的**请求，`r+0x10` 在 send 之前是 `REMOTE_ADDR` 的字符串，不是数字。
* 退出条件：`*(u32*)r == 0xa01e`（`402dcc: cmp w1, #0xa01e`）→ 认为流结束。

> **所以"用 HTTP 读任意物理内存"在这一个二进制里不成立。** 它要么在 **psm** 里成立（psm 把请求参数映射成 `base/len`），要么根本不成立。
> 判定 psm 的具体方法见 19.11。

### 19.5 `X-LIGHTTPD-send-file`：`%s` 的真实来源

响应格式化函数 `rsp()`（0x4014ec）先看 `*(u32*)(r+0x10)`：

```
401508: ldr  w0, [x0]              ; type = *(u32*)(r+0x10)
401510: cmp  w0, #1  ; b.eq 0x401534   ; type 1 → shm
401518: cmp  w0, #1  ; b.lo 0x401600   ; type 0 → inline
401520: cmp  w0, #3  ; b.eq 0x4016a0   ; type 3 → send-file
401528: cmp  w0, #4  ; b.eq 0x4016b8   ; type 4 → shm + 返回 1
401530: b    0x40178c                  ; 其它 → -1
```

**type 3（0x4016a0）**：

```
4016a0: ldr  x0, [x29, #0x30]      ; p = r + 0x10
4016a4: add  x1, x0, #0x8          ; arg = (char*)(r + 0x18)   ← 就是路径
4016a8: adrp x0, 0x403000
4016ac: add  x0, x0, #0x80         ; fmt = 0x403080
4016b0: bl   0x400fc0 <FCGI_printf>
4016b4: b    0x401794              ; return 0
```

即 `FCGI_printf("Content-Type: xml\r\nX-LIGHTTPD-send-file: %s\r\n\r\n", (char*)(r+0x18))`。

* **路径长度上限**：`r+0x18` 到缓冲区末尾 = `0x200−0x18 = 488` 字节（必须 NUL 结尾）。
* **零校验**：没有 `realpath`、没有前缀白名单、没有 `..` 过滤、没有 `access()`。
* **谁写的 `r+0x18`**：只有 `recv()`（0x401854）。cam.fcgi 自己从不往那里写路径。
* ⇒ 在 cam.fcgi 这一层**不可控**；**但它是"psm 说什么就发什么"的放大器**：lighttpd 以 root 打开该路径并整文件回传，
  所以只要 psm 在某个端点里把客户端参数（例如 `/media/gallery/thumbnail?...&path=`、`/lut/file`）回填进 `r+0x18`，
  就是 **root 任意文件读**（`/etc/shadow`、`/dev/exmem`、`/proc/kcore` 之类）。
* **可复现判定（需真机）**：该头会被 lighttpd **吃掉、不回显给客户端**，所以只能从两处观察：
  ```bash
  # ① 客户端侧：本来应该回 XML 的端点，如果 body 变成了文件内容（且没有 Content-Type: text/xml），
  #    说明 psm 回了 type 3 → lighttpd 直接发了文件
  curl -sv 'https://<camera>/media/gallery/thumbnail?path=../../etc/shadow' -H 'X-Session-ID: <id>'
  # ② 相机侧（拿到 shell 后）：看真正被 open 的路径
  strace -f -e trace=openat -p $(pgrep -f cam.fcgi) 2>&1 | grep -v ENOENT
  ```
  判定标准：若 ② 里出现 `openat(AT_FDCWD, "/etc/shadow", O_RDONLY)`，则 **HTTP 参数 → psm → r+0x18 → lighttpd root 读** 成立。

### 19.6 路由表：lighttpd 侧 52 个键 + cam.fcgi 侧 1 个判定

#### 19.6.1 lighttpd 侧（`grep -n '=>' /etc/lighttpd*.conf`）

| 配置 | fastcgi 键 | 说明 |
|---|---|---|
| `/etc/lighttpd.conf`（HTTP:80，**init 脚本默认用这份**） | `/cam.cgi` | 只有 1 个 |
| `/etc/lighttpd_ssl.conf`（HTTPS:443） | `/cam.cgi` | 只有 1 个 |
| `/etc/lighttpd_json_ssl.conf`（HTTPS+JSON） | **52 个**：`/auth`、`/media/gallery/{current-sd,count,info,thumbnail}`、`/media/burst/info`、`/media/image`、`/media/transfer/{count,info,notify}`、`/lut/{info,file,send-prepare,send,abort-send,rename,delete,rearrange}`、`/auto-transfer/get-content-info`、`/preview/{scene-setting,start,stop,pause,resume,seek,get-preview-state}`、`/firmware/{send-prepare,send,abort-send}`、`/remote/{get-setting,set-setting,get-state,camcmd,camctrl,get-lvport,start-stream,stop-stream}`、`/flow/{assist/setSwitch,sdCard/status,device/number,lens/information,record/info,status/setValue,xml/start,xml/control,xml/send,playback/ready,playback/start,playback/ctrl,playback/position}`、`/frame/{start-edit,ctrl-edit}` | **没有 `/cam.cgi`** |

> 这就是"哪个端点活着"的开关：HTTP:80 只有 `/cam.cgi`；`/remote/*`、`/media/*`、`/firmware/*` 这些**只在 psm 用 json_ssl 配置启动 lighttpd 时**才存在。
> 你的观察（`/auth`、`/media/gallery/current-sd` 指向 cam.fcgi）成立，补充：一共 52 个键，且这份配置里**没有** `/cam.cgi`。

#### 19.6.2 cam.fcgi 侧（0x401df4 分支）

```
401e50: strcmp(SCRIPT_NAME, "/media/gallery/info")     → 命中：timeout=10
401e6c: strcmp(SCRIPT_NAME, "/firmware/send")          → 命中：timeout=10
401e98: strcmp(SCRIPT_NAME, "/media/transfer/notify")  → 命中：timeout=15
401eb4: strcmp(SCRIPT_NAME, "/media/transfer/info")    → 命中：timeout=15
       其它 → timeout=5（**不拒绝，全部转发给 psm**）
401ed8: strcmp(REQUEST_METHOD, "GET")  → psm_request(r, t, t, 0)
401f54: strcmp(REQUEST_METHOD, "POST") → 上传循环（19.7）
```

* **`/cam.cgi` 分支**（0x401c40 起）：`GET` → 仅当 `url_decode(QUERY_STRING)` 的前 13 字节 == `"mode=getstate"` 时把
  **超时从 5 s 降到 2 s**（`0x401c84: mov w0,#2`），其余完全一样；`POST` → 先 `content parse`，再进上传循环。
* **`/admin/`、`/live/` 不是路由**（见 19.8）：它们只做 `strstr(Referer, …)`。
* 对于非 `/cam.cgi` 路由，**`QUERY_STRING` 不会被解析**（0x4025d0 放的是 `SCRIPT_NAME`）——
  所以 JSON API 的参数只能走 **POST body**，GET 只带路径本身。

### 19.7 POST / 上传路径（`/firmware/send` 就在这条线上）

#### 19.7.1 先解析 `CONTENT_LENGTH` + `boundary`（0x4026d0 / 0x402878）

```
402750: ldr  x0, [x29, #0x78]      ; CONTENT_LENGTH
402754: bl   atoi
402760: str  w1, [x0]              ; *out_len = n
402774: str  w1, [x0, #0xb0]       ; struct->[0xb0] = n
402784: bl   0x402878              ; parse_boundary(CONTENT_TYPE, buf80)
40278c: add  x0, x0, #0x64
402794: bl   strcpy                ; struct->[0x64] = boundary
```

`parse_boundary`（0x402878）：

```
4028ac: strstr(CONTENT_TYPE, "boundary=")   ; 无 → -1
4028d8: p += 9
4028e4: out[0]=out[1]='-'; out += 2         ; 先写 "--"
402910: ldrb w0,[p]; cmp w0,#0x22           ; 以 '"' 开头？
402920: p++                                  ;   是 → 跳过引号
402930: strlen(p) > 0x47 → -1
402940: strlen(p) - 1 → n
402958: strncpy(out, p, n)                   ;   ← 见 19.9 缺陷 ①
402978: 否则（非引号）：strlen(p) > 0x46 → -1 ; strcpy(out, p)
```

#### 19.7.2 分块上传：HTTP body → psm 分配的 SysV shm

`read_chunk`（0x402214，/cam.cgi 用；0x40238c 是同一函数的媒体版）

```
402284: mov  w0, #0x601e      ; 魔术 0x601e（媒体版是 0xa01f）
4022a0: mov  x1, #0x113       ; 只拷贝 0x113 = 275 字节的 url_decoded 串
4022ac: bl   memcpy           ;   subreq[0xe8..] = req[0xe8..]
4022c0: bl   0x4017a0          ; psm_request(subreq, 5, 5, flags=1)
4022e4: ldr  w0, [x29, #0x54]  ;   subreq+0x1c = shmid
4022e8: bl   shmat
402304: min(*(u32*)(subreq+0x18), remaining) ; 本次可读字节数
402334: bl   FCGI_fread        ; 从 HTTP body 读进共享内存！
40233c: bl   FCGI_ferror
402368: *progress += n
402374: bl   shmdt
```

* **服务器不校验 body 内容/格式**：`/firmware/send` 与 `/media/gallery/info` 走同一段代码，差别只有 **socket 超时（10 s）** 和
  「psm 拿到的是 `SCRIPT_NAME`」。
* 每次最多 `min(shm_len, remaining)` 字节；`shm_len` 与 `shmid` 都由 psm 决定。
* 锁：`{"/tmp/camcgi1.lock","/tmp/camcgi2.lock"}`（`.data @0x414140`），`open(O_WRONLY|O_CREAT, 0666)` + `flock(LOCK_EX)`，
  所以**并发上传最多 2 路**；这两个锁文件是 **0666** 创建的。

```
401a04: mov w2, #0x1b6      ; mode 0666
401a08: mov w1, #0x41       ; O_WRONLY|O_CREAT
401a0c: bl  open
401a20: mov w1, #0x6        ; LOCK_EX
401a28: bl  flock
```

#### 19.7.3 POST 循环（两条分支对 type 4 的处理不同）

```
; /cam.cgi POST（0x401d70）
progress < total ? psm_request(buf2, 2, 2, 1) : psm_request(buf2, 2, 2, 0)
if (ret == 0) continue;  否则 → 打印错误（**type 4 的 ret=1 被当错误**）
; 媒体/固件 POST（0x402050 / 0x402088）
if (ret == 1) → 0x402bc0(buf2)   ; ← 允许「先回一小段 JSON/XML 头，再转 exmem 流」
```

### 19.8 认证：**cam.fcgi 自己不做任何认证**；那个 Referer 检查是死代码

三个**零引用**函数（全量 `bl`/`b` 目标统计 + 指针扫描，二者都为空）：

| 地址 | 猜测功能 | 引用数 |
|---|---|---|
| `0x401150` | **check_origin**：`REMOTE_ADDR=="127.0.0.1"` 直接放行；否则要求 `Referer` 以 `http://<SERVER_NAME>[:<SERVER_PORT>]/` 开头且含 `/admin/` 或 `/live/`；否则打印 400 并返回 −1 | **0** |
| `0x401394` | 打印 `HTTP/1.1 200 OK\r\nConnection: close…` | **0** |
| `0x4014b4` | 未用的 shm 包装 | **0** |

`check_origin` 全文（0x401150）：

```
4011a4: "127.0.0.1"; strcmp(REMOTE_ADDR, "127.0.0.1")
4011c0: mov w0,#0 ; b 0x4012b0        ;  相等 → return 0（放行）
4011f8: atoi(SERVER_PORT)
401200: cmp w0, #0x50                  ; ==80 ?
401208: sprintf(buf, "http://%s/", SERVER_NAME)        ;  是
401220: sprintf(buf, "http://%s:%s/", SERVER_NAME, SERVER_PORT)
401250: strncmp(Referer, buf, strlen(buf)) != 0 → 400
40126c: strstr(Referer, "/admin/")  → 放行
401288: strstr(Referer, "/live/")   → 放行
4012a0: FCGI_printf("HTTP/1.1 400 Bad Request\r\n\r\n") ; 失败
```

结论：

1. **它从未被调用** ⇒ cam.fcgi 对请求**不做任何来源/会话校验**。
2. 即便启用，`expect` 是拿**攻击者可控的 `SERVER_NAME`**（= Host 头）拼的 ⇒ 任何非浏览器客户端只要 `Host: x` + `Referer: http://x/admin/`
   就能过（对浏览器发起的跨站请求仍有一定拦截力，因为 Host/Referer 由浏览器填）——而 curl 这类客户端本来就不需要过它。
   这是"写了但写错、而且没接上"的典型。
3. 真正的鉴权只在 **psm**：cam.fcgi 把 `X-Session-ID`（/cam.cgi）或 `Authorization`（其它路由）**原样**塞进请求 `+0xb8`，
   上限 31 字节，超过就**静默丢掉**（不报错）——即"长 token 会被当成没带 token"。
4. 所有错误响应都是 **HTTP 200 + `<camrply><result>err_*</result></camrply>`**（XML 配置）或
   `{"Header":{"ResponseCode":400,…}}`（JSON 配置）——状态码永远 200，扫描器/中间设备看不出来。

### 19.9 缺陷清单（按可利用性排序）

| # | 位置 | 问题 | 影响 | 等级 |
|---|---|---|---|---|
| ① | `0x402940` `parse_boundary` | `Content-Type: multipart/form-data; boundary="` → `strlen(p)==0` → `strncpy(out, p, (size_t)-1)` **下溢**，`strncpy` 会补零到 2⁶⁴ 字节 | **FastCGI 进程立刻崩溃**（lighttpd `min-procs=1/max-procs=2` 会重启），单个请求可反复打 → 上传接口 DoS | 【V】（反汇编确定） |
| ② | `0x4018cc` `url_decode` | 无目标上限；调用方只查 `QUERY_STRING ≤ 0x121(289)`，而目标是 `r+0xe8`（512−0xe8=280 字节）⇒ **最多越界 10 字节** | 越界落进同栈帧的 `frame+0x210`（POST 转发缓冲），随后被 `memcpy` 覆盖 ⇒ 未发现可控影响 | 【V】/【P 影响】 |
| ③ | `0x402a88` `parse_range` | `atof()` 解析 `Range` 并 `fcvtzu` 成 u64，负数/超范围未校验 | 传给 psm 的 range 可能是 0 或巨大值；只影响 psm 的读文件逻辑 | 【V】 |
| ④ | `0x401150` `check_origin` | 死代码 + `SERVER_NAME`(Host) 自证 | 无实际影响（未被调用），但说明**设计上曾有 CSRF 检查** | 【V】 |
| ⑤ | `0x401a0c` | 锁文件 `0666` 创建 | 任何进程可抢锁 → 卡住上传（本地 DoS） | 【V】 |

### 19.10 那么"能用 HTTP 读任意物理内存"吗？

**在当前证据下：cam.fcgi 层面不能。** 严格表述：

1. `base/len` 的唯一来源是 psm 的 512 字节回复（`r+0x10`/`r+0x18`），cam.fcgi **没有任何**把它们和 HTTP 参数关联的代码；
2. 触发条件也由 psm 决定（回复 type=4 才进 0x402bc0）；
3. 因此这个问题**必须去 psm 里回答**，而且只需要看 psm 里 `send()` 之前对那 512 字节的处理。

**下一步在 psm 里的三个精确检查点**（`/mnt/rfs2/usr/pvc/bin/psm`，692,064 B，stripped）：

* 找 `connect()` 到 `/tmp/unix_sockstream_psm_cgi` 的线程/函数（字符串 `0x...` 直读即可定位），看它 `send()` 的缓冲区里
  `+0x10`（`REMOTE_ADDR` 字符串）之后如何被覆盖成数字偏移；
* 搜 psm 里的常量 `0xa01e`（流式回复标记）与 `0x6000/0xa01a/0x601e/0xa01f`（请求魔术），这些是协议的状态机入口；
* 搜 `mode=` 相关分支（`mode=getstate`、`mode=camctrl`、`mode=setsetting`）里是否有 `atoi/atol/strtoul` 的结果直接写进回复的 `+0x10`；
* 若是，则构造 `?mode=...&value=<offset>` 类请求即可把 `base` 推到任意偏移 —— **那时"HTTP 读任意物理内存"才成立**。

**"能写 ICC 吗？"** —— cam.fcgi 完全不能：无 `/dev/icc` 字符串、无 `shmget`、无 ioctl、唯一的 `open` 是只读 exmem。
ICC 只出现在 `nwa`/`dfs`/`psm`/`link` 里（见 §11.2 的 `/dev/icc0..15` 0666）。

### 19.11 复现命令（本节全部证据）

```bash
# 反汇编 + 定位字符串
objdump -d --triple=aarch64-linux-gnu /tmp/lumix_fs/rfs1/etc/www/cam.fcgi > /tmp/cam_full.asm
python3 - <<'PY'
d=open('/tmp/lumix_fs/rfs1/etc/www/cam.fcgi','rb').read()
for va in (0x403080,0x4030e0,0x403100,0x403128,0x403140,0x403158):
    i=va-0x400000; print(hex(va), d[i:d.index(b'\0',i)])
PY

# 函数引用统计（验证 check_origin 是死代码）
python3 - <<'PY'
import re
from collections import Counter
c=Counter(); ins=[]
for ln in open('/tmp/cam_full.asm'):
    m=re.match(r'\s+([0-9a-f]+):\s+[0-9a-f ]+\t(\S+)\s*(\S*)',ln)
    if m: ins.append((m.group(2),m.group(3)))
for mn,o in ins:
    if mn in ('bl','b') and o.startswith('0x'): c[int(o,16)]+=1
for a in (0x401150,0x401394,0x4014b4,0x402bc0,0x4014ec):
    print(hex(a), c.get(a,0))
PY

# 关键片段
sed -n '/402cbc:/,/402d68:/p' /tmp/cam_full.asm     # base/len + mmap 参数
sed -n '/4016a0:/,/4016b8:/p' /tmp/cam_full.asm     # type 3 → X-LIGHTTPD-send-file
sed -n '/402910:/,/402958:/p' /tmp/cam_full.asm     # boundary 下溢
sed -n '/4011a4:/,/4012b0:/p' /tmp/cam_full.asm     # 死掉的 check_origin
```

**与既有的关系**：本节取代 §11.1 里对 cam.fcgi 的粗描（`open_exmem`/`X-LIGHTTPD-send-file` 两句仍然成立，但当时把
`%s` 的"可达性"标成【P】——现在可以更进一步：**数据源确定是 psm 回复**，能否被客户端影响只剩 psm 一个问题）。
`docs/42`（HTTP API 端点表）与本节的 52 个 fastcgi 键可以互补：`docs/42` 是**协议文档**，本节是**代码里实际的路由键**。
