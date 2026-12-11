# -*- coding: utf-8 -*-
"""环形缓冲回绕与极端畸形压力测试（与 gold 逐条比对）。"""
import random

import cases
from core import LengthPrefixedStream
from core.gold import LengthPrefixedStream as Gold


def parse(cls, data, sizes):
    st = cls()
    out = []
    pos = 0
    for k in sizes:
        out += st.feed(data[pos:pos + k])
        pos += k
    out += st.finish()
    return out, st.accepted, st.rejected


def main():
    # 1) 畸形洪泛不崩不越界，且与 gold 一致
    rng = random.Random(9)
    junk = bytearray()
    for _ in range(50000):
        r = rng.random()
        if r < 0.3:
            junk.append(0x9E)
            junk += rng.randbytes(rng.randrange(0, 9))
        elif r < 0.5:
            junk += cases.oversize(cases.frame_of(rng.randbytes(rng.randrange(0, 50)), 0, 1))
        elif r < 0.7:
            junk += cases.bad_crc(cases.frame_of(rng.randbytes(rng.randrange(0, 50)), 0, 1))
        else:
            junk += rng.randbytes(rng.randrange(1, 16))
    junk = bytes(junk)
    for step in (1, 37, 1031, 4096):
        sz = cases.sizes_for(len(junk), step)
        assert parse(LengthPrefixedStream, junk, sz) == parse(Gold, junk, sz), step
    print("1) 畸形洪泛(%d B) 四种切分与 gold 一致，不崩不越界" % len(junk))

    # 2) 0xFFFF 恶意长度，逐字节喂，缓冲不膨胀
    evil = b"\x9e\x01\x00\x01\xff\xff" + b"A" * 20 + b"\x00"
    st = LengthPrefixedStream()
    for b in evil:
        st.feed(bytes((b,)))
    st.finish()
    assert len(st._buf) == 1031 and st.rejected >= 1
    print("2) 0xFFFF 恶意长度: 缓冲恒 1031B, rejected=%d" % st.rejected)

    # 3) 随机微切块强制 head 反复逼近 cap、大量 compaction，结果与 gold 一致
    rng = random.Random(3)
    data = cases.big_stream(3, 300_000)
    left = len(data)
    sz = []
    while left:
        step = rng.randrange(1, 40)
        sz.append(min(step, left))
        left -= sz[-1]
    g = parse(Gold, data, [len(data)])
    m = parse(LengthPrefixedStream, data, sz)
    assert m == g
    print("3) 随机微切块(1..39B)强制回绕: 与 gold 一致, accepted=%d rejected=%d"
          % (m[1], m[2]))

    # 4) 残头跨块 + 垃圾 + 新帧，覆盖 compaction 后索引重建
    good = cases.frame_of(b"hello", 5, 7)
    stream = good[:4] + bytes(range(1, 100)) + good[4:] + good
    for step in (1, 2, 3, 5, 7, 13, 64):
        sz = cases.sizes_for(len(stream), step)
        assert parse(LengthPrefixedStream, stream, sz) == parse(Gold, stream, sz), step
    print("4) 残头跨块+垃圾+新帧 多切分与 gold 一致")

    # 5) max_payload 缩到很小（容量随之变小），环形缓冲仍正确
    data2 = cases.make_stream(4, 80, 11, 50)
    sz = cases.sizes_for(len(data2), 7)
    for limit in (64, 200, 1024):
        st = LengthPrefixedStream(limit)
        gst = Gold(limit)
        out, gout = [], []
        pos = 0
        for k in sz:
            out += st.feed(data2[pos:pos + k])
            gout += gst.feed(data2[pos:pos + k])
            pos += k
        out += st.finish()
        gout += gst.finish()
        assert (out, st.accepted, st.rejected) == (gout, gst.accepted, gst.rejected), limit
    print("5) 多档 max_payload 下与 gold 一致")
    print("STRESS RING OK")


if __name__ == "__main__":
    main()
