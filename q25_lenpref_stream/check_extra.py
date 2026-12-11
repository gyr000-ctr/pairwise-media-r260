# -*- coding: utf-8 -*-
"""扩展验收：五类正确输入、四类畸形恢复、与只读参照的随机等价性。

运行：python3 check_extra.py
"""
import random

import cases
from core import LengthPrefixedStream
from core.gold import LengthPrefixedStream as GoldStream

MAGIC = cases.MAGIC


def parse(cls, data, sizes, limit=cases.MAX_PAYLOAD):
    st = cls(limit)
    recs = []
    pos = 0
    for k in sizes:
        recs.extend(st.feed(data[pos:pos + k]))
        pos += k
    recs.extend(st.finish())
    return recs, st.accepted, st.rejected


def eq_any_split(data, label, limit=cases.MAX_PAYLOAD):
    """同一段流在任意切分（含 1 字节切分）下与参照逐条一致。"""
    want = parse(GoldStream, data, [len(data)], limit)
    for step in (1, 2, 3, 7, 13, 64, 257, 4096):
        got = parse(LengthPrefixedStream, data,
                    cases.sizes_for(len(data), step), limit)
        assert got == want, "%s：切分 %d 不一致\n%r\n%r" % (label, step, got, want)
    return want


def test_five_valid_classes():
    # 1) 定长正文：所有记录 payload 等长。
    rng = random.Random(1)
    fixed = b"".join(cases.frame_of(rng.randbytes(32), rng.randrange(256), i)
                     for i in range(40))
    recs, acc, rej = eq_any_split(fixed, "定长正文")
    assert acc == 40 and rej == 0 and all(len(p) == 32 for _, _, p in recs)

    # 2) 变长正文：长度在 0..300 间随机（空 payload 也出现）。
    var = cases.make_stream(2, n_frames=50, corrupt_every=0, garbage=0)
    recs, acc, rej = eq_any_split(var, "变长正文")
    assert acc == 50 and rej == 0
    assert len({len(p) for _, _, p in recs}) > 1

    # 3) 可选字段缺省：payload 长度为 0 的记录（最小帧 = 7 字节）。
    empty_frames = b"".join(cases.frame_of(b"", kind=i, seq=i) for i in range(10))
    recs, acc, rej = eq_any_split(empty_frames, "空 payload")
    assert acc == 10 and rej == 0 and all(p == b"" for _, _, p in recs)

    # 4) 超长记录：payload 恰好等于上限可接纳，超过上限被拒且后续好记录不受影响。
    at_limit = cases.frame_of(b"\xAB" * cases.MAX_PAYLOAD, 3, 9)
    good = cases.frame_of(b"ok", 4, 10)
    recs, acc, rej = eq_any_split(at_limit + good, "上限边界")
    assert acc == 2 and rej == 0
    over = cases.oversize(cases.frame_of(b"x" * 8, 1, 1))
    recs, acc, rej = eq_any_split(over + good, "超长记录")
    assert [p for _, _, p in recs] == [b"ok"] and rej >= 1
    # 更小的 max_payload 下，恰好超限也必须拒绝。
    recs, acc, rej = eq_any_split(at_limit + good, "自定义上限", limit=300)
    assert [p for _, _, p in recs] == [b"ok"]

    # 5) 空输入：各种投喂方式都不产生记录、不计数。
    for chunks in ([], [b""], [b"", b""]):
        st = LengthPrefixedStream()
        out = []
        for c in chunks:
            out += st.feed(c)
        out += st.finish()
        assert out == [] and st.accepted == 0 and st.rejected == 0, "空输入处理错误"
    print("ok 五类正确输入（定长/变长/可选缺省/超长/空输入）")


