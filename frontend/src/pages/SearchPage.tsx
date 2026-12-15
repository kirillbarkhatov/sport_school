import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { SearchResult } from "../api/client";
import { CatalogNav } from "../live/CatalogNav";
import { useCatalog } from "../live/useCatalog";

const MIN_LENGTH = 3;

/** Экран 4 «Поиск»: участник по ФИО во всех опубликованных трансляциях организации. */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const query = (params.get("q") ?? "").trim();

  useEffect(() => {
    const id = setTimeout(() => {
      const q = text.trim();
      if (q !== query) setParams(q ? { q } : {}, { replace: true });
    }, 300);
    return () => clearTimeout(id);
  }, [text, query, setParams]);

  const result = useCatalog<SearchResult>(
    query.length >= MIN_LENGTH ? `/search/?q=${encodeURIComponent(query)}` : null,
    600000,
  );
  const hits = result.data?.hits ?? [];
  return (
    <main className="page">
      <CatalogNav title="Поиск" />
      <input
        className="search"
        type="search"
        placeholder="Фамилия или имя участника"
        aria-label="Фамилия или имя участника"
        value={text}
        onChange={(e) => setText(e.target.value)}
        autoFocus
      />
      {query.length < MIN_LENGTH ? (
        <p className="muted">Введите не меньше {MIN_LENGTH} букв.</p>
      ) : !result.data ? (
        <p className="muted" role="status">
          {result.error ? "Поиск не удался, попробуйте ещё раз." : "Ищем…"}
        </p>
      ) : hits.length === 0 ? (
        <p className="muted">Никого не нашли.</p>
      ) : (
        <ul className="list" aria-label="Найдено">
          {hits.map((h, n) => (
            <li key={`${h.event.token}-${h.group.id}-${h.start_number}-${n}`}>
              <Link className="list-row" to={`/${encodeURIComponent(h.event.token)}/table/${h.group.id}`}>
                <span className="list-main">
                  <span className="name">{h.full_name}</span>
                  <span className="club">
                    {[h.club, h.birth_year].filter(Boolean).join(" · ")} · №{h.start_number}
                  </span>
                  <span className="club">
                    {h.event.title} · {h.event.date} · {h.group.name}
                  </span>
                </span>
                <span className="muted">›</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
