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
