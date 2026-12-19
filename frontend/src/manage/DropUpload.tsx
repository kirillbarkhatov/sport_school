/**
 * Перетаскивание файлов в карточке (BL-65): файл из Finder/Проводника на строку документа — загрузка этим типом,
 * на вкладку «Документы» — очередь с выбором типа (подсказка по имени файла); файл из панели «Файлы без
 * спортсмена» на строку — привязка. Несколько файлов — очередью, с результатом по каждому. Те же действия —
 * кнопками: «Загрузить файлы…» и «Привязать» у файла в панели.
 */
import { useEffect, useMemo, useState } from "react";
import { type AthleteCard, type UnboundFile, type UnboundList } from "./api";
import { cached, remember } from "./cache";
import { formatDate, useManage } from "./context";
import { guessDocType, type QueueItem, UNBOUND_MIME } from "./drop";
import { useOptions } from "./hooks";
import { Icon } from "../shared/icons";
import { Select } from "./Select";

export function UploadQueue({
  items,
  running,
  onChange,
  onRun,
  onClose,
}: {
  items: QueueItem[];
  running: boolean;
  onChange: (items: QueueItem[]) => void;
  onRun: () => void;
  onClose: () => void;
}) {
  const options = useOptions();
  const typeOptions = useMemo(
    () => [{ value: "", label: "Выберите тип" }, ...(options?.doc_types ?? []).map((t) => ({ value: t.value, label: t.label }))],
    [options],
  );
  const waiting = items.filter((i) => i.state === "wait" || i.state === "error");
  const ready = waiting.length > 0 && waiting.every((i) => i.type);

  const label = (value: string) => typeOptions.find((t) => t.value === value)?.label ?? value;
  return (
    <section className="queue" aria-label="Очередь загрузки">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b>Загрузка файлов</b>
        <button type="button" className="ib" aria-label="Закрыть очередь" onClick={onClose} disabled={running}>
          <Icon name="x" />
        </button>
      </div>
      {items.map((item) => (
        <div className="qi" key={item.key}>
          <span className="qn" title={item.file.name}>
            {item.file.name}
          </span>
          {item.state === "wait" || item.state === "error" ? (
            <Select
              label={`Тип документа: ${item.file.name}`}
              value={item.type}
              onChange={(v) => onChange(items.map((i) => (i.key === item.key ? { ...i, type: v } : i)))}
              options={typeOptions}
            />
          ) : (
            <span className="muted">{label(item.type)}</span>
          )}
          <span className={`pill ${item.state === "done" ? "ok" : item.state === "error" ? "bad" : "none"}`} role="status">
            {item.state === "done" ? "загружен" : item.state === "busy" ? "загрузка…" : item.state === "error" ? "ошибка" : "ждёт"}
          </span>
          {item.message && <small className="err">{item.message}</small>}
        </div>
      ))}
      {waiting.length > 0 && (
        <button type="button" className="btn pri sm" disabled={!ready || running} onClick={onRun}>
          {running ? "Загружаем…" : `Загрузить (${waiting.length})`}
        </button>
      )}
    </section>
  );
}

// --- Панель «Файлы без спортсмена» -------------------------------------------------------------------------

function norm(text: string) {
  return text.toLowerCase().replaceAll("ё", "е");
}

export function UnboundPanel({
  card,
  hidden,
  onBind,
  onOpen,
}: {
  card: AthleteCard;
  /** Уже привязанные в этой карточке — скрываются без перезагрузки списка. */
  hidden: Set<number>;
  onBind: (fileId: number, docType: string) => Promise<boolean>;
  onOpen: (file: UnboundFile) => void;
}) {
  const { api } = useManage();
  const options = useOptions();
  const [data, setData] = useState<UnboundList | null>(() => cached<UnboundList>(api, "files"));
  const [picking, setPicking] = useState<number | null>(null);
  const [docType, setDocType] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .files()
      .then((d) => alive && setData(remember(api, "files", d)))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [api]);

  const items = useMemo(() => {
    const surname = norm(card.surname);
    const score = (f: UnboundFile) => (f.hint?.athlete_id === card.id ? 0 : surname.length >= 3 && norm(f.name).includes(surname) ? 1 : 2);
    return (data?.items ?? [])
      .filter((f) => !hidden.has(f.id))
      .sort((a, b) => score(a) - score(b))
      .map((f) => ({ file: f, suggested: score(f) < 2 }));
  }, [data, hidden, card.id, card.surname]);

  if (!data) return null;
  if (!items.length) return <div className="muted unbound-empty">Файлов без спортсмена нет</div>;

  const bind = async (file: UnboundFile) => {
    if (await onBind(file.id, docType)) setPicking(null);
  };

  return (
    <section className="unbound" aria-label="Файлы без спортсмена">
      <h3 style={{ fontSize: 14, margin: "16px 0 4px" }} className="muted">
        Файлы без спортсмена · {Math.max(data.total - hidden.size, items.length)}
      </h3>
      <small className="muted">Перетащите файл на строку документа или нажмите «Привязать».</small>
      {items.slice(0, 30).map(({ file, suggested }) => (
        <div
          key={file.id}
          className={`doc uf${suggested ? " sug" : ""}`}
          draggable
          onDragStart={(e) => {
            e.dataTransfer.setData(UNBOUND_MIME, String(file.id));
            e.dataTransfer.effectAllowed = "link";
          }}
        >
          <Icon name="file" />
          <div className="t">
            {file.name}
            <small>
              {suggested ? "похоже на этого спортсмена · " : ""}
              {formatDate(file.created_at)}
            </small>
          </div>
          <div className="row-acts">
            <button type="button" className="ib" aria-label={`${file.name}: открыть`} onClick={() => onOpen(file)}>
              <Icon name="eye" />
            </button>
            {picking === file.id ? (
              <>
                <Select
                  label={`Тип для ${file.name}`}
                  value={docType}
                  onChange={setDocType}
                  options={[{ value: "", label: "Выберите тип" }, ...(options?.doc_types ?? []).map((t) => ({ value: t.value, label: t.label }))]}
                />
                <button type="button" className="btn sm pri" disabled={!docType} onClick={() => bind(file)}>
                  Привязать
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn sm"
                aria-label={`${file.name}: привязать`}
                onClick={() => {
                  setPicking(file.id);
                  setDocType(file.hint?.doc_type || guessDocType(file.name));
                }}
              >
                Привязать
              </button>
            )}
          </div>
        </div>
      ))}
    </section>
  );
}
