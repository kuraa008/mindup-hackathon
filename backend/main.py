"""API кейса 02. Запуск: uvicorn main:app --reload
Расчёты — в analytics.py (Jan-ky, копия data/analytics.py). Здесь только данные и HTTP.
Данные: Postgres (Neon), если задан DATABASE_URL, иначе CSV из data/."""
import os
import time
import warnings
from pathlib import Path
from typing import Optional

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import analytics
import recommend
import schedule

warnings.filterwarnings("ignore", message="pandas only supports SQLAlchemy")
load_dotenv()
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_SECONDS = 60
_cache = {"t": 0.0, "df": None, "goals": None}

app = FastAPI(title="Data-Driven Curriculum")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def load_data():
    """Возвращает (df, goals) с колонками gain и mastered, как в analytics.load()."""
    if time.time() - _cache["t"] < CACHE_SECONDS and _cache["df"] is not None:
        return _cache["df"], _cache["goals"]
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg
        with psycopg.connect(url) as conn:
            df = pd.read_sql("SELECT * FROM results", conn)
            goals = pd.read_sql("SELECT * FROM goals", conn)
        df["gain"] = df["post_score"] - df["pre_score"]
        df["mastered"] = df["post_score"] >= analytics.MASTERY_THRESHOLD
    else:
        df, goals = analytics.load(DATA_DIR)
        extra = DATA_DIR / "extra"   # 50 дополнительных тем (generate_extra_topics.py)
        if (extra / "results_extra.csv").exists():
            ex = pd.read_csv(extra / "results_extra.csv", dtype={"goal_code": str})
            ex["gain"] = ex["post_score"] - ex["pre_score"]
            ex["mastered"] = ex["post_score"] >= analytics.MASTERY_THRESHOLD
            df = pd.concat([df, ex], ignore_index=True)
            goals = pd.concat([goals, pd.read_csv(extra / "goals_extra.csv", dtype={"goal_code": str})], ignore_index=True)
    _cache.update(t=time.time(), df=df, goals=goals)
    return df, goals


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs",
            "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan", "/api/analysis", "/api/recommend",
                          "/api/teachers", "/api/schedule", "/api/schedule/history", "POST /api/schedule/apply",
                          "POST /api/schedule/reset", "/api/schedule/export.xlsx"]}


@app.get("/api/goals")
def goals():
    df, g = load_data()
    return analytics.goal_mastery(df, g)


@app.get("/api/compare")
def compare(goal: str = analytics.FOCUS_GOAL):
    df, _ = load_data()
    res = analytics.compare_editions(df, goal)
    if res.get("error"):
        raise HTTPException(404, res["error"])
    return res


def _only_review(plan: dict) -> dict:
    """План часов показываем только по темам, у которых есть часы повторения (до или после переноса):
    50 дополнительных тем участвуют в анализе, но часов повторения у них нет."""
    keep = {c for c in plan["before"] if plan["before"][c] or plan["after"][c]}
    plan = {**plan, "before": {c: v for c, v in plan["before"].items() if c in keep},
            "after": {c: v for c, v in plan["after"].items() if c in keep}}
    if "rows" in plan:
        plan["rows"] = [r for r in plan["rows"] if r["goal_code"] in keep]
    return plan


@app.get("/api/compare_all")
def compare_all():
    """Сравнение изданий сразу по всем темам одним запросом: {код цели: ответ /api/compare}."""
    df, g = load_data()
    by_goal = dict(tuple(df.groupby("goal_code")))
    return {code: analytics.compare_editions(by_goal[code], code) for code in g["goal_code"] if code in by_goal}


@app.get("/api/plan")
def plan():
    df, g = load_data()
    return _only_review(analytics.hours_plan(df, g))


@app.get("/api/analysis")
def analysis():
    """Три анализа (темы, издания, тема x издание) и рекомендация часов."""
    df, g = load_data()
    res = recommend.analysis(df, g)
    res["recommendation"] = _only_review(res["recommendation"])
    return res


@app.get("/api/recommend")
def recommend_hours():
    df, g = load_data()
    return _only_review(recommend.recommendation(df, g))


# ---------------------------------------------------------------- календарь учителей
class Transfer(BaseModel):
    """Пустые from_goal/to_goal/hours = взять текущую рекомендацию /api/recommend."""
    from_goal: Optional[str] = None
    to_goal: Optional[str] = None
    hours: Optional[int] = None
    teacher_id: Optional[int] = None   # None = все учителя
    reason: Optional[str] = None


def _with_db(fn):
    try:
        with schedule.connect() as conn:
            schedule.ensure(conn)
            return fn(conn)
    except schedule.ScheduleError as e:
        raise HTTPException(400, str(e))


@app.get("/api/teachers")
def teachers_list():
    return _with_db(schedule.teachers)


@app.get("/api/schedule")
def schedule_get(teacher_id: Optional[int] = None):
    return _with_db(lambda c: schedule.get_schedule(c, teacher_id))


@app.get("/api/schedule/history")
def schedule_history(teacher_id: Optional[int] = None):
    return _with_db(lambda c: schedule.history(c, teacher_id))


@app.post("/api/schedule/apply")
def schedule_apply(body: Transfer):
    """Автоматически меняет календарь: у одной темы убирает часы повторения, другой добавляет."""
    if not (body.from_goal and body.to_goal and body.hours):
        df, g = load_data()
        rec = recommend.recommendation(df, g)
        if not rec.get("hours"):
            return {"ok": False, "message": "Перенос не нужен: рекомендация 0 ч", "results": []}
        body.from_goal, body.to_goal, body.hours = rec["from"], rec["to"], rec["hours"]
        body.reason = body.reason or rec.get("reason", "Рекомендация системы")
    results = _with_db(lambda c: schedule.apply_transfer(c, body.from_goal, body.to_goal, body.hours,
                                                         body.teacher_id, body.reason or ""))
    applied = sum(r["applied"] for r in results)
    return {"ok": applied > 0, "applied_hours": applied, "from_goal": body.from_goal, "to_goal": body.to_goal,
            "message": "Успешно добавлено в график" if applied else "График не изменён", "results": results}


class PlanBody(BaseModel):
    hours: dict[str, int]              # {код цели: часов повторения} — план из блока «Куда сколько часов»
    teacher_id: Optional[int] = None   # None = все учителя
    reason: Optional[str] = None


@app.post("/api/schedule/set")
def schedule_set(body: PlanBody):
    """Приводит календарь к плану часов, который методист выставил сам в разделе «Анализ»."""
    results = _with_db(lambda c: schedule.set_plan(c, body.hours, body.teacher_id,
                                                   body.reason or "План часов из раздела «Анализ»"))
    applied = sum(r["applied"] for r in results)
    errs = [r["error"] for r in results if r["error"]]
    return {"ok": applied > 0, "applied": applied, "errors": errs,
            "message": "Успешно добавлено в график" if applied else "График уже совпадает с этим планом", "results": results}


@app.post("/api/schedule/reset")
def schedule_reset():
    """Возвращает календарь к базовому плану (для повторного показа демо)."""
    def run(c):
        schedule.seed(c)
        return {"ok": True, "message": "График возвращён к базовому плану"}
    return _with_db(run)


@app.get("/api/schedule/export.xlsx")
def schedule_export(teacher_id: Optional[int] = None):
    data = _with_db(lambda c: schedule.build_xlsx(c, teacher_id))
    name = f"grafik_{'uchitel_' + str(teacher_id) if teacher_id else 'vse'}_fevral_2027.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
