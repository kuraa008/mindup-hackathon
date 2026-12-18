"""Регрессионные тесты бэкенда (CSV-режим, без боевой базы).
Запуск:  backend\\.venv\\Scripts\\python.exe backend\\tests\\test_backend.py
или:     python -m pytest backend\\tests   (если установлен pytest)
"""
import itertools
import json
import math
import os
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = ""          # ВАЖНО: до импорта main — только CSV, никакой боевой базы
os.environ["ANTHROPIC_API_KEY"] = ""     # ни один тест не должен вызывать ИИ
BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import analytics          # noqa: E402
import builder            # noqa: E402
import main               # noqa: E402
import schedule as sched  # noqa: E402
import yearplan           # noqa: E402
from fastapi import HTTPException  # noqa: E402

HARD = "5.1.2.16"


def _raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"ожидалось {exc.__name__}")


# ---------------------------------------------------------------- 1. демо-история
def test_goals_140_and_hardest():
    g = main.goals()
    assert len(g) == 140, len(g)
    hardest = [x for x in g if x["is_hardest"]]
    assert [x["goal_code"] for x in hardest] == [HARD], hardest
    assert abs(hardest[0]["mastery_share"] - 0.256) < 0.002
    assert min(x["mastery_share"] for x in g) == hardest[0]["mastery_share"]


def test_recommendation_story():
    r = main.recommend_hours()
    assert r["from"] == "5.1.1.1" and r["to"] == HARD and r["hours"] == 1, r
    assert sum(r["before"].values()) == sum(r["after"].values()) == 6
    assert r["after"]["5.1.1.1"] == r["before"]["5.1.1.1"] - 1
    assert r["after"][HARD] == r["before"][HARD] + 1
    assert min(r["after"].values()) >= 1


def test_edition_comparison_hard_topic():
    c = main.compare(HARD)
    s = c["summary"]
    diff = round(s["B"]["mean_gain"] - s["A"]["mean_gain"], 1)
    assert abs(diff - 10.4) < 0.2, diff
    row = next(r for r in main.analysis()["matrix"] if r["goal_code"] == HARD)
    assert row["better"] == "B", row
    assert row["ci_low"] is not None and (row["ci_low"] > 0 or row["ci_high"] < 0), (row["ci_low"], row["ci_high"])
    assert row["significant"] is True


# ---------------------------------------------------------------- 2. статистика
def test_matrix_ci_consistency():
    mx = main.analysis()["matrix"]
    assert len(mx) == 140
    bad = []
    for r in mx:
        if r.get("ci_low") is None:
            assert r["better"] is None, r["goal_code"]
            continue
        # ci_high == -0.0 значит «крошечное отрицательное, округлённое до нуля»: 0 не накрывает
        includes0 = (r["ci_low"] < 0 or math.copysign(1, r["ci_low"]) < 0 and r["ci_low"] == 0) and (r["ci_high"] > 0 or (r["ci_high"] == 0 and math.copysign(1, r["ci_high"]) > 0))
        if r["ci_low"] == 0 and math.copysign(1, r["ci_low"]) > 0:
            includes0 = False
        if includes0 and r["better"] is not None:
            bad.append((r["goal_code"], r["ci_low"], r["ci_high"], r["better"]))
        if r["better"] is not None:
            assert r["significant"], r["goal_code"]
    assert not bad, bad


def test_matrix_class_coincidence_note():
    mx = main.analysis()["matrix"]
    with_data = [r for r in mx if "A" in r]
    assert with_data
    # в демо-данных классы 1 к 1 совпадают с изданием: у каждой строки с данными должна быть пометка
    missing = [r["goal_code"] for r in with_data if "совпадает с классом" not in r["note"]]
    assert not missing, missing[:10]


# ---------------------------------------------------------------- 3. builder.distribute
def _shares(n, seed=1):
    import random
    rnd = random.Random(seed)
    return {f"5.1.{i}": round(rnd.random(), 3) for i in range(n)}


def test_distribute_sum_min_and_order():
    for n, yh in [(1, 1), (5, 5), (5, 40), (12, 100), (30, 170), (60, 61)]:
        for seed in range(5):
            sh = _shares(n, seed)
            h = builder.distribute(list(sh), yh, sh)
            assert sum(h.values()) == yh, (n, yh)
            assert all(v >= 1 for v in h.values())
            for a in sh:
                for b in sh:
                    if sh[a] < sh[b] - 1e-9:   # a сложнее b
                        assert h[a] >= h[b] - 1, (a, b, h[a], h[b], sh[a], sh[b])


