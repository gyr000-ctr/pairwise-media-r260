# -*- coding: utf-8 -*-
"""长度前缀记录流解析组件。

线上记录格式（各记录首尾相接，记录之间允许夹入任意非保留字节）：

    0x9E | kind(1 字节) | seq(2 字节, 大端) | length(2 字节, 大端)
         | payload(length 字节) | crc(1 字节)

crc = (0x9E + kind + seq 高字节 + seq 低字节 + length 高字节 + length 低字节
       + payload 各字节之和) & 0xFF。
length 不得超过构造参数 max_payload（默认 1024）。

调用方把同一段流按任意字节数切成若干块依次传入 feed()，结束后调用 finish()。
feed() 返回本次新判出的记录列表，元素为 (kind, seq, payload)；finish() 返回
剩余记录列表。结构不合法的候选记录计入 rejected，且不影响同一段流里其余记录
被接纳；finish() 时仍留在缓冲区里的不足一条记录的数据也计入 rejected。
accepted 为累计接纳条数，rejected 为累计拒绝条数。

与只读参照逐字节等价，但做了三处工程改造：

1. 参照每次 feed() 都把整个缓冲区与新块重新拼接（随流长度 O(n^2) 的字节复制、
   峰值额外内存随流增长）。这里用一个**固定容量的环形 bytearray**承载跨块残量，
   容量 = 一条最大合法帧（max_payload + 7），用逻辑 head/tail 索引寻址；空间
   不足时在同一块缓冲内做 compaction（memmove，不产生新分配）。因此无论切块
   多小、流多长，常驻与峰值额外内存都被结构性地钉在该容量上，与总流长度无关。
2. 参照用 Python 循环逐字节累加校验和。这里用 sum() 对连续切片求和（C 层
   实现），并通过 memoryview 避免任何额外复制，校验结果与逐字节累加完全一致。
3. 非 MAGIC 的垃圾字节用 bytes.find 一次性跳到下一个 MAGIC，而不是逐字节循环。

重同步规则与参照一致：任何被判为畸形的候选都只让扫描位置前进 1 个字节，随后
继续寻找下一个 MAGIC，因此一条坏记录至多吞掉它自身的前缀字节，后面的好记录
不会被连带吞掉。
"""

MAGIC = 0x9E
_HEAD = 6          # magic + kind(1) + seq(2) + length(2)
_TRAIL = 1         # crc
_OVERHEAD = _HEAD + _TRAIL


class LengthPrefixedStream:
    """流式、可任意切块投喂的长度前缀记录解析器。

    实例状态全部保存在实例属性上，类层面没有可变共享数据；每个线程使用各自
    的实例即不存在数据竞争（见 check_threads.py 的八线程一致性验证）。
    """

    __slots__ = ("max_payload", "_cap", "_buf", "_head", "_tail",
                 "_done", "accepted", "rejected")

    def __init__(self, max_payload=1024):
        limit = int(max_payload)
        self.max_payload = limit
        # 容量恰好容纳一条最大合法帧（payload 上限 + 6 字节头 + 1 字节 crc）。
        self._cap = limit + _OVERHEAD
        self._buf = bytearray(self._cap)
        self._head = 0      # 有效数据起点（物理下标）
        self._tail = 0      # 已写入边界（物理下标）；逻辑长度 = _tail - _head
        self._done = False
        self.accepted = 0
        self.rejected = 0

    def feed(self, chunk):
        """接纳一块字节，返回本次新判出的 (kind, seq, payload) 列表。"""
        if self._done:
            raise ValueError("finish() 之后不能再接纳数据")
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            # 与参照一致：非法类型不抛异常，计一次拒绝后继续可用。
            self.rejected += 1
            return []

        src = memoryview(chunk)
        src_off = 0
        src_len = len(src)
        buf = self._buf
        cap = self._cap
        limit = self.max_payload
        out = []
        append = out.append

        # 同一块可能大于固定容量：分段并入，每段并入后尽量消费，使残量始终
        # 不足一条最大帧，缓冲永不越界。每段复制长度都以尾部空闲空间为上界，
        # 因此即便源块远大于容量，CPython 扩展赋值产生的临时量也不超过容量，
        # 峰值额外内存与块大小、流长度都无关。
        while src_off < src_len:
            # 1) 尾部空闲不足时先在缓冲内压实（同缓冲 memmove，无新分配）。
            if self._tail == cap:
                self._compact()
            room = cap - self._tail
            take = src_len - src_off
            if take > room:
                take = room
            # 有界复制：右侧切片长度 == take <= room <= cap，不会按整块建临时量。
            buf[self._tail:self._tail + take] = src[src_off:src_off + take]
            self._tail += take
            src_off += take

            # 2) 消费当前缓冲中的完整候选。
            head = self._head
            n = self._tail - head           # 逻辑长度
            pos = 0                         # 逻辑扫描下标（物理 = head + pos）
            view = memoryview(buf)
            try:
                while pos < n:
                    p = head + pos
                    # 跳过非保留字节（等价于参照的逐字节前进，find 一次跳到 MAGIC）。
                    if buf[p] != MAGIC:
                        nxt = buf.find(MAGIC, p + 1, head + n)
                        if nxt < 0:
                            pos = n
                            break
                        pos = nxt - head
                        continue

                    # 头部尚未到齐：无法判定，留给下一段。
                    if pos + _HEAD > n:
                        break

                    ln = (buf[p + 4] << 8) | buf[p + 5]
                    if ln > limit:
                        # 声明长度超过上限（含被伪造成 0x7FFF 的超长记录）：
                        # 只越过这个 MAGIC 字节，重新同步，绝不按声明长度索引。
                        self.rejected += 1
                        pos += 1
                        continue

                    frame_len = _OVERHEAD + ln
                    if pos + frame_len > n:
                        # 候选不完整（切点落在长度字段之后、记录尾之前）：保留。
                        break

                    end = p + frame_len     # 物理帧尾边界（crc 之后）
                    # 头部 5 个可加字节 + payload 求和，一次 C 层 sum 完成。
                    chk = (MAGIC + buf[p + 1] + buf[p + 2] + buf[p + 3]
                           + (ln >> 8) + (ln & 0xFF)
                           + sum(view[p + _HEAD:end - 1])) & 0xFF
                    if chk != buf[end - 1]:
                        # 校验和伪造/不一致：越过该 MAGIC，继续找下一条候选。
                        self.rejected += 1
                        pos += 1
                        continue

                    kind = buf[p + 1]
                    seq = (buf[p + 2] << 8) | buf[p + 3]
                    # 独立 bytes 副本：环形缓冲随后会被覆写，视图不能外逃。
                    append((kind, seq, bytes(buf[p + _HEAD:end - 1])))
                    self.accepted += 1
                    pos += frame_len
            finally:
                view.release()

            # 3) 逻辑消费掉 pos 字节，移动 head；残量 [head+pos, tail) 保留。
            self._head = head + pos

        src.release()
        return out

    def _compact(self):
        """把有效残量搬到缓冲起点，腾出尾部空间（同缓冲 memmove，无新分配）。"""
        buf = self._buf
        head = self._head
        if head:
            size = self._tail - head
            buf[:size] = buf[head:self._tail]
            self._tail = size
            self._head = 0

    def finish(self):
        """结束输入，返回剩余记录列表（按协议尾部不可能再产生记录）。"""
        self._done = True
        # 参照语义：结束时仍有残量（含流尾残记录/垃圾字节）计一次拒绝。
        if self._tail != self._head:
            self.rejected += 1
        self._head = 0
        self._tail = 0
        return []
