import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import type { GroupTable, TableRow } from "../api/client";
import { useLive } from "../live/context";
import { formatGap, isOut, rankValue, runText } from "../live/format";
import { GroupTabs } from "../live/GroupTabs";
import { Header } from "../live/Header";
import { Place, PlaceChange } from "../live/Place";
import { useGroupTable } from "../live/useGroup";

type Mode = "total" | "gap";
type View = "now" | "run1";

/** Экран 7 «Полная таблица»: места, заезды, итог или отставание; ждущие и сошедшие — отдельными блоками. */
export function TablePage() {
  const { event } = useLive();
  const navigate = useNavigate();
  const groupId = Number(useParams().groupId);
  const group = event.groups.find((g) => g.id === groupId);
  const table = useGroupTable(group ? groupId : null);
  const [mode, setMode] = useState<Mode>("total");
  const [view, setView] = useState<View>("now");

  if (!group) {
    return (
      <main className="page">
        <Header back=".." compact />
        <p className="muted">Группа не найдена.</p>
      </main>
    );
  }
  const data: GroupTable | null = table.data;
  const afterRun1 = data?.after_run1 ?? [];
  const rows = view === "run1" && afterRun1.length ? afterRun1 : (data?.rows ?? []);
  const twoRuns = !group.single_run;

  return (
    <main className="page page-wide">
      <Header back={`..?g=${group.id}`} compact />
      <GroupTabs groups={event.groups} selectedId={group.id} onSelect={(id) => navigate(`../table/${id}`)} />
      {afterRun1.length > 0 && (
        <div className="seg" role="tablist" aria-label="Таблица">
          <button type="button" role="tab" aria-selected={view === "now"} onClick={() => setView("now")}>
            Сейчас
          </button>
          <button type="button" role="tab" aria-selected={view === "run1"} onClick={() => setView("run1")}>
            После 1-го заезда
          </button>
        </div>
      )}
      {!data ? (
        <p className="muted" role="status">
          Таблица загружается…
        </p>
      ) : rows.length === 0 ? (
        <p className="muted">Участников пока нет.</p>
      ) : (
        <table className={twoRuns ? "grid grid-2" : "grid grid-1"}>
          <thead>
            <tr>
              <th className="c-place">М</th>
              <th className="c-name">Участник</th>
              <th className="c-time">{twoRuns ? "1 з." : "Время"}</th>
              {twoRuns && view === "now" && <th className="c-time">2 з.</th>}
              <th className="c-time">
                <button
                  type="button"
                  className="toggle"
                  onClick={() => setMode(mode === "total" ? "gap" : "total")}
                  aria-label={mode === "total" ? "Показать отставание" : "Показать итог"}
                >
                  {mode === "total" ? (twoRuns && view === "now" ? "Сумма" : "Итог") : "Отст."} ⇄
                </button>
              </th>
            </tr>
          </thead>
          <tbody>
            {sections(rows).map((section) => [
              section.title ? (
                <tr key={`s-${section.title}`} className="sep">
                  <td colSpan={twoRuns && view === "now" ? 5 : 4}>{section.title}</td>
                </tr>
              ) : null,
              ...section.rows.map((row) => (
                <Row key={row.start_number} row={row} twoRuns={twoRuns && view === "now"} mode={mode} />
              )),
            ])}
          </tbody>
        </table>
      )}
      <p className="legend muted">
        <span className="best">●</span> лучшее время заезда
        {twoRuns && (
          <>
            {" · "}
            <span className="delta delta-up">▲</span>
            <span className="delta delta-down">▼</span> места после 2-го заезда
          </>
        )}
      </p>
    </main>
  );
}

function sections(rows: TableRow[]): { title: string; rows: TableRow[] }[] {
  const ranked = rows.filter((r) => !r.waiting && !isOut(rankValue(r)));
  const out = rows.filter((r) => !r.waiting && isOut(rankValue(r)));
  const waiting = rows.filter((r) => r.waiting);
  return [
    { title: "", rows: ranked },
    { title: `Ждут старта · ${waiting.length}`, rows: waiting },
    { title: `Не финишировали · ${out.length}`, rows: out },
  ].filter((s) => s.rows.length > 0);
}

function Row({ row, twoRuns, mode }: { row: TableRow; twoRuns: boolean; mode: Mode }) {
  const value = rankValue(row);
  const classes = ["row", row.highlight && "row-team", row.waiting && "row-wait"].filter(Boolean).join(" ");
  return (
    <tr className={classes}>
      <td className="c-place">
        {!row.waiting && !isOut(value) && <Place value={row.place} />}
        {twoRuns && <PlaceChange value={row.place_change} />}
      </td>
      <td className="c-name">
        <span className="name">
          {row.full_name}
          {row.note && <span className="note"> · {row.note}</span>}
        </span>
        <span className="club">
          <span className="mono">№{row.start_number}</span> · {row.club}
          {row.birth_year ? ` · ${row.birth_year}` : ""}
        </span>
      </td>
      <td className={row.best_run1 ? "c-time mono best" : "c-time mono"}>{runText(row.run1)}</td>
      {twoRuns && <td className={row.best_run2 ? "c-time mono best" : "c-time mono"}>{runText(row.run2)}</td>}
      <td className="c-time mono strong">
        {row.waiting ? "" : mode === "gap" ? formatGap(row.gap_ms) || (isOut(value) ? runText(value) : "—") : runText(value)}
      </td>
    </tr>
  );
}