def test_distribute_missing_share_and_errors():
    h = builder.distribute(["a", "b", "c"], 10, {"a": 0.1, "b": None, "c": 0.9})
    assert sum(h.values()) == 10 and min(h.values()) >= 1
    _raises(builder.BuildError, builder.distribute, ["a", "b", "c"], 2, {"a": .1, "b": .2, "c": .3})
    _raises(builder.BuildError, builder.distribute, [], 5, {})


# ---------------------------------------------------------------- 4. schedule.set_plan (поддельное соединение)
class _Cur:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)


class FakeConn:
    def __init__(self):
        self.L = []
        self.id = itertools.count(1)
        self.writes = 0
        for tid, _name, cls, slot in sched.TEACHERS:
            for w, items in enumerate(sched.BASE_WEEKS):
                mon = sched.MONTH_START + timedelta(days=7 * w)
                for off, g in items:
                    self.L.append(dict(id=next(self.id), teacher_id=tid, lesson_date=mon + timedelta(days=off), slot=slot,
                                       class_name=cls, goal_code=g, kind="review" if g else "study"))

    def execute(self, q, p=()):
        if "GROUP BY" in q:
            c = {}
            for l in self.L:
                if l["teacher_id"] == p[0] and l["kind"] == "review":
                    c[l["goal_code"]] = c.get(l["goal_code"], 0) + 1
            return _Cur([{"goal_code": g, "n": n} for g, n in c.items()])
        if q.startswith("SELECT * FROM lessons"):
            r = [l for l in self.L if l["teacher_id"] == p[0] and l["kind"] == "review" and l["goal_code"] == p[1]]
            r.sort(key=lambda l: (l["lesson_date"], l["slot"]), reverse=True)
            return _Cur(r[:1])
        if q.startswith("SELECT lesson_date"):
            return _Cur([l for l in self.L if l["teacher_id"] == p[0] and l["slot"] == p[1]])
        self.writes += 1
        if q.startswith("DELETE"):
            self.L = [l for l in self.L if l["id"] != p[0]]
            return _Cur([])
        if q.startswith("INSERT INTO lessons"):
            n = next(self.id)
            self.L.append(dict(id=n, teacher_id=p[0], lesson_date=p[1], slot=p[2], class_name=p[3], goal_code=p[4], kind="review"))
            return _Cur([{"id": n}])
        return _Cur([])

    def reviews(self, tid):
        c = {}
        for l in self.L:
            if l["teacher_id"] == tid and l["kind"] == "review":
                c[l["goal_code"]] = c.get(l["goal_code"], 0) + 1
        return c


_TT = {g: g for g in ["5.1.1.1", "5.1.2.16", "5.1.2.20", "5.2.1.3", "11.2.1.3"]}


def _set_plan(hours):
    orig_t, orig_ts = sched.titles, sched.teachers
    sched.titles = lambda c: _TT
    sched.teachers = lambda c: [dict(id=t[0], name=t[1], class_name=t[2], slot=t[3]) for t in sched.TEACHERS]
    c = FakeConn()
    try:
        return c, sched.set_plan(c, hours)
    except Exception as e:
        e.conn = c
        raise
    finally:
        sched.titles, sched.teachers = orig_t, orig_ts


def test_set_plan_valid_move():
    c, res = _set_plan({"5.1.1.1": 1, "5.1.2.16": 2})
    assert len(res) == 4 and all(r["applied"] == 1 for r in res)
    for tid in range(1, 5):
        r = c.reviews(tid)
        assert sum(r.values()) == 6 and r["5.1.1.1"] == 1 and r["5.1.2.16"] == 2, r


def test_set_plan_total_must_stay():
    e = _raises(sched.ScheduleError, _set_plan, {"5.1.2.16": 12})
    assert e.conn.writes == 0, "ничего не должно писаться при ошибке"


def test_set_plan_min_keep():
    e = _raises(sched.ScheduleError, _set_plan, {"5.1.1.1": 0, "5.1.2.20": 4})
    assert e.conn.writes == 0


def test_set_plan_grade5_only_and_unknown_and_range():
    e = _raises(sched.ScheduleError, _set_plan, {"11.2.1.3": 1})
    assert e.conn.writes == 0
    _raises(sched.ScheduleError, _set_plan, {"9.9.9.9": 1})
    _raises(sched.ScheduleError, _set_plan, {"5.1.1.1": 13})
    _raises(sched.ScheduleError, _set_plan, {"5.1.1.1": -1})


