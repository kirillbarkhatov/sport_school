/**
 * «Пригласить представителя» (BL-68): ФИО и кем приходится → ссылка, которую представитель пересылает сам
 * («Поделиться» в Telegram). Получатель нажимает «Старт» и «Да, это я» — администратор клуба подтверждает доступ.
 * Видно, у кого из семьи уже есть доступ (только роли), и свои приглашения с отменой.
 */
import { useEffect, useState } from "react";
import { getTelegram } from "../telegram";
import { CabinetApiError, type CabinetApi, type InviteResult, type Invites } from "./api";

const STATE: Record<string, string> = {
  open: "ждём, когда откроет ссылку",
  accepted: "подтверждает администратор",
  active: "доступ открыт",
  expired: "срок ссылки истёк",
  revoked: "отменено",
};

function errorText(e: unknown) {
  return e instanceof CabinetApiError ? e.message : "Нет связи";
}

function until(value: string) {
  return new Date(value).toLocaleDateString("ru-RU");
}

export function InviteSection({ api, athleteId }: { api: CabinetApi; athleteId: number }) {
  const [data, setData] = useState<Invites | null>(null);
  const [form, setForm] = useState({ surname: "", name: "", middlename: "", relation: "" });
  const [result, setResult] = useState<InviteResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .invites(athleteId)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [api, athleteId]);

  if (!data) return error ? <p className="cab-error">{error}</p> : <p className="muted">Загружаем…</p>;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      setResult(await api.invite(athleteId, form));
      setData(await api.invites(athleteId));
      setForm({ surname: "", name: "", middlename: "", relation: "" });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const share = (link: InviteResult) => {
    const tg = getTelegram();
    if (tg?.openTelegramLink) tg.openTelegramLink(link.share_url);
    else window.open(link.share_url, "_blank", "noopener");
  };

  return (
    <section data-testid="invite">
      <h2 className="cab-subtitle">Доступ к спортсмену</h2>
      <p className="muted">
        {data.with_access.length ? `Доступ есть: ${data.with_access.join(", ")}` : "Доступ пока есть только у вас"}
      </p>
      {data.invitations.map((i) => (
        <div key={i.id} className="cab-row">
          <span>
            {i.name}
            {i.relation && <span className="muted">, {i.relation}</span>}
          </span>
          <span className="muted">
            {STATE[i.state]}
            {i.state === "open" && ` · до ${until(i.expires_at)} `}
            {i.state === "open" && (
              <button
                className="cab-link"
                aria-label={`Отменить приглашение: ${i.name}`}
                onClick={async () => {
                  try {
                    setData(await api.cancelInvite(athleteId, i.id));
                    setResult(null);
                  } catch (err) {
                    setError(errorText(err));
                  }
                }}
              >
                отменить
              </button>
            )}
          </span>
        </div>
      ))}

      {result ? (
        <div className="cab-step" role="status">
          <p>
            Ссылка готова — действует до {until(result.expires_at)}. Перешлите её человеку: он откроет бота, нажмёт «Старт»
            и подтвердит. Доступ откроется после проверки администратором.
          </p>
          {result.share_url && (
            <button className="cab-button" onClick={() => share(result)}>
              Поделиться в Telegram
            </button>
          )}
          <label className="cab-field">
            Ссылка
            <input readOnly value={result.link} onFocus={(e) => e.currentTarget.select()} />
          </label>
          <button className="cab-button cab-button-ghost" onClick={() => setResult(null)}>
            Готово
          </button>
        </div>
      ) : (
        <form className="cab-step" aria-label="Пригласить представителя" onSubmit={submit}>
          <h2 className="cab-subtitle">Пригласить представителя</h2>
          <label className="cab-field">
            Фамилия
            <input required value={form.surname} onChange={(e) => setForm({ ...form, surname: e.target.value })} />
          </label>
          <label className="cab-field">
            Имя
            <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <label className="cab-field">
            Отчество
            <input value={form.middlename} onChange={(e) => setForm({ ...form, middlename: e.target.value })} />
          </label>
          <label className="cab-field">
            Кем приходится спортсмену
            <select required value={form.relation} onChange={(e) => setForm({ ...form, relation: e.target.value })}>
              <option value="">Выберите</option>
              {data.relations.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          <p className="muted cab-note">Telegram ID не нужен. Осталось приглашений на сегодня: {data.limit_left}.</p>
          <button className="cab-button" type="submit" disabled={busy || data.limit_left === 0}>
            Получить ссылку
          </button>
        </form>
      )}
      {error && <p className="cab-error" role="alert">{error}</p>}
    </section>
  );
}
