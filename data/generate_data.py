"""
Генератор синтетических данных для кейса 02 «Data-Driven Curriculum».

Математика, 5 класс: 4 класса, 2 издания учебника, 4 цели обучения.
Одна строка = один ученик × одна цель. Все данные вымышленные.
Коды целей, кроме 5.1.2.16, условные.

Запуск:  python data/generate_data.py
Результат: data/synthetic_math5.csv и data/goals.csv

Данные собраны так, чтобы читалась история защиты:
  * цель 5.1.2.16 (сравнение обыкновенных дробей) — самая трудная;
  * на дробях издание B даёт заметно больший прирост, чем издание A,
    в сопоставимых классах (тот же язык, близкие входные баллы);
  * класс 5G маленький (12 учеников) — малая выборка, её надо помечать;
  * цель 5.1.1.1 (натуральные числа) — самая лёгкая, с неё можно снять час повторения.
"""

from pathlib import Path

import numpy as np
import pandas as pd

SEED = 2072
HERE = Path(__file__).resolve().parent

# --- Справочник целей -------------------------------------------------------
# review_hours_plan — часы повторения в плане «до» (всего 6 часов на 4 цели).
GOALS = [
    {"goal_code": "5.1.1.1",  "title": "Натуральные числа",             "review_hours_plan": 2},
    {"goal_code": "5.1.2.16", "title": "Сравнение обыкновенных дробей", "review_hours_plan": 1},
    {"goal_code": "5.1.2.20", "title": "Десятичные дроби",              "review_hours_plan": 2},
    {"goal_code": "5.2.1.3",  "title": "Простые уравнения",             "review_hours_plan": 1},
]

# --- Классы -----------------------------------------------------------------
# Пары для сравнения: 5A–5B (ru), 5V–5G (kz). В каждой паре разные издания.
CLASSES = [
    {"class": "5A", "language": "ru", "edition": "A", "n": 24, "lang_shift": 0.0},
    {"class": "5B", "language": "ru", "edition": "B", "n": 22, "lang_shift": 0.0},
    {"class": "5V", "language": "kz", "edition": "A", "n": 20, "lang_shift": -3.0},
    {"class": "5G", "language": "kz", "edition": "B", "n": 12, "lang_shift": -3.0},  # малая выборка
]

# --- Параметры по целям -----------------------------------------------------
# pre — средний входной балл (0–100), gain — средний прирост по изданию,
# hours — фактические часы изучения темы по изданию.
GOAL_PARAMS = {
    "5.1.1.1":  {"pre": 66, "gain": {"A": 13, "B": 12}, "hours": {"A": 5, "B": 5}},
    "5.1.2.16": {"pre": 34, "gain": {"A": 9,  "B": 19}, "hours": {"A": 4, "B": 4}},
    "5.1.2.20": {"pre": 52, "gain": {"A": 13, "B": 15}, "hours": {"A": 4, "B": 4}},
    "5.2.1.3":  {"pre": 50, "gain": {"A": 14, "B": 13}, "hours": {"A": 4, "B": 4}},
}
# Исключение по фактическим часам: в 5G на дроби ушло 3 часа (класс потерял урок).
HOURS_OVERRIDE = {("5G", "5.1.2.16"): 3}


def generate() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    rows = []
    for cl in CLASSES:
        for i in range(1, cl["n"] + 1):
            ability = rng.normal(0, 1)  # общий уровень ученика, связывает его баллы по разным целям
            for g in GOALS:
                code = g["goal_code"]
                p = GOAL_PARAMS[code]
                pre = p["pre"] + cl["lang_shift"] + 9 * ability + rng.normal(0, 6)
                post = pre + p["gain"][cl["edition"]] + 2 * ability + rng.normal(0, 6)
                rows.append({
                    "student_id": f"{cl['class']}-{i:02d}",
                    "class": cl["class"],
                    "language": cl["language"],
                    "goal_code": code,
                    "edition": cl["edition"],
                    "hours": HOURS_OVERRIDE.get((cl["class"], code), p["hours"][cl["edition"]]),
                    "pre_score": int(np.clip(round(pre), 0, 100)),
                    "post_score": int(np.clip(round(post), 0, 100)),
                })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    df = generate()
    df.to_csv(HERE / "synthetic_math5.csv", index=False, encoding="utf-8")
    pd.DataFrame(GOALS).to_csv(HERE / "goals.csv", index=False, encoding="utf-8")
    print(f"synthetic_math5.csv: {len(df)} строк, {df.student_id.nunique()} учеников")
    print(f"goals.csv: {len(GOALS)} целей")
