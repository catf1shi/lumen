#!/usr/bin/env python3
"""离线候选密钥遍历比对：用 RAM 明文镜像里的候选窗口去试解升级包分区，
   以「包内 h1（明文 SHA-256）」为最终判据。

设计前提（来自 2026-11-21 外部报告 + 本仓库复算）：
  - 载荷加密：单密钥 + 每分区 IV = 分区目录 aux16 字段（DC-S5 已由 41 项 h1 全命中确认）
  - 密钥不在升级包内，而是在主核明文镜像（RAM 转储）里以常量形式存在
  - 每个加密分区的 h1 = 明文内容哈希，构成零成本的强判据

本工具实现那段流水线的后一半：
    候选窗口（来自明文镜像） -> 单分区结构预筛 -> 全分区 h1 校验 -> 报告

⚠️ 迁到 DC-S5M2 时注意（见 docs/22）：
  - S5M2 包里**没有** dtb / rootfs* 命名的分区，S5 上那套预筛签名不一定可用；
    预筛不中会让**正确的密钥**被静默丢掉 → 必要时用 `--no-prefilter`（慢，但无假设）。
  - 加密模式未在 S5M2 上确认过，`--mode cbc,ctr` 两种都试。

不联网、不接触设备；找到的密钥只打印到 stdout，绝不写入文件。

用法：
    # 全量：4 字节步进、16/24/32 三种窗长、8 进程
    python3 tools/key_sweep.py --upd S5___V29.bin --image program_0x86280000.bin \
        --step 4 --lengths 16,24,32 --jobs 8

    # S5M2：模式两种都试、不用结构预筛（无 dtb/rootfs 分区可依赖时）
    python3 tools/key_sweep.py --upd S5m2_V37.bin --image ram.bin \
        --mode cbc,ctr --no-prefilter --targets postboot5_r

    # 只探某几个分区 / 先看会拿哪些分区当判据
    python3 tools/key_sweep.py --upd S5___V29.bin --image ram.bin --targets dtb,rootfs1
    python3 tools/key_sweep.py --upd S5___V29.bin --list-targets

    # 自检：合成假包 + 假镜像，验证 解析/IV/预筛/h1 校验 全链路
    python3 tools/key_sweep.py --selftest

性能参考（单核 cryptography）：约 6.9 万候选/秒；7.7M 候选 ≈ 112 s 单核、8 进程 ≈ 15-20 s。
S5M2 的 program 是 46.9 MB（S5 的 1.5 倍），候选数按 46.9M/4 ≈ 11.7M 起算。
依赖：cryptography（pip install cryptography）；其余为标准库。
"""
import argparse
import hashlib
import os
import struct
import sys
import time

from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging.upd_oracle import find_table, parse_entries, annotate  # noqa: E402

try:  # 优先 cryptography（快）；没有则退回纯标准库 aes_pure（慢，但零依赖可跑）
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    BACKEND = "cryptography"
except Exception:  # noqa: BLE001
    from tools.packaging import aes_pure

    BACKEND = "aes_pure(纯 Python)"

# 各「族」的结构签名。命中概率都在 2^-24 ~ 2^-32 量级，只用于预筛，最终判据是 h1。
MAGIC = {
    "squashfs": (b"hsqs",),
    "dtb": (b"\xd0\x0d\xfe\xed",),
    "compressed": (
        b"\x1f\x8b",              # gzip
        b"\xfd7zXZ\x00",          # xz
        b"\x28\xb5\x2f\xfd",      # zstd
        b"\x04\x22\x4d\x18",      # lz4 frame
        b"\x02\x21\x4c\x18",      # lz4 legacy
        b"BZh",                   # bzip2
        b"7z\xbc\xaf\x27\x1c",    # 7z
        b"\x5d\x00\x00",          # lzma alone
        b"\x27\x05\x19\x56",      # uImage
    ),
}
ARM_VECTOR_HEADS = (0xE59FF070, 0xE59FF0D8)   # ldr pc,[pc,#imm]

_STATE = {}


# ---------------------------------------------------------------- 判据分区选择
DATA_PREFIXES = ("eep", "history", "music", "osddata", "pzm", "usbcharge", "grid",
                 "lut", "wifi", "xtk", "kizu", "menu", "mbr", "dsh")


