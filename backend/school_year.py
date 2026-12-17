"""База для раздела «Графики учителей»: учителя математики, их классы и годовой график уроков.

Таблицы в Neon (отдельно от месячного календаря teachers/lessons/schedule_changes, его не трогаем):
  school_classes(name, grade, language, edition)                    — 28 классов: 5A…11G
  school_teachers(id, name, language)                               — 15 учителей математики (имена условные)
  teacher_classes(teacher_id, class_name, weekly_hours, slot)       — кто какой класс ведёт, часов в неделю, номер урока
  year_lessons(id, teacher_id, class_name, lesson_date, slot,
               goal_code, kind, month)                              — каждый урок учебного года 2026/2027

Правила (допущения команды, данные синтетические):
- Классы как в данных: A — рус./издание A, B — рус./издание B, V — каз./издание A, G — каз./издание B.
- Казахские классы (V, G) ведут учителя с казахским языком обучения, русские (A, B) — с русским.
- 5–6 классы: 5 уроков математики в неделю, 7–11: 4 урока (пн–чт).
- Темы класса = 20 тем его параллели из таблицы goals, по порядку кодов. Последние 2 недели года — повторение.
- Учебный год 01.09.2026–25.05.2027, будни без каникул и праздников (даты примерные).
- У каждого класса учителя свой номер урока, поэтому уроки учителя не пересекаются.
- Учителя 1–4 — те же, что в месячном календаре (классы 5A, 5B, 5V, 5G).
Запуск: python school_year.py  (пересоздаёт только эти 4 таблицы)
"""
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

YEAR_START, YEAR_END = date(2026, 9, 1), date(2027, 5, 25)
SCHOOL_YEAR = "2026/2027"
REVIEW_WEEKS = 2

# каникулы и праздники (примерно, по типовому календарю РК)
HOLIDAYS = [
    (date(2026, 10, 26), date(2026, 11, 1)),    # осенние каникулы
    (date(2026, 12, 16), date(2026, 12, 16)),   # День Независимости
    (date(2026, 12, 29), date(2027, 1, 7)),     # зимние каникулы
    (date(2027, 3, 8), date(2027, 3, 8)),       # 8 Марта
    (date(2027, 3, 18), date(2027, 3, 29)),     # весенние каникулы и Наурыз
    (date(2027, 5, 1), date(2027, 5, 1)), (date(2027, 5, 7), date(2027, 5, 7)), (date(2027, 5, 9), date(2027, 5, 10)),
]

LETTERS = {"A": ("ru", "A"), "B": ("ru", "B"), "V": ("kz", "A"), "G": ("kz", "B")}

# id, имя (условное), язык, классы
TEACHERS = [
    (1, "Айгерим Сериккызы", "ru", ["5A", "7A", "9A"]),
    (2, "Данияр Касымов", "ru", ["5B", "8B", "11B"]),
    (3, "Мадина Тулегенова", "kz", ["5V", "6V", "10V"]),
    (4, "Ерлан Абдрахманов", "kz", ["5G", "7G", "11G"]),
    (5, "Ольга Петренко", "ru", ["6A", "8A"]),
    (6, "Асхат Нурланов", "ru", ["6B", "9B"]),
    (7, "Гульнара Жумабекова", "kz", ["6G", "8G"]),
    (8, "Тимур Ахметов", "ru", ["7B", "10B"]),
    (9, "Сауле Бекова", "kz", ["7V", "9V"]),
    (10, "Нурлан Сагындыков", "kz", ["8V", "11V"]),
    (11, "Елена Ким", "ru", ["10A", "11A"]),
    (12, "Бауыржан Омаров", "kz", ["9G"]),
    (13, "Жанар Исмаилова", "kz", ["10G"]),
    (14, "Ирина Соколова", "ru", []),           # методическая работа, классов в этом году нет
    (15, "Арман Жаксылыков", "ru", []),         # резерв (замены)
]

