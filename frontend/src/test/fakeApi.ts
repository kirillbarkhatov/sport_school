import { vi } from "vitest";
import { catalog, event, final, schedule, searchHits, start11run1, start11run2, table11 } from "./fixtures";

type Route = (url: URL) => { status: number; body?: unknown; etag?: string } | undefined;

const json = (status: number, body: unknown, etag?: string) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...(etag ? { ETag: etag } : {}) },
  });

/** Подменяет fetch: синтетическая трансляция `tok`; `override` перехватывает отдельные адреса. */
export function installFakeApi(override?: Route) {
  const calls: string[] = [];
  const fetchMock = vi.fn(async (input: string) => {
    const url = new URL(input, "https://ksclub.example");
    calls.push(url.pathname + url.search);
    const custom = override?.(url);
    if (custom) return json(custom.status, custom.body, custom.etag);
    const p = url.pathname;
    if (p === "/api/live/v1/events/") return json(200, catalog);
    if (p === "/api/live/v1/schedule/") return json(200, schedule);
    if (p === "/api/live/v1/search/") {
      const q = url.searchParams.get("q") ?? "";
      return json(200, { query: q, hits: searchHits.filter((h) => h.full_name.toLowerCase().includes(q.toLowerCase())) });
    }
    if (p === "/api/live/v1/events/tok/final/") return json(200, final, '"f42"');
    if (p === "/api/live/v1/events/tok/") return json(200, event, '"v42"');
    if (p === "/api/live/v1/events/tok/groups/11/") return json(200, table11, '"t42"');
    if (p === "/api/live/v1/events/tok/groups/11/start-list/")
      return json(200, url.searchParams.get("run") === "1" ? start11run1 : start11run2);
    const m = p.match(/^\/api\/live\/v1\/events\/tok\/groups\/(\d+)\/$/);
    if (m) {
      const group = event.groups.find((g) => g.id === Number(m[1]));
      if (group) return json(200, { group, rows: [], after_run1: [] });
    }
    return json(404, { detail: "Не найдено" });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}
