import { useOutletContext } from "react-router";
import type { LiveApi, LiveEvent } from "../api/client";

export interface LiveContext {
  token: string;
  api: LiveApi;
  event: LiveEvent;
  updatedAt: number | null;
  /** Последний опрос не удался (данные на экране — с прошлого ответа). */
  stale: boolean;
  /** Запросить данные сразу. */
  refresh: () => void;
}

export function useLive(): LiveContext {
  return useOutletContext<LiveContext>();
}
