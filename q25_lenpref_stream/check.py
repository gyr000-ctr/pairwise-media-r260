# -*- coding: utf-8 -*-
"""验收：只断行为（与只读参照一致 / 任意切分 / 非法输入被拒 / 资源与吞吐）。"""
import time
import tracemalloc

import cases
from core import LengthPrefixedStream
from core.gold import LengthPrefixedStream as GoldStream


def run(cls, data, sizes, limit=cases.MAX_PAYLOAD):
    st = cls(limit)
    recs = []
    pos = 0
    for k in sizes:
        recs.extend(st.feed(data[pos:pos + k]))
        pos += k
    recs.extend(st.finish())
    return recs, st.rejected, st.accepted


def main():
    seen = 0
    for seed in (11, 12, 13):
        data = cases.make_stream(seed, 60, 17, 300)
        for limit in (cases.MAX_PAYLOAD, 300):
            want, want_rej, want_acc = run(GoldStream, data, [len(data)], limit)
            for step in (1, 5, 97, 4096):
                got, got_rej, got_acc = run(
                    LengthPrefixedStream, data, cases.sizes_for(len(data), step), limit)
                assert got == want, "上限 %d、切块 %d：记录序列与参照不一致" % (limit, step)
                assert got_rej == want_rej, "上限 %d、切块 %d：拒绝计数 %d != 参照 %d" % (
                    limit, step, got_rej, want_rej)
                assert got_acc == want_acc, "上限 %d、切块 %d：接纳计数与参照不一致" % (limit, step)
                seen += len(got)

    data = cases.big_stream(21, 8 << 20)
    blocks = cases.blocks(data, 4096)
    total = sum(len(b) for b in blocks)
    del data

    tracemalloc.start()
    st = LengthPrefixedStream()
    for b in blocks:
        part = st.feed(b)
        del part
    st.finish()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak <= 48 * 1024, "峰值额外内存 %d 字节超过 48 KB" % peak

    t0 = time.perf_counter()
    st = LengthPrefixedStream()
    for b in blocks:
        st.feed(b)
    st.finish()
    dt = time.perf_counter() - t0
    mbs = (total / 1048576.0) / dt
    assert mbs >= 20.0, "吞吐 %.2f MB/s 低于 20 MB/s" % mbs

    good = cases.frame_of(b"\x01\x02\x03", 7, 5)
    bad = cases.bad_crc(cases.frame_of(b"\xde\xad", 1, 6))
    st = LengthPrefixedStream()
    got = st.feed(b"zz" + bad + good)
    assert [p for _, _, p in got] == [b"\x01\x02\x03"], "坏记录之后的好记录未被接纳"
    assert st.rejected >= 1, "坏记录未被拒绝"
    got = st.feed(good)
    assert [p for _, _, p in got] == [b"\x01\x02\x03"], "拒绝坏记录后入口不可用"

    st = LengthPrefixedStream()
    assert st.feed(good[:-1]) == [], "残记录不该被接纳"
    st.finish()
    assert st.rejected == 1, "尾部残记录未被拒绝（%d）" % st.rejected

    print("records=%d peak=%.1f KiB throughput=%.1f MB/s rejected=%d"
          % (seen, peak / 1024.0, mbs, st.rejected))


if __name__ == "__main__":
    main()
