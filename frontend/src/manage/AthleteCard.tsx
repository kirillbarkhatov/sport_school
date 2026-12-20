import { useCallback, useEffect, useRef, useState } from "react";
import type { AthleteCard, AthleteWrite } from "./api";
import { formatDate, initials, STATUS_CLASS, useManage } from "./context";
import { AthleteForm, DocumentDialog, MergeDialog, PeriodDialog, type DocTarget } from "./Dialogs";
import { errorText } from "./hooks";
import { useViewer } from "./viewer";
import { Icon } from "../shared/icons";
import { Modal } from "./Modal";
import { PhotoDialog } from "./PhotoDialog";
import { AccessDialog } from "./AccessDialog";
import { FederationLinks, WhyNotVisible } from "./People";
import { UnboundPanel, UploadQueue } from "./DropUpload";
import { queueItems, type QueueItem, uploadQueue, useDropTarget } from "./drop";
import { cached, remember } from "./cache";
import type { UnboundList } from "./api";

type Dialog =
  | { kind: "edit" }
  | { kind: "photo" }
  | { kind: "access"; personId?: number }
  | { kind: "merge" }
  | { kind: "leave" }
  | { kind: "document"; target: DocTarget }
  | { kind: "period"; periodId?: number };

type Tab = "main" | "documents" | "clubs" | "journal";
const TABS: [Tab, string][] = [
  ["main", "Основное"],
  ["documents", "Документы"],
  ["clubs", "История клубов"],
  ["journal", "Журнал"],
];
const GENDER: Record<string, string> = { male: "Мужской", female: "Женский" };

