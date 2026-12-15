# Фронтенд трансляции (сайт и Telegram Mini App)

Решение и устройство — [ADR-0001](../docs/adr/0001-live-frontend-spa.md). Vite + React + TypeScript, Node 26 LTS.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173/static/live/ (API проксируется на Django :8000)
npm run lint
npm test
npm run build      # результат в dist/, раздаётся по /static/live/
```

Без локального Node: `docker run --rm -v "$PWD/frontend:/app" -w /app node:26 npm …`.

- Маршруты — внутри `/live/`: `/live/<public_token>` — трансляция. В Telegram Mini App токен приходит в
  `startapp` и приложение само переходит на трансляцию.
- Тема — токены концепта в `src/theme/tokens.css`. В Telegram — `colorScheme` и `themeParams` клиента,
  в браузере — `prefers-color-scheme`.
- Шрифты подключены пакетами `@fontsource` и собираются вместе с приложением, внешних запросов к шрифтам нет.
