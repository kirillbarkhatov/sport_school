import { Navigate, Route, Routes } from "react-router";
import { LivePage } from "./pages/LivePage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { getStartParam } from "./telegram";

function Home() {
  // Mini App открывается по t.me/<бот>/<app>?startapp=<token>: сразу на трансляцию.
  const start = getStartParam();
  return start ? <Navigate to={`/${encodeURIComponent(start)}`} replace /> : <NotFoundPage />;
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/:token" element={<LivePage />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
