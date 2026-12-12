# 47 · rfs1 启动链还原 —— 以及「为什么不能从 SD 启动」

> 建立日期：2026-11-29　|　证据等级：**A**（从完整 rfs1 镜像解出全部脚本）
> 镜像：`artifacts/ram/rfs1.image`（3,541,669 B，三重校验）· 工具：`tools/rfs1_image.py`

---

## 一、启动链（完整）

```
kernel  (bootargs: rdinit=/sbin/finit root=/dev/mtdblock0
         slram=slram0,0x4012A0000,+0x400000,slram1,0x4016A0000,+0x2060000
         nr_cpu=1 nokaslr loglevel=0 console=null)
   ↓
/sbin/finit                     ← 10 KB 自研 init（ELF aarch64 stripped）
   ├─ mount /proc /sys /dev/pts /tmp /var/run /run /mnt /var/volatile
   ├─ 加载 /etc/early-modules
   ├─ execl("/bin/sh", "/etc/init.d/rc.local")
   ├─ 日志 /tmp/log，控制 /dev/initctl，串口 /dev/ttyUSI1
   └─ 环境串 UA_USE_OLD_P2_VERSION
   ↓
/etc/init.d/rc.local            ← 遍历 /etc/init.d/S??*
   ├─ S02-mount     mount proc/sys + `mount -a`(fstab) + tmpfs 覆盖 /usr/pvc/etc
   ├─ S03-modules   按 /etc/*-modules 加载 .ko
   └─ S10-ifup      起网络（wpa_supplicant / udhcpc）
```

**`S??` 只有 3 个**。其余 46 个脚本（`netstart`/`wifidevstart`/`usbdevicestart`…）
由这三个或运行时按需调用，不参与开机顺序。

## 二、`/etc/fstab` 只有 tmpfs

```
tmpfs /tmp       tmpfs defaults 0 0
none  /dev/pts   devpts defaults 0 0
tmpfs /dev/shm   tmpfs defaults,mode=0777 0 0
tmpfs /dev/bus   tmpfs defaults,mode=0777 0 0
tmpfs /run       tmpfs defaults,mode=0755 0 0
```

**没有 SD 卡条目。**

## 三、结论：rfs1 不碰 SD 卡

| 问题 | 答案 |
|---|---|
| 启动时会挂 SD 卡吗 | **不会**（fstab 无、S02-mount 无）|
| 启动时会执行卡上的东西吗 | **不会**（rc.local 只遍历 `/etc/init.d/S??*`）|
| 主程序由 rfs1 启动吗 | **不是**（rfs1 里没有任何启动 `psm`/UI 的脚本）|

⇒ SD 卡完全由**主程序（rfs2 里的 `psm`/`ua*`）**自己挂载和使用。

⇒ 「从 SD 卡自动执行代码」在 S5M2 上必须改 **u-boot 或内核**（都在 flash `0x08xxxxxx`，
`0x75` 的 `0x4_00000000–0x5_FFFFFFFF` 窗口**够不到**），或者改主程序行为。

## 四、附带确认：`ua` 是 USB 设备守护进程，不是主程序

```sh
# /etc/init.d/usbdevicestart
cd /usr/pvc/bin ; export LD_LIBRARY_PATH=/usr/pvc/lib
ua $1 $2"0100" $3 "$6" "$5" $4 $7 ...
# /etc/init.d/usbdevicestop
pkill -x ua ; pkill -x ua_p2
```

⇒ 服务模式的 `04DA:2370` 接口很可能就是 `ua`/`ua_p2` 提供的。

## 五、副产品

| 文件 | 说明 |
|---|---|
| `artifacts/rfs1/_etc_inittab` | `fini::sysinit:/sbin/finit` |
| `artifacts/rfs1/_etc_init.d_rcS` | sysvinit 的 rcS |
| `artifacts/rfs1/_etc_init.d_rc.local` | 遍历 S??* |
| `artifacts/rfs1/_etc_init.d_S02-mount` | 挂载脚本全文 |
| `artifacts/rfs1/_usr_libexec_dhcpcd-hooks_0{1-test,2-dump}` | dhcpcd 标准 hook（与固件无关）|
