# -*- coding: utf-8 -*-
"""验收：只断行为（与只读参照一致 / 分片顺序无关 / 非法输入被拒 / 资源）。"""
import tracemalloc

import cases
from core import ShardMerger
from core.gold import ShardMerger as GoldMerger


def feed(cls, data, step):
    acc = cls()
    pos = 0
    n = len(data)
    while pos < n:
        acc.push(data[pos:pos + step])
        pos += step
    return acc.finish(), acc


def close(got, want, where):
    assert abs(got - want) <= 1e-12 * max(1.0, abs(want)), \
        "%s 相对误差 %.3e 超过 1e-12" % (where, abs(got - want) / max(1.0, abs(want)))


def compare(got, want, where):
    assert got[0] == want[0], "%s 条数 %d != 参照 %d" % (where, got[0], want[0])
    assert got[2] == want[2], "%s 最小值 %r != 参照 %r" % (where, got[2], want[2])
    assert got[3] == want[3], "%s 最大值 %r != 参照 %r" % (where, got[3], want[3])
    close(got[1], want[1], where + " 总和")
    assert [it[0] for it in got[4]] == [it[0] for it in want[4]], "%s 键集合与参照不一致" % where
    for g, w in zip(got[4], want[4]):
        assert g[1] == w[1], "%s 键 %d 条数 %d != 参照 %d" % (where, g[0], g[1], w[1])
        close(g[2], w[2], "%s 键 %d 之和" % (where, g[0]))


def main():
    main_snap = None
    for seed in (31, 32, 33):
        data = cases.encode(cases.adversarial(seed))
        want, want_acc = feed(GoldMerger, data, len(data))
        for step in (3, 11, 1024, len(data)):
            got, acc = feed(ShardMerger, data, step)
            compare(got, want, "种子 %d 切块 %d" % (seed, step))
            assert acc.rejected == want_acc.rejected, "种子 %d 切块 %d 拒绝计数不一致" % (seed, step)
            main_snap = got

    streams = cases.shard_streams(41)
    whole = b"".join(streams)
    want, _ = feed(GoldMerger, whole, len(whole))
    states = []
    for s in streams:
        acc = ShardMerger()
        for b in cases.blocks(s, 64):
            acc.push(b)
        states.append(acc)
    for order in (list(range(len(states))), list(reversed(range(len(states)))),
                  [2, 0, 4, 1, 3]):
        merged = ShardMerger()
        for idx in order:
            merged.merge(states[idx])
        compare(merged.snapshot(), want, "分片顺序 %r" % (order,))
        assert merged.rejected == want_acc.rejected

    data = cases.encode(cases.poisoned(51)) + b"\x01\x02\x03\x04\x05"
    want, gold = feed(GoldMerger, data, 4096)
    got, acc = feed(ShardMerger, data, 7)
    compare(got, want, "畸形分片")
    assert acc.rejected == gold.rejected and acc.rejected >= 6, \
        "非法记录未被拒绝（%d != %d）" % (acc.rejected, gold.rejected)

    acc = ShardMerger()
    acc.push(cases.encode(((0, 1.0, 0), (1, 2.0, 0))))
    acc.push(b"\x00\x00")
    acc.finish()
    snap = acc.snapshot()
    assert snap[0] == 2 and abs(snap[1] - 3.0) <= 1e-12, "残片之后入口不可用"
    assert acc.rejected == 1, "残片未被拒绝（%d）" % acc.rejected

    data = cases.encode(cases.noise(61))
    blocks = cases.blocks(data, 1024)
    tracemalloc.start()
    m = ShardMerger()
    for b in blocks:
        m.push(b)
    m.finish()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak <= 32 * 1024, "峰值额外内存 %d 字节超过 32 KB" % peak

    print("records=%d keys=%d peak=%.1f KiB rejected=%d"
          % (main_snap[0], len(main_snap[4]), peak / 1024.0, acc.rejected))


if __name__ == "__main__":
    main()
