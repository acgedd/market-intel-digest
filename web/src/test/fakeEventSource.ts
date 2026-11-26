import type { ActivityRow } from "../lib/types";

/** Stand-in for the browser EventSource in unit tests (jsdom has none). */
export class FakeEventSource {
  static instances: FakeEventSource[] = [];
  static reset(): void {
    FakeEventSource.instances = [];
  }
  static last(): FakeEventSource {
    const s = FakeEventSource.instances.at(-1);
    if (!s) throw new Error("no EventSource was opened");
    return s;
  }

  readonly url: string;
  readyState = 0;
  closed = false;
  private listeners = new Map<string, Set<(e: Event) => void>>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  get params(): URLSearchParams {
    return new URL(this.url, "http://localhost").searchParams;
  }

  addEventListener(type: string, fn: (e: Event) => void): void {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(fn);
  }

  removeEventListener(type: string, fn: (e: Event) => void): void {
    this.listeners.get(type)?.delete(fn);
  }

  close(): void {
    this.closed = true;
    this.readyState = 2;
  }

  private dispatch(e: Event): void {
    for (const fn of this.listeners.get(e.type) ?? []) fn(e);
  }

  open(): void {
    this.readyState = 1;
    this.dispatch(new Event("open"));
  }

  /** An `activity` event like the backend sends (data = the row as JSON). */
  activity(row: ActivityRow): void {
    this.dispatch(new MessageEvent("activity", { data: JSON.stringify(row), lastEventId: String(row.id) }));
  }

  named(type: "logout" | "error", data: unknown): void {
    this.dispatch(new MessageEvent(type, { data: JSON.stringify(data) }));
  }

  /** Connection problem. closed=true: the browser gave up (401/429/500...); false: it retries by itself. */
  drop(closed: boolean): void {
    this.readyState = closed ? 2 : 0;
    this.dispatch(new Event("error"));
  }
}

export function row(id: number, change: Partial<ActivityRow> = {}): ActivityRow {
  return {
    id,
    created_at: "2026-11-26T14:00:00Z",
    run_id: "abc123",
    step: "search_query",
    keyword_id: "MT-08",
    source: "tavily",
    result_count: 5,
    kept_count: 3,
    reason: `紀錄 ${id}`,
    input_tokens: null,
    output_tokens: null,
    cache_read_tokens: null,
    cache_write_tokens: null,
    cost_usd: null,
    status: "ok",
    error: null,
    ...change,
  };
}
