//! 位切片统计组件。
//!
//! 样本以 `u32` 序列送入，一帧是若干样本。组件分别统计 32 个位平面上为 1 的
//! 样本数，跨帧累加；第 0 位是低位。空帧非法：`push` 返回 `false`、计入
//! `rejected`、不改动统计。
//!
//! # 实现要点
//!
//! 逐样本逐位判断需要 32 次移位与加法。这里改用**字节查表**：
//! [`BIT_TABLE`] 把 1 个字节映射成一个 `u64`，其中第 `8 * k + p` 位等于该字节
//! 第 `p` 位的值。把样本 4 个字节各自查表后累加，就同时得到 32 个位平面的
//! 增量；每个 8 位通道最多容纳 255 次累加而不产生进位，因此每 255 个样本把
//! 各通道的低 8 位落盘到 `planes` 并清零。整个过程只用到栈上的定长数组与
//! `static` 查表（编译期常量、位于只读段），**统计期间零堆分配**，也没有
//! 可变全局状态。
//!
//! 为了隐藏查表与加法之间的依赖延迟，热路径一次处理 510 个样本，把它拆成
//! 两个各 255 样本的通道组交错推进（两组累加器互不相关，可并行发射）。
//!
//! # 健壮性
//!
//! - 空帧：拒绝并计数，状态不变。
//! - 单样本帧：正常累计。
//! - 计数上限：`frames` / `values` / `rejected` 用饱和加法，`planes` 用回绕
//!   加法，任何输入都不会因整数溢出而 panic（debug 构建亦然）。
//! - [`BitSliceStats::push_bytes`] 额外接受字节帧；长度非 4 的倍数（被截成
//!   半个样本）视为畸形帧整帧拒绝，不越界、之后仍可继续。
//! - 全部字段都是普通数据，`BitSliceStats` 自动满足 `Send + Sync`；独立实例
//!   可在多线程下各自统计，只读查询也可安全共享。

/// 每个 8 位累加通道最多容纳的样本数（再累加就会向相邻通道进位）。
const LANE: usize = 255;

/// 热路径一次处理的样本数：两个 [`LANE`] 通道组。
const BLOCK: usize = 2 * LANE;

/// 字节 → 位平面增量表。
///
/// `BIT_TABLE[b]` 的第 `8 * k + p` 位等于 `b` 的第 `p` 位（`k` 无实际含义，
/// 只是把 8 个平面压进一个 `u64` 的通道布局）。编译期求值，位于只读段，
/// 运行期不做初始化、不分配内存。
#[inline]
const fn build_table() -> [u64; 256] {
    let mut table = [0u64; 256];
    let mut byte = 0usize;
    while byte < 256 {
        let mut plane = 0usize;
        let mut word = 0u64;
        while plane < 8 {
            if (byte >> plane) & 1 == 1 {
                word |= 1u64 << (8 * plane);
            }
            plane += 1;
        }
        table[byte] = word;
        byte += 1;
    }
    table
}

static BIT_TABLE: [u64; 256] = build_table();

/// 把一个样本的 4 个字节分别查表累加进 4 个 8 位通道组。
///
/// 调用方保证每个通道组在本轮内最多累加 [`LANE`] 个样本，
/// 因此 `+=` 不会溢出，也没有跨通道进位。
#[inline(always)]
fn add_sample(acc: &mut [u64; 4], sample: u32) {
    let bytes = sample.to_le_bytes();
    acc[0] += BIT_TABLE[bytes[0] as usize];
    acc[1] += BIT_TABLE[bytes[1] as usize];
    acc[2] += BIT_TABLE[bytes[2] as usize];
    acc[3] += BIT_TABLE[bytes[3] as usize];
}

/// 把 4 个通道组各 8 个平面（共 32 个位平面）的低 8 位落盘并清零。
///
/// 用回绕加法，保证任何累计量下都不会 panic；正常量级下等同于普通加法。
#[inline(always)]
fn flush_bank(acc: [u64; 4], planes: &mut [u64; 32]) {
    let mut k = 0usize;
    while k < 4 {
        let mut word = acc[k];
        let mut j = 0usize;
        let base = 8 * k;
        while j < 8 {
            planes[base + j] = planes[base + j].wrapping_add(word & 0xFF);
            word >>= 8;
            j += 1;
        }
        k += 1;
    }
}

