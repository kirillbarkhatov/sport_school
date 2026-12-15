import { Link } from "react-router";
import { Banners } from "./Banners";
import { ago } from "./format";
import { useLive } from "./context";
import { eventStatus } from "./phase";
import { useNow } from "./usePoll";

/** Шапка экранов: статус (LIVE · N ЗАЕЗД / ПАУЗА / ИТОГ), «обновлено N с назад», название. */
export function Header({ back, compact = false }: { back?: string; compact?: boolean }) {
  const { event, updatedAt, stale } = useLive();
  const now = useNow();
  const status = eventStatus(event);
  return (
    <header className={compact ? "hdr hdr-compact" : "hdr"}>
      <div className="hdr-row">
        {back && (
          <Link to={back} className="hdr-back" aria-label="Назад">
            ‹
          </Link>
        )}
        <p className="eyebrow" data-testid="status">
          {status.live && <span className="live-dot" aria-hidden />}
          {status.text}
          {updatedAt != null && (
            <span className={stale ? "hdr-upd hdr-stale" : "hdr-upd"}>
              {" · обновлено "}
              {ago(updatedAt, now)}
            </span>
          )}
        </p>
      </div>
      <h1 className={compact ? "title title-s" : "title"}>{event.title}</h1>
      <Banners />
    </header>
  );
}