export function AthleteDrawer({
  athleteId,
  documentsFirst,
  onClose,
  onChanged,
}: {
  athleteId: number;
  documentsFirst?: boolean;
  onClose: () => void;
  onChanged?: () => void;
}) {
  const { api, readOnly, toast } = useManage();
  const [card, setCard] = useState<AthleteCard | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>(documentsFirst ? "documents" : "main");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [queue, setQueue] = useState<QueueItem[] | null>(null);
  const [uploading, setUploading] = useState(false);
  const [bound, setBound] = useState<Set<number>>(() => new Set());
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api
      .athlete(athleteId)
      .then(setCard)
      .catch(() => setError("Карточка не найдена"));
  }, [api, athleteId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !dialog && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, dialog]);

  /** Новое состояние карточки после действия; `undo` — обратная операция для кнопки «Отменить». */
  const changed = useCallback(
    (next: AthleteCard, text: string, undo?: () => Promise<unknown>) => {
      setCard(next);
      setDialog(null);
      onChanged?.();
      toast(
        text,
        undo &&
          (() => {
            undo()
              .then(() => api.athlete(next.id))
              .then((fresh) => {
                setCard(fresh);
                onChanged?.();
                toast("Отменено");
              })
              .catch((e) => toast(errorText(e)));
          }),
      );
    },
    [api, onChanged, toast],
  );

  const leave = async () => {
    if (!card) return;
    try {
      const result = await api.leave(card.id);
      changed(result.card, "Отмечен уход из клуба", () =>
        api.returnToClub(card.id, { period_id: result.period_id, group_ids: result.group_ids }),
      );
    } catch (e) {
      setDialog(null);
      toast(errorText(e));
    }
  };

  const [viewer, openViewer] = useViewer();
  /** BL-63: файл открывается в окне; листаются все версии этого типа с файлом — действующая первой. */
  const openDocument = (linkId: number) => {
    if (!card) return;
    const type = card.documents.find((d) => d.id === linkId)?.type;
    const versions = card.documents
      .filter((d) => d.has_file && (type ? d.type === type : d.id === linkId))
      .sort((a, b) => Number(b.is_actual) - Number(a.is_actual));
    const list = versions.length ? versions : [{ id: linkId, label: "Документ", is_actual: true, created_at: "" }];
    openViewer(
      list.map((d) => ({
        key: d.id,
        label: `${d.label}${d.is_actual ? "" : d.created_at ? ` · от ${formatDate(d.created_at)}` : ""}`,
        load: () => api.documentLink(d.id),
      })),
      Math.max(list.findIndex((d) => d.id === linkId), 0),
    );
  };

  /** BL-62: прежняя версия становится действующей; «Отменить» возвращает прежний действующий. */
  const makeCurrent = async (linkId: number) => {
    try {
      const result = await api.makeDocumentCurrent(linkId);
      const previous = result.previous_id;
      changed(result.card, "Документ сделан действующим", previous ? () => api.makeDocumentCurrent(previous) : undefined);
    } catch (e) {
      toast(errorText(e));
    }
  };

  /** BL-65: файлы с диска — в очередь; один файл на строку документа загружается сразу этим типом. */
  const runQueue = async (items: QueueItem[]) => {
    if (!card) return;
    setUploading(true);
    let list = items;
    await uploadQueue(
      api,
      card.id,
      items,
      (key, patch) => {
        list = list.map((i) => (i.key === key ? { ...i, ...patch } : i));
        setQueue(list);
      },
      (next, text) => {
        setCard(next);
        onChanged?.();
        toast(text);
      },
    );
    setUploading(false);
  };

  const enqueue = (files: File[], type?: string) => {
    if (!files.length) return;
    setTab("documents");
    const items = [...(queue?.filter((i) => i.state !== "done") ?? []), ...queueItems(files, type)];
    setQueue(items);
    // Один файл на строку документа — загрузка сразу этим типом.
    if (files.length === 1 && type && !uploading && items.length === 1) void runQueue(items);
  };

  /** BL-65: файл из «Файлов без спортсмена» — привязка к карточке (перетаскиванием на строку или кнопкой). */
  const bindUnbound = async (fileId: number, docType: string) => {
    if (!card || !docType) return false;
    try {
      const next = await api.bindFile(fileId, { athlete_id: card.id, doc_type: docType });
      setBound((b) => new Set(b).add(fileId));
      const list = cached<UnboundList>(api, "files");
      if (list) remember(api, "files", { total: list.total - 1, items: list.items.filter((i) => i.id !== fileId) });
      changed(next, "Файл привязан");
      return true;
    } catch (e) {
      toast(errorText(e));
      return false;
    }
  };

  const [tabOver, tabDrop] = useDropTarget({ onFiles: (files) => enqueue(files) });

  const deletePeriod = async (periodId: number) => {
    if (!card) return;
    try {
      const result = await api.deletePeriod(periodId);
      changed(result.card, "Период удалён", () => api.addPeriod(card.id, result.before));
    } catch (e) {
      toast(errorText(e));
    }
  };

  const deletePhoto = async () => {
    if (!card) return;
    try {
      changed(await api.deletePhoto(card.id), "Фото убрано");
    } catch (e) {
      toast(errorText(e));
    }
  };

  const editable = !readOnly;
  return (
    <>
      <div className="scrim on" onClick={() => !dialog && onClose()} />
      <aside className="open" role="dialog" aria-modal="true" aria-label="Карточка спортсмена">
        {error && <div className="db"><div className="err">{error}</div></div>}
        {!card && !error && <div className="loading">Загрузка…</div>}
        {card && (
          <>
            <div className="dh">
              {editable ? (
                <button
                  type="button"
                  className="photo"
                  aria-label={card.photo_url ? "Заменить фото" : "Добавить фото"}
                  onClick={() => setDialog({ kind: "photo" })}
                >
                  {card.photo_url ? <img src={card.photo_url} alt="" /> : initials(card.surname, card.name)}
                </button>
              ) : (
                <span className="photo" aria-hidden="true">
                  {card.photo_url ? <img src={card.photo_url} alt="" /> : initials(card.surname, card.name)}
                </span>
              )}
              <div style={{ flex: 1 }}>
                <h2>
                  {card.surname} {card.name}
                </h2>
                <div className="muted">
                  {formatDate(card.date_of_birth)} · {card.age_group}
                </div>
                <div className="tags">
                  {card.is_member ? <span className="tag">в составе</span> : <span className="tag bad">не в составе</span>}
                  {card.duplicate && <span className="tag warn">две карточки</span>}
                </div>
              </div>
              <button type="button" className="ib" aria-label="Закрыть" onClick={onClose}>
                <Icon name="x" />
              </button>
            </div>
            <div className="tabs" role="tablist">
              {TABS.map(([key, label]) => (
                <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
                  {label}
                </button>
              ))}
            </div>
            <div className="db">
              {tab === "main" && (
                <>
                  <MainTab card={card} editable={editable} onGiveAccess={(personId) => setDialog({ kind: "access", personId })} />
                  {editable && (
                    <>
                      <FederationLinks card={card} onCard={setCard} />
                      <WhyNotVisible athleteId={card.id} onGiveAccess={(personId) => setDialog({ kind: "access", personId })} />
                    </>
                  )}
                </>
              )}
              {tab === "documents" && (
                <div className={`dropzone${tabOver ? " over" : ""}`} {...(editable ? tabDrop : {})}>
                  {queue && (
                    <UploadQueue
                      items={queue}
                      running={uploading}
                      onChange={setQueue}
                      onRun={() => void runQueue(queue)}
                      onClose={() => setQueue(null)}
                    />
                  )}
                  <DocumentsTab
                    card={card}
                    editable={editable}
                    onOpenFile={openDocument}
                    onMakeCurrent={makeCurrent}
                    onDialog={(target) => setDialog({ kind: "document", target })}
                    onDropFiles={enqueue}
                    onDropUnbound={(fileId, type) => void bindUnbound(fileId, type)}
                  />
                  {editable && (
                    <UnboundPanel
                      card={card}
                      hidden={bound}
                      onBind={bindUnbound}
                      onOpen={(f) => openViewer([{ key: f.id, label: f.name, load: () => api.fileLink(f.id) }])}
                    />
                  )}
                </div>
              )}
              {tab === "clubs" && (
                <ClubsTab
                  card={card}
                  editable={editable}
                  onEdit={(periodId) => setDialog({ kind: "period", periodId })}
                  onDelete={deletePeriod}
                />
              )}
              {tab === "journal" && <JournalTab card={card} />}
            </div>
            {editable && (
              <div className="df">
                {tab === "main" && (
                  <>
                    <button type="button" className="btn sm" onClick={() => setDialog({ kind: "edit" })}>
                      <Icon name="edit" />
                      Изменить
                    </button>
                    {card.photo_url && (
                      <button type="button" className="btn sm" onClick={deletePhoto}>
                        <Icon name="trash" />
                        Убрать фото
                      </button>
                    )}
                    {card.duplicate && (
                      <button type="button" className="btn sm" onClick={() => setDialog({ kind: "merge" })}>
                        <Icon name="layers" />
                        Объединить карточки
                      </button>
                    )}
                    {card.is_member ? (
                      <button type="button" className="btn sm dang" onClick={() => setDialog({ kind: "leave" })}>
                        <Icon name="out" />
                        Отметить уход из клуба
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn sm"
                        onClick={() =>
                          api
                            .returnToClub(card.id)
                            .then((next) => changed(next, "Возвращён в состав"))
                            .catch((e) => toast(errorText(e)))
                        }
                      >
                        <Icon name="undo" />
                        Вернуть в состав
                      </button>
                    )}
                  </>
                )}
                {tab === "documents" && (
                  <>
                    <button type="button" className="btn sm" onClick={() => setDialog({ kind: "document", target: { type: "", mode: "upload" } })}>
                      <Icon name="plus" />
                      Другой документ
                    </button>
                    <button type="button" className="btn sm" onClick={() => fileInput.current?.click()}>
                      <Icon name="up" />
                      Загрузить файлы…
                    </button>
                    <input
                      ref={fileInput}
                      type="file"
                      multiple
                      aria-label="Файлы для загрузки"
                      accept=".pdf,.jpg,.jpeg,.png,.heic,.heif,application/pdf,image/jpeg,image/png,image/heic"
                      style={{ display: "none" }}
                      onChange={(e) => {
                        enqueue(Array.from(e.target.files ?? []));
                        e.target.value = "";
                      }}
                    />
                  </>
                )}
                {tab === "clubs" && (
                  <button type="button" className="btn sm" onClick={() => setDialog({ kind: "period" })}>
                    <Icon name="plus" />
                    Добавить период
                  </button>
                )}
              </div>
            )}
          </>
        )}
      </aside>
      {card && dialog?.kind === "edit" && (
        <AthleteForm
          card={card}
          onClose={() => setDialog(null)}
          onSaved={(next, before) =>
            changed(
              next,
              "Карточка сохранена",
              before && Object.keys(before).length ? () => api.updateAthlete(card.id, before as Partial<AthleteWrite>) : undefined,
            )
          }
        />
      )}
      {viewer}
      {card && dialog?.kind === "access" && (
        <AccessDialog
          card={card}
          personId={dialog.personId}
          onClose={() => setDialog(null)}
          onDone={(result) =>
            changed(result.card, result.status === "invited" ? "Приглашение создано" : result.status === "already" ? "Доступ уже был" : "Доступ выдан")
          }
        />
      )}
      {card && dialog?.kind === "photo" && (
        <PhotoDialog card={card} onClose={() => setDialog(null)} onSaved={(next) => changed(next, "Фото сохранено")} />
      )}
      {card && dialog?.kind === "merge" && (
        <MergeDialog
          card={card}
          onClose={() => setDialog(null)}
          onMerged={() =>
            api.athlete(card.id).then((next) => changed(next, "Карточки объединены"), (e) => toast(errorText(e)))
          }
        />
      )}
      {card && dialog?.kind === "document" && (
        <DocumentDialog
          card={card}
          target={dialog.target}
          onClose={() => setDialog(null)}
          onSaved={(next, undo) => changed(next, dialog.target.mode === "edit" ? "Документ изменён" : "Документ загружен", undo)}
        />
      )}
      {card && dialog?.kind === "period" && (
        <PeriodDialog
          card={card}
          periodId={dialog.periodId}
          onClose={() => setDialog(null)}
          onSaved={(next, undo) => changed(next, dialog.periodId ? "Период изменён" : "Период добавлен", undo)}
        />
      )}
      {card && dialog?.kind === "leave" && (
        <LeaveConfirm card={card} onClose={() => setDialog(null)} onConfirm={leave} />
      )}
    </>
  );
}

