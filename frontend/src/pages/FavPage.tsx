import { Link } from "react-router";
import type { TableRow } from "../api/client";
import { useLive } from "../live/context";
import { FavStar, useFavorites } from "../live/favorites";
import { norm } from "../live/favStore";
import { formatGap, rankValue, runText } from "../live/format";
import { Header } from "../live/Header";
import { Place } from "../live/Place";
import { usePoll } from "../live/usePoll";

/** Экран 9 «★ Избранное» в трансляции: отмеченные спортсмены и клубы во всех группах. */
export function FavPage() {
  const { api, token } = useLive();
  const fav = useFavorites();
  const poll = usePoll(`final:${token}`, (signal) => api.final(signal), 5000);
  const groups = poll.data?.groups ?? [];
  const marked = groups
    .map((g) => ({ group: g.group, rows: g.rows.filter((r) => fav.isMarked(r)) }))
    .filter((g) => g.rows.length > 0);
  const clubs = [...new Map(groups.flatMap((g) => g.rows.map((r) => [norm(r.club), r.club] as const))).values()]
    .filter(Boolean)
    .sort((a, b) => a.localeCompare(b, "ru"));

  return (
    <main className="page">
      <Header back=".." compact />
      <header className="block-head">
        <h2>★ Избранное</h2>
        <Link to="/favorites" className="link-btn">
          Изменить
        </Link>
      </header>
      {!poll.data ? (
        <p className="muted" role="status">
          Загружается…
        </p>
      ) : marked.length === 0 ? (
        <div className="empty">
          <span className="empty-title">Здесь будут отмеченные</span>
          <span className="empty-text">Нажмите ☆ рядом с фамилией в любой таблице или отметьте клуб ниже.</span>
        </div>
      ) : (
        marked.map(({ group, rows }) => (
          <section key={group.id} className="block" aria-label={group.name}>
            <p className="sheet-sub">
              <Link to={`/${encodeURIComponent(token)}/table/${group.id}`}>{group.name} ›</Link>
            </p>
            <ol className="top">
              {rows.map((row) => (
                <FavRow key={row.start_number} row={row} />
              ))}
            </ol>
          </section>
        ))
      )}
      {clubs.length > 0 && (
        <section className="block" aria-label="Клубы">
          <p className="sheet-sub">Клубы трансляции</p>
          <div className="tabs tabs-wrap">
            {clubs.map((club) => (
              <button
                key={club}
                type="button"
                className={fav.isClub(club) ? "chip chip-fav chip-on-fav" : "chip"}
                aria-pressed={fav.isClub(club)}
                onClick={() => fav.toggleClub(club)}
              >
                {fav.isClub(club) ? "★ " : ""}
                {club}
              </button>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}

function FavRow({ row }: { row: TableRow }) {
  const value = rankValue(row);
  return (
    <li className="top-row row-fav">
      <Place value={row.waiting || value.ms == null ? null : row.place} />
      <span className="cell-name">
        <span className="name">
          <FavStar athlete={row} />
          {row.full_name}
        </span>
        <span className="club">{row.club}</span>
      </span>
      <span className="mono">{row.waiting ? "ждёт" : runText(value)}</span>
      <span className="mono muted">{formatGap(row.gap_ms)}</span>
    </li>
  );
}
