/**
 * Live activity over Server-Sent Events (plan section 3).
 *
 * - Short breaks: the browser's EventSource reconnects by itself and sends Last-Event-ID,
 *   so the backend continues after the last row. Rows already seen (same or lower id) are dropped.
 * - Connection fully closed (401, 429, 500, backend restarting): EventSource gives up and does not
 *   say why. We ask /api/auth/me: 401 -> login page; otherwise reconnect ourselves with
 *   after_id=<last id seen>, waiting 3, 6, 12, 30 s, then every 30 s.
 * - `logout` event -> login page. `error` event (backend stream failed, already logged) -> stop,
 *   show it, no automatic retry.
 */
import { backendText, translate } from "./i18n";
import type { ActivityRow } from "./types";

export interface EventSourceLike {
  readonly readyState: number;
  close(): void;
  addEventListener(type: string, listener: (event: Event) => void): void;
}

export type StreamStatus = "connecting" | "open" | "reconnecting" | "failed";
export type AuthCheck = "ok" | "unauthorized" | "unknown";

export const RETRY_DELAYS_MS = [3000, 6000, 12000, 30000];
export const TOO_MANY_HINT_AFTER = 3;
/**
 * While connected, check every 20 s that the backend is still there. Needed because a proxy in
 * between (the Vite dev server, later perhaps another one) can keep the browser's connection open
 * after the backend has stopped, and EventSource then never reports an error.
 * Uses the public /api/health, not /api/auth/me, so an open page does not keep the login alive.
 */
export const WATCHDOG_MS = 20000;
const CLOSED = 2;

export interface StreamOptions {
  runId?: string | null;
  /** Continue after this id; null = from the newest row at connect time. */
  afterId?: number | null;
  onRow: (row: ActivityRow) => void;
  onStatus: (status: StreamStatus, detail?: string) => void;
  onLogout: () => void;
  checkAuth: () => Promise<AuthCheck>;
  /** True when the backend answers (GET /api/health). */
  probe: () => Promise<boolean>;
  createSource?: (url: string) => EventSourceLike;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export function streamUrl(afterId: number | null, runId?: string | null): string {
  const q = new URLSearchParams();
  if (afterId !== null) q.set("after_id", String(afterId));
  if (runId) q.set("run_id", runId);
  const query = q.toString();
  return `/api/activity/stream${query ? `?${query}` : ""}`;
}

export class ActivityStream {
  private source: EventSourceLike | null = null;
  private lastId: number | null;
  private attempt = 0;
  private timer: unknown = null;
  private watch: unknown = null;
  private stopped = false;
  private readonly o: StreamOptions;
  private readonly create: (url: string) => EventSourceLike;
  private readonly setTimer: (fn: () => void, ms: number) => unknown;
  private readonly clearTimer: (handle: unknown) => void;

  constructor(options: StreamOptions) {
    this.o = options;
    this.lastId = options.afterId ?? null;
    this.create = options.createSource ?? ((url) => new EventSource(url));
    this.setTimer = options.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
    this.clearTimer = options.clearTimer ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>));
  }

  get lastSeenId(): number | null {
    return this.lastId;
  }

  start(): void {
    this.stopped = false;
    this.open();
  }

  /** The reconnect button. */
  reconnectNow(): void {
    this.cancelTimer();
    this.closeSource();
    this.attempt = 0;
    this.stopped = false;
    this.open();
  }

  /** Leaving the page, changing the run, logging out. */
  stop(): void {
    this.stopped = true;
    this.cancelTimer();
    this.closeSource();
  }

  private open(): void {
    this.o.onStatus(this.attempt ? "reconnecting" : "connecting");
    const src = this.create(streamUrl(this.lastId, this.o.runId));
    this.source = src;
    const mine = () => this.source === src && !this.stopped;

    src.addEventListener("open", () => {
      if (!mine()) return;
      this.attempt = 0;
      this.o.onStatus("open");
      this.startWatch(src);
    });
    src.addEventListener("activity", (event) => {
      if (!mine()) return;
      let row: ActivityRow;
      try {
        row = JSON.parse((event as MessageEvent).data) as ActivityRow;
      } catch (err) {
        console.error("[activity] unreadable event", err);
        return;
      }
      if (typeof row?.id !== "number") return;
      if (this.lastId !== null && row.id <= this.lastId) return; // seen already (reconnect overlap)
      this.lastId = row.id;
      this.o.onRow(row);
    });
    src.addEventListener("logout", () => {
      if (!mine()) return;
      this.stop();
      this.o.onLogout();
    });
    src.addEventListener("error", (event) => {
      if (!mine()) return;
      const data = (event as MessageEvent).data;
      if (typeof data === "string") {
        // `event: error` sent by the backend: the stream failed on the server.
        let detail = translate("stream.error");
        try {
          const parsed = JSON.parse(data) as { detail?: unknown; code?: unknown; params?: unknown };
          detail = backendText(parsed.code, parsed.params, parsed.detail) ?? detail;
        } catch {
          /* keep the default text */
        }
        console.error("[activity] stream error event:", detail);
        this.closeSource();
        this.o.onStatus("failed", detail);
        return;
      }
      if (src.readyState === CLOSED) {
        this.closeSource();
        void this.recover();
      } else {
        this.o.onStatus("reconnecting", translate("stream.dropped_auto"));
      }
    });
  }

  private async recover(): Promise<void> {
    this.o.onStatus("reconnecting", translate("stream.dropped_checking"));
    const auth = await this.o.checkAuth();
    if (this.stopped) return;
    if (auth === "unauthorized") {
      this.stop();
      this.o.onLogout();
      return;
    }
    const delay = RETRY_DELAYS_MS[Math.min(this.attempt, RETRY_DELAYS_MS.length - 1)];
    this.attempt += 1;
    let detail = translate("stream.retry_in", { attempt: this.attempt, seconds: delay / 1000 });
    if (this.attempt >= TOO_MANY_HINT_AFTER && auth === "ok") {
      detail += translate("stream.hint_too_many");
    } else if (auth === "unknown") {
      detail += translate("stream.hint_backend_down");
    }
    this.o.onStatus("reconnecting", detail);
    this.timer = this.setTimer(() => {
      this.timer = null;
      if (!this.stopped) this.open();
    }, delay);
  }

  private startWatch(src: EventSourceLike): void {
    this.cancelWatch();
    const tick = async () => {
      this.watch = null;
      if (this.source !== src || this.stopped) return;
      const ok = await this.o.probe();
      if (this.source !== src || this.stopped) return;
      if (ok) {
        this.watch = this.setTimer(() => void tick(), WATCHDOG_MS);
        return;
      }
      console.error("[activity] backend not answering; reconnecting");
      this.closeSource();
      void this.recover();
    };
    this.watch = this.setTimer(() => void tick(), WATCHDOG_MS);
  }

  private cancelWatch(): void {
    if (this.watch !== null) this.clearTimer(this.watch);
    this.watch = null;
  }

  private cancelTimer(): void {
    if (this.timer !== null) this.clearTimer(this.timer);
    this.timer = null;
  }

  private closeSource(): void {
    this.cancelWatch();
    this.source?.close();
    this.source = null;
  }
}
