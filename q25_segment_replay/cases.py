# -*- coding: utf-8 -*-
"""种子语料：分段汇总记录（可切块、可重放、可乱序）。"""
import random

MAGIC = 0x5C
RECORD = 44
MAX_IDS = 256


def segment(seg_id, seg_total, values, reserved=0):
    count = len(values)
    tot = sum(values)
    sq = sum(v * v for v in values)
    lo = min(values) if values else 0
    hi = max(values) if values else 0
    b = bytearray()
    b.append(MAGIC)
    b += int(seg_id).to_bytes(2, "big")
    b += int(seg_total).to_bytes(2, "big")
    b += int(count).to_bytes(4, "big")
    b += int(tot).to_bytes(8, "big", signed=True)
    b += int(sq).to_bytes(8, "big")
    b += int(lo).to_bytes(8, "big", signed=True)
    b += int(hi).to_bytes(8, "big", signed=True)
    b += int(reserved).to_bytes(2, "big")
    assert len(b) == RECORD - 1
    b.append(sum(b) & 0xFF)
    return bytes(b)


def make_segments(seed, n_ids=64, per=64):
    rng = random.Random(seed)
    out = []
    for sid in range(n_ids):
        values = [rng.randrange(-(1 << 20), 1 << 20) for _ in range(per)]
        out.append(segment(sid, n_ids, values))
    return out


def stream_of(segs, garbage_every=0, garbage=3):
    out = bytearray()
    rng = random.Random(len(segs) * 7 + garbage)
    for i, s in enumerate(segs):
        if garbage_every and i and i % garbage_every == 0:
            out += bytes(rng.randrange(1, MAGIC) for _ in range(garbage))
        out += s
    return bytes(out)


def mutate_crc(seg):
    b = bytearray(seg)
    b[-1] ^= 0x5A
    return bytes(b)


def mutate_reserved(seg):
    b = bytearray(seg)
    b[41] = 0x00
    b[42] = 0x07
    b[-1] = sum(b[:-1]) & 0xFF
    return bytes(b)


def mutate_id(seg):
    b = bytearray(seg)
    total = int.from_bytes(b[3:5], "big")
    b[1:3] = int(total).to_bytes(2, "big")
    b[-1] = sum(b[:-1]) & 0xFF
    return bytes(b)


def mutate_sum(seg):
    b = bytearray(seg)
    tot = int.from_bytes(b[9:17], "big", signed=True)
    b[9:17] = int(tot + (1 << 40)).to_bytes(8, "big", signed=True)
    b[-1] = sum(b[:-1]) & 0xFF
    return bytes(b)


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
