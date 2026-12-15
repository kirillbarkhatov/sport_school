/**
 * Клиент публичного API трансляции v1 (ADR-0001). Типы — из OpenAPI-схемы (`npm run gen:api`),
 * вручную поля не описываются.
 *
 * Опрос: прошлый ETag уходит в If-None-Match; на 304 возвращаются прежние данные без разбора JSON.
 */
import type { components } from "./schema";

export type LiveEvent = components["schemas"]["Event"];
export type GroupSummary = components["schemas"]["GroupSummary"];
export type GroupTable = components["schemas"]["GroupTable"];
export type TableRow = components["schemas"]["TableRow"];
export type StartList = components["schemas"]["StartList"];
export type StartRow = components["schemas"]["StartRow"];
export type RunValue = components["schemas"]["RunValue"];
export type FinalProtocol = components["schemas"]["FinalProtocol"];
export type EventList = components["schemas"]["EventList"];
export type EventListItem = components["schemas"]["EventListItem"];
export type SearchResult = components["schemas"]["SearchResult"];
export type SearchHit = components["schemas"]["SearchHit"];
export type Schedule = components["schemas"]["Schedule"];
export type ScheduleItem = components["schemas"]["ScheduleItem"];

export const API_BASE = "/api/live/v1";

export class LiveApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "LiveApiError";
    this.status = status;
  }

  /** 404 — нет такой трансляции, 410 — закрыта: повторять опрос бессмысленно. */
  get isFinal(): boolean {
    return this.status === 404 || this.status === 410;
  }
}

export interface Fetched<T> {
  data: T;
  etag: string | null;
  changed: boolean;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class LiveApi {
  private readonly cache = new Map<string, { etag: string; data: unknown }>();
  private readonly fetchImpl: FetchLike;
  private readonly token: string;

  constructor(token: string, fetchImpl: FetchLike = (input, init) => fetch(input, init)) {
    this.token = encodeURIComponent(token);
    this.fetchImpl = fetchImpl;
  }

  event(signal?: AbortSignal): Promise<Fetched<LiveEvent>> {
    return this.get<LiveEvent>(`/events/${this.token}/`, signal);
  }

  groupTable(groupId: number, signal?: AbortSignal): Promise<Fetched<GroupTable>> {
    return this.get<GroupTable>(`/events/${this.token}/groups/${groupId}/`, signal);
  }

  final(signal?: AbortSignal): Promise<Fetched<FinalProtocol>> {
    return this.get<FinalProtocol>(`/events/${this.token}/final/`, signal);
  }

  startList(groupId: number, run?: 1 | 2, signal?: AbortSignal): Promise<Fetched<StartList>> {
    const query = run ? `?run=${run}` : "";
    return this.get<StartList>(`/events/${this.token}/groups/${groupId}/start-list/${query}`, signal);
  }

  private async get<T>(path: string, signal?: AbortSignal): Promise<Fetched<T>> {
    const cached = this.cache.get(path);
    const headers: Record<string, string> = { Accept: "application/json" };
    if (cached) headers["If-None-Match"] = cached.etag;
    const response = await this.fetchImpl(API_BASE + path, { headers, signal, credentials: "omit" });
    if (response.status === 304 && cached) {
      return { data: cached.data as T, etag: cached.etag, changed: false };
    }
    if (!response.ok) {
      let detail = response.statusText;
      try {
        detail = ((await response.json()) as { detail?: string }).detail ?? detail;
      } catch {
        // тело не JSON — оставляем текст статуса
      }
      throw new LiveApiError(response.status, detail);
    }
    const data = (await response.json()) as T;
    const etag = response.headers.get("ETag");
    if (etag) this.cache.set(path, { etag, data });
    return { data, etag, changed: true };
  }
}

/** Каталог (B4): без токена трансляции, организация — по домену сайта. */
export async function fetchCatalog<T>(
  path: "/events/" | "/schedule/" | `/search/?q=${string}`,
  signal?: AbortSignal,
  fetchImpl: FetchLike = (input, init) => fetch(input, init),
): Promise<T> {
  const response = await fetchImpl(API_BASE + path, {
    headers: { Accept: "application/json" },
    signal,
    credentials: "omit",
  });
  if (!response.ok) throw new LiveApiError(response.status, response.statusText);
  return (await response.json()) as T;
}
