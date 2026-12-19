import type { RosterRow } from "./api";

const PROBLEM = new Set(["expiring", "expired", "missing", "no_date"]);
const norm = (s: string) => s.toLowerCase().replace(/ё/g, "е");

export function matches(row: RosterRow, query: string, group: string, filter: string): boolean {
  if (group && row.age_group !== group) return false;
  if (query && !norm(`${row.surname} ${row.name} ${row.middlename}`).includes(norm(query.trim()))) return false;
  if (filter === "attention") return row.attention;
  if (filter === "no_file") return row.no_file;
  if (filter === "duplicate") return row.duplicate;
  if (filter) return row.documents.some((d) => d.type === filter && PROBLEM.has(d.status));
  return true;
}

