/** PDF через pdf.js (BL-63) — отдельный чанк, грузится только при открытии PDF. Страницы — canvas по ширине окна. */
import { useEffect, useRef, useState } from "react";
import { getDocument, GlobalWorkerOptions } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

GlobalWorkerOptions.workerSrc = workerUrl;

export default function PdfView({ url, fallbackUrl }: { url: string; fallbackUrl?: string }) {
  const holder = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const el = holder.current;
    if (!el) return;
    el.replaceChildren();
    setError("");
    const open = async (src: string) => getDocument({ url: src, withCredentials: false }).promise;
    (async () => {
      let pdf;
      try {
        pdf = await open(url);
      } catch {
        // хранилище без CORS-заголовков: та же ссылка через сервер
        if (!fallbackUrl || fallbackUrl === url) throw new Error("pdf");
        pdf = await open(fallbackUrl);
      }
      const width = Math.max(el.clientWidth - 16, 280);
      const ratio = window.devicePixelRatio || 1;
      for (let n = 1; n <= pdf.numPages && !cancelled; n++) {
        const page = await pdf.getPage(n);
        const base = page.getViewport({ scale: 1 });
        const viewport = page.getViewport({ scale: (width / base.width) * ratio });
        const canvas = document.createElement("canvas");
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        canvas.style.width = `${viewport.width / ratio}px`;
        canvas.className = "fv-page";
        canvas.setAttribute("aria-label", `Страница ${n}`);
        el.appendChild(canvas);
        await page.render({ canvas, viewport }).promise;
      }
    })().catch(() => !cancelled && setError("PDF не открылся — нажмите «Скачать»."));
    return () => {
      cancelled = true;
    };
  }, [url, fallbackUrl]);

  return (
    <>
      {error && (
        <div className="fv-msg" role="alert">
          {error}
        </div>
      )}
      <div ref={holder} className="fv-pages" />
    </>
  );
}
