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

## ИИ-обоснование: `POST /api/explain`
Пересказывает решение о переносе часа понятным языком для методиста (3–5 предложений).
- Модель получает **только** готовые числа из `/api/plan` и `/api/compare` (см. `explain.py`), сама ничего не считает.
- После ответа сервер проверяет каждое число в тексте: если хоть одного нет во входных данных, отдаётся шаблонный текст `plan.reason`.
- Без ключа или при ошибке ИИ — тоже шаблон. Ответ: `{"text", "source": "ai" | "template", "model", "note"?}`.
- Ключ: переменная окружения `ANTHROPIC_API_KEY` (локально в `.env`, на Vercel — Settings → Environment Variables). **Не коммитить.**
- Модель: `ANTHROPIC_MODEL`, по умолчанию `claude-sonnet-5-5`; включён серверный запасной вариант на случай отказа модели (`fallbacks: "default"`).
