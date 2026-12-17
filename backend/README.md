# Backend (FastAPI + Neon)

Эндпоинты: `/api/goals`, `/api/compare?goal=5.1.2.16`, `/api/plan` (см. [docs/api-contract.md](../docs/api-contract.md)). Документация: `/docs`.
Данные берутся из Neon (Postgres), если задан `DATABASE_URL`, иначе из `data/synthetic_math5.csv`.

## Запуск (PowerShell)
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env        # вставь DATABASE_URL из Neon
.\.venv\Scripts\python.exe load_to_neon.py   # один раз: загрузить CSV в Neon
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```
Открыть: http://127.0.0.1:8000/docs