def name_family(name):
    """按名字猜明文形态，只用于「挑哪个分区做结构预筛」。

    data 族 = 明文是参数/表/媒体数据，**没有魔数可认**，不能当预筛（否则误杀正确密钥）。
    """
    n = name.lower()
    if n.startswith("rootfs"):
        return "squashfs"
    if n.startswith("dtb"):
        return "dtb"
    if n.startswith("compress") or n.startswith("cmp"):
        return "compressed"
    if n.startswith(DATA_PREFIXES):
        return "data"
    return "arm"


def probe_ok(family, probe):
    """结构预筛：命中概率 2^-24 ~ 2^-32 级别。

    支持的签名（跨机型通用，避免 S5M2 上「预筛不中→正确密钥被丢」的假阴性）：
      squashfs  hsqs              dtb      D00DFEED
      compressed gzip/xz/zstd/lz4/bzip2/7z/lzma/uImage 头
      arm       32 位向量表（ldr pc / 连续 b）、AArch64 向量表（连续 b）、
                arm64 Image 头（"ARM\\x64" @0x38）、Thumb push 序言
    """
    if family in MAGIC:
        return any(probe.startswith(m) for m in MAGIC[family])
    if len(probe) < 16:
        return False
    w = struct.unpack_from("<4I", probe, 0)
    if w[0] in ARM_VECTOR_HEADS:
        return True
    if all((x >> 24) == 0xEA for x in w):                 # ARM: 连续 4 条 b
        return True
    if all((x >> 26) == 0x05 for x in w):                 # AArch64: 连续 4 条 b
        return True
    if len(probe) >= 0x3C and probe[0x38:0x3C] == b"ARM\x64":   # arm64 Image 头
        return True
    if (w[0] & 0xFF00) == 0xB500 or (w[0] & 0xFFFF) == 0xE92D:  # Thumb push {..,lr}
        return True
    return False


def pick_targets(entries, wanted=None, by_size=False):
    """判据分区的顺序。

    - by_size=True（`--no-prefilter` 用）：按大小升序 —— 第一个分区决定每个候选的成本，
      所以 S5M2 上会先撞到 512 B 的 eep_act_a，而不是 46.9 MB 的 program。
    - 默认：按「签名族优先级 + 大小」排 —— 只是给预筛挑一个**可能**有魔数的分区，
      属于启发式；签名与真实明文不符时会误杀正确密钥，必要时用 --no-prefilter。
    """
    cand = [e for e in entries if e["flags"] == 3 and e["size"] > 0]
    if wanted:
        want = {w.strip() for w in wanted.split(",") if w.strip()}
        cand = [e for e in cand if e["name"] in want]
        if not cand:
            raise SystemExit(f"--targets 指定的分区不在加密分区里：{sorted(want)}")
    if by_size:
        return sorted(cand, key=lambda e: e["size"])
    order = {"dtb": 0, "squashfs": 1, "compressed": 2, "arm": 3, "data": 4}
    return sorted(cand, key=lambda e: (order[name_family(e["name"])], e["size"]))


def meta_of(e):
    return dict(name=e["name"], off=e["off"], size=e["size"], h1=e["h1"],
                aux=bytes.fromhex(e["aux16"]), family=name_family(e["name"]))


# ---------------------------------------------------------------- 单 key 判定
def _decrypt(mode, key, iv, data, rounds=None):
    if mode not in ("cbc", "ctr"):
        raise SystemExit(f"不支持的模式 {mode}（cbc/ctr）")
    if rounds == 10 and len(key) != 16:
        rounds = None                    # 24/32 字节密钥按各自的标准轮数（12/14）
    if rounds not in (None, 10) and len(key) != 16:
        return None                      # 5 轮等非标准轮数只对 AES-128 有意义

    if rounds not in (None, 10) or BACKEND != "cryptography":
        return (aes_pure.cbc_decrypt(key, iv, data, rounds) if mode == "cbc"
                else aes_pure.ctr_xor(key, iv, data, rounds))
    if BACKEND == "cryptography":
        m = modes.CBC(iv) if mode == "cbc" else modes.CTR(iv)
        d = Cipher(algorithms.AES(key), m).decryptor()
        return d.update(data) + d.finalize()
    return aes_pure.cbc_decrypt(key, iv, data) if mode == "cbc" else aes_pure.ctr_xor(key, iv, data)


