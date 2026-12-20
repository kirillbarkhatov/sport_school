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
export type PersonCandidate = Schemas["PersonCandidate"];
export type AthleteSearch = Schemas["AthleteSearch"];
export type FoundFederation = Schemas["FoundFederation"];
export type AthleteWrite = Schemas["AthleteWriteRequest"];
export type AthleteUpdateResult = Schemas["AthleteUpdateResult"];
export type LeaveResult = Schemas["LeaveResult"];
export type MergeResult = Schemas["MergeResult"];
export type DocumentUpdate = Schemas["PatchedDocumentUpdateRequest"];
export type DocumentUpdateResult = Schemas["DocumentUpdateResult"];
export type MakeCurrentResult = Schemas["MakeCurrentResult"];
export type DocumentLink = Schemas["DocumentLink"];
export type TelegramResolve = Schemas["TelegramResolve"];
export type GiveAccess = Schemas["GiveAccessRequest"];
export type GiveAccessResult = Schemas["GiveAccessResult"];
export type PeriodWrite = Schemas["PatchedPeriodWriteRequest"];
export type PeriodResult = Schemas["PeriodResult"];
export type UnboundList = Schemas["UnboundList"];
export type UnboundFile = Schemas["UnboundFile"];
export type FormerAthlete = Schemas["FormerAthlete"];
export type Transfer = Schemas["Transfer"];
export type ExportCompetition = Schemas["ExportCompetition"];
export type Review = Schemas["Review"];
export type ReviewPending = Schemas["ReviewPending"];
export type DataChanges = Schemas["DataChanges"];
export type DataChangeItem = Schemas["DataChangeItem"];
export type Access = Schemas["Access"];
export type AccessFamily = Schemas["AccessFamily"];
export type Invitation = Schemas["Invitation"];
export type CoachOverview = Schemas["CoachOverview"];
export type AttendanceStatus = Schemas["Attendee"]["status"];
// BL-77, BL-79: люди и федерации
export type ExternalCandidate = Schemas["ExternalCandidate"];
export type ClubSettings = Schemas["ClubSettings"];
export type ReadyRow = Schemas["ReadyRow"];
export type ReadyInvitation = Schemas["ReadyInvitation"];
export type Visibility = Schemas["Visibility"];
export type Hint = Schemas["Hint"];
export type FederationCandidateRow = Schemas["FederationCandidateRow"];
export type Duplicates = Schemas["Duplicates"];
export type PeopleMergeResult = Schemas["PeopleMergeResult"];

export const MANAGE_API = "/api/manage/v1";

