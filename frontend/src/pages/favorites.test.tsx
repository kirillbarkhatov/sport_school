import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { athleteKey, parseFavorites } from "../live/favStore";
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
  window.localStorage.clear();
  delete window.Telegram;
});

describe("★ Избранное", () => {
  it("отметка в таблице подсвечивает на всех экранах и сохраняется в браузере", async () => {
    installFakeApi();
    const user = userEvent.setup();
    const { unmount } = renderAt("/tok/table/11");
    await screen.findByRole("table");
    await user.click(screen.getByRole("button", { name: "В избранное: Ёта Елена Тестовна" }));
    const row = screen.getByText("Ёта Елена Тестовна").closest("tr")!;
    expect(row).toHaveClass("row-fav");
    expect(screen.getByRole("link", { name: "Избранное" })).toHaveTextContent("★ 1");
    await waitFor(() => expect(window.localStorage.getItem("favorites_v1")).toContain("Ёта Елена Тестовна"));
    unmount();

    // экран Live после перезапуска: отмеченный подсвечен в топе
    renderAt("/tok");
    const now = await screen.findByRole("region", { name: "Сейчас в группе" });
    await waitFor(() =>
      expect(within(now).getByText("Ёта Елена Тестовна").closest("li")).toHaveClass("row-fav"),
    );
  });

  it("экран 9: отмеченные и клубы трансляции; клуб подсвечивает всех его спортсменов", async () => {
    installFakeApi();
    const user = userEvent.setup();
    renderAt("/tok/fav");
    expect(await screen.findByText("Здесь будут отмеченные")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "СШ Север" }));
    const section = await screen.findByRole("region", { name: "Девушки 2012–2013" });
    expect(section).toHaveTextContent("Альфа Анна Тестовна");
    expect(screen.getByRole("button", { name: "★ СШ Север" })).toHaveAttribute("aria-pressed", "true");
  });

  it("экран 14: убрать по одному", async () => {
    window.localStorage.setItem(
      "favorites_v1",
      JSON.stringify({ athletes: [{ full_name: "Альфа Анна Тестовна", birth_year: 2012, club: "СШ Север" }], clubs: ["СШ Юг"] }),
    );
    installFakeApi();
    const user = userEvent.setup();
    renderAt("/favorites");
    const athletes = await screen.findByRole("region", { name: "Спортсмены" });
    await user.click(within(athletes).getByRole("button", { name: "Убрать" }));
    expect(screen.queryByRole("region", { name: "Спортсмены" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Клубы" })).toHaveTextContent("СШ Юг");
  });

  it("в Telegram — CloudStorage", async () => {
    const stored: Record<string, string> = {
      favorites_v1: JSON.stringify({ athletes: [], clubs: ["СШ Север"] }),
    };
    window.Telegram = {
      WebApp: {
        initData: "query_id=1",
        themeParams: {},
        ready() {},
        expand() {},
        onEvent() {},
        offEvent() {},
        isVersionAtLeast: () => true,
        CloudStorage: {
          getItem: (key, cb) => cb(null, stored[key]),
          setItem: (key, value, cb) => {
            stored[key] = value;
            cb?.(null, true);
          },
        },
      },
    };
    installFakeApi();
    renderAt("/tok/table/11");
    await screen.findByRole("table");
    await waitFor(() => expect(screen.getByText("Альфа Анна Тестовна").closest("tr")).toHaveClass("row-fav"));
    expect(window.localStorage.getItem("favorites_v1")).toBeNull();
  });
});

describe("формат избранного", () => {
  it("ключ по ФИО и году, мусор отбрасывается", () => {
    expect(athleteKey({ full_name: "  Ёта  Елена ", birth_year: 2012 })).toBe("ета елена|2012");
    expect(parseFavorites("не json")).toEqual({ athletes: [], clubs: [] });
    expect(parseFavorites(JSON.stringify({ athletes: [{ x: 1 }], clubs: [1, "Клуб"] }))).toEqual({
      athletes: [],
      clubs: ["Клуб"],
    });
  });
});
