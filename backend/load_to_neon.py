"""Загружает data/synthetic_math5.csv в Postgres (Neon). Запуск: python load_to_neon.py"""
import os
from pathlib import Path
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()
url = os.environ["DATABASE_URL"]
df = pd.read_csv(Path(__file__).parent.parent / "data" / "synthetic_math5.csv")

with psycopg.connect(url) as conn, conn.cursor() as cur:
    cur.execute("DROP TABLE IF EXISTS results")
    cur.execute("""CREATE TABLE results(
        student_id text, class text, language text, goal_code text,
        edition text, hours int, pre_score int, post_score int)""")
    with cur.copy("COPY results FROM STDIN") as cp:
        for r in df.itertuples(index=False):
            cp.write_row(tuple(r))
    conn.commit()
print(f"Загружено строк: {len(df)}")