export class ManageApiError extends Error {
  readonly status: number;
  /** Тело ответа с ошибкой: например, кандидаты при 409 «похожий человек уже есть» (BL-70). */
  readonly body: Record<string, unknown>;
  constructor(status: number, message: string, body: Record<string, unknown> = {}) {
    super(message);
    this.name = "ManageApiError";
    this.status = status;
    this.body = body;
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
      throw new ManageApiError(
        response.status,
        (data as { detail?: string }).detail || "Не удалось выполнить запрос",
        data as Record<string, unknown>,
      );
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

  searchAthletes(params: { surname: string; name?: string; date_of_birth?: string | null }) {
    const q = new URLSearchParams();
    q.set("surname", params.surname);
    if (params.name) q.set("name", params.name);
    if (params.date_of_birth) q.set("date_of_birth", params.date_of_birth);
    return this.request<AthleteSearch>("GET", `/athletes/search/?${q.toString()}`);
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

  resolveTelegram(id: number, q: string) {
    return this.request<TelegramResolve>("GET", `/athletes/${id}/access/resolve/?q=${encodeURIComponent(q)}`);
  }

  giveAccess(id: number, data: GiveAccess) {
    return this.request<GiveAccessResult>("POST", `/athletes/${id}/access/`, data);
  }

  makeDocumentCurrent(linkId: number) {
    return this.request<MakeCurrentResult>("POST", `/documents/${linkId}/make-current/`, {});
  }

  documentLink(linkId: number) {
    return this.request<DocumentLink>("POST", `/documents/${linkId}/link/`, {});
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

  files() {
    return this.request<UnboundList>("GET", "/files/");
  }

  bindFile(documentId: number, data: { athlete_id: number; doc_type: string; valid_until?: string | null; comment?: string }) {
    return this.request<AthleteCard>("POST", `/files/${documentId}/bind/`, data);
  }

  fileLink(documentId: number) {
    return this.request<DocumentLink>("POST", `/files/${documentId}/link/`, {});
  }

  deleteFile(documentId: number) {
    return this.request<void>("DELETE", `/files/${documentId}/`);
  }

  former() {
    return this.request<FormerAthlete[]>("GET", "/former/");
  }

  closeFormer(athleteIds: number[]) {
    return this.request<{ count: number }>("POST", "/former/close/", { athlete_ids: athleteIds });
  }

  transfer() {
    return this.request<Transfer>("GET", "/transfer/");
  }

  transferLeave(athleteIds: number[]) {
    return this.request<{ count: number }>("POST", "/transfer/", { athlete_ids: athleteIds });
  }

  review() {
    return this.request<Review>("GET", "/review/");
  }

  reviewLink(id: number) {
    return this.request<DocumentLink>("POST", `/review/${id}/link/`, {});
  }

  reviewAccept(id: number, data: { doc_type: string; valid_until?: string | null }) {
    return this.request<{ detail: string }>("POST", `/review/${id}/accept/`, data);
  }

  dataChanges() {
    return this.request<DataChanges>("GET", "/changes/");
  }

  acceptChange(id: number) {
    return this.request<{ detail: string }>("POST", `/changes/${id}/accept/`, {});
  }

  rejectChange(id: number, reason: string) {
    return this.request<{ detail: string }>("POST", `/changes/${id}/reject/`, { reason });
  }

  reviewReject(id: number, reason: string) {
    return this.request<{ detail: string }>("POST", `/review/${id}/reject/`, { reason });
  }

  access(params: { q?: string; status?: string } = {}) {
    const q = new URLSearchParams();
    if (params.q) q.set("q", params.q);
    if (params.status) q.set("status", params.status);
    const query = q.toString();
    return this.request<Access>("GET", `/access/${query ? `?${query}` : ""}`);
  }

  accessAction<T = { detail: string }>(
    action: "invite" | "revoke-invitation" | "link" | "reject" | "postpone" | "revoke-access",
    data: { user_id?: number; person_id?: number; family_id?: number | null; invitation_id?: number },
  ) {
    return this.request<T>("POST", `/access/${action}/`, data);
  }

  coach() {
    return this.request<CoachOverview>("GET", "/coach/");
  }

  markAttendance(classId: number, athleteId: number, status: AttendanceStatus) {
    return this.request<{ athlete_id: number; status: AttendanceStatus }>(
      "POST",
      `/coach/classes/${classId}/attendance/`,
      { athlete_id: athleteId, status },
    );
  }

  exportCompetitions() {
    return this.request<ExportCompetition[]>("GET", "/exports/competitions/");
  }

  // --- BL-77: федерации в карточке ---
  externalCandidates(athleteId: number) {
    return this.request<{ candidates: ExternalCandidate[] }>("GET", `/athletes/${athleteId}/external-candidates/`);
  }

  linkExternal(athleteId: number, externalAthleteId: number) {
    return this.request<AthleteCard>("POST", `/athletes/${athleteId}/external-links/`, {
      external_athlete_id: externalAthleteId,
    });
  }

  rejectExternal(athleteId: number, externalAthleteId: number) {
    return this.request<AthleteCard>("POST", `/athletes/${athleteId}/external-links/${externalAthleteId}/reject/`, {});
  }

  clubSettings() {
    return this.request<ClubSettings>("GET", "/club/");
  }

  updateClubSettings(protocolNames: string[]) {
    return this.request<ClubSettings>("PATCH", "/club/", { protocol_names: protocolNames });
  }

  // --- BL-79: люди ---
  athleteVisibility(athleteId: number) {
    return this.request<Visibility>("GET", `/athletes/${athleteId}/visibility/`);
  }

  ready() {
    return this.request<ReadyRow[]>("GET", "/people/ready/");
  }

  inviteReady(personId: number) {
    return this.request<ReadyInvitation>("POST", `/people/ready/${personId}/invite/`, {});
  }

  hints() {
    return this.request<{ hints: Hint[] }>("GET", "/people/hints/");
  }

  hintAction(action: "accept" | "dismiss", hint: Pick<Hint, "kind" | "ref" | "person_id">) {
    return this.request<{ detail: string }>("POST", `/people/hints/${action}/`, {
      kind: hint.kind,
      ref: hint.ref,
      person_id: hint.person_id,
    });
  }

  federationCandidates() {
    return this.request<{ rows: FederationCandidateRow[] }>("GET", "/people/federation/");
  }

  duplicates() {
    return this.request<Duplicates>("GET", "/people/duplicates/");
  }

  mergePeople(keepPersonId: number, dropPersonId: number, dryRun: boolean, clusterId?: number) {
    return this.request<PeopleMergeResult>("POST", "/people/duplicates/merge/", {
      keep_person_id: keepPersonId,
      drop_person_id: dropPersonId,
      dry_run: dryRun,
      cluster_id: clusterId ?? null,
    });
  }

  dismissDuplicates(data: { cluster_id?: number; person_ids?: number[] }) {
    return this.request<{ detail: string }>("POST", "/people/duplicates/dismiss/", data);
  }
}

export const exportUrl = (kind: "roster" | "groups" | "application", season?: string) =>
  `${MANAGE_API}/exports/${kind}/${season ? `?season=${encodeURIComponent(season)}` : ""}`;
export const competitionZipUrl = (id: number) => `${MANAGE_API}/exports/competitions/${id}/documents.zip`;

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
