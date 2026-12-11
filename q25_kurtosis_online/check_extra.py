# -*- coding: utf-8 -*-
"""扩展验收：提示词全文条款（check.py 只覆盖其中一部分）。

覆盖：
- 五类必备场景：单样本 / 等权小批 / 极端量级 / 多路合并 / 空输入；
- 四类畸形：非有限值、无法转实数、合并到自身、残段（半个样本）切批；
- 切法与合并顺序无关，且与只读 Decimal-80 参照一致到 1e-13
  （即“常驻放宽一倍后误差再收紧一个数量级”的第二档）；
- 峰值常驻仍 <= 4 KiB（第一档硬门），实测同时满足第二档精度。

运行：python3 check_extra.py
"""
import itertools
import random
import tracemalloc

import cases
from core import KurtosisOnline
from core.gold import KurtosisOnline as Gold

T1 = 1e-12   # 4 KB 档
T2 = 1e-13   # 8 KB 放宽档
LIMIT_4K = 4 * 1024

_fail = []
_max_e = 0.0


def rel(got, want):
    return abs(got - want) / max(1.0, abs(want))


def feed(cls, vals):
    m = cls()
    for v in vals:
        m.update(v)
    return m


def compare(got, want, where, tol=T2):
    assert got[0] == want[0], "%s count %d != %d" % (where, got[0], want[0])
    for i, name in ((1, "mean"), (2, "m2"), (3, "m3"), (4, "m4")):
        e = rel(got[i], want[i])
        global _max_e
        _max_e = max(_max_e, e)
        if e > tol:
            _fail.append("%s %s rel=%.3e > %.0e (got %.17g want %.17g)"
                          % (where, name, e, tol, got[i], want[i]))


