/** Окно поверх страницы (BL-58): заголовок, тело, кнопки; Esc и клик по фону закрывают, фокус — в окно. */
import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "../shared/icons";

export function Modal({
  title,
  onClose,
  children,
  footer,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const first = box.current?.querySelector<HTMLElement>("input, button:not(.ib), textarea, [tabindex]");
    first?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      previous?.focus?.();
    };
  }, [onClose]);
  return (
    <div className="modal-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title} ref={box}>
        <div className="mh">
          <h2 style={{ margin: 0, fontSize: 18, flex: 1 }}>{title}</h2>
          <button type="button" className="ib" aria-label="Закрыть окно" onClick={onClose}>
            <Icon name="x" />
          </button>
        </div>
        <div className="mb">{children}</div>
        {footer && <div className="mf">{footer}</div>}
      </div>
    </div>
  );
}

/** Поле даты: пустая строка → null для API. */
export function DateField({
  label,
  value,
  onChange,
  hint,
}: {
  label: string;
  value: string | null | undefined;
  onChange: (value: string | null) => void;
  hint?: string;
}) {
  return (
    <label className="field">
      {label}
      <input className="inp" type="date" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} />
      {hint && <small>{hint}</small>}
    </label>
  );
}
