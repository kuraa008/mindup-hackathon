"""Загружает data/synthetic_math5.csv и data/goals.csv в Postgres (Neon).
Запуск: python load_to_neon.py"""
import os
from pathlib import Path
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()
url = os.environ["DATABASE_URL"]
data = Path(__file__).parent.parent / "data"
results = pd.read_csv(data / "synthetic_math5.csv", dtype={"goal_code": str})
goals = pd.read_csv(data / "goals.csv", dtype={"goal_code": str})
extra = data / "extra"   # 50 дополнительных тем (generate_extra_topics.py)
if (extra / "results_extra.csv").exists():
    results = pd.concat([results, pd.read_csv(extra / "results_extra.csv", dtype={"goal_code": str})], ignore_index=True)
    goals = pd.concat([goals, pd.read_csv(extra / "goals_extra.csv", dtype={"goal_code": str})], ignore_index=True)

with psycopg.connect(url) as conn, conn.cursor() as cur:
    cur.execute("DROP TABLE IF EXISTS results")
    cur.execute("DROP TABLE IF EXISTS goals")
    cur.execute("""CREATE TABLE results(
        student_id text, class text, language text, goal_code text,
        edition text, hours int, pre_score int, post_score int)""")
    cur.execute("CREATE TABLE goals(goal_code text, title text, review_hours_plan int)")
    with cur.copy("COPY results FROM STDIN") as cp:
        for r in results.itertuples(index=False):
            cp.write_row(tuple(r))
    with cur.copy("COPY goals FROM STDIN") as cp:
        for r in goals.itertuples(index=False):
            cp.write_row(tuple(r))
    conn.commit()
print(f"Загружено: results={len(results)}, goals={len(goals)}")
