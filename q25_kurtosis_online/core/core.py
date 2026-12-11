# -*- coding: utf-8 -*-
"""在线四阶中心矩聚合器。

契约（与 ``core.gold.KurtosisOnline`` 的行为对齐）：

- ``result()`` 返回五元组 ``(count, mean, m2, m3, m4)``，其中
  ``m_k = Σ (x - mean)^k`` 是**未归一化**的中心矩之和；空输入返回
  ``(0, 0.0, 0.0, 0.0, 0.0)``。
- ``update(x)`` 只接纳有限、可转成实数且绝对值不超过 ``_MAX_ABS`` 的值；
  其余输入（NaN、±Inf、无法 ``float()`` 的对象、过大整数等）一律计入
  ``rejected`` 且不抛异常，之后入口仍可继续使用。
- ``merge(other)`` 把另一份独立状态按样本多重集并入；``merge(self)``
  （合并到自身）等价于把当前样本集复制一遍，不崩溃、不丢状态。
- 状态只保留 ``(n, mean, M2, M3, M4)`` 五个标量，不保存任何样本，
  因而常驻内存与样本量无关。

数值方法
~~~~~~~~

把每个单样本看成一个 ``n=1, mean=x, M2=M3=M4=0`` 的摘要，任意批次/分片
状态都是同一结构的摘要；合并两个摘要使用 Chan/Pébay 的高阶中心矩并行
合并恒等式（见 :func:`_combine`）。逐条 ``update`` 就是与单样本摘要做
左折叠，批次切分、合并顺序、乱序重送只改变结合次序；在高精度十进制
运算下不同次序的差异远低于最终 ``float`` 的一个 ULP，因此切法漂移被
彻底消除，结果与只读 Decimal-80 参照一致到双精度舍入量级。

并发
~~~~

每个实例一把可重入锁，所有读改写与 ``result()`` 快照都在锁内完成；
状态字段只引用不可变的 ``Decimal``/``int``，八线程并发 ``update`` 不会
丢失更新或出现数据竞争。模块级没有任何可变共享状态。
"""

import math
import threading
from decimal import Decimal, getcontext, localcontext

# 累加精度：60 位十进制有效数字相对双精度（约 16 位）有 40+ 位余量，
# 即使极端量级下合并公式出现大幅相消，最终转回 float 仍远优于 1e-13。
# 模块导入时设置主线程上下文；每次运算还会在 localcontext 内显式钉住
# 该精度——decimal 上下文是线程局部的，不能依赖导入时的全局设置
# （八线程并发 update 时工作线程默认只有 28 位）。
_PREC = 60
getcontext().prec = _PREC

# 与只读参照 gold._MAX_ABS 保持同一字面量：只有 |x| <= 1e308 的有限
# float 才进入统计；Inf 因严格大于该阈值被拒绝。
_MAX_ABS = 1e308

_ZERO = Decimal(0)
_ONE = Decimal(1)


def _combine(n_a, mu_a, m2_a, m3_a, m4_a, n_b, mu_b, m2_b, m3_b, m4_b):
    """合并两份关于各自均值的中心矩摘要，返回 ``(n, mu, m2, m3, m4)``。

    所有矩均为未归一化求和。公式是中心矩的精确代数恒等式，任意结合
    次序在精确算术下结果相同；这里在 ``_PREC`` 位十进制下求值。
    """
    n = n_a + n_b
    if n == 0:
        return 0, _ZERO, _ZERO, _ZERO, _ZERO

    with localcontext() as ctx:
        ctx.prec = _PREC
        delta = mu_b - mu_a             # 两份均值之差
        nb_over_n = Decimal(n_b) / Decimal(n)
        mu = mu_a + delta * nb_over_n   # 合并后均值

        na = Decimal(n_a)
        nb = Decimal(n_b)
        nd = Decimal(n)
        d2 = delta * delta

        # 二阶：组内 M2 之和 + 组间方差项 δ²·nA·nB/n
        m2 = m2_a + m2_b + d2 * na * nb / nd

        # 三阶：
        #   组内 M3 之和
        # + δ³·nA·nB·(nA-nB)/n²
        # + 3δ·(nA·M2B - nB·M2A)/n
        m3 = (m3_a + m3_b
              + delta * d2 * na * nb * (na - nb) / (nd * nd)
              + _THREE * delta * (na * m2_b - nb * m2_a) / nd)

        # 四阶：
        #   组内 M4 之和
        # + δ⁴·nA·nB·(nA² - nA·nB + nB²)/n³
        # + 6δ²·(nA²·M2B + nB²·M2A)/n²
        # + 4δ·(nA·M3B - nB·M3A)/n
        d4 = d2 * d2
        m4 = (m4_a + m4_b
              + d4 * na * nb * (na * na - na * nb + nb * nb) / (nd ** 3)
              + _SIX * d2 * (na * na * m2_b + nb * nb * m2_a) / (nd * nd)
              + _FOUR * delta * (na * m3_b - nb * m3_a) / nd)

        return n, mu, m2, m3, m4


_THREE = Decimal(3)
_FOUR = Decimal(4)
_SIX = Decimal(6)


