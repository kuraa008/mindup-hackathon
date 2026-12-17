"""Годовой график учителей математики (раздел «График» в дашборде).

Учителя, классы, расписание и каникулы — условные (синтетические), как и календарь в schedule.py.
Темы — только существующие коды целей из goals (по 20 на класс), часы повторения 5 класса — из плана
часов (analytics.hours_plan, колонка «после переноса»). Новых чисел и кодов целей не придумываем.
Если задан DATABASE_URL, график берётся из таблиц Neon (school_teachers, school_classes, teacher_classes, year_lessons),
которые заполняет school_year.py из этих же правил. Без базы — считается на лету, детерминированно.
"""
from datetime import date, timedelta

YEAR_LABEL = "2026/2027"
YEAR_START = date(2026, 9, 1)
YEAR_END = date(2027, 5, 25)
FINAL_REVIEW_FROM = date(2027, 5, 12)   # последние две недели — итоговое повторение за год
LESSONS_PER_WEEK = 5                    # математика 5–11 класс: 5 уроков в неделю (условно)
SUBJECT = "Математика"
SLOT_TIMES = {1: "08:30", 2: "09:25", 3: "10:20", 4: "11:15", 5: "12:10", 6: "13:05"}
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
KINDS = {"study": "Изучение темы", "review": "Повторение по плану часов", "final": "Итоговое повторение за год"}
NOTE = ("Учителя, классы, расписание и каникулы условные (синтетические). Темы — коды целей из данных, "
        "часы повторения 5 класса — из плана часов после переноса.")

# каникулы и праздничные дни (условно)
BREAKS = [
    (date(2026, 10, 26), date(2026, 11, 1), "Осенние каникулы"),
    (date(2026, 12, 16), date(2026, 12, 16), "День Независимости"),
    (date(2026, 12, 29), date(2027, 1, 7), "Зимние каникулы"),
    (date(2027, 3, 8), date(2027, 3, 8), "8 Марта"),
    (date(2027, 3, 19), date(2027, 3, 29), "Весенние каникулы"),
    (date(2027, 5, 1), date(2027, 5, 1), "Праздник единства народа Казахстана"),
    (date(2027, 5, 7), date(2027, 5, 7), "День защитника Отечества"),
    (date(2027, 5, 9), date(2027, 5, 9), "День Победы"),
]

# id, имя (условное), классы. Первые четверо — те же учителя, что в календаре schedule.py.
TEACHERS = [
    (1, "Айгерим Сериккызы", ["5A", "6A"]),
    (2, "Данияр Касымов", ["5B", "6B"]),
    (3, "Мадина Тулегенова", ["5V", "6V"]),
    (4, "Ерлан Абдрахманов", ["5G", "6G"]),
    (5, "Гульнара Жумабаева", ["7A", "7B"]),
    (6, "Нурлан Сагындыков", ["7V", "7G"]),
    (7, "Асель Нурпеисова", ["8A", "8B"]),
    (8, "Бауыржан Ермеков", ["8V", "8G"]),
    (9, "Жанар Есенова", ["9A", "9B"]),
    (10, "Арман Тлеубаев", ["9V", "9G"]),
    (11, "Салтанат Омарова", ["10A", "10B"]),
    (12, "Тимур Ахметов", ["10V"]),
    (13, "Лаура Бекова", ["10G"]),
    (14, "Ринат Исмаилов", ["11A", "11B"]),
    (15, "Динара Каримова", ["11V"]),
    (16, "Ержан Муратов", ["11G"]),
]


def grade_of(cls: str) -> str:
    return "".join(ch for ch in cls if ch.isdigit())


def is_break(d: date):
    for a, b, label in BREAKS:
        if a <= d <= b:
            return label
    return None


def school_days():
    d = YEAR_START
    while d <= YEAR_END:
        if d.weekday() < 5 and not is_break(d):
            yield d
        d += timedelta(days=1)


def months():
    out, y, m = [], YEAR_START.year, YEAR_START.month
    while (y, m) <= (YEAR_END.year, YEAR_END.month):
        out.append({"key": f"{y}-{m:02d}", "label": f"{MONTHS[m - 1]} {y}", "name": MONTHS[m - 1]})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def teachers_list():
    return [teacher_info(t, n, cls) for t, n, cls in TEACHERS]


def _slots(tid: int, k: int):
    """Урок класса k учителя tid: в какие дни недели и каким по счёту.
    5 уроков в неделю — по одному каждый будний день; у разных классов одного учителя уроки не совпадают."""
    return {wd: ((tid + wd + 2 * k) % 6) + 1 for wd in range(5)}


def _spread(n: int, k: int):
    """n уроков поровну на k тем, остаток — первым темам."""
    base, rest = divmod(n, k) if k else (0, 0)
    return [base + (1 if i < rest else 0) for i in range(k)]


