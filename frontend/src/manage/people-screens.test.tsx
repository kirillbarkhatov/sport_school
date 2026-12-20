import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { card, me, roster } from "./testData";

// BL-77, BL-79: экраны «Люди» и блоки карточки. Данные синтетические.

const candidate = {
  external_athlete_id: 31,
  source: "Синтетическая федерация",
  full_name: "АЛЬФОВА Синтетик",
  birth_year: 2014,
  team: "Чужая СШ",
  region: "",
  profile_url: "https://example.test/a/31",
  score: 85,
  reasons: ["фамилия и имя", "год рождения", "другая команда: Чужая СШ"],
  exact: false,
};

const ready = [
  {
    person_id: 11,
    name: "Родитель Тест",
    relation: "Мама",
    family_id: 2,
    children: [{ id: 1, name: "Альфова Синтетик" }],
    has_telegram_id: true,
    has_phone: true,
    in_whatsapp: true,
    status: "none",
    status_label: "нет учётной записи",
  },
];

const hints = {
  hints: [
    { kind: "telegram", ref: "7", person_id: 11, person: "Родитель Тест", title: "Участник чата Telegram: Синт", detail: "совпал ник", can_accept: true },
    { kind: "fed_team", ref: "31:чужая сш", person_id: 12, athlete_id: 1, person: "Альфова Синтетик", title: "Другая команда: Чужая СШ — проверить период в клубе", detail: "Синтетическая федерация", can_accept: false },
  ],
};

const duplicates = {
  clusters: [],
  namesakes: [
    {
      key: "12-13",
      people: [
        { person_id: 12, name: "Альфова Синтетик", date_of_birth: "2014-02-03", athlete_id: 1, suggested: false },
        { person_id: 13, name: "Альфова Синтетик", date_of_birth: null, athlete_id: 2, suggested: false },
      ],
    },
  ],
};

const visibility = {
  athlete_id: 1,
  is_member: true,
  representatives: [
    {
      person_id: 11,
      name: "Родитель Тест",
      relation: "Мама",
      steps: [
        { key: "contact", label: "Контакт", ok: true, detail: "" },
        { key: "account", label: "Учётная запись", ok: false, detail: "не входил в бот" },
        { key: "access", label: "Доступ", ok: false, detail: "доступ не выдан" },
        { key: "period", label: "Открытый период в клубе", ok: true, detail: "" },
        { key: "sees", label: "Видит ребёнка", ok: false, detail: "" },
      ],
      reason: "не входил в бот",
      actions: ["invite", "give_access"],
    },
  ],
};

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });

function setup(path: string, routes: Record<string, (body: unknown) => Response>) {
  const calls: { method: string; url: string; body?: unknown }[] = [];
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    const key = `${method} ${url.replace("/api/manage/v1", "").replace(/\?.*$/, "")}`;
    if (routes[key]) return routes[key]!(body);
    if (url.includes("/me/")) return json(me);
    if (url.includes("/roster/")) return json(roster);
    if (url.includes("/options/")) return json({ clubs: [], groups: [], ranks: [], seasons: [], doc_types: [], relations: [] });
    if (url.includes("/athletes/1/")) return json(card);
    return json({});
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <ManageApp api={new ManageApi(fetchImpl)} />
    </MemoryRouter>,
  );
  return calls;
}

