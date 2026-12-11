//! 位切片统计组件（桩）。
//!
//! 样本以 u32 序列送入，一帧是若干样本。组件分别统计 32 个位平面上为 1 的样本数，
//! 跨帧累加；第 0 位是低位。空帧非法：push 返回 false、计入 rejected、不改动统计。

#[derive(Clone, Debug)]
pub struct BitSliceStats {
    _priv: (),
}

impl Default for BitSliceStats {
    fn default() -> Self {
        Self::new()
    }
}

impl BitSliceStats {
    pub fn new() -> Self {
        todo!("构造累加器")
    }

    pub fn push(&mut self, frame: &[u32]) -> bool {
        todo!("累加一帧，空帧返回 false")
    }

    pub fn planes(&self) -> [u64; 32] {
        todo!("返回 32 个位平面各自的置位样本数")
    }

    pub fn frames(&self) -> u64 {
        todo!("返回已接纳帧数")
    }

    pub fn values(&self) -> u64 {
        todo!("返回已接纳样本数")
    }

    pub fn rejected(&self) -> u64 {
        todo!("返回被拒绝的帧数")
    }

    pub fn reset(&mut self) {
        todo!("清空全部统计")
    }

    pub fn density(&self, plane: usize) -> f64 {
        todo!("返回某个位平面的置位密度，越界或无样本时为 0.0")
    }
}
