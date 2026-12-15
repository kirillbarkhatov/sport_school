import { useEffect, useRef, useState } from "react";
import { LiveApiError, type Fetched } from "../api/client";

export const POLL_INTERVAL_MS = 3000;
const MAX_BACKOFF_MS = 30000;

export interface PollState<T> {
  data: T | null;
  error: LiveApiError | Error | null;
  /** Когда сервер последний раз ответил (200 или 304), мс epoch. */
  updatedAt: number | null;
  /** 404/410: опрос остановлен. */
  final: boolean;
}

export interface Poll<T> extends PollState<T> {
  /** Запросить сразу, не дожидаясь интервала (кнопка «Сейчас»). */
  refresh: () => void;
}

type Loader<T> = (signal: AbortSignal) => Promise<Fetched<T>>;

/**
 * Опрос с ETag (ADR-0001): раз в 3 с, пока вкладка видна. Ошибка сети не стирает данные —
 * повтор с нарастающей паузой; при возврате сети или вкладки — запрос сразу. 404/410 — стоп.
 * `key` — что опрашивается; при смене ключа состояние сбрасывается.
 */
export function usePoll<T>(key: string | null, load: Loader<T>, interval = POLL_INTERVAL_MS): Poll<T> {
  const [state, setState] = useState<PollState<T> & { key: string | null }>({
    key,
    data: null,
    error: null,
    updatedAt: null,
    final: false,
  });
  const loadRef = useRef(load);
  const wakeRef = useRef<() => void>(() => {});
  useEffect(() => {
    loadRef.current = load;
  });

  useEffect(() => {
    if (key == null) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | null = null;
    let failures = 0;

    const schedule = (delay: number) => {
      clearTimeout(timer);
      if (!stopped) timer = setTimeout(tick, delay);
    };

    async function tick() {
      if (stopped) return;
      if (document.visibilityState === "hidden") return; // продолжим на visibilitychange
      controller?.abort();
      controller = new AbortController();
      try {
        const result = await loadRef.current(controller.signal);
        if (stopped) return;
        failures = 0;
        setState((prev) => ({
          key,
          data: result.changed || prev.key !== key ? result.data : (prev.data ?? result.data),
          error: null,
          updatedAt: Date.now(),
          final: false,
        }));
        schedule(interval);
      } catch (err) {
        if (stopped || (err instanceof DOMException && err.name === "AbortError")) return;
        const error = err instanceof Error ? err : new Error(String(err));
        const final = error instanceof LiveApiError && error.isFinal;
        setState((prev) => ({ ...(prev.key === key ? prev : { data: null, updatedAt: null }), key, error, final }));
        if (final) {
          stopped = true;
          return;
        }
        failures += 1;
        schedule(Math.min(interval * 2 ** failures, MAX_BACKOFF_MS));
      }
    }

    const wake = () => {
      if (document.visibilityState !== "hidden") schedule(0);
    };
    wakeRef.current = wake;
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    schedule(0);
    return () => {
      stopped = true;
      clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
    };
  }, [key, interval]);

  const [refresh] = useState(() => () => wakeRef.current());
  if (state.key !== key) return { data: null, error: null, updatedAt: null, final: false, refresh };
  return { ...state, refresh };
}

/** Текущее время, обновляется раз в секунду — для «обновлено N с назад». */
export function useNow(step = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), step);
    return () => clearInterval(id);
  }, [step]);
  return now;
}