def test_four_malformations():
    good = cases.frame_of(b"\x01\x02\x03", 7, 5)

    # (a) 校验和被伪造：坏记录被拒，其后的好记录照常接纳，入口继续可用。
    bad_crc = cases.bad_crc(cases.frame_of(b"\xde\xad", 1, 6))
    eq_any_split(b"zz" + bad_crc + good + good, "伪造校验和")
    st = LengthPrefixedStream()
    assert st.feed(b"zz" + bad_crc) == []
    r1 = st.feed(good)
    r2 = st.feed(good)
    st.finish()
    assert len(r1) == 1 and len(r2) == 1 and st.rejected == 1

    # (b) 长度字段与头部序号矛盾：篡改 seq / length 字节且不重算 crc。
    #     任何矛盾最终都表现为 crc 失败或越界长度；行为必须与参照逐字节一致
    #     （篡改 length 可能让候选覆盖后续字节，参照同样如此，这里只校验等价性）。
    fr = cases.frame_of(b"abcdef", 2, 100)
    contradictions = []
    for idx in (2, 3, 4, 5):           # seq 高/低字节、length 高/低字节
        b = bytearray(fr)
        b[idx] ^= 0xFF
        contradictions.append(bytes(b))
    eq_any_split(b"".join(contradictions), "字段矛盾（与参照等价）")
    # 可重同步的矛盾帧：crc 必然失败 → 逐字节再同步 → 紧跟的好记录必须被接纳。
    bad_seq = bytearray(fr)
    bad_seq[2] ^= 0xFF                  # 只改 seq，长度不变，crc 失配
    recs, acc, rej = eq_any_split(bytes(bad_seq) + good, "字段矛盾后可恢复")
    assert [p for _, _, p in recs] == [b"\x01\x02\x03"] and rej == 1

    # (c) 声明长度小于最小记录头 / 头部残缺：残头在流尾被保留，finish 计一次拒绝。
    st = LengthPrefixedStream()
    assert st.feed(good[:3]) == []     # 只有 magic+kind+seq，头部 6 字节都不齐
    assert st.finish() == []
    assert st.rejected == 1 and st.accepted == 0
    # 残头之后新块补齐，仍能解析（证明保留期间状态未损坏）。
    st = LengthPrefixedStream()
    assert st.feed(good[:4]) == []
    got = st.feed(good[4:])
    assert got == [(7, 5, b"\x01\x02\x03")]
    assert st.finish() == [] and st.rejected == 0

    # (d) 流尾残量：完整头 + 部分 payload、以及残 MAGIC，都只计一次拒绝；
    #     不含 MAGIC 的纯垃圾尾在扫描时即被跳过，结束时缓冲为空、不计数（同参照）。
    for tail, expect_rej in ((good[:-1], 1), (good[:6], 1), (b"\x9e", 1),
                             (bytes(range(1, MAGIC)), 0)):
        recs, acc, rej = eq_any_split(good + tail, "流尾残量")
        assert recs == [(7, 5, b"\x01\x02\x03")] and rej == expect_rej
    print("ok 四类畸形（伪造 crc / 字段矛盾 / 残头 / 流尾残量）均可恢复、不越界")


def test_fuzz_equivalence():
    """随机混合好帧、坏帧、超长帧、含 MAGIC 的垃圾字节与截断，逐切分比对参照。"""
    rng = random.Random(20261212)
    for case in range(300):
        parts = []
        for _ in range(rng.randrange(1, 25)):
            choice = rng.randrange(6)
            payload = rng.randbytes(rng.randrange(0, 1100))
            fr = cases.frame_of(payload, rng.randrange(256), rng.randrange(65536))
            if choice == 1:
                fr = cases.bad_crc(fr)
            elif choice == 2:
                fr = cases.oversize(fr)
            elif choice == 3:
                parts.append(rng.randbytes(rng.randrange(1, 8)))      # 普通垃圾
            elif choice == 4:
                parts.append(bytes(rng.choice((1, MAGIC, MAGIC, 0))  # 含 MAGIC 的垃圾
                                   for _ in range(rng.randrange(1, 8))))
            parts.append(fr)
        data = b"".join(parts)
        if rng.randrange(2):
            data = data[:rng.randrange(0, len(data) + 1)]             # 随机截断
        limit = rng.choice((cases.MAX_PAYLOAD, 1024, 512, 64))
        want = parse(GoldStream, data, [len(data)], limit)
        for step in (1, rng.randrange(1, 30), 128, 4096):
            got = parse(LengthPrefixedStream, data,
                        cases.sizes_for(len(data), step), limit)
            assert got == want, "fuzz case=%d step=%d limit=%d" % (case, step, limit)
    print("ok 300 组随机流 × 多种切分与 gold 完全一致（记录/接纳/拒绝计数）")


def test_chunk_types_and_lifecycle():
    data = cases.frame_of(b"abc", 1, 2) + cases.frame_of(b"", 3, 4)
    want = parse(GoldStream, data, [len(data)])
    for ctor in (bytes, bytearray, memoryview):
        st = LengthPrefixedStream()
        out = st.feed(ctor(data)) + st.finish()
        assert (out, st.accepted, st.rejected) == want, ctor
    # 非法类型：计拒绝、不抛异常、之后仍可继续。
    st = LengthPrefixedStream()
    assert st.feed("not bytes") == []
    out = st.feed(data)
    st.finish()
    assert len(out) == 2 and st.rejected == 1
    # finish 之后再 feed 抛 ValueError，且不破坏计数。
    try:
        st.feed(b"x")
    except ValueError:
        pass
    else:
        raise AssertionError("finish 后 feed 未抛 ValueError")
    # finish 可重复调用，残量只计一次。
    assert st.finish() == [] and st.rejected == 1
    print("ok 三种 bytes-like 入参、非法类型容错、finish 生命周期")


def main():
    test_five_valid_classes()
    test_four_malformations()
    test_fuzz_equivalence()
    test_chunk_types_and_lifecycle()
    print("ALL EXTRA CHECKS PASSED")


if __name__ == "__main__":
    main()
