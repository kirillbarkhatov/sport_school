/**
 * Mini App «Кабинет» (BL-37): К1 вход и состояния, К7 согласие, К2 мои спортсмены, К3 спортсмен, К6 профиль.
 * Документы (BL-38, BL-53): карточка на документ, загрузка по шагам, свои файлы; фото (BL-54). Данные — из API Кабинета, на устройстве ничего не сохраняется.
 */
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { Link, Navigate, Route, Routes, useNavigate, useParams } from "react-router";
import { getTelegram } from "../telegram";
import {
  CabinetApi,
  CabinetApiError,
  type AthleteCard,
  type AthleteDetail,
  type AthleteDocuments,
  type DocumentCard,
  type DocumentChip,
  type Me,
  type Start,
  type Training,
  type UploadType,
} from "./api";
import { Icon, type IconName } from "../shared/icons";
import { FileViewer, type ViewerItem } from "../shared/FileViewer";
import { MyDataSection } from "./MyData";
import { InviteSection } from "./Invite";

type Ctx = { api: CabinetApi; me: Me; setMe: (me: Me) => void };
const CabinetContext = createContext<Ctx | null>(null);

function useCabinet(): Ctx {
  const ctx = useContext(CabinetContext);
  if (!ctx) throw new Error("CabinetContext не задан");
  return ctx;
}

/** Системная кнопка «Назад» Telegram на вложенных экранах. */
function useBackButton(to: string | null) {
  const navigate = useNavigate();
  useEffect(() => {
    const back = getTelegram()?.BackButton;
    if (!back) return;
    if (!to) {
      back.hide();
      return;
    }
    const handler = () => navigate(to);
    back.onClick(handler);
    back.show();
    return () => {
      back.offClick(handler);
      back.hide();
    };
  }, [navigate, to]);
}

const STATE_TEXT: Record<string, { title: string; text: string }> = {
  no_account: {
    title: "Нет доступа",
    text: "Откройте бота клуба и нажмите «Старт», чтобы запросить доступ, или перейдите по ссылке-приглашению от администратора.",
  },
  pending: { title: "Заявка на рассмотрении", text: "Обычно это занимает до суток. Мы сообщили администратору." },
  revoked: { title: "Доступ закрыт", text: "Если это ошибка — напишите администратору клуба." },
  closed: { title: "Кабинет скоро откроется", text: "Клуб готовит текст согласия на обработку данных." },
};

export function StateScreen({ state }: { state: string }) {
  const info = STATE_TEXT[state] ?? { title: "Не удалось открыть Кабинет", text: "Попробуйте позже." };
  return (
    <main className="page cab-center" data-testid={`state-${state}`}>
      <h1 className="title">{info.title}</h1>
      <p className="muted">{info.text}</p>
    </main>
  );
}

export function ConsentScreen() {
  const { api, me, setMe } = useCabinet();
  const text = me.consent_text;
  const [flags, setFlags] = useState({ personal_data: false, health: false, distribution: false, photo: false });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (!text) return <StateScreen state="closed" />;
  const toggle = (key: keyof typeof flags) => setFlags((f) => ({ ...f, [key]: !f[key] }));
  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      setMe(await api.giveConsent({ text_id: text.id, text_sha256: text.sha256, ...flags }));
    } catch (e) {
      setError(e instanceof CabinetApiError ? e.message : "Нет связи");
    } finally {
      setBusy(false);
    }
  };
  const box = (key: keyof typeof flags, label: string) => (
    <label className="cab-check">
      <input type="checkbox" checked={flags[key]} onChange={() => toggle(key)} /> {label}
    </label>
  );
  return (
    <main className="page" data-testid="consent">
      <h1 className="title">{text.title}</h1>
      <p className="muted">Версия {text.version}</p>
      <div className="cab-consent-text">{text.body}</div>
      {text.policy_url && (
        <p>
          <a href={text.policy_url} target="_blank" rel="noreferrer">
            Политика обработки персональных данных
          </a>
        </p>
      )}
      {box("personal_data", "Согласен на обработку данных ребёнка и мою (обязательно)")}
      {box("health", "Согласен на обработку сведений о здоровье (медицинская справка)")}
      {box("distribution", "Согласен на распространение ФИО и результатов (трансляции, канал клуба)")}
      {box("photo", "Согласен на фото")}
      {error && <p className="cab-error">{error}</p>}
      <button className="cab-button" disabled={!flags.personal_data || busy} onClick={submit}>
        Согласен
      </button>
    </main>
  );
}

