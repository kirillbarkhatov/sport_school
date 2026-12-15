import { Link } from "react-router";
import type { EventList, Schedule } from "../api/client";
import { CatalogNav } from "../live/CatalogNav";
import { dayRange, groupBy, monthLabel } from "../live/catalogFormat";
import { useCatalog } from "../live/useCatalog";

/** Экран 1 «Расписание»: трансляции, которые идут, и ближайшие старты из календарей федераций. */
export function SchedulePage() {
  const events = useCatalog<EventList>("/events/");
  const schedule = useCatalog<Schedule>("/schedule/");
  const live = events.data?.live ?? [];
  const items = schedule.data?.items ?? [];
  return (
    <main className="page">
      <CatalogNav title="Расписание" />
      {live.length > 0 && (
        <section className="block" aria-label="Сейчас идут">
          <header className="block-head">
            <h2>Сейчас идут</h2>
          </header>
          <ul className="list">
            {live.map((e) => (
              <li key={e.token}>
                <Link className="list-row" to={`/${encodeURIComponent(e.token)}`}>
                  <span className="list-main">
                    <span className="name">
                      {e.status === "running" && <span className="live-dot" aria-hidden />}
                      {e.title}
                    </span>
                    <span className="club">
                      {e.date} · {e.groups} гр. · {e.participants} уч.
                    </span>
                  </span>
                  <span className={e.status === "running" ? "phase phase-live" : "phase phase-muted"}>
                    {e.status === "running" ? "LIVE" : "ПАУЗА"} ›
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="block" aria-label="Ближайшие старты">
        <header className="block-head">
          <h2>Ближайшие старты</h2>
        </header>
        {!schedule.data ? (
          <p className="muted" role="status">
            {schedule.error ? "Не удаётся загрузить расписание." : "Загружается…"}
          </p>
        ) : items.length === 0 ? (
          <div className="empty">
            <span className="empty-title">Стартов пока нет</span>
            <span className="empty-text">Календари федераций обновляются автоматически.</span>
          </div>
        ) : (
          groupBy(items, (i) => monthLabel(i.date_start)).map(([month, list]) => (
            <div key={month}>
              <p className="sheet-sub">{month}</p>
              <ul className="list">
                {list.map((i, n) => (
                  <li key={`${i.title}-${n}`} className="list-row list-static">
                    <span className="mono list-date">{dayRange(i.date_start, i.date_end)}</span>
                    <span className="list-main">
                      <span className="name">{i.title}</span>
                      <span className="club">
                        {[i.venue, i.disciplines, i.official === false ? "неофициальные" : ""]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                    {i.url && (
                      <a className="list-link" href={i.url} target="_blank" rel="noopener noreferrer">
                        {i.source} ↗
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}
      </section>
    </main>
  );
}
