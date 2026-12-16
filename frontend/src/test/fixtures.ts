/** Синтетическая трансляция (люди и клубы выдуманы) в форме ответов API v1 — типы из схемы. */
import type {
  EventList,
  FinalProtocol,
  GroupSummary,
  GroupTable,
  LiveEvent,
  RunValue,
  Schedule,
  SearchHit,
  StartList,
  TableRow,
} from "../api/client";

const t = (ms: number, display: string): RunValue => ({ ms, status: null, display });
const st = (status: string): RunValue => ({ ms: null, status, display: status });
const empty: RunValue = { ms: null, status: null, display: "" };

const g11: GroupSummary = {
  id: 11,
  sheet_name: "Слалом",
  name: "Девушки 2012–2013",
  phase: "run2",
  single_run: false,
  current_run: 2,
  total: 6,
  finishers: 3,
  out: 1,
  waiting: 2,
  runs: [
    { run: 1, total: 6, processed: 6, finished: 5, out: 1, waiting: 0, statuses: [{ status: "DNF", count: 1 }] },
    { run: 2, total: 5, processed: 3, finished: 3, out: 0, waiting: 2, statuses: [] },
  ],
};
const g12: GroupSummary = {
  id: 12,
  sheet_name: "Слалом",
  name: "Юноши 2012–2013",
  phase: "completed",
  single_run: false,
  current_run: 2,
  total: 4,
  finishers: 4,
  out: 0,
  waiting: 0,
  runs: [
    { run: 1, total: 4, processed: 4, finished: 4, out: 0, waiting: 0, statuses: [] },
    { run: 2, total: 4, processed: 4, finished: 4, out: 0, waiting: 0, statuses: [] },
  ],
};
const g13: GroupSummary = {
  id: 13,
  sheet_name: "Слалом",
  name: "Девушки 2014",
  phase: "not_started",
  single_run: false,
  current_run: 1,
  total: 5,
  finishers: 0,
  out: 0,
  waiting: 5,
  runs: [
    { run: 1, total: 5, processed: 0, finished: 0, out: 0, waiting: 5, statuses: [] },
    { run: 2, total: 5, processed: 0, finished: 0, out: 0, waiting: 5, statuses: [] },
  ],
};
const g14: GroupSummary = {
  id: 14,
  sheet_name: "Слалом-гигант",
  name: "Мастерс",
  phase: "run1",
  single_run: true,
  current_run: 1,
  total: 3,
  finishers: 1,
  out: 0,
  waiting: 2,
  runs: [{ run: 1, total: 3, processed: 1, finished: 1, out: 0, waiting: 2, statuses: [] }],
};
export const groups: GroupSummary[] = [g11, g12, g13, g14];

export const event: LiveEvent = {
  title: "Тестовый кубок, 1 этап",
  date: "29.12.2026",
  status: "running",
  started: true,
  finished: false,
  version: 42,
  generated_at: "2026-12-29T08:30:00Z",
  groups,
  live: {
    focus: { group_id: 11, run: 2 },
    last_finisher: {
      start_number: 7,
      full_name: "Альфа Анна Тестовна",
      club: "СШ Север",
      birth_year: 2012,
      group_id: 11,
      run: 2,
      result: t(47780, "47.78"),
      place: 1,
      finished_at: "2026-12-29T08:29:55Z",
    },
    correction: null,
    on_course: [
      { start_number: 9, full_name: "Бета Вера Тестовна", club: "СШ Юг", birth_year: 2013, eta: null },
    ],
    next: [
      { start_number: 4, full_name: "Гамма Галина Тестовна", club: "СШ Запад", birth_year: 2012, eta: null },
      { start_number: 2, full_name: "Дельта Дарья Тестовна", club: "СШ Восток", birth_year: 2013, eta: null },
    ],
    upcoming: [
      { start_number: 9, full_name: "Бета Вера Тестовна", club: "СШ Юг", birth_year: 2013, eta: "2020-12-29T08:29:00Z" },
      { start_number: 4, full_name: "Гамма Галина Тестовна", club: "СШ Запад", birth_year: 2012, eta: "2099-12-29T08:31:00Z" },
      { start_number: 2, full_name: "Дельта Дарья Тестовна", club: "СШ Восток", birth_year: 2013, eta: null },
      { start_number: 3, full_name: "Эпсилон Ева Тестовна", club: "СШ Юг", birth_year: 2013, eta: null },
    ],
    missing: [{ start_number: 5, full_name: "Зета Зоя Тестовна", club: "СШ Север", birth_year: 2012 }],
  },
};

