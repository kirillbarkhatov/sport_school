import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LiveApiError, type Fetched } from "../api/client";
import { usePoll } from "./usePoll";

const ok = (data: number, changed = true): Fetched<number> => ({ data, etag: '"e"', changed });

describe("usePoll", () => {
  it("опрашивает по интервалу, 304 оставляет прежние данные", async () => {
    const load = vi.fn().mockResolvedValueOnce(ok(1)).mockResolvedValue(ok(1, false));
    const { result } = renderHook(() => usePoll("k", load, 20));
    await waitFor(() => expect(result.current.data).toBe(1));
    await waitFor(() => expect(load.mock.calls.length).toBeGreaterThanOrEqual(3));
    expect(result.current.data).toBe(1);
    expect(result.current.error).toBeNull();
  });

  it("сбой сети не стирает данные; при возврате сети — запрос сразу", async () => {
    const load = vi
      .fn()
      .mockResolvedValueOnce(ok(1))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(ok(2));
    const { result } = renderHook(() => usePoll("k", load, 20));
    await waitFor(() => expect(result.current.error).toBeInstanceOf(TypeError));
    expect(result.current.data).toBe(1);
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() => expect(result.current.data).toBe(2));
    expect(result.current.error).toBeNull();
  });

  it("404/410 — опрос останавливается", async () => {
    const load = vi.fn().mockRejectedValue(new LiveApiError(410, "Закрыта"));
    const { result } = renderHook(() => usePoll("k", load, 10));
    await waitFor(() => expect(result.current.final).toBe(true));
    await new Promise((r) => setTimeout(r, 50));
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("смена ключа сбрасывает данные, null — без запросов", async () => {
    const load = vi.fn().mockResolvedValue(ok(5));
    const { result, rerender } = renderHook(({ k }) => usePoll(k, load, 1000), {
      initialProps: { k: null as string | null },
    });
    await new Promise((r) => setTimeout(r, 20));
    expect(load).not.toHaveBeenCalled();
    rerender({ k: "a" });
    await waitFor(() => expect(result.current.data).toBe(5));
    rerender({ k: "b" });
    expect(result.current.data).toBeNull();
  });
});
