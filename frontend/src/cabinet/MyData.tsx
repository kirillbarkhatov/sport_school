/**
 * «Мои данные» в Кабинете (BL-67). Телефон и e-mail представитель меняет сам — сразу. ФИО (своё и ребёнка) и
 * дату рождения ребёнка — предложением на проверку менеджеру; решение придёт в бот.
 */
import { useEffect, useState } from "react";
import { CabinetApiError, type CabinetApi, type DataChange, type MyData } from "./api";

const STATUS: Record<string, string> = { pending: "на проверке", accepted: "принято", rejected: "не принято" };

type Person = { surname: string; name: string; middlename: string; date_of_birth?: string };

function errorText(e: unknown) {
  return e instanceof CabinetApiError ? e.message : "Нет связи";
}

function fullName(p: Person) {
  return [p.surname, p.name, p.middlename].filter(Boolean).join(" ");
}

function formatDate(value: string) {
  return value ? new Date(`${value}T00:00:00`).toLocaleDateString("ru-RU") : "";
}

/** Форма исправления: ФИО (и дата рождения у ребёнка) + комментарий → на проверку. */
function FixForm({
  person,
  athleteId,
  onSend,
  onCancel,
}: {
  person: Person;
  athleteId: number | null;
  onSend: (body: Record<string, unknown>) => Promise<void>;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<Person & { comment: string }>({ ...person, comment: "" });
  const [busy, setBusy] = useState(false);
  const child = athleteId !== null;
  const field = (key: keyof Person, label: string) => (
    <label className="cab-field">
      {label}
      <input value={form[key] ?? ""} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </label>
  );
  return (
    <form
      className="cab-step"
      aria-label={child ? "Сообщить об ошибке" : "Исправить ФИО"}
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await onSend({ ...form, athlete_id: athleteId });
        } finally {
          setBusy(false);
        }
      }}
    >
      {field("surname", "Фамилия")}
      {field("name", "Имя")}
      {field("middlename", "Отчество")}
      {child && (
        <label className="cab-field">
          Дата рождения
          <input type="date" value={form.date_of_birth ?? ""} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} />
        </label>
      )}
      <label className="cab-field">
        Комментарий для клуба
        <input maxLength={500} value={form.comment} onChange={(e) => setForm({ ...form, comment: e.target.value })} />
      </label>
      <p className="muted cab-note">Изменение проверит администратор клуба, ответ придёт в бот.</p>
      <button className="cab-button" type="submit" disabled={busy}>
        Отправить на проверку
      </button>
      <button className="cab-button cab-button-ghost" type="button" onClick={onCancel}>
        Отмена
      </button>
    </form>
  );
}

function Requests({ items, athleteId }: { items: DataChange[]; athleteId: number | null }) {
  const own = items.filter((r) => r.athlete_id === athleteId).slice(0, 3);
  if (!own.length) return null;
  return (
    <>
      {own.map((r) => (
        <p key={r.id} className="muted cab-note">
          {r.changes.map((c) => c.label).join(", ") || "Сообщение об ошибке"}: {STATUS[r.status]}
          {r.reject_reason ? ` — ${r.reject_reason}` : ""}
        </p>
      ))}
    </>
  );
}

export function MyDataSection({ api }: { api: CabinetApi }) {
  const [data, setData] = useState<MyData | null>(null);
  const [contacts, setContacts] = useState({ phone: "", email: "" });
  const [editing, setEditing] = useState<"contacts" | "self" | number | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .myData()
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [api]);

  if (!data) return error ? <p className="cab-error">{error}</p> : <p className="muted">Загружаем…</p>;

  const done = (next: MyData, text: string) => {
    setData(next);
    setEditing(null);
    setError("");
    setMessage(text);
  };
  const send = async (body: Record<string, unknown>) => {
    try {
      done(await api.proposeChange(body), "Отправлено на проверку");
    } catch (e) {
      setError(errorText(e));
    }
  };
  const me = data.self;

  return (
    <section data-testid="my-data">
      {message && <p className="cab-note" role="status">{message}</p>}
      {error && <p className="cab-error" role="alert">{error}</p>}
      <div className="cab-row">
        <span className="muted">ФИО</span>
        <span>{fullName(me)}</span>
      </div>
      {editing === "self" ? (
        <FixForm person={me} athleteId={null} onSend={send} onCancel={() => setEditing(null)} />
      ) : (
        <button className="cab-link" onClick={() => setEditing("self")}>
          Исправить ФИО
        </button>
      )}
      <Requests items={data.requests} athleteId={null} />

      {editing === "contacts" ? (
        <form
          className="cab-step"
          aria-label="Контакты"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              done(await api.updateContacts(contacts), "Контакты сохранены");
            } catch (err) {
              setError(errorText(err));
            }
          }}
        >
          <label className="cab-field">
            Телефон
            <input type="tel" value={contacts.phone} onChange={(e) => setContacts({ ...contacts, phone: e.target.value })} />
          </label>
          <label className="cab-field">
            E-mail
            <input type="email" value={contacts.email} onChange={(e) => setContacts({ ...contacts, email: e.target.value })} />
          </label>
          <button className="cab-button" type="submit">
            Сохранить
          </button>
          <button className="cab-button cab-button-ghost" type="button" onClick={() => setEditing(null)}>
            Отмена
          </button>
        </form>
      ) : (
        <>
          <div className="cab-row">
            <span className="muted">Телефон</span>
            <span>{me.phone || "—"}</span>
          </div>
          <div className="cab-row">
            <span className="muted">E-mail</span>
            <span>{me.email || "—"}</span>
          </div>
          <button
            className="cab-link"
            onClick={() => {
              setContacts({ phone: me.phone, email: me.email });
              setEditing("contacts");
            }}
          >
            Изменить контакты
          </button>
        </>
      )}

      {data.children.length > 0 && <h2 className="cab-subtitle">Дети</h2>}
      {data.children.map((c) => (
        <div key={c.athlete_id} className="cab-card" data-testid={`child-${c.athlete_id}`}>
          <div className="cab-card-title">{fullName(c)}</div>
          {c.date_of_birth && <div className="muted">{formatDate(c.date_of_birth)}</div>}
          {editing === c.athlete_id ? (
            <FixForm person={c} athleteId={c.athlete_id} onSend={send} onCancel={() => setEditing(null)} />
          ) : (
            <button className="cab-link" onClick={() => setEditing(c.athlete_id)}>
              Сообщить об ошибке
            </button>
          )}
          <Requests items={data.requests} athleteId={c.athlete_id} />
        </div>
      ))}
    </section>
  );
}
