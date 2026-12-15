import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import type { GroupTable } from "../api/client";
import { useLive } from "../live/context";
import { GroupTabs } from "../live/GroupTabs";
import { Header } from "../live/Header";
import { ResultTable } from "../live/ResultTable";
import { useGroupTable } from "../live/useGroup";

type View = "now" | "run1";

/** Экран 7 «Полная таблица»: места, заезды, итог или отставание; ждущие и сошедшие — отдельными блоками. */
export function TablePage() {
  const { event } = useLive();
  const navigate = useNavigate();
  const groupId = Number(useParams().groupId);
  const group = event.groups.find((g) => g.id === groupId);
  const table = useGroupTable(group ? groupId : null);
  const [view, setView] = useState<View>("now");

  if (!group) {
    return (
      <main className="page">
        <Header back=".." compact />
        <p className="muted">Группа не найдена.</p>
      </main>
    );
  }
  const data: GroupTable | null = table.data;
  const afterRun1 = data?.after_run1 ?? [];
  const rows = view === "run1" && afterRun1.length ? afterRun1 : (data?.rows ?? []);
  const twoRuns = !group.single_run;

  return (
    <main className="page page-wide">
      <Header back={`..?g=${group.id}`} compact />
      <GroupTabs groups={event.groups} selectedId={group.id} onSelect={(id) => navigate(`../table/${id}`)} />
      {afterRun1.length > 0 && (
        <div className="seg" role="tablist" aria-label="Таблица">
          <button type="button" role="tab" aria-selected={view === "now"} onClick={() => setView("now")}>
            Сейчас
          </button>
          <button type="button" role="tab" aria-selected={view === "run1"} onClick={() => setView("run1")}>
            После 1-го заезда
          </button>
        </div>
      )}
      {!data ? (
        <p className="muted" role="status">
          Таблица загружается…
        </p>
      ) : rows.length === 0 ? (
        <p className="muted">Участников пока нет.</p>
      ) : (
        <ResultTable
          key={view}
          rows={rows}
          twoRuns={twoRuns && view === "now"}
          totalLabel={view === "run1" ? "Итог" : undefined}
        />
      )}
      <p className="legend muted">
        <span className="best">●</span> лучшее время заезда
        {twoRuns && (
          <>
            {" · "}
            <span className="delta delta-up">▲</span>
            <span className="delta delta-down">▼</span> места после 2-го заезда
          </>
        )}
      </p>
    </main>
  );
}