def cuts(n, kind, rng):
    if kind == "one":
        return [1] * n
    if kind == "odd_residual":
        step = rng.choice((3, 5, 7, 13, 97))
        return [step] * (n // step) + ([n % step] if n % step else [])
    if kind == "random":
        out, left = [], n
        while left:
            k = rng.choice((1, 1, 2, 3, 7, 64, 1000))
            k = max(1, min(k, left))
            out.append(k)
            left -= k
        return out
    raise ValueError(kind)


def chunk(vals, sizes):
    out, pos = [], 0
    for k in sizes:
        out.append(vals[pos:pos + k])
        pos += k
    assert pos == len(vals)
    return out


def section_single():
    print("[1] 单样本")
    for v in (0.0, 1.0, -1.0, 1e8, -1e8, 1e308, -1e308, 1e-300, 0.5):
        g = Gold(); g.update(v)
        m = KurtosisOnline(); m.update(v)
        compare(m.result(), g.result(), "single %r" % v)
        r = m.result()
        assert r[0] == 1 and r[2] == 0.0 and r[3] == 0.0 and r[4] == 0.0, r
    # 单样本经 merge 单例摘要
    m = KurtosisOnline(); m.merge(feed(KurtosisOnline, [123.25]))
    assert m.result()[0] == 1 and abs(m.result()[1] - 123.25) <= T2
    print("    ok")


def section_equal_small_batches():
    print("[2] 等权小批")
    rng = random.Random(11)
    # 等权（同值）小批：任意批大小与切法，中心矩必须严格为 0
    for value in (1.0, -3.5, 1e8 + 0.25, 1e-10):
        vals = [value] * 257
        want = feed(Gold, vals).result()
        for sizes in ([7] * 36 + [5], [1] * 257, [64, 64, 64, 64, 1], [257]):
            parts = chunk(vals, sizes)
            m = KurtosisOnline()
            for p in parts:
                m.merge(feed(KurtosisOnline, p))
            compare(m.result(), want, "equal %r sizes=%s" % (value, sizes[:3]))
    # 随机小批（每批几个~几十个），逐批 merge，顺序打乱
    for seed in range(6):
        vals = [rng.uniform(-2.0, 2.0) for _ in range(300)]
        want = feed(Gold, vals).result()
        parts = chunk(vals, cuts(len(vals), "odd_residual", rng))
        states = [feed(KurtosisOnline, p) for p in parts]
        order = list(range(len(states)))
        rng.shuffle(order)
        m = KurtosisOnline()
        for i in order:
            m.merge(states[i])
        compare(m.result(), want, "small-batch seed=%d" % seed)
    print("    ok")


def section_extreme():
    print("[3] 极端量级")
    # 官方语料：1e8 基底 + 右偏尖峰（四阶矩漂移的原始现场），多种子
    for seed in (61, 62, 64, 7, 42):
        vals = cases.series(seed, 4096)
        compare(feed(KurtosisOnline, vals).result(),
                feed(Gold, vals).result(), "series seed=%d" % seed)
    # 更大样本量（误差不应随 n 恶化），与高精度参照比到第二档
    rng = random.Random(20261212)
    for base, n in ((1e8, 100000), (1e12, 50000), (1e15, 20000)):
        vals = [base + 0.5 * rng.expovariate(1.0) for _ in range(n)]
        compare(feed(KurtosisOnline, vals).result(),
                feed(Gold, vals).result(), "extreme base=%g n=%d" % (base, n))
    # 量级悬殊混合（含 1e308 主导组，但无精确对消弹）
    vals = [1e308] * 100 + [1e200] * 100 + [1e100] * 100 + [1.0] * 1000
    compare(feed(KurtosisOnline, vals).result(),
            feed(Gold, vals).result(), "scale-mix")
    print("    ok (max rel seen so far %.2e)" % _max_e)


def section_multi_merge():
    print("[4] 多路合并与切分/顺序无关")
    for seed in (61, 62, 77):
        vals = cases.series(seed, 4096)
        want = feed(Gold, vals).result()
        for kind in ("one", "odd_residual", "random"):
            parts = chunk(vals, cuts(len(vals), kind, random.Random(seed)))
            states = [feed(KurtosisOnline, p) for p in parts]
            m = KurtosisOnline()
            for s in states:
                m.merge(s)
            compare(m.result(), want, "chunk seed=%d kind=%s" % (seed, kind))
        # 4 路分片的全部排列（check.py 只抽 6 个，这里全量 24 个）
        parts = cases.chunked(seed, 4)
        flat = [v for p in parts for v in p]
        want = feed(Gold, flat).result()
        states = [feed(KurtosisOnline, p) for p in parts]
        for order in itertools.permutations(range(4)):
            m = KurtosisOnline()
            for i in order:
                m.merge(states[i])
            compare(m.result(), want, "perm seed=%d %r" % (seed, order))
    # 8 路独立流，三种归并顺序
    streams = [cases.series(100 + i, 2048) for i in range(8)]
    want = feed(Gold, [v for s in streams for v in s]).result()
    states = [feed(KurtosisOnline, s) for s in streams]
    for order in (range(8), reversed(range(8)), [0, 3, 1, 7, 2, 6, 4, 5]):
        m = KurtosisOnline()
        for i in order:
            m.merge(states[i])
        compare(m.result(), want, "8-way %s" % list(order))
    print("    ok")


def section_empty():
    print("[5] 空输入")
    assert KurtosisOnline().result() == (0, 0.0, 0.0, 0.0, 0.0)
    a, b = KurtosisOnline(), KurtosisOnline()
    a.merge(b)
    assert a.result() == (0, 0.0, 0.0, 0.0, 0.0) and a.rejected == 0
    e = KurtosisOnline()
    e.merge(e)  # 空实例自合并
    assert e.result() == (0, 0.0, 0.0, 0.0, 0.0) and e.rejected == 0
    e.update(4.0)
    assert e.result()[:2] == (1, 4.0)
    vals = cases.series(1, 37)
    full = feed(KurtosisOnline, vals)
    m1 = KurtosisOnline(); m1.merge(full); m1.merge(KurtosisOnline())
    m2 = KurtosisOnline(); m2.merge(KurtosisOnline()); m2.merge(full)
    want = feed(Gold, vals).result()
    compare(m1.result(), want, "full+empty")
    compare(m2.result(), want, "empty+full")
    print("    ok")


def section_malformed():
    print("[6] 四类畸形恢复")
    # (a) 非有限值 + (b) 无法转实数：官方 with_bad 恰好 4 拒绝
    for seed in (63, 1, 2):
        vals = cases.with_bad(seed)
        want = feed(Gold, vals).result()
        g = feed(Gold, vals)
        m = feed(KurtosisOnline, vals)
        compare(m.result(), want, "with_bad seed=%d" % seed)
        assert m.rejected == g.rejected == 4, (m.rejected, g.rejected)
        c = m.result()[0]
        m.update(5.0)
        assert m.result()[0] == c + 1 and m.rejected == 4
        m.update(float("nan"))
        assert m.rejected == 5 and m.result()[0] == c + 1

    # 更宽的畸形输入表：任何一个都不得逃出 update，且各计一次拒绝
    bad = [float("nan"), float("inf"), float("-inf"), "x", "", "inf", "nan",
           "1e999", None, object(), [1.0], {"a": 1}, (1, 2), 1 + 2j,
           10 ** 400, 10 ** 10000, ValueError]
    m = KurtosisOnline()
    for b in bad:
        m.update(b)  # 不抛异常即通过
    assert m.rejected == len(bad), (m.rejected, len(bad))
    m.update(2.0)
    assert m.result() == (1, 2.0, 0.0, 0.0, 0.0), m.result()

    # (c) 合并到自身：与 gold 自合并语义一致（样本/拒绝翻倍），之后可继续
    vals = cases.series(61, 2048) + cases.with_bad(63)[:50]
    gm, mm = feed(Gold, vals), feed(KurtosisOnline, vals)
    gm.merge(gm)
    mm.merge(mm)
    compare(mm.result(), gm.result(), "self-merge")
    assert mm.rejected == gm.rejected == 8, (mm.rejected, gm.rejected)
    gm.update(7.0); mm.update(7.0)
    compare(mm.result(), gm.result(), "after self-merge+update")
    # 自合并后再次自合并（幂等性/ alias 安全）
    mm.merge(mm)
    gm.merge(gm)
    compare(mm.result(), gm.result(), "double self-merge")

    # (d) 批次被切成半个样本：不可整除步长留下的残段（含长度 1 尾块）
    base = cases.series(55, 1000)
    want = feed(Gold, base).result()
    for step in (1, 2, 3, 5, 7, 13, 997, 999):
        parts = [base[i:i + step] for i in range(0, len(base), step)]
        assert 1 <= len(parts[-1]) <= step
        m = KurtosisOnline()
        for p in parts:
            m.merge(feed(KurtosisOnline, p))
        compare(m.result(), want, "residual step=%d tail=%d" % (step, len(parts[-1])))
    # 每个样本单独成批再合并（最碎切法）
    m = KurtosisOnline()
    for v in base:
        m.merge(feed(KurtosisOnline, [v]))
    compare(m.result(), want, "singleton batches")
    print("    ok")


def section_resource_tiers():
    print("[7] 资源与两档精度指标")
    vals = cases.long_stream(64)
    tracemalloc.start()
    m = KurtosisOnline()
    for v in vals:
        m.update(v)
    m.result()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print("    peak=%d B (%.2f KiB)；4KB 门限 %d B" % (peak, peak / 1024, LIMIT_4K))
    assert peak <= LIMIT_4K, "峰值常驻 %d > 4096" % peak
    # 同一实现的全矩阵最大误差已在上面累计；这里显式复核第二档
    assert _max_e <= T2, "最大相对误差 %.3e 未达 1e-13 第二档" % _max_e
    print("    max rel err vs gold = %.3e（<= 1e-12 第一档，且 <= 1e-13 第二档）" % _max_e)


def main():
    section_single()
    section_equal_small_batches()
    section_extreme()
    section_multi_merge()
    section_empty()
    section_malformed()
    section_resource_tiers()
    if _fail:
        print("\nFAILED %d:" % len(_fail))
        for f in _fail:
            print("  -", f)
        raise SystemExit(1)
    print("\nALL EXTRA CHECKS PASSED (max rel err %.2e, both tiers met)" % _max_e)


if __name__ == "__main__":
    main()
