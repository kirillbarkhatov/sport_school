// Минимальная типизация Telegram WebApp: только то, чем пользуется приложение.
export type ThemeParams = {
  bg_color?: string;
  text_color?: string;
  hint_color?: string;
  link_color?: string;
  button_color?: string;
  button_text_color?: string;
  secondary_bg_color?: string;
};

export type TelegramWebApp = {
  initData: string;
  colorScheme?: "light" | "dark";
  themeParams: ThemeParams;
  initDataUnsafe?: { start_param?: string };
  ready(): void;
  expand(): void;
  onEvent(event: "themeChanged", handler: () => void): void;
  offEvent(event: "themeChanged", handler: () => void): void;
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

/** WebApp, если страница открыта внутри Telegram (initData не пустой), иначе null. */
export function getTelegram(): TelegramWebApp | null {
  const app = window.Telegram?.WebApp;
  return app && app.initData ? app : null;
}

/** Параметр startapp из ссылки t.me/<бот>/<app>?startapp=<token>. */
export function getStartParam(): string | null {
  return getTelegram()?.initDataUnsafe?.start_param || null;
}

/** Адрес Mini App (t.me/<бот>/<app>) — Django подставляет его в оболочку /live/ (meta tg-app-url). */
export function telegramAppUrl(): string | null {
  const content = document.querySelector<HTMLMetaElement>('meta[name="tg-app-url"]')?.content?.trim();
  return content && /^https:\/\/t\.me\//.test(content) ? content : null;
}
