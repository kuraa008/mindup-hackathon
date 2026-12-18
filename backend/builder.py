"""Раздел «Создать график»: годовой график одного класса одного учителя по выбранным темам и часам.

Дни и номера уроков класса не меняются — это его строки в year_lessons (расписание учителя).
Меняется только, какая тема идёт на каждом уроке: темы по порядку, каждая занимает свои часы подряд,
оставшиеся уроки в конце года — итоговое повторение (kind = final).
Сохранение пишет историю в year_changes, чтобы можно было отменить.
"""
import json

import yearplan

HARD_BELOW, EASY_FROM = 0.50, 0.80     # как в recommend.py: < 50 % — сложная, ≥ 80 % — лёгкая
SMALL_SAMPLE = 15
MAX_ORDERED = 200

DDL = """CREATE TABLE IF NOT EXISTS year_changes(id serial PRIMARY KEY, teacher_id int, class_name text,
          created_at timestamptz DEFAULT now(), before jsonb, after jsonb)"""


_DDL_DONE = False  # DDL выполняется один раз на процесс


def _ensure_ddl(conn):
    global _DDL_DONE
    if _DDL_DONE:
        return
    conn.execute(DDL)
    conn.commit()  # флаг ставим только после коммита
    _DDL_DONE = True


class BuildError(Exception):
    """Ошибка входных данных: API отвечает 400 с этим текстом."""


def level(share):
    if share is None:
        return "none", "Нет данных", 0
    score = max(1, min(5, int((1 - share) * 5) + 1))          # 1 — совсем лёгкая … 5 — очень сложная
    if share < HARD_BELOW:
        return "hard", "Сложная", score
    if share >= EASY_FROM:
        return "easy", "Лёгкая", score
    return "mid", "Средняя", score


def _teacher_class(conn, teacher_id, class_name):
    row = conn.execute("""SELECT t.name, c.grade FROM teacher_classes tc JOIN school_teachers t ON t.id = tc.teacher_id
                          JOIN school_classes c ON c.name = tc.class_name WHERE tc.teacher_id = %s AND tc.class_name = %s""",
                       (teacher_id, class_name)).fetchone()
    if not row:
        raise BuildError(f"У учителя {teacher_id} нет класса {class_name}")
    return row


def _slots(conn, teacher_id, class_name):
    return conn.execute("SELECT id, lesson_date, slot FROM year_lessons WHERE teacher_id = %s AND class_name = %s ORDER BY lesson_date, slot",
                        (teacher_id, class_name)).fetchall()


def topics(conn, teacher_id, class_name, goals):
    """goals: [{goal_code, title, mastery_share, n}] из /api/goals. Темы параллели класса со сложностью и часами сейчас."""
    name, grade = _teacher_class(conn, teacher_id, class_name)
    _ensure_ddl(conn)
    now = dict(conn.execute("""SELECT goal_code, count(*) FROM year_lessons WHERE teacher_id = %s AND class_name = %s
                               AND goal_code IS NOT NULL GROUP BY goal_code""", (teacher_id, class_name)).fetchall())
    total = len(_slots(conn, teacher_id, class_name))
    rows = []
    for g in sorted((g for g in goals if g["goal_code"].split(".")[0] == str(grade)),
                    key=lambda g: [int(x) for x in g["goal_code"].split(".")]):
        share = g.get("mastery_share")
        lv, label, score = level(share)
        rows.append({"goal_code": g["goal_code"], "title": g["title"], "mastery_share": share, "n": g.get("n"),
                     "small_sample": (g.get("n") or 0) < SMALL_SAMPLE, "level": lv, "level_label": label,
                     "score": score, "before": int(now.get(g["goal_code"], 0))})
    has_undo = conn.execute("SELECT 1 FROM year_changes WHERE teacher_id = %s AND class_name = %s LIMIT 1",
                            (teacher_id, class_name)).fetchone() is not None
    return {"teacher": {"id": teacher_id, "name": name}, "class_name": class_name, "grade": grade,
            "total_lessons": total, "topics": rows, "can_undo": has_undo,
            "rules": {"hard_below": HARD_BELOW, "easy_from": EASY_FROM, "small_sample": SMALL_SAMPLE}}


def distribute(codes, year_hours, shares):
    """Минимум 1 ч на тему, остальное — пропорционально трудности (1 − доля освоивших), метод наибольших остатков."""
    if not codes:
        raise BuildError("Не выбрано ни одной темы")
    if year_hours < len(codes):
        raise BuildError(f"Часов ({year_hours}) меньше, чем тем ({len(codes)}): у каждой темы нужен минимум 1 ч")
    weight = {c: max(0.05, 1 - shares[c]) if shares.get(c) is not None else 0.5 for c in codes}
    extra, W = year_hours - len(codes), sum(weight.values())
    raw = {c: extra * weight[c] / W for c in codes}
    hours = {c: 1 + int(raw[c]) for c in codes}
    left = year_hours - sum(hours.values())
    for c in sorted(codes, key=lambda c: (-(raw[c] - int(raw[c])), -weight[c]))[:left]:
        hours[c] += 1
    return hours


