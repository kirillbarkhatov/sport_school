import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { me } from "./testData";

const review = {
  pending: [
    {
      id: 4,
      athlete_id: 1,
      athlete: "Альфова Синтетик",
      doc_type: "medical_certificate",
      label: "Медицинская справка",
      dated: true,
      submitted_by: "Родитель Тест",
      created_at: "2026-12-18T10:00:00Z",
      current: "нет документа",
    },
  ],
  decided: [],
  types: [
    { value: "medical_certificate", label: "Медицинская справка" },
    { value: "insurance", label: "Страховка" },
  ],
  reasons: [{ value: "unreadable", label: "Не читается" }],
};
const access = {
  requests: [
    { user_id: 8, name: "Анна", tg_username: "", age_days: 2, postponed: false, comment: "", suggested_person_id: 5, hints: [{ person_id: 5, name: "Родитель Тест" }] },
  ],
  families: [
    {
      id: 2,
      name: "Семья Тест",
      athletes: ["Альфова Синтетик"],
      representatives: [
        { person_id: 5, name: "Родитель Тест", relation: "Мама", status: "none", status_label: "нет учётной записи", invitation_id: null, invitation_expires: null, user_ids: [] },
      ],
    },
  ],
  statuses: [{ value: "none", label: "нет учётной записи", count: 1 }],
  journal: [],
};

function setup(path: string, routes: Record<string, (body: unknown) => Response>) {
  const calls: { method: string; url: string; body?: unknown }[] = [];
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    const key = `${method} ${url.replace("/api/manage/v1", "").replace(/\?.*$/, "")}`;
    if (routes[key]) return routes[key]!(body);
    const data = url.includes("/me/") ? me : url.includes("/review/") ? review : access;
    return new Response(JSON.stringify(data), { status: 200 });
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <ManageApp api={new ManageApi(fetchImpl)} />
    </MemoryRouter>,
  );
  return calls;
}

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });

describe("кабинет менеджера: проверка загрузок и доступ", () => {
  it("принять справку — без срока сервер отвечает ошибкой, со сроком — принято", async () => {
    let attempts = 0;
    const calls = setup("/review", {
      "POST /review/4/accept/": (body) => {
        attempts += 1;
        return (body as { valid_until?: string }).valid_until
          ? json({ detail: "Документ принят" })
          : json({ detail: "Укажите срок действия." }, 400);
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Принять" }));
    const dialog = await screen.findByRole("dialog", { name: "Принять документ" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Принять" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Укажите срок действия.");
    fireEvent.change(within(dialog).getByLabelText(/Действует до/), { target: { value: "2027-06-01" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Принять" }));
    expect(await screen.findByText("Документ принят")).toBeInTheDocument();
    expect(attempts).toBe(2);
    expect(calls.filter((c) => c.method === "POST").at(-1)!.body).toEqual({ doc_type: "medical_certificate", valid_until: "2027-06-01" });
  });

  it("отклонить с причиной", async () => {
    const calls = setup("/review", { "POST /review/4/reject/": () => json({ detail: "Документ отклонён" }) });
    fireEvent.click(await screen.findByRole("button", { name: "Отклонить" }));
    const dialog = await screen.findByRole("dialog", { name: "Отклонить документ" });
    fireEvent.click(within(dialog).getByLabelText("Не читается"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Отклонить" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/reject/"))?.body).toEqual({ reason: "unreadable" }));
  });

  it("приглашение показывает ссылку один раз; связать заявку", async () => {
    const calls = setup("/access", {
      "POST /access/invite/": () =>
        json({ person: "Родитель Тест", link: "https://t.me/test_bot?start=inv_x", qr: "data:image/svg+xml;base64,AA==", expires: "2027-01-01T00:00:00Z" }, 201),
      "POST /access/link/": () => json({ detail: "Доступ выдан" }),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Пригласить" }));
    const dialog = await screen.findByRole("dialog", { name: "Приглашение: Родитель Тест" });
    expect(within(dialog).getByText("https://t.me/test_bot?start=inv_x")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Готово" }));
    fireEvent.click(screen.getByRole("button", { name: "Связать" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/access/link/"))?.body).toEqual({ user_id: 8, person_id: 5 }));
    expect(await screen.findByText("Доступ выдан")).toBeInTheDocument();
  });
});
