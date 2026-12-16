/**
 * Mini App «Кабинет» (BL-37): К1 вход и состояния, К7 согласие, К2 мои спортсмены, К3 спортсмен, К6 профиль.
 * Только чтение. Данные — из API Кабинета, на устройстве ничего не сохраняется.
 */
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { Link, Navigate, Route, Routes, useNavigate, useParams } from "react-router";
import { getTelegram } from "../telegram";
import {
  CabinetApi,
  CabinetApiError,
  type AthleteCard,
  type AthleteDetail,
  type DocumentChip,
  type Me,
  type Training,
} from "./api";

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

const CHIP: Record<DocumentChip["status"], string> = {
  ok: "✓",
  expiring: "⚠",
  expired: "✕",
  missing: "✕",
  no_date: "?",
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

function Chips({ documents }: { documents: DocumentChip[] }) {
  return (
    <ul className="cab-chips">
      {documents.map((doc) => (
        <li key={doc.type} className={`cab-chip cab-chip-${doc.status}`} title={doc.label}>
          {CHIP[doc.status]} {doc.label}
          {doc.valid_until ? ` до ${formatDate(doc.valid_until)}` : doc.status === "missing" ? " — нет" : ""}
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
        <Link to="/profile" aria-label="Мой профиль" className="cab-icon">
          ⚙
        </Link>
      </div>
      {attention > 0 && <p className="cab-warn">⚠ Документов требуют внимания: {attention}</p>}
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
  const [tab, setTab] = useState<"profile" | "documents" | "trainings">("profile");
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
          ] as const
        ).map(([key, label]) => (
          <button key={key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </nav>
      {tab === "profile" && (
        <section>
          <Row label="Дата рождения" value={formatDate(a.date_of_birth)} />
          <Row label="Пол" value={a.gender} />
          <Row label="Группа" value={a.groups.join(", ")} />
          <Row label="Тренер" value={a.coaches.join(", ")} />
          <Row label="Разряд" value={a.rank} />
          <Row label="Уровень" value={a.level} />
          <Row label="Клуб" value={a.club} />
          <Row label="Представители" value={a.representatives.join(", ")} />
        </section>
      )}
      {tab === "documents" && (
        <section>
          <Chips documents={a.documents} />
          <p className="muted">Загрузка документов появится позже.</p>
        </section>
      )}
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

export function ProfileScreen() {
  const { api, me, setMe } = useCabinet();
  useBackButton("/");
  const [busy, setBusy] = useState(false);
  const p = me.profile;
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
      <h1 className="title">Мой профиль</h1>
      {p && (
        <section>
          <Row label="ФИО" value={`${p.surname} ${p.name}`.trim()} />
          <Row label="Телефон" value={p.phone} />
          <Row label="E-mail" value={p.email} />
        </section>
      )}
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
