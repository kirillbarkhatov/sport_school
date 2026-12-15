import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { installFakeApi } from "./test/fakeApi";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("App", () => {
  afterEach(() => {
    delete window.Telegram;
    vi.unstubAllGlobals();
  });

  it("открывает трансляцию по токену из пути", async () => {
    const { calls } = installFakeApi();
    renderAt("/tok");
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Тестовый кубок");
    expect(calls[0]).toBe("/api/live/v1/events/tok/");
  });

  it("без токена — расписание", async () => {
    installFakeApi();
    renderAt("/");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Расписание");
    expect(await screen.findByRole("region", { name: "Ближайшие старты" })).toBeInTheDocument();
  });

  it("в Telegram переходит по startapp", async () => {
    const { calls } = installFakeApi();
    window.Telegram = {
      WebApp: {
        initData: "query_id=1",
        initDataUnsafe: { start_param: "tok" },
        themeParams: {},
        ready() {},
        expand() {},
        onEvent() {},
        offEvent() {},
      },
    };
    renderAt("/");
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Тестовый кубок");
    expect(calls[0]).toBe("/api/live/v1/events/tok/");
  });
});
