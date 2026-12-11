# -*- coding: utf-8 -*-
"""分段重放合并组件（桩）。

每个分段是一条定长 44 字节的汇总记录，各记录首尾相接，记录之间允许夹入任意非保留字节：

    0x5C | seg_id(2, 大端) | seg_total(2, 大端) | count(4, 大端)
         | sum(8, 大端有符号) | sumsq(8, 大端无符号)
         | minv(8, 大端有符号) | maxv(8, 大端有符号) | reserved(2, 必须全零) | crc(1)

crc = 前 43 个字节之和 & 0xFF。count 为该分段内的样本数，sum / sumsq / minv / maxv 为这些样本的
总和、平方和、最小值、最大值（count 为 0 时四者必须全为 0）。

分段号必须落在 [0, seg_total) 内，seg_total 不得超过 256，同一批分段必须共享同一个 seg_total。
同一个分段号只认第一次被接纳的那条记录：此后内容逐字节相同的重放只计入 replayed 且不改动汇总，
内容不同的计入 conflicts 且同样不改动汇总。结构不合法的记录计入 rejected 且不影响其余记录。

result() 返回五元组 (count, sum, sumsq, minimum, maximum)，按分段号升序汇总所有已接纳分段。
missing() 返回尚未到达的分段号元组（升序）；一个分段都没接纳时为空元组。
rejected / replayed / conflicts 为三项累计计数。
"""


class SegmentReplay:
    def __init__(self):
        raise NotImplementedError

    def push(self, block):
        """接纳一块任意长度的字节。"""
        raise NotImplementedError

    def result(self):
        """返回 (count, sum, sumsq, minimum, maximum)。"""
        raise NotImplementedError

    def missing(self):
        """返回尚未到达的分段号元组。"""
        raise NotImplementedError
