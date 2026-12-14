// SPDX-License-Identifier: MIT
//! Where a frame's time goes. The encoders, the queue's thread and the completion thread add to
//! these counters, and the completion thread prints one line of them every `PERIOD` while command
//! buffers complete (`SWEETMTL_STATS=0` turns the line off). On the phone the line is in
//! /private/var/sweetmtl/log/<process>.log.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::sync::OnceLock;
use std::time::Instant;

const PERIOD_NS: u64 = 10_000_000_000;

pub(crate) struct Stats {
    /// draws recorded, and those with a texture barrier before them (a framebuffer fetch)
    pub(crate) draws: AtomicU64,
    pub(crate) barrier_draws: AtomicU64,
    /// in `RenderCommandEncoder::draw` (the caller's thread), and in the binder for those draws
    /// (the queue's thread)
    pub(crate) record_ns: AtomicU64,
    pub(crate) bind_ns: AtomicU64,
    /// draws whose command an earlier draw's was (the queue's bind cache)
    pub(crate) bind_hits: AtomicU64,
    /// command buffers replayed: with a render pass (a frame), with other work, without commands
    pub(crate) frames: AtomicU64,
    pub(crate) other: AtomicU64,
    pub(crate) empty: AtomicU64,
    /// commit to the queue thread taking it; the replay with its flush
    pub(crate) queued_ns: AtomicU64,
    pub(crate) replay_ns: AtomicU64,
    /// the completion thread's waits on fences
    pub(crate) fence_ns: AtomicU64,
    /// a frame's commit to its completion
    pub(crate) latency_ns: AtomicU64,
    /// callers blocked in waitUntilScheduled / waitUntilCompleted
    pub(crate) wait_scheduled_ns: AtomicU64,
    pub(crate) wait_completed_ns: AtomicU64,
    printed_ns: AtomicU64,
}

pub(crate) static S: Stats = Stats {
    draws: AtomicU64::new(0),
    barrier_draws: AtomicU64::new(0),
    record_ns: AtomicU64::new(0),
    bind_ns: AtomicU64::new(0),
    bind_hits: AtomicU64::new(0),
    frames: AtomicU64::new(0),
    other: AtomicU64::new(0),
    empty: AtomicU64::new(0),
    queued_ns: AtomicU64::new(0),
    replay_ns: AtomicU64::new(0),
    fence_ns: AtomicU64::new(0),
    latency_ns: AtomicU64::new(0),
    wait_scheduled_ns: AtomicU64::new(0),
    wait_completed_ns: AtomicU64::new(0),
    printed_ns: AtomicU64::new(0),
};

/// Nanoseconds since the first call.
pub(crate) fn now_ns() -> u64 {
    static START: OnceLock<Instant> = OnceLock::new();
    START.get_or_init(Instant::now).elapsed().as_nanos() as u64
}

/// Adds the time from its making to its drop.
pub(crate) struct Timed(&'static AtomicU64, u64);

pub(crate) fn timed(counter: &'static AtomicU64) -> Timed {
    Timed(counter, now_ns())
}

impl Drop for Timed {
    fn drop(&mut self) {
        self.0.fetch_add(now_ns().saturating_sub(self.1), Relaxed);
    }
}

fn enabled() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| std::env::var_os("SWEETMTL_STATS").is_none_or(|v| v != "0"))
}

/// The completion thread, after a command buffer completed: the line, when `PERIOD` has passed.
pub(crate) fn report() {
    if !enabled() {
        return;
    }
    let now = now_ns();
    let last = S.printed_ns.load(Relaxed);
    if now.saturating_sub(last) < PERIOD_NS || S.printed_ns.compare_exchange(last, now, Relaxed, Relaxed).is_err() {
        return;
    }
    let take = |c: &AtomicU64| c.swap(0, Relaxed);
    let (frames, other, empty) = (take(&S.frames), take(&S.other), take(&S.empty));
    let (draws, barriers, hits) = (take(&S.draws), take(&S.barrier_draws), take(&S.bind_hits));
    let secs = (now - last) as f64 * 1e-9;
    let per = |ns: u64| ns as f64 * 1e-6 / frames.max(1) as f64;
    let line = format!(
        "{:.1} frames/s over {secs:.1} s ({other} other command buffers, {empty} empty); a frame: {:.0} draws ({:.1} after a \
         barrier) recorded in {:.2} ms and bound in {:.2} ms ({:.0} % from the cache), queued {:.2} ms, replayed in {:.2} ms, done {:.2} ms after its \
         commit; all in the period: fence waits {:.0} ms, callers waiting {:.0} ms for scheduling and {:.0} ms for completion",
        frames as f64 / secs,
        draws as f64 / frames.max(1) as f64,
        barriers as f64 / frames.max(1) as f64,
        per(take(&S.record_ns)),
        per(take(&S.bind_ns)),
        hits as f64 * 100.0 / draws.max(1) as f64,
        per(take(&S.queued_ns)),
        per(take(&S.replay_ns)),
        per(take(&S.latency_ns)),
        take(&S.fence_ns) as f64 * 1e-6,
        take(&S.wait_scheduled_ns) as f64 * 1e-6,
        take(&S.wait_completed_ns) as f64 * 1e-6,
    );
    // the first period has no beginning to count from
    if last != 0 && frames + other > 0 {
        crate::device::log(format_args!("{line}"));
    }
}
