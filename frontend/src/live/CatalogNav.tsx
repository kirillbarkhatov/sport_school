import { NavLink } from "react-router";

/** Шапка каталога: Расписание · Прошлые · Поиск. */
export function CatalogNav({ title }: { title: string }) {
  return (
    <header className="hdr">
      <h1 className="title">{title}</h1>
      <nav className="tabs" aria-label="Разделы">
        {[
          ["/", "Расписание"],
          ["/past", "Прошлые"],
          ["/search", "Поиск"],
        ].map(([to, label]) => (
          <NavLink key={to} to={to!} end className={({ isActive }) => (isActive ? "chip chip-on" : "chip")}>
            {label}
          </NavLink>
        ))}
      </nav>
    </header>
  );
}