describe("«Люди» (BL-79)", () => {
  it("готовы к Кабинету: пригласить — ссылка и WhatsApp", async () => {
    const calls = setup("/people", {
      "GET /people/ready/": () => json(ready),
      "POST /people/ready/11/invite/": () =>
        json(
          {
            person: "Родитель Тест",
            link: "https://t.me/test_bot?start=inv_x",
            qr: "data:image/svg+xml;base64,AA==",
            expires: "2027-01-01T00:00:00Z",
            whatsapp: "https://wa.me/79990000000?text=x",
          },
          201,
        ),
    });
    expect(await screen.findByText("Родитель Тест")).toBeInTheDocument();
    expect(screen.getByText(/в чате WhatsApp/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Пригласить: Родитель Тест" }));
    const dialog = await screen.findByRole("dialog", { name: "Приглашение: Родитель Тест" });
    expect(within(dialog).getByText("https://t.me/test_bot?start=inv_x")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Открыть WhatsApp" })).toHaveAttribute("href", "https://wa.me/79990000000?text=x");
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/people/ready/11/invite/"))).toBe(true);
  });

  it("кандидаты федерации: связать и «Не он»; псевдонимы команды", async () => {
    const calls = setup("/people", {
      "GET /people/ready/": () => json([]),
      "GET /people/federation/": () => json({ rows: [{ athlete_id: 1, name: "Альфова Синтетик", date_of_birth: "2014-02-03", candidates: [candidate] }] }),
      "GET /club/": () => json({ name: "Тестовый клуб", protocol_names: ["Тест-клуб"] }),
      "PATCH /club/": (body) => json({ name: "Тестовый клуб", protocol_names: (body as { protocol_names: string[] }).protocol_names.filter(Boolean) }),
      "POST /athletes/1/external-links/": () => json(card),
      "POST /athletes/1/external-links/31/reject/": () => json(card),
    });
    fireEvent.click(await screen.findByRole("tab", { name: "Кандидаты федерации" }));
    expect(await screen.findByText(/другая команда: Чужая СШ/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Связать: АЛЬФОВА Синтетик" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/athletes/1/external-links/"))?.body).toEqual({ external_athlete_id: 31 }));
    fireEvent.click(await screen.findByRole("button", { name: "Не он: АЛЬФОВА Синтетик" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/external-links/31/reject/"))).toBe(true));

    const textarea = await screen.findByDisplayValue("Тест-клуб");
    fireEvent.change(textarea, { target: { value: "Тест-клуб\nТК Синтетик" } });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ protocol_names: ["Тест-клуб", "ТК Синтетик"] }));
  });

  it("подсказки: «Это он» для Telegram, у федерации — только «Скрыть»", async () => {
    const calls = setup("/people", {
      "GET /people/ready/": () => json([]),
      "GET /people/hints/": () => json(hints),
      "POST /people/hints/accept/": () => json({ detail: "Участник чата связан с человеком. Доступ — только через «Дать доступ»" }),
      "POST /people/hints/dismiss/": () => json({ detail: "Подсказка скрыта" }),
    });
    fireEvent.click(await screen.findByRole("tab", { name: "Подсказки" }));
    fireEvent.click(await screen.findByRole("button", { name: "Это он: Родитель Тест" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/hints/accept/"))?.body).toEqual({ kind: "telegram", ref: "7", person_id: 11 }));
    expect(await screen.findByText(/Доступ — только через/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Принять: Альфова Синтетик" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Скрыть: Альфова Синтетик" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/hints/dismiss/"))).toBe(true));
  });

  it("дубли: объединить только после проверки; «Разные люди»", async () => {
    const merges: unknown[] = [];
    const calls = setup("/people", {
      "GET /people/ready/": () => json([]),
      "GET /people/duplicates/": () => json(duplicates),
      "POST /people/duplicates/merge/": (body) => {
        merges.push(body);
        return json({ keep: 12, drop: 13, moved: { "school.athlete": 1 }, dropped: {}, dry_run: (body as { dry_run: boolean }).dry_run });
      },
      "POST /people/duplicates/dismiss/": () => json({ detail: "Отмечено: разные люди" }),
    });
    fireEvent.click(await screen.findByRole("tab", { name: "Дубли" }));
    fireEvent.click(await screen.findByRole("button", { name: "Объединить" }));
    const dialog = await screen.findByRole("dialog", { name: "Объединить карточки" });
    const confirm = within(dialog).getByRole("button", { name: "Объединить" });
    expect(confirm).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Проверить" }));
    expect(await within(dialog).findByRole("status")).toHaveTextContent("Перейдёт: 1");
    fireEvent.click(confirm);
    await waitFor(() => expect(merges).toHaveLength(2));
    expect(merges).toEqual([
      { keep_person_id: 12, drop_person_id: 13, dry_run: true, cluster_id: null },
      { keep_person_id: 12, drop_person_id: 13, dry_run: false, cluster_id: null },
    ]);
    fireEvent.click(await screen.findByRole("button", { name: "Разные люди" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/duplicates/dismiss/"))?.body).toEqual({ person_ids: [12, 13] }));
  });
});

describe("карточка спортсмена (BL-77, BL-79)", () => {
  it("«Почему не видит» — шаги и «Пригласить»", async () => {
    const calls = setup("/athletes/1", {
      "GET /athletes/1/visibility/": () => json(visibility),
      "POST /people/ready/11/invite/": () =>
        json({ person: "Родитель Тест", link: "https://t.me/test_bot?start=inv_y", qr: "", expires: "2027-01-01T00:00:00Z", whatsapp: "" }, 201),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Почему не видит Кабинет?" }));
    const section = await screen.findByRole("region", { name: "Почему не видит" });
    expect(await within(section).findByText(/не входил в бот/)).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Родитель Тест: пригласить" }));
    const dialog = await screen.findByRole("dialog", { name: "Приглашение: Родитель Тест" });
    expect(within(dialog).queryByRole("link", { name: "Открыть WhatsApp" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/people/ready/11/invite/"))).toBe(true);
  });

  it("кандидаты в федерациях и «Снять связь»", async () => {
    const linked = { ...card, external: [{ id: 30, source: "Синтетическая федерация", full_name: "АЛЬФОВА С.", birth_year: 2014, profile_url: "", auto: true }] };
    const calls = setup("/athletes/1", {
      "GET /athletes/1/": () => json(linked),
      "GET /athletes/1/external-candidates/": () => json({ candidates: [candidate] }),
      "POST /athletes/1/external-links/30/reject/": () => json(card),
    });
    const section = await screen.findByRole("region", { name: "Федерации" });
    expect(within(section).getByText(/связано автоматически/)).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Кандидаты в федерациях" }));
    expect(await within(section).findByRole("button", { name: "Связать: АЛЬФОВА Синтетик" })).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Снять связь: АЛЬФОВА С." }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/external-links/30/reject/"))).toBe(true));
  });
});
