/**
 * «Люди» (BL-79): готовы к Кабинету, кандидаты федерации, подсказки, дубли. В карточке спортсмена — «Почему не видит»
 * и кандидаты федерации (BL-77).
 *
 * Решение владельца 4: совпадение по Telegram-нику, телефону или ФИО — только подсказка. «Это он» связывает участника
 * чата с человеком, но доступ к Кабинету не выдаёт: для этого — «Пригласить» или «Дать доступ».
 */
import { useCallback, useEffect, useState } from "react";
import type {
  AthleteCard,
  Duplicates,
  ExternalCandidate,
  FederationCandidateRow,
  Hint,
  PeopleMergeResult,
  ReadyInvitation,
  ReadyRow,
  Visibility,
} from "./api";
import { formatDate, useManage } from "./context";
import { errorText } from "./hooks";
import { Icon } from "../shared/icons";
import { Modal } from "./Modal";

type Tab = "ready" | "federation" | "hints" | "duplicates";
const TABS: [Tab, string][] = [
  ["ready", "Готовы к Кабинету"],
  ["federation", "Кандидаты федерации"],
  ["hints", "Подсказки"],
  ["duplicates", "Дубли"],
];

export function PeoplePage() {
  const [tab, setTab] = useState<Tab>("ready");
  return (
    <>
      <h1>Люди</h1>
      <div className="tabs" role="tablist" aria-label="Люди">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "ready" && <ReadyTab />}
      {tab === "federation" && <FederationTab />}
      {tab === "hints" && <HintsTab />}
      {tab === "duplicates" && <DuplicatesTab />}
    </>
  );
}

function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    load()
      .then(setData)
      .catch((e) => setError(errorText(e)));
  }, [load]);
  useEffect(reload, [reload]);
  return { data, error, reload };
}

function Loading({ error }: { error: string }) {
  return error ? <div className="err" role="alert">{error}</div> : <div className="loading">Загрузка…</div>;
}

// --- Готовы к Кабинету -------------------------------------------------------------------------------------------

function InvitationDialog({ invitation, onClose }: { invitation: ReadyInvitation; onClose: () => void }) {
  const { toast } = useManage();
  return (
    <Modal
      title={`Приглашение: ${invitation.person}`}
      onClose={onClose}
      footer={
        <button type="button" className="btn pri" onClick={onClose}>
          Готово
        </button>
      }
    >
      <p className="muted" style={{ margin: 0 }}>
        Ссылка показывается один раз. По ней представитель откроет бот и получит доступ к Кабинету.
      </p>
      <code style={{ wordBreak: "break-all" }}>{invitation.link}</code>
      <div className="row-acts">
        <button
          type="button"
          className="btn sm"
          onClick={() => {
            void navigator.clipboard?.writeText(invitation.link);
            toast("Ссылка скопирована");
          }}
        >
          <Icon name="link" />
          Скопировать
        </button>
        {invitation.whatsapp && (
          <a className="btn sm" href={invitation.whatsapp} target="_blank" rel="noreferrer noopener">
            Открыть WhatsApp
          </a>
        )}
      </div>
    </Modal>
  );
}

