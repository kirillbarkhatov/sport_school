/**
 * Перетаскивание файлов (BL-65): цель перетаскивания, подсказка типа по имени файла, очередь загрузок.
 */
import { useState } from "react";
import type { AthleteCard, ManageApi } from "./api";
import { errorText } from "./hooks";

/** Тип перетаскиваемого файла из панели (id документа без спортсмена). */
export const UNBOUND_MIME = "application/x-manage-unbound";

/** Тип по имени файла — как `_guess_type` на сервере (`manage_api/sections.py`). */
export function guessDocType(name: string): string {
  const text = name.toLowerCase().replaceAll("ё", "е");
  const rules: [string, string][] = [
    ["справк", "medical_certificate"],
    ["мед", "medical_certificate"],
    ["страх", "insurance"],
    ["свидет", "birth_certificate"],
    ["омс", "oms"],
    ["полис", "oms"],
  ];
  return rules.find(([needle]) => text.includes(needle))?.[1] ?? "";
}

/** Есть ли в перетаскивании файлы с диска или файл из панели. */
export function dragKind(e: React.DragEvent): "files" | "unbound" | null {
  const types = Array.from(e.dataTransfer?.types ?? []);
  if (types.includes(UNBOUND_MIME)) return "unbound";
  if (types.includes("Files")) return "files";
  return null;
}

/** Обработчики цели перетаскивания: подсветка, файлы с диска и файл из панели. */
export function useDropTarget(handlers: { onFiles: (files: File[]) => void; onUnbound?: (id: number) => void }) {
  const [over, setOver] = useState(false);
  const props = {
    onDragOver: (e: React.DragEvent) => {
      const kind = dragKind(e);
      if (!kind || (kind === "unbound" && !handlers.onUnbound)) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = kind === "unbound" ? "link" : "copy";
      setOver(true);
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: React.DragEvent) => {
      const kind = dragKind(e);
      if (!kind) return;
      e.preventDefault();
      e.stopPropagation();
      setOver(false);
      if (kind === "unbound") {
        const id = Number(e.dataTransfer.getData(UNBOUND_MIME));
        if (id && handlers.onUnbound) handlers.onUnbound(id);
      } else if (e.dataTransfer.files.length) {
        handlers.onFiles(Array.from(e.dataTransfer.files));
      }
    },
  };
  return [over, props] as const;
}

export type QueueItem = { key: number; file: File; type: string; state: "wait" | "busy" | "done" | "error"; message?: string };

let queueKey = 0;
export function queueItems(files: File[], type?: string): QueueItem[] {
  return files.map((file, i) => ({
    key: ++queueKey,
    file,
    type: (i === 0 && type) || guessDocType(file.name),
    state: "wait",
  }));
}

/** Загрузка очереди по одному файлу; результат по каждому — через `update`, новая карточка — через `onUploaded`. */
export async function uploadQueue(
  api: ManageApi,
  cardId: number,
  items: QueueItem[],
  update: (key: number, patch: Partial<QueueItem>) => void,
  onUploaded: (card: AthleteCard, text: string) => void,
) {
  for (const item of items) {
    if (item.state === "done" || item.state === "busy" || !item.type) continue;
    update(item.key, { state: "busy", message: undefined });
    const form = new FormData();
    form.append("doc_type", item.type);
    form.append("file", item.file);
    try {
      const next = await api.uploadDocument(cardId, form);
      update(item.key, { state: "done" });
      onUploaded(next, `Загружено: ${item.file.name}`);
    } catch (e) {
      update(item.key, { state: "error", message: errorText(e) });
    }
  }
}
