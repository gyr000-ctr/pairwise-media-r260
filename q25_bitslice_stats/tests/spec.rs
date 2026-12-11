//! 性质测试：与金标逐项一致、与朴素实现一致、置位总数不变量、非法帧被拒。
use q25_bitslice_stats::BitSliceStats;

fn frame_values(seed: u64, len: usize) -> Vec<u32> {
    let mut x = seed;
    let mut out = Vec::with_capacity(len);
    for _ in 0..len {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        out.push((x >> 32) as u32);
    }
    out
}

fn naive(frame: &[u32]) -> [u64; 32] {
    let mut counts = [0u64; 32];
    for &v in frame.iter() {
        for j in 0..32 {
            counts[j] += ((v >> j) & 1) as u64;
        }
    }
    counts
}

#[test]
fn golden_rows_match() {
    let text = include_str!("gold_hex.txt");
    let mut rows = 0;
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut it = line.split_whitespace();
        let seed: u64 = it.next().unwrap().parse().unwrap();
        let len: usize = it.next().unwrap().parse().unwrap();
        let want: Vec<u64> = it.map(|h| u64::from_str_radix(h, 16).unwrap()).collect();
        assert_eq!(want.len(), 32, "seed={} 金标列数不足", seed);
        let data = frame_values(seed, len);
        let mut st = BitSliceStats::new();
        assert!(st.push(&data));
        assert_eq!(st.planes().to_vec(), want, "seed={} len={}", seed, len);
        rows += 1;
    }
    assert!(rows >= 6, "金标行数不足：{}", rows);
}

#[test]
fn matches_naive_and_total_bit_invariant() {
    for len in 1..=70usize {
        let data = frame_values(0x1234_5678_9ABC_DEF0 ^ len as u64, len);
        let mut st = BitSliceStats::new();
        assert!(st.push(&data));
        assert_eq!(st.planes(), naive(&data), "len={}", len);
        let sum: u64 = st.planes().iter().sum();
        let want_bits: u64 = data.iter().map(|v| v.count_ones() as u64).sum();
        assert_eq!(sum, want_bits, "len={} 各平面置位总数不等于整体置位数", len);
    }
    let big = frame_values(99, 100_000);
    let mut st = BitSliceStats::new();
    assert!(st.push(&big));
    assert_eq!(st.planes(), naive(&big));
}

#[test]
fn accumulates_across_frames_and_resets() {
    let a = frame_values(11, 1000);
    let b = frame_values(22, 7);
    let mut st = BitSliceStats::new();
    assert!(st.push(&a));
    assert!(st.push(&b));
    let na = naive(&a);
    let nb = naive(&b);
    let want: Vec<u64> = (0..32).map(|j| na[j] + nb[j]).collect();
    assert_eq!(st.planes().to_vec(), want);
    assert_eq!(st.frames(), 2);
    assert_eq!(st.values(), 1007);
    let d = st.density(3);
    assert!(d > 0.0 && d < 1.0, "密度 {} 越界", d);
    assert_eq!(st.density(32), 0.0);
    st.reset();
    assert_eq!(st.frames(), 0);
    assert_eq!(st.planes(), [0u64; 32]);
    assert_eq!(st.density(0), 0.0);
    assert!(st.push(&a));
    assert_eq!(st.planes(), na);
}

#[test]
fn empty_frame_is_rejected_without_touching_state() {
    let mut st = BitSliceStats::new();
    assert!(!st.push(&[]));
    assert_eq!(st.rejected(), 1);
    assert_eq!(st.frames(), 0);
    assert_eq!(st.values(), 0);
    assert_eq!(st.planes(), [0u64; 32]);
    let data = [0xFFFF_FFFFu32, 0x0000_0000];
    assert!(st.push(&data));
    assert_eq!(st.frames(), 1);
    assert_eq!(st.planes(), naive(&data));
    assert!(!st.push(&[]));
    assert_eq!(st.rejected(), 2);
    assert_eq!(st.frames(), 1);
}