function LeaveConfirm({ card, onClose, onConfirm }: { card: AthleteCard; onClose: () => void; onConfirm: () => void }) {
  return (
    <Modal
      title="Отметить уход из клуба"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" onClick={onConfirm}>
            Отметить уход
          </button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        {card.surname} {card.name}: период в клубе закроется сегодняшней датой, спортсмен уйдёт из групп, у представителей
        закроется доступ к Кабинету. Документы и история остаются.
      </p>
    </Modal>
  );
}

const REP_CLASS: Record<string, string> = { active: "ok", invited: "warn", request: "warn", expired: "bad", closed: "bad" };

function MainTab({ card, editable, onGiveAccess }: { card: AthleteCard; editable: boolean; onGiveAccess: (personId?: number) => void }) {
  return (
    <div className="kv">
      <span>Дата рождения</span>
      <span>{formatDate(card.date_of_birth)}</span>
      <span>Пол</span>
      <span>{GENDER[card.gender] ?? "не указан"}</span>
      <span>Возрастная группа</span>
      <span>{card.age_group}</span>
      <span>Тренировочная группа</span>
      <span>{card.groups.map((g) => g.name).join(", ") || "—"}</span>
      <span>Разряд</span>
      <span>{card.rank || "—"}</span>
      <span>Первый сезон</span>
      <span>{card.first_season_label || "не указан"}</span>
      <span>Клуб</span>
      <span>{card.club || "Клуб не указан"}</span>
      {card.former_clubs.length > 0 && (
        <>
          <span>Бывшие клубы</span>
          <span>{card.former_clubs.join(", ")}</span>
        </>
      )}
      {card.external.length > 0 && (
        <>
          <span>В федерациях</span>
          <span>
            {card.external.map((e) => (
              <span key={e.id} style={{ display: "block" }}>
                {/^https?:\/\//.test(e.profile_url) ? (
                  <a href={e.profile_url} target="_blank" rel="noreferrer noopener">
                    {e.full_name}
                  </a>
                ) : (
                  e.full_name
                )}
                <span className="muted"> · {e.source}{e.birth_year ? `, ${e.birth_year}` : ""}</span>
              </span>
            ))}
          </span>
        </>
      )}
      <span>Представители</span>
      <span>
        {card.representatives.length === 0 && "—"}
        {card.representatives.map((r) => (
          <span key={r.person_id} style={{ display: "block" }}>
            {r.name} <span className="muted">· {r.relation}</span>{" "}
            <span className={`pill ${REP_CLASS[r.status] ?? "none"}`}>{r.status_label}</span>
            {editable && r.status !== "active" && (
              <button type="button" className="btn sm" style={{ marginLeft: 6 }} aria-label={`${r.name}: дать доступ`} onClick={() => onGiveAccess(r.person_id)}>
                Дать доступ
              </button>
            )}
          </span>
        ))}
        {editable && (
          <button type="button" className="btn sm" style={{ marginTop: 4 }} onClick={() => onGiveAccess()}>
            Дать доступ…
          </button>
        )}
      </span>
    </div>
  );
}

