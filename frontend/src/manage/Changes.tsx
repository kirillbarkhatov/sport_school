/**
 * «Изменения данных» (BL-67): исправления, которые представители предложили в Кабинете, — ФИО представителя,
 * ФИО и дата рождения ребёнка. «Принять» меняет сведения человека, «Отклонить» — с причиной; решение уходит
 * представителю в бот без персональных данных. Телефон и e-mail меняются сразу и сюда не попадают.
 */
import { useCallback, useEffect, useState } from "react";
import type { DataChangeItem, DataChanges } from "./api";
import { cached, remember } from "./cache";
import { formatDate, STATUS_CLASS, useManage } from "./context";
import { errorText } from "./hooks";
import { Icon } from "../shared/icons";
import { Modal } from "./Modal";

function show(field: string, value: string) {
  if (!value) return "—";
  return field === "date_of_birth" ? formatDate(value) : value;
}

function ChangeList({ item }: { item: DataChangeItem }) {
  return (
    <>
      {item.changes.map((c) => (
        <small key={c.field} style={{ display: "block" }}>
          {c.label}: <s className="muted">{show(c.field, c.old)}</s> → <b>{show(c.field, c.new)}</b>
        </small>
      ))}
      {item.comment && <small style={{ display: "block" }}>Комментарий: {item.comment}</small>}
    </>
  );
}

export function ChangesPage() {
  const { api, toast } = useManage();
  const [data, setData] = useState<DataChanges | null>(() => cached<DataChanges>(api, "changes"));
  const [error, setError] = useState("");
  const [rejecting, setRejecting] = useState<DataChangeItem | null>(null);
  const [busy, setBusy] = useState(0);
  const load = useCallback(() => {
    api
      .dataChanges()
      .then((d) => setData(remember(api, "changes", d)))
      .catch((e) => setError(errorText(e)));
  }, [api]);
  useEffect(load, [load]);

  const accept = async (item: DataChangeItem) => {
    setBusy(item.id);
    try {
      toast((await api.acceptChange(item.id)).detail);
      load();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(0);
    }
  };

  if (!data) return error ? <div className="err" role="alert">{error}</div> : <div className="loading">Загрузка…</div>;
  return (
    <>
      <h1>Изменения данных</h1>
      <p className="muted">
        Исправления, которые представители предложили в Кабинете. Телефон и e-mail они меняют сами — это видно в журнале
        карточки.
      </p>
      {data.pending.length === 0 && <div className="empty">Новых изменений нет</div>}
      <div className="cards">
        {data.pending.map((item) => (
          <div className="card" key={item.id}>
            <div className="t">
              <b>{item.person}</b> <span className="muted">· {item.subject}</span>
              <small className="muted" style={{ display: "block" }}>
                {formatDate(item.created_at)} · предложил {item.submitted_by || "представитель"}
              </small>
              <ChangeList item={item} />
            </div>
            <div className="row-acts">
              <button
                type="button"
                className="btn sm pri"
                disabled={busy === item.id}
                aria-label={`Принять: ${item.person}`}
                onClick={() => accept(item)}
              >
                <Icon name="check" />
                Принять
              </button>
              <button type="button" className="btn sm dang" aria-label={`Отклонить: ${item.person}`} onClick={() => setRejecting(item)}>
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
                  {d.person} · {d.subject}{" "}
                  <span className={`pill ${d.status === "accepted" ? STATUS_CLASS.ok : STATUS_CLASS.expired}`}>
                    {d.status === "accepted" ? "принято" : "отклонено"}
                  </span>
                  <small>
                    {d.reviewed_at ? new Date(d.reviewed_at).toLocaleString("ru-RU") : ""}
                    {d.reject_reason && ` · ${d.reject_reason}`}
                  </small>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      {rejecting && (
        <RejectDialog
          item={rejecting}
          reasons={data.reasons}
          onClose={() => setRejecting(null)}
          onDone={(text) => {
            setRejecting(null);
            toast(text);
            load();
          }}
        />
      )}
    </>
  );
}

function RejectDialog({
  item,
  reasons,
  onClose,
  onDone,
}: {
  item: DataChangeItem;
  reasons: string[];
  onClose: () => void;
  onDone: (text: string) => void;
}) {
  const { api } = useManage();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      onDone((await api.rejectChange(item.id, reason.trim())).detail);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <Modal
      title="Отклонить изменение"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" disabled={busy || !reason.trim()} onClick={submit}>
            Отклонить
          </button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        {item.person} · {item.subject}
      </p>
      <div className="tags">
        {reasons.map((r) => (
          <button key={r} type="button" className={`tag${reason === r ? " on" : ""}`} onClick={() => setReason(r)}>
            {r}
          </button>
        ))}
      </div>
      <label className="field">
        Причина (уйдёт представителю в бот)
        <input className="inp" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {error && (
        <div className="err" role="alert">
          {error}
        </div>
      )}
    </Modal>
  );
}
