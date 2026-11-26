import { vi } from "vitest";

/** Fake fetch for unit tests: no network. Routes are "METHOD /path" (query string ignored). */

export type FakeHandler = (url: URL, init: RequestInit) => Response | Promise<Response>;

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

export function noContent(): Response {
  return new Response(null, { status: 204 });
}

export interface FakeCall {
  method: string;
  url: URL;
  init: RequestInit;
}

export function installFetch(routes: Record<string, FakeHandler>): FakeCall[] {
  const calls: FakeCall[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), "http://localhost");
      const method = (init.method ?? "GET").toUpperCase();
      calls.push({ method, url, init });
      const handler = routes[`${method} ${url.pathname}`];
      if (!handler) return json(404, { detail: `fake: no route ${method} ${url.pathname}` });
      return handler(url, init);
    }),
  );
  return calls;
}

export const ME = { username: "tester", expires_at: "2026-12-01T00:00:00Z" };
