#!/usr/bin/env python3
"""已知一把密钥时的「派生 / 参数」矩阵试探（完全离线，不需要相机）。

用途：假设我们手上有一把**同族密钥**（例如 DC-S5 的载荷密钥），想知道它能不能
用某种简单变换推出 DC-S5M2 的载荷密钥。所有候选都用包内 h1（明文 SHA-256）
做判据，命中即证明、未命中即证伪，不存在"看起来像"的模糊地带。

它**不是**密钥搜索：候选空间只有几十到几百个，来自下面的假设清单。
真正的密钥搜索请用 `key_sweep.py`（需要主核明文镜像）。

假设清单（每次运行的候选都带标签，命中时直接告诉你哪种变换成立）：
  A 原样 / 截断 / 补零 / 重复 / 反转 / 4 字节字序颠倒
  B 十六进制字符串的 ASCII 形式
  C 机型 ID 直接充当密钥（补零到 16/24/32）
  D 哈希派生：H(model)、H(base‖model)、H(model‖base)（md5/sha1/sha256/sha512）
  E HMAC：HMAC(base, model) / HMAC(model, base)（sha256）
  F XOR 机型 ID（base ⊕ repeat(model)）
  G AES 包裹：AES-ECB(base, model_block)、AES-ECB(base, 0)、AES-ECB(base, aux16)
  H PBKDF2(base, model, 1/1000 轮)
  I 拼接：base‖model、model‖base
参数矩阵（对每个候选都跑）：
  模式 CBC / CTR × IV = aux16 / 全零 / 全 FF / 密文首块

判据：先用**最小的加密分区**做全量 h1 比对（省时间），命中后再对全部加密分区
逐个校验，输出 "n/N 命中"。因此单分区命中的假阳性概率 ≈ 2^-256。

⚠️ 负结果只证伪「上面这几族变换」，不等于"密钥与 S5 无关"。

依赖：有 cryptography 就用（快），没有则退回纯标准库 aes_pure（慢，但能跑）。

用法：
    # 列出会试哪些候选（不碰数据，先看清单）
    python3 tools/key_hypothesis.py --list-candidates --base-key 00112233... --model MC8223

    # 真跑（密钥从命令行给，不落盘）
    python3 tools/key_hypothesis.py --upd S5m2_V37.bin \
        --base-key 00112233445566778899aabbccddeeff --model MC8223

    # 只试某一族（标签子串匹配）
    python3 tools/key_hypothesis.py --upd ... --base-key ... --model MC8223 --only sha256

    # 自检：合成包，验证"派生→比对→命中→全量校验"全链路
    python3 tools/key_hypothesis.py --selftest
"""
import argparse
import hashlib
import hmac
import os
import struct
import sys
import time

from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tools.packaging.upd_oracle import find_table, parse_entries  # noqa: E402

try:  # 优先用 cryptography（快 4 个数量级）
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    BACKEND = "cryptography"

    def _aes_cbc_decrypt(key, iv, data):
        d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return d.update(data) + d.finalize()

    def _aes_ctr_xor(key, iv, data):
        d = Cipher(algorithms.AES(key), modes.CTR(iv)).decryptor()
        return d.update(data) + d.finalize()

    def _aes_ecb_encrypt(key, block):
        e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        return e.update(block) + e.finalize()
except Exception:  # noqa: BLE001
    from tools.packaging import aes_pure

    BACKEND = "aes_pure(纯 Python，慢)"

    def _aes_cbc_decrypt(key, iv, data):
        return aes_pure.cbc_decrypt(key, iv, data)

    def _aes_ctr_xor(key, iv, data):
        return aes_pure.ctr_xor(key, iv, data)

    def _aes_ecb_encrypt(key, block):
        return aes_pure.AES(key).encrypt_block(block)


LENGTHS = (16, 24, 32)


