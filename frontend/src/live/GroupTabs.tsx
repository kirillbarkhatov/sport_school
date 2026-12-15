import { useState } from "react";
import type { GroupSummary } from "../api/client";
import { GroupsDrawer } from "./GroupsDrawer";
import { isRunning } from "./phase";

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
  const preferred = [
    ...groups.filter((g) => g.id === selectedId),
    ...groups.filter((g) => g.id !== selectedId && isRunning(g)),
    ...groups.filter((g) => g.id !== selectedId && !isRunning(g)),
  ];
  const shown = new Set(preferred.slice(0, VISIBLE).map((g) => g.id));
  const hidden = groups.length - shown.size;
  return (
    <nav className="tabs" aria-label="Группы">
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
            {isRunning(g) && <span className="live-dot" aria-hidden />}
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
