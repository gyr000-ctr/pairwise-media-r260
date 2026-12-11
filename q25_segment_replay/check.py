# -*- coding: utf-8 -*-
"""验收：只断行为（与只读参照逐位一致 / 重放与顺序无关 / 非法被拒 / 资源与吞吐）。"""
import random
import time
import tracemalloc

import cases
from core import SegmentReplay
from core.gold import SegmentReplay as GoldReplay


def collect(cls, parts):
    st = cls()
    for p in parts:
        st.push(p)
    return st


def main():
    segs = cases.make_segments(71, 64, 64)
    stream = cases.stream_of(segs, 9, 3)
    gold = collect(GoldReplay, [stream])
    want = gold.result()
    assert want[0] == 64 * 64, "参照样本数异常：%d" % want[0]

    for step in (1, 7, 43, 44, 4096):
        st = collect(SegmentReplay, cases.blocks(stream, step))
        assert st.result() == want, "切块 %d 下汇总输出与参照不一致" % step
        assert st.missing() == (), "切块 %d 下缺失分段计数异常" % step
        assert st.rejected == gold.rejected, "切块 %d 下拒绝计数 %d != 参照 %d" % (
            step, st.rejected, gold.rejected)
        assert st.replayed == 0 and st.conflicts == 0

    rng = random.Random(9)
    order = list(segs)
    rng.shuffle(order)
    st = SegmentReplay()
    pushes = 0
    for seg in order:
        for _ in range(rng.randrange(1, 4)):
            st.push(seg)
            pushes += 1
    assert st.result() == want, "乱序多次重放后汇总输出与参照不一致"
    assert st.replayed == pushes - len(segs), "重放计数 %d != 期望 %d" % (
        st.replayed, pushes - len(segs))
    assert st.conflicts == 0 and st.missing() == ()

    alt = cases.segment(3, 64, [1, 2, 3, 4])
    st = collect(SegmentReplay, [stream])
    st.push(alt)
    assert st.conflicts == 1, "内容不同的同号分段未被判为冲突（%d）" % st.conflicts
    assert st.result() == want, "冲突分段改动了已接纳的汇总"

    broken = b"".join([segs[0],
                       cases.mutate_crc(segs[1]),
                       b"\x00\x11\x22",
                       segs[2],
                       cases.mutate_reserved(segs[3]),
                       cases.mutate_id(segs[4]),
                       cases.mutate_sum(segs[5]),
                       segs[6]])
    st = collect(SegmentReplay, [broken])
    assert st.rejected >= 4, "非法分段未被拒绝（%d）" % st.rejected
    assert st.result() == collect(GoldReplay, [b"".join([segs[0], segs[2], segs[6]])]).result(), \
        "拒绝非法分段后已接纳的汇总被改动"
    st.push(segs[1])
    assert st.result() == collect(GoldReplay, [b"".join([segs[0], segs[1], segs[2], segs[6]])]).result(), \
        "拒绝非法分段后入口不可用"

    half = collect(SegmentReplay, [b"".join(segs[0::2])])
    assert half.missing() == tuple(range(1, 64, 2)), "缺失分段集合与期望不一致"
    assert collect(SegmentReplay, []).missing() == (), "空状态缺失分段应为空"

    big = cases.make_segments(73, 256, 32)
    one = cases.stream_of(big)

    tracemalloc.start()
    st = SegmentReplay()
    for _ in range(200):
        st.push(one)
    res = st.result()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak <= 128 * 1024, "峰值额外内存 %d 字节超过 128 KB" % peak
    assert res == collect(GoldReplay, [one]).result(), "大分段集汇总与参照不一致"
    assert st.replayed == 199 * len(big), "重放计数 %d != %d" % (st.replayed, 199 * len(big))

    t0 = time.perf_counter()
    st = SegmentReplay()
    for _ in range(400):
        st.push(one)
    st.result()
    dt = time.perf_counter() - t0
    mbs = (len(one) * 400 / 1048576.0) / dt
    assert mbs >= 12.0, "吞吐 %.2f MB/s 低于 12 MB/s" % mbs

    print("count=%d segments=%d peak=%.1f KiB throughput=%.1f MB/s"
          % (res[0], len(big), peak / 1024.0, mbs))


if __name__ == "__main__":
    main()
