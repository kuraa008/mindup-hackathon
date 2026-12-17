"""API кейса 02. Запуск: uvicorn main:app --reload
Данные: Postgres (Neon), если задан DATABASE_URL, иначе CSV из data/."""
import os
from pathlib import Path
import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()
CSV = Path(__file__).parent.parent / "data" / "synthetic_math5.csv"
THRESHOLD = 60      # порог освоения (итоговый балл)
SMALL_N = 15        # малая выборка
MAX_PRE_DIFF = 5    # классы сопоставимы, если входные баллы различаются не больше
TITLES = {
    "5.1.1.1": "Натуральные числа",
    "5.1.2.16": "Сравнение обыкновенных дробей",
    "5.1.2.20": "Десятичные дроби",
    "5.2.1.3": "Простые уравнения",
}
PLAN_BEFORE = {"5.1.1.1": 5, "5.1.2.16": 4, "5.1.2.20": 5, "5.2.1.3": 5}  # часы повторения

app = FastAPI(title="Data-Driven Curriculum")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def load_df() -> pd.DataFrame:
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg
        with psycopg.connect(url) as conn:
            return pd.read_sql("SELECT * FROM results", conn)
    return pd.read_csv(CSV)


def goal_stats() -> pd.DataFrame:
    df = load_df()
    g = df.groupby("goal_code")
    out = pd.DataFrame({
        "n": g["student_id"].nunique(),
        "mastery_share": g["post_score"].apply(lambda s: (s >= THRESHOLD).mean()),
    })
    out["title"] = [TITLES.get(c, c) for c in out.index]
    return out


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs", "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan"]}


@app.get("/api/goals")
def goals():
    s = goal_stats()
    return [{"goal_code": c, "title": r.title, "n": int(r.n),
             "mastery_share": round(float(r.mastery_share), 3), "small_sample": bool(r.n < SMALL_N)}
            for c, r in s.iterrows()]


@app.get("/api/compare")
def compare(goal: str = "5.1.2.16"):
    df = load_df()
    df = df[df.goal_code == goal]
    if df.empty:
        raise HTTPException(404, "Неизвестная цель")
    df = df.assign(gain=df.post_score - df.pre_score)
    pairs = []
    for lang, d in df.groupby("language"):
        item = {"language": lang}
        for ed in ("A", "B"):
            e = d[d.edition == ed]
            item[ed] = {"classes": sorted(e["class"].unique().tolist()), "n": int(len(e)),
                        "hours": int(e.hours.iloc[0]) if len(e) else None,
                        "mean_pre": round(float(e.pre_score.mean()), 1),
                        "mean_gain": round(float(e.gain.mean()), 1),
                        "small_sample": bool(len(e) < SMALL_N)}
        item["comparable"] = abs(item["A"]["mean_pre"] - item["B"]["mean_pre"]) <= MAX_PRE_DIFF
        pairs.append(item)
    return {"goal_code": goal, "title": TITLES.get(goal, goal), "pairs": pairs}


@app.get("/api/plan")
def plan():
    s = goal_stats().sort_values("mastery_share")
    hardest, easiest = s.index[0], s.index[-1]
    after = dict(PLAN_BEFORE)
    after[easiest] -= 1
    after[hardest] += 1
    c = compare(hardest)
    ok = [p for p in c["pairs"] if p["comparable"] and not p["A"]["small_sample"] and not p["B"]["small_sample"]]
    best = max(ok, key=lambda p: p["A"]["mean_gain"] - p["B"]["mean_gain"])
    reason = (f"Цель {hardest} («{TITLES[hardest]}») — самая трудная: порог освоили "
              f"{s.loc[hardest, 'mastery_share']:.0%} учеников. Цель {easiest} («{TITLES[easiest]}») освоена на "
              f"{s.loc[easiest, 'mastery_share']:.0%}, поэтому один час повторения переносим с неё. "
              f"Прирост по {hardest} зависит от издания: {best['A']['mean_gain']} балла (A) против "
              f"{best['B']['mean_gain']} (B) в сопоставимых классах ({best['language']}).")
    return {"before": PLAN_BEFORE, "after": after,
            "moved": {"from": easiest, "to": hardest, "hours": 1}, "reason": reason}
