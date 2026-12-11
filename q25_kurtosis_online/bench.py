# -*- coding: utf-8 -*-
"""只打印指标：累计速率与峰值常驻内存。"""
import time
import tracemalloc

import cases
from core import KurtosisOnline


def main():
    vals = cases.long_stream(9, 1 << 19)

    tracemalloc.start()
    m = KurtosisOnline()
    for v in vals:
        m.update(v)
    res = m.result()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    t0 = time.perf_counter()
    m = KurtosisOnline()
    for v in vals:
        m.update(v)
    m.result()
    dt = time.perf_counter() - t0

    print("count=%d mean=%.9f m2=%.6f m4=%.6f" % (res[0], res[1], res[2], res[4]))
    print("rate=%.0f samples/s" % (len(vals) / dt))
    print("peak=%.1f KiB" % (peak / 1024.0))


if __name__ == "__main__":
    main()
