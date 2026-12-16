import { useEffect } from "react";
import type { GroupSummary } from "../api/client";
import { phaseLabel, progressText } from "./phase";

/** Экран 8 «Шторка групп»: все группы со статусом и прогрессом, по листам протокола. */
export function GroupsDrawer({
  groups,
  selectedId,
  focusId = null,
  onSelect,
  onClose,
}: {
  groups: GroupSummary[];
  selectedId: number | null;
  /** Группа, которая едет сейчас: только у неё отметка LIVE (B17). */
  focusId?: number | null;
  onSelect: (id: number) => void;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const sheets = [...new Set(groups.map((g) => g.sheet_name))];
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <section
        className="sheet"
        role="dialog"
        aria-modal="true"
        aria-label="Группы"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet-grip" aria-hidden />
        <header className="sheet-head">
          <h2>
            Группы · <span className="muted">{groups.length}</span>
          </h2>
          <button type="button" className="link-btn" onClick={onClose}>
            Готово
          </button>
        </header>
        {sheets.map((sheet) => (
          <div key={sheet}>
            {sheets.length > 1 && <p className="sheet-sub">{sheet}</p>}
            <ul className="sheet-list">
              {groups
                .filter((g) => g.sheet_name === sheet)
                .map((g) => {
                  const phase = phaseLabel(g);
                  const p = progressText(g);
                  return (
                    <li key={g.id}>
                      <button
                        type="button"
                        className={g.id === selectedId ? "sheet-row sheet-row-on" : "sheet-row"}
                        onClick={() => onSelect(g.id)}
                      >
                        <span className="sheet-name">
                          {g.id === focusId && <span className="live-dot" aria-label="сейчас едут" />}
                          {g.name}
                        </span>
                        <span className={`phase phase-${phase.tone}`}>{phase.text}</span>
                        <span className="mono muted sheet-prog" title={p.main}>
                          {p.short}
                        </span>
                      </button>
                    </li>
                  );
                })}
            </ul>
          </div>
        ))}
      </section>
    </div>
  );
}
