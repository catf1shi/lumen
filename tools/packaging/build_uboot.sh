#!/usr/bin/env bash
# build_uboot.sh —— 用官方 GPL 树在本机编译 S5M2 的 u-boot（可重复）
#
# 用法：bash tools/build_uboot.sh [工作目录]
#   工作目录默认 $TMPDIR/uboot-build 或 /tmp/uboot-build
#
# 依赖（Debian 12 实测）：
#   sudo apt-get install -y gcc-aarch64-linux-gnu bison flex libssl-dev swig python3-dev bc
#
# 实测结论（2026-11-27，Debian 12 / GCC 12.2.0 / x86_64 宿主）：
#   ✅ 编译通过，产物 u-boot.bin = 306,631 B，u-boot = ELF 64-bit ARM aarch64
#   ⚠️ 三个坑见下方注释，均已在本脚本内自动处理
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_TGZ="$REPO/firmware/ospo/u-boot-v2019.07.tar.gz"
WORK="${1:-${TMPDIR:-/tmp}/uboot-build}"
UB="$WORK/u-boot"

# 交叉编译器：CONFIG_ARM=y 但 SoC 同时 select CONFIG_ARM64=y，
# 实际是 aarch64 构建。用 arm-linux-gnueabihf- 会在这里就报架构错。
CROSS=aarch64-linux-gnu-
command -v "${CROSS}gcc" >/dev/null || {
  echo "缺交叉编译器：sudo apt-get install -y gcc-aarch64-linux-gnu bison flex libssl-dev swig python3-dev bc" >&2
  exit 1
}

[ -f "$SRC_TGZ" ] || { echo "找不到 $SRC_TGZ" >&2; exit 1; }

mkdir -p "$WORK"
if [ ! -d "$UB" ]; then
  echo "== 解包 =="
  tar -xzf "$SRC_TGZ" -C "$WORK"
fi

cd "$UB"

# 坑 1：厂商改过的 GNUmakefile 用 PVCPF_* 组装 defconfig 名，
#        缺变量直接报 "GNUmakefile:17: recipe commences before first target."
export PVCPF_MTYPE=pvc04v
export PVCPF_SUBMODEL=MC8223X
export PVCPF_HW_VERSION=
export PVCPF_LINARO_CROSS_COMPILE="$CROSS"

# 坑 2：GCC>=10 默认 -fno-common，自带 dtc 会 "multiple definition of yylloc"。
#        必须用 += 追加，不能用 := 覆盖 —— 否则会盖掉 -I$(src)/libfdt，
#        接着报 "libfdt_env.h: No such file or directory"。
if ! grep -q "HOSTCFLAGS_dtc-parser.tab.o += -fcommon" scripts/dtc/Makefile; then
  printf 'HOSTCFLAGS_dtc-lexer.lex.o += -fcommon\nHOSTCFLAGS_dtc-parser.tab.o += -fcommon\n' \
    >> scripts/dtc/Makefile
fi

echo "== defconfig =="
make -f Makefile pvc04v_MC8223X_defconfig

# 坑 3：构建设置 CONFIG_BOOTDELAY=-2（无 console）、BOOTCOMMAND 编译期写死，
#        所以我们编出来的镜像**不能**通过 env 做任何事；要改行为只能改源码 + 重签名。
echo "== build =="
make -f Makefile ARCH=arm CROSS_COMPILE="$CROSS" -j"$(nproc)"

echo
echo "== 产物 =="
ls -l u-boot u-boot.bin u-boot-dtb.bin u-boot.sym
file u-boot | cut -c1-100
python3 - "$PWD" <<'PY'
import os, sys
p = sys.argv[1]
b = os.path.getsize(os.path.join(p, "u-boot.bin"))
print("u-boot.bin = %d B；loader1 分区 = 131072 B；差 %+d B (%.1f%%)"
      % (b, b - 131072, (b - 131072) / 131072 * 100))
print("⇒ 若 loader1 就是这份 u-boot 的载体，它必然是压缩载荷（见 docs/25 §五）")
PY
