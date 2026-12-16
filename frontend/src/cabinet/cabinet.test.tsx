/** Кабинет (BL-37): состояния К1, согласие, список и карточка спортсмена, токен только в памяти. */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CabinetApi } from "./api";
import { CabinetApp } from "./App";

type Route = (init: RequestInit | undefined) => { status: number; body?: unknown };

function fakeFetch(routes: Record<string, Route>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const impl = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const key = `${init?.method ?? "GET"} ${url.replace("/api/cabinet/v1", "")}`;
    const route = routes[key];
    if (!route) return new Response(JSON.stringify({ detail: "нет" }), { status: 404 });
    const { status, body } = route(init);
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
  return { impl, calls };
}

const card = {
  id: 7,
  name: "Иван",
  surname: "Тестов",
  age: 10,
  groups: ["Мальчики"],
  documents: [
    { type: "medical_certificate", label: "Медицинская справка", status: "expiring", valid_until: "2026-12-25" },
    { type: "insurance", label: "Страховка", status: "missing", valid_until: null },
  ],
  next_training: null,
};
const ready = { state: "ready", profile: { name: "Анна", surname: "Тестова", phone: "", email: "" }, consent: null, consent_text: null };

function renderApp(api: CabinetApi, path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <CabinetApp api={api} />
    </MemoryRouter>,
  );
}

afterEach(() => {
  localStorage.clear();
});

describe("Кабинет", () => {
  it("без учётной записи — подсказка про бота, сессии нет", async () => {
    const { impl } = fakeFetch({ "POST /session/": () => ({ status: 200, body: { token: "", expires_in: 0, state: "no_account" } }) });
    renderApp(new CabinetApi(() => "init", impl));
    expect(await screen.findByTestId("state-no_account")).toBeInTheDocument();
  });

  it("заявка ждёт и Кабинет закрыт без текста согласия", async () => {
    for (const state of ["pending", "closed", "revoked"]) {
      const { impl } = fakeFetch({
        "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state } }),
        "GET /me/": () => ({ status: 200, body: { ...ready, state } }),
      });
      const { unmount } = renderApp(new CabinetApi(() => "init", impl));
      expect(await screen.findByTestId(`state-${state}`)).toBeInTheDocument();
      unmount();
    }
  });

  it("согласие: обязательная галочка, отправка с initData и хешем текста", async () => {
    const text = { id: 3, version: "1", title: "Согласие", body: "Синтетический текст", policy_url: "", sha256: "abc" };
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "consent_required" } }),
      "GET /me/": () => ({ status: 200, body: { ...ready, state: "consent_required", consent_text: text } }),
      "POST /consent/": () => ({ status: 200, body: ready }),
      "GET /athletes/": () => ({ status: 200, body: [card] }),
    });
    renderApp(new CabinetApi(() => "signed-init", impl));
    const button = await screen.findByRole("button", { name: "Согласен" });
    expect(button).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/обработку данных ребёнка/));
    await userEvent.click(button);
    expect(await screen.findByTestId("athletes")).toBeInTheDocument();
    const consent = calls.find((c) => c.url.endsWith("/consent/"))!;
    const headers = consent.init!.headers as Record<string, string>;
    expect(headers["X-Telegram-Init-Data"]).toBe("signed-init");
    expect(headers.Authorization).toBe("Cabinet t");
    expect(JSON.parse(consent.init!.body as string)).toMatchObject({ text_id: 3, text_sha256: "abc", personal_data: true });
  });

  it("мои спортсмены: чипы документов и переход в карточку", async () => {
    const { impl } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/": () => ({ status: 200, body: [card] }),
      "GET /athletes/7/": () => ({
        status: 200,
        body: { ...card, date_of_birth: "2016-05-03", gender: "Мужской", coaches: ["Петров П."], rank: "", level: "", club: "Клуб", representatives: ["мама"] },
      }),
      "GET /athletes/7/trainings/": () => ({ status: 200, body: [] }),
    });
    renderApp(new CabinetApi(() => "init", impl));
    expect(await screen.findByText(/Документов требуют внимания: 2/)).toBeInTheDocument();
    expect(screen.getByText(/Медицинская справка до 25.12.2026/)).toBeInTheDocument();
    await userEvent.click(screen.getByText(/Иван Тестов/));
    expect(await screen.findByText("03.05.2016")).toBeInTheDocument();
    expect(screen.getByText("Петров П.")).toBeInTheDocument();
  });

  it("истекшая сессия — тихий повторный вход по initData", async () => {
    let meCalls = 0;
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: `t${calls.length}`, expires_in: 1800, state: "ready" } }),
      "GET /me/": () => (++meCalls === 1 ? { status: 401, body: { detail: "истекла" } } : { status: 200, body: ready }),
      "GET /athletes/": () => ({ status: 200, body: [] }),
    });
    renderApp(new CabinetApi(() => "init", impl));
    expect(await screen.findByTestId("athletes")).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("/session/")).length).toBe(2);
  });

  it("токен не попадает в localStorage и куки", async () => {
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "secret-token", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/": () => ({ status: 200, body: [] }),
    });
    renderApp(new CabinetApi(() => "init", impl));
    await waitFor(() => expect(screen.getByTestId("athletes")).toBeInTheDocument());
    expect(JSON.stringify({ ...localStorage })).not.toContain("secret-token");
    expect(document.cookie).not.toContain("secret-token");
    expect(calls.every((c) => c.init?.cache === "no-store" && c.init?.credentials === "omit")).toBe(true);
  });

  it("вне Telegram Кабинет не открывается", () => {
    render(
      <MemoryRouter>
        <CabinetApp />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("no-telegram")).toBeInTheDocument();
  });
});
