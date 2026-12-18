"""Редактор графика: правка отдельных уроков в годовом графике учителя (таблица year_lessons).

Три действия над одним уроком: убрать, сменить тему/вид, перенести на другой день или номер урока.
Перед каждой правкой весь график класса сохраняется в year_changes, поэтому любую правку можно отменить
(builder.undo возвращает график класса целиком, в том числе убранные и перенесённые уроки).
"""
import json
from datetime import date

import builder
import yearplan

KINDS = ("study", "review", "final")


class EditError(Exception):
    pass


def _grade(code):
    return str(code).split(".")[0]


def _lesson(conn, teacher_id, d, slot):
    row = conn.execute("SELECT id, class_name, goal_code, kind FROM year_lessons WHERE teacher_id = %s AND lesson_date = %s AND slot = %s",
                       (teacher_id, d, slot)).fetchone()
    if not row:
        raise EditError("Такого урока нет: график мог измениться, обновите страницу")
    return row


def _day(text, what):
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise EditError(f"{what}: неверная дата")


def _snapshot(conn, teacher_id, class_name):
    return [[str(d), s, code, kind] for d, s, code, kind in conn.execute(
        "SELECT lesson_date, slot, goal_code, kind FROM year_lessons WHERE teacher_id = %s AND class_name = %s ORDER BY lesson_date, slot",
        (teacher_id, class_name))]


def _title(conn, code):
    if not code:
        return "итоговое повторение"
    r = conn.execute("SELECT title FROM goals WHERE goal_code = %s", (code,)).fetchone()
    return f"«{r[0]}»" if r else code


def edit(conn, teacher_id, class_name, d, slot, action, goal_code=None, kind=None, new_date=None, new_slot=None):
    day = _day(d, "Урок")
    lid, cls, code, old_kind = _lesson(conn, teacher_id, day, slot)
    if cls != class_name:
        raise EditError("Этот урок уже у другого класса: обновите страницу")
    if action not in ("delete", "set", "move"):
        raise EditError("Неизвестное действие")
    builder._ensure_ddl(conn)
    before = _snapshot(conn, teacher_id, class_name)
    when = f"{day.day:02d}.{day.month:02d}, урок {slot}"

    if action == "delete":
        conn.execute("DELETE FROM year_lessons WHERE id = %s", (lid,))
        text = f"Убран урок {when}: {_title(conn, code)}"

    elif action == "set":
        if kind not in KINDS:
            raise EditError("Вид урока: изучение, повторение или итоговое повторение")
        if kind == "final":
            goal_code = None
        else:
            if not goal_code:
                raise EditError("Выберите тему урока")
            ok = conn.execute("SELECT 1 FROM goals WHERE goal_code = %s", (goal_code,)).fetchone()
            if not ok:
                raise EditError(f"Неизвестная тема: {goal_code}")
            if _grade(goal_code) != yearplan.grade_of(cls):
                raise EditError(f"Тема {goal_code} не из {yearplan.grade_of(cls)} класса")
        conn.execute("UPDATE year_lessons SET goal_code = %s, kind = %s WHERE id = %s", (goal_code, kind, lid))
        text = f"Урок {when}: теперь {_title(conn, goal_code)}"

    else:  # move
        nd = _day(new_date, "Новая дата")
        ns = int(new_slot) if new_slot not in (None, "") else slot
        if not (yearplan.YEAR_START <= nd <= yearplan.YEAR_END):
            raise EditError("Новая дата вне учебного года")
        if nd.weekday() >= 5:
            raise EditError("Новая дата — выходной")
        brk = yearplan.is_break(nd)
        if brk:
            raise EditError(f"Новая дата попадает на каникулы: {brk}")
        if ns not in yearplan.SLOT_TIMES:
            raise EditError("Номер урока вне расписания")
        if (nd, ns) == (day, slot):
            raise EditError("Урок уже стоит в это время")
        busy = conn.execute("SELECT class_name FROM year_lessons WHERE teacher_id = %s AND lesson_date = %s AND slot = %s",
                            (teacher_id, nd, ns)).fetchone()
        if busy:
            raise EditError(f"В это время у учителя уже урок ({busy[0]}). Выберите свободное время")
        conn.execute("UPDATE year_lessons SET lesson_date = %s, slot = %s, month = %s WHERE id = %s",
                     (nd, ns, nd.strftime("%Y-%m"), lid))
        text = f"Урок перенесён: {when} → {nd.day:02d}.{nd.month:02d}, урок {ns}"

    conn.execute("INSERT INTO year_changes(teacher_id, class_name, before, after) VALUES (%s, %s, %s, %s)",
                 (teacher_id, class_name, json.dumps(before), json.dumps({"edit": action, "text": text})))
    conn.commit()
    return {"ok": True, "text": text}


def history(conn, teacher_id=None, class_name=None, limit=20):
    builder._ensure_ddl(conn)
    q = ("SELECT c.id, c.teacher_id, t.name, c.class_name, c.created_at, c.after FROM year_changes c "
         "LEFT JOIN school_teachers t ON t.id = c.teacher_id")
    args = []
    if teacher_id is not None:
        q += " WHERE c.teacher_id = %s"
        args.append(teacher_id)
        if class_name:
            q += " AND c.class_name = %s"
            args.append(class_name)
    q += " ORDER BY c.id DESC LIMIT %s"
    args.append(limit)
    out = []
    for cid, tid, name, cls, at, after in conn.execute(q, args):
        text = (after or {}).get("text") or "График класса перестроен по темам"
        out.append({"id": cid, "teacher_id": tid, "teacher": name, "class_name": cls, "at": at.isoformat(), "text": text})
    return out
