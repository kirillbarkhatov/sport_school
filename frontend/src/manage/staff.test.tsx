import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { me, roster } from "./testData";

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
      photo: false,
      proposed_valid_until: null,
    },
    {
      id: 6,
      athlete_id: 1,
      athlete: "Альфова Синтетик",
      doc_type: "athlete_photo",
      label: "Фото спортсмена",
      dated: false,
      submitted_by: "Родитель Тест",
      created_at: "2026-12-18T11:00:00Z",
      current: "фото нет",
      photo: true,
      proposed_valid_until: null,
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
    fireEvent.click((await screen.findAllByRole("button", { name: "Принять" }))[0]!);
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
    fireEvent.click((await screen.findAllByRole("button", { name: "Отклонить" }))[0]!);
    const dialog = await screen.findByRole("dialog", { name: "Отклонить документ" });
    fireEvent.click(within(dialog).getByLabelText("Не читается"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Отклонить" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/reject/"))?.body).toEqual({ reason: "unreadable" }));
  });

  it("фото (BL-54) принимается без типа и срока", async () => {
    const calls = setup("/review", { "POST /review/6/accept/": () => json({ detail: "Фото принято" }) });
    fireEvent.click((await screen.findAllByRole("button", { name: "Принять" }))[1]!);
    const dialog = await screen.findByRole("dialog", { name: "Принять фото" });
    expect(within(dialog).queryByLabelText(/Действует до/)).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Принять" }));
    expect(await screen.findByText("Фото принято")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/review/6/accept/"))).toBeTruthy();
  });

  it("срок, предложенный родителем (BL-53), подставлен в поле", async () => {
    review.pending[0]!.proposed_valid_until = "2027-03-01" as unknown as null;
    try {
      const calls = setup("/review", { "POST /review/4/accept/": () => json({ detail: "Документ принят" }) });
      fireEvent.click((await screen.findAllByRole("button", { name: "Принять" }))[0]!);
      const dialog = await screen.findByRole("dialog", { name: "Принять документ" });
      expect(within(dialog).getByText(/Срок указал родитель/)).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Принять" }));
      await waitFor(() => expect(calls.filter((c) => c.method === "POST").at(-1)!.body).toEqual({ doc_type: "medical_certificate", valid_until: "2027-03-01" }));
    } finally {
      review.pending[0]!.proposed_valid_until = null;
    }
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

describe("изменения данных (BL-67)", () => {
  it("было → стало, принять и отклонить с причиной", async () => {
    const changes = {
      pending: [
        {
          id: 11, athlete_id: 1, person_id: 5, person: "Альфова Синтетик", subject: "спортсмен",
          changes: [{ field: "date_of_birth", label: "Дата рождения", old: "2014-02-03", new: "2014-03-02" }],
          comment: "Опечатка", status: "pending", reject_reason: "", submitted_by: "Тестова Анна",
          created_at: "2026-12-19T10:00:00Z", reviewed_at: null,
        },
      ],
      decided: [],
      reasons: ["Данные уже верны"],
    };
    const calls: { url: string; body?: string }[] = [];
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body as string | undefined });
      const data = url.includes("/changes/11/")
        ? { detail: "Готово" }
        : url.includes("/changes/")
          ? changes
          : url.includes("/me/")
            ? me
            : roster;
      return new Response(JSON.stringify(data), { status: 200 });
    });
    render(
      <MemoryRouter initialEntries={["/changes"]}>
        <ManageApp api={new ManageApi(fetchImpl)} />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Альфова Синтетик")).toBeInTheDocument();
    expect(screen.getByText("02.03.2014")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Принять: Альфова Синтетик" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/changes/11/accept/"))).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Отклонить: Альфова Синтетик" }));
    const dialog = await screen.findByRole("dialog", { name: "Отклонить изменение" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Данные уже верны" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Отклонить" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/changes/11/reject/"))?.body).toBe(JSON.stringify({ reason: "Данные уже верны" })));
  });
});
