/**
 * Просмотр файла в том же окне (BL-63): окно поверх страницы, картинка — <img>, PDF — <iframe> на сайте или
 * pdf.js (отдельный чанк) в Кабинете: Telegram на iOS плохо показывает PDF во фрейме. Листание версий, «Скачать».
 * Ссылка выдаётся сервером по запросу (доступ и журнал — там) и ведёт прямо в хранилище.
 */
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import "./viewer.css";

export type FileLink = {
  url: string;
  content_type: string;
  file_name: string;
  fallback_url?: string;
};

export type ViewerItem = { key: string | number; label: string; load: () => Promise<FileLink> };

const PdfView = lazy(() => import("./PdfView"));

export function FileViewer({
  items,
  start = 0,
  pdf = "iframe",
  onClose,
  onError,
}: {
  items: ViewerItem[];
  start?: number;
  pdf?: "iframe" | "pdfjs";
  onClose: () => void;
  onError?: (text: string) => void;
}) {
  const [index, setIndex] = useState(Math.min(Math.max(start, 0), Math.max(items.length - 1, 0)));
  const [result, setResult] = useState<{ key: string | number; link?: FileLink; error?: string } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const item = items[index];
  const fresh = result && item && result.key === item.key ? result : null;
  const link = fresh?.link ?? null;
  const error = fresh?.error ?? "";

  useEffect(() => {
    if (!item) return;
    let alive = true;
    item
      .load()
      .then((l) => alive && setResult({ key: item.key, link: l }))
      .catch((e: unknown) => {
        if (!alive) return;
        const text = e instanceof Error && e.message ? e.message : "Не удалось открыть файл";
        setResult({ key: item.key, error: text });
        onError?.(text);
      });
    return () => {
      alive = false;
    };
  }, [item, onError]);

  const go = useCallback((step: number) => setIndex((i) => Math.min(Math.max(i + step, 0), items.length - 1)), [items.length]);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    box.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopImmediatePropagation(); // карточка под просмотром не закрывается
        onClose();
      } else if (e.key === "ArrowLeft") go(-1);
      else if (e.key === "ArrowRight") go(1);
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      previous?.focus?.();
    };
  }, [onClose, go]);

  const type = link?.content_type ?? "";
  return (
    <div className="fv-scrim" onClick={onClose}>
      <div
        ref={box}
        className="fv"
        role="dialog"
        aria-modal="true"
        aria-label={`Просмотр: ${item?.label ?? "файл"}`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="fv-head">
          <b className="fv-title">{item?.label}</b>
          {link && <span className="fv-name">{link.file_name}</span>}
          {items.length > 1 && (
            <span className="fv-nav">
              <button type="button" className="fv-btn" aria-label="Предыдущая версия" disabled={index === 0} onClick={() => go(-1)}>
                ‹
              </button>
              {index + 1} / {items.length}
              <button type="button" className="fv-btn" aria-label="Следующая версия" disabled={index === items.length - 1} onClick={() => go(1)}>
                ›
              </button>
            </span>
          )}
          {link && (
            <a className="fv-btn" href={link.url} download={link.file_name} target="_blank" rel="noopener noreferrer">
              Скачать
            </a>
          )}
          <button type="button" className="fv-btn" aria-label="Закрыть просмотр" onClick={onClose}>
            ✕
          </button>
        </div>
        <div className="fv-body">
          {error && (
            <div className="fv-msg" role="alert">
              {error}
            </div>
          )}
          {!link && !error && <div className="fv-msg">Загрузка…</div>}
          {link && type.startsWith("image/") && <img className="fv-img" src={link.url} alt={link.file_name} />}
          {link && type === "application/pdf" && pdf === "iframe" && (
            <iframe className="fv-frame" src={link.url} title={link.file_name} referrerPolicy="no-referrer" />
          )}
          {link && type === "application/pdf" && pdf === "pdfjs" && (
            <Suspense fallback={<div className="fv-msg">Загрузка просмотра…</div>}>
              <PdfView url={link.url} fallbackUrl={link.fallback_url} />
            </Suspense>
          )}
          {link && !type.startsWith("image/") && type !== "application/pdf" && (
            <div className="fv-msg">
              Этот файл браузер не показывает (например, HEIC с iPhone).
              <br />
              <a href={link.url} download={link.file_name} target="_blank" rel="noopener noreferrer">
                Скачать файл
              </a>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
