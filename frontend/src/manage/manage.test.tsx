import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ManageApi, type AthleteCard, type Me, type Roster } from "./api";
import { ManageApp } from "./App";
import { matches } from "./filters";

const me: Me = {
  user: { name: "Менеджер Тест", is_superuser: false, roles: ["manager"], has_password: true, has_telegram: false },
  organization: { name: "Тестовый клуб", slug: "test" },
  current_season: { value: "2026-2027", label: "2026/27" },
  seasons: [
    { value: "2026-2027", label: "2026/27" },
    { value: "2025-2026", label: "2025/26" },
  ],
  features: { legacy_site: false, coach_view: false, roster_transfer: false, file_delete: false },
};

const cell = (type: string, status: string, text: string, has_file = true) => ({
  type,
  label: { medical_certificate: "Медицинская справка", insurance: "Страховка", birth_certificate: "Свидетельство", oms: "Полис ОМС" }[type]!,
  status: status as "ok",
  text,
  valid_until: null,
  link_id: status === "missing" ? null : 1,
  has_file,
  paper_original: !has_file,
});

const row = (id: number, surname: string, age_group: string, med: string, extra: Partial<Roster["rows"][number]> = {}) => ({
  id,
  surname,
  name: "Синтетик",
  middlename: "",
  date_of_birth: "2014-02-03",
  gender: "female",
  age_group,
  groups: ["Группа А"],
  rank: "",
  photo_url: "",
  documents: [
    cell("medical_certificate", med, med === "ok" ? "до 01.05.2027" : "срок не указан"),
    cell("insurance", "ok", "до 01.02.2027"),
    cell("birth_certificate", "ok", "есть у клуба, файла нет", false),
    cell("oms", "missing", "нет документа"),
  ],
  attention: true,
  no_file: true,
  duplicate: false,
  ...extra,
});

const roster: Roster = {
  season: "2026-2027",
  season_label: "2026/27",
  read_only: false,
  rows: [row(1, "Альфова", "2013–2014", "ok"), row(2, "Бетова", "2015–2016", "no_date", { duplicate: true })],
  summary: {
    total: 2,
    attention: 2,
    no_file: 2,
    documents: ["medical_certificate", "insurance", "birth_certificate", "oms"].map((type) => ({
      type,
      label: type,
      ok: 1,
      expiring: 0,
      expired: 0,
      missing: 0,
      no_date: 1,
    })),
  },
};

const card: AthleteCard = {
  id: 1,
  surname: "Альфова",
  name: "Синтетик",
  middlename: "",
  date_of_birth: "2014-02-03",
  gender: "female",
  age_group: "2013–2014",
  groups: [{ id: 1, name: "Группа А" }],
  rank: "II",
  first_season: "2019-2020",
  first_season_label: "2019/20",
  club: "Тестовый клуб",
  is_member: true,
  former_clubs: ["Другой клуб (2018/19)"],
  photo_url: "",
  representatives: [{ name: "Родитель Тест", relation: "Мама", has_telegram: true }],
  season_documents: roster.rows[0]!.documents,
  documents: [],
  periods: [
    {
      id: 1,
      club: "Тестовый клуб",
      club_id: 1,
      season_from: "",
      season_to: "",
      season_from_label: "",
      season_to_label: "",
      date_from: null,
      date_to: null,
      is_open: true,
      source: "import",
      confirmed: true,
      note: "",
    },
  ],
  journal: [{ at: "2026-12-19T10:00:00Z", action: "club_membership_open", text: "Открыт период в клубе", actor: "" }],
  duplicate: false,
};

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