function DocumentsTab({
  card,
  editable,
  onOpenFile,
  onMakeCurrent,
  onDialog,
  onDropFiles,
  onDropUnbound,
}: {
  card: AthleteCard;
  editable: boolean;
  onOpenFile: (linkId: number) => void;
  onMakeCurrent: (linkId: number) => void;
  onDialog: (target: DocTarget) => void;
  onDropFiles: (files: File[], type: string) => void;
  onDropUnbound: (fileId: number, type: string) => void;
}) {
  const today = new Date().toISOString().slice(0, 10);
  const canMakeCurrent = (d: AthleteCard["documents"][number]) =>
    !d.is_actual && d.type !== "other" && !(d.valid_until && d.valid_until < today);
  return (
    <>
      {card.season_documents.map((d) => (
        <DocRow key={d.type} type={d.type} enabled={editable} onFiles={onDropFiles} onUnbound={onDropUnbound}>
          <Icon name={d.has_file ? "file" : "noclip"} />
          <div className="t">
            <b>{d.label}</b>
            <small>{d.paper_original && !d.has_file ? "бумажный оригинал у клуба" : d.has_file ? "файл есть" : ""}</small>
            <span className={`pill ${STATUS_CLASS[d.status] ?? "none"}`}>{d.text}</span>
          </div>
          <div className="row-acts">
            {d.link_id && d.has_file && (
              <button type="button" className="btn sm" aria-label={`${d.label}: открыть`} onClick={() => onOpenFile(d.link_id!)}>
                <Icon name="eye" />
                Открыть
              </button>
            )}
            {editable && d.link_id && (
              <button type="button" className="ib" aria-label={`${d.label}: изменить`} onClick={() => onDialog({ type: d.type, linkId: d.link_id, mode: "edit" })}>
                <Icon name="edit" />
              </button>
            )}
            {editable && (
              <button
                type="button"
                className="btn sm"
                aria-label={`${d.label}: ${d.link_id ? "заменить" : "загрузить"}`}
                onClick={() => onDialog({ type: d.type, mode: "upload" })}
              >
                <Icon name={d.link_id ? "swap" : "up"} />
                {d.link_id ? "Заменить" : "Загрузить"}
              </button>
            )}
          </div>
        </DocRow>
      ))}
      {card.documents.some((d) => !d.is_actual || !card.season_documents.some((s) => s.type === d.type)) && (
        <>
          <h3 style={{ fontSize: 14, margin: "16px 0 4px" }} className="muted">Другие и прежние</h3>
          {card.documents
            .filter((d) => !d.is_actual || !card.season_documents.some((s) => s.type === d.type))
            .map((d) => (
              <div className="doc" key={d.id}>
                <Icon name={d.is_actual ? "file" : "clock"} />
                <div className="t">
                  {d.label}
                  <small>
                    {d.file_name || "без файла"} · добавлен {formatDate(d.created_at)}
                    {d.valid_until ? ` · до ${formatDate(d.valid_until)}` : ""}
                    {d.comment ? ` · ${d.comment}` : ""}
                  </small>
                </div>
                <div className="row-acts">
                  {d.has_file && (
                    <button type="button" className="ib" aria-label={`${d.label}: открыть файл от ${formatDate(d.created_at)}`} onClick={() => onOpenFile(d.id)}>
                      <Icon name="eye" />
                    </button>
                  )}
                  {editable && canMakeCurrent(d) && (
                    <button
                      type="button"
                      className="btn sm"
                      aria-label={`${d.label} от ${formatDate(d.created_at)}: сделать действующим`}
                      onClick={() => onMakeCurrent(d.id)}
                    >
                      Сделать действующим
                    </button>
                  )}
                </div>
              </div>
            ))}
        </>
      )}
    </>
  );
}

