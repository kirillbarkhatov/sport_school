import { useState } from "react";
import type { TableRow } from "../api/client";
import { FavStar, useFavorites } from "./favorites";
import { formatGap, isOut, rankValue, runText } from "./format";
import { Place, PlaceChange } from "./Place";

type Mode = "total" | "gap";

/** Таблица мест (экраны 7 и 3): М, участник, заезды, итог ⇄ отставание; ждущие и сошедшие — блоками. */
export function ResultTable({ rows, twoRuns, totalLabel }: { rows: TableRow[]; twoRuns: boolean; totalLabel?: string }) {
  const [mode, setMode] = useState<Mode>("total");
  return (
    <table className={twoRuns ? "grid grid-2" : "grid grid-1"}>
      <thead>
        <tr>
          <th className="c-place">М</th>
          <th className="c-name">Участник</th>
          <th className="c-time">{twoRuns ? "1 з." : "Время"}</th>
          {twoRuns && <th className="c-time">2 з.</th>}
          <th className="c-time">
            <button
              type="button"
              className="toggle"
              onClick={() => setMode(mode === "total" ? "gap" : "total")}
              aria-label={mode === "total" ? "Показать отставание" : "Показать итог"}
            >
              {mode === "total" ? (totalLabel ?? (twoRuns ? "Сумма" : "Итог")) : "Отст."} ⇄
            </button>
          </th>
        </tr>
      </thead>
      <tbody>
        {sections(rows).map((section) => [
          section.title ? (
            <tr key={`s-${section.title}`} className="sep">
              <td colSpan={twoRuns ? 5 : 4}>{section.title}</td>
            </tr>
          ) : null,
          ...section.rows.map((row) => <Row key={row.start_number} row={row} twoRuns={twoRuns} mode={mode} />),
        ])}
      </tbody>
    </table>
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
  const fav = useFavorites();
  const classes = ["row", row.highlight && "row-team", row.waiting && "row-wait", fav.isMarked(row) && "row-fav"]
    .filter(Boolean)
    .join(" ");
  return (
    <tr className={classes}>
      <td className="c-place">
        {!row.waiting && !isOut(value) && <Place value={row.place} />}
        {twoRuns && <PlaceChange value={row.place_change} />}
      </td>
      <td className="c-name">
        <span className="name">
          <FavStar athlete={row} />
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
        {row.waiting
          ? ""
          : mode === "gap"
            ? formatGap(row.gap_ms) || (isOut(value) ? runText(value) : "—")
            : runText(value)}
      </td>
    </tr>
  );
}
