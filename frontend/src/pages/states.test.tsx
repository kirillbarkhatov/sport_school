import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LiveEvent } from "../api/client";
import { App } from "../App";
import { event } from "../test/fixtures";
import { installFakeApi } from "../test/fakeApi";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const withEvent = (patch: Partial<LiveEvent> | ((e: LiveEvent) => LiveEvent)) => {
  const data = typeof patch === "function" ? patch(event) : { ...event, ...patch };
  return (url: URL) => (url.pathname === "/api/live/v1/events/tok/" ? { status: 200, body: data } : undefined);
};

afterEach(() => {
  vi.unstubAllGlobals();
  delete window.Telegram;
  document.head.querySelector('meta[name="tg-app-url"]')?.remove();
});

describe("экран 16 Состояния", () => {
  it("нет сети → плашка; после восстановления данные догоняются без перезагрузки", async () => {
    let mode: "ok" | "down" | "back" = "ok";
    installFakeApi((url) => {
      if (url.pathname !== "/api/live/v1/events/tok/") return undefined;
      if (mode === "down") throw new TypeError("Failed to fetch");
      if (mode === "back") return { status: 200, body: { ...event, version: 43, title: "Тестовый кубок, финал" } };
      return undefined;
    });
    const user = userEvent.setup();
    renderAt("/tok");
    await screen.findByRole("region", { name: "Последний финиш" });
    expect(screen.queryByRole("region", { name: "Нет связи" })).not.toBeInTheDocument();

    mode = "down";
    act(() => {
      window.dispatchEvent(new Event("online")); // любой внеочередной опрос
    });
    const banner = await screen.findByRole("region", { name: "Нет связи" });
    expect(banner).toHaveTextContent(/Показаны данные на \d\d:\d\d:\d\d/);
    // данные с прошлого ответа остаются на экране
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Тестовый кубок, 1 этап");

    mode = "back";
    await user.click(screen.getByRole("button", { name: "Сейчас" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("финал"));
    expect(screen.queryByRole("region", { name: "Нет связи" })).not.toBeInTheDocument();
  });

  it("пауза", async () => {
    installFakeApi(withEvent({ status: "paused" }));
    renderAt("/tok");
    expect(await screen.findByRole("region", { name: "Пауза" })).toHaveTextContent("Трансляция на паузе");
    expect(screen.getByTestId("status")).toHaveTextContent("ПАУЗА");
  });

  it("правка судьи: было → стало, через 10 минут плашка уходит", async () => {
    const at = new Date(Date.now() - 60_000).toISOString();
    const correction = {
      start_number: 5,
      full_name: "Ёта Елена Тестовна",
      club: "СШ Юг",
      birth_year: 2012,
      group_id: 11,
      run: 1,
      before: { ms: 48100, status: null, display: "48.10" },
      after: { ms: 48600, status: null, display: "48.60" },
      place: 2,
      at,
    };
    installFakeApi(withEvent((e) => ({ ...e, live: { ...e.live, correction } })));
    renderAt("/tok");
    const banner = await screen.findByRole("region", { name: "Правка судьи" });
    expect(banner).toHaveTextContent("Ёта Елена Тестовна · 1 заезд");
    expect(banner).toHaveTextContent("было48.10");
    expect(banner).toHaveTextContent("стало48.60 · 2 м.");

    vi.unstubAllGlobals();
    installFakeApi(
      withEvent((e) => ({
        ...e,
        live: { ...e.live, correction: { ...correction, at: new Date(Date.now() - 11 * 60_000).toISOString() } },
      })),
    );
    renderAt("/tok/table/11");
    await screen.findAllByRole("table");
    expect(screen.getAllByRole("region", { name: "Правка судьи" })).toHaveLength(1); // только на первом экране
  });

  it("старт завершён", async () => {
    installFakeApi(withEvent({ finished: true, status: "finished" }));
    renderAt("/tok");
    expect(await screen.findByRole("region", { name: "Старт завершён" })).toHaveTextContent("предварительные");
    expect(screen.getByTestId("status")).toHaveTextContent("ИТОГ");
  });
});

describe("экран 15 Live в браузере", () => {
  it("своя шапка и «Открыть в Telegram» с токеном трансляции", async () => {
    const meta = document.createElement("meta");
    meta.name = "tg-app-url";
    meta.content = "https://t.me/test_bot/live";
    document.head.append(meta);
    installFakeApi();
    renderAt("/tok");
    await screen.findByRole("region", { name: "Последний финиш" });
    expect(screen.getByRole("link", { name: /Онлайн-результаты/ })).toHaveAttribute("href", "/tok");
    expect(screen.getByRole("link", { name: /Открыть в Telegram/ })).toHaveAttribute(
      "href",
      "https://t.me/test_bot/live?startapp=tok",
    );
  });

  it("без адреса Mini App — без полосы; в Telegram — без своей шапки", async () => {
    installFakeApi();
    const { unmount } = renderAt("/tok");
    await screen.findByRole("region", { name: "Последний финиш" });
    expect(screen.queryByRole("link", { name: /Открыть в Telegram/ })).not.toBeInTheDocument();
    unmount();
    window.Telegram = {
      WebApp: {
        initData: "query_id=1",
        themeParams: {},
        ready() {},
        expand() {},
        onEvent() {},
        offEvent() {},
      },
    };
    renderAt("/tok");
    await screen.findByRole("region", { name: "Последний финиш" });
    expect(screen.queryByRole("link", { name: /Онлайн-результаты/ })).not.toBeInTheDocument();
  });
});
