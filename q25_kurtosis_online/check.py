# -*- coding: utf-8 -*-
"""验收：只断行为（与只读参照一致 / 合并顺序不变 / 非法输入被拒 / 资源）。"""
import itertools
import tracemalloc

import cases
from core import KurtosisOnline
from core.gold import KurtosisOnline as GoldKurtosis

_NAMES = ((1, "均值"), (2, "二阶中心矩"), (3, "三阶中心矩"), (4, "四阶中心矩"))


def feed(cls, values):
    m = cls()
    for v in values:
        m.update(v)
    return m


def close(got, want, where):
    err = abs(got - want) / max(1.0, abs(want))
    assert err <= 1e-12, "%s 相对误差 %.3e 超过 1e-12" % (where, err)


def compare(got, want, where):
    assert got[0] == want[0], "%s 样本数 %d != 参照 %d" % (where, got[0], want[0])
    for idx, name in _NAMES:
        close(got[idx], want[idx], "%s %s" % (where, name))


def main():
    vals = cases.series(61)
    want = feed(GoldKurtosis, vals).result()
    got = feed(KurtosisOnline, vals).result()
    compare(got, want, "顺序累计")
    main_res = got

    parts = cases.chunked(62, 4)
    flat = [v for p in parts for v in p]
    want = feed(GoldKurtosis, flat).result()
    states = [feed(KurtosisOnline, p) for p in parts]
    for order in list(itertools.permutations(range(4)))[:6]:
        merged = KurtosisOnline()
        for idx in order:
            merged.merge(states[idx])
        compare(merged.result(), want, "合并顺序 %r" % (order,))
    compare(feed(KurtosisOnline, flat).result(), want, "切批后整体累计")

    vals = cases.with_bad(63)
    want = feed(GoldKurtosis, vals).result()
    m = feed(KurtosisOnline, vals)
    got = m.result()
    assert got[0] == want[0], "含非法值的样本数 %d != 参照 %d" % (got[0], want[0])
    compare(got, want, "含非法值")
    assert m.rejected == 4, "非法值未被拒绝（%d）" % m.rejected
    m.update(5.0)
    assert m.result()[0] == want[0] + 1, "拒绝非法值后入口不可用"

    vals = cases.long_stream(64)
    tracemalloc.start()
    m = KurtosisOnline()
    for v in vals:
        m.update(v)
    m.result()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak <= 4 * 1024, "峰值常驻内存 %d 字节超过 4 KB" % peak

    print("count=%d mean=%.9f m2=%.6f m3=%.6f m4=%.6f peak=%.1f KiB"
          % (main_res[0], main_res[1], main_res[2], main_res[3], main_res[4],
             peak / 1024.0))


if __name__ == "__main__":
    main()
