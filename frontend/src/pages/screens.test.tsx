import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { installFakeApi } from "../test/fakeApi";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("экран 6 Live", () => {
  it("последний финиш, места в группе, кто на трассе", async () => {
    installFakeApi();
    renderAt("/tok");
    const card = await screen.findByRole("region", { name: "Последний финиш" });
    expect(screen.getByTestId("status")).toHaveTextContent("LIVE · 2 ЗАЕЗД");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Тестовый кубок, 1 этап");
    expect(card).toHaveTextContent("Альфа Анна Тестовна");
    expect(card).toHaveTextContent("47.78");
    // сумма и изменение места берутся из таблицы группы
    await waitFor(() => expect(card).toHaveTextContent("1:36.03"));
    expect(within(card).getByText("▲", { exact: false })).toHaveTextContent("▲1");

    const now = screen.getByRole("region", { name: "Сейчас в группе" });
    expect(within(now).getByTestId("group-progress")).toHaveTextContent("2 заезд · обработано 3 из 5");
    expect(within(now).getByTestId("group-outcomes")).toHaveTextContent("финиш 3");
    const rows = within(now).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("Альфа Анна Тестовна"),
      expect.stringContaining("+0.82"),
    ]); // ждущие и сошедшие — не в топе

    const course = screen.getByRole("region", { name: "На трассе" });
    expect(course).toHaveTextContent("№9 Бета Вера Тестовна");
    expect(within(course).getByRole("link")).toHaveTextContent("Следом: №4 Гамма Галина Тестовна · ещё 1");
    expect(screen.getByRole("link", { name: "Полная таблица" })).toHaveAttribute("href", "/tok/table/11");
  });

  it("шторка групп: статусы, прогресс, переключение", async () => {
    installFakeApi();
    const user = userEvent.setup();
    renderAt("/tok");
    await user.click(await screen.findByRole("button", { name: "ещё 1 ▾" }));
    const sheet = screen.getByRole("dialog", { name: "Группы" });
    expect(sheet).toHaveTextContent("Группы · 4");
    expect(sheet).toHaveTextContent("Слалом-гигант"); // второй лист протокола
    const items = within(sheet).getAllByRole("button").filter((b) => b.className.includes("sheet-row"));
    expect(items.map((b) => b.textContent)).toEqual([
      "Девушки 2012–20132 ЗАЕЗД3/5",
      "Юноши 2012–2013ИТОГ4/4",
      "Девушки 2014ЖДЁТ0/5",
      "МастерсИДЁТ1/3",
    ]);
    await user.click(items[1]!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Юноши 2012–2013" })).toHaveAttribute("aria-pressed", "true");
    // в группе без фокуса нет «последнего финиша» и «на трассе»
    expect(screen.queryByRole("region", { name: "Последний финиш" })).not.toBeInTheDocument();
    expect(await screen.findByText("Результатов пока нет")).toBeInTheDocument();
  });
});

describe("экран 7 Полная таблица", () => {
  it("блоки, итог ⇄ отставание, таблица после 1-го заезда", async () => {
    installFakeApi();
    const user = userEvent.setup();
    renderAt("/tok/table/11");
    const table = await screen.findByRole("table");
    const lines = within(table)
      .getAllByRole("row")
      .map((r) => r.textContent);
    expect(lines).toEqual([
      "МУчастник1 з.2 з.Сумма ⇄",
      expect.stringMatching(/^1▲1☆Альфа Анна Тестовна№7 · СШ Север · 201248\.2547\.781:36\.03$/),
      expect.stringMatching(/^2▼1☆Ёта Елена Тестовна.*48\.1048\.751:36\.85$/),
      "Ждут старта · 2",
      expect.stringContaining("Бета Вера Тестовна"),
      expect.stringContaining("Гамма Галина Тестовна"),
      "Не финишировали · 2",
      expect.stringMatching(/Жета Жанна Тестовна.*49\.00DNFDNF$/),
      expect.stringMatching(/Дельта Дарья Тестовна.*2012DNSDNS$/),
    ]);
    await user.click(screen.getByRole("button", { name: "Показать отставание" }));
    expect(within(table).getAllByRole("row")[2]).toHaveTextContent(/\+0\.82$/);

    await user.click(screen.getByRole("tab", { name: "После 1-го заезда" }));
    const after = within(screen.getByRole("table")).getAllByRole("row");
    expect(after).toHaveLength(3);
    expect(after[1]).toHaveTextContent("Ёта Елена Тестовна");
  });
});

describe("экран 5 Стартовый порядок", () => {
  it("по умолчанию текущий заезд, переключение на 1-й", async () => {
    const { calls } = installFakeApi();
    const user = userEvent.setup();
    renderAt("/tok/start/11");
    const table = await screen.findByRole("table");
    expect(calls).toContain("/api/live/v1/events/tok/groups/11/start-list/?run=2");
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent(/^7☆Альфа Анна ТестовнаСШ Север201247\.78$/);
    expect(rows[2]).toHaveTextContent(/^9☆Бета Вера Тестовна.*2013\d\d:\d\d$/);
    await user.click(screen.getByRole("tab", { name: "1 заезд" }));
    await waitFor(() => expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2));
    expect(calls).toContain("/api/live/v1/events/tok/groups/11/start-list/?run=1");
  });

  it("однозаездная группа — без переключателя", async () => {
    installFakeApi();
    renderAt("/tok/start/14");
    expect(await screen.findByText(/Мастерс · 3 участников/)).toBeInTheDocument();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
  });
});

describe("ошибки трансляции", () => {
  it("410 — закрыта, опрос остановлен", async () => {
    const { fetchMock } = installFakeApi(() => ({ status: 410, body: { detail: "Закрыта" } }));
    renderAt("/tok");
    expect(await screen.findByRole("heading")).toHaveTextContent("Трансляция закрыта");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("404 — не найдена", async () => {
    installFakeApi();
    renderAt("/nope");
    expect(await screen.findByRole("heading")).toHaveTextContent("Трансляция не найдена");
  });
});
