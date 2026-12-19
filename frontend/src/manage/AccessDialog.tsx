/**
 * «Дать доступ» представителю из карточки спортсмена (BL-66).
 * Шаг 1: ссылка t.me/…, @ник или Telegram ID → разбор на сервере. Автоматически годится только ID; ник даёт
 * кандидатов, менеджер подтверждает, кто это. Шаг 2: кому — представителю семьи или новому (ФИО, отношение).
 * Результат: доступ выдан сразу (пользователь писал боту) или приглашение — ссылка и QR.
 */
import { useState } from "react";
import type { AthleteCard, GiveAccessResult, TelegramResolve } from "./api";
import { useManage } from "./context";
import { errorText, useOptions } from "./hooks";
import { Modal } from "./Modal";

export function AccessDialog({
  card,
  personId,
  onClose,
  onDone,
}: {
  card: AthleteCard;
  personId?: number;
  onClose: () => void;
  onDone: (result: GiveAccessResult) => void;
}) {
  const { api } = useManage();
  const options = useOptions();
  const [query, setQuery] = useState("");
  const [resolved, setResolved] = useState<TelegramResolve | null>(null);
  const [tgId, setTgId] = useState<number | null>(null);
  const [target, setTarget] = useState<string>(personId ? String(personId) : card.representatives[0] ? String(card.representatives[0].person_id) : "new");
  const [person, setPerson] = useState({ surname: card.surname, name: "", middlename: "", relation: "mother" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [invite, setInvite] = useState<GiveAccessResult | null>(null);

  const find = async () => {
    setError("");
    setResolved(null);
    setTgId(null);
    try {
      const result = await api.resolveTelegram(card.id, query);
      setResolved(result);
      if (result.kind === "id") setTgId(result.tg_id ?? null);
      else if (result.kind === "invalid") setError("Нужна ссылка t.me/…, @ник или числовой Telegram ID.");
      else if (result.candidates.length === 0)
        setError("По нику никого не нашли: человек ещё не писал боту и не состоит в чатах клуба. Попросите его ID или отправьте приглашение из «Доступа».");
    } catch (e) {
      setError(errorText(e));
    }
  };

  const submit = async () => {
    if (!tgId) return;
    setBusy(true);
    setError("");
    try {
      const payload = target === "new" ? { tg_id: tgId, ...person } : { tg_id: tgId, person_id: Number(target) };
      const result = await api.giveAccess(card.id, payload);
      if (result.status === "invited") setInvite(result);
      else onDone(result);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  if (invite) {
    return (
      <Modal
        title="Приглашение"
        onClose={() => onDone(invite)}
        footer={
          <button type="button" className="btn pri" onClick={() => onDone(invite)}>
            Готово
          </button>
        }
      >
        <p style={{ marginTop: 0 }}>
          Этот человек ещё не писал боту, а бот не может написать первым. Telegram ID сохранён: когда он нажмёт «Старт»
          по ссылке или сам откроет бота, доступ откроется автоматически.
        </p>
        <label className="field">
          Ссылка
          <input className="inp" readOnly value={invite.link} onFocus={(e) => e.currentTarget.select()} />
        </label>
        {invite.qr && <img src={invite.qr} alt="QR-код приглашения" width={180} height={180} />}
      </Modal>
    );
  }

  const known = resolved?.candidates ?? [];
  return (
    <Modal
      title="Дать доступ"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" disabled={!tgId || busy} onClick={submit}>
            {busy ? "Выдаём…" : "Дать доступ"}
          </button>
        </>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          find();
        }}
        style={{ display: "flex", gap: 8, alignItems: "end" }}
      >
        <label className="field" style={{ flex: 1 }}>
          Telegram: ссылка, @ник или ID
          <input className="inp" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="t.me/… или 123456789" />
        </label>
        <button type="submit" className="btn" disabled={!query.trim()}>
          Найти
        </button>
      </form>
      {resolved?.kind === "id" && (
        <p className="muted">
          ID {resolved.tg_id}: {known[0] ? `писал боту — ${known[0].name || "без имени"}, доступ откроется сразу` : "боту ещё не писал — будет приглашение"}
        </p>
      )}
      {resolved?.kind === "username" && known.length > 0 && (
        <div className="field" role="radiogroup" aria-label="Кого нашли по нику">
          Кого нашли по нику — подтвердите:
          {known.map((c) => (
            <label key={c.tg_id} className="chk">
              <input type="radio" name="candidate" checked={tgId === c.tg_id} onChange={() => setTgId(c.tg_id)} />
              {c.name || "без имени"} {c.username && `@${c.username}`} · ID {c.tg_id} · {c.source === "user" ? "писал боту" : "участник чата"}
            </label>
          ))}
        </div>
      )}
      {tgId && (
        <>
          <label className="field">
            Кому
            <select className="inp" value={target} onChange={(e) => setTarget(e.target.value)}>
              {card.representatives.map((r) => (
                <option key={r.person_id} value={r.person_id}>
                  {r.name} · {r.relation}
                </option>
              ))}
              <option value="new">Новый представитель…</option>
            </select>
          </label>
          {target === "new" && (
            <div className="grid2">
              <label className="field">
                Фамилия
                <input className="inp" value={person.surname} onChange={(e) => setPerson({ ...person, surname: e.target.value })} />
              </label>
              <label className="field">
                Имя
                <input className="inp" value={person.name} onChange={(e) => setPerson({ ...person, name: e.target.value })} />
              </label>
              <label className="field">
                Отчество
                <input className="inp" value={person.middlename} onChange={(e) => setPerson({ ...person, middlename: e.target.value })} />
              </label>
              <label className="field">
                Кем приходится
                <select className="inp" value={person.relation} onChange={(e) => setPerson({ ...person, relation: e.target.value })}>
                  {(options?.relations ?? [{ value: "mother", label: "Мама" }]).map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
        </>
      )}
      {error && (
        <div className="err" role="alert">
          {error}
        </div>
      )}
    </Modal>
  );
}
