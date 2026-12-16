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

export type RunProgress = GroupSummary["runs"][number];

/** Заезд для счётчика: до старта и в перерыве — 1-й, иначе идущий (B16). */
export function progressRun(group: GroupSummary): RunProgress | undefined {
  const run = group.phase === "not_started" || group.phase === "break_after_run1" ? 1 : group.current_run;
  return group.runs.find((r) => r.run === run) ?? group.runs[0];
}

/** «финиш 10 · DNF 1 · DNS 1» — фактические финиши и статусы заезда. */
function outcomes(run: RunProgress): string {
  return [`финиш ${run.finished}`, ...run.statuses.map((s) => `${s.status} ${s.count}`)].join(" · ");
}

/**
 * Счётчик группы (B16): «обработано» — время или статус, отдельно финиши и статусы.
 * Считается из прогресса заезда, а не из итога: в первом заезде итога ещё нет ни у кого.
 */
export function progressText(group: GroupSummary): { main: string; details: string; short: string } {
  const run = progressRun(group);
  if (group.phase === "completed") {
    return {
      main: `Итог · финишировали ${group.finishers} из ${group.total}`,
      details: group.out ? `не финишировали ${group.out}` : "",
      short: `${group.finishers}/${group.total}`,
    };
  }
  if (!run) return { main: "", details: "", short: "" };
  const short = `${run.processed}/${run.total}`;
  if (group.phase === "not_started") {
    return { main: `ждёт старта · ${run.total} уч.`, details: "", short };
  }
  if (group.phase === "break_after_run1") {
    return { main: "1 заезд завершён", details: outcomes(run), short };
  }
  const prefix = group.single_run ? "" : `${run.run} заезд · `;
  return {
    main: `${prefix}обработано ${run.processed} из ${run.total}`,
    details: run.processed ? outcomes(run) : "",
    short,
  };
}

/** Группа, которая едет сейчас (фокус трансляции); нет — если трансляция не идёт. */
export function focusGroup(event: LiveEvent) {
  if (event.finished || event.status === "finished") return null;
  const focus = event.live.focus;
  const group = focus ? event.groups.find((g) => g.id === focus.group_id) : undefined;
  return group && focus ? { group, run: focus.run } : null;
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
