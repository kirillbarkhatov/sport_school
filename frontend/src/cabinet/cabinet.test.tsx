/** Кабинет (BL-37): состояния К1, согласие, список и карточка спортсмена, токен только в памяти. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
        body: { ...card, date_of_birth: "2016-05-03", gender: "Мужской", coaches: ["Петров П."], rank: "", first_season: "", club: "Клуб", former_clubs: [], representatives: ["мама"] },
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

describe("Кабинет: документы (BL-38)", () => {
  const detail = { ...card, date_of_birth: null, gender: "", coaches: [], rank: "", first_season: "", club: "", former_clubs: [], representatives: [], photo_url: "" };
  const cards = [
    {
      type: "medical_certificate", label: "Медицинская справка", status: "expiring", text: "истекает 25.12.2026 — пора обновить",
      valid_until: "2026-12-25", has_file: true, paper_original: false, link_id: 31, can_open: true, pending: false,
      history: [{ id: 30, created_at: "2025-12-01T10:00:00Z", valid_until: "2025-12-20", has_file: true, can_open: true }],
    },
    {
      type: "insurance", label: "Страховка", status: "no_date", text: "срок не указан — уточняем у клуба",
      valid_until: null, has_file: false, paper_original: true, link_id: 40, can_open: false, pending: false, history: [],
    },
  ];
  const docs = (health: boolean, submissions: unknown[] = []) => ({
    documents: card.documents,
    cards,
    submissions,
    upload_types: [
      { type: "medical_certificate", label: "Медицинская справка", health: true, dated: true },
      { type: "insurance", label: "Страховка", health: false, dated: true },
      { type: "passport", label: "Паспорт", health: false, dated: false },
    ],
    health_allowed: health,
  });
  const base = (extra: Record<string, Route>) =>
    fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/7/": () => ({ status: 200, body: detail }),
      "GET /athletes/7/trainings/": () => ({ status: 200, body: [] }),
      ...extra,
    });

  it("загрузка: FormData с типом и файлом, без Content-Type, с токеном", async () => {
    let uploaded = false;
    const { impl, calls } = base({
      "GET /athletes/7/documents/": () => ({
        status: 200,
        body: docs(true, uploaded ? [{ id: 5, type: "insurance", label: "Страховка", status: "pending", reject_reason: "", created_at: "2026-12-16T10:00:00Z", reviewed_at: null, valid_until: null, can_view: true }] : []),
      }),
      "POST /athletes/7/documents/": () => {
        uploaded = true;
        return { status: 201, body: {} };
      },
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Документы" }));
    await userEvent.click(await screen.findByRole("button", { name: "Загрузить документ" }));
    await userEvent.click(screen.getByRole("radio", { name: "Страховка" }));
    await userEvent.upload(screen.getByLabelText("Файл документа"), new File(["%PDF"], "scan.pdf", { type: "application/pdf" }));
    // срок обязателен к выбору: дата или «не знаю»
    expect(screen.getByRole("button", { name: "Отправить на проверку" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: /Не знаю/ }));
    await userEvent.click(screen.getByRole("button", { name: "Отправить на проверку" }));
    expect(await screen.findByText(/отправлен на проверку/)).toBeInTheDocument();
    expect(await screen.findByTestId("submission-5")).toHaveTextContent("на проверке");
    const post = calls.find((c) => c.init?.method === "POST" && c.url.endsWith("/athletes/7/documents/"))!;
    const headers = post.init!.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Cabinet t");
    expect(headers["Content-Type"]).toBeUndefined();
    const form = post.init!.body as FormData;
    expect(form.get("doc_type")).toBe("insurance");
    expect((form.get("file") as File).name).toBe("scan.pdf");
    expect(form.get("valid_until")).toBeNull();
  });

  it("справка без согласия на здоровье — подсказка и кнопка недоступна", async () => {
    const { impl } = base({ "GET /athletes/7/documents/": () => ({ status: 200, body: docs(false) }) });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Документы" }));
    await userEvent.click(await screen.findByRole("button", { name: "Загрузить документ" }));
    await userEvent.click(screen.getByRole("radio", { name: "Медицинская справка" }));
    expect(screen.getByText(/согласие на сведения о здоровье/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Файл документа")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Отправить на проверку" })).toBeDisabled();
  });

  it("отклонённая загрузка показывает причину, «Открыть» берёт ссылку на файл", async () => {
    const rejected = { id: 9, type: "insurance", label: "Страховка", status: "rejected", reject_reason: "Не читается", created_at: "2026-12-16T10:00:00Z", reviewed_at: "2026-12-16T11:00:00Z", valid_until: null, can_view: true };
    const { impl } = base({
      "GET /athletes/7/documents/": () => ({ status: 200, body: docs(true, [rejected]) }),
      "POST /submissions/9/link/": () => ({ status: 200, body: { url: "https://storage.example/abc.jpg", expires_in: 300, content_type: "image/jpeg", file_name: "abc.jpg", direct: true, fallback_url: "" } }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Документы" }));
    expect(await screen.findByTestId("submission-9")).toHaveTextContent("не принят: Не читается");
    await userEvent.click(within(screen.getByTestId("submission-9")).getByRole("button", { name: "Открыть" }));
    // BL-63: файл открывается в окне поверх Кабинета, ссылка — прямо на хранилище
    expect(await screen.findByRole("img", { name: "abc.jpg" })).toHaveAttribute("src", "https://storage.example/abc.jpg");
    await userEvent.click(screen.getByRole("button", { name: "Закрыть просмотр" }));
    expect(screen.queryByRole("dialog", { name: /Просмотр/ })).not.toBeInTheDocument();
  });

  it("карточки (BL-53): статус словами, «есть у клуба», «Открыть» действующий и прежнюю версию", async () => {
    const { impl, calls } = base({
      "GET /athletes/7/documents/": () => ({ status: 200, body: docs(true) }),
      "POST /athletes/7/documents/31/link/": () => ({ status: 200, body: { url: "https://storage.example/a.jpg", expires_in: 300, content_type: "image/jpeg", file_name: "a.jpg", direct: true, fallback_url: "" } }),
      "POST /athletes/7/documents/30/link/": () => ({ status: 200, body: { url: "https://storage.example/b.jpg", expires_in: 300, content_type: "image/jpeg", file_name: "b.jpg", direct: true, fallback_url: "" } }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Документы" }));
    const med = await screen.findByTestId("card-medical_certificate");
    const ins = screen.getByTestId("card-insurance");
    expect(med).toHaveTextContent("истекает 25.12.2026 — пора обновить");
    expect(ins).toHaveTextContent("срок не указан — уточняем у клуба");
    expect(ins).toHaveTextContent("есть у клуба");
    expect(document.body.textContent).not.toMatch(/[?⚙⚠✕✓]/);
    expect(within(ins).queryByRole("button", { name: /Открыть/ })).not.toBeInTheDocument();
    expect(within(ins).getByRole("button", { name: /Загрузить/ })).toBeInTheDocument();
    expect(within(med).getByRole("button", { name: /Заменить/ })).toBeInTheDocument();
    await userEvent.click(within(med).getByRole("button", { name: "Открыть" }));
    expect(await screen.findByRole("img", { name: "a.jpg" })).toBeInTheDocument();
    // листание к прежней версии в том же окне
    await userEvent.click(screen.getByRole("button", { name: "Следующая версия" }));
    expect(await screen.findByRole("img", { name: "b.jpg" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Закрыть просмотр" }));
    await userEvent.click(within(med).getByText(/Прежние версии/));
    await userEvent.click(within(med).getByRole("button", { name: "Открыть версию от 01.12.2025" }));
    expect(await screen.findByRole("img", { name: "b.jpg" })).toBeInTheDocument();
    expect(calls.map((c) => c.url)).toEqual(
      expect.arrayContaining([expect.stringMatching(/documents\/31\/link\/$/), expect.stringMatching(/documents\/30\/link\/$/)]),
    );
  });

  it("«Заменить» сразу открывает загрузку нужного типа, срок уходит в форме", async () => {
    const { impl, calls } = base({
      "GET /athletes/7/documents/": () => ({ status: 200, body: docs(true) }),
      "POST /athletes/7/documents/": () => ({ status: 201, body: {} }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Документы" }));
    await userEvent.click(within(await screen.findByTestId("card-medical_certificate")).getByRole("button", { name: /Заменить/ }));
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText("Снять камерой"), new File(["x"], "photo.jpg", { type: "image/jpeg" }));
    fireEvent.change(screen.getByLabelText(/Действует до/), { target: { value: "2027-12-01" } });
    await userEvent.click(screen.getByRole("button", { name: "Отправить на проверку" }));
    expect(await screen.findByText(/отправлен на проверку/)).toBeInTheDocument();
    const form = calls.find((c) => c.init?.method === "POST" && c.url.endsWith("/athletes/7/documents/"))!.init!.body as FormData;
    expect(form.get("doc_type")).toBe("medical_certificate");
    expect(form.get("valid_until")).toBe("2027-12-01");
  });

  it("фото (BL-54): показ по ссылке и загрузка на проверку как athlete_photo", async () => {
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/7/": () => ({ status: 200, body: { ...detail, photo_url: "/api/cabinet/v1/files/photo/p/" } }),
      "GET /athletes/7/trainings/": () => ({ status: 200, body: [] }),
      "POST /athletes/7/documents/": () => ({ status: 201, body: {} }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    expect(await screen.findByRole("img", { name: "Фото спортсмена" })).toHaveAttribute("src", "/api/cabinet/v1/files/photo/p/");
    await userEvent.click(screen.getByRole("button", { name: /Заменить фото/ }));
    await userEvent.upload(screen.getByLabelText("Файл документа"), new File(["x"], "me.png", { type: "image/png" }));
    await userEvent.click(screen.getByRole("button", { name: "Отправить на проверку" }));
    expect(await screen.findByText(/Фото отправлено на проверку/)).toBeInTheDocument();
    const form = calls.find((c) => c.init?.method === "POST" && c.url.endsWith("/athletes/7/documents/"))!.init!.body as FormData;
    expect(form.get("doc_type")).toBe("athlete_photo");
    expect(form.get("valid_until")).toBeNull();
  });
});

describe("Кабинет: старты (BL-39, BL-44)", () => {
  it("заявки, документы соревнования и результат трансляции", async () => {
    const detail = { ...card, date_of_birth: null, gender: "", coaches: [], rank: "", first_season: "", club: "", former_clubs: [], representatives: [], photo_url: "" };
    const { impl } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/7/": () => ({ status: 200, body: detail }),
      "GET /athletes/7/trainings/": () => ({ status: 200, body: [] }),
      "GET /athletes/7/starts/": () => ({
        status: 200,
        body: [
          {
            competition_id: 3, name: "Первенство Синтетик", start: "2026-12-29", end: "2026-12-29", location: "Гора",
            upcoming: true, entered: true, result_note: "", documents: [{ id: 11, label: "Положение", type: "regulation" }], results: [],
          },
          {
            competition_id: 2, name: "Кубок Синтетик", start: "2026-11-20", end: "2026-11-21", location: "", upcoming: false,
            entered: true, result_note: "", documents: [],
            results: [{ event_id: 5, title: "Кубок", status: "finished", group: "Мальчики 10", place: 2, of: 14, run1: "31.20", run2: "30.90", total: "1:02.10", live_url: "/live/abc" }],
          },
        ],
      }),
      "POST /athletes/7/starts/documents/11/link/": () => ({ status: 200, body: { url: "https://storage.example/x.pdf", expires_in: 300, content_type: "application/octet-stream", file_name: "x.doc", direct: true, fallback_url: "" } }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    await userEvent.click(await screen.findByRole("button", { name: "Старты" }));
    const upcoming = await screen.findByTestId("start-3");
    expect(upcoming).toHaveTextContent("заявлен");
    expect(upcoming).toHaveTextContent("29.12.2026 · Гора");
    const past = screen.getByTestId("start-2");
    expect(past).toHaveTextContent("20.11.2026 – 21.11.2026");
    expect(past).toHaveTextContent("Мальчики 10 · 2 место из 14 · 1:02.10");
    expect(within(past).getByRole("link", { name: "Протокол" })).toHaveAttribute("href", "/live/abc");
    await userEvent.click(within(upcoming).getByRole("button", { name: "Положение" }));
    const viewer = await screen.findByRole("dialog", { name: "Просмотр: Документ соревнования" });
    expect(await within(viewer).findByRole("link", { name: "Скачать файл" })).toHaveAttribute("href", "https://storage.example/x.pdf");
  });
});

describe("Кабинет: мои данные (BL-67)", () => {
  const data = {
    self: { surname: "Тестова", name: "Анна", middlename: "", phone: "+70000000001", email: "" },
    children: [{ athlete_id: 7, surname: "Тестов", name: "Иван", middlename: "", date_of_birth: "2015-03-04" }],
    requests: [],
  };

  it("контакты сохраняются сразу, ошибка в данных ребёнка — на проверку", async () => {
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /me/data/": () => ({ status: 200, body: data }),
      "PATCH /me/contacts/": () => ({ status: 200, body: { ...data, self: { ...data.self, phone: "+79000000009" } } }),
      "POST /me/changes/": () => ({
        status: 200,
        body: {
          ...data,
          requests: [
            {
              id: 1, athlete_id: 7, comment: "", status: "pending", reject_reason: "", created_at: "2026-12-19T10:00:00Z",
              changes: [{ field: "date_of_birth", label: "Дата рождения", old: "2015-03-04", new: "2015-04-05" }],
            },
          ],
        },
      }),
    });
    renderApp(new CabinetApi(() => "init", impl), "/profile");
    const section = await screen.findByTestId("my-data");
    fireEvent.click(within(section).getByRole("button", { name: "Изменить контакты" }));
    fireEvent.change(within(section).getByLabelText("Телефон"), { target: { value: "8 900 000-00-09" } });
    fireEvent.click(within(section).getByRole("button", { name: "Сохранить" }));
    expect(await within(section).findByText("Контакты сохранены")).toBeInTheDocument();
    expect(within(section).getByText("+79000000009")).toBeInTheDocument();
    const patch = calls.find((c) => c.init?.method === "PATCH")!;
    expect(JSON.parse(String(patch.init!.body))).toEqual({ phone: "8 900 000-00-09", email: "" });

    const child = within(section).getByTestId("child-7");
    fireEvent.click(within(child).getByRole("button", { name: "Сообщить об ошибке" }));
    fireEvent.change(within(child).getByLabelText("Дата рождения"), { target: { value: "2015-04-05" } });
    fireEvent.click(within(child).getByRole("button", { name: "Отправить на проверку" }));
    expect(await within(section).findByText("Отправлено на проверку")).toBeInTheDocument();
    expect(within(section).getByText(/Дата рождения: на проверке/)).toBeInTheDocument();
    const post = calls.find((c) => c.url.endsWith("/me/changes/"))!;
    expect(JSON.parse(String(post.init!.body))).toMatchObject({ athlete_id: 7, date_of_birth: "2015-04-05" });
  });
});

describe("Кабинет: пригласить представителя (BL-68)", () => {
  it("ФИО и роль → ссылка и «Поделиться», отмена приглашения", async () => {
    const detail = { ...card, date_of_birth: null, gender: "", coaches: [], rank: "", first_season: "", club: "", former_clubs: [], representatives: ["мама"], photo_url: "" };
    const empty = { with_access: ["мама"], invitations: [], relations: [{ value: "grandmother", label: "Бабушка" }], limit_left: 5 };
    const invited = {
      ...empty,
      invitations: [{ id: 3, name: "Вера Бабушкина", relation: "бабушка", state: "open", expires_at: "2026-12-26T10:00:00Z" }],
      limit_left: 4,
    };
    let current: unknown = empty;
    const { impl, calls } = fakeFetch({
      "POST /session/": () => ({ status: 200, body: { token: "t", expires_in: 1800, state: "ready" } }),
      "GET /me/": () => ({ status: 200, body: ready }),
      "GET /athletes/7/": () => ({ status: 200, body: detail }),
      "GET /athletes/7/trainings/": () => ({ status: 200, body: [] }),
      "GET /athletes/7/invites/": () => ({ status: 200, body: current }),
      "POST /athletes/7/invites/": () => {
        current = invited;
        return {
          status: 200,
          body: { id: 3, link: "https://t.me/synthetic_bot?start=inv_x", share_url: "https://t.me/share/url?url=x", expires_at: "2026-12-26T10:00:00Z" },
        };
      },
      "POST /athletes/7/invites/3/cancel/": () => ({ status: 200, body: { ...invited, invitations: [{ ...invited.invitations[0], state: "revoked" }] } }),
    });
    const openTelegramLink = vi.fn();
    (window as unknown as { Telegram: unknown }).Telegram = { WebApp: { initData: "init", openTelegramLink, themeParams: {} } };
    renderApp(new CabinetApi(() => "init", impl), "/athlete/7");
    fireEvent.click(await screen.findByRole("button", { name: "Пригласить представителя" }));
    const section = await screen.findByTestId("invite");
    expect(within(section).getByText("Доступ есть: мама")).toBeInTheDocument();
    fireEvent.change(within(section).getByLabelText("Фамилия"), { target: { value: "Бабушкина" } });
    fireEvent.change(within(section).getByLabelText("Имя"), { target: { value: "Вера" } });
    fireEvent.change(within(section).getByLabelText("Кем приходится спортсмену"), { target: { value: "grandmother" } });
    fireEvent.click(within(section).getByRole("button", { name: "Получить ссылку" }));
    expect(await within(section).findByDisplayValue("https://t.me/synthetic_bot?start=inv_x")).toBeInTheDocument();
    const post = calls.find((c) => c.init?.method === "POST" && c.url.endsWith("/invites/"))!;
    expect(JSON.parse(String(post.init!.body))).toEqual({ surname: "Бабушкина", name: "Вера", middlename: "", relation: "grandmother" });
    fireEvent.click(within(section).getByRole("button", { name: "Поделиться в Telegram" }));
    expect(openTelegramLink).toHaveBeenCalledWith("https://t.me/share/url?url=x");
    fireEvent.click(await within(section).findByRole("button", { name: "Отменить приглашение: Вера Бабушкина" }));
    expect(await within(section).findByText("отменено")).toBeInTheDocument();
    delete (window as unknown as { Telegram?: unknown }).Telegram;
  });
});
