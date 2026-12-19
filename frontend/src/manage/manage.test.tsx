import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { matches } from "./filters";
import { card, me, roster } from "./testData";

function fakeApi() {
  const fetchImpl = vi.fn(async (url: string) => {
    const body = url.includes("/me/") ? me : url.includes("/roster/") ? roster : card;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  return { api: new ManageApi(fetchImpl), fetchImpl };
}

function renderApp(path = "/") {
  const { api, fetchImpl } = fakeApi();
  render(
    <MemoryRouter initialEntries={[path]}>
      <ManageApp api={api} />
    </MemoryRouter>,
  );
  return fetchImpl;
}

describe("кабинет менеджера: состав", () => {
  it("рисует состав по возрастным группам и сводку", async () => {
    renderApp();
    expect(await screen.findByRole("heading", { name: "Состав 2026/27" })).toBeInTheDocument();
    expect(screen.getByText("2015–2016 · 1")).toBeInTheDocument();
    expect(screen.getByText("Альфова Синтетик")).toBeInTheDocument();
    expect(screen.getAllByText("есть у клуба, файла нет").length).toBe(2);
    expect(screen.getByText("две карточки")).toBeInTheDocument();
    expect(screen.queryByText("Прежний интерфейс сайта")).toBeNull(); // только суперпользователю
  });

  it("поиск и фильтр", async () => {
    renderApp();
    await screen.findByText("Бетова Синтетик");
    fireEvent.change(screen.getByLabelText("Поиск по фамилии"), { target: { value: "альф" } });
    expect(screen.queryByText("Бетова Синтетик")).toBeNull();
    fireEvent.change(screen.getByLabelText("Поиск по фамилии"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("combobox", { name: "Фильтр" }));
    fireEvent.click(within(screen.getByRole("listbox", { name: "Фильтр" })).getByText("Две карточки"));
    expect(screen.queryByText("Альфова Синтетик")).toBeNull();
    expect(screen.getByText("Бетова Синтетик")).toBeInTheDocument();
  });

  it("фильтр по проблеме справки", () => {
    const [ok, noDate] = roster.rows;
    expect(matches(ok!, "", "", "medical_certificate")).toBe(false);
    expect(matches(noDate!, "", "", "medical_certificate")).toBe(true);
    expect(matches(ok!, "АЛЬФ", "2013–2014", "")).toBe(true);
  });

  it("строка открывает карточку с вкладками", async () => {
    const fetchImpl = renderApp();
    fireEvent.click(await screen.findByText("Альфова Синтетик"));
    const drawer = await screen.findByRole("dialog", { name: "Карточка спортсмена" });
    expect(await within(drawer).findByText("2019/20")).toBeInTheDocument();
    expect(within(drawer).getByText("Другой клуб (2018/19)")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("tab", { name: "История клубов" }));
    expect(within(drawer).getByText(/сейчас/)).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("tab", { name: "Журнал" }));
    expect(within(drawer).getByText("Открыт период в клубе")).toBeInTheDocument();
    expect(fetchImpl).toHaveBeenCalledWith("/api/manage/v1/athletes/1/", expect.objectContaining({ credentials: "same-origin" }));
  });

  it("прошлый сезон — только просмотр", async () => {
    const fetchImpl = renderApp();
    await screen.findByText("Альфова Синтетик");
    fireEvent.click(screen.getByRole("combobox", { name: "Сезон" }));
    fireEvent.click(screen.getByText("Сезон 2025/26"));
    await waitFor(() => expect(screen.getByText(/только просмотр/)).toBeInTheDocument());
    expect(fetchImpl).toHaveBeenCalledWith("/api/manage/v1/roster/?season=2025-2026", expect.anything());
  });
});
