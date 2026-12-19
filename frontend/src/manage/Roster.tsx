import { useCallback, useEffect, useMemo, useState } from "react";
import { cached, remember } from "./cache";
import { useNavigate, useParams } from "react-router";
import type { DocCell, Roster, RosterRow } from "./api";
import { AthleteDrawer } from "./AthleteCard";
import { AthleteForm } from "./Dialogs";
import { formatDate, initials, STATUS_CLASS, useManage } from "./context";
import { Icon } from "../shared/icons";
import { matches } from "./filters";
import { Select } from "./Select";

const FILTERS = [
  { value: "", label: "Все спортсмены" },
  { value: "attention", label: "Требуют внимания" },
  { value: "medical_certificate", label: "Справка: проблема" },
  { value: "insurance", label: "Страховка: проблема" },
  { value: "no_file", label: "Отмечено, файла нет" },
  { value: "duplicate", label: "Две карточки" },
];
export function RosterPage() {
  const { api, season, readOnly, toast } = useManage();
  const [data, setData] = useState<Roster | null>(() => cached<Roster>(api, `roster:${season}`));
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState("");
  const [filter, setFilter] = useState("");
  const [docTab, setDocTab] = useState(false);
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  const { id } = useParams();

  const load = useCallback(() => {
    api
      .roster(season)
      .then((r) => {
        setData(remember(api, `roster:${season}`, r));
        setError("");
      })
      .catch(() => setError("Не удалось загрузить состав"));
  }, [api, season]);

  useEffect(load, [load]);

  const rows = useMemo(
    () => (data ? data.rows.filter((r) => matches(r, query, group, filter)) : []),
    [data, query, group, filter],
  );
  const groups = useMemo(() => {
    const out = new Map<string, RosterRow[]>();
    for (const row of rows) out.set(row.age_group, [...(out.get(row.age_group) ?? []), row]);
    return [...out.entries()].sort(([a], [b]) => b.localeCompare(a));
  }, [rows]);
  const groupOptions = useMemo(
    () => [
      { value: "", label: "Все возрастные группы" },
      ...[...new Set((data?.rows ?? []).map((r) => r.age_group))].sort().reverse().map((g) => ({ value: g, label: g })),
    ],
    [data],
  );

  if (error) return <div className="err" role="alert">{error}</div>;
  if (!data) return <div className="loading">Загрузка состава…</div>;

  const open = (athleteId: number, documents = false) => {
    setDocTab(documents);
    navigate(`/athletes/${athleteId}`);
  };

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <h1 style={{ margin: 0 }}>Состав {data.season_label}</h1>
        {!readOnly && (
          <button type="button" className="btn pri" onClick={() => setCreating(true)}>
            <Icon name="plus" />
            Добавить спортсмена
          </button>
        )}
      </div>
      <Summary data={data} onFilter={setFilter} />
      <div className="tools">
        <label className="search">
          <Icon name="search" />
          <input aria-label="Поиск по фамилии" placeholder="Фамилия или имя" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <Select label="Возрастная группа" options={groupOptions} value={group} onChange={setGroup} searchable={false} />
        <Select label="Фильтр" options={FILTERS} value={filter} onChange={setFilter} searchable={false} />
      </div>
      <div className="wrap">
        <table className="reg">
          <thead>
            <tr>
              <th>Спортсмен</th>
              {data.summary.documents.map((d) => (
                <th key={d.type}>{d.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {groups.map(([name, list]) => (
              <Group key={name} name={name} rows={list} onOpen={open} />
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <div className="empty">Никого не нашли</div>}
      </div>
      {id && (
        <AthleteDrawer
          key={id}
          athleteId={Number(id)}
          documentsFirst={docTab}
          onClose={() => navigate("/")}
          onChanged={load}
        />
      )}
      {creating && (
        <AthleteForm
          onClose={() => setCreating(false)}
          onOpen={(athleteId) => {
            setCreating(false);
            open(athleteId);
          }}
          onSaved={(card) => {
            setCreating(false);
            load();
            toast("Спортсмен добавлен в состав");
            open(card.id);
          }}
        />
      )}
    </>
  );
}

function Summary({ data, onFilter }: { data: Roster; onFilter: (f: string) => void }) {
  const docs = data.summary.documents;
  return (
    <div className="kpis">
      <button type="button" className="kpi" style={{ textAlign: "left", cursor: "pointer" }} onClick={() => onFilter("attention")}>
        <h3>Требуют внимания</h3>
        <div className="big">
          {data.summary.attention} <small>из {data.summary.total}</small>
        </div>
        {data.summary.no_file > 0 && <div className="legend">отмечено без файла — {data.summary.no_file}</div>}
      </button>
      {docs.map((d) => {
        const total = d.ok + d.expiring + d.expired + d.missing + d.no_date || 1;
        return (
          <div className="kpi" key={d.type}>
            <h3>{d.label}</h3>
            <div className="big">
              {d.ok} <small>в порядке</small>
            </div>
            <div className="bar" aria-hidden="true">
              <span style={{ width: `${(d.ok / total) * 100}%`, background: "var(--ok)" }} />
              <span style={{ width: `${((d.expiring + d.no_date) / total) * 100}%`, background: "var(--warn)" }} />
              <span style={{ width: `${(d.expired / total) * 100}%`, background: "var(--bad)" }} />
              <span style={{ width: `${(d.missing / total) * 100}%`, background: "var(--line)" }} />
            </div>
            <div className="legend">
              {d.expiring > 0 && <span>истекает {d.expiring}</span>}
              {d.no_date > 0 && <span>без срока {d.no_date}</span>}
              {d.expired > 0 && <span>истёк {d.expired}</span>}
              {d.missing > 0 && <span>нет {d.missing}</span>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Group({ name, rows, onOpen }: { name: string; rows: RosterRow[]; onOpen: (id: number, docs?: boolean) => void }) {
  return (
    <>
      <tr className="grp">
        <td colSpan={5}>
          {name} · {rows.length}
        </td>
      </tr>
      {rows.map((row) => (
        <tr
          key={row.id}
          data-r={row.id}
          tabIndex={0}
          onClick={() => onOpen(row.id)}
          onKeyDown={(e) => e.key === "Enter" && onOpen(row.id)}
        >
          <td>
            <div className="ath">
              <span className="av">
                {row.photo_url ? <img src={row.photo_url} alt="" /> : initials(row.surname, row.name)}
              </span>
              <div>
                <b>
                  {row.surname} {row.name}
                </b>
                <small>{formatDate(row.date_of_birth)}</small>
                <div className="tags">
                  {row.groups.map((g) => (
                    <span className="tag" key={g}>
                      {g}
                    </span>
                  ))}
                  {row.duplicate && <span className="tag warn">две карточки</span>}
                </div>
              </div>
            </div>
          </td>
          {row.documents.map((d) => (
            <td key={d.type}>
              <DocCellView cell={d} onClick={() => onOpen(row.id, true)} />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

export function DocCellView({ cell, onClick }: { cell: DocCell; onClick?: () => void }) {
  return (
    <div className="cell">
      <button
        type="button"
        className={`pill ${STATUS_CLASS[cell.status] ?? "none"}`}
        onClick={(e) => {
          e.stopPropagation();
          onClick?.();
        }}
        aria-label={`${cell.label}: ${cell.text}`}
      >
        {cell.text}
      </button>
      {cell.link_id && (
        <span className={`file ${cell.has_file ? "" : "miss"}`} title={cell.has_file ? "Файл есть" : "Файла нет"}>
          <Icon name={cell.has_file ? "clip" : "noclip"} title={cell.has_file ? "Файл есть" : "Файла нет"} />
        </span>
      )}
    </div>
  );
}
