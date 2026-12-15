import { Link } from "react-router";
import type { EventList } from "../api/client";
import { CatalogNav } from "../live/CatalogNav";
import { groupBy, monthLabel } from "../live/catalogFormat";
import { useCatalog } from "../live/useCatalog";

/** Экран 2 «Прошлые результаты»: завершённые трансляции организации по месяцам → итоговый протокол. */
export function PastPage() {
  const events = useCatalog<EventList>("/events/");
  const past = events.data?.past ?? [];
  return (
    <main className="page">
      <CatalogNav title="Прошлые результаты" />
      {!events.data ? (
        <p className="muted" role="status">
          {events.error ? "Не удаётся загрузить список." : "Загружается…"}
        </p>
      ) : past.length === 0 ? (
        <div className="empty">
          <span className="empty-title">Прошлых трансляций нет</span>
        </div>
      ) : (
        groupBy(past, (e) => monthLabel(e.started_at ?? e.finished_at)).map(([month, list]) => (
          <div key={month}>
            <p className="sheet-sub">{month}</p>
            <ul className="list">
              {list.map((e) => (
                <li key={e.token}>
                  <Link className="list-row" to={`/${encodeURIComponent(e.token)}/final`}>
                    <span className="mono list-date">{e.date}</span>
                    <span className="list-main">
                      <span className="name">{e.title}</span>
                      <span className="club">
                        {e.groups} гр. · {e.participants} уч.
                      </span>
                    </span>
                    <span className="muted">›</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
    </main>
  );
}