def _check(conn, teacher_id, class_name, hours, order):
    _n, grade = _teacher_class(conn, teacher_id, class_name)
    order = list(dict.fromkeys(order or hours.keys()))
    if not order or len(order) > MAX_ORDERED:
        raise BuildError("Не выбрано ни одной темы")
    valid = {r[0] for r in conn.execute("SELECT goal_code FROM goals")}
    for c in order:
        if c not in valid or c.split(".")[0] != str(grade):
            raise BuildError(f"Тема {c} не из программы {grade} класса")
        h = hours.get(c)
        if not isinstance(h, int) or h < 1:
            raise BuildError(f"У темы {c} должно быть целое число часов, минимум 1")
    if set(hours) - set(order):
        raise BuildError("Часы указаны для темы, которой нет в списке")
    slots = _slots(conn, teacher_id, class_name)
    if sum(hours.values()) > len(slots):
        raise BuildError(f"Часов {sum(hours.values())}, а уроков у класса за год только {len(slots)}")
    return order, slots


def _plan(order, hours, slots):
    """[(id урока, дата, номер, код, вид)]: темы подряд, остаток — итоговое повторение."""
    seq = [c for c in order for _ in range(hours[c])]
    return [(sid, d, s, seq[i] if i < len(seq) else None, "study" if i < len(seq) else "final")
            for i, (sid, d, s) in enumerate(slots)]


def preview(conn, teacher_id, class_name, hours, order):
    order, slots = _check(conn, teacher_id, class_name, hours, order)
    name, _g = _teacher_class(conn, teacher_id, class_name)
    titles = dict(conn.execute("SELECT goal_code, title FROM goals").fetchall())
    by_class = {class_name: [(d, s, code, kind) for _id, d, s, code, kind in _plan(order, hours, slots)]}
    res = yearplan.assemble(teacher_id, name, [class_name], by_class, titles)
    res["note"] = ("Предпросмотр, ещё не сохранён. Дни и номера уроков — из расписания учителя; темы идут по порядку, "
                   "остаток уроков в конце года — итоговое повторение. Учителя и расписание условные.")
    return res


def save(conn, teacher_id, class_name, hours, order):
    order, slots = _check(conn, teacher_id, class_name, hours, order)
    _ensure_ddl(conn)
    before = [[str(d), s, code, kind] for d, s, code, kind in conn.execute(
        "SELECT lesson_date, slot, goal_code, kind FROM year_lessons WHERE teacher_id = %s AND class_name = %s ORDER BY lesson_date, slot",
        (teacher_id, class_name))]
    plan = _plan(order, hours, slots)
    with conn.cursor() as cur:
        cur.executemany("UPDATE year_lessons SET goal_code = %s, kind = %s WHERE id = %s",
                        [(code, kind, sid) for sid, _d, _s, code, kind in plan])
        cur.execute("INSERT INTO year_changes(teacher_id, class_name, before, after) VALUES (%s, %s, %s, %s)",
                    (teacher_id, class_name, json.dumps(before), json.dumps({"order": order, "hours": hours})))
    conn.commit()
    return {"ok": True, "lessons": len(plan), "study": sum(hours.values()), "final": len(plan) - sum(hours.values())}


def undo(conn, teacher_id, class_name):
    _teacher_class(conn, teacher_id, class_name)
    _ensure_ddl(conn)
    row = conn.execute("SELECT id, before FROM year_changes WHERE teacher_id = %s AND class_name = %s ORDER BY id DESC LIMIT 1",
                       (teacher_id, class_name)).fetchone()
    if not row:
        raise BuildError("Отменять нечего: этот график ещё не меняли")
    cid, before = row
    # график класса возвращается целиком: так возвращаются и убранные, и перенесённые уроки (редактор графика)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM year_lessons WHERE teacher_id = %s AND class_name = %s", (teacher_id, class_name))
        cur.executemany("INSERT INTO year_lessons(teacher_id, class_name, lesson_date, slot, goal_code, kind, month) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        [(teacher_id, class_name, d, s, code, kind, str(d)[:7]) for d, s, code, kind in before])
        cur.execute("DELETE FROM year_changes WHERE id = %s", (cid,))
    conn.commit()
    return {"ok": True, "restored": len(before)}
