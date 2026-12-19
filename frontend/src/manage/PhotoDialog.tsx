/**
 * Фото спортсмена (BL-58, C3): выбрать снимок, подвинуть и приблизить в круглой рамке, отправить квадрат 800×800.
 * Обрезка — на клиенте (canvas); сервер перекодирует кадр и убирает EXIF и геометку.
 */
import { useEffect, useRef, useState } from "react";
import type { AthleteCard } from "./api";
import { useManage } from "./context";
import { errorText } from "./hooks";
import { Modal } from "./Modal";

const OUT = 800;
const VIEW = 280;

export function PhotoDialog({ card, onClose, onSaved }: { card: AthleteCard; onClose: () => void; onSaved: (card: AthleteCard) => void }) {
  const { api } = useManage();
  const [src, setSrc] = useState("");
  const [natural, setNatural] = useState({ w: 0, h: 0 });
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);

  useEffect(() => () => {
    if (src) URL.revokeObjectURL(src);
  }, [src]);

  // базовый масштаб — кадр целиком закрывает рамку
  const base = natural.w && natural.h ? VIEW / Math.min(natural.w, natural.h) : 1;
  const scale = base * zoom;

  const pick = (file: File | undefined) => {
    setError("");
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setError("Нужна фотография.");
      return;
    }
    setZoom(1);
    setOffset({ x: 0, y: 0 });
    setNatural({ w: 0, h: 0 });
    setSrc(URL.createObjectURL(file));
  };

  const save = async () => {
    const img = image.current;
    if (!img || !natural.w) return;
    setBusy(true);
    setError("");
    try {
      const canvas = document.createElement("canvas");
      canvas.width = OUT;
      canvas.height = OUT;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("canvas");
      const k = OUT / VIEW;
      const w = natural.w * scale * k;
      const h = natural.h * scale * k;
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, OUT, OUT);
      ctx.drawImage(img, OUT / 2 - w / 2 + offset.x * k, OUT / 2 - h / 2 + offset.y * k, w, h);
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
      if (!blob) throw new Error("blob");
      onSaved(await api.uploadPhoto(card.id, blob));
    } catch (err) {
      setError(err instanceof Error && (err.message === "canvas" || err.message === "blob") ? "Браузер не смог подготовить фото." : errorText(err));
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Фото спортсмена"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn pri" disabled={!natural.w || busy} onClick={save}>
            {busy ? "Сохраняем…" : "Сохранить"}
          </button>
        </>
      }
    >
      <label className="drop">
        <b>{src ? "Выбрать другое фото" : "Выберите фото"}</b>
        <span>JPG или PNG; лицо — в круге</span>
        <input
          type="file"
          accept="image/*"
          aria-label="Файл фото"
          style={{ position: "absolute", width: 1, height: 1, opacity: 0 }}
          onChange={(e) => pick(e.target.files?.[0])}
        />
      </label>
      {src && (
        <>
          <div
            className="crop"
            onPointerDown={(e) => {
              (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
              drag.current = { x: e.clientX, y: e.clientY, ox: offset.x, oy: offset.y };
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (d) setOffset({ x: d.ox + e.clientX - d.x, y: d.oy + e.clientY - d.y });
            }}
            onPointerUp={() => (drag.current = null)}
          >
            <img
              ref={image}
              src={src}
              alt="Предпросмотр"
              onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              onError={() => setError("Фото не открывается в браузере — попробуйте JPG.")}
              style={{
                width: natural.w * scale || undefined,
                transform: `translate(calc(-50% + ${offset.x}px), calc(-50% + ${offset.y}px))`,
              }}
            />
          </div>
          <label className="field">
            Масштаб
            <input type="range" min={1} max={3} step={0.05} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
          </label>
        </>
      )}
      {error && (
        <div className="err" role="alert">
          {error}
        </div>
      )}
    </Modal>
  );
}
