import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "./App";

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
  });

  it("открывает трансляцию по токену из пути", () => {
    renderAt("/abc123");
    expect(screen.getByTestId("token")).toHaveTextContent("abc123");
  });

  it("без токена — сообщение «не найдена»", () => {
    renderAt("/");
    expect(screen.getByRole("heading")).toHaveTextContent("Трансляция не найдена");
  });

  it("в Telegram переходит по startapp", () => {
    window.Telegram = {
      WebApp: {
        initData: "query_id=1",
        initDataUnsafe: { start_param: "tok42" },
        themeParams: {},
        ready() {},
        expand() {},
        onEvent() {},
        offEvent() {},
      },
    };
    renderAt("/");
    expect(screen.getByTestId("token")).toHaveTextContent("tok42");
  });
});
