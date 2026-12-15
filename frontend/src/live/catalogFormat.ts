const MONTHS = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
];

/** «Декабрь 2026» по дате ISO (YYYY-MM-DD или полной). */
export function monthLabel(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})/.exec(iso ?? "");
  return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : "Без даты";
}

/** «29.12» или «28–30.12» по датам ISO. */
export function dayRange(start: string | null | undefined, end?: string | null): string {
  const d = (iso: string) => {
    const m = /^\d{4}-(\d{2})-(\d{2})/.exec(iso);
    return m ? { day: m[2]!, month: m[1]! } : null;
  };
  const a = start ? d(start) : null;
  if (!a) return "";
  const b = end && end !== start ? d(end) : null;
  if (!b) return `${a.day}.${a.month}`;
  return a.month === b.month ? `${a.day}–${b.day}.${a.month}` : `${a.day}.${a.month}–${b.day}.${b.month}`;
}

export function groupBy<T>(items: T[], key: (item: T) => string): [string, T[]][] {
  const out = new Map<string, T[]>();
  for (const item of items) {
    const k = key(item);
    out.set(k, [...(out.get(k) ?? []), item]);
  }
  return [...out.entries()];
}
