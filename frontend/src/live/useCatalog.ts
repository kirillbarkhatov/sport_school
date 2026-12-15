import { useEffect, useState } from "react";
import { fetchCatalog } from "../api/client";

type CatalogPath = Parameters<typeof fetchCatalog>[0];

/** Данные каталога: запрос при открытии и раз в 30 с (сервер кэширует их на 30 с). null-путь — без запроса. */
export function useCatalog<T>(path: CatalogPath | null, refreshMs = 30000) {
  const [state, setState] = useState<{ path: CatalogPath | null; data: T | null; error: boolean }>({
    path,
    data: null,
    error: false,
  });
  useEffect(() => {
    if (path == null) return;
    const controller = new AbortController();
    const load = () =>
      fetchCatalog<T>(path, controller.signal)
        .then((data) => setState({ path, data, error: false }))
        .catch((err: unknown) => {
          if (!(err instanceof DOMException && err.name === "AbortError")) {
            setState((prev) => ({ path, data: prev.path === path ? prev.data : null, error: true }));
          }
        });
    void load();
    const id = setInterval(load, refreshMs);
    return () => {
      controller.abort();
      clearInterval(id);
    };
  }, [path, refreshMs]);
  return state.path === path ? state : { path, data: null, error: false };
}
