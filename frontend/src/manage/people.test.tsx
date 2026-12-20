import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ManageApi } from "./api";
import { ManageApp } from "./App";
import { card, me, roster } from "./testData";

// BL-70: похожий человек при создании — 409 с кандидатами; создать можно только явным «Это другой человек».
const options = {
  groups: [],
  ranks: [],
  first_seasons: [{ value: "unknown", label: "Не указан" }],
  max_document_mb: 20,
};

beforeEach(() => {
  document.cookie = "csrftoken=synthetic-csrf";
});

describe("кабинет менеджера: создание без дублей (BL-70)", () => {
  it("409 — показывает похожих, «Это другой человек» повторяет запрос с force_new", async () => {
    const posts: unknown[] = [];
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method === "POST" && url.endsWith("/athletes/")) {
        const body = JSON.parse(String(init?.body));
        posts.push(body);
        if (!body.force_new) {
          return new Response(
            JSON.stringify({
              detail: "Похожий человек уже есть в базе.",
              candidates: [
                {
                  person_id: 5,
                  surname: "Синтетов",
                  name: "Пробник",
                  middlename: "",
                  date_of_birth: null,
                  is_athlete: true,
                  reasons: ["name"],
                  score: 30,
                },
              ],
            }),
            { status: 409 },
          );
        }
        return new Response(JSON.stringify({ ...card, id: 99 }), {
          status: 201,
        });
      }
      const data = url.includes("/athletes/search/")
        ? { cards: [], federation: [], live: [] }
        : url.includes("/me/")
          ? me
          : url.includes("/options/")
            ? options
            : url.includes("/similar/")
              ? []
              : url.includes("/roster/")
                ? roster
                : card;
      return new Response(JSON.stringify(data), { status: 200 });
    });
    render(
      <MemoryRouter>
        <ManageApp api={new ManageApi(fetchImpl)} />
      </MemoryRouter>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Добавить спортсмена" }),
    );
    const search = await screen.findByRole("dialog", {
      name: "Новый спортсмен",
    });
    fireEvent.change(within(search).getByLabelText("Фамилия"), {
      target: { value: "Синтетов" },
    });
    fireEvent.click(within(search).getByRole("button", { name: "Найти" }));
    fireEvent.click(
      await within(search).findByRole("button", { name: "Создать карточку" }),
    );
    const form = await screen.findByRole("dialog", { name: "Новый спортсмен" });
    fireEvent.change(within(form).getByLabelText("Имя"), {
      target: { value: "Пробник" },
    });
    fireEvent.click(within(form).getByRole("radio", { name: "Мужской" }));
    fireEvent.click(
      within(form).getByRole("button", { name: "Добавить в состав" }),
    );
    const alert = await within(form).findByRole("alert", {
      name: "Похожие люди",
    });
    expect(within(alert).getByText(/Синтетов Пробник/)).toBeInTheDocument();
    expect(posts).toHaveLength(1);
    fireEvent.click(
      within(alert).getByRole("button", {
        name: "Это другой человек — создать",
      }),
    );
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toMatchObject({
      surname: "Синтетов",
      name: "Пробник",
      force_new: true,
    });
  });
});
