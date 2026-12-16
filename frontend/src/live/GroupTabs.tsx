import { useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { GroupSummary } from "../api/client";
import type { LiveContext } from "./context";
import { useFavorites } from "./favorites";
import { GroupsDrawer } from "./GroupsDrawer";
import { focusGroup, isRunning } from "./phase";

const VISIBLE = 3;

/** Чипы групп: выбранная и идущие видны всегда, остальные — в шторке «ещё N ▾». */
export function GroupTabs({
  groups,
  selectedId,
  onSelect,
}: {
  groups: GroupSummary[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const fav = useFavorites();
  const live = useOutletContext<LiveContext | undefined>();
  const focusId = live ? (focusGroup(live.event)?.group.id ?? null) : null;
  const preferred = [
    ...groups.filter((g) => g.id === selectedId),
    ...groups.filter((g) => g.id !== selectedId && g.id === focusId),
    ...groups.filter((g) => g.id !== selectedId && g.id !== focusId && isRunning(g)),
    ...groups.filter((g) => g.id !== selectedId && g.id !== focusId && !isRunning(g)),
  ];
  const shown = new Set(preferred.slice(0, VISIBLE).map((g) => g.id));
  const hidden = groups.length - shown.size;
  return (
    <nav className="tabs" aria-label="Группы">
      {live && fav.count > 0 && (
        <Link to={`/${encodeURIComponent(live.token)}/fav`} className="chip chip-fav" aria-label="Избранное">
          ★ {fav.count}
        </Link>
      )}
      {groups
        .filter((g) => shown.has(g.id))
        .map((g) => (
          <button
            key={g.id}
            type="button"
            className={g.id === selectedId ? "chip chip-on" : "chip"}
            aria-pressed={g.id === selectedId}
            onClick={() => onSelect(g.id)}
          >
            {g.id === focusId && <span className="live-dot" aria-label="сейчас едут" />}
            {g.name}
          </button>
        ))}
      {hidden > 0 && (
        <button type="button" className="chip chip-more" onClick={() => setOpen(true)}>
          ещё {hidden} ▾
        </button>
      )}
      {groups.length > 1 && hidden === 0 && (
        <button type="button" className="chip chip-more" onClick={() => setOpen(true)} aria-label="Все группы">
          ▾
        </button>
      )}
      {open && (
        <GroupsDrawer
          groups={groups}
          selectedId={selectedId}
          focusId={focusId}
          onSelect={(id) => {
            setOpen(false);
            onSelect(id);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </nav>
  );
}
