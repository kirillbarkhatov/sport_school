/**
 * Свой выпадающий список с поиском (BL-58): вместо нативного <select>. Клавиатура: стрелки, Enter, Esc;
 * роли ARIA — combobox и listbox. Поиск — по подписи и подсказке, без учёта регистра и «ё».
 */
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Icon } from "../shared/icons";

export type Option = { value: string; label: string; hint?: string };

const norm = (s: string) => s.toLowerCase().replace(/ё/g, "е");

export function Select({
  options,
  value,
  onChange,
  placeholder = "Выберите",
  label,
  searchable,
  className = "",
}: {
  options: Option[];
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label: string;
  searchable?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const listId = useId();
  const withSearch = searchable ?? options.length > 8;
  const shown = useMemo(
    () => options.filter((o) => !query || norm(`${o.label} ${o.hint ?? ""}`).includes(norm(query))),
    [options, query],
  );
  const current = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const choose = (option: Option | undefined) => {
    if (!option) return;
    onChange(option.value);
    setOpen(false);
    setQuery("");
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") return setOpen(false);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) setOpen(true);
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => Math.max(0, Math.min(shown.length - 1, i + step)));
    }
    if (e.key === "Enter" && open) {
      e.preventDefault();
      choose(shown[active]);
    }
  };

  return (
    <div className={`sel ${open ? "open" : ""} ${className}`} ref={root} onKeyDown={onKey}>
      <button
        type="button"
        role="combobox"
        aria-label={label}
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => {
          setOpen(!open);
          setActive(Math.max(0, shown.findIndex((o) => o.value === value)));
        }}
      >
        <span className={current ? "" : "ph"}>{current ? current.label : placeholder}</span>
        <Icon name="down" />
      </button>
      {open && (
        <div className="menu">
          {withSearch && (
            <input
              className="inp q"
              autoFocus
              placeholder="Поиск"
              aria-label={`Поиск: ${label}`}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActive(0);
              }}
            />
          )}
          <div role="listbox" id={listId} aria-label={label}>
            {shown.map((o, i) => (
              <div
                key={o.value}
                role="option"
                aria-selected={o.value === value}
                className={`opt ${o.value === value ? "on" : ""} ${i === active ? "act" : ""}`}
                onMouseEnter={() => setActive(i)}
                onClick={() => choose(o)}
              >
                {o.label}
                {o.hint && <small>{o.hint}</small>}
              </div>
            ))}
            {shown.length === 0 && <div className="opt muted">Ничего не найдено</div>}
          </div>
        </div>
      )}
    </div>
  );
}
