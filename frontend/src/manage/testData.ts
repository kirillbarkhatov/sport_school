/** Синтетические данные тестов кабинета менеджера. */
import type { AthleteCard, Me, Roster } from "./api";

export const me: Me = {
  user: { name: "Менеджер Тест", is_superuser: false, roles: ["manager"], has_password: true, has_telegram: false },
  organization: { name: "Тестовый клуб", slug: "test" },
  current_season: { value: "2026-2027", label: "2026/27" },
  seasons: [
    { value: "2026-2027", label: "2026/27" },
    { value: "2025-2026", label: "2025/26" },
  ],
  features: { legacy_site: false, coach_view: false, coach_only: false, roster_transfer: false, file_delete: false },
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

export const roster: Roster = {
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

export const card: AthleteCard = {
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
  representatives: [
    {
      person_id: 11,
      name: "Родитель Тест",
      relation: "Мама",
      has_telegram: true,
      has_telegram_id: false,
      status: "none",
      status_label: "нет учётной записи",
    },
  ],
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
  external: [],
  duplicate: false,
};
