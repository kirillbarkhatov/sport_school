import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { dayRange, monthLabel } from "../live/catalogFormat";
import { installFakeApi } from "../test/fakeApi";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("экран 1 Расписание", () => {
  it("идущие трансляции и ближайшие старты по месяцам", async () => {
    installFakeApi();
    renderAt("/");
    const live = await screen.findByRole("region", { name: "Сейчас идут" });
    expect(within(live).getByRole("link")).toHaveAttribute("href", "/tok");
    expect(live).toHaveTextContent("Тестовый кубок, 1 этап");
    const soon = await screen.findByRole("region", { name: "Ближайшие старты" });
    expect(soon).toHaveTextContent("Декабрь 2026");
    expect(soon).toHaveTextContent("28–29.12Открытие сезона");
    expect(soon).toHaveTextContent("Январь 2027");
    expect(soon).toHaveTextContent("неофициальные");
    expect(within(soon).getByRole("link", { name: "Федерация А ↗" })).toHaveAttribute(
      "href",
      "https://federation.example/1/",
    );
  });
});

describe("экран 2 Прошлые результаты", () => {
  it("по месяцам, ссылка на итоговый протокол", async () => {
    installFakeApi();
    renderAt("/past");
    const link = await screen.findByRole("link", { name: /Предсезонный старт/ });
    expect(link).toHaveAttribute("href", "/old1/final");
    expect(screen.getByText("Декабрь 2026")).toBeInTheDocument();
    expect(screen.getByText("Март 2026")).toBeInTheDocument();
  });
});

describe("экран 3 Итоговый протокол", () => {
  it("группы чипами, таблица выбранной", async () => {
    installFakeApi();
    const user = userEvent.setup();
    renderAt("/tok/final");
    expect(await screen.findByText("Итоговый протокол")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getAllByRole("row")[1]).toHaveTextContent("Альфа Анна Тестовна");
    await user.click(screen.getByRole("button", { name: "Юноши 2012–2013" }));
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    expect(rows).toHaveLength(2);
    expect(rows[1]).toHaveTextContent("Ёта Елена Тестовна");
  });
});

describe("экран 4 Поиск", () => {
  it("от 3 букв, результат ведёт в таблицу группы", async () => {
    const { calls } = installFakeApi();
    const user = userEvent.setup();
    renderAt("/search");
    await user.type(screen.getByRole("searchbox"), "ал");
    expect(screen.getByText("Введите не меньше 3 букв.")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox"), "ьф");
    const found = await screen.findByRole("list", { name: "Найдено" });
    const link = within(found).getByRole("link");
    expect(link).toHaveAttribute("href", "/tok/table/11");
    expect(link).toHaveTextContent("Тестовый кубок, 1 этап · 29.12.2026 · Девушки 2012–2013");
    expect(calls.filter((c) => c.startsWith("/api/live/v1/search/"))).toEqual([
      "/api/live/v1/search/?q=%D0%B0%D0%BB%D1%8C%D1%84",
    ]);
  });

  it("никого — сообщение", async () => {
    installFakeApi();
    renderAt("/search?q=Омега");
    expect(await screen.findByText("Никого не нашли.")).toBeInTheDocument();
  });
});

describe("даты каталога", () => {
  it("месяц и диапазон дней", () => {
    expect(monthLabel("2026-12-28")).toBe("Декабрь 2026");
    expect(monthLabel(null)).toBe("Без даты");
    expect(dayRange("2026-12-28", "2026-12-29")).toBe("28–29.12");
    expect(dayRange("2026-12-31", "2027-01-02")).toBe("31.12–02.01");
    expect(dayRange("2027-01-05", null)).toBe("05.01");
  });
});
