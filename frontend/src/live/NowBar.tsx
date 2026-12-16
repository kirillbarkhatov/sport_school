import { Link, useMatch, useSearchParams } from "react-router";
import type { LiveEvent } from "../api/client";
import { focusGroup } from "./phase";

/**
 * B17: плашка «Сейчас едут: группа · заезд» — одно нажатие возвращает на Live текущей группы.
 * Видна, когда смотришь другую группу или другой экран трансляции; на Live текущей группы не нужна.
 */
export function NowBar({ token, event }: { token: string; event: LiveEvent }) {
  const atLive = useMatch("/:token") != null;
  const [params] = useSearchParams();
  const now = focusGroup(event);
  if (!now) return null;
  const pinned = Number(params.get("g"));
  if (atLive && (!pinned || pinned === now.group.id)) return null;
  return (
    <div className="now-bar-wrap">
      <Link className="now-bar" to={`/${encodeURIComponent(token)}`} aria-label="Вернуться к текущему старту">
        <span className="live-dot" aria-hidden />
        <span className="now-bar-text">
          Сейчас едут: <b>{now.group.name}</b>
          {now.group.single_run ? "" : ` · ${now.run} заезд`}
        </span>
        <span aria-hidden>›</span>
      </Link>
    </div>
  );
}
