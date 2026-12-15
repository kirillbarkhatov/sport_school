import { describe, expect, it } from "vitest";
import type { TelegramWebApp } from "../telegram";
import { isLightColor, resolveTheme, telegramOverrides } from "./theme";

const tg = (over: Partial<TelegramWebApp>): TelegramWebApp => ({
  initData: "x",
  themeParams: {},
  ready() {},
  expand() {},
  onEvent() {},
  offEvent() {},
  ...over,
});

describe("resolveTheme", () => {
  it("в браузере следует prefers-color-scheme", () => {
    expect(resolveTheme(null, true)).toBe("dark");
    expect(resolveTheme(null, false)).toBe("light");
  });

  it("в Telegram берёт colorScheme клиента, а не системы", () => {
    expect(resolveTheme(tg({ colorScheme: "light" }), true)).toBe("light");
    expect(resolveTheme(tg({ colorScheme: "dark" }), false)).toBe("dark");
  });

  it("без colorScheme определяет тему по bg_color", () => {
    expect(resolveTheme(tg({ themeParams: { bg_color: "#ffffff" } }), true)).toBe("light");
    expect(resolveTheme(tg({ themeParams: { bg_color: "#17212b" } }), false)).toBe("dark");
  });
});

describe("telegramOverrides", () => {
  it("переносит цвета Telegram в токены", () => {
    expect(telegramOverrides({ bg_color: "#111111", text_color: "#eeeeee" })).toEqual({
      "--bg": "#111111",
      "--text": "#eeeeee",
    });
  });
});

describe("isLightColor", () => {
  it("различает светлый и тёмный", () => {
    expect(isLightColor("#f4f6f8")).toBe(true);
    expect(isLightColor("#0d1117")).toBe(false);
    expect(isLightColor("not-a-color")).toBe(false);
  });
});
