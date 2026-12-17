"""Генератор синтетических данных для кейса 02 (Data-Driven Curriculum).
Запуск: python data/generate_data.py  ->  data/synthetic_math5.csv
Все данные вымышленные. Коды целей, кроме 5.1.2.16, условные.
"""
import csv, random
from pathlib import Path

random.seed(42)

GOALS = {  # код: (название, средний входной, прирост издание A, прирост издание B)
    "5.1.1.1": ("Натуральные числа", 62, 10, 10),
    "5.1.2.16": ("Сравнение обыкновенных дробей", 45, 20, 8),
    "5.1.2.20": ("Десятичные дроби", 50, 12, 11),
    "5.2.1.3": ("Простые уравнения", 55, 11, 12),
}
# класс: (язык, издание, число учеников, сдвиг входного балла)
CLASSES = {
    "5A": ("ru", "A", 24, 0),
    "5B": ("ru", "B", 23, 1),
    "5V": ("kz", "A", 22, -2),
    "5G": ("kz", "B", 8, -1),  # малая выборка
}
HOURS = {"A": {"5.1.1.1": 5, "5.1.2.16": 6, "5.1.2.20": 6, "5.2.1.3": 6},
         "B": {"5.1.1.1": 5, "5.1.2.16": 5, "5.1.2.20": 6, "5.2.1.3": 6}}

clip = lambda x: max(0, min(100, round(x)))
rows = []
for cls, (lang, ed, n, shift) in CLASSES.items():
    for i in range(1, n + 1):
        sid = f"{cls}-{i:02d}"
        ability = random.gauss(0, 7)
        for code, (_, pre0, gA, gB) in GOALS.items():
            pre = clip(pre0 + shift + ability + random.gauss(0, 5))
            gain = (gA if ed == "A" else gB) + random.gauss(0, 5)
            post = clip(pre + gain)
            rows.append([sid, cls, lang, code, ed, HOURS[ed][code], pre, post])

out = Path(__file__).with_name("synthetic_math5.csv")
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["student_id", "class", "language", "goal_code", "edition", "hours", "pre_score", "post_score"])
    w.writerows(rows)
print(f"{len(rows)} rows -> {out}")