/// 统计一帧的位平面增量并累加到 `planes`。
///
/// 单次调用只使用栈上定长数组，无堆分配、无全局可变状态。
fn count_into(planes: &mut [u64; 32], frame: &[u32]) {
    let mut rest = frame;

    // 热路径：每次 510 个样本，左右两组各 255 个交错推进。
    while rest.len() >= BLOCK {
        let (left, tail) = rest.split_at(LANE);
        let right = &tail[..LANE];
        let mut a = [0u64; 4];
        let mut b = [0u64; 4];
        for (&x, &y) in left.iter().zip(right.iter()) {
            add_sample(&mut a, x);
            add_sample(&mut b, y);
        }
        flush_bank(a, planes);
        flush_bank(b, planes);
        rest = &tail[LANE..];
    }

    // 尾部不足 510 个样本：按 255 一组收尾（至多两组）。
    for chunk in rest.chunks(LANE) {
        debug_assert!(chunk.len() <= LANE);
        let mut a = [0u64; 4];
        for &x in chunk {
            add_sample(&mut a, x);
        }
        flush_bank(a, planes);
    }
}

/// 统计一段已是 4 的整数倍长度的字节流（小端 `u32` 样本）。
fn count_bytes_into(planes: &mut [u64; 32], block: &[u8]) {
    let samples = block.len() / 4;
    let mut i = 0usize;
    while i < samples {
        let end = core::cmp::min(i + LANE, samples);
        let mut acc = [0u64; 4];
        while i < end {
            let s = i * 4;
            let sample =
                u32::from_le_bytes([block[s], block[s + 1], block[s + 2], block[s + 3]]);
            add_sample(&mut acc, sample);
            i += 1;
        }
        flush_bank(acc, planes);
    }
}

/// 位切片累加器。
///
/// 所有统计量都是普通值字段：克隆得到独立副本，`&self` 查询可在多线程间
/// 安全共享，`push` 需要 `&mut self`，因此不存在数据竞争。
#[derive(Clone, Debug, Default)]
pub struct BitSliceStats {
    planes: [u64; 32],
    frames: u64,
    values: u64,
    rejected: u64,
}

impl BitSliceStats {
    /// 构造一个空的累加器（不分配堆内存）。
    pub fn new() -> Self {
        Self::default()
    }

    /// 累加一帧，返回是否被接纳。
    ///
    /// 空帧非法：返回 `false`、`rejected` 加一，其余统计保持不变。
    /// 其余任意长度的帧都会被完整统计（包括只含一个样本的帧）。
    pub fn push(&mut self, frame: &[u32]) -> bool {
        if frame.is_empty() {
            self.rejected = self.rejected.saturating_add(1);
            return false;
        }
        count_into(&mut self.planes, frame);
        self.frames = self.frames.saturating_add(1);
        self.values = self.values.saturating_add(frame.len() as u64);
        true
    }

    /// 以字节形式送入一帧（每个样本为小端 `u32`）。
    ///
    /// 字节数为 0 或不是 4 的整数倍，说明帧被截断（例如只剩半个样本）：
    /// 整帧拒绝、计入 `rejected`、不改动统计，之后仍可继续调用。
    pub fn push_bytes(&mut self, bytes: &[u8]) -> bool {
        if bytes.is_empty() || bytes.len() % 4 != 0 {
            self.rejected = self.rejected.saturating_add(1);
            return false;
        }
        let count = (bytes.len() / 4) as u64;
        let mut rest = bytes;
        while !rest.is_empty() {
            // 每次最多处理两块（两个通道组），避免为整帧额外开缓冲。
            let take = core::cmp::min(rest.len(), BLOCK * 4);
            let (block, tail) = rest.split_at(take);
            count_bytes_into(&mut self.planes, block);
            rest = tail;
        }
        self.frames = self.frames.saturating_add(1);
        self.values = self.values.saturating_add(count);
        true
    }

    /// 返回 32 个位平面各自的置位样本数，下标 0 是低位平面。
    pub fn planes(&self) -> [u64; 32] {
        self.planes
    }

    /// 返回已接纳帧数。
    pub fn frames(&self) -> u64 {
        self.frames
    }

    /// 返回已接纳样本数。
    pub fn values(&self) -> u64 {
        self.values
    }

    /// 返回被拒绝的帧数。
    pub fn rejected(&self) -> u64 {
        self.rejected
    }

    /// 清空全部统计。
    pub fn reset(&mut self) {
        *self = Self::default();
    }

    /// 返回某个位平面的置位密度。
    ///
    /// 越界平面或尚无样本时返回 `0.0`。
    pub fn density(&self, plane: usize) -> f64 {
        if plane >= 32 || self.values == 0 {
            return 0.0;
        }
        self.planes[plane] as f64 / self.values as f64
    }
}
