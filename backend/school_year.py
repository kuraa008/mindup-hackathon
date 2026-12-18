"""Загрузка годового графика учителей (раздел «График») в Neon.

Правила графика — в yearplan.py (учителя, классы, каникулы, порядок тем, повторение по плану часов).
Этот скрипт считает график по тем же правилам и сохраняет его в таблицы, из которых читает API:
  school_classes(name, grade, language, edition)                  — классы 5A…11G
  school_teachers(id, name, subject)                              — учителя математики (имена условные)
  teacher_classes(teacher_id, class_name, position, weekly_hours) — кто какой класс ведёт
  year_lessons(id, teacher_id, class_name, lesson_date, slot, goal_code, kind, month)
      — каждый урок учебного года 2026/2027; kind: study / review / final, goal_code пуст у итогового повторения
Классы: A — рус./издание A, B — рус./издание B, V — каз./издание A, G — каз./издание B (как в данных).
Месячный календарь (teachers / lessons / schedule_changes) не трогаем.
Запуск: python school_year.py --yes   (пересоздаёт только эти 4 таблицы; темы и план часов — из Neon)
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

import psycopg  # noqa: E402

import analytics  # noqa: E402
import yearplan  # noqa: E402
from main import load_data  # noqa: E402

LETTERS = {"A": ("ru", "A"), "B": ("ru", "B"), "V": ("kz", "A"), "G": ("kz", "B")}

DDL = [
    "DROP TABLE IF EXISTS year_changes", "DROP TABLE IF EXISTS year_lessons", "DROP TABLE IF EXISTS teacher_classes",
    "DROP TABLE IF EXISTS school_teachers", "DROP TABLE IF EXISTS school_classes",
    "CREATE TABLE school_classes(name text PRIMARY KEY, grade int, language text, edition text)",
    "CREATE TABLE school_teachers(id int PRIMARY KEY, name text, subject text)",
    """CREATE TABLE teacher_classes(teacher_id int REFERENCES school_teachers(id), class_name text REFERENCES school_classes(name),
        position int, weekly_hours int, PRIMARY KEY(teacher_id, class_name))""",
    """CREATE TABLE year_lessons(id serial PRIMARY KEY, teacher_id int REFERENCES school_teachers(id),
        class_name text REFERENCES school_classes(name), lesson_date date, slot int, goal_code text, kind text, month text,
        UNIQUE(teacher_id, lesson_date, slot))""",
    "CREATE INDEX year_lessons_teacher ON year_lessons(teacher_id, lesson_date)",
]


def main():
    if "--yes" not in sys.argv[1:]:
        print("Скрипт пересоздаёт таблицы годового графика и удаляет все сохранённые методистами графики и историю отмены. "
              "Запустите с флагом --yes, если вы уверены.")
        sys.exit(1)
    df, g = load_data()
    goals = g[["goal_code", "title"]].to_dict("records")
    lessons = yearplan.all_lessons(goals, analytics.hours_plan(df, g)["after"])
    classes = sorted({c for _t, _n, cls in yearplan.TEACHERS for c in cls}, key=lambda c: (int(c[:-1]), c[-1]))
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        for q in DDL:
            cur.execute(q)
        cur.executemany("INSERT INTO school_classes VALUES (%s,%s,%s,%s)",
                        [(c, int(c[:-1]), *LETTERS[c[-1]]) for c in classes])
        cur.executemany("INSERT INTO school_teachers VALUES (%s,%s,%s)",
                        [(t, n, yearplan.SUBJECT) for t, n, _ in yearplan.TEACHERS])
        cur.executemany("INSERT INTO teacher_classes VALUES (%s,%s,%s,%s)",
                        [(t, c, k, yearplan.LESSONS_PER_WEEK) for t, _n, cls in yearplan.TEACHERS for k, c in enumerate(cls)])
        with cur.copy("COPY year_lessons(teacher_id, class_name, lesson_date, slot, goal_code, kind, month) FROM STDIN") as cp:
            for tid, cls, d, s, code, kind in lessons:
                cp.write_row((tid, cls, d, s, code, kind, d.strftime("%Y-%m")))
        conn.commit()
    print(f"Учебный год {yearplan.YEAR_LABEL}: классов {len(classes)}, учителей {len(yearplan.TEACHERS)}, уроков {len(lessons)}")


if __name__ == "__main__":
    main()
