import { useParams } from "react-router";

// Заглушка экрана 6 «Live»: данные и вёрстка — в B5.
export function LivePage() {
  const { token } = useParams();
  return (
    <main className="page">
      <p className="eyebrow">LIVE</p>
      <h1 className="title">Онлайн-результаты</h1>
      <p className="muted">Трансляция загружается…</p>
      <p className="muted mono" data-testid="token">
        {token}
      </p>
    </main>
  );
}
