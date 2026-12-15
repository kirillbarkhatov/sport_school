/** Место с цветом медали для 1–3. */
export function Place({ value }: { value: number | null | undefined }) {
  const medal = value === 1 ? "gold" : value === 2 ? "silver" : value === 3 ? "bronze" : "";
  return <span className={`place mono ${medal}`}>{value ?? ""}</span>;
}

/** Изменение места после 2-го заезда: «▲2» (поднялся), «▼1». */
export function PlaceChange({ value, inverse = false }: { value: number | null | undefined; inverse?: boolean }) {
  if (!value) return null;
  const up = value > 0;
  return (
    <span
      className={`delta ${up ? "delta-up" : "delta-down"}${inverse ? " delta-inv" : ""}`}
      title={up ? `поднялся на ${value}` : `опустился на ${-value}`}
    >
      {up ? "▲" : "▼"}
      {Math.abs(value)}
    </span>
  );
}
