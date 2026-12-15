import { Navigate, Route, Routes } from "react-router";
import { EventLayout } from "./live/EventLayout";
import { LivePage } from "./pages/LivePage";
import { FinalPage } from "./pages/FinalPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PastPage } from "./pages/PastPage";
import { SchedulePage } from "./pages/SchedulePage";
import { SearchPage } from "./pages/SearchPage";
import { StartPage } from "./pages/StartPage";
import { TablePage } from "./pages/TablePage";
import { getStartParam } from "./telegram";

function Home() {
  // Mini App открывается по t.me/<бот>/<app>?startapp=<token>: сразу на трансляцию.
  const start = getStartParam();
  return start ? <Navigate to={`/${encodeURIComponent(start)}`} replace /> : <SchedulePage />;
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/past" element={<PastPage />} />
      <Route path="/search" element={<SearchPage />} />
      <Route path="/:token" element={<EventLayout />}>
        <Route index element={<LivePage />} />
        <Route path="table/:groupId" element={<TablePage />} />
        <Route path="start/:groupId" element={<StartPage />} />
        <Route path="final" element={<FinalPage />} />
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
