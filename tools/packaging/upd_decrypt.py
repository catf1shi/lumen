#!/usr/bin/env python3
"""⚠️ 已废弃：本工具的取数偏移少加了 0x200（目录 addr 是相对数据区的），
对 flags=3 分区永远对不上 h1（S5M2/S9/S1M2E 实测全灭）。
请改用 tools/upd_extract.py —— 同一目标，单配方 + h1 硬判据 + 按分区并行。
保留本文件仅为记录早期探索过程，不要在新流程里用。

拿到载荷密钥后的最后一段：逐分区解密 → 用包内 h1 校验 → 输出清单。

这是 T1（升级包载荷恢复）的收尾工具。前一段是 `key_sweep.py`（在 RAM 镜像里找密钥）。

自动处理的两种边界情况：
  1. **明文前缀**：S5M2 的 `loader1` 区域从 0x1600 开始，而主目录结束于 0x17C4，
     于是它的前 0x200 字节其实是"目录尾部 + 补零"（存放在明文里），密文从 0x1800 才起。
     工具会按 `表末 − 分区起点` 自动算出这个前缀（对齐到 0x200），并**同时尝试**
     "整分区解密"与"前缀原样 + 后缀解密"两种配方，以 h1 命中的那一种为准。
  2. **链式 vs 重开**：后缀解密用 aux16 当 IV（重开一条流），或用前缀最后 16 字节接着链
     （CBC）/ 计数器前进 prefix/16（CTR）——两种都试。

判定仍然是 h1：`SHA-256(明文) == 目录里的 h1`。单分区命中即 2^-256 假阳性，
全部命中即"这就是正确的密钥与配方"。

用法：
    # 先看会解哪些、前缀各是多少（不写任何文件）
    python3 tools/upd_decrypt.py --upd S5m2_V37.bin --key <hex> --list

    # 只解一个小区间做冒烟（512 B 的 eep_act_a）
    python3 tools/upd_decrypt.py --upd S5m2_V37.bin --key <hex> --targets eep_act_a

    # 全量 + 落盘（会写 43 个 .bin 与 MANIFEST.json）
    python3 tools/upd_decrypt.py --upd S5m2_V37.bin --key <hex> --out analysis/decrypted
    #   模式未定时不用管：默认 cbc,ctr 都试，命中一个后自动优先

    # 自检（合成包：普通分区 + 明文前缀分区 + CTR，验证配方选择与 h1 判定）
    python3 tools/upd_decrypt.py --selftest

边界：密钥只在内存里用，不落盘、不入库；输出的是**厂商版权物**，只用于自己的分析，
不要分发（见 README「使用边界」）。
"""
import argparse
import hashlib
import json
import os
import struct
import sys

from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402
from tools.packaging import aes_pure  # noqa: E402  （非标准轮数走这里：Panasonic 5 轮变体）

try:  # 优先 cryptography（快）；没有则退回纯标准库 aes_pure（慢）
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    BACKEND = "cryptography"

    def _cbc_dec(key, iv, data):
        d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return d.update(data) + d.finalize()

    def _ctr_xor(key, iv, data):
        d = Cipher(algorithms.AES(key), modes.CTR(iv)).decryptor()
        return d.update(data) + d.finalize()

    def _cbc_enc(key, iv, data):
        e = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return e.update(data) + e.finalize()
except Exception:  # noqa: BLE001
    import aes_pure

    BACKEND = "aes_pure(纯 Python)"

    def _cbc_dec(key, iv, data):
        return aes_pure.cbc_decrypt(key, iv, data)

    def _ctr_xor(key, iv, data):
        return aes_pure.ctr_xor(key, iv, data)

    def _cbc_enc(key, iv, data):
        return aes_pure.cbc_encrypt(key, iv, data)


ALIGN = 0x200


def decrypt(mode, key, iv, data, rounds=None):
    """rounds=None/10 且装有 cryptography 时走快路径；否则走纯 Python（支持 5 轮变体）。"""
    if rounds == 10 and len(key) != 16:
        rounds = None                    # 24/32 字节密钥按各自的标准轮数（12/14）
    if rounds in (None, 10) and BACKEND == "cryptography":
        return _cbc_dec(key, iv, data) if mode == "cbc" else _ctr_xor(key, iv, data)
    return (aes_pure.cbc_decrypt(key, iv, data, rounds) if mode == "cbc"
            else aes_pure.ctr_xor(key, iv, data, rounds))


