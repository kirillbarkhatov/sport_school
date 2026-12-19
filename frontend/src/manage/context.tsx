import { createContext, useContext } from "react";
import type { ManageApi, Me } from "./api";

export type ManageCtx = {
  api: ManageApi;
  me: Me;
  season: string;
  setSeason: (season: string) => void;
  readOnly: boolean;
  toast: (text: string, undo?: () => void) => void;
};

export const Ctx = createContext<ManageCtx | null>(null);

export function useManage(): ManageCtx {
  const value = useContext(Ctx);
  if (!value) throw new Error("ManageCtx missing");
  return value;
}

export const initials = (surname: string, name: string) => `${surname.slice(0, 1)}${name.slice(0, 1)}`.toUpperCase();

export function formatDate(value?: string | null): string {
  if (!value) return "—";
  const [y, m, d] = value.slice(0, 10).split("-");
  return `${d}.${m}.${y}`;
}

export const STATUS_CLASS: Record<string, string> = {
  ok: "ok",
  expiring: "warn",
  expired: "bad",
  missing: "none",
  no_date: "warn",
  history: "none",
};
