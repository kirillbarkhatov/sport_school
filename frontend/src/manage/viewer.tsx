/** Просмотр файла в окне для /manage/ (BL-63): PDF — во фрейме, картинки — <img>, листание версий. */
import { useCallback, useState } from "react";
import { FileViewer, type ViewerItem } from "../shared/FileViewer";

export function useViewer(onError?: (text: string) => void) {
  const [state, setState] = useState<{ items: ViewerItem[]; start: number } | null>(null);
  const open = useCallback((items: ViewerItem[], start = 0) => setState({ items, start }), []);
  const element = state ? (
    <FileViewer items={state.items} start={state.start} onClose={() => setState(null)} onError={onError} />
  ) : null;
  return [element, open] as const;
}
