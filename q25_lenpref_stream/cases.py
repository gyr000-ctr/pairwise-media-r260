# -*- coding: utf-8 -*-
"""种子语料：长度前缀记录流（任意切分 + 坏记录 + 垃圾字节）。"""
import random

MAGIC = 0x9E
MAX_PAYLOAD = 1024


def frame_of(payload, kind=0, seq=0):
    ln = len(payload)
    chk = (MAGIC + kind + (seq >> 8) + (seq & 0xFF)
           + (ln >> 8) + (ln & 0xFF) + sum(payload)) & 0xFF
    return bytes((MAGIC, kind, seq >> 8, seq & 0xFF, ln >> 8, ln & 0xFF)) + bytes(payload) + bytes((chk,))


def bad_crc(frame):
    b = bytearray(frame)
    b[-1] ^= 0x5A
    return bytes(b)


def oversize(frame):
    b = bytearray(frame)
    b[4] = 0x7F
    b[5] = 0xFF
    return bytes(b)


def make_stream(seed, n_frames=60, corrupt_every=17, garbage=0):
    rng = random.Random(seed)
    out = bytearray()
    for i in range(n_frames):
        ln = rng.randrange(0, 300)
        fr = frame_of(rng.randbytes(ln), rng.randrange(256), i & 0xFFFF)
        if corrupt_every and i and i % corrupt_every == 0:
            fr = bad_crc(fr) if i % 2 else oversize(fr)
        out += fr
    if garbage:
        out += bytes(rng.randrange(1, MAGIC) for _ in range(garbage))
    return bytes(out)


def big_stream(seed, total):
    rng = random.Random(seed)
    out = bytearray()
    while len(out) < total:
        out += frame_of(rng.randbytes(rng.randrange(200, 1400)),
                        rng.randrange(256), len(out) & 0xFFFF)
    return bytes(out[:total])


def blocks(data, size):
    return [data[i:i + size] for i in range(0, len(data), size)]


def sizes_for(length, step):
    step = max(1, int(step))
    out = []
    left = length
    while left > 0:
        out.append(min(step, left))
        left -= step
    return out
