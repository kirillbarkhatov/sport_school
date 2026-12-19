import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ManageApi, type AthleteCard } from "./api";
import { ManageApp } from "./App";
import { card, me, roster } from "./testData";

const options = {
  clubs: [
    { id: 1, name: "Тестовый клуб" },
    { id: 2, name: "Другой клуб" },
  ],
  own_club_id: 1,
  groups: [{ id: 1, name: "Группа А" }],
  ranks: [{ value: "II", label: "II" }],
  first_seasons: [{ value: "unknown", label: "Не указан" }],
  seasons: [
    { value: "2026-2027", label: "2026/27" },
    { value: "2025-2026", label: "2025/26" },
  ],
  doc_types: [
    { value: "medical_certificate", label: "Медицинская справка", dated: true },
    { value: "insurance", label: "Страховка", dated: true },
    { value: "birth_certificate", label: "Свидетельство", dated: false },
    { value: "oms", label: "Полис ОМС", dated: false },
  ],
  relations: [
    { value: "mother", label: "Мама" },
    { value: "father", label: "Папа" },
  ],
  max_document_mb: 20,
};

type Call = { method: string; url: string; body: unknown };

function setup(routes: Record<string, (body: unknown) => unknown> = {}) {
  const calls: Call[] = [];
  let current: AthleteCard = structuredClone(card);
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body instanceof FormData ? init.body : init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    const key = `${method} ${url.replace("/api/manage/v1", "")}`;
    const handler = routes[key];
    let data: unknown;
    if (handler) data = handler(body);
    else if (url.includes("/me/")) data = me;
    else if (url.includes("/options/")) data = options;
    else if (url.includes("/roster/")) data = roster;
    else if (url.includes("/similar/")) data = [];
    else data = current;
    if (data && typeof data === "object" && "status" in (data as object) && (data as { status: number }).status >= 400) {
      const err = data as { status: number; detail: string };
      return new Response(JSON.stringify({ detail: err.detail }), { status: err.status });
    }
    if (data && typeof data === "object" && "card" in (data as object)) current = (data as { card: AthleteCard }).card;
    else if (data && typeof data === "object" && "periods" in (data as object)) current = data as AthleteCard;
    return new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  render(
    <MemoryRouter initialEntries={["/athletes/1"]}>
      <ManageApp api={new ManageApi(fetchImpl)} />
    </MemoryRouter>,
  );
  return calls;
}

const drawer = () => screen.findByRole("dialog", { name: "Карточка спортсмена" });

beforeEach(() => {
  document.cookie = "csrftoken=synthetic-csrf";
});

