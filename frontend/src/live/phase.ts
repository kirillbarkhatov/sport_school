import type { GroupSummary, LiveEvent } from "../api/client";

export type PhaseTone = "live" | "accent" | "done" | "muted";

/** Статус группы для чипов и шторки: «2 ЗАЕЗД», «1 ЗАЕЗД», «ПЕРЕРЫВ», «ИТОГ», «ЖДЁТ». */
export function phaseLabel(group: GroupSummary): { text: string; tone: PhaseTone } {
  switch (group.phase) {
    case "run2":
      return { text: "2 ЗАЕЗД", tone: "live" };
    case "run1":
      return { text: group.single_run ? "ИДЁТ" : "1 ЗАЕЗД", tone: "accent" };
    case "break_after_run1":
      return { text: "ПЕРЕРЫВ", tone: "accent" };
    case "completed":
      return { text: "ИТОГ", tone: "done" };
    default:
      return { text: "ЖДЁТ", tone: "muted" };
  }
}

export function isRunning(group: GroupSummary): boolean {
  return group.phase === "run1" || group.phase === "run2";
}

/** Сколько исходов уже известно: «финиш X из Y». */
export function progress(group: GroupSummary): { done: number; total: number } {
  return { done: group.total - group.waiting, total: group.total };
}

/** Группа по умолчанию: та, что идёт сейчас, иначе первая идущая, иначе первая. */
export function defaultGroupId(event: LiveEvent): number | null {
  const focus = event.live.focus?.group_id;
  if (focus != null && event.groups.some((g) => g.id === focus)) return focus;
  return (event.groups.find(isRunning) ?? event.groups[0])?.id ?? null;
}

/** Заголовок статуса трансляции: «LIVE · 2 ЗАЕЗД», «ПАУЗА», «ИТОГ». */
export function eventStatus(event: LiveEvent): { text: string; live: boolean } {
  if (event.finished || event.status === "finished") return { text: "ИТОГ", live: false };
  if (event.status === "paused") return { text: "ПАУЗА", live: false };
  if (!event.started) return { text: "СКОРО СТАРТ", live: false };
  const run = event.live.focus?.run;
  return { text: run ? `LIVE · ${run} ЗАЕЗД` : "LIVE", live: true };
}
