# Frontend — дашборд методиста

Одна страница `index.html` без сборки. Три раздела: трудные темы, сравнение изданий (по умолчанию 5.1.2.16), план часов до и после.

- Данные берутся с живого API `https://mindup-api.vercel.app` (`/api/goals`, `/api/compare?goal=…`, `/api/plan`).
- Если API не отвечает, страница берёт копии из `frontend/data/*.json` (это копии `data/output/*.json`) и пишет в шапке «API недоступен — локальная копия».
- Ключей и паролей нет.

## Как открыть локально
```bash
cd frontend
python -m http.server 8000
```
Затем открыть http://localhost:8000. Можно открыть `index.html` и двойным щелчком: с живым API всё работает, без интернета запасные копии не загрузятся.

## Выложить на Vercel
Новый проект Vercel из этого репозитория, Root Directory — `frontend`, Framework Preset — Other, без команды сборки.

## Обновить запасные копии
```bash
cp data/output/goals.json data/output/plan.json data/output/compare_5.1.2.16.json frontend/data/
```

## Один файл: `Dashboard.html`
В корне репозитория лежит `Dashboard.html` — тот же дашборд одним файлом. Копия данных на случай недоступного API зашита внутрь, поэтому его можно открыть двойным кликом или выложить куда угодно без папки `data/`. Данные он по-прежнему берёт с `https://mindup-api.vercel.app`.