class KurtosisOnline:
    """在线、可合并、线程安全的均值与二/三/四阶中心矩累加器。"""

    __slots__ = ("n", "rejected", "_mu", "_m2", "_m3", "_m4", "_lock")

    def __init__(self):
        # 已接纳样本数（与 gold 的 len(_vals) 同义）。
        self.n = 0
        # 被拒绝的畸形输入计数；merge 时与对方计数相加（与 gold 一致）。
        self.rejected = 0
        self._mu = _ZERO      # 当前均值（Decimal）
        self._m2 = _ZERO      # Σ(x-μ)²
        self._m3 = _ZERO      # Σ(x-μ)³
        self._m4 = _ZERO      # Σ(x-μ)⁴
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # 输入校验
    # ------------------------------------------------------------------
    @staticmethod
    def _coerce_real(x):
        """把任意输入转成 gold 定义域内的有限 float；失败返回 ``None``。

        比参照多兜一层 ``OverflowError``/任意转换异常：超大整数、
        恶意 ``__float__`` 等“无法转成实数”的输入也只被拒绝，绝不
        允许异常逃出 ``update``。
        """
        try:
            fx = float(x)
        except Exception:  # TypeError/ValueError/OverflowError 及自定义异常
            return None
        # x != x 专门拦截 NaN；两个严格比较拦截 ±Inf 与越界值。
        if fx != fx or fx > _MAX_ABS or fx < -_MAX_ABS:
            return None
        return fx

    # ------------------------------------------------------------------
    # 单样本更新
    # ------------------------------------------------------------------
    def update(self, x):
        with self._lock:
            fx = self._coerce_real(x)
            if fx is None:
                self.rejected += 1
                return

            dx = Decimal(fx)  # Decimal(float) 取该二进制 float 的精确值
            n = self.n
            if n == 0:
                # 第一个样本构成单样本摘要：均值即自身，各阶中心矩为 0。
                self.n = 1
                self._mu = dx
                # _m2/_m3/_m4 保持 _ZERO
                return

            # 与单样本摘要 B=(1, dx, 0, 0, 0) 做 Chan 合并。
            # 下列公式是 _combine 在 nB=1、M2B=M3B=M4B=0 时的化简，
            # 即 Welford/Youngs-Cramer 高阶矩递推，全部围绕当前均值
            # 居中，不做会大幅相消的原始矩求和。
            with localcontext() as ctx:
                ctx.prec = _PREC
                nd = n + 1
                na = Decimal(n)
                ndc = Decimal(nd)
                delta = dx - self._mu
                d2 = delta * delta

                mu_new = self._mu + delta / ndc
                m2_new = self._m2 + d2 * na / ndc
                m3_new = (self._m3
                           - _THREE * delta * self._m2 / ndc
                           + delta * d2 * na * (na - _ONE) / (ndc * ndc))
                m4_new = (self._m4
                           - _FOUR * delta * self._m3 / ndc
                           + _SIX * d2 * self._m2 / (ndc * ndc)
                           + d2 * d2 * na * (na * na - na + _ONE) / (ndc ** 3))

                self.n = nd
                self._mu = mu_new
                self._m2 = m2_new
                self._m3 = m3_new
                self._m4 = m4_new

    # ------------------------------------------------------------------
    # 多路合并
    # ------------------------------------------------------------------
    def _snapshot_locked(self):
        """调用方须持有（或不介意）实例锁；返回不可变标量快照。"""
        return (self.n, self._mu, self._m2, self._m3, self._m4)

    def merge(self, other):
        """并入另一个 :class:`KurtosisOnline` 的全部已接纳样本。

        合并是样本多重集的并，顺序无关（数值上在 ``_PREC`` 精度内
        等价）。``other is self`` 时先取快照再与自身合并，等价于
        gold 的 ``_vals.extend(_vals)``（样本与拒绝计数各翻倍），
        不会在原地递推中把更新后的字段误当成对方状态。
        """
        with self._lock:
            if other is self:
                snap = self._snapshot_locked()
                merged = _combine(*snap, *snap)
                self.n, self._mu, self._m2, self._m3, self._m4 = merged
                self.rejected += self.rejected
                return self

            # 读取对方快照时短持对方锁，保证五个字段来自同一次更新。
            other_lock = getattr(other, "_lock", None)
            if other_lock is not None:
                with other_lock:
                    ob = other._snapshot_locked()
                    other_rejected = other.rejected
            else:  # 防御：鸭子类型的同构对象也能合并
                ob = (other.n, other._mu, other._m2, other._m3, other._m4)
                other_rejected = getattr(other, "rejected", 0)

            sa = self._snapshot_locked()
            merged = _combine(*sa, *ob)
            self.n, self._mu, self._m2, self._m3, self._m4 = merged
            self.rejected += other_rejected
            return self

    # ------------------------------------------------------------------
    # 结果
    # ------------------------------------------------------------------
    @staticmethod
    def _to_float(d):
        """Decimal -> float；矩超出双精度范围时返回带符号 inf 而非抛出。

        任务语料的矩都在有限 float 范围内；这里仅保证任何极端但已接纳
        的输入下 ``result()`` 也不崩，状态仍保留在 Decimal 标量中。
        """
        try:
            return float(d)
        except OverflowError:
            return math.inf if d >= 0 else -math.inf

    def result(self):
        """返回 ``(count, mean, m2, m3, m4)``，矩以 Python float 给出。"""
        with self._lock:
            if self.n == 0:
                return (0, 0.0, 0.0, 0.0, 0.0)
            return (
                self.n,
                self._to_float(self._mu),
                self._to_float(self._m2),
                self._to_float(self._m3),
                self._to_float(self._m4),
            )