const CHIP_ICON: Record<DocumentChip["status"], IconName> = {
  ok: "check",
  expiring: "clock",
  expired: "alert",
  missing: "x",
  no_date: "clock",
};

function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const [y, m, d] = value.slice(0, 10).split("-");
  return `${d}.${m}.${y}`;
}

function formatDateTime(value: string): string {
  const date = new Date(value);
  return date.toLocaleString("ru-RU", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function chipTail(doc: DocumentChip): string {
  if (doc.valid_until) return ` до ${formatDate(doc.valid_until)}`;
  if (doc.status === "missing") return " — нет";
  if (doc.status === "no_date") return " — срок уточняем";
  return "";
}

function Chips({ documents }: { documents: DocumentChip[] }) {
  return (
    <ul className="cab-chips">
      {documents.map((doc) => (
        <li key={doc.type} className={`cab-chip cab-chip-${doc.status}`} title={doc.label}>
          <Icon name={CHIP_ICON[doc.status]} />
          {doc.label}
          {chipTail(doc)}
        </li>
      ))}
    </ul>
  );
}

function useLoad<T>(load: () => Promise<T>, key: string) {
  const [result, setResult] = useState<{ key: string; data?: T; error?: CabinetApiError }>({ key: "" });
  useEffect(() => {
    let alive = true;
    load()
      .then((data) => alive && setResult({ key, data }))
      .catch((e) => alive && setResult({ key, error: e instanceof CabinetApiError ? e : new CabinetApiError(0, "Нет связи") }));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const fresh = result.key === key;
  return { data: fresh ? (result.data ?? null) : null, error: fresh ? (result.error ?? null) : null };
}

export function AthletesScreen() {
  const { api } = useCabinet();
  useBackButton(null);
  const { data, error } = useLoad<AthleteCard[]>(() => api.athletes(), "athletes");
  if (error) return <StateScreen state={error.status === 403 ? "revoked" : "error"} />;
  if (!data) return <p className="page muted">Загружаем…</p>;
  const attention = data.reduce(
    (n, a) => n + a.documents.filter((d) => d.status !== "ok").length,
    0,
  );
  return (
    <main className="page" data-testid="athletes">
      <div className="cab-head">
        <h1 className="title">Мои спортсмены</h1>
        <Link to="/profile" aria-label="Мои данные" className="cab-icon">
          <Icon name="gear" />
        </Link>
      </div>
      {attention > 0 && (
        <p className="cab-warn">
          <Icon name="alert" /> Документов требуют внимания: {attention}
        </p>
      )}
      {data.length === 0 && (
        <p className="muted">Пока ни один спортсмен не привязан. Мы сообщили администратору.</p>
      )}
      {data.map((a) => (
        <Link key={a.id} to={`/athlete/${a.id}`} className="cab-card">
          <div className="cab-card-title">
            {a.name} {a.surname}
            {a.age !== null && <span className="muted">, {a.age} лет</span>}
          </div>
          {a.groups.length > 0 && <div className="muted">Группа {a.groups.join(", ")}</div>}
          <Chips documents={a.documents} />
          {a.next_training && (
            <div className="muted">Тренировка: {formatDateTime(a.next_training.starts_at)}</div>
          )}
        </Link>
      ))}
    </main>
  );
}

function Row({ label, value }: { label: string; value: string | null | undefined }) {
  if (!value) return null;
  return (
    <div className="cab-row">
      <span className="muted">{label}</span>
      <span>{value}</span>
    </div>
  );
}

const ATTENDANCE: Record<Training["attendance"], string> = {
  unknown: "",
  confirmed: "придёт",
  declined: "не придёт",
  pending: "ждём ответа",
};

export function AthleteScreen() {
  const { api } = useCabinet();
  const { id } = useParams();
  const athleteId = Number(id);
  const [tab, setTab] = useState<"profile" | "documents" | "trainings" | "starts">("profile");
  const [inviting, setInviting] = useState(false);
  useBackButton("/");
  const detail = useLoad<AthleteDetail>(() => api.athlete(athleteId), `athlete:${athleteId}`);
  const trainings = useLoad<Training[]>(() => api.trainings(athleteId), `trainings:${athleteId}`);
  if (detail.error) return <StateScreen state={detail.error.status === 404 ? "not_found" : "error"} />;
  const a = detail.data;
  if (!a) return <p className="page muted">Загружаем…</p>;
  return (
    <main className="page" data-testid="athlete">
      <h1 className="title">
        {a.name} {a.surname}
      </h1>
      <nav className="cab-tabs">
        {(
          [
            ["profile", "Профиль"],
            ["documents", "Документы"],
            ["trainings", "Тренировки"],
            ["starts", "Старты"],
          ] as const
        ).map(([key, label]) => (
          <button key={key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </nav>
      {tab === "profile" && (
        <section>
          <PhotoBlock athleteId={athleteId} photoUrl={a.photo_url} />
          <Row label="Дата рождения" value={formatDate(a.date_of_birth)} />
          <Row label="Пол" value={a.gender} />
          <Row label="Группа" value={a.groups.join(", ")} />
          <Row label="Тренер" value={a.coaches.join(", ")} />
          <Row label="Разряд" value={a.rank} />
          <Row label="Первый сезон" value={a.first_season} />
          <Row label="Клуб" value={a.club || "Клуб не указан"} />
          {a.former_clubs.length > 0 && <Row label="Бывшие клубы" value={a.former_clubs.join(", ")} />}
          <Row label="Представители" value={a.representatives.join(", ")} />
          {inviting ? (
            <InviteSection api={api} athleteId={athleteId} />
          ) : (
            <button className="cab-button cab-button-ghost" onClick={() => setInviting(true)}>
              Пригласить представителя
            </button>
          )}
        </section>
      )}
      {tab === "documents" && <DocumentsTab athleteId={athleteId} />}
      {tab === "starts" && <StartsTab athleteId={athleteId} />}
      {tab === "trainings" && (
        <section>
          {!trainings.data && <p className="muted">Загружаем…</p>}
          {trainings.data?.length === 0 && <p className="muted">На ближайшие 2 недели занятий нет.</p>}
          {trainings.data?.map((t) => (
            <div key={t.id} className={`cab-row${t.cancelled ? " cab-cancelled" : ""}`}>
              <span>
                {formatDateTime(t.starts_at)} · {t.location || t.group}
              </span>
              <span className="muted">{t.cancelled ? "отменено" : ATTENDANCE[t.attendance]}</span>
            </div>
          ))}
        </section>
      )}
    </main>
  );
}

const SUBMISSION_STATUS: Record<string, string> = {
  pending: "на проверке",
  accepted: "принят",
  rejected: "не принят",
};

const PHOTO_TYPE: UploadType = { type: "athlete_photo", label: "Фото спортсмена", health: false, dated: false };

/**
 * Загрузка по шагам (BL-53): тип → снимок или файл → «действует до» (можно «не знаю») → на проверку.
 * Тип, заданный кнопкой карточки, первый шаг пропускает.
 */
export function UploadWizard({
  athleteId,
  types,
  preset,
  healthAllowed,
  onDone,
  onCancel,
}: {
  athleteId: number;
  types: UploadType[];
  preset?: UploadType;
  healthAllowed: boolean;
  onDone: (message: string) => void;
  onCancel: () => void;
}) {
  const { api } = useCabinet();
  const [chosen, setChosen] = useState<UploadType | null>(preset ?? null);
  const [file, setFile] = useState<File | null>(null);
  const [date, setDate] = useState("");
  const [unknown, setUnknown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isPhoto = chosen?.type === PHOTO_TYPE.type;
  const blocked = Boolean(chosen?.health && !healthAllowed);
  const step = !chosen ? 1 : !file ? 2 : chosen.dated && !date && !unknown ? 3 : 4;
  const accept = isPhoto ? "image/jpeg,image/png" : "application/pdf,image/*";

  const send = () => {
    if (!chosen || !file) return;
    setBusy(true);
    setError(null);
    api
      .uploadDocument(athleteId, chosen.type, file, chosen.dated && !unknown ? date : null)
      .then(() =>
        onDone(
          isPhoto
            ? "Фото отправлено на проверку. Когда клуб его примет, оно появится в карточке."
            : "Документ отправлен на проверку. Решение придёт сообщением в бот.",
        ),
      )
      .catch((e: unknown) => setError(e instanceof CabinetApiError ? e.message : "Не удалось отправить"))
      .finally(() => setBusy(false));
  };

  return (
    <section className="cab-wizard" data-testid="upload-wizard">
      <h2 className="cab-subtitle">{chosen ? `Загрузить: ${chosen.label}` : "Загрузить документ"}</h2>
      {!preset && (
        <fieldset className="cab-radios">
          <legend className="muted">1. Что загружаете</legend>
          {types.map((t) => (
            <label key={t.type} className={`cab-radio${chosen?.type === t.type ? " active" : ""}`}>
              <input
                type="radio"
                name="doc-type"
                value={t.type}
                checked={chosen?.type === t.type}
                onChange={() => {
                  setChosen(t);
                  setDate("");
                  setUnknown(false);
                }}
              />
              {t.label}
            </label>
          ))}
        </fieldset>
      )}
      {blocked && (
        <p className="cab-warn">Справку можно загрузить, если в профиле дано согласие на сведения о здоровье.</p>
      )}
      {chosen && !blocked && (
        <div className="cab-step">
          <p className="muted">{preset ? "1" : "2"}. {isPhoto ? "Фото (JPG или PNG, до 10 МБ)" : "Снимок или файл (PDF или фото, до 20 МБ)"}</p>
          <div className="cab-actions">
            <label className="cab-pick">
              <Icon name="cam" /> Сфотографировать
              <input
                type="file"
                accept="image/*"
                capture="environment"
                aria-label="Снять камерой"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <label className="cab-pick">
              <Icon name="file" /> Выбрать файл
              <input
                type="file"
                accept={accept}
                aria-label="Файл документа"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
          </div>
          {file && (
            <p className="cab-note">
              <Icon name="clip" /> {file.name}
            </p>
          )}
        </div>
      )}
      {chosen?.dated && file && !blocked && (
        <div className="cab-step">
          <label className="cab-field">
            {preset ? "2" : "3"}. Действует до
            <input
              type="date"
              value={date}
              disabled={unknown}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
          <label className="cab-check">
            <input type="checkbox" checked={unknown} onChange={(e) => setUnknown(e.target.checked)} />
            Не знаю — клуб уточнит
          </label>
        </div>
      )}
      {error && <p className="cab-error">{error}</p>}
      <button className="cab-button" disabled={step < 4 || blocked || busy} onClick={send}>
        {busy ? "Отправляем…" : "Отправить на проверку"}
      </button>
      <button className="cab-button cab-button-ghost" onClick={onCancel}>
        Отмена
      </button>
    </section>
  );
}

function DocCard({
  card,
  onOpen,
  onUpload,
}: {
  card: DocumentCard;
  onOpen: (linkId: number) => void;
  onUpload: () => void;
}) {
  return (
    <article className={`cab-card cab-doc cab-doc-${card.status}`} data-testid={`card-${card.type}`}>
      <div className="cab-doc-head">
        <span className="cab-card-title">{card.label}</span>
        {card.paper_original && <span className="cab-badge">есть у клуба</span>}
      </div>
      <p className={`cab-doc-status cab-chip-${card.status}`}>
        <Icon name={CHIP_ICON[card.status]} /> {card.text}
      </p>
      {card.pending && (
        <p className="muted">
          <Icon name="inbox" /> Ваша загрузка на проверке
        </p>
      )}
      <div className="cab-actions">
        {card.can_open && card.link_id !== null && (
          <button className="cab-small" onClick={() => onOpen(card.link_id as number)}>
            <Icon name="eye" /> Открыть
          </button>
        )}
        <button className="cab-small" onClick={onUpload}>
          <Icon name={card.has_file ? "swap" : "up"} /> {card.has_file ? "Заменить" : "Загрузить"}
        </button>
      </div>
      {card.history.length > 0 && (
        <details className="cab-history">
          <summary>Прежние версии ({card.history.length})</summary>
          {card.history.map((h) => (
            <div key={h.id} className="cab-row">
              <span>
                {formatDate(h.created_at)}
                {h.valid_until ? ` · до ${formatDate(h.valid_until)}` : ""}
              </span>
              {h.can_open && (
                <button className="cab-link" aria-label={`Открыть версию от ${formatDate(h.created_at)}`} onClick={() => onOpen(h.id)}>
                  Открыть
                </button>
              )}
            </div>
          ))}
        </details>
      )}
    </article>
  );
}

export function DocumentsTab({ athleteId }: { athleteId: number }) {
  const { api } = useCabinet();
  const [version, setVersion] = useState(0);
  const docs = useLoad<AthleteDocuments>(() => api.documents(athleteId), `documents:${athleteId}:${version}`);
  const [upload, setUpload] = useState<{ preset?: UploadType } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [viewing, setViewing] = useState<{ items: ViewerItem[]; start: number } | null>(null);
  if (docs.error) return <p className="cab-warn">{docs.error.message}</p>;
  const d = docs.data;
  if (!d) return <p className="muted">Загружаем…</p>;

  /** BL-63: файл — в окне поверх Кабинета (PDF через pdf.js); листаются действующая и прежние версии. */
  const openDocument = (linkId: number) => {
    const card = d.cards.find((c) => c.link_id === linkId || c.history.some((h) => h.id === linkId));
    const versions: { id: number; label: string }[] = [];
    if (card?.can_open && card.link_id !== null) versions.push({ id: card.link_id as number, label: card.label });
    for (const h of card?.history ?? [])
      if (h.can_open) versions.push({ id: h.id, label: `${card?.label ?? "Документ"} · от ${formatDate(h.created_at)}` });
    if (!versions.length) versions.push({ id: linkId, label: "Документ" });
    setViewing({
      items: versions.map((v) => ({ key: v.id, label: v.label, load: () => api.documentLink(athleteId, v.id) })),
      start: Math.max(versions.findIndex((v) => v.id === linkId), 0),
    });
  };
  const openSubmission = (submissionId: number) =>
    setViewing({ items: [{ key: submissionId, label: "Ваша загрузка", load: () => api.fileLink(submissionId) }], start: 0 });
  const start = (type?: string) => {
    setMessage(null);
    setUpload({ preset: d.upload_types.find((t) => t.type === type) });
  };

  if (upload)
    return (
      <UploadWizard
        athleteId={athleteId}
        types={d.upload_types}
        preset={upload.preset}
        healthAllowed={d.health_allowed}
        onCancel={() => setUpload(null)}
        onDone={(text) => {
          setUpload(null);
          setMessage(text);
          setVersion((v) => v + 1);
        }}
      />
    );

  return (
    <section data-testid="documents">
      {viewing && (
        <FileViewer items={viewing.items} start={viewing.start} pdf="pdfjs" onClose={() => setViewing(null)} onError={setMessage} />
      )}
      {message && <p className="cab-note" role="status">{message}</p>}
      {d.cards.map((card) => (
        <DocCard key={card.type} card={card} onOpen={openDocument} onUpload={() => start(card.type)} />
      ))}
      <button className="cab-button" onClick={() => start()}>
        <Icon name="up" /> Загрузить документ
      </button>
      {d.submissions.length > 0 && <h2 className="cab-subtitle">Ваши загрузки</h2>}
      {d.submissions.map((s) => (
        <div key={s.id} className="cab-row" data-testid={`submission-${s.id}`}>
          <span>
            {s.label} · {SUBMISSION_STATUS[s.status]}
            {s.status === "accepted" && s.valid_until ? ` до ${formatDate(s.valid_until)}` : ""}
            {s.status === "rejected" && s.reject_reason ? `: ${s.reject_reason}` : ""}
          </span>
          {s.can_view && (
            <button className="cab-link" onClick={() => openSubmission(s.id)}>
              Открыть
            </button>
          )}
        </div>
      ))}
    </section>
  );
}

function period(s: Start): string {
  if (!s.start) return "";
  if (!s.end || s.end === s.start) return formatDate(s.start);
  return `${formatDate(s.start)} – ${formatDate(s.end)}`;
}

/** «Старты» (BL-39, BL-44): заявки, документы соревнований, результаты трансляций школы. */
export function StartsTab({ athleteId }: { athleteId: number }) {
  const { api } = useCabinet();
  const data = useLoad<Start[]>(() => api.starts(athleteId), `starts:${athleteId}`);
  const [message, setMessage] = useState<string | null>(null);
  const [viewing, setViewing] = useState<ViewerItem | null>(null);
  if (data.error) return <p className="cab-warn">{data.error.message}</p>;
  if (!data.data) return <p className="muted">Загружаем…</p>;
  if (data.data.length === 0) return <p className="muted">Заявок на старты пока нет.</p>;
  const open = (docId: number) =>
    setViewing({ key: docId, label: "Документ соревнования", load: () => api.startDocumentLink(athleteId, docId) });
  return (
    <section data-testid="starts">
      {viewing && <FileViewer items={[viewing]} pdf="pdfjs" onClose={() => setViewing(null)} onError={setMessage} />}
      {message && <p className="cab-note" role="status">{message}</p>}
      {data.data.map((s, i) => (
        <article key={s.competition_id ?? `r${i}`} className="cab-card" data-testid={`start-${s.competition_id ?? i}`}>
          <div className="cab-doc-head">
            <span className="cab-card-title">{s.name}</span>
            {s.upcoming && s.entered && <span className="cab-badge">заявлен</span>}
          </div>
          <div className="muted">
            <Icon name="cal" /> {[period(s), s.location].filter(Boolean).join(" · ")}
          </div>
          {s.result_note && <p className="cab-note">Результат: {s.result_note}</p>}
          {s.documents.length > 0 && (
            <div className="cab-actions">
              {s.documents.map((d) => (
                <button key={d.id} className="cab-small" onClick={() => open(d.id)}>
                  <Icon name="file" /> {d.label}
                </button>
              ))}
            </div>
          )}
          {s.results.map((r) => (
            <div key={`${r.event_id}-${r.group}`} className="cab-row">
              <span>
                {r.group}
                {r.place ? ` · ${r.place} место из ${r.of}` : ""}
                {r.total ? ` · ${r.total}` : ""}
              </span>
              <a className="cab-link" href={r.live_url}>
                Протокол
              </a>
            </div>
          ))}
        </article>
      ))}
    </section>
  );
}

/** Фото в профиле спортсмена (BL-54): показ по подписанной ссылке, загрузка — на проверку клубу. */
function PhotoBlock({ athleteId, photoUrl }: { athleteId: number; photoUrl: string }) {
  const { me } = useCabinet();
  const [upload, setUpload] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  if (upload)
    return (
      <UploadWizard
        athleteId={athleteId}
        types={[PHOTO_TYPE]}
        preset={PHOTO_TYPE}
        healthAllowed={false}
        onCancel={() => setUpload(false)}
        onDone={(text) => {
          setUpload(false);
          setMessage(text);
        }}
      />
    );
  return (
    <div className="cab-photo" data-testid="photo">
      {photoUrl ? (
        <img src={photoUrl} alt="Фото спортсмена" />
      ) : (
        <div className="cab-photo-empty">
          <Icon name="user" />
        </div>
      )}
      <div>
        {me.consent?.photo === false && <p className="muted">Фото хранится в карточке клуба и не публикуется.</p>}
        <button className="cab-small" onClick={() => setUpload(true)}>
          <Icon name="cam" /> {photoUrl ? "Заменить фото" : "Загрузить фото"}
        </button>
        {message && <p className="cab-note" role="status">{message}</p>}
      </div>
    </div>
  );
}

export function ProfileScreen() {
  const { api, me, setMe } = useCabinet();
  useBackButton("/");
  const [busy, setBusy] = useState(false);
  const revoke = async () => {
    if (!window.confirm("Отозвать согласие? Данные спортсменов сразу закроются.")) return;
    setBusy(true);
    try {
      setMe(await api.revokeConsent());
    } finally {
      setBusy(false);
    }
  };
  return (
    <main className="page" data-testid="profile">
      <h1 className="title">Мои данные</h1>
      <MyDataSection api={api} />
      <h2 className="cab-subtitle">Согласия</h2>
      {me.consent ? (
        <section>
          <Row label="Версия текста" value={me.consent.version} />
          <Row label="Дано" value={formatDate(me.consent.given_at)} />
          <Row label="Сведения о здоровье" value={me.consent.health ? "да" : "нет"} />
          <Row label="Распространение" value={me.consent.distribution ? "да" : "нет"} />
          <Row label="Фото" value={me.consent.photo ? "да" : "нет"} />
          <button className="cab-button cab-button-danger" disabled={busy} onClick={revoke}>
            Отозвать согласие
          </button>
        </section>
      ) : (
        <p className="muted">Согласие не дано.</p>
      )}
    </main>
  );
}

export function CabinetRoutes() {
  const { me } = useCabinet();
  if (me.state === "consent_required") return <ConsentScreen />;
  if (me.state !== "ready") return <StateScreen state={me.state} />;
  return (
    <Routes>
      <Route path="/" element={<AthletesScreen />} />
      <Route path="/athlete/:id" element={<AthleteScreen />} />
      <Route path="/profile" element={<ProfileScreen />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

/** К1: проверка initData → сессия → состояние. Вне Telegram Кабинет не открывается. */
export function CabinetApp({ api: given }: { api?: CabinetApi }) {
  const tg = getTelegram();
  const api = useMemo(() => given ?? new CabinetApi(() => getTelegram()?.initData ?? ""), [given]);
  const [me, setMe] = useState<Me | null>(null);
  const [state, setState] = useState<string>("loading");
  useEffect(() => {
    if (!tg && !given) return;
    let alive = true;
    api
      .login()
      .then(async (session) => {
        if (!session.token) {
          if (alive) setState(session.state);
          return;
        }
        const loaded = await api.me();
        if (alive) setMe(loaded);
      })
      .catch((e) => {
        if (alive) setState(e instanceof CabinetApiError && e.status === 403 ? "denied" : "error");
      });
    return () => {
      alive = false;
    };
  }, [api, tg, given]);
  if (!tg && !given) {
    return (
      <main className="page cab-center" data-testid="no-telegram">
        <h1 className="title">Кабинет открывается в Telegram</h1>
        <p className="muted">Откройте его из бота клуба.</p>
      </main>
    );
  }
  if (!me) {
    if (state === "loading")
      return (
        <main className="page cab-center">
          <h1 className="title">Кабинет</h1>
          <p className="muted">Проверяем доступ…</p>
        </main>
      );
    return <StateScreen state={state} />;
  }
  return (
    <CabinetContext.Provider value={{ api, me, setMe }}>
      <CabinetRoutes />
    </CabinetContext.Provider>
  );
}
