# -*- coding: utf-8 -*-
"""八线程并发解析一致性验证。

每个线程持有独立的解析器实例，投喂同一段字节流，但各自使用不同的、随机的
切块粒度（包含 1 字节切分）。要求：

1. 八个线程的输出（记录序列、accepted、rejected）彼此完全一致；
2. 与单线程逐条解析（1 字节一块）的结果完全一致；
3. 多轮重复跑不出现竞态导致的抖动。

解析器没有任何类级可变状态（__slots__ 实例属性 + 模块级常量），输入字节对
所有线程只读共享，因此线程间不存在共享写；本测试用结果一致性把这一点钉死。

运行：python3 check_threads.py
"""
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import cases
from core import LengthPrefixedStream

N_THREADS = 8
ROUNDS = 20


def parse_with_sizes(data, sizes, limit=cases.MAX_PAYLOAD):
    st = LengthPrefixedStream(limit)
    out = []
    pos = 0
    for k in sizes:
        out.extend(st.feed(data[pos:pos + k]))
        pos += k
    out.extend(st.finish())
    return out, st.accepted, st.rejected


def random_sizes(length, rng):
    """随机粒度切块：大量 1~3 字节的小切点，夹杂大块，切点必然频繁落入帧中间。"""
    sizes = []
    left = length
    while left > 0:
        roll = rng.random()
        if roll < 0.4:
            step = rng.randrange(1, 4)
        elif roll < 0.8:
            step = rng.randrange(1, 64)
        else:
            step = rng.randrange(64, 5000)
        sizes.append(min(step, left))
        left -= sizes[-1]
    return sizes


def main():
    rng = random.Random(42)
    streams = [
        cases.make_stream(seed=100 + i, n_frames=120, corrupt_every=13, garbage=200)
        for i in range(4)
    ]
    # 再放一段带随机截断和大 payload 的流。
    big = cases.big_stream(77, 1 << 18)
    streams.append(big[:len(big) // 3 + 17])

    for round_id in range(ROUNDS):
        for si, data in enumerate(streams):
            limit = rng.choice((cases.MAX_PAYLOAD, 300))
            # 单线程基准：1 字节一块，逐条喂。
            baseline = parse_with_sizes(data, cases.sizes_for(len(data), 1), limit)

            per_thread_sizes = [random_sizes(len(data), rng) for _ in range(N_THREADS)]
            barrier = threading.Barrier(N_THREADS)

            def worker(tid):
                barrier.wait()           # 尽量让八个线程真正同时开跑
                return parse_with_sizes(data, per_thread_sizes[tid], limit)

            with ThreadPoolExecutor(max_workers=N_THREADS) as pool:
                results = list(pool.map(worker, range(N_THREADS)))

            for tid, res in enumerate(results):
                assert res == baseline, (
                    "round=%d stream=%d thread=%d 与单线程基准不一致"
                    % (round_id, si, tid))
            assert all(r == results[0] for r in results), "线程间结果不一致"

    recs, acc, rej = baseline
    print("ok %d 轮 × %d 线程 × %d 段流，并发结果与单线程逐条解析完全一致"
          % (ROUNDS, N_THREADS, len(streams)))
    print("   末轮基准：records=%d accepted=%d rejected=%d" % (len(recs), acc, rej))
    print("ALL THREAD CHECKS PASSED")


if __name__ == "__main__":
    main()