def _encrypt(mode, key, iv, data):
    if BACKEND == "cryptography":
        m = modes.CBC(iv) if mode == "cbc" else modes.CTR(iv)
        e = Cipher(algorithms.AES(key), m).encryptor()
        return e.update(data) + e.finalize()
    return aes_pure.cbc_encrypt(key, iv, data) if mode == "cbc" else aes_pure.ctr_xor(key, iv, data)


def check_key(key):
    """先用单分区结构预筛，命中后对每个分区做全量 h1 校验；--no-prefilter 时直接全量校验。"""
    upd, targets, probes = _STATE["upd"], _STATE["targets"], _STATE["probes"]
    mode, rounds = _STATE["mode"], _STATE["rounds"]
    pre = _STATE["pre"]

    if pre is not None:
        probe = _decrypt(mode, key, pre["aux"], probes[pre["name"]], rounds)
        if probe is None or not probe_ok(pre["family"], probe):
            return None

    for e in targets:
        full = _decrypt(mode, key, e["aux"], upd[e["off"]:e["off"] + e["size"]], rounds)
        if full is not None and hashlib.sha256(full).hexdigest() == e["h1"]:
            return e["name"], full[:16].hex()
    return None


def _init_worker(upd_path, targets, prefilter_name, mode, rounds=10):
    upd = open(upd_path, "rb").read()
    targets = [dict(t) for t in targets]
    _STATE.update(upd=upd, targets=targets, mode=mode, rounds=rounds,
                  probes={t["name"]: upd[t["off"]:t["off"] + 64] for t in targets},
                  pre=next((t for t in targets if t["name"] == prefilter_name), None))


def _worker(chunk):
    """返回 (本批候选数, 命中列表) —— 让父进程能准确统计进度。"""
    hits = []
    for addr, key in chunk:
        r = check_key(key)
        if r:
            hits.append((addr, key.hex(), r[0], r[1]))
    return len(chunk), hits


# ---------------------------------------------------------------- 候选窗口
def windows(image, base, step, lengths, dedupe=True):
    seen = set()
    for L in lengths:
        if L not in (16, 24, 32):
            raise SystemExit(f"不支持的窗长 {L}（仅 16/24/32）")
        for off in range(0, max(0, len(image) - L + 1), step):
            w = image[off:off + L]
            if dedupe:
                if w in seen:
                    continue
                seen.add(w)
            yield base + off, w


def chunks(it, size):
    buf = []
    for item in it:
        buf.append(item)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


