# -*- coding: utf-8 -*-
"""只打印指标：吞吐与峰值额外内存。"""
import time
import tracemalloc

import cases
from core import ShardMerger


def main():
    data = cases.encode(cases.noise(5))
    blocks = cases.blocks(data, 1024)
    total = sum(len(b) for b in blocks)

    tracemalloc.start()
    m = ShardMerger()
    for b in blocks:
        m.push(b)
    m.finish()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    t0 = time.perf_counter()
    m = ShardMerger()
    for b in blocks:
        m.push(b)
    m.finish()
    dt = time.perf_counter() - t0

    snap = m.snapshot()
    print("records=%d total=%.6e rejected=%d" % (snap[0], snap[1], m.rejected))
    print("throughput=%.2f MB/s" % ((total / 1048576.0) / dt))
    print("peak_extra=%.1f KiB" % (peak / 1024.0))


if __name__ == "__main__":
    main()
