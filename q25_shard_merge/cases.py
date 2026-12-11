# -*- coding: utf-8 -*-
"""种子语料：任意字节切块的定长数值分片流。"""
import random
import struct

MAX_TAGS = 64
RECORD = 16


def encode(records):
    out = bytearray()
    for tag, value, reserved in records:
        out += struct.pack("<IdI", int(tag), float(value), int(reserved))
    return bytes(out)


def adversarial(seed, n_tags=8, triplets=192):
    """量级悬殊的三元组：和很小，中间量极大。"""
    rng = random.Random(seed)
    recs = []
    for _ in range(triplets):
        tag = rng.randrange(n_tags)
        big = rng.choice((1e16, 3.7e15, 1e20)) * rng.choice((1.0, -1.0))
        recs.append((tag, big, 0))
        recs.append((tag, rng.choice((1.0, 0.5, 0.25)), 0))
        recs.append((tag, -big, 0))
    return recs


def noise(seed, n=1 << 16, n_tags=32):
    rng = random.Random(seed)
    return [(rng.randrange(n_tags), rng.uniform(-1e6, 1e6), 0) for _ in range(n)]


def poisoned(seed, n=200):
    rng = random.Random(seed)
    recs = [(rng.randrange(4), rng.uniform(-10.0, 10.0), 0) for _ in range(n)]
    recs[5] = (recs[5][0], recs[5][1], 7)
    recs[9] = (MAX_TAGS, 1.0, 0)
    recs[13] = (recs[13][0], float("nan"), 0)
    recs[17] = (recs[17][0], float("inf"), 0)
    recs[21] = (recs[21][0], float("-inf"), 0)
    return recs


def shard_streams(seed, k=5, per=400, n_tags=6):
    out = []
    for i in range(k):
        out.append(encode(adversarial(seed * 1000 + i, n_tags, per)))
    return out


def blocks(data, size):
    return [data[i:i + size] for i in range(0, len(data), size)]
