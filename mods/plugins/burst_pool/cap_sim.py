#!/usr/bin/env python3
"""按字节 + 边拍边写的准入仿真：不预测总张数，只守"瞬时占用 <= 池上限"。

准入用这一幅的真实字节（对应 SMU 分配点的 size），不是 EWMA 预测 ——
早先用 EWMA 估计会滞后，实测 held 会越过 cap 约 5 MB。

三种跑法：
    python cap_sim.py              # 卡速 × 模式 + 档位扫描 + 小规模会话级
    python cap_sim.py --tiers      # 只跑预留档位扫描
    python cap_sim.py --session    # 只跑会话级（模式切换 + 卡停顿 + 卡速随机）
"""
import argparse
import random

RAM = 8 << 30            # 8192 MiB
TIERS = (500, 800, 1000, 1500, 2000)   # bp，最低 5%
SEEDS = (1, 7, 99, 2026, 777777)


def clamp_bp(bp):
    """与插件 s5m2_plg_set_headroom_bp 一致：低于 500 夹到 500。"""
    return max(500, int(bp))


def cap_of(others, bp=500):
    # cap = 总RAM - 其他占用 - 总RAM*预留率（预留按总量算，不按其他占用算）
    return max(0, RAM - RAM * clamp_bp(bp) // 10000 - others)


def frame_bytes(rnd, mode):
    if mode == "rawjpg":
        return rnd.randint(55_000_000, 90_000_000)
    return rnd.randint(6_000_000, 16_000_000)


def run(seed, mode, drain_mbps, others, bp=500, max_shots=20000):
    """单次连拍。越界即报错，不静默放过。"""
    rnd = random.Random(seed)
    cap = cap_of(others, bp)
    held = 0
    frames = 0
    drain = drain_mbps * 1e6
    while frames < max_shots:
        size = frame_bytes(rnd, mode)
        dt = rnd.uniform(0.02, 0.12)
        held -= min(float(held), drain * dt)
        held = int(held)
        if held + size > cap:
            break
        held += size
        frames += 1
        if held > cap:
            return None, f"held {held} > cap {cap}"
    return dict(frames=frames, cap=cap, held=held), None


def run_session(seed, others, bp=500, max_shots=20000):
    """会话级：拍中在 RAW+JPG / JPG 间随机切换，卡随机停顿 1-5 拍，卡速 40-400 MB/s 随机。"""
    rnd = random.Random(seed ^ 0x5EED)
    cap = cap_of(others, bp)
    held = 0
    frames = 0
    mode = rnd.choice(("rawjpg", "jpg"))
    drain = rnd.uniform(40, 400) * 1e6
    stall = 0
    while frames < max_shots:
        if stall <= 0:
            if rnd.random() < 0.05:                 # 5% 概率换模式
                mode = rnd.choice(("rawjpg", "jpg"))
            if rnd.random() < 0.08:                 # 8% 概率卡停顿 1-5 拍
                stall = rnd.randint(1, 5)
            if rnd.random() < 0.10:                 # 10% 概率卡速跳变
                drain = rnd.uniform(40, 400) * 1e6
        size = frame_bytes(rnd, mode)
        dt = rnd.uniform(0.02, 0.12)
        if stall > 0:
            stall -= 1
        else:
            held -= min(float(held), drain * dt)
        held = int(held)
        if held + size > cap:
            break
        held += size
        frames += 1
        if held > cap:
            return None, f"held {held} > cap {cap}"
    return dict(frames=frames, cap=cap, held=held), None


def scan_basic(others):
    print(f"== 单档（5% = 500bp，其他占用 {others >> 20} MiB）==")
    print(f"{'模式':<8}{'卡速MB/s':>10}{'幅数':>10}{'池上限GiB':>12}")
    bad = 0
    for mode, speeds in (("rawjpg", (30, 60, 120, 240, 480)), ("jpg", (60, 240, 480))):
        for sp in speeds:
            res = [run(s, mode, sp, others) for s in SEEDS]
            bad += sum(1 for _, e in res if e)
            fr = [r["frames"] for r, _ in res if r]
            txt = "无限制" if min(fr) >= 20000 else str(min(fr))
            print(f"{mode:<8}{sp:>10}{txt:>10}{cap_of(others) / 2**30:>12.2f}")
    return bad


def scan_tiers(others, drain_mbps=60, mode="rawjpg"):
    print(f"\n== 档位扫描（{mode} @ {drain_mbps} MB/s，其他占用 {others >> 20} MiB）==")
    print(f"{'档位':>6}{'bp':>8}{'池上限GiB':>12}{'幅数':>8}")
    bad = 0
    for bp in TIERS:
        res = [run(s, mode, drain_mbps, others, bp) for s in SEEDS]
        bad += sum(1 for _, e in res if e)
        fr = [r["frames"] for r, _ in res if r]
        print(f"{bp / 100:>5.0f}%{bp:>8}{cap_of(others, bp) / 2**30:>12.2f}{min(fr):>8}")
    res = [run(s, mode, drain_mbps, others, 100) for s in SEEDS]
    print("  传 100bp → 夹到 " f"{clamp_bp(100)}bp，幅数 {[r['frames'] for r, _ in res if r]}"
          "（应与 5% 档一致）")
    return bad


def scan_sessions(others, bp=500, sessions=100):
    print(f"\n== 会话级（5% 档，{sessions} 会话 × {len(SEEDS)} 种子，模式切换+卡停顿+卡速随机）==")
    bad = 0
    total = 0
    worst = 0
    for s in SEEDS:
        for i in range(sessions):
            r, e = run_session(s * 1000 + i, others, bp)
            if e:
                bad += 1
                print(f"  越界 seed={s} sess={i}: {e}")
            else:
                total += r["frames"]
                worst = max(worst, r["held"])
    print(f"  会话 {len(SEEDS) * sessions} 个，累计 {total} 幅，"
          f"最大占用 {worst / 2**20:.0f} MiB，越界 {bad} 次")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiers", action="store_true")
    ap.add_argument("--session", action="store_true")
    ap.add_argument("--others-mib", type=int, default=1024)
    a = ap.parse_args()
    others = a.others_mib << 20
    bad = 0
    if a.tiers:
        bad += scan_tiers(others)
    if a.session:
        bad += scan_sessions(others)
    if not a.tiers and not a.session:
        bad += scan_basic(others)
        bad += scan_tiers(others)
        bad += scan_sessions(others, sessions=20)
    print(f"\n结论：越界 {bad} 次" + ("（通过）" if bad == 0 else "（不通过）"))
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()