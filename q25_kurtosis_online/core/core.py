# -*- coding: utf-8 -*-
"""在线峰度组件（桩）。

result() 返回五元组 (count, mean, m2, m3, m4)：

    count  已接纳的样本数
    mean   样本均值
    m2     二阶中心矩 Σ(x-mean)²
    m3     三阶中心矩 Σ(x-mean)³
    m4     四阶中心矩 Σ(x-mean)⁴

非有限值（NaN、正负无穷）以及无法转成实数的输入不计入统计，计入 rejected。
merge(other) 把另一份独立累计的状态并进来，结果应与把这些样本按同一顺序交给单个实例一致。
"""


class KurtosisOnline:
    def __init__(self):
        raise NotImplementedError

    def update(self, x):
        raise NotImplementedError

    def merge(self, other):
        raise NotImplementedError

    def result(self):
        """返回 (count, mean, m2, m3, m4)。"""
        raise NotImplementedError
