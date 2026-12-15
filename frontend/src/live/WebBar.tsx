import { Link } from "react-router";
import { getTelegram, telegramAppUrl } from "../telegram";

/** Экран 15: в браузере — своя шапка и полоса «Открыть в Telegram»; в Telegram шапку рисует клиент. */
export function WebBar({ token }: { token: string }) {
  if (getTelegram()) return null;
  const app = telegramAppUrl();
  return (
    <>
      <header className="web-bar">
        <Link to={`/${encodeURIComponent(token)}`} className="web-brand">
          <span className="web-logo" aria-hidden>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M3 20l7-12 4 6 2-3 5 9z" />
            </svg>
          </span>
          Онлайн-результаты
        </Link>
      </header>
      {app && (
        <a className="web-promo" href={`${app}?startapp=${encodeURIComponent(token)}`}>
          <span>
            <b>Открыть в Telegram</b> — трансляция в приложении
          </span>
          <span className="web-promo-go">Открыть ›</span>
        </a>
      )}
    </>
  );
}
