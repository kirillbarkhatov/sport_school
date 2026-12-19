/**
 * Разделы кабинета менеджера (BL-58, C4): «Файлы без спортсмена», «Бывшие спортсмены», «Перенос состава»,
 * «Выгрузки». Списки — с сервера, действия — через API с записью в журнал.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  competitionZipUrl,
  exportUrl,
  type ExportCompetition,
  type FormerAthlete,
  type Transfer,
  type UnboundFile,
  type UnboundList,
} from "./api";
import { formatDate, useManage } from "./context";
import { errorText, useOptions } from "./hooks";
import { useViewer } from "./viewer";
import { cached, remember } from "./cache";
import { Icon } from "../shared/icons";
import { DateField, Modal } from "./Modal";
import { Select } from "./Select";

function Loading({ error }: { error: string }) {
  return error ? (
    <div className="err" role="alert">
      {error}
    </div>
  ) : (
    <div className="loading">Загрузка…</div>
  );
}

function useLoad<T>(load: () => Promise<T>, key?: string): [T | null, string, () => void] {
  const { api } = useManage();
  const [data, setData] = useState<T | null>(() => (key ? cached<T>(api, key) : null));
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    load()
      .then((d) => {
        setData(key ? remember(api, key, d) : d);
        setError("");
      })
      .catch((e) => setError(errorText(e)));
  }, [load, api, key]);
  useEffect(reload, [reload]);
  return [data, error, reload];
}

const sizeText = (bytes: number) => (bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} МБ` : `${Math.max(1, Math.round(bytes / 1024))} КБ`);

// --- Файлы без спортсмена ----------------------------------------------------------------------------------

export function FilesPage() {
  const { api, me, toast, readOnly } = useManage();
  const load = useCallback(() => api.files(), [api]);
  const [data, error, reload] = useLoad<UnboundList>(load, "files");
  const [binding, setBinding] = useState<UnboundFile | null>(null);
  const [viewer, openViewer] = useViewer(toast);

  if (!data) return <Loading error={error} />;
  const remove = async (file: UnboundFile) => {
    try {
      await api.deleteFile(file.id);
      toast("Файл удалён");
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <>
      {viewer}
      <h1>Файлы без спортсмена</h1>
      <p className="muted">
        {data.total} файлов загружены, но не привязаны к спортсмену. Откройте файл, выберите спортсмена и тип документа.
        {!me.features.file_delete && " Удаление включит владелец клуба."}
      </p>
      {data.items.length === 0 && <div className="empty">Все файлы привязаны</div>}
      <div className="cards">
        {data.items.map((f) => (
          <div className="card" key={f.id}>
            <div className="t">
              <b style={{ wordBreak: "break-word" }}>{f.name}</b>
              <small className="muted" style={{ display: "block" }}>
                {sizeText(f.size)} · загружен {formatDate(f.created_at)}
              </small>
              {f.hint && (
                <small style={{ display: "block" }}>
                  Похоже: {f.hint.athlete}
                </small>
              )}
            </div>
            <div className="row-acts">
              <button type="button" className="btn sm" aria-label={`Открыть ${f.name}`} onClick={() => openViewer([{ key: f.id, label: f.name, load: () => api.fileLink(f.id) }])}>
                <Icon name="eye" />
                Открыть
              </button>
              {!readOnly && (
                <button type="button" className="btn sm pri" aria-label={`Привязать ${f.name}`} onClick={() => setBinding(f)}>
                  <Icon name="link" />
                  Привязать
                </button>
              )}
              <button
                type="button"
                className="ib"
                aria-label={`Удалить ${f.name}`}
                title={me.features.file_delete ? "Удалить" : "Удаление включит владелец клуба"}
                onClick={() => remove(f)}
              >
                <Icon name="trash" />
              </button>
            </div>
          </div>
        ))}
      </div>
      {data.total > data.items.length && <p className="muted">Показаны последние {data.items.length}.</p>}
      {binding && (
        <BindDialog
          file={binding}
          onClose={() => setBinding(null)}
          onDone={() => {
            setBinding(null);
            toast("Файл привязан");
            reload();
          }}
        />
      )}
    </>
  );
}

function BindDialog({ file, onClose, onDone }: { file: UnboundFile; onClose: () => void; onDone: () => void }) {
  const { api, season } = useManage();
  const options = useOptions();
  const [athletes, setAthletes] = useState<{ value: string; label: string; hint?: string }[]>([]);
  const [athleteId, setAthleteId] = useState(file.hint ? String(file.hint.athlete_id) : "");
  const [docType, setDocType] = useState(file.hint?.doc_type || "");
  const [validUntil, setValidUntil] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .roster(season)
      .then((r) =>
        setAthletes(
          r.rows.map((row) => ({ value: String(row.id), label: `${row.surname} ${row.name}`, hint: formatDate(row.date_of_birth) })),
        ),
      )
      .catch(() => setAthletes([]));
  }, [api, season]);

  const choices = useMemo(() => {
    if (file.hint && !athletes.some((a) => a.value === String(file.hint!.athlete_id)))
      return [{ value: String(file.hint.athlete_id), label: file.hint.athlete, hint: "не в составе" }, ...athletes];
    return athletes;
  }, [athletes, file.hint]);
  const dated = options?.doc_types.find((t) => t.value === docType)?.dated ?? false;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!athleteId || !docType) {
      setError("Выберите спортсмена и тип документа.");
      return;
    }
    setBusy(true);
    try {
      await api.bindFile(file.id, { athlete_id: Number(athleteId), doc_type: docType, valid_until: dated ? validUntil : null });
      onDone();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Привязать файл"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="submit" form="bind-form" className="btn pri" disabled={busy}>
            {busy ? "Сохраняем…" : "Привязать"}
          </button>
        </>
      }
    >
      <form id="bind-form" onSubmit={submit} style={{ display: "contents" }}>
        <div className="note" style={{ wordBreak: "break-word" }}>
          {file.name}
        </div>
        <div className="field">
          Спортсмен
          <Select label="Спортсмен" value={athleteId} onChange={setAthleteId} options={choices} searchable placeholder="Найдите по фамилии" />
        </div>
        <div className="field">
          Тип документа
          <Select
            label="Тип документа"
            value={docType}
            onChange={setDocType}
            options={(options?.doc_types ?? []).map((t) => ({ value: t.value, label: t.label }))}
          />
        </div>
        {dated && <DateField label="Действует до" value={validUntil} onChange={setValidUntil} hint="Можно оставить пустым" />}
        <div className="note">Если у спортсмена уже есть такой документ, прежний уйдёт в историю.</div>
        {error && (
          <div className="err" role="alert">
            {error}
          </div>
        )}
      </form>
    </Modal>
  );
}

// --- Бывшие спортсмены -------------------------------------------------------------------------------------

export function FormerPage({ onOpen }: { onOpen: (id: number) => void }) {
  const { api, toast, readOnly } = useManage();
  const load = useCallback(() => api.former(), [api]);
  const [rows, error, reload] = useLoad<FormerAthlete[]>(load, "former");
  if (!rows) return <Loading error={error} />;
  const open = rows.filter((r) => r.needs_close);
  const close = async (ids: number[]) => {
    try {
      const { count } = await api.closeFormer(ids);
      toast(count === 1 ? "Отметки сняты" : `Отметки сняты: ${count}`);
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  const back = async (id: number) => {
    try {
      await api.returnToClub(id);
      toast("Возвращён в состав");
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <h1 style={{ margin: 0 }}>Бывшие спортсмены</h1>
        {!readOnly && open.length > 1 && (
          <button type="button" className="btn" onClick={() => close(open.map((r) => r.id))}>
            Снять отметки у всех ({open.length})
          </button>
        )}
      </div>
      <p className="muted">Не в составе текущего сезона. «Снять отметки» убирает из групп и снимает клуб в карточке; история клубов остаётся.</p>
      {rows.length === 0 && <div className="empty">Бывших спортсменов с отметками нет</div>}
      <div className="cards">
        {rows.map((r) => (
          <div className="card" key={r.id}>
            <button type="button" className="t" style={{ border: 0, background: "none", textAlign: "left", cursor: "pointer", padding: 0 }} onClick={() => onOpen(r.id)}>
              <b>{r.name}</b>
              <small className="muted" style={{ display: "block" }}>
                {formatDate(r.date_of_birth)}
                {r.left ? ` · ушёл в сезоне ${r.left}` : ""}
              </small>
              {(r.groups.length > 0 || r.club_mark) && (
                <small style={{ display: "block" }}>
                  {[r.groups.length ? `группы: ${r.groups.join(", ")}` : "", r.club_mark ? "клуб в карточке" : ""].filter(Boolean).join(" · ")}
                </small>
              )}
            </button>
            {!readOnly && (
              <div className="row-acts">
                {r.needs_close && (
                  <button type="button" className="btn sm" onClick={() => close([r.id])}>
                    Снять отметки
                  </button>
                )}
                <button type="button" className="btn sm" onClick={() => back(r.id)}>
                  <Icon name="undo" />
                  Вернуть в состав
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  );
}

// --- Перенос состава ---------------------------------------------------------------------------------------

export function TransferPage() {
  const { api, toast } = useManage();
  const load = useCallback(() => api.transfer(), [api]);
  const [data, error, reload] = useLoad<Transfer>(load, "transfer");
  const [leaving, setLeaving] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState(false);
  if (!data) return <Loading error={error} />;
  if (!data.open) return <p className="muted">Перенос состава открыт с 1 сентября по 31 октября.</p>;
  const toggle = (id: number) =>
    setLeaving((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const apply = async () => {
    try {
      const { count } = await api.transferLeave([...leaving]);
      toast(`Не продолжают: ${count}`);
      setLeaving(new Set());
      setConfirm(false);
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <>
      <h1>Перенос состава</h1>
      <p className="muted">
        Все остаются в составе нового сезона. Отметьте тех, кто не продолжает: их период в клубе закроется сезоном{" "}
        {data.ending_season.label}, они уйдут из групп.
      </p>
      <div className="cards">
        {data.rows.map((r) => (
          <label className="card chk" key={r.id}>
            <input type="checkbox" checked={leaving.has(r.id)} onChange={() => toggle(r.id)} />
            <span>
              {r.surname} {r.name} <span className="muted">· {formatDate(r.date_of_birth)}</span>
            </span>
            <span className="muted" style={{ marginLeft: "auto" }}>
              {leaving.has(r.id) ? "не продолжает" : "продолжает"}
            </span>
          </label>
        ))}
      </div>
      <div className="df" style={{ position: "sticky", bottom: 0, background: "var(--bg)" }}>
        <button type="button" className="btn pri" disabled={leaving.size === 0} onClick={() => setConfirm(true)}>
          Закрыть период у отмеченных ({leaving.size})
        </button>
      </div>
      {confirm && (
        <Modal
          title="Не продолжают"
          onClose={() => setConfirm(false)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setConfirm(false)}>
                Отмена
              </button>
              <button type="button" className="btn pri" onClick={apply}>
                Закрыть периоды
              </button>
            </>
          }
        >
          <p style={{ margin: 0 }}>
            У {leaving.size} спортсменов период в клубе закроется сезоном {data.ending_season.label}, доступ представителей к
            Кабинету закроется. Вернуть можно в «Бывших».
          </p>
        </Modal>
      )}
    </>
  );
}

// --- Выгрузки ----------------------------------------------------------------------------------------------

export function ExportsPage() {
  const { api, season } = useManage();
  const load = useCallback(() => api.exportCompetitions(), [api]);
  const [competitions, error] = useLoad<ExportCompetition[]>(load);
  const [competition, setCompetition] = useState("");
  const items: [string, string, string][] = [
    ["Состав и документы", "XLSX, колонки как в таблице клуба", exportUrl("roster", season)],
    ["Именная заявка", "DOCX по возрастным группам, женщины и мужчины", exportUrl("application", season)],
    ["Списки групп", "XLSX, лист на группу", exportUrl("groups")],
  ];
  return (
    <>
      <h1>Выгрузки</h1>
      <p className="muted">Каждая выгрузка записывается в журнал. В файлах — персональные данные спортсменов: не пересылайте их без нужды.</p>
      <div className="cards">
        {items.map(([title, hint, href]) => (
          <a className="card" key={title} href={href} download>
            <Icon name="dl" />
            <span>
              <b>{title}</b>
              <small className="muted" style={{ display: "block" }}>
                {hint}
              </small>
            </span>
          </a>
        ))}
        <div className="card" style={{ flexWrap: "wrap" }}>
          <Icon name="folder" />
          <span style={{ flex: 1, minWidth: 200 }}>
            <b>Документы к старту</b>
            <small className="muted" style={{ display: "block" }}>
              ZIP с документами сезона заявленных спортсменов
            </small>
          </span>
          {competitions === null ? (
            <Loading error={error} />
          ) : competitions.length === 0 ? (
            <span className="muted">Нет соревнований с заявками</span>
          ) : (
            <>
              <Select
                label="Соревнование"
                placeholder="Выберите соревнование"
                value={competition}
                onChange={setCompetition}
                options={competitions.map((c) => ({
                  value: String(c.id),
                  label: c.name,
                  hint: `${formatDate(c.date)} · заявлено ${c.entries}`,
                }))}
              />
              {competition && (
                <a className="btn sm pri" href={competitionZipUrl(Number(competition))} download>
                  Скачать ZIP
                </a>
              )}
            </>
          )}
        </div>
      </div>
    </>
  );
}