/** Строка документа — цель перетаскивания: файл с диска загружается этим типом, файл из панели — привязывается. */
function DocRow({
  type,
  enabled,
  onFiles,
  onUnbound,
  children,
}: {
  type: string;
  enabled: boolean;
  onFiles: (files: File[], type: string) => void;
  onUnbound: (fileId: number, type: string) => void;
  children: React.ReactNode;
}) {
  const [over, props] = useDropTarget({ onFiles: (files) => onFiles(files, type), onUnbound: (id) => onUnbound(id, type) });
  return (
    <div className={`doc${over ? " over" : ""}`} data-doc-type={type} {...(enabled ? props : {})}>
      {children}
    </div>
  );
}

function ClubsTab({
  card,
  editable,
  onEdit,
  onDelete,
}: {
  card: AthleteCard;
  editable: boolean;
  onEdit: (periodId: number) => void;
  onDelete: (periodId: number) => void;
}) {
  if (card.periods.length === 0) return <p className="muted">Истории клубов нет — клуб не указан.</p>;
  return (
    <div className="tl">
      {card.periods.map((p) => (
        <div key={p.id} className={p.is_open ? "" : "past"}>
          <div className="t">
            <b>{p.club}</b>
            <small>
              {p.season_from_label || formatDate(p.date_from) || "…"} — {p.is_open ? "сейчас" : p.season_to_label || formatDate(p.date_to)}
              {p.date_from || p.date_to ? ` (${formatDate(p.date_from)} – ${p.date_to ? formatDate(p.date_to) : "…"})` : ""}
            </small>
            {p.note && <small>{p.note}</small>}
          </div>
          {editable && (
            <>
              <button type="button" className="ib" aria-label={`Изменить период: ${p.club}`} onClick={() => onEdit(p.id)}>
                <Icon name="edit" />
              </button>
              <button type="button" className="ib" aria-label={`Удалить период: ${p.club}`} onClick={() => onDelete(p.id)}>
                <Icon name="trash" />
              </button>
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function JournalTab({ card }: { card: AthleteCard }) {
  if (card.journal.length === 0) return <p className="muted">Изменений пока нет.</p>;
  return (
    <div className="tl">
      {card.journal.map((j, i) => (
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
  );
}
