/**
 * Окна действий кабинета менеджера (BL-58, C3): карточка спортсмена (создать/изменить, похожие карточки),
 * документ (загрузить/заменить, срок, дата выдачи, комментарий, бумажный оригинал), период в клубе,
 * объединение дублей. Ошибки сервера показываются текстом в окне.
 */
import { useEffect, useMemo, useState } from "react";
import {
  type AthleteCard,
  type AthleteWrite,
  ManageApiError,
  type MergeResult,
  type PeriodWrite,
  type PersonCandidate,
  type SimilarAthlete,
} from "./api";
import { formatDate, useManage } from "./context";
import { errorText, useOptions } from "./hooks";
import { DateField, Modal } from "./Modal";
import { Select } from "./Select";

function Actions({ busy, onCancel, submit }: { busy: boolean; onCancel: () => void; submit: string }) {
  return (
    <>
      <button type="button" className="btn" onClick={onCancel}>
        Отмена
      </button>
      <button type="submit" className="btn pri" disabled={busy} form="manage-form">
        {busy ? "Сохраняем…" : submit}
      </button>
    </>
  );
}

// --- Спортсмен ---------------------------------------------------------------------------------------------

export function AthleteForm({
  card,
  initial,
  onClose,
  onSaved,
  onOpen,
}: {
  card?: AthleteCard;
  /** Подстановка из поиска «Найдено в базе» (BL-64): ФИО, дата, пол, связь со спортсменом федерации. */
  initial?: Partial<AthleteWrite>;
  onClose: () => void;
  onSaved: (card: AthleteCard, before?: Partial<AthleteWrite>) => void;
  onOpen?: (id: number) => void;
}) {
  const { api } = useManage();
  const options = useOptions();
  const [form, setForm] = useState<AthleteWrite>(() => ({
    surname: card?.surname ?? "",
    name: card?.name ?? "",
    middlename: card?.middlename ?? "",
    date_of_birth: card?.date_of_birth ?? null,
    gender: (card?.gender as AthleteWrite["gender"]) || undefined,
    rank: card?.rank ?? "",
    first_season: card?.first_season ?? "",
    group_ids: card?.groups.map((g) => g.id) ?? [],
    ...initial,
  }));
  const [similar, setSimilar] = useState<SimilarAthlete[]>([]);
  const [duplicates, setDuplicates] = useState<PersonCandidate[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<AthleteWrite>) => setForm((f) => ({ ...f, ...patch }));

  const surname = form.surname ?? "";
  useEffect(() => {
    if (card || initial || surname.trim().length < 2) return;
    const timer = window.setTimeout(() => {
      api
        .similar({ surname: surname.trim(), name: form.name, date_of_birth: form.date_of_birth })
        .then(setSimilar)
        .catch(() => setSimilar([]));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [api, card, initial, surname, form.name, form.date_of_birth]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (card) {
        const result = await api.updateAthlete(card.id, form);
        onSaved(result.card, result.before as Partial<AthleteWrite>);
      } else {
        onSaved(await api.createAthlete(form));
      }
    } catch (err) {
      if (err instanceof ManageApiError && err.status === 409) {
        setDuplicates((err.body.candidates as PersonCandidate[] | undefined) ?? []);
      }
      setError(errorText(err));
      setBusy(false);
    }
  };

  const forceCreate = async () => {
    setBusy(true);
    setError("");
    try {
      onSaved(await api.createAthlete({ ...form, force_new: true }));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const groupOptions = (options?.groups ?? []).filter((g) => !form.group_ids?.includes(g.id));
  return (
    <Modal
      title={card ? "Изменить карточку" : "Новый спортсмен"}
      onClose={onClose}
      footer={<Actions busy={busy} onCancel={onClose} submit={card ? "Сохранить" : "Добавить в состав"} />}
    >
      <form id="manage-form" onSubmit={submit} style={{ display: "contents" }}>
        <div className="grid2">
          <label className="field">
            Фамилия
            <input className="inp" required value={form.surname} onChange={(e) => set({ surname: e.target.value })} />
          </label>
          <label className="field">
            Имя
            <input className="inp" required value={form.name} onChange={(e) => set({ name: e.target.value })} />
          </label>
          <label className="field">
            Отчество
            <input className="inp" value={form.middlename} onChange={(e) => set({ middlename: e.target.value })} />
          </label>
          <DateField label="Дата рождения" value={form.date_of_birth} onChange={(v) => set({ date_of_birth: v })} />
        </div>
        <div className="field">
          Пол
          <div className="seg" role="radiogroup" aria-label="Пол">
            {(
              [
                ["female", "Женский"],
                ["male", "Мужской"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={form.gender === value}
                className={form.gender === value ? "on" : ""}
                onClick={() => set({ gender: value })}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {duplicates.length > 0 && (
          <div className="note" role="alert" aria-label="Похожие люди">
            <b>Похожие люди уже есть в базе</b> — проверьте, не тот же ли это человек:
            <ul>
              {duplicates.map((c) => (
                <li key={c.person_id}>
                  {c.surname} {c.name} {c.middlename} · {formatDate(c.date_of_birth)}
                  {c.is_athlete ? " · спортсмен" : ""}
                </li>
              ))}
            </ul>
            <button type="button" className="btn" disabled={busy} onClick={forceCreate}>
              Это другой человек — создать
            </button>
          </div>
        )}
        {similar.length > 0 && (
          <div className="note" role="status">
            <b>Похожие карточки уже есть</b> — проверьте, не тот же ли это человек:
            <div className="similar" style={{ marginTop: 8 }}>
              {similar.map((s) => (
                <button key={s.id} type="button" onClick={() => onOpen?.(s.id)}>
                  <span>
                    {s.name} · {formatDate(s.date_of_birth)}
                    {s.same_birth && " · та же дата рождения"}
                  </span>
                  <span className="muted">{s.is_member ? "в составе" : s.club}</span>
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="grid2">
          <div className="field">
            Разряд
            <Select
              label="Разряд"
              value={form.rank ?? ""}
              onChange={(v) => set({ rank: v })}
              options={[{ value: "", label: "Без разряда" }, ...(options?.ranks ?? [])]}
              searchable={false}
            />
          </div>
          <div className="field">
            Первый сезон
            <Select
              label="Первый сезон"
              value={form.first_season || "unknown"}
              onChange={(v) => set({ first_season: v === "unknown" ? "" : v })}
              options={options?.first_seasons ?? [{ value: "unknown", label: "Не указан" }]}
            />
          </div>
        </div>
        <div className="field">
          Тренировочные группы
          <div className="tags">
            {(form.group_ids ?? []).map((id) => (
              <button
                key={id}
                type="button"
                className="tag"
                aria-label={`Убрать из группы ${options?.groups.find((g) => g.id === id)?.name ?? id}`}
                onClick={() => set({ group_ids: form.group_ids?.filter((g) => g !== id) })}
              >
                {options?.groups.find((g) => g.id === id)?.name ?? id} ×
              </button>
            ))}
          </div>
          {groupOptions.length > 0 && (
            <Select
              label="Добавить в группу"
              placeholder="Добавить в группу"
              value=""
              onChange={(v) => set({ group_ids: [...(form.group_ids ?? []), Number(v)] })}
              options={groupOptions.map((g) => ({ value: String(g.id), label: g.name }))}
            />
          )}
        </div>
        {error && (
          <div className="err" role="alert">
            {error}
          </div>
        )}
      </form>
    </Modal>
  );
}

// --- Документ ----------------------------------------------------------------------------------------------

export type DocTarget = { type: string; linkId?: number | null; mode: "upload" | "edit" };

export function DocumentDialog({
  card,
  target,
  onClose,
  onSaved,
}: {
  card: AthleteCard;
  target: DocTarget;
  onClose: () => void;
  onSaved: (card: AthleteCard, undo?: () => Promise<unknown>) => void;
}) {
  const { api } = useManage();
  const options = useOptions();
  const link = card.documents.find((d) => d.id === target.linkId);
  const [docType, setDocType] = useState(target.type);
  const [file, setFile] = useState<File | null>(null);
  const [validUntil, setValidUntil] = useState<string | null>(target.mode === "edit" ? (link?.valid_until ?? null) : null);
  const [issuedAt, setIssuedAt] = useState<string | null>(target.mode === "edit" ? (link?.issued_at ?? null) : null);
  const [comment, setComment] = useState(target.mode === "edit" ? (link?.comment ?? "") : "");
  const [paper, setPaper] = useState(target.mode === "edit" ? Boolean(link?.paper_original) : false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const typeInfo = options?.doc_types.find((t) => t.value === docType);
  const dated = typeInfo?.dated ?? (docType === "medical_certificate" || docType === "insurance");
  const maxMb = options?.max_document_mb ?? 20;
  const label = typeInfo?.label ?? card.season_documents.find((d) => d.type === docType)?.label ?? "Документ";

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (target.mode === "upload" && !file && !paper) {
      setError("Приложите файл или отметьте «бумажный оригинал у клуба».");
      return;
    }
    if (file && file.size > maxMb * 1024 * 1024) {
      setError(`Файл больше ${maxMb} МБ.`);
      return;
    }
    setBusy(true);
    try {
      if (target.mode === "edit" && link) {
        const result = await api.updateDocument(link.id, {
          valid_until: dated ? validUntil : null,
          issued_at: issuedAt,
          comment,
          paper_original: paper,
        });
        const before = result.before;
        onSaved(result.card, Object.keys(before).length ? () => api.updateDocument(link.id, before) : undefined);
      } else {
        const form = new FormData();
        form.append("doc_type", docType);
        if (file) form.append("file", file);
        if (dated && validUntil) form.append("valid_until", validUntil);
        if (issuedAt) form.append("issued_at", issuedAt);
        if (comment) form.append("comment", comment);
        form.append("paper_original", paper ? "true" : "false");
        onSaved(await api.uploadDocument(card.id, form));
      }
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const replacing = target.mode === "upload" && card.season_documents.some((d) => d.type === docType && d.link_id);
  return (
    <Modal
      title={target.mode === "edit" ? `${label}: изменить` : replacing ? `${label}: заменить` : `${label}: загрузить`}
      onClose={onClose}
      footer={<Actions busy={busy} onCancel={onClose} submit={target.mode === "edit" ? "Сохранить" : "Загрузить"} />}
    >
      <form id="manage-form" onSubmit={submit} style={{ display: "contents" }}>
        {target.mode === "upload" && !target.type && (
          <div className="field">
            Тип документа
            <Select
              label="Тип документа"
              value={docType}
              onChange={setDocType}
              options={(options?.doc_types ?? []).map((t) => ({ value: t.value, label: t.label }))}
            />
          </div>
        )}
        {target.mode === "upload" && (
          <label className="drop">
            <b>{file ? file.name : "Выберите файл"}</b>
            <span>PDF, JPG, PNG или HEIC, до {maxMb} МБ</span>
            <input
              type="file"
              aria-label="Файл документа"
              accept=".pdf,.jpg,.jpeg,.png,.heic,.heif,application/pdf,image/jpeg,image/png,image/heic"
              style={{ position: "absolute", width: 1, height: 1, opacity: 0 }}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
        )}
        {replacing && <div className="note">Прежний документ уйдёт в историю.</div>}
        <div className="grid2">
          {dated && (
            <DateField label="Действует до" value={validUntil} onChange={setValidUntil} hint="Можно оставить пустым — «срок не указан»" />
          )}
          <DateField label="Дата выдачи" value={issuedAt} onChange={setIssuedAt} />
        </div>
        <label className="chk">
          <input type="checkbox" checked={paper} onChange={(e) => setPaper(e.target.checked)} />
          Бумажный оригинал у клуба
        </label>
        <label className="field">
          Комментарий
          <textarea className="inp" maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} />
        </label>
        {error && (
          <div className="err" role="alert">
            {error}
          </div>
        )}
      </form>
    </Modal>
  );
}

// --- Период в клубе ----------------------------------------------------------------------------------------

export function PeriodDialog({
  card,
  periodId,
  onClose,
  onSaved,
}: {
  card: AthleteCard;
  periodId?: number;
  onClose: () => void;
  onSaved: (card: AthleteCard, undo?: () => Promise<unknown>) => void;
}) {
  const { api } = useManage();
  const options = useOptions();
  const period = card.periods.find((p) => p.id === periodId);
  const [form, setForm] = useState<PeriodWrite>(() => ({
    club_id: period ? period.club_id : null,
    season_from: period?.season_from ?? "",
    season_to: period?.season_to ?? "",
    date_from: period?.date_from ?? null,
    date_to: period?.date_to ?? null,
    note: period?.note ?? "",
  }));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<PeriodWrite>) => setForm((f) => ({ ...f, ...patch }));
  const seasonOptions = useMemo(() => [{ value: "", label: "Не указан" }, ...(options?.seasons ?? [])], [options]);
  const clubOptions = useMemo(
    () => [{ value: "", label: "Без клуба" }, ...(options?.clubs ?? []).map((c) => ({ value: String(c.id), label: c.name }))],
    [options],
  );

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (period) {
        const result = await api.updatePeriod(period.id, form);
        onSaved(result.card, () => api.updatePeriod(period.id, result.before));
      } else {
        const before = new Set(card.periods.map((p) => p.id));
        const next = await api.addPeriod(card.id, form);
        const added = next.periods.find((p) => !before.has(p.id));
        onSaved(next, added ? () => api.deletePeriod(added.id) : undefined);
      }
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={period ? "Изменить период" : "Добавить период"}
      onClose={onClose}
      footer={<Actions busy={busy} onCancel={onClose} submit="Сохранить" />}
    >
      <form id="manage-form" onSubmit={submit} style={{ display: "contents" }}>
        <div className="field">
          Клуб
          <Select
            label="Клуб"
            value={form.club_id ? String(form.club_id) : ""}
            onChange={(v) => set({ club_id: v ? Number(v) : null })}
            options={clubOptions}
            searchable
          />
        </div>
        <div className="grid2">
          <div className="field">
            С сезона
            <Select label="С сезона" value={form.season_from ?? ""} onChange={(v) => set({ season_from: v })} options={seasonOptions} />
          </div>
          <div className="field">
            По сезон
            <Select
              label="По сезон"
              value={form.season_to ?? ""}
              onChange={(v) => set({ season_to: v })}
              options={[{ value: "", label: "Сейчас (период открыт)" }, ...seasonOptions.slice(1)]}
            />
          </div>
          <DateField label="Дата начала" value={form.date_from} onChange={(v) => set({ date_from: v })} hint="Если известна" />
          <DateField label="Дата окончания" value={form.date_to} onChange={(v) => set({ date_to: v })} />
        </div>
        <label className="field">
          Комментарий
          <input className="inp" maxLength={500} value={form.note} onChange={(e) => set({ note: e.target.value })} />
        </label>
        {error && (
          <div className="err" role="alert">
            {error}
          </div>
        )}
      </form>
    </Modal>
  );
}

// --- Объединение дублей ------------------------------------------------------------------------------------

const RELATION_LABELS: Record<string, string> = {
  documents: "документы",
  "school.athletedocument.athlete": "документы",
  club_memberships: "периоды в клубах",
  "school.clubmembership.athlete": "периоды в клубах",
};

export function MergeDialog({ card, onClose, onMerged }: { card: AthleteCard; onClose: () => void; onMerged: () => void }) {
  const { api } = useManage();
  const [candidates, setCandidates] = useState<SimilarAthlete[] | null>(null);
  const [drop, setDrop] = useState<SimilarAthlete | null>(null);
  const [preview, setPreview] = useState<MergeResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .similar({ surname: card.surname, name: card.name, date_of_birth: card.date_of_birth, exclude: card.id })
      .then(setCandidates)
      .catch(() => setCandidates([]));
  }, [api, card]);

  const choose = async (candidate: SimilarAthlete) => {
    setDrop(candidate);
    setError("");
    try {
      setPreview(await api.merge(card.id, candidate.id, true));
    } catch (err) {
      setError(errorText(err));
    }
  };

  const apply = async () => {
    if (!drop) return;
    setBusy(true);
    try {
      await api.merge(card.id, drop.id, false);
      onMerged();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const moved = preview ? Object.entries(preview.moved).filter(([, n]) => n > 0) : [];
  return (
    <Modal
      title="Объединить карточки"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" disabled={!preview || busy} onClick={apply}>
            {busy ? "Объединяем…" : "Объединить"}
          </button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        Остаётся карточка <b>{card.surname} {card.name}</b> ({formatDate(card.date_of_birth)}). Документы, периоды, группы
        и семьи второй карточки переносятся в неё, вторая удаляется. Отменить объединение нельзя.
      </p>
      {candidates === null && <div className="loading">Ищем похожие…</div>}
      {candidates?.length === 0 && <p className="muted">Похожих карточек не нашли.</p>}
      <div className="similar">
        {candidates?.map((c) => (
          <button key={c.id} type="button" aria-pressed={drop?.id === c.id} onClick={() => choose(c)} style={drop?.id === c.id ? { borderColor: "var(--brand)" } : undefined}>
            <span>
              {c.name} · {formatDate(c.date_of_birth)}
            </span>
            <span className="muted">{c.is_member ? "в составе" : c.club}</span>
          </button>
        ))}
      </div>
      {preview && (
        <div className="note" role="status">
          Перенесётся: {moved.length ? moved.map(([k, n]) => `${RELATION_LABELS[k] ?? k} — ${n}`).join(", ") : "связей нет"}.
        </div>
      )}
      {error && (
        <div className="err" role="alert">
          {error}
        </div>
      )}
    </Modal>
  );
}
