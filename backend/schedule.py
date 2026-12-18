"""Календарь учителей: хранение в Postgres (Neon), автоматический перенос часов, выгрузка в Excel.

Таблицы: teachers, lessons, schedule_changes. Данные учителей и занятий синтетические (условные имена).
Месяц демо: февраль 2027 (4 полные недели, пн-пт).
"""
import io
import os
from datetime import date, datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

MONTH_START = date(2027, 2, 1)
MONTH_END = date(2027, 2, 28)
MONTH_LABEL = "Февраль 2027"
LOCAL_TZ = timezone(timedelta(hours=5))  # Атырау, UTC+5
MAX_MOVE = 2      # как в recommend.py
MIN_KEEP = 1      # у темы остаётся минимум 1 час повторения
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
SLOT_TIMES = {1: "08:30", 2: "09:25", 3: "10:20", 4: "11:15", 5: "12:10", 6: "13:05"}
STUDY_TITLE = "Новый материал по программе"

# id, имя (условное), класс, номер урока в расписании
TEACHERS = [
    (1, "Айгерим Сериккызы", "5A", 2),
    (2, "Данияр Касымов", "5B", 3),
    (3, "Мадина Тулегенова", "5V", 2),
    (4, "Ерлан Абдрахманов", "5G", 4),
]
# базовый план: (смещение от понедельника недели, код цели повторения или None = новый материал)
BASE_WEEKS = [
    [(0, None), (2, "5.1.1.1"), (4, "5.1.2.20")],
    [(0, None), (2, "5.1.1.1"), (4, "5.2.1.3")],
    [(0, None), (2, "5.1.2.16"), (4, "5.1.2.20")],
    [(0, None), (2, None), (4, None)],
]

DDL = [
    "CREATE TABLE IF NOT EXISTS teachers(id int PRIMARY KEY, name text, class_name text, slot int)",
    """CREATE TABLE IF NOT EXISTS lessons(
        id serial PRIMARY KEY, teacher_id int REFERENCES teachers(id), lesson_date date, slot int,
        class_name text, goal_code text, kind text, UNIQUE(teacher_id, lesson_date, slot))""",
    """CREATE TABLE IF NOT EXISTS schedule_changes(
        id serial PRIMARY KEY, changed_at timestamptz DEFAULT now(), teacher_id int,
        from_goal text, to_goal text, removed_date date, removed_slot int,
        added_date date, added_slot int, added_lesson_id int, reason text)""",
]


class ScheduleError(Exception):
    pass


def connect():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise ScheduleError("DATABASE_URL не задан: календарь хранится в базе Neon")
    return psycopg.connect(url, row_factory=dict_row)


_ENSURED = False  # DDL и посев выполняются один раз на процесс (на Vercel это экономит запросы)


def ensure(conn):
    global _ENSURED
    if _ENSURED:
        return
    for q in DDL:
        conn.execute(q)
    if conn.execute("SELECT count(*) AS n FROM teachers").fetchone()["n"] == 0:
        seed(conn)
    conn.commit()  # флаг ставим только после успешного коммита
    _ENSURED = True


def seed(conn):
    """Сбрасывает календарь к базовому плану (6 часов повторения у каждого учителя)."""
    conn.execute("DELETE FROM schedule_changes")
    conn.execute("DELETE FROM lessons")
    conn.execute("DELETE FROM teachers")
    for tid, name, cls, slot in TEACHERS:
        conn.execute("INSERT INTO teachers VALUES (%s,%s,%s,%s)", (tid, name, cls, slot))
        for w, items in enumerate(BASE_WEEKS):
            monday = MONTH_START + timedelta(days=7 * w)
            for off, goal in items:
                conn.execute(
                    "INSERT INTO lessons(teacher_id, lesson_date, slot, class_name, goal_code, kind) VALUES (%s,%s,%s,%s,%s,%s)",
                    (tid, monday + timedelta(days=off), slot, cls, goal, "review" if goal else "study"))


def titles(conn) -> dict:
    return {r["goal_code"]: r["title"] for r in conn.execute("SELECT goal_code, title FROM goals")}


def _lesson_out(r, tt, tmap):
    return {"id": r["id"], "teacher_id": r["teacher_id"], "teacher": tmap[r["teacher_id"]]["name"],
            "date": r["lesson_date"].isoformat(), "weekday": DAYS[r["lesson_date"].weekday()],
            "week": (r["lesson_date"] - MONTH_START).days // 7 + 1,
            "slot": r["slot"], "time": SLOT_TIMES[r["slot"]], "class": r["class_name"],
            "goal_code": r["goal_code"], "title": tt.get(r["goal_code"], STUDY_TITLE) if r["goal_code"] else STUDY_TITLE,
            "kind": r["kind"]}