describe("кабинет менеджера: действия", () => {
  it("правка карточки и отмена", async () => {
    const calls = setup({
      "PATCH /athletes/1/edit/": (body) => {
        const b = body as { surname: string };
        return { card: { ...card, surname: b.surname }, before: b.surname === "Альфова" ? {} : { surname: "Альфова" } };
      },
    });
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Изменить" }));
    const form = await screen.findByRole("dialog", { name: "Изменить карточку" });
    fireEvent.change(within(form).getByLabelText("Фамилия"), { target: { value: "Гаммова" } });
    fireEvent.click(within(form).getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByText("Карточка сохранена")).toBeInTheDocument();
    const patch = calls.find((c) => c.method === "PATCH")!;
    expect((patch.body as { surname: string }).surname).toBe("Гаммова");
    fireEvent.click(screen.getByRole("button", { name: "Отменить" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "PATCH")[1]!.body).toEqual({ surname: "Альфова" });
  });

  it("уход из клуба — подтверждение, запрос, отмена возвращает период и группы", async () => {
    const calls = setup({
      "POST /athletes/1/leave/": () => ({ card: { ...card, is_member: false, groups: [] }, period_id: 1, group_ids: [1] }),
      "POST /athletes/1/return/": () => card,
    });
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Отметить уход из клуба" }));
    const confirm = await screen.findByRole("dialog", { name: "Отметить уход из клуба" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Отметить уход" }));
    expect(await screen.findByText("Отмечен уход из клуба")).toBeInTheDocument();
    expect(within(await drawer()).getByText("не в составе")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Отменить" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/return/"))).toBe(true));
    expect(calls.find((c) => c.url.endsWith("/return/"))!.body).toEqual({ period_id: 1, group_ids: [1] });
    const leave = calls.find((c) => c.url.endsWith("/leave/"))!;
    expect(leave.method).toBe("POST");
  });

  it("загрузка документа: без файла и отметки — подсказка; с файлом — multipart", async () => {
    const calls = setup({ "POST /athletes/1/documents/": () => card });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Полис ОМС: загрузить" }));
    const dialog = await screen.findByRole("dialog", { name: "Полис ОМС: загрузить" });
    expect(within(dialog).queryByLabelText("Действует до")).toBeNull(); // у ОМС нет срока
    fireEvent.click(within(dialog).getByRole("button", { name: "Загрузить" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("бумажный оригинал");
    const file = new File(["%PDF-1.4"], "oms.pdf", { type: "application/pdf" });
    fireEvent.change(within(dialog).getByLabelText("Файл документа"), { target: { files: [file] } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Загрузить" }));
    expect(await screen.findByText("Документ загружен")).toBeInTheDocument();
    const upload = calls.find((c) => c.url.endsWith("/documents/"))!;
    const form = upload.body as FormData;
    expect(form.get("doc_type")).toBe("oms");
    expect((form.get("file") as File).name).toBe("oms.pdf");
  });

  it("открыть документ — ссылка выдаётся по запросу, файл — в окне (BL-63)", async () => {
    const calls = setup({
      "POST /documents/1/link/": () => ({
        url: "https://storage.example/med.pdf",
        expires_in: 300,
        content_type: "application/pdf",
        file_name: "med.pdf",
        direct: true,
        fallback_url: "/api/manage/v1/documents/file/tok/",
      }),
    });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Медицинская справка: открыть" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/documents/1/link/"))).toBe(true));
    const frame = await screen.findByTitle("med.pdf");
    expect(frame).toHaveAttribute("src", "https://storage.example/med.pdf");
    expect(screen.getByRole("link", { name: "Скачать" })).toHaveAttribute("href", "https://storage.example/med.pdf");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTitle("med.pdf")).toBeNull());
    expect(await drawer()).toBeInTheDocument(); // Esc закрыл только просмотр
  });

  it("«Сделать действующим» у прежней версии и отмена (BL-62)", async () => {
    const doc = (id: number, extra: Partial<AthleteCard["documents"][number]>) => ({
      id,
      type: "oms",
      label: "Полис ОМС",
      is_actual: false,
      status: "history",
      text: "в истории",
      valid_until: null,
      issued_at: null,
      has_file: true,
      file_name: `oms-${id}.pdf`,
      paper_original: false,
      comment: "",
      created_at: "2026-01-0" + id + "T10:00:00Z",
      ...extra,
    });
    const withDocs: AthleteCard = {
      ...card,
      documents: [
        doc(1, { is_actual: true, status: "ok", text: "есть" }),
        doc(2, {}),
        doc(3, { type: "other", label: "Прочее" }),
        doc(4, { type: "insurance", label: "Страховка", valid_until: "2020-01-01" }),
      ],
    };
    const calls = setup({
      "GET /athletes/1/": () => withDocs,
      "POST /documents/2/make-current/": () => ({ card: withDocs, previous_id: 1 }),
      "POST /documents/1/make-current/": () => ({ card: withDocs, previous_id: 2 }),
    });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    const buttons = await within(await drawer()).findAllByRole("button", { name: /сделать действующим/ });
    expect(buttons).toHaveLength(1); // ни у «Прочего», ни у истёкшей страховки
    fireEvent.click(buttons[0]!);
    expect(await screen.findByText("Документ сделан действующим")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Отменить" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/documents/1/make-current/"))).toBe(true));
  });

  it("«Дать доступ»: ID → представитель семьи → доступ; ник → подтверждение кандидата (BL-66)", async () => {
    const granted = { ...card, representatives: [{ ...card.representatives[0]!, status: "active", status_label: "есть доступ" }] };
    const calls = setup({
      "GET /athletes/1/access/resolve/?q=123456": () => ({ kind: "id", tg_id: 123456, candidates: [] }),
      "GET /athletes/1/access/resolve/?q=%40nick": () => ({
        kind: "username",
        tg_id: null,
        candidates: [{ tg_id: 777, name: "Кандидат", username: "nick", source: "chat", has_account: false }],
      }),
      "POST /athletes/1/access/": (body) =>
        (body as { tg_id: number }).tg_id === 777
          ? { status: "invited", link: "https://t.me/bot?start=inv_x", qr: "", card }
          : { status: "granted", link: "", qr: "", card: granted },
    });
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Родитель Тест: дать доступ" }));
    let dialog = await screen.findByRole("dialog", { name: "Дать доступ" });
    fireEvent.change(within(dialog).getByLabelText(/ссылка, @ник или ID/), { target: { value: "123456" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Найти" }));
    expect(await within(dialog).findByText(/будет приглашение/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Дать доступ" }));
    expect(await screen.findByText("Доступ выдан")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/access/"))!.body).toEqual({ tg_id: 123456, person_id: 11 });
    expect(within(await drawer()).getByText("есть доступ")).toBeInTheDocument();

    // ник: без подтверждения кнопка недоступна
    fireEvent.click(within(await drawer()).getByRole("button", { name: "Дать доступ…" }));
    dialog = await screen.findByRole("dialog", { name: "Дать доступ" });
    fireEvent.change(within(dialog).getByLabelText(/ссылка, @ник или ID/), { target: { value: "@nick" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Найти" }));
    const radio = await within(dialog).findByRole("radio");
    expect(within(dialog).getByRole("button", { name: "Дать доступ" })).toBeDisabled();
    fireEvent.click(radio);
    fireEvent.click(within(dialog).getByRole("button", { name: "Дать доступ" }));
    expect(await screen.findByDisplayValue("https://t.me/bot?start=inv_x")).toBeInTheDocument();
  });

  it("перетаскивание файла на строку документа — загрузка этим типом (BL-65)", async () => {
    const calls = setup({ "POST /athletes/1/documents/": () => card });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    const row = (await drawer()).querySelector('[data-doc-type="oms"]')!;
    const file = new File(["%PDF-1.4"], "scan.pdf", { type: "application/pdf" });
    fireEvent.dragOver(row, { dataTransfer: { types: ["Files"], files: [file] } });
    fireEvent.drop(row, { dataTransfer: { types: ["Files"], files: [file] } });
    expect(await screen.findByText("Загружено: scan.pdf")).toBeInTheDocument();
    const form = calls.find((c) => c.url.endsWith("/documents/"))!.body as FormData;
    expect(form.get("doc_type")).toBe("oms");
  });

  it("несколько файлов кнопкой — очередь с типом по имени и результатом по каждому (BL-65)", async () => {
    let n = 0;
    const calls = setup({
      "POST /athletes/1/documents/": () => (++n === 2 ? { status: 400, detail: "Файл слишком большой" } : card),
    });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    const files = [
      new File(["%PDF-1.4"], "Справка 2026.pdf", { type: "application/pdf" }),
      new File(["jpg"], "scan.jpg", { type: "image/jpeg" }),
    ];
    fireEvent.change(within(await drawer()).getByLabelText("Файлы для загрузки"), { target: { files } });
    const queue = await screen.findByRole("region", { name: "Очередь загрузки" });
    const run = within(queue).getByRole("button", { name: "Загрузить (2)" });
    expect(run).toBeDisabled(); // у второго файла тип не угадан
    fireEvent.click(within(queue).getByRole("combobox", { name: "Тип документа: scan.jpg" }));
    fireEvent.click(within(screen.getByRole("listbox", { name: "Тип документа: scan.jpg" })).getByText("Страховка"));
    fireEvent.click(within(queue).getByRole("button", { name: "Загрузить (2)" }));
    await waitFor(() => expect(within(queue).getByText("Файл слишком большой")).toBeInTheDocument());
    expect(within(queue).getByText("загружен")).toBeInTheDocument();
    const types = calls.filter((c) => c.url.endsWith("/documents/")).map((c) => (c.body as FormData).get("doc_type"));
    expect(types).toEqual(["medical_certificate", "insurance"]);
  });

  it("«Файлы без спортсмена» в карточке: подсказка сверху, привязка кнопкой и перетаскиванием (BL-65)", async () => {
    const files = {
      total: 2,
      items: [
        { id: 4, name: "other.pdf", size: 1, mime_type: "application/pdf", created_at: "2026-12-01T10:00:00Z", hint: null },
        {
          id: 5, name: "Альфова полис.pdf", size: 1, mime_type: "application/pdf", created_at: "2026-12-02T10:00:00Z",
          hint: { athlete_id: 1, athlete: "Альфова Синтетик", doc_type: "oms" },
        },
      ],
    };
    const calls = setup({ "GET /files/": () => files, "POST /files/5/bind/": () => card, "POST /files/4/bind/": () => card });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "Документы" }));
    const panel = await screen.findByRole("region", { name: "Файлы без спортсмена" });
    const names = Array.from(panel.querySelectorAll(".doc .t")).map((e) => e.textContent ?? "");
    expect(names[0]).toMatch(/^Альфова полис\.pdf/);
    fireEvent.click(within(panel).getByRole("button", { name: "Альфова полис.pdf: привязать" }));
    fireEvent.click(within(panel).getByRole("button", { name: "Привязать" }));
    expect(await screen.findByText("Файл привязан")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/files/5/bind/"))!.body).toEqual({ athlete_id: 1, doc_type: "oms" });
    await waitFor(() => expect(within(panel).queryByText("Альфова полис.pdf")).toBeNull());

    const row = (await drawer()).querySelector('[data-doc-type="insurance"]')!;
    const dataTransfer = { types: ["application/x-manage-unbound"], getData: () => "4", files: [] };
    fireEvent.dragOver(row, { dataTransfer });
    fireEvent.drop(row, { dataTransfer });
    await waitFor(() =>
      expect(calls.find((c) => c.url.endsWith("/files/4/bind/"))?.body).toEqual({ athlete_id: 1, doc_type: "insurance" }),
    );
  });

  it("ошибка сервера показывается в окне", async () => {
    setup({ "POST /athletes/1/periods/": () => ({ status: 400, detail: "У спортсмена может быть только один открытый период." }) });
    fireEvent.click(await within(await drawer()).findByRole("tab", { name: "История клубов" }));
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Добавить период" }));
    const dialog = await screen.findByRole("dialog", { name: "Добавить период" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Сохранить" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("только один открытый период");
  });

  it("CSRF-заголовок на изменяющих запросах", async () => {
    const api = new ManageApi(
      vi.fn(async (_url: string, init?: RequestInit) => {
        expect((init?.headers as Record<string, string>)["X-CSRFToken"]).toBe("synthetic-csrf");
        return new Response("{}", { status: 200 });
      }),
    );
    await api.leave(1);
  });

  it("новый спортсмен: поиск в базе и карточка со спортсменом федерации", async () => {
    const calls: { url: string; body?: string }[] = [];
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body as string | undefined });
      const data = url.includes("/athletes/search/")
        ? {
            cards: [{ id: 9, name: "Альфова Синтетик", date_of_birth: "2014-02-03", club: "Тестовый клуб", status: "former", same_birth: true }],
            federation: [
              {
                id: 77, source: "Тестовая федерация", full_name: "Альфова Синтетика", birth_year: 2014, gender: "female",
                team: "Команда", region: "Регион", profile_url: "", starts: 3, last_start: "2026-02-01", linked_athlete_ids: [],
              },
            ],
            live: [],
          }
        : url.includes("/me/")
          ? me
          : url.includes("/options/")
            ? options
            : roster;
      return new Response(JSON.stringify(data), { status: 200 });
    });
    render(
      <MemoryRouter>
        <ManageApp api={new ManageApi(fetchImpl)} />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Добавить спортсмена" }));
    const dialog = await screen.findByRole("dialog", { name: "Новый спортсмен" });
    fireEvent.change(within(dialog).getByLabelText("Фамилия"), { target: { value: "Альфова" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Найти" }));
    const region = await within(dialog).findByRole("region", { name: "Найдено в базе" });
    expect(within(region).getByText(/та же дата рождения/)).toBeInTheDocument();
    expect(within(region).getByRole("button", { name: "Вернуть в состав" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/athletes/search/?surname="))).toBe(true);
    fireEvent.click(within(region).getByRole("button", { name: "Создать карточку" }));
    const form = await screen.findByRole("dialog", { name: "Новый спортсмен" });
    expect(within(form).getByLabelText("Фамилия")).toHaveValue("Альфова");
    expect(within(form).getByRole("radio", { name: "Женский" })).toHaveAttribute("aria-checked", "true");
  });
});
