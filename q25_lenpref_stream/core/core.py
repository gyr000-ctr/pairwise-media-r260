# -*- coding: utf-8 -*-
"""长度前缀记录流解析组件（桩）。

线上记录格式（各记录首尾相接，记录之间允许夹入任意非保留字节）：

    0x9E | kind(1 字节) | seq(2 字节, 大端) | length(2 字节, 大端) | payload(length 字节) | crc(1 字节)

crc = (0x9E + kind + seq 高字节 + seq 低字节 + length 高字节 + length 低字节 + payload 各字节之和) & 0xFF。
length 不得超过构造参数 max_payload（默认 1024）。

调用方把同一段流按任意字节数切成若干块依次传入 feed()，结束后调用 finish()。
feed() 返回本次新判出的记录列表，元素为 (kind, seq, payload)；finish() 返回剩余记录列表。
结构不合法的候选记录计入 rejected，且不影响同一段流里其余记录被接纳；
finish() 时仍留在缓冲区里的不足一条记录的数据也计入 rejected。
accepted 为累计接纳条数，rejected 为累计拒绝条数。
"""


class LengthPrefixedStream:
    def __init__(self, max_payload=1024):
        raise NotImplementedError

    def feed(self, chunk):
        """接纳一块字节，返回本次新判出的 (kind, seq, payload) 列表。"""
        raise NotImplementedError

    def finish(self):
        """结束输入，返回剩余记录列表。"""
        raise NotImplementedError
