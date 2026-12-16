import { useEffect } from "react";
import { useMatch, useNavigate } from "react-router";
import { getTelegram } from "../telegram";

/**
 * B17: системная кнопка «Назад» Telegram на внутренних экранах трансляции (таблица, стартовый порядок,
 * протокол, избранное) ведёт на Live; на самом Live её нет — там у Telegram своя кнопка «Закрыть».
 */
export function useTelegramBackButton(token: string) {
  const navigate = useNavigate();
  const atLive = useMatch("/:token") != null;
  useEffect(() => {
    const button = getTelegram()?.BackButton;
    if (!button || !token) return;
    if (atLive) {
      button.hide();
      return;
    }
    const back = () => navigate(`/${encodeURIComponent(token)}`);
    button.onClick(back);
    button.show();
    return () => {
      button.offClick(back);
      button.hide();
    };
  }, [atLive, navigate, token]);
}
