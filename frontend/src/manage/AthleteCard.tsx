import { useEffect, useState } from "react";
import type { AthleteCard } from "./api";
import { formatDate, initials, STATUS_CLASS, useManage } from "./context";
import { Icon } from "./icons";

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
  const { api } = useManage();
  const [card, setCard] = useState<AthleteCard | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>(documentsFirst ? "documents" : "main");

  useEffect(() => {
    api
      .athlete(athleteId)
      .then(setCard)
      .catch(() => setError("Карточка не найдена"));
  }, [api, athleteId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  void onChanged;
  return (
    <>
      <div className="scrim on" onClick={onClose} />
      <aside className="open" role="dialog" aria-modal="true" aria-label="Карточка спортсмена">
        {error && <div className="db"><div className="err">{error}</div></div>}
        {!card && !error && <div className="loading">Загрузка…</div>}
        {card && (
          <>
            <div className="dh">
              <span className="photo" aria-hidden="true">
                {card.photo_url ? <img src={card.photo_url} alt="" /> : initials(card.surname, card.name)}
              </span>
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
              {tab === "main" && <MainTab card={card} />}
              {tab === "documents" && <DocumentsTab card={card} />}
              {tab === "clubs" && <ClubsTab card={card} />}
              {tab === "journal" && <JournalTab card={card} />}
            </div>
          </>
        )}
      </aside>
    </>
  );
}

function MainTab({ card }: { card: AthleteCard }) {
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
      <span>Представители</span>
      <span>
        {card.representatives.length === 0 && "—"}
        {card.representatives.map((r) => (
          <span key={r.name} style={{ display: "block" }}>
            {r.name} <span className="muted">· {r.relation}{r.has_telegram ? " · Telegram" : ""}</span>
          </span>
        ))}
      </span>
    </div>
  );
}

function DocumentsTab({ card }: { card: AthleteCard }) {
  return (
    <>
      {card.season_documents.map((d) => (
        <div className="doc" key={d.type}>
          <Icon name={d.has_file ? "file" : "noclip"} />
          <div className="t">
            <b>{d.label}</b>
            <small>{d.paper_original && !d.has_file ? "бумажный оригинал у клуба" : d.has_file ? "файл есть" : ""}</small>
          </div>
          <span className={`pill ${STATUS_CLASS[d.status] ?? "none"}`}>{d.text}</span>
        </div>
      ))}
      {card.documents.some((d) => !d.is_actual) && (
        <>
          <h3 style={{ fontSize: 14, margin: "16px 0 4px" }} className="muted">История</h3>
          {card.documents
            .filter((d) => !d.is_actual)
            .map((d) => (
              <div className="doc" key={d.id}>
                <Icon name="clock" />
                <div className="t">
                  {d.label}
                  <small>
                    {d.file_name || "без файла"} · добавлен {formatDate(d.created_at)}
                    {d.valid_until ? ` · до ${formatDate(d.valid_until)}` : ""}
                  </small>
                </div>
              </div>
            ))}
        </>
      )}
    </>
  );
}

function ClubsTab({ card }: { card: AthleteCard }) {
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
