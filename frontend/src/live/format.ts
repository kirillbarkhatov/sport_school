import type { RunValue } from "../api/client";

/** Миллисекунды в вид протокола: «48.25», «1:12.85», «1:02:03.40». Сотые — отбрасыванием, как в хронометраже. */
export function formatMs(ms: number): string {
  const total = Math.floor(Math.abs(ms) / 10);
  const cs = total % 100;
  const seconds = Math.floor(total / 100);
  const s = seconds % 60;
  const m = Math.floor(seconds / 60) % 60;
  const h = Math.floor(seconds / 3600);
  const tail = `${String(s).padStart(m || h ? 2 : 1, "0")}.${String(cs).padStart(2, "0")}`;
  if (h) return `${h}:${String(m).padStart(2, "0")}:${tail}`;
  return m ? `${m}:${tail}` : tail;
}

/** Отставание от лидера: «+2.45»; у лидера и без времени — пусто. */
export function formatGap(ms: number | null | undefined): string {
  return ms ? `+${formatMs(ms)}` : "";
}

/** Значение заезда как в протоколе: время или статус; нет результата — пусто. */
export function runText(value: RunValue | null | undefined): string {
  if (!value) return "";
  return value.display || value.status || (value.ms != null ? formatMs(value.ms) : "");
}

export function isOut(value: RunValue | null | undefined): boolean {
  return Boolean(value && value.ms == null && value.status);
}

/** Часы и минуты по местному времени: «11:42». */
/** Ожидаемый старт (B18): «≈ 12:41»; если расчётное время уже прошло — «сейчас» (вероятно, на трассе). */
export function startEta(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "";
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return "";
  return at <= now + 15_000 ? "сейчас" : `≈ ${clock(iso)}`;
}

export function clock(iso: string | null | undefined, withSeconds = false): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
    ...(withSeconds ? { second: "2-digit" } : {}),
  });
}

/** «обновлено 3 с назад», «… 2 мин назад». */
export function ago(fromMs: number | null, nowMs: number): string {
  if (fromMs == null) return "";
  const seconds = Math.max(0, Math.round((nowMs - fromMs) / 1000));
  if (seconds < 60) return `${seconds} с назад`;
  return `${Math.floor(seconds / 60)} мин назад`;
}

/** По чему стоит место сейчас (как в движке): итог или статус, а до 2-го заезда — время 1-го. */
export function rankValue(row: { total: RunValue; run1: RunValue }): RunValue {
  return row.total.ms != null || row.total.status ? row.total : row.run1;
}