# ---------------------------------------------------------------- 5. _shrink_schedule
def test_shrink_schedule_big():
    big = {"month": "Февраль 2027", "rows": [{"date": f"2027-02-{i % 28 + 1:02d}", "teacher": "Айгерим Сериккызы",
                                               "title": "Сравнение обыкновенных дробей " * 2, "goal": "5.1.2.16", "i": i}
                                              for i in range(3000)]}
    out = main._shrink_schedule(big)
    s = json.dumps(out, ensure_ascii=False)
    assert len(s) <= 4100, len(s)
    assert json.loads(s) == out
    assert out.get("truncated") is True and out["total_rows"] == 3000 and 0 < len(out["rows"]) < 3000


def test_shrink_schedule_small_and_no_list():
    small = {"rows": [1, 2, 3]}
    assert main._shrink_schedule(small) == small
    out = main._shrink_schedule({"text": "я" * 20000})   # нет списков
    s = json.dumps(out, ensure_ascii=False)
    assert len(s) <= 4200 and json.loads(s) == out


# ---------------------------------------------------------------- 6. rate limiter
def test_rate_limiter_direct():
    ip = "test-ip-direct"
    limit, window = main.RATE_LIMITS["explain"]
    t = 1000.0
    for i in range(limit):
        assert main.rate_limited(ip, "explain", now=t + i) is False, i
    assert main.rate_limited(ip, "explain", now=t + limit) is True
    assert main.rate_limited("other-ip", "explain", now=t) is False       # другой IP не задет
    assert main.rate_limited(ip, "explain", now=t + window + limit + 1) is False   # окно прошло


# ---------------------------------------------------------------- 7. годовой график без базы
def _year(tid=1):
    df, g = main.load_data()
    return yearplan.year_schedule(tid, g[["goal_code", "title"]].to_dict("records"), analytics.hours_plan(df, g)["after"])


def test_year_schedule_teacher1_rules():
    from datetime import date
    res = _year(1)
    assert res, "учитель 1 должен существовать"
    seen, n = set(), 0
    for l in res["lessons"]:
        f = dict(zip(res["lesson_fields"], l)) if isinstance(l, (list, tuple)) else l
        d = date.fromisoformat(f["date"]) if isinstance(f["date"], str) else f["date"]
        assert d.weekday() < 5, f"урок в выходной {d}"
        assert yearplan.is_break(d) is None, f"урок на каникулах {d}"
        assert yearplan.YEAR_START <= d <= yearplan.YEAR_END
        key = (d, f["slot"])
        assert key not in seen, f"два урока учителя в {key}"
        seen.add(key)
        n += 1
    assert n > 100, n


def test_year_schedule_all_teachers_no_clash():
    for tid, *_ in yearplan.TEACHERS:
        res = _year(tid)
        keys = [(l["date"] if isinstance(l, dict) else l[0], l["slot"] if isinstance(l, dict) else l[1]) for l in res["lessons"]]
        assert len(keys) == len(set(keys)), f"teacher {tid}"


# ---------------------------------------------------------------- 8. 404
def test_404_direct():
    e = _raises(HTTPException, main.year_schedule, 99999)
    assert e.status_code == 404
    e = _raises(HTTPException, main.compare, "no.such.goal")
    assert e.status_code == 404


# ---------------------------------------------------------------- HTTP через локальный uvicorn
def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _req(url, data=None):
    rq = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(rq, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_404_and_429():
    port = _free_port()
    env = dict(os.environ, DATABASE_URL="", ANTHROPIC_API_KEY="")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
                         cwd=str(BACKEND), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                if _req(base + "/")[0] == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            raise AssertionError("сервер не поднялся")
        assert _req(base + "/api/year/schedule?teacher_id=424242")[0] == 404
        assert _req(base + "/api/compare?goal=nope")[0] == 404
        assert _req(base + "/api/year/schedule?teacher_id=1")[0] == 200
        body = json.dumps({"mode": "compare", "picks": []}).encode()
        codes = [_req(base + "/api/explain", body)[0] for _ in range(main.RATE_LIMITS["explain"][0] + 3)]
        assert 429 not in codes[:20], codes
        assert codes[-1] == 429 and codes[20] == 429, codes
        assert all(c in (400, 503) for c in codes[:20]), codes   # ИИ не вызывался
    finally:
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()


# ---------------------------------------------------------------- раннер
def _run():
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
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


def test_staff_name_and_class_labels():
    import staff
    assert staff.clean_name("  Асель   Нурланова ") == "Асель Нурланова"
    assert staff.clean_name("Әсел Құрманова-Ли") == "Әсел Құрманова-Ли"
    for bad in ["", "А", "X1", "<script>", "a" * 61]:
        try:
            staff.clean_name(bad)
            assert False, bad
        except staff.StaffError:
            pass
    assert [staff.ru(c) for c in ["5A", "6B", "10V", "11G"]] == ["5А", "6Б", "10В", "11Г"]
