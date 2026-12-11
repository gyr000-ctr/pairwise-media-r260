# -*- coding: utf-8 -*-
"""八线程并发更新一致性验证（提示词硬性条款）。

两种并发形态都钉死：

1. 八个线程在**同一个** KurtosisOnline 实例上并发 ``update``（交错下标
   分区与连续切片分区各跑若干轮，线程间用 Barrier 尽量同时开跑），
   结果必须：样本数正确、与单线程逐条喂同一序列的结果在 1e-13 内一致、
   与只读 Decimal-80 参照在 1e-13 内一致，且多轮无抖动。
2. 八个线程各持独立实例累计自己那一份，主线程按固定顺序 merge，
   结果同样与单线程整体一致。

实现里每个实例一把可重入锁，所有读改写在锁内完成；状态只有不可变
Decimal/int 标量，模块级无可变共享，因此不存在丢失更新或数据竞争。

运行：python3 check_threads.py
"""
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import cases
from core import KurtosisOnline
from core.gold import KurtosisOnline as GoldKurtosis

THREADS = 8
ROUNDS = 12
N = 40000
STRICT = 1e-13


def rel_err(got, want):
    return abs(got - want) / max(1.0, abs(want))


def main():
    rng = random.Random(314159)
    values = [1e8 + 0.5 * rng.expovariate(1.0) for _ in range(N)]

    want = GoldKurtosis()
    for v in values:
        want.update(v)
    want_res = want.result()

    seq = KurtosisOnline()
    for v in values:
        seq.update(v)
    seq_res = seq.result()
    assert seq_res[0] == N
    for i in range(1, 5):
        assert rel_err(seq_res[i], want_res[i]) <= STRICT, \
            "单线程基线 %s 对参照超差 %.3e" % (i, rel_err(seq_res[i], want_res[i]))

    barrier = threading.Barrier(THREADS + 1)

    for round_id in range(ROUNDS):
        m = KurtosisOnline()

        def worker(tid):
            barrier.wait()
            if round_id % 2 == 0:
                # 交错分区：同一时刻各线程写下标交错的样本，最大化交错
                for i in range(tid, N, THREADS):
                    m.update(values[i])
            else:
                # 连续切片分区
                seg = N // THREADS
                lo = tid * seg
                hi = N if tid == THREADS - 1 else lo + seg
                for i in range(lo, hi):
                    m.update(values[i])

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(THREADS)]
        for t in threads:
            t.start()
        barrier.wait()
        for t in threads:
            t.join()

        got = m.result()
        assert got[0] == N, "round %d 样本数 %d != %d" % (round_id, got[0], N)
        assert m.rejected == 0
        for i, name in enumerate(("mean", "m2", "m3", "m4"), start=1):
            e_gold = rel_err(got[i], want_res[i])
            e_seq = rel_err(got[i], seq_res[i])
            assert e_gold <= STRICT, "round=%d %s 对 gold 误差 %.3e" % (round_id, name, e_gold)
            assert e_seq <= STRICT, "round=%d %s 对单线程误差 %.3e" % (round_id, name, e_seq)

    # 每线程独立实例 + 线程池并发构造 + 主线程归并
    groups = [values[i::THREADS] for i in range(THREADS)]

    def build(chunk):
        st = KurtosisOnline()
        for v in chunk:
            st.update(v)
        return st

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        states = list(pool.map(build, groups))
    merged = KurtosisOnline()
    for st in states:
        merged.merge(st)
    got = merged.result()
    assert got[0] == N
    for i in range(1, 5):
        assert rel_err(got[i], want_res[i]) <= STRICT, \
            "独立实例归并 %d 对 gold 超差 %.3e" % (i, rel_err(got[i], want_res[i]))

    print("ok: %d 轮 × %d 线程共享实例并发更新 + 1 轮 %d 路独立归并，"
          "结果与单线程逐条/gold 一致（阈值 %.0e，n=%d）"
          % (ROUNDS, THREADS, THREADS, STRICT, N))
    print("ALL THREAD CHECKS PASSED")


if __name__ == "__main__":
    main()
