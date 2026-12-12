#!/usr/bin/env python3
"""固件反编译前端（Ghidra headless 封装）。

背景：S5M2 的 `program` 组件解密后是**裸镜像**（RTOS @ 0x4_0F926000），
rfs1/rfs2 里则是标准 AArch64 ELF。两种都能进 Ghidra 反编译，但入口不同：
  * ELF      → 直接 `-import`，动态符号、段信息都在；
  * 裸二进制 → 先用 research/analysis/tools/raw2elf.py 包一个 PT_LOAD，基址写真实
               加载地址，`adrp/bl` 立即数才会落回物理地址空间。

本脚本把「取镜像 → 包 ELF → 建工程 → 反编译 / 查交叉引用」串成一条命令。

依赖（版本要匹配）：
  * Ghidra **11.4.2**（12.x 的公开包不再带 macOS 原生反编译器，
    会报 "Could not find decompiler executable"）
  * JDK 21（`brew install openjdk@21`）

用法：
    # 一次性：导入并分析（psm 约 1 分钟，RTOS 约 1 分钟）
    python3 tools/re/decompile.py import psm
    python3 tools/re/decompile.py import rtos

    # 反编译指定地址（地址会解析到所在函数）
    python3 tools/re/decompile.py decompile psm 0x42bfa8 0x427010
    python3 tools/re/decompile.py decompile rtos 0x40f926000

    # 整个程序导出成 C（psm：1739 个函数 / 7.7 MB）
    python3 tools/re/decompile.py all psm

    # 谁引用了这个地址（表 / 字符串 / 函数）
    python3 tools/re/decompile.py xrefs rtos 0x40fa53ca0

产物默认落在 work/ghidra/ 下（整目录已 gitignore，不入库）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research" / "analysis" / "tools"))
import raw2elf  # noqa: E402

GHIDRA_CANDIDATES = [
    Path.home() / "tools" / "ghidra_11.4.2_PUBLIC",
    Path("/opt/homebrew/opt/ghidra"),
    Path("/usr/local/opt/ghidra"),
]
JAVA_CANDIDATES = [
    "/opt/homebrew/opt/openjdk@21",
    "/opt/homebrew/opt/openjdk",
]

WORK = ROOT / "work" / "ghidra"
PROJ = WORK / "proj_fw"

# target -> (kind, source, base, outname, slice)
#   kind:  "elf" 直接导入；"raw" 先包 ELF
#   slice: 从源文件里取 (起始偏移, 长度)，None = 整个文件
TARGETS = {
    # 用户态：格式门控 / 菜单 / 录制档位都在 psm
    "psm": ("elf", ROOT / "research" / "artifacts" / "rfs2" / "bin" / "psm", None, "psm", None),
    "picm": ("elf", ROOT / "research" / "artifacts" / "rfs2" / "bin" / "picm", None, "picm", None),
    "ptpip": ("elf", ROOT / "research" / "artifacts" / "rfs2" / "bin" / "ptpip", None, "ptpip", None),
    "usbd": ("elf", ROOT / "research" / "artifacts" / "rfs2" / "bin" / "usbd", None, "usbd", None),
    # S9：psm 在 rfs2 的 /usr/pvc/bin（rfs1 里只是指向它的软链）
    "psm_s9": ("elf", ROOT / "work" / "s9_v21" / "rfs2_root" / "usr" / "pvc" / "bin" / "psm",
               None, "psm_s9", None),
    # S1M2E：路径先按 S9 的惯例找，解出来后如果不同就改这里
    "psm_s1m2e": ("elf", ROOT / "work" / "s1m2e" / "rfs2_root" / "usr" / "pvc" / "bin" / "psm",
                  None, "psm_s1m2e", None),
    # 裸机：RTOS 主镜像（program 组件 +0x200，基址/长度都取存储表第 0 项）
    # base=None 表示"从存储表读"，不要写死 —— S1M2E 的基址就不是 0x4_0F926000
    "rtos": ("raw", None, None, "rtos.elf", None),
    "rtos_s9": ("raw", None, None, "rtos_s9.elf", None),
    "rtos_s1m2e": ("raw", None, None, "rtos_s1m2e.elf", None),
    # 裸机：解压后的内核 Image（GPL 源码可查，一般不用反编译）
    "kernel": ("raw", ROOT / "work" / "dec" / "kernel_raw.bin", 0x4_03700000,
               "kernel.elf", None),
}


def find_ghidra(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("GHIDRA_HOME")
    if env:
        return Path(env)
    for c in GHIDRA_CANDIDATES:
        if (c / "support" / "analyzeHeadless").exists():
            return c
    sys.exit("找不到 Ghidra：设 GHIDRA_HOME 指向 11.4.2 的安装目录")


def find_java() -> str:
    if os.environ.get("JAVA_HOME"):
        return os.environ["JAVA_HOME"]
    for c in JAVA_CANDIDATES:
        if Path(c, "bin", "java").exists():
            return c
    sys.exit("找不到 JDK 21：brew install openjdk@21，或设 JAVA_HOME")


RTOS_TARGETS = ("rtos", "rtos_s9", "rtos_s1m2e")
PROGRAM_ENV = {"rtos": "FW_PROGRAM", "rtos_s9": "FW_PROGRAM_S9",
               "rtos_s1m2e": "FW_PROGRAM_S1M2E"}
PROGRAM_DEFAULTS = {
    "rtos": ["work/dec_v37/05_program_head.bin", "work/dec_x/all/05_program.bin"],
    "rtos_s9": ["work/s9_v21/program_head.bin", "work/s9_v21/program.bin"],
    "rtos_s1m2e": ["work/s1m2e/program_head.bin", "work/s1m2e/program.bin"],
}


def program_path(target: str) -> Path:
    """解密后的 `program` 组件路径：机型对应的环境变量优先。"""
    env = os.environ.get(PROGRAM_ENV.get(target, "FW_PROGRAM"))
    if env:
        return Path(env)
    for c in PROGRAM_DEFAULTS.get(target, []):
        p = ROOT / c
        if p.exists():
            return p
    sys.exit(f"找不到 {target} 的 program 组件：设 {PROGRAM_ENV.get(target, 'FW_PROGRAM')}=path/to/program.bin")


def prepare(target: str) -> Path:
    """返回可直接交给 Ghidra 的文件路径（必要时生成包裹 ELF）。"""
    if target not in TARGETS:
        # 允许直接给一个 ELF 路径
        p = Path(target)
        if p.is_file():
            return p
        sys.exit(f"未知目标 {target}；可选：{', '.join(TARGETS)}，或给一个 ELF 路径")

    kind, src, base, outname, sl = TARGETS[target]

    if kind == "elf":
        if not src.exists():
            sys.exit(f"镜像不存在：{src}")
        # 复制成 <outname>.elf：Ghidra 用文件名当程序名，
        # 否则 S5M2 和 S9 的 psm 会撞名（都叫 psm）互相覆盖
        dst = WORK / outname / f"{outname}.elf"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return dst

    out = WORK / outname
    WORK.mkdir(parents=True, exist_ok=True)

    if target in RTOS_TARGETS:
        prog = program_path(target)
        blob = prog.read_bytes()
        if len(blob) < 0x200:
            sys.exit(f"{prog} 太短，不像 program 组件")
        # 存储表 [0]：+0x00 = DRAM 目标地址，+0x14 = 扇区数；RTOS 从 +0x200 开始
        base = int.from_bytes(blob[0x00:0x08], "little")
        cnt = int.from_bytes(blob[0x14:0x18], "little")
        if base < 0x400000000 or base > 0x600000000:
            sys.exit(f"{prog} 的存储表首地址不像 DRAM（{base:#x}），是不是没解对？")
        blob = blob[0x200:0x200 + cnt * 512]
        print(f"RTOS 取自 {prog}：{cnt} 扇区 = {len(blob):,} B @ {base:#x}")
    else:
        if not src.exists():
            sys.exit(f"镜像不存在：{src}")
        blob = src.read_bytes()
        if sl is not None:
            start, length = sl
            blob = blob[start:start + length]

    out.write_bytes(raw2elf.build(blob, base))
    print(f"包裹 {target}: {len(blob):,} B @ {base:#x} -> {out}")
    return out


def run_headless(args: list[str], ghidra: Path, java: str) -> int:
    env = dict(os.environ, JAVA_HOME=java)
    cmd = [str(ghidra / "support" / "analyzeHeadless"), str(PROJ), "fw"] + args
    print("+ " + " ".join(cmd))
    return subprocess.call(cmd, env=env, cwd=ROOT)


def analyse(target: str) -> None:
    ghidra, java = find_ghidra(None), find_java()
    img = prepare(target)
    PROJ.mkdir(parents=True, exist_ok=True)
    run_headless(["-import", str(img), "-overwrite"], ghidra, java)


def scripted(target: str, script_args: list[str]) -> None:
    ghidra, java = find_ghidra(None), find_java()
    img = prepare(target)
    if not (PROJ / "fw.rep").exists():
        sys.exit(f"工程里还没有 {target}：先跑 `decompile.py import {target}`")
    run_headless(
        ["-process", img.name, "-noanalysis",
         "-scriptPath", str(ROOT / "tools" / "re" / "ghidra"),
         "-postScript"] + script_args,
        ghidra, java,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("import", help="导入并全量分析")
    s.add_argument("target")

    s = sub.add_parser("decompile", help="反编译指定地址所在的函数")
    s.add_argument("target")
    s.add_argument("addr", nargs="+", help="地址，如 0x42bfa8")

    s = sub.add_parser("all", help="导出全部函数为 C")
    s.add_argument("target")
    s.add_argument("--out", default=str(WORK / "out_all"))

    s = sub.add_parser("xrefs", help="查谁引用了某地址")
    s.add_argument("target")
    s.add_argument("addr", nargs="+")

    args = ap.parse_args(argv)

    if args.cmd == "import":
        analyse(args.target)
    elif args.cmd == "decompile":
        out = WORK / f"out_{args.target}"
        out.mkdir(parents=True, exist_ok=True)
        scripted(args.target, ["DecompileAt.java", str(out)] + args.addr)
        print(f"\n输出目录：{out}")
    elif args.cmd == "all":
        Path(args.out).mkdir(parents=True, exist_ok=True)
        scripted(args.target, ["DecompileAt.java", args.out, "@all"])
        print(f"\n输出目录：{args.out}")
    elif args.cmd == "xrefs":
        scripted(args.target, ["XrefsTo.java"] + args.addr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
