# -*- coding: utf-8 -*-
"""只打印指标：重放流吞吐与峰值额外内存。"""
import time
import tracemalloc

import cases
from core import SegmentReplay


def main():
    segs = cases.make_segments(3, 256, 32)
    one = cases.stream_of(segs)

    tracemalloc.start()
    st = SegmentReplay()
    for _ in range(200):
        st.push(one)
    res = st.result()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    t0 = time.perf_counter()
    st = SegmentReplay()
    for _ in range(400):
        st.push(one)
    st.result()
    dt = time.perf_counter() - t0

    print("count=%d sum=%d replayed=%d" % (res[0], res[1], st.replayed))
    print("throughput=%.2f MB/s" % ((len(one) * 400 / 1048576.0) / dt))
    print("peak_extra=%.1f KiB" % (peak / 1024.0))


if __name__ == "__main__":
    main()
