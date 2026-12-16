import { Link, useSearchParams } from "react-router";
import type { TableRow } from "../api/client";
import { useLive } from "../live/context";
import { clock, formatGap, rankValue, runText, startEta } from "../live/format";
import { GroupTabs } from "../live/GroupTabs";
import { Header } from "../live/Header";
import { defaultGroupId, progressText } from "../live/phase";
import { PlaceChange, Place } from "../live/Place";
import { useGroupTable } from "../live/useGroup";
import { FavStar, useFavorites } from "../live/favorites";

const TOP = 5;
/** Сколько ожидаемых стартов показывать на Live (B18); остальные — в стартовом порядке. */
const UPCOMING = 3;

/** Экран 6 «Live»: последний финишёр, текущие места в группе, кто на трассе. */
export function LivePage() {
  const { event } = useLive();
  const fav = useFavorites();
  const [params, setParams] = useSearchParams();
  const fromQuery = Number(params.get("g"));
  const groupId = event.groups.some((g) => g.id === fromQuery) ? fromQuery : defaultGroupId(event);
  const group = event.groups.find((g) => g.id === groupId) ?? null;
  const table = useGroupTable(groupId);

  if (!group) {
    return (
      <main className="page">
        <Header />
        <p className="muted">Группы ещё не опубликованы.</p>
      </main>
    );
  }

  const { live } = event;
  const isFocus = live.focus?.group_id === group.id;
  const last = live.last_finisher && live.last_finisher.group_id === group.id ? live.last_finisher : null;
  const rows = table.data?.rows ?? [];
  const lastRow = last ? rows.find((r) => r.start_number === last.start_number) : undefined;
  const top = rows.filter((r) => !r.waiting && rankValue(r).ms != null).slice(0, TOP);
  const p = progressText(group);

  return (
    <main className="page">
      <Header />
      <GroupTabs
        groups={event.groups}
        selectedId={group.id}
        // текущая группа — без ?g: экран снова следует за трансляцией (B17)
        onSelect={(id) => setParams(id === live.focus?.group_id ? {} : { g: String(id) }, { replace: true })}
      />

      {last && (
        <section className="finish-card" aria-label="Последний финиш">
          <div className="finish-top">
            <span className="finish-label">
              Финиш · {clock(last.finished_at, true)}
              {group.single_run ? "" : ` · ${last.run} заезд`}
            </span>
            {lastRow && <PlaceChange value={lastRow.place_change} inverse />}
          </div>
          <p className="finish-name">
            {fav.isMarked(last) && "★ "}
            <span className="mono">№{last.start_number}</span> {last.full_name}
          </p>
          <p className="finish-club">{last.club}</p>
          <dl className="finish-facts">
            <div>
              <dt>{group.single_run ? "Время" : `${last.run} заезд`}</dt>
              <dd className="mono">{runText(last.result)}</dd>
            </div>
            {lastRow && !group.single_run && last.run === 2 && (
              <div>
                <dt>Сумма</dt>
                <dd className="mono">{runText(lastRow.total)}</dd>
              </div>
            )}
            <div>
              <dt>Место</dt>
              <dd className="mono">{last.place ?? "—"}</dd>
            </div>
            {lastRow?.gap_ms ? (
              <div>
                <dt>Отставание</dt>
                <dd className="mono">{formatGap(lastRow.gap_ms)}</dd>
              </div>
            ) : null}
          </dl>
        </section>
      )}

      <section className="block" aria-label="Сейчас в группе">
        <header className="block-head">
          <h2>Сейчас в группе</h2>
          <span className="muted" data-testid="group-progress">
            {p.main}
          </span>
        </header>
        {p.details && (
          <p className="muted block-outcomes" data-testid="group-outcomes">
            {p.details}
          </p>
        )}
        {top.length ? (
          <ol className="top">
            {top.map((row) => (
              <TopRow key={row.start_number} row={row} />
            ))}
          </ol>
        ) : (
          <div className="empty">
            <span className="empty-title">Результатов пока нет</span>
            <span className="empty-text">Первые времена появятся здесь сами, обновлять страницу не нужно.</span>
          </div>
        )}
      </section>

      {isFocus && (live.upcoming.length > 0 || live.missing.length > 0) && (
        <section className="course" aria-label="Ожидаемые старты">
          <h2 className="course-title">Ожидаемые старты</h2>
          {live.upcoming.slice(0, UPCOMING).map((u) => (
            <div key={u.start_number} className="course-row">
              <span className="mono course-eta">{startEta(u.eta)}</span>
              <span>
                {fav.isMarked(u) && "★ "}
                <span className="mono">№{u.start_number}</span> {u.full_name}
                <span className="muted"> · {u.club}</span>
              </span>
            </div>
          ))}
          {live.missing.length > 0 && (
            <p className="course-missing" data-testid="missing">
              Нет результата: {live.missing.map((m) => `№${m.start_number} ${m.full_name}`).join(", ")}
            </p>
          )}
          <p className="course-note muted">Время — расчёт по темпу финишей, сигнала старта нет.</p>
          <Link className="course-next" to={`start/${group.id}`}>
            Весь стартовый порядок
            {live.upcoming.length > UPCOMING ? ` · ещё ${live.upcoming.length - UPCOMING}` : ""} ›
          </Link>
        </section>
      )}

      <div className="actions">
        <Link className="btn" to={`table/${group.id}`}>
          Полная таблица
        </Link>
        {event.finished ? (
          <Link className="btn btn-ghost" to="final">
            Итоговый протокол
          </Link>
        ) : (
          <Link className="btn btn-ghost" to={`start/${group.id}`}>
            Стартовый порядок
          </Link>
        )}
      </div>
    </main>
  );
}

function TopRow({ row }: { row: TableRow }) {
  const fav = useFavorites();
  const classes = ["top-row", row.highlight && "row-team", fav.isMarked(row) && "row-fav"].filter(Boolean).join(" ");
  return (
    <li className={classes}>
      <Place value={row.place} />
      <span className="cell-name">
        <span className="name">
          <FavStar athlete={row} />
          {row.full_name}
        </span>
        <span className="club">{row.club}</span>
      </span>
      <span className="mono">{runText(rankValue(row))}</span>
      <span className="mono muted">{formatGap(row.gap_ms)}</span>
    </li>
  );
}
