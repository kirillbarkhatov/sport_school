import { describe, expect, it } from "vitest";
import { ago, formatGap, formatMs, rankValue, runText } from "./format";

describe("format", () => {
  it.each([
    [48250, "48.25"],
    [96030, "1:36.03"],
    [5009, "5.00"],
    [3723400, "1:02:03.40"],
    [60000, "1:00.00"],
  ])("formatMs(%i) = %s", (ms, text) => {
    expect(formatMs(ms)).toBe(text);
  });

  it("отставание: у лидера и без времени пусто", () => {
    expect(formatGap(820)).toBe("+0.82");
    expect(formatGap(62450)).toBe("+1:02.45");
    expect(formatGap(0)).toBe("");
    expect(formatGap(null)).toBe("");
  });

  it("значение заезда: как в протоколе, иначе статус, иначе из мс", () => {
    expect(runText({ ms: 96030, status: null, display: "1:36.03" })).toBe("1:36.03");
    expect(runText({ ms: null, status: "DNF", display: "" })).toBe("DNF");
    expect(runText({ ms: 48250, status: null, display: "" })).toBe("48.25");
    expect(runText(null)).toBe("");
  });

  it("место до 2-го заезда — по 1-му, после — по итогу", () => {
    const run1 = { ms: 48250, status: null, display: "48.25" };
    expect(rankValue({ run1, total: { ms: null, status: null, display: "" } })).toBe(run1);
    const dnf = { ms: null, status: "DNF", display: "DNF" };
    expect(rankValue({ run1, total: dnf })).toBe(dnf);
  });

  it("обновлено N назад", () => {
    expect(ago(1000, 4400)).toBe("3 с назад");
    expect(ago(0, 125000)).toBe("2 мин назад");
    expect(ago(null, 1)).toBe("");
  });
});
