/**
 * Клиент API Кабинета v1 (BL-37). Типы — из docs/api/cabinet-v1.openapi.yaml (`npm run gen:api:cabinet`).
 *
 * Токен сессии живёт только в памяти этого модуля: не в localStorage и не в CloudStorage Telegram
 * (раздел 6 концепции — без следов на устройстве). Истекла сессия (401) — вход заново по initData.
 */
import type { components } from "../api/cabinet-schema";

export type Session = components["schemas"]["Session"];
export type Me = components["schemas"]["Me"];
export type State = Me["state"];
export type ConsentText = components["schemas"]["ConsentText"];
export type ConsentRequest = components["schemas"]["ConsentRequestRequest"];
export type AthleteCard = components["schemas"]["AthleteCard"];
export type AthleteDetail = components["schemas"]["AthleteDetail"];
export type Training = components["schemas"]["Training"];
export type DocumentChip = components["schemas"]["DocumentChip"];
export type DocumentCard = components["schemas"]["DocumentCard"];
export type UploadType = components["schemas"]["UploadType"];
export type Start = components["schemas"]["Start"];
export type AthleteDocuments = components["schemas"]["AthleteDocuments"];
export type Submission = components["schemas"]["Submission"];
export type FileLink = components["schemas"]["FileLink"];
export type MyData = components["schemas"]["MyData"];
export type Invites = components["schemas"]["Invites"];
export type InviteResult = components["schemas"]["InviteResult"];
export type DataChange = components["schemas"]["DataChange"];
export type DataChangeRequest = components["schemas"]["DataChangeRequestRequest"];

export const CABINET_API = "/api/cabinet/v1";

export class CabinetApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "CabinetApiError";
    this.status = status;
  }
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class CabinetApi {
  private token = "";

  constructor(
    private readonly initData: () => string,
    private readonly fetchImpl: FetchLike = (input, init) => fetch(input, init),
  ) {}

  get hasSession(): boolean {
    return this.token !== "";
  }

  /** Вход по initData. Без учётной записи токена нет — только состояние. */
  async login(): Promise<Session> {
    const session = await this.request<Session>("POST", "/session/", { withInitData: true, auth: false });
    this.token = session.token;
    return session;
  }

  async logout(): Promise<void> {
    if (!this.token) return;
    try {
      await this.request("POST", "/session/end/");
    } finally {
      this.token = "";
    }
  }

  me = () => this.request<Me>("GET", "/me/");
  athletes = () => this.request<AthleteCard[]>("GET", "/athletes/");
  athlete = (id: number) => this.request<AthleteDetail>("GET", `/athletes/${id}/`);
  trainings = (id: number) => this.request<Training[]>("GET", `/athletes/${id}/trainings/`);
  giveConsent = (body: ConsentRequest) =>
    this.request<Me>("POST", "/consent/", { body, withInitData: true });
  revokeConsent = () => this.request<Me>("POST", "/consent/revoke/");
  documents = (id: number) => this.request<AthleteDocuments>("GET", `/athletes/${id}/documents/`);
  uploadDocument = (id: number, docType: string, file: File, validUntil?: string | null) => {
    const form = new FormData();
    form.append("doc_type", docType);
    form.append("file", file);
    if (validUntil) form.append("valid_until", validUntil);
    return this.request<Submission>("POST", `/athletes/${id}/documents/`, { form });
  };
  fileLink = (submissionId: number) => this.request<FileLink>("POST", `/submissions/${submissionId}/link/`);
  starts = (id: number) => this.request<Start[]>("GET", `/athletes/${id}/starts/`);
  startDocumentLink = (athleteId: number, docId: number) =>
    this.request<FileLink>("POST", `/athletes/${athleteId}/starts/documents/${docId}/link/`);
  /** Действующий документ или прежняя версия из карточки (BL-44). */
  documentLink = (athleteId: number, linkId: number) =>
    this.request<FileLink>("POST", `/athletes/${athleteId}/documents/${linkId}/link/`);

  /** «Мои данные» (BL-67): телефон и e-mail — сразу, ФИО и сведения о ребёнке — на проверку менеджеру. */
  myData = () => this.request<MyData>("GET", "/me/data/");
  updateContacts = (body: { phone?: string; email?: string }) =>
    this.request<MyData>("PATCH", "/me/contacts/", { body });
  proposeChange = (body: DataChangeRequest) => this.request<MyData>("POST", "/me/changes/", { body });

  /** «Пригласить представителя» (BL-68). */
  invites = (athleteId: number) => this.request<Invites>("GET", `/athletes/${athleteId}/invites/`);
  invite = (athleteId: number, body: { surname: string; name: string; middlename?: string; relation: string }) =>
    this.request<InviteResult>("POST", `/athletes/${athleteId}/invites/`, { body });
  cancelInvite = (athleteId: number, invitationId: number) =>
    this.request<Invites>("POST", `/athletes/${athleteId}/invites/${invitationId}/cancel/`);

  private async request<T>(
    method: string,
    path: string,
    options: { body?: unknown; form?: FormData; withInitData?: boolean; auth?: boolean; retried?: boolean } = {},
  ): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (options.auth !== false && this.token) headers.Authorization = `Cabinet ${this.token}`;
    if (options.withInitData) headers["X-Telegram-Init-Data"] = this.initData();
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    const response = await this.fetchImpl(`${CABINET_API}${path}`, {
      method,
      headers,
      // FormData: Content-Type с границей ставит сам браузер
      body: options.form ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
      cache: "no-store",
      credentials: "omit",
    });
    if (response.status === 401 && options.auth !== false && !options.retried) {
      // сессия истекла (30 мин без активности): тихо входим заново и повторяем один раз
      await this.login();
      return this.request<T>(method, path, { ...options, retried: true });
    }
    if (response.status === 204) return undefined as T;
    if (!response.ok) {
      let detail = `Ошибка ${response.status}`;
      try {
        detail = ((await response.json()) as { detail?: string }).detail ?? detail;
      } catch {
        /* тело не JSON */
      }
      throw new CabinetApiError(response.status, detail);
    }
    return (await response.json()) as T;
  }
}
