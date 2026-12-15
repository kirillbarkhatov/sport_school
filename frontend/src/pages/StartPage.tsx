import { useNavigate, useParams, useSearchParams } from "react-router";
import type { StartRow } from "../api/client";
import { useLive } from "../live/context";
import { clock, runText } from "../live/format";
import { GroupTabs } from "../live/GroupTabs";
import { Header } from "../live/Header";
import { useStartList } from "../live/useGroup";
import { FavStar, useFavorites } from "../live/favorites";

/** Экран 5 «Стартовый порядок»: очередь заезда, год рождения, ориентировочное время или результат. */
export function StartPage() {
  const { event } = useLive();
  const navigate = useNavigate();
  const groupId = Number(useParams().groupId);
  const [params, setParams] = useSearchParams();
  const group = event.groups.find((g) => g.id === groupId);
  const chosen = params.get("run") === "2" ? 2 : params.get("run") === "1" ? 1 : undefined;
  const run = group?.single_run ? 1 : (chosen ?? (group ? (group.current_run as 1 | 2) : undefined));
  const list = useStartList(group ? groupId : null, run);

  if (!group) {
    return (
      <main className="page">
        <Header back=".." compact />
        <p className="muted">Группа не найдена.</p>
      </main>
    );
  }
  const rows = list.data?.rows ?? [];
  const run2Ready = group.phase === "break_after_run1" || group.phase === "run2" || group.phase === "completed";

  return (
    <main className="page">
      <Header back={`..?g=${group.id}`} compact />
      <GroupTabs groups={event.groups} selectedId={group.id} onSelect={(id) => navigate(`../start/${id}`)} />
      {!group.single_run && (
        <div className="seg" role="tablist" aria-label="Заезд">
          {([1, 2] as const).map((n) => (
            <button
              key={n}
              type="button"
              role="tab"
              aria-selected={run === n}
              disabled={n === 2 && !run2Ready}
              onClick={() => setParams({ run: String(n) }, { replace: true })}
            >
              {n} заезд{n === 2 && !run2Ready ? " — после 1-го" : ""}
            </button>
          ))}
        </div>
      )}
      <p className="group-meta muted">
        {group.name} · {group.total} участников{group.single_run ? "" : ` · ${run} заезд`}
      </p>
      {!list.data ? (
        <p className="muted" role="status">
          Стартовый порядок загружается…
        </p>
      ) : rows.length === 0 ? (
        <p className="muted">Стартовый порядок ещё не опубликован.</p>
      ) : (
        <table className="grid grid-start">
          <thead>
            <tr>
              <th className="c-place">№</th>
              <th className="c-name">Участник</th>
              <th className="c-year">Г.р.</th>
              <th className="c-time">≈ старт</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <StartLine key={`${row.order}-${row.start_number}`} row={row} />
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}

function StartLine({ row }: { row: StartRow }) {
  const fav = useFavorites();
  const classes = ["row", row.state !== "waiting" && "row-done", fav.isMarked(row) && "row-fav"].filter(Boolean);
  return (
    <tr className={classes.join(" ")}>
      <td className="c-place mono">{row.start_number}</td>
      <td className="c-name">
        <span className="name">
          <FavStar athlete={row} />
          {row.full_name}
        </span>
        <span className="club">{row.club}</span>
      </td>
      <td className="c-year mono muted">{row.birth_year ?? ""}</td>
      <td className="c-time mono">
        {row.state === "waiting" ? (row.eta ? clock(row.eta) : "") : runText(row.result)}
      </td>
    </tr>
  );
}
