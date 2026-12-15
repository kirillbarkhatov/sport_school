import { useLive } from "./context";
import { usePoll } from "./usePoll";

/** Таблица группы: опрашивается вместе с событием, ETag на свою ссылку. */
export function useGroupTable(groupId: number | null) {
  const { api, token } = useLive();
  return usePoll(groupId == null ? null : `table:${token}:${groupId}`, (signal) => api.groupTable(groupId!, signal));
}

export function useStartList(groupId: number | null, run: 1 | 2 | undefined) {
  const { api, token } = useLive();
  return usePoll(groupId == null ? null : `start:${token}:${groupId}:${run ?? ""}`, (signal) =>
    api.startList(groupId!, run, signal),
  );
}
