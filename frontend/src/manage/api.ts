/**
 * Клиент API кабинета менеджера v1 (BL-58). Типы — из docs/api/manage-v1.openapi.yaml (`npm run gen:api:manage`).
 * Сессия Django (cookie), для изменяющих запросов — заголовок X-CSRFToken из cookie csrftoken.
 */
import type { components } from "../api/manage-schema";

type Schemas = components["schemas"];
export type Me = Schemas["Me"];
export type Roster = Schemas["Roster"];
export type RosterRow = Schemas["RosterRow"];
export type DocCell = Schemas["DocCell"];
export type AthleteCard = Schemas["AthleteCard"];

export const MANAGE_API = "/api/manage/v1";

export class ManageApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ManageApiError";
    this.status = status;
  }
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export function csrfToken(): string {
  const value = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1];
  return value ? decodeURIComponent(value) : "";
}

export class ManageApi {
  constructor(private readonly fetchImpl: FetchLike = (input, init) => fetch(input, init)) {}

  async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    let payload: BodyInit | undefined;
    if (body instanceof FormData) payload = body;
    else if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
    const response = await this.fetchImpl(`${MANAGE_API}${path}`, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
    });
    if (response.status === 401 || response.status === 403) {
      if (response.status === 403) {
        const data = await response.json().catch(() => ({}));
        throw new ManageApiError(403, (data as { detail?: string }).detail || "Нет доступа");
      }
      window.location.href = "/login/?next=/manage/";
      throw new ManageApiError(401, "Нужен вход");
    }
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new ManageApiError(response.status, (data as { detail?: string }).detail || "Не удалось выполнить запрос");
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  me() {
    return this.request<Me>("GET", "/me/");
  }

  roster(season?: string) {
    return this.request<Roster>("GET", `/roster/${season ? `?season=${encodeURIComponent(season)}` : ""}`);
  }

  athlete(id: number) {
    return this.request<AthleteCard>("GET", `/athletes/${id}/`);
  }
}