# ---------------------------------------------------------------- 主扫描
def sweep(upd_path, image_path, base=0, step=4, lengths=(16, 24, 32),
          wanted=None, limit=None, jobs=1, prefilter=None, modes=("cbc",),
          no_prefilter=False, rounds_list=(10,)):
    upd = open(upd_path, "rb").read()
    _, table_off, count = find_table(upd)
    entries = annotate(upd, parse_entries(upd, table_off, count))
    targets = [meta_of(e) for e in pick_targets(entries, wanted, by_size=no_prefilter)]
    for t in targets:
        if len(t["aux"]) != 16:
            raise SystemExit(f"{t['name']} 的 aux16 不是 16 字节，格式不符预期")
    pre = None if no_prefilter else next((t for t in targets if t["name"] == prefilter), targets[0])
    combos = [(r, m) for r in rounds_list for m in modes]
    print(f"判据分区 {len(targets)} 个，轮数 {','.join(map(str, rounds_list))}，模式 {','.join(modes)}，"
          f"预筛 {'关闭（全量 h1，零假设；每候选解 ' + str(targets[0]['size']) + ' B）' if pre is None else pre['name'] + '(' + pre['family'] + '，启发式)'}"
          f"：{', '.join(str(t['name']) for t in targets[:8])}"
          + (" ..." if len(targets) > 8 else ""))
    if pre is not None and pre["family"] == "data":
        print("  ⚠️ 没有任何分区带可认的签名（全是参数/媒体数据）→ 预筛不可用，建议直接 --no-prefilter")
    elif pre is not None:
        print("  ⚠️ 预筛只认结构签名：若该分区明文没有预期魔数（如 S5M2 的 eep_*/loader1），"
              "正确密钥会被静默丢弃 → 不确定时加 --no-prefilter")

    img = open(image_path, "rb").read()

    def gen():
        """每次重新生成（流式）：不把几千万个候选堆进内存。"""
        g = windows(img, base, step, lengths)
        if limit:
            from itertools import islice
            g = islice(g, limit)
        return g

    print(f"候选窗口：{len(img):,} B 镜像 × {len(lengths)} 种窗长，步进 {step}（流式 + 去重）")

    for rounds, mode in combos:
        t0, done, hit = time.time(), 0, None
        if jobs and jobs > 1:
            import multiprocessing as mp
            ctx = mp.get_context("spawn" if sys.platform == "darwin" else "fork")
            with ctx.Pool(jobs, initializer=_init_worker,
                          initargs=(upd_path, targets, pre["name"] if pre else None, mode, rounds)) as pool:
                for n, hits in pool.imap_unordered(_worker, chunks(gen(), 20000)):
                    done += n
                    for h in hits:
                        hit = h
                    if hit:
                        pool.terminate()
                        break
                    el = time.time() - t0
                    print(f"  [{rounds}r:{mode}] ... {done:,} 候选 / {el:.1f}s "
                          f"({done / max(el, 1e-9):,.0f} 候选/s)", flush=True)
        else:
            _init_worker(upd_path, targets, pre["name"] if pre else None, mode, rounds)
            for ck in chunks(gen(), 20000):
                n, hits = _worker(ck)
                done += n
                for h in hits:
                    hit = h
                    break
                if hit:
                    break
                el = time.time() - t0
                if done % 200000 == 0:
                    print(f"  [{rounds}r:{mode}] ... {done:,} 候选 / {el:.1f}s "
                          f"({done / max(el, 1e-9):,.0f} 候选/s)", flush=True)

        el = time.time() - t0
        print(f"\n[{rounds}r:{mode}] 扫描结束：{done:,} 个候选，用时 {el:.1f}s "
              f"({done / max(el, 1e-9):,.0f} 候选/s)")
        if hit:
            addr, key_hex, tname, head = hit
            print(f"🎯 命中：key = {key_hex}  (len={len(key_hex)//2}, 轮数={rounds}, 模式={mode}, "
                  f"镜像内偏移 {addr - base:#x})")
            print(f"       判据分区 {tname}，明文首 16 字节 = {head}")
            print("       其余加密分区可用同一密钥 + 各自 aux16 作为 IV 全量校验。")
            return 0

    why = "① 明文镜像里没有该密钥 ② 窗长/步进不匹配 ③ IV/模式假设不成立"
    if pre is not None:
        why += " ④ 结构预筛误杀（试 --no-prefilter）"
    print("未命中。可能原因：" + why)
    return 1


def list_targets(upd_path):
    upd = open(upd_path, "rb").read()
    _, table_off, count = find_table(upd)
    entries = parse_entries(upd, table_off, count)
    ts = pick_targets(entries, by_size=True)
    print(f"共 {len(ts)} 个加密分区可作判据；按大小升序（--no-prefilter 时每个候选只解第一个）：")
    print(f"  → 无预筛首选 {ts[0]['name']}（{ts[0]['size']:,} B）；预筛候选见下方『族』列（启发式）")
    for e in ts:
        print(f"  {e['name']:16} size={e['size']:>11,} aux16={e['aux16']} "
              f"h1={e['h1'][:16]}… 族={name_family(e['name'])}")
    return 0


