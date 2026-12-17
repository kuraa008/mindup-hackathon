"""API кейса 02. Запуск: uvicorn main:app --reload
Расчёты — в analytics.py (Jan-ky, копия data/analytics.py). Здесь только данные и HTTP.
Данные: Postgres (Neon), если задан DATABASE_URL, иначе CSV из data/."""
import os
import time
import warnings
from pathlib import Path

import json

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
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
            "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan", "/api/analysis", "/api/recommend",
                          "POST /api/explain"]}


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


# ---------- ИИ-объяснение для методиста ----------
# Ключ берётся только из переменной окружения ANTHROPIC_API_KEY (в Vercel: Settings -> Environment Variables).
# В репозиторий и во фронтенд ключ не попадает. Без ключа эндпоинт отвечает 503, сайт показывает объяснение по правилам.
AI_MODEL = os.getenv("AI_MODEL", "claude-opus-5-5")
AI_SYSTEM = (
    "Ты помогаешь методисту школы разобрать результаты диагностики по математике 5 класса. "
    "Тебе дают JSON с данными из API. Пиши по-русски, простыми словами, для методиста, а не для ученика. "
    "Правила: 1) используй только числа из JSON, ничего не считай заново и не придумывай новых чисел, кодов целей и фактов; "
    "2) не утверждай, что учебник причина разницы: данные синтетические, это повод обсудить; "
    "3) если у группы small_sample=true, скажи, что вывод предварительный; "
    "4) темы из списка custom_topics без данных: только упомяни, что данных по ним нет; "
    "5) без markdown, без заголовков и звёздочек; 3–6 коротких абзацев, каждый с новой строки, всего до 170 слов; "
    "6) в конце один абзац «Совет:» с конкретным действием (куда добавить час повторения или что посмотреть в издании)."
)


class Pick(BaseModel):
    goal: str = Field(max_length=20)
    ed: str = Field(default="AB", pattern="^(A|B|AB)$")


class ExplainIn(BaseModel):
    mode: str = Field(default="compare", pattern="^(compare|schedule)$")
    picks: list[Pick] = Field(default_factory=list, max_length=40)
    custom_topics: list[str] = Field(default_factory=list, max_length=20)
    schedule: dict | None = None


def _facts(body: ExplainIn) -> dict:
    df, g = load_data()
    goals = {x["goal_code"]: x for x in analytics.goal_mastery(df, g)}
    codes = list(dict.fromkeys(p.goal for p in body.picks if p.goal in goals))
    topics = []
    for code in codes:
        x = goals[code]
        c = analytics.compare_editions(df, code)
        topics.append({
            "goal_code": code, "title": x["title"], "n": x["n"], "mastery_share": x["mastery_share"],
            "mean_gain": x["mean_gain"], "is_hardest": x["is_hardest"], "small_sample": x["small_sample"],
            "editions_selected": sorted({p.ed for p in body.picks if p.goal == code}),
            "compare_summary": c.get("summary"), "compare_conclusion": c.get("conclusion"),
            "pairs": [{"language": p["language"], "small_sample": p["small_sample"],
                       "gain_diff_B_minus_A": p["gain_diff_B_minus_A"], "note": p["note"]} for p in c.get("pairs", [])],
        })
    facts = {"mastery_threshold": analytics.MASTERY_THRESHOLD, "topics": topics,
             "hours_recommendation": recommend.recommendation(df, g),
             "custom_topics": [t[:80] for t in body.custom_topics]}
    if body.mode == "schedule" and body.schedule:
        facts["schedule_by_methodist"] = json.loads(json.dumps(body.schedule, ensure_ascii=False)[:4000])
    return facts


@app.post("/api/explain")
def explain(body: ExplainIn):
    """Короткое объяснение выбранного сравнения или графика повторения. Модель видит только данные API."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "ИИ не настроен: нет ANTHROPIC_API_KEY на сервере")
    if not body.picks and not body.custom_topics:
        raise HTTPException(400, "Не выбрано ни одной темы")
    import anthropic  # импорт здесь, чтобы остальные эндпоинты работали и без пакета

    facts = _facts(body)
    task = ("Объясни методисту, что видно в выбранных темах и изданиях учебника, и дай совет."
            if body.mode == "compare" else
            "Методист собрал график повторения (schedule_by_methodist). Объясни, почему такое распределение часов "
            "разумно или что стоит поправить, опираясь на долю освоивших по темам.")
    client = anthropic.Anthropic(timeout=45.0, max_retries=1)
    try:
        r = client.beta.messages.create(
            model=AI_MODEL,
            max_tokens=3000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=AI_SYSTEM,
            messages=[{"role": "user", "content": task + "\n\nДанные (JSON):\n" + json.dumps(facts, ensure_ascii=False)}],
        )
    except anthropic.APIError as e:
        raise HTTPException(502, f"ИИ недоступен: {type(e).__name__}")
    if r.stop_reason == "refusal":
        raise HTTPException(502, "ИИ отказался отвечать")
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    if not text:
        raise HTTPException(502, "ИИ вернул пустой ответ")
    return {"text": text, "model": r.model, "source": "ai"}
