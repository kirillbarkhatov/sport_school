import { useSearchParams } from "react-router";
import { useLive } from "../live/context";
import { GroupTabs } from "../live/GroupTabs";
import { Header } from "../live/Header";
import { ResultTable } from "../live/ResultTable";
import { usePoll } from "../live/usePoll";

/** Экран 3 «Итоговый протокол»: все группы трансляции, выбор группы чипами. */
export function FinalPage() {
  const { api, token } = useLive();
  const poll = usePoll(`final:${token}`, (signal) => api.final(signal), 30000);
  const [params, setParams] = useSearchParams();
  const groups = poll.data?.groups ?? [];
  const selectedId = Number(params.get("g")) || groups[0]?.group.id || null;
  const selected = groups.find((g) => g.group.id === selectedId) ?? groups[0];
  return (
    <main className="page page-wide">
      <Header back=".." compact />
      {!poll.data ? (
        <p className="muted" role="status">
          Протокол загружается…
        </p>
      ) : !selected ? (
        <p className="muted">В протоколе нет групп.</p>
      ) : (
        <>
          <p className="group-meta muted">{poll.data.finished ? "Итоговый протокол" : "Протокол — старт ещё идёт"}</p>
          <GroupTabs
            groups={groups.map((g) => g.group)}
            selectedId={selected.group.id}
            onSelect={(id) => setParams({ g: String(id) }, { replace: true })}
          />
          <ResultTable key={selected.group.id} rows={selected.rows} twoRuns={!selected.group.single_run} />
        </>
      )}
    </main>
  );
}