# ---------------------------------------------------------------- 自检
def _build_fake(mode, d, tag):
    """合成一个已知密钥的假包 + 藏在镜像 0x2000 的假 RAM（数据量刻意做小，纯 Python 也能跑）。"""
    key = b"selftest-key-016"
    ivs = {"program": bytes(range(1, 17)), "osddata": bytes(range(17, 33)),
           "postboot5_r": bytes(range(33, 49))}
    plains = {
        "program": struct.pack("<I", 0xE59FF070) + bytes((i * 7 + 11) & 0xFF for i in range(1020)),
        "osddata": b"\x00" * 1024,
        "postboot5_r": struct.pack("<I", 0xD00DFEED) + bytes((i * 13 + 3) & 0xFF for i in range(1020)),
    }
    entries, cur = [], 0x800
    for i, (name, pt) in enumerate(plains.items()):
        entries.append(dict(idx=i, name=name, flags=3, off=cur, size=len(pt),
                            h1=hashlib.sha256(pt).hexdigest(), aux16=ivs[name].hex()))
        cur += len(pt)
    buf = bytearray(cur)
    buf[0:4] = b"UPD\x00"
    struct.pack_into("<I", buf, 4, 512)
    buf[0x0C:0x14] = b"MC801\x00\x00\x00"
    struct.pack_into("<I", buf, 0x2E8, len(entries))
    for i, e in enumerate(entries):
        p = 0x2EC + i * 92
        buf[p:p + 12] = e["name"].encode().ljust(12, b"\x00")
        struct.pack_into("<IIII", buf, p + 12, e["off"], e["size"], 0, 3)
        buf[p + 28:p + 60] = bytes.fromhex(e["h1"])
        buf[p + 60:p + 76] = bytes.fromhex(e["aux16"])
    for i, (name, pt) in enumerate(plains.items()):
        e = entries[i]
        buf[e["off"]:e["off"] + e["size"]] = _encrypt(mode, key, ivs[name], pt)

    # 非重复填充：避免去重把候选窗口压没，从而真正走一遍窗口枚举
    img = bytearray(b"".join(hashlib.blake2b(i.to_bytes(4, "big"), digest_size=64).digest()
                             for i in range(4096 // 64)))
    img[0x100:0x110] = b"\xAA" * 16
    img[0x800:0x810] = key
    img[0x1000:0x1010] = b"\x55" * 16

    f_upd = os.path.join(d, f"selftest_upd_{tag}.bin")
    f_img = os.path.join(d, f"selftest_ram_{tag}.bin")
    open(f_upd, "wb").write(bytes(buf))
    open(f_img, "wb").write(bytes(img))
    print(f"[selftest] 后端 {BACKEND}")
    print(f"[selftest] 假包 {f_upd} ({cur:,} B) / 假镜像 {f_img}；期望命中 key = {key.hex()}")
    return f_upd, f_img


def selftest():
    d = os.environ.get("TMPDIR") or "/tmp"
    print("== 1) CBC + 结构预筛 ==")
    f_upd, f_img = _build_fake("cbc", d, "cbc")
    rc1 = sweep(f_upd, f_img, 0, 16, (16, 24, 32), modes=("cbc",))

    print("\n== 2) CTR + --no-prefilter（S5M2 场景：无 dtb/rootfs 可依赖）==")
    f_upd, f_img = _build_fake("ctr", d, "ctr")
    rc2 = sweep(f_upd, f_img, 0, 16, (16,), modes=("ctr",), no_prefilter=True)

    ok = (rc1 == 0 and rc2 == 0)
    print("\n[selftest] " + ("PASS ✅（CBC 预筛链路 + CTR 无预筛链路都通过）" if ok else "FAIL ❌"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="离线候选密钥遍历比对（以包内 h1 为判据）")
    ap.add_argument("--upd")
    ap.add_argument("--image", help="主核明文镜像（RAM 转储）")
    ap.add_argument("--base", default="0x0", help="镜像对应的物理基址（仅用于打印）")
    ap.add_argument("--step", type=int, default=4, help="候选窗口步进字节（默认 4）")
    ap.add_argument("--lengths", default="16,24,32", help="窗口长度，逗号分隔")
    ap.add_argument("--mode", default="cbc", help="加密模式，逗号分隔：cbc,ctr（默认 cbc）")
    ap.add_argument("--rounds", default="10,5",
                    help="AES 轮数，逗号分隔（默认 10,5；Panasonic 更新载荷是 5 轮变体，见 docs/23）")
    ap.add_argument("--targets", help="只用这些分区当判据（逗号分隔）")
    ap.add_argument("--prefilter", help="指定预筛分区（默认取排序后的第一个）")
    ap.add_argument("--no-prefilter", action="store_true",
                    help="关闭结构预筛，直接对判据分区做全量 h1（慢，但不会被签名误杀）")
    ap.add_argument("--jobs", type=int, default=1, help="并行进程数（默认 1）")
    ap.add_argument("--limit", type=int, help="最多试多少候选（调试用）")
    ap.add_argument("--list-targets", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.upd:
        ap.error("需要 --upd（或用 --selftest）")
    if args.list_targets:
        return list_targets(args.upd)
    if not args.image:
        ap.error("需要 --image（主核明文镜像；或用 --selftest）")
    return sweep(args.upd, args.image, int(args.base, 0), args.step,
                 [int(x) for x in args.lengths.split(",") if x.strip()],
                 args.targets, args.limit, args.jobs, args.prefilter,
                 tuple(x.strip() for x in args.mode.split(",") if x.strip()),
                 args.no_prefilter,
                 tuple(int(x) for x in args.rounds.split(",") if x.strip()))


if __name__ == "__main__":
    sys.exit(main())
