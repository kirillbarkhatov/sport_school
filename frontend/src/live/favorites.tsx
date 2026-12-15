import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { getTelegram } from "../telegram";
import { EMPTY, athleteKey, norm, parseFavorites, type FavState } from "./favStore";

/**
 * Избранное (B8): спортсмены и клубы. В Telegram — CloudStorage (синхронизируется между устройствами
 * пользователя), в браузере — localStorage. На сервер ничего не уходит.
 *
 * Спортсмен узнаётся по ФИО и году рождения (между трансляциями стартовый номер меняется), клуб — по названию.
 */

const KEY = "favorites_v1";

interface Store {
  load(): Promise<string | null>;
  save(value: string): void;
}

function cloudStore(): Store | null {
  const tg = getTelegram();
  const cloud = tg?.CloudStorage;
  if (!cloud || (tg?.isVersionAtLeast && !tg.isVersionAtLeast("6.9"))) return null;
  return {
    load: () => new Promise((resolve) => cloud.getItem(KEY, (error, value) => resolve(error ? null : (value ?? null)))),
    save: (value) => cloud.setItem(KEY, value),
  };
}

const localStore: Store = {
  load: async () => {
    try {
      return window.localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  save: (value) => {
    try {
      window.localStorage.setItem(KEY, value);
    } catch {
      // приватный режим — избранное живёт до закрытия вкладки
    }
  },
};

interface FavApi extends FavState {
  isAthlete(a: { full_name: string; birth_year: number | null }): boolean;
  isClub(club: string): boolean;
  /** Спортсмен отмечен сам или через клуб. */
  isMarked(a: { full_name: string; birth_year: number | null; club: string }): boolean;
  toggleAthlete(a: { full_name: string; birth_year: number | null; club: string }): void;
  toggleClub(club: string): void;
  count: number;
}

const FavContext = createContext<FavApi | null>(null);

export function FavoritesProvider({ children }: { children: ReactNode }) {
  const store = useMemo(() => cloudStore() ?? localStore, []);
  const [state, setState] = useState<FavState>(EMPTY);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    void store.load().then((raw) => {
      if (!alive) return;
      setState((prev) => (prev === EMPTY ? parseFavorites(raw) : prev));
      setLoaded(true);
    });
    return () => {
      alive = false;
    };
  }, [store]);

  useEffect(() => {
    if (loaded) store.save(JSON.stringify(state));
  }, [state, loaded, store]);

  const athleteKeys = useMemo(() => new Set(state.athletes.map((a) => a.key)), [state.athletes]);
  const clubKeys = useMemo(() => new Set(state.clubs.map(norm)), [state.clubs]);

  const toggleAthlete = useCallback((a: { full_name: string; birth_year: number | null; club: string }) => {
    const key = athleteKey(a);
    setState((prev) => ({
      ...prev,
      athletes: prev.athletes.some((x) => x.key === key)
        ? prev.athletes.filter((x) => x.key !== key)
        : [...prev.athletes, { key, full_name: a.full_name, birth_year: a.birth_year, club: a.club }],
    }));
  }, []);

  const toggleClub = useCallback((club: string) => {
    const key = norm(club);
    if (!key) return;
    setState((prev) => ({
      ...prev,
      clubs: prev.clubs.some((c) => norm(c) === key) ? prev.clubs.filter((c) => norm(c) !== key) : [...prev.clubs, club],
    }));
  }, []);

  const api = useMemo<FavApi>(() => {
    const isAthlete = (a: { full_name: string; birth_year: number | null }) => athleteKeys.has(athleteKey(a));
    const isClub = (club: string) => clubKeys.has(norm(club));
    return {
      ...state,
      isAthlete,
      isClub,
      isMarked: (a) => isAthlete(a) || isClub(a.club),
      toggleAthlete,
      toggleClub,
      count: state.athletes.length + state.clubs.length,
    };
  }, [state, athleteKeys, clubKeys, toggleAthlete, toggleClub]);

  return <FavContext.Provider value={api}>{children}</FavContext.Provider>;
}

const FALLBACK: FavApi = {
  ...EMPTY,
  isAthlete: () => false,
  isClub: () => false,
  isMarked: () => false,
  toggleAthlete: () => {},
  toggleClub: () => {},
  count: 0,
};

// eslint-disable-next-line react-refresh/only-export-components
export function useFavorites(): FavApi {
  return useContext(FavContext) ?? FALLBACK;
}

/** Кнопка ★ у спортсмена. */
export function FavStar({ athlete }: { athlete: { full_name: string; birth_year: number | null; club: string } }) {
  const fav = useFavorites();
  const on = fav.isAthlete(athlete);
  return (
    <button
      type="button"
      className={on ? "star star-on" : "star"}
      aria-pressed={on}
      aria-label={on ? `Убрать из избранного: ${athlete.full_name}` : `В избранное: ${athlete.full_name}`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        fav.toggleAthlete(athlete);
      }}
    >
      {on ? "★" : "☆"}
    </button>
  );
}
