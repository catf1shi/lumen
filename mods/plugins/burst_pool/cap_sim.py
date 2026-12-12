#!/usr/bin/env python3
"""按字节 + 边拍边写的准入仿真：不预测总张数，只守"瞬时占用 <= 池上限"。
准入用这一幅的真实字节（对应 SMU 分配点的 size），不是 EWMA 预测。
用法: python cap_sim.py
"""
import random

RAM = 8 << 30   # 8192 MiB
STRIDE = 0x1450


def cap_of(others):
    # cap = 总RAM - 其他占用 - 总RAM*5% (5% 按总量算, 不按其他占用算)
    return max(0, RAM - RAM // 20 - others)


def run(seed, mode, drain_mbps, others, max_shots=20000):
    rnd = random.Random(seed)
    cap = cap_of(others)
    held = 0
    frames = 0
    drain = drain_mbps * 1e6
    while frames < max_shots:
        size = (rnd.randint(55_000_000, 90_000_000) if mode == 'rawjpg'
                else rnd.randint(6_000_000, 16_000_000))
        dt = rnd.uniform(0.02, 0.12)
        held -= min(float(held), drain * dt)
        held = int(held)
        if held + size > cap:
            break
        held += size
        frames += 1
        if held > cap:
            return None, f'held {held} > cap {cap}'
    return dict(frames=frames, cap=cap, held=held), None


def main():
    bad = 0
    seeds = [1, 7, 99, 2026, 777777]
    for name, mode, mbps in (('RAW+JPG 60MB/s', 'rawjpg', 60), ('RAW+JPG 300MB/s', 'rawjpg', 300),
                             ('JPG 60MB/s', 'jpg', 60), ('JPG 300MB/s', 'jpg', 300)):
        outs = []
        for s in seeds:
            r, err = run(s, mode, mbps, others=1 << 30)
            if err:
                bad += 1
                print('  BUG', name, 'seed', s, err)
                continue
            outs.append(r['frames'])
        print(f'{name:16s} ' + ', '.join(str(x) for x in outs))
    for name, mode in (('RAW+JPG', 'rawjpg'), ('JPG', 'jpg')):
        print(f'{name} 随卡速: ', end='')
        for mb in (30, 60, 120, 240, 480):
            r, _ = run(1, mode, mb, others=1 << 30)
            print(f'{mb}MB/s->{r["frames"]}  ', end='')
        print()
    print('BUGS', bad)


if __name__ == '__main__':
    main()
