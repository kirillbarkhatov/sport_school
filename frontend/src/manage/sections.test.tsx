import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { card, me, roster } from "./testData";

const files = {
  total: 1,
  items: [
    {
      id: 5,
      name: "альфова_справка.pdf",
      size: 2048,
      mime_type: "application/pdf",
      created_at: "2026-12-01T10:00:00Z",
      hint: { athlete_id: 1, athlete: "Альфова Синтетик", doc_type: "medical_certificate" },
    },
  ],
};
const options = {
  clubs: [],
  own_club_id: 1,
  groups: [],
  ranks: [],
  first_seasons: [],
  seasons: [],
  doc_types: [{ value: "medical_certificate", label: "Медицинская справка", dated: true }],
  relations: [
    { value: "mother", label: "Мама" },
    { value: "father", label: "Папа" },
  ],
  max_document_mb: 20,
};

function setup(path: string, extra: Record<string, () => Response> = {}, meOverride = me) {
  const calls: { method: string; url: string; body?: unknown }[] = [];
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const key = `${method} ${url.replace("/api/manage/v1", "")}`;
    if (extra[key]) return extra[key]!();
    const data = url.includes("/me/")
      ? meOverride
      : url.includes("/files/")
        ? files
        : url.includes("/options/")
          ? options
          : url.includes("/roster/")
            ? roster
            : url.includes("/former/")
              ? [{ id: 3, name: "Бывшая Синтетик", date_of_birth: null, left: "2025/26", groups: ["Группа А"], club_mark: true, needs_close: true }]
              : url.includes("/exports/competitions/")
                ? [{ id: 7, name: "Синтетический старт", date: "2027-01-10", entries: 3, upcoming: true }]
                : card;
    return new Response(JSON.stringify(data), { status: 200 });
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <ManageApp api={new ManageApi(fetchImpl)} />
    </MemoryRouter>,
  );
  return calls;
}

describe("кабинет менеджера: разделы", () => {
  it("файлы без спортсмена: подсказка и привязка", async () => {
    const calls = setup("/files", { "POST /files/5/bind/": () => new Response(JSON.stringify(card), { status: 200 }) });
    expect(await screen.findByText("Похоже: Альфова Синтетик")).toBeInTheDocument();
    expect(screen.getByText(/Удаление включит владелец клуба/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Привязать альфова_справка.pdf" }));
    const dialog = await screen.findByRole("dialog", { name: "Привязать файл" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Привязать" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/files/5/bind/"))).toBe(true));
    expect(calls.find((c) => c.url.endsWith("/files/5/bind/"))!.body).toMatchObject({ athlete_id: 1, doc_type: "medical_certificate" });
    expect(await screen.findByText("Файл привязан")).toBeInTheDocument();
  });

  it("удаление при выключенном флаге — текст сервера", async () => {
    setup("/files", {
      "DELETE /files/5/": () => new Response(JSON.stringify({ detail: "Удаление включит владелец клуба." }), { status: 403 }),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Удалить альфова_справка.pdf" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Удаление включит владелец клуба.");
  });

  it("бывшие: снять отметки", async () => {
    const calls = setup("/former", { "POST /former/close/": () => new Response(JSON.stringify({ count: 1 }), { status: 200 }) });
    expect(await screen.findByText("Бывшая Синтетик")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Снять отметки" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/former/close/"))?.body).toEqual({ athlete_ids: [3] }));
  });

  it("перенос состава виден только в сентябре–октябре", async () => {
    setup("/");
    await screen.findByText("Альфова Синтетик");
    expect(screen.queryByRole("link", { name: "Перенос состава" })).toBeNull();
  });

  it("выгрузки: ссылки на файлы и ZIP к старту", async () => {
    setup("/exports");
    expect(await screen.findByRole("link", { name: /Состав и документы/ })).toHaveAttribute(
      "href",
      "/api/manage/v1/exports/roster/?season=2026-2027",
    );
    fireEvent.click(await screen.findByRole("combobox", { name: "Соревнование" }));
    fireEvent.click(screen.getByText("Синтетический старт"));
    expect(screen.getByRole("link", { name: "Скачать ZIP" })).toHaveAttribute("href", "/api/manage/v1/exports/competitions/7/documents.zip");
  });
});
