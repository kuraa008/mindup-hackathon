# Backend (FastAPI + Neon)

Расчёты делает `analytics.py` (автор Jan-ky). Здесь лежит его **точная копия** из `data/analytics.py`, потому что Vercel собирает только папку `backend`. Обновить копию: `python sync_analytics.py`. Сам `data/analytics.py` не редактируем.

Эндпоинты: `/api/goals`, `/api/compare?goal=5.1.2.16`, `/api/plan`, `/api/analysis`, `/api/recommend`, `/api/year/teachers`, `/api/year/schedule?teacher_id=1`, `POST /api/explain` (см. [docs/api-contract.md](../docs/api-contract.md)).

`/api/year/*` — годовой график учителей для раздела «График» (`yearplan.py`, без базы данных). После изменения `yearplan.py` обновите локальные копии `frontend/data/year_*.json` (запасной вариант для `Dashboard.html`).

`POST /api/explain` — объяснение ИИ. Нужна переменная окружения `ANTHROPIC_API_KEY` (локально в `.env`, на Vercel — Settings → Environment Variables). Без ключа отвечает 503, а дашборд показывает объяснение по правилам. Документация: `/docs`.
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
