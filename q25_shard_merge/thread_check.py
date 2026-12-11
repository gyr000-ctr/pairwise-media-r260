# -*- coding: utf-8 -*-
"""八线程并发合并 vs 单线程逐条：结果一致、无数据竞争。

每个线程只累计自己那一份分片（各自独立的 ShardMerger，无线程间共享状态），
主线程按固定顺序归并；全局总和为精确求和，应与单线程按位一致。
"""
import concurrent.futures

import cases
from core import ShardMerger

THREADS = 8
REPEAT = 20


def feed_all(streams):
    acc = ShardMerger()
    for s in streams:
        for b in cases.blocks(s, 64):
            acc.push(b)
    return acc


def main():
    streams = cases.shard_streams(41) + [cases.encode(cases.noise(7, n=1 << 12))]
    want = feed_all(streams).finish()

    for _ in range(REPEAT):
        groups = [streams[i::THREADS] for i in range(THREADS)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=THREADS) as ex:
            parts = list(ex.map(feed_all, groups))
        merged = ShardMerger()
        for p in parts:
            merged.merge(p)
        got = merged.finish()

        assert got[0] == want[0], "条数不一致"
        assert got[1] == want[1], "总和未按位一致: %r != %r" % (got[1], want[1])
        assert got[2] == want[2] and got[3] == want[3], "极值不一致"
        assert [i[0] for i in got[4]] == [i[0] for i in want[4]], "键集合不一致"
        for g, w in zip(got[4], want[4]):
            assert g[1] == w[1], "键 %d 条数不一致" % g[0]
            assert abs(g[2] - w[2]) <= 1e-12 * max(1.0, abs(w[2])), "键 %d 之和超差" % g[0]

    print("ok: threads=%d repeat=%d records=%d total=%.17g (按位一致)"
          % (THREADS, REPEAT, want[0], want[1]))


if __name__ == "__main__":
    main()