def teachers(conn):
    return [dict(r) for r in conn.execute("SELECT id, name, class_name, slot FROM teachers ORDER BY id")]


def get_schedule(conn, teacher_id=None):
    tt, tmap = titles(conn), {t["id"]: t for t in teachers(conn)}
    q, p = "SELECT * FROM lessons", ()
    if teacher_id:
        q, p = q + " WHERE teacher_id=%s", (teacher_id,)
    lessons = [_lesson_out(r, tt, tmap) for r in conn.execute(q + " ORDER BY lesson_date, slot, teacher_id", p)]
    changes = history(conn, teacher_id)
    summary = {}
    for l in lessons:
        if l["kind"] == "review":
            summary[l["goal_code"]] = summary.get(l["goal_code"], 0) + 1
    return {"month": MONTH_LABEL, "start": MONTH_START.isoformat(), "end": MONTH_END.isoformat(),
            "teachers": list(tmap.values()), "lessons": lessons, "review_hours": summary, "changes": changes}


def history(conn, teacher_id=None, limit=100):
    tt, tmap = titles(conn), {t["id"]: t for t in teachers(conn)}
    q, p = "SELECT * FROM schedule_changes", ()
    if teacher_id:
        q, p = q + " WHERE teacher_id=%s", (teacher_id,)
    out = []
    for r in conn.execute(q + " ORDER BY id DESC LIMIT %s", p + (limit,)):
        out.append({"id": r["id"], "changed_at": r["changed_at"].isoformat(), "teacher_id": r["teacher_id"],
                    "teacher": tmap.get(r["teacher_id"], {}).get("name", "?"),
                    "from_goal": r["from_goal"], "from_title": tt.get(r["from_goal"], r["from_goal"]),
                    "to_goal": r["to_goal"], "to_title": tt.get(r["to_goal"], r["to_goal"]),
                    "removed_date": r["removed_date"].isoformat() if r["removed_date"] else None,
                    "removed_slot": r["removed_slot"], "removed_time": SLOT_TIMES.get(r["removed_slot"]),
                    "added_date": r["added_date"].isoformat() if r["added_date"] else None,
                    "added_slot": r["added_slot"], "added_time": SLOT_TIMES.get(r["added_slot"]),
                    "added_lesson_id": r["added_lesson_id"],
                    "reason": r["reason"]})
    return out