function ReadyTab() {
  const { api, toast } = useManage();
  const load = useCallback(() => api.ready(), [api]);
  const { data, error, reload } = useLoad<ReadyRow[]>(load);
  const [invitation, setInvitation] = useState<ReadyInvitation | null>(null);
  const [busy, setBusy] = useState(0);
  const invite = async (row: ReadyRow) => {
    setBusy(row.person_id);
    try {
      setInvitation(await api.inviteReady(row.person_id));
      reload();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(0);
    }
  };
  if (!data) return <Loading error={error} />;
  return (
    <>
      <p className="muted">
        Представители спортсменов клуба с Telegram или телефоном, у которых ещё нет учётной записи. Приглашение — ссылка
        на этого человека: скопировать или отправить в WhatsApp.
      </p>
      {data.length === 0 && <div className="empty">Все, кого можно пригласить, уже приглашены</div>}
      <div className="cards">
        {data.map((row) => (
          <div className="card" key={row.person_id}>
            <div className="t">
              <b>{row.name}</b> <span className="muted">· {row.relation}</span>
              <small style={{ display: "block" }}>{row.children.map((c) => c.name).join(", ")}</small>
              <small className="muted" style={{ display: "block" }}>
                {[row.has_telegram_id && "Telegram", row.has_phone && "телефон", row.in_whatsapp && "в чате WhatsApp"]
                  .filter(Boolean)
                  .join(" · ")}
                {" · "}
                {row.status_label}
              </small>
            </div>
            <div className="row-acts">
              <button type="button" className="btn sm pri" disabled={busy === row.person_id} aria-label={`Пригласить: ${row.name}`} onClick={() => invite(row)}>
                Пригласить
              </button>
            </div>
          </div>
        ))}
      </div>
      {invitation && <InvitationDialog invitation={invitation} onClose={() => setInvitation(null)} />}
    </>
  );
}

// --- Кандидаты федерации -----------------------------------------------------------------------------------------

function CandidateLine({ c, onLink, onReject, busy }: { c: ExternalCandidate; onLink: () => void; onReject: () => void; busy: boolean }) {
  return (
    <div className="past" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <span style={{ flex: 1, minWidth: 200 }}>
        {/^https?:\/\//.test(c.profile_url) ? (
          <a href={c.profile_url} target="_blank" rel="noreferrer noopener">
            {c.full_name}
          </a>
        ) : (
          c.full_name
        )}
        <span className="muted">
          {" "}
          · {c.source}
          {c.birth_year ? `, ${c.birth_year}` : ""}
          {c.team ? `, ${c.team}` : ""}
        </span>
        {c.exact && <span className="pill ok" style={{ marginLeft: 6 }}>точное совпадение</span>}
        <small className="muted" style={{ display: "block" }}>
          {c.score} · {c.reasons.join(", ")}
        </small>
      </span>
      <button type="button" className="btn sm pri" disabled={busy} aria-label={`Связать: ${c.full_name}`} onClick={onLink}>
        Связать
      </button>
      <button type="button" className="btn sm" disabled={busy} aria-label={`Не он: ${c.full_name}`} onClick={onReject}>
        Не он
      </button>
    </div>
  );
}

