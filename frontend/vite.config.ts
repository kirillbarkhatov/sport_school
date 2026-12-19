/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Файлы приложения раздаются статикой по /static/live/ (collectstatic), оболочку /live/… отдаёт Django.
// См. docs/adr/0001-live-frontend-spa.md.
export default defineConfig({
  base: "/static/live/",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "assets",
    // Три страницы: трансляция (index.html → /live/…), Кабинет (cabinet.html → /cabinet/…, BL-37),
    // кабинет менеджера (manage.html → /manage/…, BL-58)
    rollupOptions: {
      input: { live: "index.html", cabinet: "cabinet.html", manage: "manage.html" },
      // Воркер pdf.js (BL-63) приходит как .mjs; сервер статики может не знать этот тип — отдаём как .js
      output: {
        assetFileNames: (asset) =>
          (asset.names?.[0] ?? "").endsWith(".mjs") ? "assets/[name]-[hash].js" : "assets/[name]-[hash][extname]",
      },
    },
  },
  server: {
    // Локальная разработка: API Django на 8000.
    proxy: { "/api": "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
