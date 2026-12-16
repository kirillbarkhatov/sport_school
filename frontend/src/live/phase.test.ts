import { describe, expect, it } from "vitest";
import type { GroupSummary } from "../api/client";
import { progressText } from "./phase";

const run1 = { run: 1, total: 19, processed: 7, finished: 6, out: 1, waiting: 12, statuses: [{ status: "DNF", count: 1 }] };

const base: GroupSummary = {
  id: 1,
  sheet_name: "СЛ",
  name: "Девушки U14",
  phase: "run1",
  single_run: false,
  current_run: 1,
  total: 19,
  finishers: 0,
  out: 0,
  waiting: 19,
  runs: [run1, { run: 2, total: 18, processed: 0, finished: 0, out: 0, waiting: 18, statuses: [] }],
};

describe("счётчик группы (B16)", () => {
  it("в 1-м заезде считает пройденных, хотя итога ещё нет ни у кого", () => {
    const p = progressText(base);
    expect(p.main).toBe("1 заезд · обработано 7 из 19");
    expect(p.details).toBe("финиш 6 · DNF 1");
    expect(p.short).toBe("7/19");
  });

  it("в перерыве — итог 1-го заезда", () => {
    const p = progressText({ ...base, phase: "break_after_run1", current_run: 2 });
    expect(p.main).toBe("1 заезд завершён");
    expect(p.details).toBe("финиш 6 · DNF 1");
  });

  it("во 2-м заезде — только допущенные", () => {
    expect(progressText({ ...base, phase: "run2", current_run: 2 }).main).toBe("2 заезд · обработано 0 из 18");
  });

  it("итог: финишировавшие отдельно от не финишировавших", () => {
    const p = progressText({ ...base, phase: "completed", finishers: 17, out: 2, waiting: 0 });
    expect(p.main).toBe("Итог · финишировали 17 из 19");
    expect(p.details).toBe("не финишировали 2");
  });

  it("однозаездная группа без номера заезда", () => {
    expect(progressText({ ...base, single_run: true, runs: [run1] }).main).toBe("обработано 7 из 19");
  });
});
