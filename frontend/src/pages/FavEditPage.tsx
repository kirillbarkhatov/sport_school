import { useNavigate } from "react-router";
import { useFavorites } from "../live/favorites";

/** Экран 14 «Избранное: изменить»: отмеченные спортсмены и клубы, убрать по одному. */
export function FavEditPage() {
  const fav = useFavorites();
  const navigate = useNavigate();
  return (
    <main className="page">
      <header className="hdr hdr-row">
        <button type="button" className="hdr-back link-btn" aria-label="Назад" onClick={() => navigate(-1)}>
          ‹
        </button>
        <h1 className="title">Избранное</h1>
      </header>
      {fav.count === 0 && (
        <div className="empty">
          <span className="empty-title">Пока никого</span>
          <span className="empty-text">Нажмите ☆ рядом с фамилией в таблице трансляции.</span>
        </div>
      )}
      {fav.athletes.length > 0 && (
        <section className="block" aria-label="Спортсмены">
          <p className="sheet-sub">Спортсмены · {fav.athletes.length}</p>
          <ul className="list">
            {fav.athletes.map((a) => (
              <li key={a.key} className="list-row list-static">
                <span className="list-main">
                  <span className="name">★ {a.full_name}</span>
                  <span className="club">{[a.club, a.birth_year].filter(Boolean).join(" · ")}</span>
                </span>
                <button type="button" className="btn-small" onClick={() => fav.toggleAthlete(a)}>
                  Убрать
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {fav.clubs.length > 0 && (
        <section className="block" aria-label="Клубы">
          <p className="sheet-sub">Клубы · {fav.clubs.length}</p>
          <ul className="list">
            {fav.clubs.map((club) => (
              <li key={club} className="list-row list-static">
                <span className="list-main">
                  <span className="name">★ {club}</span>
                </span>
                <button type="button" className="btn-small" onClick={() => fav.toggleClub(club)}>
                  Убрать
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
