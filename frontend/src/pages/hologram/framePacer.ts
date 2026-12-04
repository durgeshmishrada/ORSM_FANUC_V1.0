/**
 * Frame pacing for the sign-in hologram: adapts to the screen it runs on.
 * - Draws on every refresh up to about 75 Hz (60 Hz screens get 60 frames a second); faster screens skip refreshes at an even
 *   rhythm (120 Hz → 60, 144 Hz → 72).
 * - Learns the refresh interval from the browser's refresh timestamps and notices when the computer cannot keep up
 *   (too many frames later than the screen allows), so the caller can lower the rendering resolution.
 */
export const MIN_FRAME_MS = 12.5;
const WINDOW = 90;            // drawn frames judged together (about 1.5 s at 60 Hz) ...
const WINDOW_MS = 1500;       // ... or 1.5 s of them, whichever comes first (a slow computer is noticed quickly)
const MIN_FRAMES = 8;
const SLOWEST_SCREEN_HZ = 60;
const LATE_SHARE = 0.25;      // more late frames than this → too slow

export class FramePacer {
  private lastDraw = 0;
  private lastRefresh = 0;
  private refreshMs = Infinity;
  private intervals: number[] = [];

  /** Forget timing, e.g. after the tab was hidden (the gap would count as one very late frame). */
  reset(): void {
    this.lastDraw = 0;
    this.lastRefresh = 0;
    this.intervals = [];
  }

  /** Call with each refresh timestamp (ms); true when a frame should be drawn now. */
  tick(now: number): boolean {
    if (this.lastRefresh) {
      const gap = now - this.lastRefresh;
      if (gap >= 4) this.refreshMs = Math.min(this.refreshMs, gap);   // shortest gap seen = the screen's refresh interval
    }
    this.lastRefresh = now;
    if (this.lastDraw && now - this.lastDraw < MIN_FRAME_MS) return false;
    if (this.lastDraw) this.intervals.push(now - this.lastDraw);
    this.lastDraw = now;
    return true;
  }

  /** Interval between drawn frames the screen allows when nothing is late (ms). */
  expectedMs(): number {
    // A computer that is slow from the first frame also gets slow refresh timestamps; screens refresh at least 60 times a
    // second, so a longer refresh interval is not believed.
    const refresh = Math.min(this.refreshMs, 1000 / SLOWEST_SCREEN_HZ);
    return refresh * Math.max(1, Math.ceil(MIN_FRAME_MS / refresh - 1e-6));
  }

  /** After a full window of frames: true when too many came late. Starts a new window either way. */
  tooSlow(): boolean {
    const n = this.intervals.length;
    const spanMs = this.intervals.reduce((a, b) => a + b, 0);
    if (n < WINDOW && (spanMs < WINDOW_MS || n < MIN_FRAMES)) return false;
    const limit = this.expectedMs() * 1.5;
    const late = this.intervals.filter((d) => d > limit).length;
    this.intervals = [];
    return late / n > LATE_SHARE;
  }
}
