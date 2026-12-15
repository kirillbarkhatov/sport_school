import type { LiveEvent } from "../api/client";
import { useLive } from "./context";
import { clock, runText } from "./format";
import { useNow } from "./usePoll";

const CORRECTION_TTL_MS = 10 * 60 * 1000;

/** Экран 16: плашки над данными — пауза, нет связи, правка судьи, старт завершён. */
export function Banners() {
  const { event, stale, updatedAt, refresh } = useLive();
  const now = useNow();
  const correction = visibleCorrection(event, now);
  const ended = event.finished || event.status === "finished";
  return (
    <div className="banners" aria-live="polite">
      {stale && (
        <section className="banner" aria-label="Нет связи">
          <span className="banner-icon" aria-hidden>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M2 8.5a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0M12 19h.01M3 3l18 18" />
            </svg>
          </span>
          <div className="banner-body">
            <div className="banner-title">Нет связи</div>
            <div className="banner-text">
              {updatedAt ? `Показаны данные на ${clock(new Date(updatedAt).toISOString(), true)}. ` : ""}
              Повторяем автоматически.
            </div>
          </div>
          <button type="button" className="btn-small" onClick={refresh}>
            Сейчас
          </button>
        </section>
      )}
      {!ended && event.status === "paused" && (
        <section className="banner banner-warn" aria-label="Пауза">
          <span className="banner-icon" aria-hidden>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
              <rect x="6" y="5" width="4" height="14" rx="1" />
              <rect x="14" y="5" width="4" height="14" rx="1" />
            </svg>
          </span>
          <div className="banner-body">
            <div className="banner-title">Трансляция на паузе</div>
            <div className="banner-text">Результаты ниже актуальны. Продолжим, как только возобновится старт.</div>
          </div>
        </section>
      )}
      {correction && (
        <section className="banner banner-fix" aria-label="Правка судьи">
          <span className="banner-icon" aria-hidden>
            !
          </span>
          <div className="banner-body">
            <div className="banner-title">Результат исправлен судьёй</div>
            <div className="banner-text">
              {correction.full_name} · {correction.run} заезд
            </div>
          </div>
          <div className="fix-diff">
            <div>
              <small>было</small>
              <span className="mono fix-before">{runText(correction.before) || "—"}</span>
            </div>
            <span className="muted" aria-hidden>
              →
            </span>
            <div>
              <small>стало</small>
              <span className="mono fix-after">
                {runText(correction.after) || "—"}
                {correction.place ? ` · ${correction.place} м.` : ""}
              </span>
            </div>
          </div>
        </section>
      )}
      {ended && (
        <section className="banner banner-ok" aria-label="Старт завершён">
          <span className="banner-icon" aria-hidden>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
              <path d="M5 12l5 5 9-10" />
            </svg>
          </span>
          <div className="banner-body">
            <div className="banner-title">Старт завершён</div>
            <div className="banner-text">Итоги предварительные до утверждения протокола</div>
          </div>
        </section>
      )}
    </div>
  );
}

function visibleCorrection(event: LiveEvent, now: number) {
  const c = event.live.correction;
  if (!c) return null;
  const at = Date.parse(c.at);
  return Number.isNaN(at) || now - at > CORRECTION_TTL_MS ? null : c;
}
