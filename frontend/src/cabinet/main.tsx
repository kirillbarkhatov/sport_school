import "@fontsource/manrope/400.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "@fontsource/unbounded/700.css";
import "../theme/tokens.css";
import "../app.css";
import "./cabinet.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { getTelegram } from "../telegram";
import { applyTheme } from "../theme/theme";
import { CabinetApp } from "./App";

applyTheme();
const tg = getTelegram();
tg?.ready();
tg?.expand();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter basename="/cabinet">
      <CabinetApp />
    </BrowserRouter>
  </StrictMode>,
);