def _workdays():
    d = MONTH_START
    while d <= MONTH_END:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def apply_transfer(conn, from_goal, to_goal, hours, teacher_id=None, reason=""):
    """Автоматически меняет календарь: у from_goal убирает занятия повторения, у to_goal добавляет.
    Убираем самое позднее занятие источника, добавляем в самый ранний свободный слот учителя."""
    tt = titles(conn)
    if from_goal == to_goal:
        raise ScheduleError("Тема-источник и тема-получатель должны различаться")
    if from_goal not in tt or to_goal not in tt:
        raise ScheduleError("Неизвестный код цели")
    if not 1 <= hours <= MAX_MOVE:
        raise ScheduleError(f"Можно переносить от 1 до {MAX_MOVE} ч за раз")
    scope = [t for t in teachers(conn) if teacher_id in (None, t["id"])]
    if not scope:
        raise ScheduleError("Учитель не найден")
    results = []
    for t in scope:
        res = {"teacher_id": t["id"], "teacher": t["name"], "applied": 0, "changes": [], "error": None}
        for _ in range(hours):
            cnt = conn.execute("SELECT count(*) AS n FROM lessons WHERE teacher_id=%s AND kind='review' AND goal_code=%s",
                               (t["id"], from_goal)).fetchone()["n"]
            if cnt - 1 < MIN_KEEP:
                res["error"] = f"У темы «{tt[from_goal]}» останется меньше {MIN_KEEP} ч повторения: перенос невозможен"
                break
            src = conn.execute("SELECT * FROM lessons WHERE teacher_id=%s AND kind='review' AND goal_code=%s "
                               "ORDER BY lesson_date DESC, slot DESC LIMIT 1", (t["id"], from_goal)).fetchone()
            conn.execute("DELETE FROM lessons WHERE id=%s", (src["id"],))
            # слот убранного занятия освободился, поэтому свободный слот всегда найдётся
            target = next(d for d in _workdays() if not conn.execute(
                "SELECT 1 FROM lessons WHERE teacher_id=%s AND lesson_date=%s AND slot=%s", (t["id"], d, t["slot"])).fetchone())
            new = conn.execute("INSERT INTO lessons(teacher_id, lesson_date, slot, class_name, goal_code, kind) "
                               "VALUES (%s,%s,%s,%s,%s,'review') RETURNING id",
                               (t["id"], target, t["slot"], t["class_name"], to_goal)).fetchone()
            conn.execute("INSERT INTO schedule_changes(teacher_id, from_goal, to_goal, removed_date, removed_slot, added_date, added_slot, added_lesson_id, reason) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (t["id"], from_goal, to_goal, src["lesson_date"], src["slot"], target, t["slot"], new["id"], reason[:500]))
            res["applied"] += 1
            res["changes"].append({"removed": {"date": src["lesson_date"].isoformat(), "time": SLOT_TIMES[src["slot"]], "title": tt[from_goal]},
                                   "added": {"date": target.isoformat(), "time": SLOT_TIMES[t["slot"]], "title": tt[to_goal]}})
        results.append(res)
    return results


def set_plan(conn, hours: dict, teacher_id=None, reason=""):
    """Приводит часы повторения каждого учителя к плану {код цели: часов}, который методист выставил сам.
    Лишние занятия повторения убираются (самые поздние), недостающие ставятся в ближайшие свободные слоты.
    Убранное и добавленное записывается парами «откуда → куда»; если общий объём изменился, остаток пишется без пары."""
    tt = titles(conn)
    bad = [g for g in hours if g not in tt]
    if bad:
        raise ScheduleError("Неизвестный код цели: " + ", ".join(bad))
    if any(not isinstance(v, int) or v < 0 or v > 12 for v in hours.values()):
        raise ScheduleError("Часы по теме должны быть целым числом от 0 до 12")
    not5 = [g for g in hours if g.split(".")[0] != "5"]
    if not5:
        raise ScheduleError("В календарь 5 класса можно ставить только темы 5 класса, лишние коды: " + ", ".join(not5))
    scope = [t for t in teachers(conn) if teacher_id in (None, t["id"])]
    if not scope:
        raise ScheduleError("Учитель не найден")
    # проверка всего плана ДО любой записи: объём сохраняется, у темы остаётся минимум MIN_KEEP
    currents = {}
    for t in scope:
        allcur = {r["goal_code"]: r["n"] for r in conn.execute(
            "SELECT goal_code, count(*) AS n FROM lessons WHERE teacher_id=%s AND kind='review' GROUP BY goal_code", (t["id"],))}
        after = {**allcur, **hours}
        before_sum, after_sum = sum(allcur.values()), sum(after.values())
        if before_sum != after_sum:
            raise ScheduleError(f"Общий объём часов повторения должен остаться {before_sum} ч, а в плане {after_sum} ч"
                                f" ({t['name']})")
        for g in hours:
            if allcur.get(g, 0) > 0 and after[g] < MIN_KEEP:
                raise ScheduleError(f"У темы «{tt[g]}» должно остаться не меньше {MIN_KEEP} ч повторения")
        currents[t["id"]] = allcur
    results = []
    for t in scope:
        res = {"teacher_id": t["id"], "teacher": t["name"], "applied": 0, "changes": [], "error": None}
        cur = {g: currents[t["id"]].get(g, 0) for g in hours}
        removed, added = [], []
        for g, want in hours.items():
            for _ in range(max(0, cur[g] - want)):
                src = conn.execute("SELECT * FROM lessons WHERE teacher_id=%s AND kind='review' AND goal_code=%s "
                                   "ORDER BY lesson_date DESC, slot DESC LIMIT 1", (t["id"], g)).fetchone()
                conn.execute("DELETE FROM lessons WHERE id=%s", (src["id"],))
                removed.append((g, src["lesson_date"], src["slot"]))
        busy = {r["lesson_date"] for r in conn.execute(
            "SELECT lesson_date FROM lessons WHERE teacher_id=%s AND slot=%s", (t["id"], t["slot"]))}
        for g, want in hours.items():
            for _ in range(max(0, want - cur[g])):
                target = next((d for d in _workdays() if d not in busy), None)
                if target is None:
                    raise ScheduleError("В месяце не осталось свободных уроков: план не применён")
                new = conn.execute("INSERT INTO lessons(teacher_id, lesson_date, slot, class_name, goal_code, kind) "
                                   "VALUES (%s,%s,%s,%s,%s,'review') RETURNING id",
                                   (t["id"], target, t["slot"], t["class_name"], g)).fetchone()
                busy.add(target)
                added.append((g, target, t["slot"], new["id"]))
        for k in range(max(len(removed), len(added))):
            rm = removed[k] if k < len(removed) else (None, None, None)
            ad = added[k] if k < len(added) else (None, None, None, None)
            conn.execute("INSERT INTO schedule_changes(teacher_id, from_goal, to_goal, removed_date, removed_slot, added_date, added_slot, added_lesson_id, reason) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", (t["id"], rm[0], ad[0], rm[1], rm[2], ad[1], ad[2], ad[3], reason[:500]))
            res["changes"].append({
                "removed": {"date": rm[1].isoformat(), "time": SLOT_TIMES[rm[2]], "title": tt[rm[0]]} if rm[0] else None,
                "added": {"date": ad[1].isoformat(), "time": SLOT_TIMES[ad[2]], "title": tt[ad[0]]} if ad[0] else None})
        res["applied"] = max(len(removed), len(added))
        results.append(res)
    return results


# ---------------------------------------------------------------- Excel
def build_xlsx(conn, teacher_id=None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.workbook.properties import CalcProperties

    tt = titles(conn)
    data = get_schedule(conn, teacher_id)
    scope = [t for t in data["teachers"] if teacher_id in (None, t["id"])]
    FA = lambda **k: Font(name="Arial", size=k.pop("size", 10), **k)
    side = Side(style="thin", color="E4E0E8"); border = Border(left=side, right=side, top=side, bottom=side)
    hdr_fill = PatternFill("solid", fgColor="282046"); review_fill = PatternFill("solid", fgColor="FFF1CC")
    study_fill = PatternFill("solid", fgColor="EBE8FB"); soft = PatternFill("solid", fgColor="EBE8FB")

    def header(ws, row, labels):
        for i, t in enumerate(labels, start=1):
            c = ws.cell(row=row, column=i, value=t)
            c.font = FA(bold=True, color="FFFFFF"); c.fill = hdr_fill; c.border = border
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    wb = Workbook(); wb.calculation = CalcProperties(fullCalcOnLoad=True)

    # 1. Календарь (по неделям, пн-пт)
    ws = wb.active; ws.title = "Календарь"
    ws["A1"] = f"График занятий: {MONTH_LABEL}"; ws["A1"].font = FA(bold=True, size=14)
    ws["A2"] = "Жёлтые ячейки: повторение темы, фиолетовые: новый материал. Данные синтетические."; ws["A2"].font = FA(size=9, color="6F6A7E")
    row = 4
    for t in scope:
        ws.cell(row=row, column=1, value=f"{t['name']} · класс {t['class_name']}").font = FA(bold=True, size=12)
        row += 1
        header(ws, row, ["Неделя", "Пн", "Вт", "Ср", "Чт", "Пт"]); row += 1
        mine = [l for l in data["lessons"] if l["teacher_id"] == t["id"]]
        for w in range(4):
            monday = MONTH_START + timedelta(days=7 * w)
            c0 = ws.cell(row=row, column=1, value=f"Неделя {w + 1}\n{monday.strftime('%d.%m')}–{(monday + timedelta(days=4)).strftime('%d.%m')}")
            c0.font = FA(bold=True); c0.alignment = Alignment(wrap_text=True, vertical="top"); c0.border = border
            for k in range(5):
                d = monday + timedelta(days=k)
                items = [l for l in mine if l["date"] == d.isoformat()]
                text = f"{d.strftime('%d.%m')}\n" + "\n".join(f"{l['time']} · {l['title']}" + (" (повторение)" if l["kind"] == "review" else "") for l in items)
                c = ws.cell(row=row, column=2 + k, value=text.strip()); c.border = border
                c.font = FA(size=9); c.alignment = Alignment(wrap_text=True, vertical="top")
                if any(l["kind"] == "review" for l in items): c.fill = review_fill
                elif items: c.fill = study_fill
            ws.row_dimensions[row].height = 64
            row += 1
        row += 1
    ws.column_dimensions["A"].width = 16
    for col in "BCDEF": ws.column_dimensions[col].width = 34

    # 2. Занятия (плоский список)
    wl = wb.create_sheet("Занятия")
    header(wl, 1, ["Учитель", "Класс", "Дата", "День", "Урок", "Время", "Тема", "Код цели", "Тип", "Неделя"])
    for i, l in enumerate(data["lessons"], start=2):
        vals = [l["teacher"], l["class"], date.fromisoformat(l["date"]), l["weekday"], l["slot"], l["time"], l["title"],
                l["goal_code"] or "", "повторение" if l["kind"] == "review" else "новый материал", l["week"]]
        for j, v in enumerate(vals, start=1):
            c = wl.cell(row=i, column=j, value=v); c.font = FA(); c.border = border
            if j == 3: c.number_format = "DD.MM.YYYY"
    for col, w in zip("ABCDEFGHIJ", (22, 8, 12, 14, 7, 8, 36, 10, 18, 8)): wl.column_dimensions[col].width = w
    wl.freeze_panes = "A2"; wl.auto_filter.ref = f"A1:J{max(2, len(data['lessons']) + 1)}"

    # 3. Часы повторения по темам (формулы по листу «Занятия») + сравнение с базовым планом
    wh = wb.create_sheet("Часы повторения")
    wh["A1"] = "Часы повторения по темам и неделям"; wh["A1"].font = FA(bold=True, size=14)
    header(wh, 3, ["Код цели", "Тема", 1, 2, 3, 4, "Стало (часов)", "Было (базовый план)", "Изменение"])
    base = {"5.1.1.1": 2, "5.1.2.16": 1, "5.1.2.20": 2, "5.2.1.3": 1}
    present = {l["goal_code"] for l in data["lessons"] if l["kind"] == "review" and l["goal_code"]
               and (teacher_id is None or l["teacher_id"] == teacher_id)}
    def _key(c):
        try:
            return [int(x) for x in c.split(".")]
        except ValueError:
            return [10 ** 6]
    codes = sorted(set(base) | present, key=lambda c: (_key(c), c))
    first, last = 4, 4 + len(codes) - 1
    tot = last + 1
    for r, code in enumerate(codes, start=4):
        wh.cell(row=r, column=1, value=code).font = FA()
        wh.cell(row=r, column=2, value=tt.get(code, code)).font = FA()
        for k in range(4):
            col = "CDEF"[k]
            wh.cell(row=r, column=3 + k, value=f'=COUNTIFS(Занятия!$H$2:$H$500,$A{r},Занятия!$I$2:$I$500,"повторение",Занятия!$J$2:$J$500,{col}$3)')
        wh.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
        c = wh.cell(row=r, column=8, value=base.get(code, 0) * len(scope)); c.font = FA(color="0000FF")
        wh.cell(row=r, column=9, value=f"=G{r}-H{r}")
        for col in range(1, 10):
            cc = wh.cell(row=r, column=col); cc.border = border
            if col >= 3: cc.alignment = Alignment(horizontal="center"); cc.font = FA(bold=(col == 7), color="0000FF" if col == 8 else "000000")
        wh.cell(row=r, column=9).number_format = "+0;-0;0"
    wh[f"A{tot}"] = "Итого"; wh[f"A{tot}"].font = FA(bold=True)
    for col in "CDEFGHI":
        c = wh[f"{col}{tot}"]; c.value = f"=SUM({col}{first}:{col}{last})"; c.font = FA(bold=True); c.fill = soft; c.alignment = Alignment(horizontal="center"); c.border = border
    wh[f"I{tot}"].number_format = "+0;-0;0"
    wh[f"A{tot + 2}"] = f"Было = базовый план (2/1/2/1 ч) × число учителей в выгрузке ({len(scope)}); у тем вне базового плана «было» = 0. Источник базового плана: data/goals.csv."; wh[f"A{tot + 2}"].font = FA(size=9, color="6F6A7E")
    for col, w in zip("ABCDEFGHI", (12, 36, 9, 9, 9, 9, 16, 20, 12)): wh.column_dimensions[col].width = w

    # 4. История изменений
    wc = wb.create_sheet("История изменений")
    header(wc, 1, ["№", "Когда", "Учитель", "Убрано (тема)", "Убрано (дата, время)", "Добавлено (тема)", "Добавлено (дата, время)", "Причина"])
    for i, h in enumerate(reversed(data["changes"]), start=2):
        local = datetime.fromisoformat(h["changed_at"]).astimezone(LOCAL_TZ).strftime("%d.%m.%Y %H:%M")
        when = lambda d, t: f"{date.fromisoformat(d).strftime('%d.%m.%Y')} {t}" if d else "—"
        vals = [i - 1, local, h["teacher"], h["from_title"] or "—", when(h["removed_date"], h["removed_time"]),
                h["to_title"] or "—", when(h["added_date"], h["added_time"]), h["reason"] or ""]
        for j, v in enumerate(vals, start=1):
            c = wc.cell(row=i, column=j, value=v); c.font = FA(); c.border = border; c.alignment = Alignment(wrap_text=True, vertical="top")
    if not data["changes"]:
        wc["A2"] = "Изменений пока нет: график равен базовому плану."; wc["A2"].font = FA(color="6F6A7E")
    for col, w in zip("ABCDEFGH", (5, 18, 22, 30, 22, 30, 22, 60)): wc.column_dimensions[col].width = w
    wc.freeze_panes = "A2"

    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()