function row(over: Partial<TableRow> & Pick<TableRow, "start_number" | "full_name" | "place">): TableRow {
  return {
    club: "СШ Юг",
    birth_year: 2012,
    run1: empty,
    run2: empty,
    total: empty,
    gap_ms: null,
    waiting: false,
    note: "",
    auto_finalized: false,
    highlight: false,
    place_change: null,
    best_run1: false,
    best_run2: false,
    ...over,
  };
}

export const table11: GroupTable = {
  group: g11,
  rows: [
    row({
      start_number: 7,
      full_name: "Альфа Анна Тестовна",
      club: "СШ Север",
      place: 1,
      run1: t(48250, "48.25"),
      run2: t(47780, "47.78"),
      total: t(96030, "1:36.03"),
      place_change: 1,
      best_run2: true,
    }),
    row({
      start_number: 5,
      full_name: "Ёта Елена Тестовна",
      place: 2,
      highlight: true,
      run1: t(48100, "48.10"),
      run2: t(48750, "48.75"),
      total: t(96850, "1:36.85"),
      gap_ms: 820,
      place_change: -1,
      best_run1: true,
    }),
    row({ start_number: 3, full_name: "Жета Жанна Тестовна", place: 3, run1: t(49000, "49.00"), run2: st("DNF"), total: st("DNF") }),
    row({ start_number: 9, full_name: "Бета Вера Тестовна", place: 4, run1: t(48900, "48.90"), waiting: true }),
    row({ start_number: 4, full_name: "Гамма Галина Тестовна", place: 5, run1: t(49500, "49.50"), waiting: true }),
    row({ start_number: 2, full_name: "Дельта Дарья Тестовна", place: 6, run1: st("DNS"), run2: empty, total: st("DNS") }),
  ],
  after_run1: [
    row({ start_number: 5, full_name: "Ёта Елена Тестовна", place: 1, run1: t(48100, "48.10"), run2: null, total: empty }),
    row({ start_number: 7, full_name: "Альфа Анна Тестовна", place: 2, run1: t(48250, "48.25"), run2: null, total: empty, gap_ms: 150 }),
  ],
};

export const start11run2: StartList = {
  group: g11,
  run: 2,
  rows: [
    {
      order: 1,
      start_number: 7,
      full_name: "Альфа Анна Тестовна",
      club: "СШ Север",
      birth_year: 2012,
      state: "finished",
      result: t(47780, "47.78"),
      eta: null,
    },
    {
      order: 2,
      start_number: 9,
      full_name: "Бета Вера Тестовна",
      club: "СШ Юг",
      birth_year: 2013,
      state: "waiting",
      result: empty,
      eta: "2026-12-29T08:31:00Z",
    },
  ],
};

export const start11run1: StartList = { ...start11run2, run: 1, rows: start11run2.rows.slice(0, 1) };

export const final: FinalProtocol = {
  title: "Тестовый кубок, 1 этап",
  date: "29.12.2026",
  status: "finished",
  finished: true,
  version: 50,
  groups: [table11, { group: g12, rows: [table11.rows[1]!], after_run1: [] }],
};

export const catalog: EventList = {
  live: [
    {
      token: "tok",
      title: "Тестовый кубок, 1 этап",
      date: "29.12.2026",
      status: "running",
      started_at: "2026-12-29T08:00:00Z",
      finished_at: null,
      groups: 4,
      participants: 18,
    },
  ],
  past: [
    {
      token: "old1",
      title: "Предсезонный старт",
      date: "14.12.2026",
      status: "finished",
      started_at: "2026-12-14T08:00:00Z",
      finished_at: "2026-12-14T12:00:00Z",
      groups: 6,
      participants: 71,
    },
    {
      token: "old2",
      title: "Закрытие сезона",
      date: "22.03.2026",
      status: "finished",
      started_at: "2026-03-22T08:00:00Z",
      finished_at: "2026-03-22T12:00:00Z",
      groups: 9,
      participants: 104,
    },
  ],
};

export const schedule: Schedule = {
  items: [
    {
      title: "Открытие сезона",
      date_start: "2026-12-28",
      date_end: "2026-12-29",
      venue: "Тестовая гора",
      region: "",
      disciplines: "GS",
      official: true,
      source: "Федерация А",
      url: "https://federation.example/1/",
    },
    {
      title: "Новогодний старт",
      date_start: "2027-01-05",
      date_end: null,
      venue: "",
      region: "",
      disciplines: "SL",
      official: false,
      source: "Федерация Б",
      url: "",
    },
  ],
};

export const searchHits: SearchHit[] = [
  {
    start_number: 7,
    full_name: "Альфа Анна Тестовна",
    club: "СШ Север",
    birth_year: 2012,
    event: { token: "tok", title: "Тестовый кубок, 1 этап", date: "29.12.2026" },
    group: { id: 11, name: "Девушки 2012–2013" },
  },
];
