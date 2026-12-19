/**
 * «Добавить спортсмена» в два шага (BL-64): ФИО и дата рождения → «Найдено в базе» — карточки организации,
 * спортсмены федераций (`ExternalAthlete`, старты) и протоколы трансляций школы. Из найденного: открыть
 * карточку, вернуть бывшего в состав или создать новую карточку с подставленными полями (спортсмен федерации
 * сохраняется связью карточки с ним).
 */
import { useState } from "react";
import { type AthleteCard, type AthleteSearch, type AthleteWrite, type FoundFederation } from "./api";
import { formatDate, useManage } from "./context";
import { AthleteForm } from "./Dialogs";
import { errorText } from "./hooks";
import { DateField, Modal } from "./Modal";

const STATUS: Record<string, string> = {
  member: "в составе",
  former: "бывший",
  external: "другой клуб",
  no_club: "без клуба",
};

type Query = { surname: string; name: string; date_of_birth: string | null };

export function AddAthleteDialog({
  onClose,
  onOpen,
  onSaved,
}: {
  onClose: () => void;
  onOpen: (id: number) => void;
  onSaved: (card: AthleteCard) => void;
}) {
  const { api, toast } = useManage();
  const [query, setQuery] = useState<Query>({ surname: "", name: "", date_of_birth: null });
  const [found, setFound] = useState<AthleteSearch | null>(null);
  const [initial, setInitial] = useState<Partial<AthleteWrite> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (initial) {
    return <AthleteForm initial={initial} onClose={onClose} onOpen={onOpen} onSaved={onSaved} />;
  }

  const base: Partial<AthleteWrite> = {
    surname: query.surname.trim(),
    name: query.name.trim(),
    date_of_birth: query.date_of_birth,
  };
  const fromFederation = (f: FoundFederation) =>
    setInitial({ ...base, gender: (f.gender || undefined) as AthleteWrite["gender"], external_athlete_id: f.id });

  const find = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      setFound(await api.searchAthletes(base as { surname: string }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const giveBack = async (id: number) => {
    setBusy(true);
    try {
      await api.returnToClub(id);
      toast("Спортсмен возвращён в состав");
      onOpen(id);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const nothing = found && !found.cards.length && !found.federation.length && !found.live.length;
  return (
    <Modal
      title="Новый спортсмен"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          {found ? (
            <button type="button" className="btn pri" onClick={() => setInitial(base)}>
              Создать карточку
            </button>
          ) : (
            <button type="submit" className="btn pri" disabled={busy} form="manage-search">
              {busy ? "Ищем…" : "Найти"}
            </button>
          )}
        </>
      }
    >
      <form id="manage-search" onSubmit={find} style={{ display: "contents" }}>
        <div className="grid2">
          <label className="field">
            Фамилия
            <input
              className="inp"
              required
              minLength={2}
              value={query.surname}
              onChange={(e) => {
                setQuery({ ...query, surname: e.target.value });
                setFound(null);
              }}
            />
          </label>
          <label className="field">
            Имя
            <input
              className="inp"
              value={query.name}
              onChange={(e) => {
                setQuery({ ...query, name: e.target.value });
                setFound(null);
              }}
            />
          </label>
          <DateField
            label="Дата рождения"
            value={query.date_of_birth}
            onChange={(v) => {
              setQuery({ ...query, date_of_birth: v });
              setFound(null);
            }}
          />
        </div>
      </form>
      {found && (
        <div role="region" aria-label="Найдено в базе">
          <h3>Найдено в базе</h3>
          {nothing && <div className="muted">Ничего не нашли — создайте новую карточку.</div>}
          {found.cards.length > 0 && (
            <div className="field">
              Карточки
              <div className="similar">
                {found.cards.map((c) => (
                  <div key={c.id} className="row" style={{ justifyContent: "space-between", gap: 8 }}>
                    <span>
                      {c.name} · {formatDate(c.date_of_birth)}
                      {c.same_birth && " · та же дата рождения"}
                      <span className="muted"> · {STATUS[c.status]}{c.club && c.status !== "member" ? `, ${c.club}` : ""}</span>
                    </span>
                    <span className="row" style={{ gap: 6 }}>
                      {c.status === "former" && (
                        <button type="button" className="btn" disabled={busy} onClick={() => giveBack(c.id)}>
                          Вернуть в состав
                        </button>
                      )}
                      <button type="button" className="btn" onClick={() => onOpen(c.id)}>
                        Открыть
                      </button>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
          {found.federation.length > 0 && (
            <div className="field">
              Федерации
              <div className="similar">
                {found.federation.map((f) => (
                  <div key={f.id} className="row" style={{ justifyContent: "space-between", gap: 8 }}>
                    <span>
                      {f.full_name}
                      {f.birth_year ? ` · ${f.birth_year}` : ""}
                      <span className="muted">
                        {" "}
                        · {[f.source, f.team, f.region].filter(Boolean).join(", ")} · стартов: {f.starts}
                        {f.last_start ? `, последний ${formatDate(f.last_start)}` : ""}
                      </span>
                      {/^https?:\/\//.test(f.profile_url) && (
                        <>
                          {" "}
                          <a href={f.profile_url} target="_blank" rel="noreferrer noopener">
                            профиль
                          </a>
                        </>
                      )}
                    </span>
                    {f.linked_athlete_ids.length > 0 ? (
                      <button type="button" className="btn" onClick={() => onOpen(f.linked_athlete_ids[0] ?? 0)}>
                        Открыть карточку
                      </button>
                    ) : (
                      <button type="button" className="btn" onClick={() => fromFederation(f)}>
                        Создать карточку
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
          {found.live.length > 0 && (
            <div className="field">
              Трансляции школы
              <div className="similar">
                {found.live.map((l, i) => (
                  <div key={`${l.event_id}-${i}`}>
                    {l.full_name}
                    {l.birth_year ? ` · ${l.birth_year}` : ""}
                    <span className="muted">
                      {" "}
                      · {l.event}, {l.date}
                      {l.group ? ` · ${l.group}` : ""}
                      {l.club ? ` · ${l.club}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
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
