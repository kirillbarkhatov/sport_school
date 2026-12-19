import { useEffect, useState } from "react";
import { loadOptions, ManageApiError, type Options } from "./api";
import { useManage } from "./context";

/** Справочники кабинета (клубы, группы, разряды, сезоны, типы документов). */
export function useOptions(): Options | null {
  const { api } = useManage();
  const [options, setOptions] = useState<Options | null>(null);
  useEffect(() => {
    let alive = true;
    loadOptions(api)
      .then((o) => alive && setOptions(o))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [api]);
  return options;
}

export const errorText = (e: unknown) => (e instanceof ManageApiError ? e.message : "Не удалось выполнить запрос");

/** Открыть файл по подписанной ссылке в новой вкладке: вкладка — сразу (иначе браузер заблокирует), адрес — потом. */
export async function openSigned(getUrl: () => Promise<{ url: string }>, onError: (text: string) => void) {
  const win = window.open("", "_blank");
  try {
    const { url } = await getUrl();
    if (win) {
      win.opener = null;
      win.location.href = url;
    } else window.location.href = url;
  } catch (e) {
    win?.close();
    onError(errorText(e));
  }
}
