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
export type Options = Schemas["Options"];
export type SimilarAthlete = Schemas["SimilarAthlete"];
export type AthleteWrite = Schemas["AthleteWriteRequest"];
export type AthleteUpdateResult = Schemas["AthleteUpdateResult"];
export type LeaveResult = Schemas["LeaveResult"];
export type MergeResult = Schemas["MergeResult"];
export type DocumentUpdate = Schemas["PatchedDocumentUpdateRequest"];
export type DocumentUpdateResult = Schemas["DocumentUpdateResult"];
export type PeriodWrite = Schemas["PatchedPeriodWriteRequest"];
export type PeriodResult = Schemas["PeriodResult"];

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

  options() {
    return this.request<Options>("GET", "/options/");
  }

  similar(params: { surname: string; name?: string; date_of_birth?: string | null; exclude?: number }) {
    const q = new URLSearchParams();
    q.set("surname", params.surname);
    if (params.name) q.set("name", params.name);
    if (params.date_of_birth) q.set("date_of_birth", params.date_of_birth);
    if (params.exclude) q.set("exclude", String(params.exclude));
    return this.request<SimilarAthlete[]>("GET", `/athletes/similar/?${q.toString()}`);
  }

  createAthlete(data: AthleteWrite) {
    return this.request<AthleteCard>("POST", "/athletes/", data);
  }

  updateAthlete(id: number, data: Partial<AthleteWrite>) {
    return this.request<AthleteUpdateResult>("PATCH", `/athletes/${id}/edit/`, data);
  }

  leave(id: number) {
    return this.request<LeaveResult>("POST", `/athletes/${id}/leave/`, {});
  }

  returnToClub(id: number, data: { period_id?: number | null; group_ids?: number[] } = {}) {
    return this.request<AthleteCard>("POST", `/athletes/${id}/return/`, data);
  }

  merge(id: number, dropId: number, dryRun: boolean) {
    return this.request<MergeResult>("POST", `/athletes/${id}/merge/`, { drop_id: dropId, dry_run: dryRun });
  }

  uploadDocument(id: number, form: FormData) {
    return this.request<AthleteCard>("POST", `/athletes/${id}/documents/`, form);
  }

  updateDocument(linkId: number, data: DocumentUpdate) {
    return this.request<DocumentUpdateResult>("PATCH", `/documents/${linkId}/`, data);
  }

  documentLink(linkId: number) {
    return this.request<{ url: string; expires_in: number }>("POST", `/documents/${linkId}/link/`, {});
  }

  addPeriod(id: number, data: PeriodWrite) {
    return this.request<AthleteCard>("POST", `/athletes/${id}/periods/`, data);
  }

  updatePeriod(periodId: number, data: PeriodWrite) {
    return this.request<PeriodResult>("PATCH", `/periods/${periodId}/`, data);
  }

  deletePeriod(periodId: number) {
    return this.request<PeriodResult>("DELETE", `/periods/${periodId}/`);
  }

  uploadPhoto(id: number, photo: Blob) {
    const form = new FormData();
    form.append("photo", photo, "photo.jpg");
    return this.request<AthleteCard>("POST", `/athletes/${id}/photo/`, form);
  }

  deletePhoto(id: number) {
    return this.request<AthleteCard>("DELETE", `/athletes/${id}/photo/`);
  }
}

const optionsCache = new WeakMap<ManageApi, Promise<Options>>();

/** Справочники (клубы, группы, разряды, сезоны, типы документов) — один запрос на сессию страницы. */
export function loadOptions(api: ManageApi): Promise<Options> {
  let found = optionsCache.get(api);
  if (!found) {
    found = api.options();
    found.catch(() => optionsCache.delete(api));
    optionsCache.set(api, found);
  }
  return found;
}
