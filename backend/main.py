"""API кейса 02. Запуск: uvicorn main:app --reload
Расчёты — в analytics.py (Jan-ky, копия data/analytics.py). Здесь только данные и HTTP.
Данные: Postgres (Neon), если задан DATABASE_URL, иначе CSV из data/."""
import os
import time
import warnings
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import analytics
import recommend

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
    _cache.update(t=time.time(), df=df, goals=goals)
    return df, goals


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs",
            "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan", "/api/analysis", "/api/recommend"]}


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


@app.get("/api/plan")
def plan():
    df, g = load_data()
    return analytics.hours_plan(df, g)


@app.get("/api/analysis")
def analysis():
    """Три анализа (темы, издания, тема x издание) и рекомендация часов."""
    df, g = load_data()
    return recommend.analysis(df, g)


@app.get("/api/recommend")
def recommend_hours():
    df, g = load_data()
    return recommend.recommendation(df, g)
