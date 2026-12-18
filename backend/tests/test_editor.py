"""Тесты редактора графика на временной базе SQLite в памяти (боевая база не используется).
Запуск:  backend\\.venv\\Scripts\\python.exe backend\\tests\\test_editor.py
"""
import json
import os
import sqlite3
import sys
import traceback
from datetime import date, datetime
from pathlib import Path

os.environ["DATABASE_URL"] = ""
BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import builder   # noqa: E402
import editor    # noqa: E402

builder._DDL_DONE = True   # DDL в SQLite создаём сами


class Conn:
    """Тонкая обёртка: psycopg-стиль (%s) поверх sqlite; json-строки разворачиваются как jsonb."""
    def __init__(self):
        self.db = sqlite3.connect(":memory:")

    @staticmethod
    def _arg(a):
        return a.isoformat() if isinstance(a, (date, datetime)) else a

    @staticmethod
    def _row(r):
        def one(v):
            if isinstance(v, str) and v[:2] in ("[[", '{"'):
                return json.loads(v)
            if isinstance(v, str) and len(v) == 19 and v[10] == " ":   # created_at
                return datetime.fromisoformat(v)
            return v
        return tuple(one(v) for v in r)

    def execute(self, q, args=()):
        cur = self.db.execute(q.replace("%s", "?"), [self._arg(a) for a in args])
        return Cur(cur)

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def executemany(self, q, rows):
        self.db.executemany(q.replace("%s", "?"), [[self._arg(a) for a in r] for r in rows])

    def commit(self):
        self.db.commit()


class Cur:
    def __init__(self, c):
        self.c = c

    def fetchone(self):
        r = self.c.fetchone()
        return None if r is None else Conn._row(r)

    def __iter__(self):
        return (Conn._row(r) for r in self.c.fetchall())


def make():
    c = Conn()
    c.db.executescript("""
        CREATE TABLE goals(goal_code text, title text);
        CREATE TABLE school_teachers(id int, name text);
        CREATE TABLE year_lessons(id integer PRIMARY KEY AUTOINCREMENT, teacher_id int, class_name text, lesson_date text, slot int,
            goal_code text, kind text, month text, UNIQUE(teacher_id, lesson_date, slot));
        CREATE TABLE year_changes(id integer PRIMARY KEY AUTOINCREMENT, teacher_id int, class_name text, created_at text DEFAULT CURRENT_TIMESTAMP,
            before text, after text);
        INSERT INTO goals VALUES ('5.1.1.1','Натуральные числа'),('5.1.2.16','Сравнение дробей'),('6.1.1.1','Тема шестого');
        INSERT INTO school_teachers VALUES (1,'Тест Учитель');
    """)
    rows = [(1, "5A", "2026-09-01", 1, "5.1.1.1", "study", "2026-09"), (1, "5A", "2026-09-02", 1, "5.1.1.1", "study", "2026-09"),
            (1, "5A", "2026-09-03", 1, None, "final", "2026-09"), (1, "5B", "2026-09-01", 2, "5.1.2.16", "review", "2026-09")]
    c.db.executemany("INSERT INTO year_lessons(teacher_id,class_name,lesson_date,slot,goal_code,kind,month) VALUES (?,?,?,?,?,?,?)", rows)
    return c


def lessons(c, cls="5A"):
    return c.db.execute("SELECT lesson_date, slot, goal_code, kind FROM year_lessons WHERE class_name=? ORDER BY lesson_date, slot", (cls,)).fetchall()


def fails(fn, *a, **k):
    try:
        fn(*a, **k)
    except editor.EditError as e:
        return str(e)
    raise AssertionError("ожидалась ошибка EditError")


def test_delete_and_undo():
    c = make()
    before = lessons(c)
    r = editor.edit(c, 1, "5A", "2026-09-02", 1, "delete")
    assert "Убран урок 02.09" in r["text"] and len(lessons(c)) == 2
    # undo без проверки принадлежности (в тесте нет teacher_classes)
    builder._teacher_class = lambda *a: None
    builder.undo(c, 1, "5A")
    assert lessons(c) == before
    assert c.db.execute("SELECT count(*) FROM year_changes").fetchone()[0] == 0


def test_set_topic_kind_and_rules():
    c = make()
    editor.edit(c, 1, "5A", "2026-09-01", 1, "set", goal_code="5.1.2.16", kind="review")
    assert lessons(c)[0][2:] == ("5.1.2.16", "review")
    editor.edit(c, 1, "5A", "2026-09-02", 1, "set", kind="final")
    assert lessons(c)[1][2:] == (None, "final")
    assert "не из 5 класса" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "set", goal_code="6.1.1.1", kind="study")
    assert "Неизвестная тема" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "set", goal_code="9.9.9.9", kind="study")
    assert "Выберите тему" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "set", kind="study")
    assert "Вид урока" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "set", goal_code="5.1.1.1", kind="xx")


def test_move_rules_and_undo():
    c = make()
    before = lessons(c)
    r = editor.edit(c, 1, "5A", "2026-09-03", 1, "move", new_date="2026-09-08", new_slot=3)
    assert "→ 08.09, урок 3" in r["text"]
    assert ("2026-09-08", 3, None, "final") in lessons(c) and len(lessons(c)) == 3
    assert "выходной" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "move", new_date="2026-09-05")
    assert "каникулы" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "move", new_date="2026-10-28")
    assert "вне учебного года" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "move", new_date="2027-06-10")
    assert "уже урок (5B)" in fails(editor.edit, c, 1, "5A", "2026-09-02", 1, "move", new_date="2026-09-01", new_slot=2)
    assert "Номер урока" in fails(editor.edit, c, 1, "5A", "2026-09-01", 1, "move", new_date="2026-09-09", new_slot=9)
    builder._teacher_class = lambda *a: None
    builder.undo(c, 1, "5A")
    assert lessons(c) == before


def test_wrong_class_missing_lesson_and_history():
    c = make()
    assert "другого класса" in fails(editor.edit, c, 1, "5B", "2026-09-01", 1, "delete")
    assert "Такого урока нет" in fails(editor.edit, c, 1, "5A", "2026-12-12", 1, "delete")
    assert "неверная дата" in fails(editor.edit, c, 1, "5A", "не дата", 1, "delete")
    editor.edit(c, 1, "5A", "2026-09-01", 1, "delete")
    h = editor.history(c, 1, "5A")
    assert len(h) == 1 and h[0]["text"].startswith("Убран урок 01.09") and h[0]["teacher"] == "Тест Учитель"


def _run():
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception:
            failed += 1
            print("FAIL", name)
            traceback.print_exc(limit=4)
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run())
