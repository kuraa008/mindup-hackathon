"""Учителя, которых методист добавил на сайте: новый учитель забирает классы у прежних вместе с их годовым графиком.

Таблицы school_teachers / teacher_classes / year_lessons создаёт school_year.py. Здесь только:
  site_teachers(id)                                      — кого добавили на сайте (их можно удалить)
  site_teacher_moves(teacher_id, class_name, from_teacher, position) — у кого забрали класс, чтобы вернуть при удалении
Уроки класса не пересчитываются: строки year_lessons просто переходят к новому учителю (те же дни и номера уроков).
"""
import re

import yearplan

DDL = [
    "CREATE TABLE IF NOT EXISTS site_teachers(id int PRIMARY KEY, created_at timestamptz DEFAULT now())",
    """CREATE TABLE IF NOT EXISTS site_teacher_moves(teacher_id int, class_name text, from_teacher int, position int,
        PRIMARY KEY(teacher_id, class_name))""",
]
NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі .'\-]{2,60}$")
MAX_CLASSES = 8


RU = {"A": "А", "B": "Б", "V": "В", "G": "Г"}


def ru(cls: str) -> str:
    return cls[:-1] + RU.get(cls[-1:], cls[-1:])


class StaffError(Exception):
    """Ошибка входных данных: API отвечает 400 с этим текстом."""


class StaffConflict(Exception):
    """Конфликт с данными в базе: API отвечает 409."""


def ensure(conn):
    for q in DDL:
        conn.execute(q)


def added_ids(conn):
    """Без записи в базу: таблицы ещё может не быть, пока никого не добавляли."""
    if conn.execute("SELECT to_regclass('site_teachers')").fetchone()[0] is None:
        return set()
    return {r[0] for r in conn.execute("SELECT id FROM site_teachers")}


def clean_name(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").strip())
    if not NAME_RE.match(n):
        raise StaffError("Имя: от 2 до 60 букв, можно пробел, дефис и точку")
    return n


def _owner(conn, cls):
    row = conn.execute("SELECT teacher_id, position FROM teacher_classes WHERE class_name = %s ORDER BY teacher_id LIMIT 1", (cls,)).fetchone()
    return row if row else (None, 0)


def _move(cur, cls, src, dst, position):
    """Класс со всеми уроками и историей правок переходит от src к dst."""
    if src is not None:
        cur.execute("DELETE FROM teacher_classes WHERE teacher_id = %s AND class_name = %s", (src, cls))
        cur.execute("UPDATE year_lessons SET teacher_id = %s WHERE teacher_id = %s AND class_name = %s", (dst, src, cls))
        cur.execute("UPDATE year_changes SET teacher_id = %s WHERE teacher_id = %s AND class_name = %s", (dst, src, cls))
    cur.execute("INSERT INTO teacher_classes VALUES (%s, %s, %s, %s)", (dst, cls, position, yearplan.LESSONS_PER_WEEK))


def add_teacher(conn, name: str, classes: list):
    ensure(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS year_changes(id serial PRIMARY KEY, teacher_id int, class_name text, "
                 "created_at timestamptz DEFAULT now(), before jsonb, after jsonb)")
    name = clean_name(name)
    classes = list(dict.fromkeys(c.strip() for c in classes if c and c.strip()))
    if not classes:
        raise StaffError("Выберите хотя бы один класс")
    if len(classes) > MAX_CLASSES:
        raise StaffError(f"Не больше {MAX_CLASSES} классов у одного учителя")
    known = {r[0] for r in conn.execute("SELECT name FROM school_classes")}
    bad = [c for c in classes if c not in known]
    if bad:
        raise StaffError("Таких классов нет: " + ", ".join(bad))
    if conn.execute("SELECT 1 FROM school_teachers WHERE lower(name) = lower(%s)", (name,)).fetchone():
        raise StaffConflict(f"Учитель «{name}» уже есть")
    # уроки разных классов не должны совпадать по дню и номеру урока: у одного учителя они идут по очереди
    clash = conn.execute("""SELECT lesson_date, slot, array_agg(DISTINCT class_name ORDER BY class_name) FROM year_lessons
                            WHERE class_name = ANY(%s) GROUP BY 1, 2 HAVING count(DISTINCT class_name) > 1 LIMIT 1""",
                         (classes,)).fetchone()
    if clash:
        d, s, cl = clash
        raise StaffError(f"Классы {' и '.join(map(ru, cl))} стоят в расписании на одном уроке ({d:%d.%m}, {s}-й урок): "
                         "один учитель не может вести их оба. Выберите другие классы")
    with conn.cursor() as cur:
        cur.execute("LOCK TABLE school_teachers IN EXCLUSIVE MODE")
        tid = cur.execute("SELECT coalesce(max(id), 0) + 1 FROM school_teachers").fetchone()[0]
        cur.execute("INSERT INTO school_teachers VALUES (%s, %s, %s)", (tid, name, yearplan.SUBJECT))
        cur.execute("INSERT INTO site_teachers(id) VALUES (%s)", (tid,))
        moved = []
        for k, cls in enumerate(classes):
            src, pos = _owner(conn, cls)
            _move(cur, cls, src, tid, k)
            cur.execute("INSERT INTO site_teacher_moves VALUES (%s, %s, %s, %s)", (tid, cls, src, pos))
            moved.append({"class": cls, "from_teacher": src})
    conn.commit()
    return {"ok": True, "id": tid, "name": name, "classes": classes, "moved": moved}


def remove_teacher(conn, tid: int):
    """Удаляет учителя, добавленного на сайте; его классы возвращаются тем, у кого их забрали."""
    ensure(conn)
    if tid not in added_ids(conn):
        raise StaffError("Удалить можно только учителя, добавленного на сайте")
    held = [r[0] for r in conn.execute("SELECT class_name FROM teacher_classes WHERE teacher_id = %s", (tid,))]
    moves = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT class_name, from_teacher, position FROM site_teacher_moves WHERE teacher_id = %s", (tid,))}
    with conn.cursor() as cur:
        returned = []
        for cls in held:
            src, pos = moves.get(cls, (None, 0))
            if src is not None and conn.execute("SELECT 1 FROM school_teachers WHERE id = %s", (src,)).fetchone():
                _move(cur, cls, tid, src, pos)
                returned.append({"class": cls, "to_teacher": src})
            else:
                raise StaffConflict(f"Классу {ru(cls)} некому вернуться: сначала передайте его другому учителю")
        # если этот учитель сам отдал класс следующему добавленному, тот при удалении вернёт его прежнему владельцу
        for cls, (src, _pos) in moves.items():
            cur.execute("UPDATE site_teacher_moves SET from_teacher = %s WHERE from_teacher = %s AND class_name = %s", (src, tid, cls))
        cur.execute("DELETE FROM site_teacher_moves WHERE teacher_id = %s", (tid,))
        cur.execute("DELETE FROM site_teachers WHERE id = %s", (tid,))
        cur.execute("DELETE FROM school_teachers WHERE id = %s", (tid,))
    conn.commit()
    return {"ok": True, "id": tid, "returned": returned}
