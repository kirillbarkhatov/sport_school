/** Избранное: формат хранения и ключи (B8). */

export interface FavAthlete {
  key: string;
  full_name: string;
  birth_year: number | null;
  club: string;
}

export interface FavState {
  athletes: FavAthlete[];
  clubs: string[];
}

export const EMPTY: FavState = { athletes: [], clubs: [] };

export function norm(text: string): string {
  return text.toLowerCase().replace(/ё/g, "е").replace(/\s+/g, " ").trim();
}

export function athleteKey(a: { full_name: string; birth_year: number | null }): string {
  return `${norm(a.full_name)}|${a.birth_year ?? ""}`;
}

export function parseFavorites(raw: string | null): FavState {
  if (!raw) return EMPTY;
  try {
    const data = JSON.parse(raw) as Partial<FavState>;
    const athletes = Array.isArray(data.athletes)
      ? data.athletes.filter((a): a is FavAthlete => typeof a?.full_name === "string").map((a) => ({
          ...a,
          key: athleteKey(a),
        }))
      : [];
    const clubs = Array.isArray(data.clubs) ? data.clubs.filter((c): c is string => typeof c === "string") : [];
    return { athletes, clubs };
  } catch {
    return EMPTY;
  }
}