DDL = [
    "DROP TABLE IF EXISTS year_lessons", "DROP TABLE IF EXISTS teacher_classes",
    "DROP TABLE IF EXISTS school_teachers", "DROP TABLE IF EXISTS school_classes",
    "CREATE TABLE school_classes(name text PRIMARY KEY, grade int, language text, edition text)",
    "CREATE TABLE school_teachers(id int PRIMARY KEY, name text, language text)",
    """CREATE TABLE teacher_classes(teacher_id int REFERENCES school_teachers(id), class_name text REFERENCES school_classes(name),
        weekly_hours int, slot int, PRIMARY KEY(teacher_id, class_name))""",
    """CREATE TABLE year_lessons(id serial PRIMARY KEY, teacher_id int REFERENCES school_teachers(id),
        class_name text REFERENCES school_classes(name), lesson_date date, slot int, goal_code text, kind text, month text,
        UNIQUE(teacher_id, lesson_date, slot))""",
    "CREATE INDEX year_lessons_teacher ON year_lessons(teacher_id, lesson_date)",
]


def school_days():
    d = YEAR_START
    while d <= YEAR_END:
        if d.weekday() < 5 and not any(a <= d <= b for a, b in HOLIDAYS):
            yield d
        d += timedelta(days=1)


def build(goal_codes_by_grade):
    """Возвращает (classes, assignments, lessons) — всё, что ляжет в таблицы."""
    classes = [(f"{g}{l}", g, *LETTERS[l]) for g in range(5, 12) for l in "ABVG"]
    owner = {}
    for tid, _n, lang, cls in TEACHERS:
        for c in cls:
            assert c not in owner, c
            assert LETTERS[c[-1]][0] == lang, (c, lang)
            owner[c] = tid
    assert set(owner) == {c[0] for c in classes}, "каждый класс должен вести ровно один учитель"
    days = list(school_days())
    review_from = days[-1] - timedelta(weeks=REVIEW_WEEKS)
    assignments, lessons = [], []
    for tid, _n, _lang, cls in TEACHERS:
        for k, c in enumerate(cls):
            grade = int(c[:-1])
            weekly = 5 if grade <= 6 else 4
            slot = k + 2                     # 2-й, 3-й, 4-й урок: у классов одного учителя разные номера
            assignments.append((tid, c, weekly, slot))
            my_days = [d for d in days if d.weekday() < weekly]
            study = [d for d in my_days if d < review_from]
            topics = goal_codes_by_grade[grade]
            for i, d in enumerate(study):      # темы по порядку, примерно поровну уроков на тему
                lessons.append((tid, c, d, slot, topics[i * len(topics) // len(study)], "study", d.strftime("%Y-%m")))
            for i, d in enumerate([d for d in my_days if d >= review_from]):
                lessons.append((tid, c, d, slot, topics[i % len(topics)], "review", d.strftime("%Y-%m")))
    return classes, assignments, lessons


def main():
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        codes = [r[0] for r in cur.execute("SELECT goal_code FROM goals")]
        # порядок изучения: 5 класс — по кодам; 6–11 — как в списке тем (generate_extra_topics.py)
        listed = list(pd.read_csv(Path(__file__).resolve().parent.parent / "data" / "extra" / "goals_extra.csv",
                                  dtype={"goal_code": str})["goal_code"])
        order = {c: i for i, c in enumerate(listed)}
        by_grade = {}
        for c in sorted(codes, key=lambda x: [int(p) for p in x.split(".")]):
            by_grade.setdefault(int(c.split(".")[0]), []).append(c)
        for g in range(6, 12):
            by_grade[g] = sorted(by_grade.get(g, []), key=lambda x: order.get(x, 999))
        assert all(len(by_grade.get(g, [])) == 20 for g in range(5, 12)), {g: len(v) for g, v in by_grade.items()}
        classes, assignments, lessons = build(by_grade)
        for q in DDL:
            cur.execute(q)
        cur.executemany("INSERT INTO school_classes VALUES (%s,%s,%s,%s)", classes)
        cur.executemany("INSERT INTO school_teachers VALUES (%s,%s,%s)", [(t[0], t[1], t[2]) for t in TEACHERS])
        cur.executemany("INSERT INTO teacher_classes VALUES (%s,%s,%s,%s)", assignments)
        with cur.copy("COPY year_lessons(teacher_id, class_name, lesson_date, slot, goal_code, kind, month) FROM STDIN") as cp:
            for row in lessons:
                cp.write_row(row)
        conn.commit()
    print(f"Учебный год {SCHOOL_YEAR}: классов {len(classes)}, учителей {len(TEACHERS)}, "
          f"назначений {len(assignments)}, уроков {len(lessons)}")


if __name__ == "__main__":
    main()