function ProtocolNames() {
  const { api, toast } = useManage();
  const [text, setText] = useState<string | null>(null);
  const [club, setClub] = useState("");
  useEffect(() => {
    api
      .clubSettings()
      .then((s) => {
        setClub(s.name);
        setText(s.protocol_names.join("\n"));
      })
      .catch(() => setText(null));
  }, [api]);
  if (text === null) return null;
  const save = async () => {
    try {
      const saved = await api.updateClubSettings(text.split("\n"));
      setText(saved.protocol_names.join("\n"));
      toast("Сохранено");
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <details style={{ margin: "8px 0 16px" }}>
      <summary>Название команды «{club}» в протоколах</summary>
      <label className="field">
        По одному варианту в строке. Спортсмен федерации из такой команды (или без команды) связывается автоматически,
        если совпадают ФИО, год и пол.
        <textarea className="inp" rows={3} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <button type="button" className="btn sm" onClick={save}>
        Сохранить
      </button>
    </details>
  );
}

function FederationTab() {
  const { api, toast } = useManage();
  const load = useCallback(() => api.federationCandidates(), [api]);
  const { data, error, reload } = useLoad<{ rows: FederationCandidateRow[] }>(load);
  const [busy, setBusy] = useState(0);
  const act = async (athleteId: number, fn: () => Promise<unknown>, text: string) => {
    setBusy(athleteId);
    try {
      await fn();
      toast(text);
      reload();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(0);
    }
  };
  return (
    <>
      <ProtocolNames />
      {!data ? (
        <Loading error={error} />
      ) : (
        <>
          <p className="muted">Спортсмены клуба без связи с федерацией и похожие спортсмены федераций. «Не он» больше не предлагается.</p>
          {data.rows.length === 0 && <div className="empty">Кандидатов нет</div>}
          <div className="cards">
            {data.rows.map((row) => (
              <div className="card" key={row.athlete_id} style={{ display: "block" }}>
                <b>{row.name}</b> <span className="muted">· {row.date_of_birth ? formatDate(row.date_of_birth) : "дата рождения не указана"}</span>
                {row.candidates.map((c) => (
                  <CandidateLine
                    key={c.external_athlete_id}
                    c={c}
                    busy={busy === row.athlete_id}
                    onLink={() => act(row.athlete_id, () => api.linkExternal(row.athlete_id, c.external_athlete_id), "Связано")}
                    onReject={() => act(row.athlete_id, () => api.rejectExternal(row.athlete_id, c.external_athlete_id), "Больше не предлагается")}
                  />
                ))}
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}

// --- Подсказки ---------------------------------------------------------------------------------------------------

const ACCEPT_LABEL: Record<string, string> = { telegram: "Это он", fed_rank: "Принять" };
const DISMISS_LABEL: Record<string, string> = { telegram: "Не он" };

function HintsTab() {
  const { api, toast } = useManage();
  const load = useCallback(() => api.hints(), [api]);
  const { data, error, reload } = useLoad<{ hints: Hint[] }>(load);
  const act = async (action: "accept" | "dismiss", hint: Hint) => {
    try {
      toast((await api.hintAction(action, hint)).detail);
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  if (!data) return <Loading error={error} />;
  return (
    <>
      <p className="muted">
        Совпадения по Telegram ID или нику участников чатов и данные федераций. «Это он» не выдаёт доступ к Кабинету.
      </p>
      {data.hints.length === 0 && <div className="empty">Подсказок нет</div>}
      <div className="cards">
        {data.hints.map((hint) => (
          <div className="card" key={`${hint.kind}-${hint.ref}-${hint.person_id}`}>
            <div className="t">
              <b>{hint.person}</b>
              <small style={{ display: "block" }}>{hint.title}</small>
              <small className="muted" style={{ display: "block" }}>{hint.detail}</small>
            </div>
            <div className="row-acts">
              {hint.can_accept && (
                <button type="button" className="btn sm pri" aria-label={`${ACCEPT_LABEL[hint.kind] ?? "Принять"}: ${hint.person}`} onClick={() => act("accept", hint)}>
                  {ACCEPT_LABEL[hint.kind] ?? "Принять"}
                </button>
              )}
              <button type="button" className="btn sm" aria-label={`${DISMISS_LABEL[hint.kind] ?? "Скрыть"}: ${hint.person}`} onClick={() => act("dismiss", hint)}>
                {DISMISS_LABEL[hint.kind] ?? "Скрыть"}
              </button>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

// --- Дубли -------------------------------------------------------------------------------------------------------

type MergeTarget = { people: Duplicates["namesakes"][number]["people"]; clusterId?: number };

function MergeDialog({ target, onClose, onDone }: { target: MergeTarget; onClose: () => void; onDone: () => void }) {
  const { api, toast } = useManage();
  const suggested = target.people.find((p) => p.suggested) ?? target.people.find((p) => p.date_of_birth) ?? target.people[0]!;
  const [keep, setKeep] = useState(suggested.person_id);
  const [preview, setPreview] = useState<PeopleMergeResult | null>(null);
  const [error, setError] = useState("");
  const drops = target.people.filter((p) => p.person_id !== keep);
  const run = async (dryRun: boolean) => {
    setError("");
    try {
      let last: PeopleMergeResult | null = null;
      for (const drop of drops) last = await api.mergePeople(keep, drop.person_id, dryRun, target.clusterId);
      if (dryRun) setPreview(last);
      else {
        toast("Объединено");
        onDone();
      }
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Modal
      title="Объединить карточки"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn" onClick={() => run(true)}>
            Проверить
          </button>
          <button type="button" className="btn pri" disabled={!preview} onClick={() => run(false)}>
            Объединить
          </button>
        </>
      }
    >
      <p className="muted" style={{ margin: 0 }}>Выберите, какую карточку оставить. Остальные перейдут в неё со всеми связями.</p>
      {target.people.map((p) => (
        <label key={p.person_id} className="field" style={{ flexDirection: "row", gap: 8 }}>
          <input type="radio" name="keep" checked={keep === p.person_id} onChange={() => { setKeep(p.person_id); setPreview(null); }} />
          {p.name} · {p.date_of_birth ? formatDate(p.date_of_birth) : "без даты"}
        </label>
      ))}
      {preview && (
        <div role="status">
          Перейдёт: {Object.values(preview.moved).reduce((a, b) => a + b, 0)}, отпадёт как повтор:{" "}
          {Object.values(preview.dropped).reduce((a, b) => a + b, 0)}
        </div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
    </Modal>
  );
}

function PeopleList({ people }: { people: MergeTarget["people"] }) {
  return (
    <>
      {people.map((p) => (
        <small key={p.person_id} style={{ display: "block" }}>
          {p.name} · {p.date_of_birth ? formatDate(p.date_of_birth) : "без даты"}
          {p.suggested && <span className="muted"> · предлагается оставить</span>}
        </small>
      ))}
    </>
  );
}

function DuplicatesTab() {
  const { api, toast } = useManage();
  const load = useCallback(() => api.duplicates(), [api]);
  const { data, error, reload } = useLoad<Duplicates>(load);
  const [merging, setMerging] = useState<MergeTarget | null>(null);
  const dismiss = async (body: { cluster_id?: number; person_ids?: number[] }) => {
    try {
      toast((await api.dismissDuplicates(body)).detail);
      reload();
    } catch (e) {
      toast(errorText(e));
    }
  };
  if (!data) return <Loading error={error} />;
  const empty = data.clusters.length === 0 && data.namesakes.length === 0;
  return (
    <>
      <p className="muted">Возможные дубли и однофамильцы без даты рождения. Перед объединением — проверка, что перейдёт.</p>
      {empty && <div className="empty">Дублей не найдено</div>}
      <div className="cards">
        {data.clusters.map((c) => (
          <div className="card" key={`c${c.id}`}>
            <div className="t">
              <b>Возможный дубль</b> <span className="muted">· уверенность {c.confidence}{c.reason ? ` · ${c.reason}` : ""}</span>
              <PeopleList people={c.people} />
            </div>
            <div className="row-acts">
              <button type="button" className="btn sm pri" onClick={() => setMerging({ people: c.people, clusterId: c.id })}>
                Объединить
              </button>
              <button type="button" className="btn sm" onClick={() => dismiss({ cluster_id: c.id })}>
                Разные люди
              </button>
            </div>
          </div>
        ))}
        {data.namesakes.map((g) => (
          <div className="card" key={`n${g.key}`}>
            <div className="t">
              <b>Однофамильцы</b> <span className="muted">· у кого-то нет даты рождения</span>
              <PeopleList people={g.people} />
            </div>
            <div className="row-acts">
              <button type="button" className="btn sm pri" onClick={() => setMerging({ people: g.people })}>
                Объединить
              </button>
              <button type="button" className="btn sm" onClick={() => dismiss({ person_ids: g.people.map((p) => p.person_id) })}>
                Разные люди
              </button>
            </div>
          </div>
        ))}
      </div>
      {merging && (
        <MergeDialog
          target={merging}
          onClose={() => setMerging(null)}
          onDone={() => {
            setMerging(null);
            reload();
          }}
        />
      )}
    </>
  );
}

// --- Карточка спортсмена: «Почему не видит» и федерации ---------------------------------------------------------

export function WhyNotVisible({ athleteId, onGiveAccess }: { athleteId: number; onGiveAccess?: (personId: number) => void }) {
  const { api, toast } = useManage();
  const [data, setData] = useState<Visibility | null>(null);
  const [open, setOpen] = useState(false);
  const [invitation, setInvitation] = useState<ReadyInvitation | null>(null);
  const show = () => {
    setOpen(true);
    api
      .athleteVisibility(athleteId)
      .then(setData)
      .catch((e) => toast(errorText(e)));
  };
  const invite = async (personId: number) => {
    try {
      setInvitation(await api.inviteReady(personId));
      show();
    } catch (e) {
      toast(errorText(e));
    }
  };
  if (!open)
    return (
      <button type="button" className="btn sm" style={{ marginTop: 12 }} onClick={show}>
        <Icon name="eye" />
        Почему не видит Кабинет?
      </button>
    );
  return (
    <section aria-label="Почему не видит" style={{ marginTop: 12 }}>
      <h3 style={{ fontSize: 14, margin: "8px 0 4px" }}>Почему не видит Кабинет</h3>
      {!data && <div className="loading">Загрузка…</div>}
      {data && data.representatives.length === 0 && <div className="muted">У спортсмена нет представителей в семье</div>}
      {data?.representatives.map((r) => (
        <div key={r.person_id} className="past" style={{ marginBottom: 6 }}>
          <b>{r.name}</b> <span className="muted">· {r.relation}</span>
          <ol style={{ margin: "4px 0", paddingLeft: 20 }}>
            {r.steps.map((s) => (
              <li key={s.key}>
                {s.ok ? "✓" : "✗"} {s.label}
                {s.detail && <span className="muted"> — {s.detail}</span>}
              </li>
            ))}
          </ol>
          {r.actions.includes("invite") && (
            <button type="button" className="btn sm" aria-label={`${r.name}: пригласить`} onClick={() => invite(r.person_id)}>
              Пригласить
            </button>
          )}
          {r.actions.includes("give_access") && onGiveAccess && (
            <button type="button" className="btn sm" style={{ marginLeft: 6 }} onClick={() => onGiveAccess(r.person_id)}>
              Дать доступ
            </button>
          )}
          {r.actions.includes("via_other") && (
            <small className="muted" style={{ display: "block" }}>Контактов нет — пригласите через второго представителя</small>
          )}
        </div>
      ))}
      {invitation && <InvitationDialog invitation={invitation} onClose={() => setInvitation(null)} />}
    </section>
  );
}

export function FederationLinks({ card, onCard }: { card: AthleteCard; onCard: (card: AthleteCard) => void }) {
  const { api, toast } = useManage();
  const [candidates, setCandidates] = useState<ExternalCandidate[] | null>(null);
  const [busy, setBusy] = useState(false);
  const loadCandidates = useCallback(() => {
    api
      .externalCandidates(card.id)
      .then((d) => setCandidates(d.candidates))
      .catch((e) => toast(errorText(e)));
  }, [api, card.id, toast]);
  const act = async (fn: () => Promise<AthleteCard>, text: string) => {
    setBusy(true);
    try {
      onCard(await fn());
      toast(text);
      loadCandidates();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label="Федерации" style={{ marginTop: 12 }}>
      {card.external.map((e) => (
        <div key={e.id} className="past">
          {e.full_name} <span className="muted">· {e.source}{e.auto ? " · связано автоматически" : ""}</span>{" "}
          <button type="button" className="btn sm" disabled={busy} aria-label={`Снять связь: ${e.full_name}`} onClick={() => act(() => api.rejectExternal(card.id, e.id), "Связь снята")}>
            Снять связь
          </button>
        </div>
      ))}
      {candidates === null ? (
        <button type="button" className="btn sm" onClick={loadCandidates}>
          <Icon name="search" />
          Кандидаты в федерациях
        </button>
      ) : (
        <>
          {candidates.length === 0 && <div className="muted">Кандидатов в федерациях нет</div>}
          {candidates.map((c) => (
            <CandidateLine
              key={c.external_athlete_id}
              c={c}
              busy={busy}
              onLink={() => act(() => api.linkExternal(card.id, c.external_athlete_id), "Связано")}
              onReject={() => act(() => api.rejectExternal(card.id, c.external_athlete_id), "Больше не предлагается")}
            />
          ))}
        </>
      )}
    </section>
  );
}
