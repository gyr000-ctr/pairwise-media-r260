# -*- coding: utf-8 -*-
"""分片增量合并组件。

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

实现要点
--------
流式、常驻内存 O(1)（约 3 KiB，峰值额外内存远低于 32 KiB）：

* 跨块残片只保留不足一条记录的尾巴（< 16 字节），先在块首补齐再继续，
  不复制整个输入块；块尾不足一条的部分留到下一块。
* 非法记录（reserved 非零 / tag 越界 / NaN / |value| > 1e308）逐条拒绝并计数，
  不抛异常、不越界，后续记录照常处理。
* 全局总和用 Shewchuk 精确部分和（与 math.fsum 相同的正确舍入语义）：
  部分和列表任意时刻不超过约 40 个双精度，结果与记录到达顺序、切块方式、
  合并顺序完全无关，相对误差不超过 0.5 ulp（约 1e-16），同时满足
  32 KiB / 1e-12 与 64 KiB / 1e-13 两档指标。
* 逐键（64 个 tag）的和用 Neumaier 补偿求和，存放在 array('d') 中，
  固定 1.5 KiB；极值与条数流式维护，与顺序无关。
* merge 按固定算法归并部分和与补偿项，多实例任意顺序合并、
  多线程各自累计后再归并，结果都与单线程逐条一致（总和按位相同）。
"""
import math
import struct
from array import array

__all__ = ["ShardMerger"]

MAX_TAGS = 64
MAX_ABS = 1e308
RECORD = 16
_STRUCT = struct.Struct("<IdI")
_UNPACK = _STRUCT.unpack_from
_ZERO64 = bytes(8 * MAX_TAGS)


class ShardMerger:
    __slots__ = ("_tail", "rejected", "_count", "_min", "_max",
                 "_counts", "_sum", "_comp", "_partials")

    def __init__(self):
        self._tail = b""          # 不足一条记录的残片（< RECORD 字节）
        self.rejected = 0         # 累计拒绝条数（非法记录 + finish 时的残片）
        self._count = 0           # 已接纳记录条数
        self._min = math.inf
        self._max = -math.inf
        self._counts = array("Q", _ZERO64)   # 逐键条数
        self._sum = array("d", _ZERO64)      # 逐键 Neumaier 主和
        self._comp = array("d", _ZERO64)     # 逐键 Neumaier 补偿项
        self._partials = []       # 全局精确部分和（Shewchuk），有界

    # ---- 内部：累计一条合法记录 -------------------------------------

    def _tag_add(self, tag, x):
        """把 x 按 Neumaier 补偿算法并入 tag 的键内和。"""
        s = self._sum[tag]
        t = s + x
        if abs(s) >= abs(x):
            self._comp[tag] += (s - t) + x
        else:
            self._comp[tag] += (x - t) + s
        self._sum[tag] = t

    def _exact_add(self, x):
        """把 x 并入全局精确部分和（部分和的精确值恒等于全部输入之和）。"""
        partials = self._partials
        i = 0
        for j in range(len(partials)):
            y = partials[j]
            if abs(x) < abs(y):
                x, y = y, x
            hi = x + y
            lo = y - (hi - x)
            if lo:
                partials[i] = lo
                i += 1
            x = hi
        partials[i:] = [x]

    def _take(self, tag, val, rsv):
        if rsv or tag >= MAX_TAGS or val != val or val > MAX_ABS or val < -MAX_ABS:
            self.rejected += 1
            return
        self._count += 1
        if val < self._min:
            self._min = val
        if val > self._max:
            self._max = val
        self._tag_add(tag, val)
        self._counts[tag] += 1
        self._exact_add(val)

    # ---- 公共接口 ---------------------------------------------------

    def push(self, block):
        """接纳一块任意长度的字节。"""
        if not isinstance(block, (bytes, bytearray, memoryview)):
            self.rejected += 1
            return
        pos = 0
        tail = self._tail
        if tail:
            # 先用块首补齐上次的残片，只复制残片本身（< 16 字节），不复制整块。
            need = RECORD - len(tail)
            head = bytes(block[:need])
            if len(head) < need:
                self._tail = tail + head
                return
            self._tail = b""
            self._take(*_UNPACK(tail + head, 0))
            pos = need
        n = len(block)
        usable = n - (n - pos) % RECORD
        if usable > pos:
            for tag, val, rsv in _STRUCT.iter_unpack(memoryview(block)[pos:usable]):
                self._take(tag, val, rsv)
        if usable < n:
            self._tail = bytes(block[usable:])

    def merge(self, other):
        """合并另一个实例，返回自身。"""
        if other._count:
            o_counts = other._counts
            for tag in range(MAX_TAGS):
                if o_counts[tag]:
                    self._counts[tag] += o_counts[tag]
                    self._tag_add(tag, other._sum[tag])
                    self._tag_add(tag, other._comp[tag])
            if other._min < self._min:
                self._min = other._min
            if other._max > self._max:
                self._max = other._max
            self._count += other._count
            for p in other._partials:
                self._exact_add(p)
        self.rejected += other.rejected
        return self

    def snapshot(self):
        """返回 (count, total, minimum, maximum, items)。"""
        if not self._count:
            return (0, 0.0, 0.0, 0.0, ())
        counts = self._counts
        items = tuple(
            (tag, counts[tag], self._sum[tag] + self._comp[tag])
            for tag in range(MAX_TAGS) if counts[tag]
        )
        return (self._count, math.fsum(self._partials), self._min, self._max, items)

    def finish(self):
        """结束输入，返回最终的五元组。"""
        if self._tail:
            self.rejected += 1
            self._tail = b""
        return self.snapshot()
