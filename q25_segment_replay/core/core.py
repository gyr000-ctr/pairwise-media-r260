# -*- coding: utf-8 -*-
"""分段重放合并组件。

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

实现要点：
- 采用流式状态机，跨块保留不足一条记录的尾巴（长度恒小于 44 字节）；
- 每条已接纳记录只保存第一份原始字节（每个分段号至多一份），重放/冲突在到达时即时判定，
  因此任意次重放都不增长常驻内存；
- push / result / missing 共用一把锁，保证八线程并发下与单线程逐条汇总一致。
"""

import struct
import threading

MAGIC = 0x5C
RECORD = 44
MAX_IDS = 256

_UNPACK = struct.Struct(">BHHIqQqqHB").unpack_from

# 字段下标
_ID = 1
_TOTAL = 2
_COUNT = 3
_SUM = 4
_SUMSQ = 5
_MIN = 6
_MAX = 7
_RESERVED = 8


def _valid(count, total, sumsq, lo, hi):
    """记录内自洽性检查（与参照实现一致）。"""
    if count == 0:
        return total == 0 and sumsq == 0 and lo == 0 and hi == 0
    if lo > hi:
        return False
    if count * lo > total or total > count * hi:
        return False
    if sumsq * count < total * total:
        return False
    top = lo * lo
    if hi * hi > top:
        top = hi * hi
    return sumsq <= count * top


class SegmentReplay:
    __slots__ = ("_buf", "_rows", "_total", "rejected", "replayed",
                 "conflicts", "_lock")

    def __init__(self):
        self._buf = b""
        self._rows = {}
        self._total = 0
        self.rejected = 0
        self.replayed = 0
        self.conflicts = 0
        self._lock = threading.Lock()

    def push(self, block):
        """接纳一块任意长度的字节。"""
        if not isinstance(block, (bytes, bytearray, memoryview)):
            with self._lock:
                self.rejected += 1
            return

        with self._lock:
            rows = self._rows
            data = self._buf + bytes(block)
            n = len(data)
            pos = 0
            rejected = self.rejected
            replayed = self.replayed
            conflicts = self.conflicts
            total = self._total
            unpack = _UNPACK

            while pos < n:
                if data[pos] != MAGIC:
                    pos += 1
                    continue
                if pos + RECORD > n:
                    # 记录跨块截断：保留尾巴等待后续字节。
                    break
                raw = data[pos:pos + RECORD]
                fields = unpack(raw, 0)
                # 保留字段非零或校验和被伪造。
                if fields[_RESERVED] or ((sum(raw) - raw[-1]) & 0xFF) != raw[-1]:
                    rejected += 1
                    pos += 1
                    continue
                seg_total = fields[_TOTAL]
                seg_id = fields[_ID]
                # 分段号越界 / seg_total 非法。
                if not 1 <= seg_total <= MAX_IDS or seg_id >= seg_total:
                    rejected += 1
                    pos += 1
                    continue
                count = fields[_COUNT]
                if not _valid(count, fields[_SUM], fields[_SUMSQ],
                              fields[_MIN], fields[_MAX]):
                    rejected += 1
                    pos += 1
                    continue
                if total == 0:
                    total = seg_total
                elif seg_total != total:
                    rejected += 1
                    pos += 1
                    continue
                old = rows.get(seg_id)
                if old is None:
                    rows[seg_id] = raw
                elif old == raw:
                    replayed += 1
                else:
                    conflicts += 1
                pos += RECORD

            self._buf = data[pos:]
            self._total = total
            self.rejected = rejected
            self.replayed = replayed
            self.conflicts = conflicts

    def result(self):
        """返回 (count, sum, sumsq, minimum, maximum)。"""
        with self._lock:
            rows = self._rows
            if not rows:
                return (0, 0, 0, 0, 0)
            unpack = _UNPACK
            count = 0
            total = 0
            sumsq = 0
            lo = None
            hi = None
            for seg_id in sorted(rows):
                fields = unpack(rows[seg_id], 0)
                c = fields[_COUNT]
                if c == 0:
                    continue
                count += c
                total += fields[_SUM]
                sumsq += fields[_SUMSQ]
                v = fields[_MIN]
                if lo is None or v < lo:
                    lo = v
                v = fields[_MAX]
                if hi is None or v > hi:
                    hi = v
            if lo is None:
                return (0, 0, 0, 0, 0)
            return (count, total, sumsq, lo, hi)

    def missing(self):
        """返回尚未到达的分段号元组。"""
        with self._lock:
            rows = self._rows
            if not rows:
                return ()
            total = self._total
            return tuple(sid for sid in range(total) if sid not in rows)
