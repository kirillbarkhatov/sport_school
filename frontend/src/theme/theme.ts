import { getTelegram, type TelegramWebApp, type ThemeParams } from "../telegram";

export type Theme = "dark" | "light";

/** Светлый ли цвет #rrggbb (по относительной яркости). */
export function isLightColor(hex: string): boolean {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m || !m[1]) return false;
  const n = parseInt(m[1], 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140;
}

/** Тема: в Telegram — по colorScheme/themeParams, в браузере — prefers-color-scheme. */
export function resolveTheme(tg: TelegramWebApp | null, prefersDark: boolean): Theme {
  if (tg) {
    if (tg.colorScheme) return tg.colorScheme;
    if (tg.themeParams.bg_color) return isLightColor(tg.themeParams.bg_color) ? "light" : "dark";
  }
  return prefersDark ? "dark" : "light";
}

/** Цвета Telegram, которые перекрывают токены, чтобы Mini App сливался с клиентом. */
export function telegramOverrides(params: ThemeParams): Record<string, string> {
  const out: Record<string, string> = {};
  if (params.bg_color) out["--bg"] = params.bg_color;
  if (params.secondary_bg_color) out["--surface"] = params.secondary_bg_color;
  if (params.text_color) out["--text"] = params.text_color;
  if (params.hint_color) out["--muted"] = params.hint_color;
  return out;
}

export function applyTheme(root: HTMLElement = document.documentElement): () => void {
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  const apply = () => {
    const tg = getTelegram();
    root.dataset.theme = resolveTheme(tg, media ? media.matches : true);
    for (const [k, v] of Object.entries(tg ? telegramOverrides(tg.themeParams) : {})) {
      root.style.setProperty(k, v);
    }
  };
  apply();
  const tg = getTelegram();
  tg?.onEvent("themeChanged", apply);
  media?.addEventListener?.("change", apply);
  return () => {
    tg?.offEvent("themeChanged", apply);
    media?.removeEventListener?.("change", apply);
  };
}