def class_lessons(tid: int, k: int, cls: str, goals: list, review_after: dict, days=None):
    """Все уроки класса cls (k-й класс учителя tid) за год: [(дата, номер урока, код цели или None, вид)]."""
    gr, slots = grade_of(cls), _slots(tid, k)
    days = days if days is not None else list(school_days())
    codes = sorted((g["goal_code"] for g in goals if g["goal_code"].split(".")[0] == gr),
                   key=lambda c: [int(x) for x in c.split(".")])
    mine = [(d, slots[d.weekday()]) for d in days]          # все уроки класса за год
    study = [x for x in mine if x[0] < FINAL_REVIEW_FROM]
    final = [x for x in mine if x[0] >= FINAL_REVIEW_FROM]
    # повторение по плану часов (есть только у тем 5 класса): после изучения всех тем, перед итоговым повторением
    rev = [(c, int(review_after.get(c) or 0)) for c in codes if review_after.get(c)]
    need = min(sum(n for _, n in rev), len(study))
    rev_codes = [c for c, n in rev for _ in range(n)][:need]
    learn = study[:len(study) - need]
    out = [(d, s, code, "study") for (d, s), code in
           zip(learn, [c for c, n in zip(codes, _spread(len(learn), len(codes))) for _ in range(n)])]
    out += [(d, s, code, "review") for (d, s), code in zip(study[len(learn):], rev_codes)]
    out += [(d, s, None, "final") for d, s in final]
    out.sort(key=lambda x: (x[0], x[1]))
    return out


def all_lessons(goals: list, review_after: dict):
    """Весь годовой график всех учителей: [(teacher_id, класс, дата, номер урока, код цели, вид)] — для загрузки в базу."""
    days = list(school_days())
    return [(tid, cls, d, s, code, kind) for tid, _n, classes in TEACHERS for k, cls in enumerate(classes)
            for d, s, code, kind in class_lessons(tid, k, cls, goals, review_after, days)]


def teacher_info(tid: int, name: str, classes: list):
    return {"id": tid, "name": name, "classes": classes, "grades": sorted({grade_of(c) for c in classes}, key=int),
            "subject": SUBJECT, "lessons_per_week": LESSONS_PER_WEEK * len(classes)}


def assemble(tid: int, name: str, classes: list, lessons_by_class: dict, titles: dict):
    """Ответ /api/year/schedule из уроков по классам: {класс: [(дата, номер урока, код, вид)]}."""
    lessons, summary = [], []
    for cls in classes:
        out = lessons_by_class.get(cls, [])
        per_month, per_topic = {}, {}
        for d, s, code, kind in out:
            mk = f"{d.year}-{d.month:02d}"
            per_month[mk] = per_month.get(mk, 0) + 1
            lessons.append([d.isoformat(), s, cls, code, kind])
            if code:
                p = per_topic.setdefault(code, {"goal_code": code, "title": titles.get(code, ""), "study": 0, "review": 0,
                                                "first": d.isoformat(), "last": d.isoformat()})
                p[kind] += 1
                p["last"] = d.isoformat()
        summary.append({"class": cls, "grade": grade_of(cls), "subject": SUBJECT, "months": per_month, "total": len(out),
                        "study": sum(1 for x in out if x[3] == "study"), "review": sum(1 for x in out if x[3] == "review"),
                        "final": sum(1 for x in out if x[3] == "final"), "topics": list(per_topic.values())})
    lessons.sort(key=lambda x: (x[0], x[1]))
    used = {x[3] for x in lessons if x[3]}
    return {"year": YEAR_LABEL, "start": YEAR_START.isoformat(), "end": YEAR_END.isoformat(), "note": NOTE,
            "teacher": teacher_info(tid, name, classes), "months": months(),
            "breaks": [{"start": a.isoformat(), "end": b.isoformat(), "label": label} for a, b, label in BREAKS],
            "slot_times": SLOT_TIMES, "kinds": KINDS, "titles": {c: titles.get(c, "") for c in sorted(used)},
            "classes": summary, "lesson_fields": ["date", "slot", "class", "goal_code", "kind"], "lessons": lessons}


def year_schedule(teacher_id: int, goals: list, review_after: dict):
    """Без базы: считает график на лету. goals: [{goal_code, title}]; review_after: {код: часов повторения после переноса}."""
    t = next((x for x in TEACHERS if x[0] == teacher_id), None)
    if not t:
        return None
    tid, name, classes = t
    days = list(school_days())
    by_class = {cls: class_lessons(tid, k, cls, goals, review_after, days) for k, cls in enumerate(classes)}
    return assemble(tid, name, classes, by_class, {g["goal_code"]: g["title"] for g in goals})


# ---------------------------------------------------------------- из базы (Neon), таблицы создаёт school_year.py
def db_teachers(conn):
    rows = conn.execute("""SELECT t.id, t.name, coalesce(array_agg(tc.class_name ORDER BY tc.position)
                               FILTER (WHERE tc.class_name IS NOT NULL), '{}')
                           FROM school_teachers t LEFT JOIN teacher_classes tc ON tc.teacher_id = t.id
                           GROUP BY t.id ORDER BY t.id""").fetchall()
    return [teacher_info(r[0], r[1], list(r[2])) for r in rows]


def db_schedule(conn, teacher_id: int):
    t = next((x for x in db_teachers(conn) if x["id"] == teacher_id), None)
    if not t:
        return None
    by_class = {}
    for cls, d, s, code, kind in conn.execute(
            "SELECT class_name, lesson_date, slot, goal_code, kind FROM year_lessons WHERE teacher_id = %s ORDER BY lesson_date, slot",
            (teacher_id,)):
        by_class.setdefault(cls, []).append((d, s, code, kind))
    titles = dict(conn.execute("SELECT goal_code, title FROM goals").fetchall())
    return assemble(t["id"], t["name"], t["classes"], by_class, titles)