# ---------------------------------------------------------------- 候选生成
def candidates(base, model):
    """返回 [(label, key, wrap)]；wrap=None 表示直接用，'aux16' 表示每分区用 aux16 包裹。"""
    out = []
    add = lambda label, key, wrap=None: out.append(dict(label=label, key=key, wrap=wrap))  # noqa: E731
    bl = len(base)

    # A 原样 / 截断 / 补零 / 重复 / 反转 / 字序
    add("as-is", base)
    for L in LENGTHS:
        if bl > L:
            add(f"trunc[:{L}]", base[:L])
        elif bl < L:
            add(f"pad00[{L}]", base + b"\x00" * (L - bl))
        add(f"padFF[{L}]", (base + b"\xff" * L)[:L])
    add("double", (base * 2)[:32])
    add("reversed", base[::-1])
    if bl % 4 == 0:
        add("word-swap32", b"".join(base[i:i + 4][::-1] for i in range(0, bl, 4)))

    # B 十六进制字符串的 ASCII
    add("hex-ascii", (base.hex().encode() + b"\x00" * 32)[:32])
    add("hex-ascii-upper", (base.hex().upper().encode() + b"\x00" * 32)[:32])

    # C 机型 ID
    for L in LENGTHS:
        add(f"model-pad00[{L}]", (model + b"\x00" * L)[:L])

    # D 哈希
    for hn in ("md5", "sha1", "sha256", "sha512"):
        h = hashlib.new(hn, model).digest()
        for L in LENGTHS:
            if len(h) >= L:
                add(f"{hn}(model)[:{L}]", h[:L])
    for hn in ("md5", "sha256"):
        for label, parts in (("base|model", base + model), ("model|base", model + base)):
            h = hashlib.new(hn, parts).digest()
            for L in (16, 32):
                add(f"{hn}({label})[:{L}]", h[:L])

    # E HMAC
    for label, k, m in (("base,model", base, model), ("model,base", model, base)):
        h = hmac.new(k, m, hashlib.sha256).digest()
        add(f"hmac-sha256({label})[:16]", h[:16])
        add(f"hmac-sha256({label})[:32]", h[:32])

    # F XOR 机型 ID
    for L in (16, 32):
        pad = (model * (L // len(model) + 1))[:L]
        src = (base * (L // bl + 1))[:L]
        add(f"base[:{L}]^model", bytes(a ^ b for a, b in zip(src, pad)))

    # G AES 包裹（包裹后的密钥长度恒为 16）
    for L in (16, 32):
        if bl >= L:
            add(f"aes-ecb(base[:{L}],model16)[:16]", _aes_ecb_encrypt(base[:L], (model + b"\x00" * 16)[:16])[:16])
            add(f"aes-ecb(base[:{L}],zeros)[:16]", _aes_ecb_encrypt(base[:L], b"\x00" * 16)[:16])
            add(f"aes-ecb(base[:{L}],aux16)/part", base[:L], wrap="aux16")

    # H PBKDF2
    for it in (1, 1000):
        add(f"pbkdf2(base,model,{it})[:16]", hashlib.pbkdf2_hmac("sha256", base, model, it, 16))
        add(f"pbkdf2(base,model,{it})[:32]", hashlib.pbkdf2_hmac("sha256", base, model, it, 32))

    # I 拼接（补零到合法长度，避免出现 22 字节这种非法密钥）
    long_pad = b"\x00" * 32
    add("concat(base|model)->32", (base + model + long_pad)[:32])
    add("concat(model|base)->32", (model + base + long_pad)[:32])

    # 去重（保留首个标签）+ 只保留合法 AES 长度
    seen, uniq = set(), []
    for c in out:
        if len(c["key"]) not in LENGTHS:
            continue
        sig = (c["key"], c["wrap"])
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(c)
    return uniq


PARAMS = [(m, iv) for m in ("cbc", "ctr") for iv in ("aux16", "zero", "ff", "c0")]


def iv_of(kind, e, buf):
    if kind == "aux16":
        return bytes.fromhex(e["aux16"])
    if kind == "zero":
        return b"\x00" * 16
    if kind == "ff":
        return b"\xff" * 16
    if kind == "c0":
        return buf[e["off"]:e["off"] + 16]
    raise SystemExit(f"未知 IV 类型 {kind}")


def key_for(cand, e):
    if cand["wrap"] == "aux16":
        return _aes_ecb_encrypt(cand["key"], bytes.fromhex(e["aux16"]))[:16]
    return cand["key"]


def decrypt(mode, key, iv, data):
    return _aes_cbc_decrypt(key, iv, data) if mode == "cbc" else _aes_ctr_xor(key, iv, data)


# ---------------------------------------------------------------- 主流程
def load(path):
    buf = open(path, "rb").read()
    _, table_off, count = find_table(buf)
    entries = parse_entries(buf, table_off, count)
    return buf, entries


def run(upd_path, base_key, model, only=None, params=None, allow_slow=False, verbose=True):
    buf, entries = load(upd_path)
    targets = [e for e in entries if e["flags"] == 3 and e["size"] > 0]
    if not targets:
        raise SystemExit("包里没有加密分区，无法验证")
    targets.sort(key=lambda e: e["size"])
    oracle = targets[0]

    cands = candidates(base_key, model)
    if only:
        cands = [c for c in cands if only.lower() in c["label"].lower()]
        if not cands:
            raise SystemExit(f"--only {only} 没匹配到任何候选")
    params = params or PARAMS

    total = len(cands) * len(params)
    work = total * oracle["size"]
    if verbose:
        print(f"后端      : {BACKEND}")
        print(f"包        : {upd_path}  model={buf[0x0C:0x1C].split(bytes([0]))[0].decode('ascii', 'replace')}")
        print(f"判据分区  : {oracle['name']} ({oracle['size']:,} B)　加密分区共 {len(targets)} 个")
        print(f"候选×参数 : {len(cands)} × {len(params)} = {total} 次；约解 {work / 1e6:.1f} MB")
    if BACKEND.startswith("aes_pure") and work > 4e6 and not allow_slow:
        raise SystemExit(f"纯 Python 后端要解 {work / 1e6:.0f} MB，太慢。装 cryptography，"
                         f"或加 --allow-slow 硬跑，或加 --only 缩小族。")

    t0, hits = time.time(), []
    for ci, cand in enumerate(cands, 1):
        for mode, ivk in params:
            key = key_for(cand, oracle)
            pt = decrypt(mode, key, iv_of(ivk, oracle, buf), buf[oracle["off"]:oracle["off"] + oracle["size"]])
            if hashlib.sha256(pt).hexdigest() != oracle["h1"]:
                continue
            # 全量校验
            ok = 0
            for e in targets:
                k = key_for(cand, e)
                p = decrypt(mode, k, iv_of(ivk, e, buf), buf[e["off"]:e["off"] + e["size"]])
                ok += hashlib.sha256(p).hexdigest() == e["h1"]
            hits.append((cand, mode, ivk, key, ok, len(targets)))
            print(f"\n🎯 命中：{cand['label']}  mode={mode}  iv={ivk}")
            print(f"   用于 {oracle['name']} 的密钥 = {key.hex()}")
            print(f"   全分区校验：{ok}/{len(targets)} 个 h1 命中")
        if verbose and ci % 10 == 0:
            el = time.time() - t0
            print(f"  ... {ci}/{len(cands)} 个候选 / {el:.1f}s", flush=True)

    el = time.time() - t0
    if not hits:
        print(f"\n未命中：{total} 组（{len(cands)} 候选 × {len(params)} 参数），用时 {el:.1f}s")
        print("结论：上述**枚举到的**变换族都不成立。注意这只证伪这几族，不能推出"
              "「S5M2 密钥与 S5 无关」以外的任何东西。")
        return 1
    print(f"\n共 {len(hits)} 个命中组合，用时 {el:.1f}s")
    return 0


# ---------------------------------------------------------------- 自检
def selftest():
    base = bytes.fromhex("00112233445566778899aabbccddeeff")
    model = b"MC8223"
    real = hashlib.sha256(base + model).digest()[:16]     # 埋在候选清单 D 族里
    ivs = {"program": bytes(range(1, 17)), "osddata": bytes(range(17, 33))}
    plains = {"program": struct.pack("<I", 0xE59FF070) + bytes((i * 7 + 11) & 0xFF for i in range(508)),
              "osddata": b"\x00" * 512}
    entries, cur = [], 0x800
    for i, (name, pt) in enumerate(plains.items()):
        entries.append(dict(name=name, off=cur, size=len(pt), flags=3,
                            h1=hashlib.sha256(pt).hexdigest(), aux16=ivs[name].hex()))
        cur += len(pt)
    buf = bytearray(cur)
    buf[0:4] = b"UPD\x00"
    struct.pack_into("<I", buf, 4, 512)
    buf[0x0C:0x14] = model + b"\x00\x00"
    struct.pack_into("<I", buf, 0x2E8, len(entries))
    for i, e in enumerate(entries):
        p = 0x2EC + i * 92
        buf[p:p + 12] = e["name"].encode().ljust(12, b"\x00")
        struct.pack_into("<IIII", buf, p + 12, e["off"], e["size"], 0, 3)
        buf[p + 28:p + 60] = bytes.fromhex(e["h1"])
        buf[p + 60:p + 76] = bytes.fromhex(e["aux16"])
    for i, (name, pt) in enumerate(plains.items()):
        e = entries[i]
        buf[e["off"]:e["off"] + e["size"]] = _aes_cbc_encrypt(real, ivs[name], pt)

    d = os.environ.get("TMPDIR") or "/tmp"
    f_upd = os.path.join(d, "selftest_hyp_upd.bin")
    open(f_upd, "wb").write(bytes(buf))
    print(f"[selftest] 假包 {f_upd} ({cur} B)；真实密钥 = sha256(base‖{model.decode()})[:16] = {real.hex()}")
    rc = run(f_upd, base, model)
    print("\n[selftest] " + ("PASS ✅（派生→比对→命中→全量校验 全链路通过）" if rc == 0 else "FAIL ❌"))
    return rc


def _aes_cbc_encrypt(key, iv, data):
    prev, out = iv, bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        prev = _aes_ecb_encrypt(key, blk)
        out += prev
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description="已知密钥的派生/参数矩阵试探（以包内 h1 为判据）")
    ap.add_argument("--upd")
    ap.add_argument("--base-key", help="十六进制，已知的同族密钥（只在内存里用）")
    ap.add_argument("--model", help="目标机型 ID，如 MC8223 / MC8223X")
    ap.add_argument("--only", help="只试标签含此子串的候选")
    ap.add_argument("--params", help="限定参数，如 cbc:aux16,ctr:aux16（默认全 8 组）")
    ap.add_argument("--list-candidates", action="store_true")
    ap.add_argument("--allow-slow", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.base_key or not args.model:
        ap.error("需要 --base-key 与 --model（或用 --selftest）")

    base = bytes.fromhex(args.base_key.replace(" ", ""))
    model = args.model.encode()
    if args.list_candidates:
        cs = candidates(base, model)
        print(f"候选 {len(cs)} 个（参数 8 组，共 {len(cs) * 8} 次比对）：")
        for c in cs:
            print(f"  {c['label']:34} key={c['key'].hex()}" + (f"  wrap={c['wrap']}" if c["wrap"] else ""))
        return 0
    if not args.upd:
        ap.error("需要 --upd")
    params = None
    if args.params:
        params = []
        for item in args.params.split(","):
            m, _, iv = item.partition(":")
            params.append((m, iv or "aux16"))
    return run(args.upd, base, model, args.only, params, args.allow_slow)


if __name__ == "__main__":
    sys.exit(main())