def ctr_advance(iv, blocks):
    v = (int.from_bytes(iv, "big") + blocks) & ((1 << 128) - 1)
    return v.to_bytes(16, "big")


def plain_prefix_of(e, table_end):
    """分区区域与目录重叠的那一段 = 明文前缀（S5M2 的 loader1 是唯一实例）。"""
    if e["off"] >= table_end:
        return 0
    p = ((table_end - e["off"] + ALIGN - 1) // ALIGN) * ALIGN
    p = min(p, e["size"] & ~0xF)          # 不越过分区、且 16 字节对齐
    return p


def variant_list(e, buf, prefix, mode):
    """给出要试的配方；顺序 = 从最"标准"到最"特殊"。"""
    aux = bytes.fromhex(e["aux16"])
    out = [dict(label="整分区/aux16", prefix=0, iv=aux),
           dict(label="整分区/零IV", prefix=0, iv=b"\x00" * 16)]
    if prefix:
        out.append(dict(label=f"前缀{prefix:#x}/aux16", prefix=prefix, iv=aux))
        if mode == "cbc":
            last = buf[e["off"] + prefix - 16:e["off"] + prefix]
            out.append(dict(label=f"前缀{prefix:#x}/链式", prefix=prefix, iv=last))
        else:
            out.append(dict(label=f"前缀{prefix:#x}/CTR+{prefix // 16}", prefix=prefix,
                            iv=ctr_advance(aux, prefix // 16)))
    return out


def try_partition(e, buf, key, combos, prefix, prefer=None):
    """combos = [(rounds, mode)]；返回 (combo, 命中配方 label, 明文) 或 (None, None, None)。"""
    order = ([prefer] if prefer else []) + [c for c in combos if c != prefer]
    for rounds, mode in order:
        for v in variant_list(e, buf, prefix, mode):
            p = v["prefix"]
            head = buf[e["off"]:e["off"] + p]
            body = buf[e["off"] + p:e["off"] + e["size"]]
            pt = head + decrypt(mode, key, v["iv"], body, rounds)
            if hashlib.sha256(pt).hexdigest() == e["h1"]:
                return (rounds, mode), v["label"], pt
    return None, None, None


def run(upd_path, key, modes=("cbc",), targets=None, out=None, do_list=False,
        allow_slow=False, quiet=False, rounds_list=(10, 5)):
    combos = [(r, m) for r in rounds_list for m in modes]
    buf = open(upd_path, "rb").read()
    _, table_off, count = find_table(buf)
    entries = parse_entries(buf, table_off, count)
    table_end = table_off + count * 92
    enc = [e for e in entries if e["flags"] == 3 and e["size"] > 0]
    if targets:
        want = {t.strip() for t in targets.split(",") if t.strip()}
        enc = [e for e in enc if e["name"] in want]
        if not enc:
            raise SystemExit(f"--targets 不在加密分区里：{sorted(want)}")

    rows = [(e, plain_prefix_of(e, table_end)) for e in enc]
    total = sum(e["size"] for e, _ in rows)

    if do_list:
        print(f"包 {upd_path}  目录 {count} 项 @ {table_off:#x}，表末 {table_end:#x}")
        print(f"后端 {BACKEND}；模式 {','.join(modes)}；轮数 {rounds_list}；"
              f"待解 {len(rows)} 个分区，合计 {total / 1e6:.1f} MB")
        for e, p in rows:
            note = f"  明文前缀 {p:#x}" if p else ""
            print(f"  {e['name']:16} off={e['off']:#010x} size={e['size']:>11,} "
                  f"aux16={e['aux16'][:16]}…{note}")
        return 0

    if BACKEND.startswith("aes_pure") and total > 4_000_000 and not allow_slow:
        raise SystemExit(f"纯 Python 后端要解 {total / 1e6:.0f} MB，太慢。装 cryptography，"
                         f"或加 --allow-slow，或先用 --targets 挑小的验。")

    print(f"包 {upd_path}  模式 {','.join(modes)}  轮数 {','.join(map(str, rounds_list))}  "
          f"后端 {BACKEND}  待解 {len(rows)} 个分区 ({total / 1e6:.1f} MB)")
    ok, bad, variants = 0, [], {}
    results, prefer = [], None
    for e, p in rows:
        combo, label, pt = try_partition(e, buf, key, combos, p, prefer)
        if label is None:
            bad.append(e["name"])
            n = sum(len(variant_list(e, buf, p, m)) for _, m in combos)
            print(f"  ✗ {e['name']:16} h1 不符（试过 {n} 种配方）")
            continue
        ok += 1
        prefer = combo                      # 同一包里模式/轮数应一致，后续优先用它
        rounds, mode = combo
        key_lbl = f"{rounds}r:{mode}:{label}"
        variants[key_lbl] = variants.get(key_lbl, 0) + 1
        head = pt[:16].hex()
        results.append(dict(name=e["name"], size=e["size"], sha256=hashlib.sha256(pt).hexdigest(),
                            h1=e["h1"], rounds=rounds, mode=mode, variant=label, prefix=p, head=head))
        print(f"  ✓ {e['name']:16} {e['size']:>11,} B  配方={key_lbl:22} 首16B={head}")
        if out:
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, f"{e['name']}.bin"), "wb") as f:
                f.write(pt)

    print(f"\n校验：{ok}/{len(rows)} 命中 h1" + (f"，失败 {len(bad)} 个：{', '.join(bad)}" if bad else ""))
    if variants:
        print("配方分布：" + "，".join(f"{k}×{v}" for k, v in sorted(variants.items())))
    if bad and len(bad) < len(rows):
        print("提示：部分命中说明密钥对、配方对；失败的那几个多半有特殊结构（压缩态/分块/别的模式）")
    if out and results:
        os.makedirs(out, exist_ok=True)
        man = os.path.join(out, "MANIFEST.json")
        with open(man, "w", encoding="utf-8") as f:
            json.dump(dict(upd=os.path.basename(upd_path), modes=list(modes),
                           rounds=list(rounds_list),
                           verified=ok, total=len(rows), entries=results), f,
                      ensure_ascii=False, indent=2)
        print(f"[out] {len(results)} 个分区 + {man}")
        print("⚠️ 解出的镜像属厂商版权物：只用于自己的分析，不要分发。")
    return 0 if ok == len(rows) else (0 if ok else 1)


# ---------------------------------------------------------------- 自检
def _build_fake(d, rounds=None):
    """合成包：① 普通 CBC 分区 ② 明文前缀分区（模拟 loader1） ③ CTR 分区。

    布局刻意模仿真包的那种"目录与数据重叠"：
        目录 0x2EC 起 10 项 → 表末 0x684；loader1 区域从 0x600 开始
        ⇒ loader1 的前 0x200 字节是"目录尾部 + 补零"，与真包 0x1600/0x17C4/0x1800 同构。
    """
    key = b"selftest-key-016"
    count = 10
    table_off, first_off = 0x2EC, 0x600
    table_end = table_off + count * 92                       # 0x684
    prefix = ((table_end - first_off + ALIGN - 1) // ALIGN) * ALIGN   # 0x200

    parts = [   # 按偏移升序，互不重叠，且都避开目录（loader1 的前缀除外，那是有意重叠）
        dict(name="loader1", off=0x600, size=0x400, mode="cbc", iv=bytes(range(1, 17))),
        dict(name="program", off=0xA00, size=0x400, mode="cbc", iv=bytes(range(17, 33))),
        dict(name="postboot5_r", off=0xE00, size=0x400, mode="ctr", iv=bytes(range(33, 49))),
    ]
    buf = bytearray(0x1200)
    buf[0:4] = b"UPD\x00"
    struct.pack_into("<I", buf, 4, 512)
    buf[0x0C:0x14] = b"MC8223\x00\x00"
    struct.pack_into("<I", buf, 0x2E8, count)
    for i in range(count):
        p = table_off + i * 92
        nm = parts[i]["name"] if i < len(parts) else f"pad{i}"
        buf[p:p + 12] = nm.encode().ljust(12, b"\x00")
        if i < len(parts):
            e = parts[i]
            struct.pack_into("<IIII", buf, p + 12, e["off"], e["size"], 0, 3)
            buf[p + 60:p + 76] = e["iv"]

    for e in parts:
        body = bytes((i * 31 + e["size"]) & 0xFF for i in range(e["size"]))
        if e is parts[0]:                       # loader1：前缀取包内现成字节（目录尾 + 补零）
            head = bytes(buf[e["off"]:e["off"] + prefix])
            e["prefix"] = prefix
            body = body[prefix:]                # 主体不含前缀那段
            buf[e["off"] + prefix:e["off"] + e["size"]] = _enc(e["mode"], key, e["iv"], body, rounds)
            e["plain"] = head + body
        else:
            buf[e["off"]:e["off"] + e["size"]] = _enc(e["mode"], key, e["iv"], body, rounds)
            e["plain"] = body

    for i, e in enumerate(parts):
        p = table_off + i * 92
        buf[p + 28:p + 60] = hashlib.sha256(e["plain"]).digest()

    f_upd = os.path.join(d, "selftest_dec_upd.bin")
    open(f_upd, "wb").write(bytes(buf))
    print(f"[selftest] 假包 {f_upd}（{len(buf):,} B；目录末 {table_end:#x}，"
          f"loader1 起点 {first_off:#x} ⇒ 前缀 {prefix:#x}）")
    print("[selftest] 期望：3/3 命中，loader1 走『前缀』配方，postboot5_r 走 CTR")
    return f_upd, key, parts


def _enc(mode, key, iv, data, rounds=None):
    if rounds in (None, 10) and BACKEND == "cryptography":
        return _cbc_enc(key, iv, data) if mode == "cbc" else _ctr_xor(key, iv, data)
    return (aes_pure.cbc_encrypt(key, iv, data, rounds) if mode == "cbc"
            else aes_pure.ctr_xor(key, iv, data, rounds))


def selftest():
    d = os.environ.get("TMPDIR") or "/tmp"
    f_upd, key, parts = _build_fake(d)
    print(f"[selftest] 后端 {BACKEND}")
    rc1 = run(f_upd, key, modes=("cbc", "ctr"))
    # 反向：错误密钥必须一个都不中
    print("\n[selftest] 负样本（错密钥应 0 命中）")
    rc2 = run(f_upd, b"\x00" * 16, modes=("cbc", "ctr"))
    print("\n[selftest] Panasonic 5 轮变体（合成包，只允许 --rounds 5）")
    f5_upd, k5, _ = _build_fake(d, rounds=5)
    rc3 = run(f5_upd, k5, modes=("cbc", "ctr"), rounds_list=(5,))
    ok = (rc1 == 0 and rc2 == 1 and rc3 == 0)
    print("\n[selftest] " + ("PASS ✅（配方选择 + 前缀处理 + h1 判定 + 负样本 + 5 轮变体）" if ok else "FAIL ❌"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="拿到密钥后：逐分区解密 + h1 校验 + 清单")
    ap.add_argument("--upd")
    ap.add_argument("--key", help="十六进制载荷密钥（只在内存里用）")
    ap.add_argument("--mode", default="cbc,ctr",
                    help="加密模式，逗号分隔（默认 cbc,ctr 两种都试；命中一个后优先用它）")
    ap.add_argument("--rounds", default="10,5",
                    help="AES 轮数，逗号分隔（默认 10,5：Panasonic 更新载荷用 5 轮变体，见 docs/23）")
    ap.add_argument("--targets", help="只解这些分区（逗号分隔）")
    ap.add_argument("--out", help="把校验通过的分区写到此目录（含 MANIFEST.json）")
    ap.add_argument("--list", action="store_true", help="只列清单与明文前缀，不解密")
    ap.add_argument("--allow-slow", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.upd:
        ap.error("需要 --upd（或用 --selftest）")
    modes = tuple(m.strip() for m in args.mode.split(",") if m.strip())
    rounds_list = tuple(int(x) for x in args.rounds.split(",") if x.strip())
    for m in modes:
        if m not in ("cbc", "ctr"):
            ap.error("--mode 只支持 cbc / ctr")
    if args.list:
        return run(args.upd, None, modes, args.targets, do_list=True, rounds_list=rounds_list)
    if not args.key:
        ap.error("需要 --key（或用 --list / --selftest）")
    key = bytes.fromhex(args.key.replace(" ", ""))
    if len(key) not in (16, 24, 32):
        raise SystemExit(f"密钥长度必须是 16/24/32 字节，收到 {len(key)}")
    return run(args.upd, key, modes, args.targets, args.out,
               allow_slow=args.allow_slow, rounds_list=rounds_list)


if __name__ == "__main__":
    sys.exit(main())
