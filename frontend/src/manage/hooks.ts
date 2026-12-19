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
