//! 指标打印：吞吐、堆分配次数。
use std::alloc::{GlobalAlloc, Layout, System};
use std::hint::black_box;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

use q25_bitslice_stats::BitSliceStats;

struct Counting;

static ALLOCS: AtomicUsize = AtomicUsize::new(0);

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        ALLOCS.fetch_add(1, Ordering::Relaxed);
        System.alloc(layout)
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout)
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        ALLOCS.fetch_add(1, Ordering::Relaxed);
        System.realloc(ptr, layout, new_size)
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

const MIN_GBPS: f64 = 1.0;
const VALUES: usize = 1 << 20;
const ROUNDS: usize = 16;

fn main() {
    let mut frame = std::vec![0u32; VALUES];
    let mut x: u64 = 0x243F_6A88_85A3_08D3;
    for v in frame.iter_mut() {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        *v = (x >> 32) as u32;
    }

    let view: &[u32] = black_box(&frame[..]);
    let mut stats = BitSliceStats::new();
    let before = ALLOCS.load(Ordering::Relaxed);
    let start = Instant::now();
    for _ in 0..ROUNDS {
        stats.push(black_box(view));
    }
    let elapsed = start.elapsed();
    let allocs = ALLOCS.load(Ordering::Relaxed) - before;

    let mut want = [0u64; 32];
    for &v in frame.iter() {
        for j in 0..32 {
            want[j] += ((v >> j) & 1) as u64;
        }
    }
    for j in 0..32 {
        want[j] *= ROUNDS as u64;
    }

    let gbps = (VALUES * ROUNDS * 4) as f64 / elapsed.as_secs_f64() / 1e9;
    std::println!("frames={} values={}", stats.frames(), stats.values());
    std::println!("allocs_during_push={}", allocs);
    std::println!("throughput={:.3} GB/s", gbps);
    std::println!("planes_head={:?}", &stats.planes()[..4]);

    assert_eq!(stats.planes(), want, "位平面计数与朴素实现不一致");
    assert_eq!(allocs, 0, "统计期间出现 {} 次堆分配", allocs);
    assert!(gbps >= MIN_GBPS, "吞吐 {:.3} GB/s 低于 {} GB/s", gbps, MIN_GBPS);
    assert!(!stats.push(&[]), "空帧未被拒绝");
}
