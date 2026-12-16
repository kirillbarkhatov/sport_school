import { useMemo } from "react";
import { Outlet, useParams } from "react-router";
import { LiveApi } from "../api/client";
import type { LiveContext } from "./context";
import { usePoll } from "./usePoll";
import { NowBar } from "./NowBar";
import { useTelegramBackButton } from "./useTelegramBackButton";
import { WebBar } from "./WebBar";

/** Общая часть всех экранов трансляции: опрос события, ошибки 404/410, контекст для экранов. */
export function EventLayout() {
  const { token = "" } = useParams();
  const api = useMemo(() => new LiveApi(token), [token]);
  const poll = usePoll(token ? `event:${token}` : null, (signal) => api.event(signal));
  useTelegramBackButton(token);

  if (poll.final) {
    const closed = "status" in (poll.error ?? {}) && (poll.error as { status: number }).status === 410;
    return (
      <main className="page">
        <h1 className="title">{closed ? "Трансляция закрыта" : "Трансляция не найдена"}</h1>
        <p className="muted">
          {closed ? "Организатор закрыл трансляцию." : "Проверьте ссылку или откройте трансляцию из канала."}
        </p>
      </main>
    );
  }
  if (!poll.data) {
    return (
      <main className="page">
        <p className="eyebrow">LIVE</p>
        <p className="muted" role="status">
          {poll.error ? "Не удаётся загрузить трансляцию, пробуем снова…" : "Трансляция загружается…"}
        </p>
      </main>
    );
  }
  const context: LiveContext = {
    token,
    api,
    event: poll.data,
    updatedAt: poll.updatedAt,
    stale: poll.error != null,
    refresh: poll.refresh,
  };
  return (
    <>
      <WebBar token={token} />
      <Outlet context={context} />
      <NowBar token={token} event={poll.data} />
    </>
  );
}
