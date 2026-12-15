import { describe, expect, it, vi } from "vitest";

import { LiveApi, LiveApiError, type LiveEvent } from "./client";

const EVENT = { title: "Кубок", version: 3, groups: [] } as unknown as LiveEvent;

function json(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
}

describe("LiveApi", () => {
  it("шлёт If-None-Match и на 304 отдаёт прежние данные", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(EVENT, { headers: { ETag: '"3.1"' } }))
      .mockResolvedValueOnce(new Response(null, { status: 304, headers: { ETag: '"3.1"' } }));
    const api = new LiveApi("tok/en", fetchMock);

    const first = await api.event();
    expect(first).toEqual({ data: EVENT, etag: '"3.1"', changed: true });
    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/live/v1/events/tok%2Fen/", expect.anything());

    const second = await api.event();
    expect(second.changed).toBe(false);
    expect(second.data).toBe(first.data);
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/live/v1/events/tok%2Fen/",
      expect.objectContaining({ headers: expect.objectContaining({ "If-None-Match": '"3.1"' }) }),
    );
  });

  it("строит пути группы и стартового порядка", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(json({})));
    const api = new LiveApi("t", fetchMock);
    await api.groupTable(7);
    await api.startList(7, 2);
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual([
      "/api/live/v1/events/t/groups/7/",
      "/api/live/v1/events/t/groups/7/start-list/?run=2",
    ]);
  });

  it("410 — окончательная ошибка с текстом сервера", async () => {
    const api = new LiveApi("t", vi.fn().mockResolvedValue(json({ detail: "Трансляция закрыта." }, { status: 410 })));
    const error = await api.event().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(LiveApiError);
    expect((error as LiveApiError).isFinal).toBe(true);
    expect((error as LiveApiError).message).toBe("Трансляция закрыта.");
  });
});
