/**
 * «Проверка загрузок» (BL-38) и «Доступ» (BL-35, приглашения BL-36) в кабинете менеджера (BL-58, C4).
 * Действия — прежние сервисы через API, каждое пишется в журнал на сервере.
 */
import { useCallback, useEffect, useState } from "react";
import type { Access, AccessFamily, Invitation, Review, ReviewPending } from "./api";
import { formatDate, STATUS_CLASS, useManage } from "./context";
import { errorText } from "./hooks";
import { useViewer } from "./viewer";
import { cached, remember } from "./cache";
import { Icon } from "../shared/icons";
import { DateField, Modal } from "./Modal";
import { Select } from "./Select";

// --- Проверка загрузок -------------------------------------------------------------------------------------

export function ReviewPage() {
  const { api, toast } = useManage();
  const [data, setData] = useState<Review | null>(() => cached<Review>(api, "review"));
  const [error, setError] = useState("");
  const [deciding, setDeciding] = useState<{ item: ReviewPending; mode: "accept" | "reject" } | null>(null);
  const [viewer, openViewer] = useViewer(toast);
  const load = useCallback(() => {
    api
      .review()
      .then((d) => setData(remember(api, "review", d)))
      .catch((e) => setError(errorText(e)));
  }, [api]);
  useEffect(load, [load]);
  if (!data) return error ? <div className="err" role="alert">{error}</div> : <div className="loading">Загрузка…</div>;
  return (
    <>
      {viewer}
      <h1>Проверка загрузок</h1>
      <p className="muted">Документы, которые представители загрузили в Кабинете. Решение придёт им в бот — без содержимого документа.</p>
      {data.pending.length === 0 && <div className="empty">Новых загрузок нет</div>}
      <div className="cards">
        {data.pending.map((item) => (
          <div className="card" key={item.id}>
            <div className="t">
              <b>{item.athlete}</b>
              <small className="muted" style={{ display: "block" }}>
                {item.label} · {formatDate(item.created_at)} · {item.submitted_by || "представитель"}
              </small>
              <small style={{ display: "block" }}>Сейчас: {item.current}</small>
            </div>
            <div className="row-acts">
              <button type="button" className="btn sm" aria-label={`Открыть: ${item.athlete}, ${item.label}`} onClick={() => openViewer([{ key: item.id, label: `${item.athlete}, ${item.label}`, load: () => api.reviewLink(item.id) }])}>
                <Icon name="eye" />
                Открыть
              </button>
              <button type="button" className="btn sm pri" onClick={() => setDeciding({ item, mode: "accept" })}>
                <Icon name="check" />
                Принять
              </button>
              <button type="button" className="btn sm dang" onClick={() => setDeciding({ item, mode: "reject" })}>
                Отклонить
              </button>
            </div>
          </div>
        ))}
      </div>
      {data.decided.length > 0 && (
        <>
          <h2 style={{ fontSize: 16, marginTop: 24 }}>Последние решения</h2>
          <div className="tl">
            {data.decided.map((d) => (
              <div key={d.id} className="past">
                <div className="t">
                  {d.athlete} · {d.label}{" "}
                  <span className={`pill ${d.status === "accepted" ? STATUS_CLASS.ok : STATUS_CLASS.expired}`}>
                    {d.status === "accepted" ? "принят" : "отклонён"}
                  </span>
                  <small>
                    {d.reviewed_at ? new Date(d.reviewed_at).toLocaleString("ru-RU") : ""} {d.reviewer && `· ${d.reviewer}`}
                    {d.reason && ` · ${d.reason}`}
                  </small>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      {deciding && (
        <DecisionDialog
          review={data}
          item={deciding.item}
          mode={deciding.mode}
          onClose={() => setDeciding(null)}
          onDone={(text) => {
            setDeciding(null);
            toast(text);
            load();
          }}
        />
      )}
    </>
  );
}

function DecisionDialog({
  review,
  item,
  mode,
  onClose,
  onDone,
}: {
  review: Review;
  item: ReviewPending;
  mode: "accept" | "reject";
  onClose: () => void;
  onDone: (text: string) => void;
}) {
  const { api } = useManage();
  const [docType, setDocType] = useState(item.doc_type);
  // срок, который предложил родитель при загрузке (BL-53), — подставляем, менеджер проверяет по документу
  const [validUntil, setValidUntil] = useState<string | null>(item.proposed_valid_until ?? null);
  const [reason, setReason] = useState("");
  const [other, setOther] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dated = docType === "medical_certificate" || docType === "insurance";

  const submit = async () => {
    setError("");
    setBusy(true);
    try {
      const result =
        mode === "accept"
          ? await api.reviewAccept(item.id, { doc_type: docType, valid_until: dated ? validUntil : null })
          : await api.reviewReject(item.id, reason === "other" ? other : reason);
      onDone(result.detail);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={mode === "accept" ? (item.photo ? "Принять фото" : "Принять документ") : item.photo ? "Отклонить фото" : "Отклонить документ"}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" disabled={busy || (mode === "reject" && !(reason === "other" ? other.trim() : reason))} onClick={submit}>
            {mode === "accept" ? "Принять" : "Отклонить"}
          </button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        {item.athlete} · {item.label}
      </p>
      {mode === "accept" && item.photo ? (
        <p className="muted" style={{ margin: 0 }}>
          Фото станет фото в карточке спортсмена; метаданные снимка (EXIF, геометка) удаляются.
        </p>
      ) : mode === "accept" ? (
        <>
          <div className="field">
            Тип документа
            <Select label="Тип документа" value={docType} onChange={setDocType} options={review.types} searchable={false} />
          </div>
          {dated && <DateField label="Действует до" value={validUntil} onChange={setValidUntil} hint={item.proposed_valid_until ? "Срок указал родитель — сверьте с документом" : "Для справки и страховки срок обязателен"} />}
        </>
      ) : (
        <>
          <div className="radio" role="radiogroup" aria-label="Причина">
            {[...review.reasons, { value: "other", label: "Другое" }].map((r) => (
              <label key={r.value}>
                <input type="radio" name="reason" value={r.value} checked={reason === r.value} onChange={() => setReason(r.value)} />
                {r.label}
              </label>
            ))}
          </div>
          {reason === "other" && (
            <label className="field">
              Причина
              <input className="inp" maxLength={200} value={other} onChange={(e) => setOther(e.target.value)} />
            </label>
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

// --- Доступ представителей ---------------------------------------------------------------------------------

const ACCESS_CLASS: Record<string, string> = {
  active: "ok",
  invited: "warn",
  request: "warn",
  expired: "bad",
  none: "none",
  closed: "bad",
};

export function AccessPage() {
  const { api, toast } = useManage();
  const [data, setData] = useState<Access | null>(() => cached<Access>(api, "access::"));
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [invite, setInvite] = useState<Invitation | null>(null);
  const [linkPerson, setLinkPerson] = useState<Record<number, string>>({});

  const load = useCallback(() => {
    api
      .access({ q, status })
      .then((d) => setData(remember(api, `access:${q}:${status}`, d)))
      .catch((e) => setError(errorText(e)));
  }, [api, q, status]);
  useEffect(() => {
    const timer = window.setTimeout(load, 250);
    return () => window.clearTimeout(timer);
  }, [load]);

  const act = async (run: () => Promise<{ detail: string }>) => {
    try {
      toast((await run()).detail);
      load();
    } catch (e) {
      toast(errorText(e));
    }
  };
  const sendInvite = async (personId: number, familyId: number) => {
    try {
      setInvite(await api.accessAction<Invitation>("invite", { person_id: personId, family_id: familyId }));
      load();
    } catch (e) {
      toast(errorText(e));
    }
  };

  if (!data) return error ? <div className="err" role="alert">{error}</div> : <div className="loading">Загрузка…</div>;
  return (
    <>
      <h1>Доступ представителей</h1>
      <h2 style={{ fontSize: 16 }}>Заявки из бота · {data.requests.length}</h2>
      <p className="muted">Совпадение — только подсказка: доступ выдаётся кнопкой «Связать».</p>
      {data.requests.length === 0 && <div className="empty">Заявок нет</div>}
      <div className="cards">
        {data.requests.map((r) => {
          const chosen = linkPerson[r.user_id] ?? (r.suggested_person_id ? String(r.suggested_person_id) : "");
          return (
            <div className="card" key={r.user_id} style={r.postponed ? { opacity: 0.7 } : undefined}>
              <div className="t">
                <b>{r.name}</b> {r.tg_username && <span className="muted">@{r.tg_username}</span>}
                <small className="muted" style={{ display: "block" }}>
                  заявке {r.age_days} дн.{r.postponed ? " · отложена" : ""}
                </small>
                {r.comment && <small style={{ display: "block" }}>«{r.comment}»</small>}
              </div>
              <Select
                label={`Кого связать: ${r.name}`}
                placeholder="Кого связать"
                value={chosen}
                onChange={(v) => setLinkPerson((s) => ({ ...s, [r.user_id]: v }))}
                options={r.hints.map((h) => ({ value: String(h.person_id), label: h.name }))}
              />
              <div className="row-acts">
                <button
                  type="button"
                  className="btn sm pri"
                  disabled={!chosen}
                  onClick={() => act(() => api.accessAction("link", { user_id: r.user_id, person_id: Number(chosen) }))}
                >
                  Связать
                </button>
                <button type="button" className="btn sm" onClick={() => act(() => api.accessAction("postpone", { user_id: r.user_id }))}>
                  Отложить
                </button>
                <button type="button" className="btn sm dang" onClick={() => act(() => api.accessAction("reject", { user_id: r.user_id }))}>
                  Отклонить
                </button>
              </div>
            </div>
          );
        })}
      </div>

      <h2 style={{ fontSize: 16, marginTop: 24 }}>Семьи</h2>
      <div className="tools">
        <label className="search">
          <Icon name="search" />
          <input aria-label="Поиск по семье" placeholder="Фамилия или семья" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <Select
          label="Статус доступа"
          value={status}
          onChange={setStatus}
          searchable={false}
          options={[{ value: "", label: "Все статусы" }, ...data.statuses.map((s) => ({ value: s.value, label: `${s.label} · ${s.count}` }))]}
        />
      </div>
      {data.families.length === 0 && <div className="empty">Ничего не найдено</div>}
      <div className="cards">
        {data.families.map((f) => (
          <FamilyCard key={f.id} family={f} onInvite={sendInvite} onAct={act} />
        ))}
      </div>

      {data.journal.length > 0 && (
        <>
          <h2 style={{ fontSize: 16, marginTop: 24 }}>Журнал доступа</h2>
          <div className="tl">
            {data.journal.map((j, i) => (
              <div key={i} className="past">
                <div className="t">
                  {j.text}
                  <small>
                    {new Date(j.at).toLocaleString("ru-RU")} {j.actor && `· ${j.actor}`}
                  </small>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      {invite && <InviteDialog invite={invite} onClose={() => setInvite(null)} />}
    </>
  );
}

function FamilyCard({
  family,
  onInvite,
  onAct,
}: {
  family: AccessFamily;
  onInvite: (personId: number, familyId: number) => void;
  onAct: (run: () => Promise<{ detail: string }>) => void;
}) {
  const { api } = useManage();
  return (
    <div className="card" style={{ flexDirection: "column", alignItems: "stretch" }}>
      <div>
        <b>{family.name || "Семья"}</b>
        <small className="muted" style={{ display: "block" }}>
          {family.athletes.join(", ") || "спортсменов нет"}
        </small>
      </div>
      {family.representatives.length === 0 && <small className="muted">В семье не указан взрослый представитель</small>}
      {family.representatives.map((rep) => (
        <div className="doc" key={rep.person_id}>
          <div className="t">
            {rep.name} <span className="muted">· {rep.relation.toLowerCase()}</span>
            <small>
              <span className={`pill ${ACCESS_CLASS[rep.status] ?? "none"}`}>{rep.status_label}</span>
              {rep.status === "invited" && rep.invitation_expires && ` до ${formatDate(rep.invitation_expires)}`}
            </small>
          </div>
          <div className="row-acts">
            {rep.status === "active" ? (
              rep.user_ids.map((userId) => (
                <button
                  key={userId}
                  type="button"
                  className="btn sm dang"
                  onClick={() => window.confirm("Закрыть доступ сразу?") && onAct(() => api.accessAction("revoke-access", { user_id: userId }))}
                >
                  Отозвать
                </button>
              ))
            ) : (
              <>
                <button type="button" className="btn sm" onClick={() => onInvite(rep.person_id, family.id)}>
                  {rep.status === "invited" ? "Новая ссылка" : "Пригласить"}
                </button>
                {rep.status === "invited" && rep.invitation_id && (
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => onAct(() => api.accessAction("revoke-invitation", { invitation_id: rep.invitation_id! }))}
                  >
                    Отменить
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function InviteDialog({ invite, onClose }: { invite: Invitation; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Modal
      title={`Приглашение: ${invite.person}`}
      onClose={onClose}
      footer={
        <button type="button" className="btn pri" onClick={onClose}>
          Готово
        </button>
      }
    >
      <div className="note">Ссылка показывается один раз — скопируйте её или покажите QR. Действует до {formatDate(invite.expires)}.</div>
      <img src={invite.qr} alt="QR приглашения" width={180} height={180} style={{ alignSelf: "center" }} />
      <code style={{ wordBreak: "break-all" }}>{invite.link}</code>
      <button
        type="button"
        className="btn"
        onClick={() =>
          navigator.clipboard?.writeText(invite.link).then(
            () => setCopied(true),
            () => setCopied(false),
          )
        }
      >
        {copied ? "Скопировано" : "Копировать ссылку"}
      </button>
    </Modal>
  );
}
