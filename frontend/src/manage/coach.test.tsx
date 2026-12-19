import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { me } from "./testData";

const coachMe = { ...me, user: { ...me.user, roles: ["coach"] }, features: { ...me.features, coach_view: true, coach_only: true } };
const overview = {
  today: [
    {
      id: 11,
      start: "2026-12-19T12:00:00+03:00",
      duration: 90,
      group: "Моя группа",
      location: "Снежком",
      attendees: [{ athlete_id: 1, name: "Альфова Синтетик", status: "unknown" }],
    },
  ],
  groups: [
    {
      id: 1,
      name: "Моя группа",
      athletes: [
        {
          id: 1,
          name: "Альфова Синтетик",
          documents: [
            { type: "medical_certificate", label: "Медицинская справка", status: "expired", text: "истёк 01.12.2026", valid_until: "2026-12-01", link_id: 1, has_file: true, paper_original: false },
          ],
        },
      ],
    },
  ],
  starts: [{ id: 7, name: "Синтетический старт", date: "2026-12-29", athletes: ["Альфова Синтетик"] }],
};

describe("вид тренера", () => {
  it("тренер видит только «Тренировки» и отмечает посещаемость", async () => {
    const calls: { url: string; body?: unknown }[] = [];
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      if (url.includes("/attendance/")) return new Response(JSON.stringify({ athlete_id: 1, status: "confirmed" }), { status: 200 });
      return new Response(JSON.stringify(url.includes("/me/") ? coachMe : overview), { status: 200 });
    });
    render(
      <MemoryRouter>
        <ManageApp api={new ManageApi(fetchImpl)} />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { name: "Сегодня" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Состав" })).toBeNull();
    expect(screen.getByText("Медицинская справка: истёк 01.12.2026")).toBeInTheDocument();
    expect(screen.getByText("Синтетический старт")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Альфова Синтетик: Был" }));
    await waitFor(() => expect(screen.getByRole("radio", { name: "Альфова Синтетик: Был" })).toHaveAttribute("aria-checked", "true"));
    expect(calls.find((c) => c.url.includes("/coach/classes/11/attendance/"))!.body).toEqual({ athlete_id: 1, status: "confirmed" });
  });
});
