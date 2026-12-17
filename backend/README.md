# Backend (FastAPI + Neon)

Расчёты делает `analytics.py` (автор Jan-ky). Здесь лежит его **точная копия** из `data/analytics.py`, потому что Vercel собирает только папку `backend`. Обновить копию: `python sync_analytics.py`. Сам `data/analytics.py` не редактируем.

Эндпоинты: `/api/goals`, `/api/compare?goal=5.1.2.16`, `/api/plan` (см. [docs/api-contract.md](../docs/api-contract.md)). Документация: `/docs`.
Данные берутся из Neon (Postgres), если задан `DATABASE_URL`, иначе из `data/synthetic_math5.csv`.

## Запуск (PowerShell)
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env        # вставь DATABASE_URL из Neon
.\.venv\Scripts\python.exe load_to_neon.py   # загрузить results и goals из data/ в Neon (повторить, если данные изменились)
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```
Открыть: http://127.0.0.1:8000/docs

## Обоснование: `GET /api/explain`
Текст для методиста, почему переносим час, собранный **по правилам** из готовых чисел `/api/plan` и `/api/compare` (`explain.py`, без нейросети и без ключей).
Ответ: `{"text": "...", "points": ["предложение", ...], "source": "rules"}`. В тексте: что переносим, почему эти темы, какое издание лучше по трудной теме, предупреждение о малой выборке, ожидаемый эффект и пометка о синтетических данных.
