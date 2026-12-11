# -*- coding: utf-8 -*-
"""分片增量合并组件（桩）。

上游把同一批分片按任意字节数切块推送，分片之间可以乱序、可以重复回报。
每条记录固定 16 字节，字段间无空隙：

    tag(4 字节, 小端无符号) | value(8 字节, 小端 IEEE-754 双精度) | reserved(4 字节, 必须全零)

tag 必须小于 64；reserved 非零、tag 越界、value 非有限（NaN 或无穷）都算非法记录。

snapshot() 返回五元组 (count, total, minimum, maximum, items)：

    count    已接纳的记录条数
    total    这些记录 value 的和
    minimum  最小值（count 为 0 时为 0.0）
    maximum  最大值（count 为 0 时为 0.0）
    items    按 tag 升序排列的元组，元素为 (tag, 条数, 该 tag 的 value 之和)

merge(other) 把另一份独立累计的合并进来，合并结果与把两份的输入按同样顺序交给单个实例一致。
finish() 结束输入，不足一条记录的残片计入 rejected 并返回 snapshot()。
accepted 见 count；rejected 为累计拒绝条数。
"""


class ShardMerger:
    def __init__(self):
        raise NotImplementedError

    def push(self, block):
        """接纳一块任意长度的字节。"""
        raise NotImplementedError

    def merge(self, other):
        """合并另一个实例，返回自身。"""
        raise NotImplementedError

    def snapshot(self):
        """返回 (count, total, minimum, maximum, items)。"""
        raise NotImplementedError

    def finish(self):
        """结束输入，返回最终的五元组。"""
        raise NotImplementedError
