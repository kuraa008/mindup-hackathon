"""
Расчёты для кейса 02 «Data-Driven Curriculum».

Три минимума из кейса = три функции = три эндпоинта из docs/api-contract.md:

    goal_mastery(df, goals)            -> GET /api/goals
    compare_editions(df, "5.1.2.16")   -> GET /api/compare?goal=5.1.2.16
    hours_plan(df, goals)              -> GET /api/plan

Функции возвращают обычные list/dict ровно с полями из контракта
плюс несколько дополнительных полей (их можно не использовать, они ничего не ломают).

Запуск из консоли печатает сводку и сохраняет готовые JSON-ответы в data/output/:
    python data/analytics.py
"""

import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent

MASTERY_THRESHOLD = 60   # порог освоения: итоговый балл >= 60 из 100
SMALL_SAMPLE = 15        # выборка меньше 15 учеников считается малой
MAX_PRE_DIFF = 5         # классы сопоставимы, если средние входные баллы отличаются не больше чем на 5
MIN_REVIEW_HOURS = 1     # у темы-донора после переноса должен остаться хотя бы 1 час повторения
FOCUS_GOAL = "5.1.2.16"  # сравнение обыкновенных дробей


def load(data_dir: Path = HERE):
    """Читает CSV один раз (при старте сервера) и добавляет колонки gain и mastered."""
    df = pd.read_csv(data_dir / "synthetic_math5.csv", dtype={"goal_code": str})
    goals = pd.read_csv(data_dir / "goals.csv", dtype={"goal_code": str})
    df["gain"] = df["post_score"] - df["pre_score"]
    df["mastered"] = df["post_score"] >= MASTERY_THRESHOLD
    return df, goals


def _r(x, nd=1):
    return round(float(x), nd)


# ---------------------------------------------------------------------------
# 1. GET /api/goals — доля освоивших порог по каждой цели + размер выборки
# ---------------------------------------------------------------------------
def goal_mastery(df: pd.DataFrame, goals: pd.DataFrame) -> list:
    titles = goals.set_index("goal_code")["title"].to_dict()
    items = []
    for code, g in df.groupby("goal_code", sort=True):
        by_class = [{
            "class": cls, "language": lang, "edition": ed,
            "n": int(len(c)),
            "mastery_share": _r(c["mastered"].mean(), 3),
            "small_sample": bool(len(c) < SMALL_SAMPLE),
        } for (cls, lang, ed), c in g.groupby(["class", "language", "edition"])]
        items.append({
            # поля из контракта
            "goal_code": code,
            "title": titles.get(code, ""),
            "n": int(len(g)),
            "mastery_share": _r(g["mastered"].mean(), 3),
            "small_sample": bool(len(g) < SMALL_SAMPLE),
            # дополнительно
            "mastered": int(g["mastered"].sum()),
            "mean_pre": _r(g["pre_score"].mean()),
            "mean_post": _r(g["post_score"].mean()),
            "mean_gain": _r(g["gain"].mean()),
            "by_class": by_class,
        })
    hardest = min(items, key=lambda x: x["mastery_share"])["goal_code"]
    for it in items:
        it["is_hardest"] = it["goal_code"] == hardest
    return items


# ---------------------------------------------------------------------------
# 2. GET /api/compare?goal=... — прирост по двум изданиям в сопоставимых классах
# ---------------------------------------------------------------------------
def _side(c: pd.DataFrame) -> dict:
    n = len(c)
    hours = c.groupby("class")["hours"].first()            # фактические часы по классам
    mean_hours = float((hours * c.groupby("class").size()).sum() / n)
    return {
        # поля из контракта
        "classes": sorted(c["class"].unique().tolist()),
        "n": int(n),
        "hours": int(round(mean_hours)) if mean_hours == int(mean_hours) else _r(mean_hours),
        "mean_gain": _r(c["gain"].mean()),
        "small_sample": bool(n < SMALL_SAMPLE),
        # дополнительно
        "mean_pre": _r(c["pre_score"].mean()),
        "mean_post": _r(c["post_score"].mean()),
        "mastery_share": _r(c["mastered"].mean(), 3),
        "gain_per_hour": _r(c["gain"].mean() / mean_hours, 2),
    }


def compare_editions(df: pd.DataFrame, goal_code: str = FOCUS_GOAL, max_pre_diff: float = MAX_PRE_DIFF) -> dict:
    g = df[df["goal_code"] == goal_code]
    if g.empty:
        return {"goal_code": goal_code, "pairs": [], "error": "нет данных по этой цели"}

    all_pairs = []
    # Сравниваем издания только внутри одного языка обучения.
    for lang, gl in g.groupby("language", sort=False):
        if set(gl["edition"]) != {"A", "B"}:
            continue
        a, b = _side(gl[gl["edition"] == "A"]), _side(gl[gl["edition"] == "B"])
        pre_diff = abs(a["mean_pre"] - b["mean_pre"])
        small = a["small_sample"] or b["small_sample"]
        comparable = pre_diff <= max_pre_diff
        notes = []
        if small:
            notes.append("малая выборка — вывод предварительный")
        if not comparable:
            notes.append(f"входные баллы отличаются на {pre_diff:.1f} — классы несопоставимы")
        all_pairs.append({
            "language": lang, "A": a, "B": b,
            "pre_diff": _r(pre_diff),
            "comparable": bool(comparable),
            "small_sample": bool(small),
            "gain_diff_B_minus_A": _r(b["mean_gain"] - a["mean_gain"]),
            "note": "; ".join(notes),
        })

    pairs = [p for p in all_pairs if p["comparable"]]   # в ответ идут только сопоставимые пары

    def pooled(ed):
        sides = [p[ed] for p in pairs]
        n = sum(s["n"] for s in sides)
        if not n:
            return None
        w = lambda key: _r(sum(s[key] * s["n"] for s in sides) / n, 3 if key == "mastery_share" else 1)
        return {"n": n, "mean_gain": w("mean_gain"), "hours": w("hours"), "mastery_share": w("mastery_share")}

    summary = {"A": pooled("A"), "B": pooled("B")}
    conclusion = ""
    if summary["A"] and summary["B"]:
        diff = summary["B"]["mean_gain"] - summary["A"]["mean_gain"]
        better, worse = ("B", "A") if diff > 0 else ("A", "B")
        solid = sum(not p["small_sample"] for p in pairs)
        conclusion = (
            f"В сопоставимых классах издание {better} даёт прирост больше на {abs(diff):.1f} балла "
            f"({better}: +{summary[better]['mean_gain']}, {worse}: +{summary[worse]['mean_gain']}) "
            f"при близких часах ({summary['A']['hours']} ч и {summary['B']['hours']} ч). "
            f"Пар без малой выборки: {solid} из {len(pairs)}."
        )
    return {
        "goal_code": goal_code,
        "pairs": pairs,
        # дополнительно
        "excluded_pairs": [p for p in all_pairs if not p["comparable"]],
        "max_pre_diff": max_pre_diff,
        "summary": summary,
        "conclusion": conclusion,
    }


# ---------------------------------------------------------------------------
# 3. GET /api/plan — план часов повторения до и после (перенос 1 часа)
# ---------------------------------------------------------------------------
def hours_plan(df: pd.DataFrame, goals: pd.DataFrame, move_hours: int = 1) -> dict:
    m = {g["goal_code"]: g for g in goal_mastery(df, goals)}
    before = {r.goal_code: int(r.review_hours_plan) for r in goals.itertuples()}
    total = sum(before.values())

    # Правило из контракта: забираем у цели с наибольшей долей освоивших, отдаём цели с наименьшей.
    to = min(m, key=lambda c: m[c]["mastery_share"])
    donors = [c for c in m if c != to and before[c] - move_hours >= MIN_REVIEW_HOURS]
    frm = max(donors, key=lambda c: m[c]["mastery_share"])

    after = dict(before)
    after[frm] -= move_hours
    after[to] += move_hours
    assert sum(after.values()) == total  # общее число часов не меняется

    # Грубая оценка эффекта: средний прирост на 1 час изучения темы (линейное допущение).
    g_to = df[df["goal_code"] == to]
    gain_per_hour = g_to["gain"].mean() / g_to["hours"].mean()

    t, f = m[to], m[frm]
    reason = (
        f"Переносим {move_hours} ч повторения с темы {frm} «{f['title']}» на {to} «{t['title']}». "
        f"Порог освоения ({MASTERY_THRESHOLD} баллов) на {frm} достигли {f['mastery_share']:.0%} учеников (n={f['n']}), "
        f"а на {to} — только {t['mastery_share']:.0%} (n={t['n']}). "
        f"На {frm} остаётся {after[frm]} ч повторения. "
        f"По данным, 1 час работы над {to} в среднем даёт около +{gain_per_hour:.1f} балла, "
        f"поэтому дополнительный час — это ориентировочно +{gain_per_hour * move_hours:.1f} балла. "
        f"Общий объём повторения не меняется: {total} ч."
    )
    return {
        # поля из контракта
        "before": before,
        "after": after,
        "moved": {"from": frm, "to": to, "hours": move_hours},
        "reason": reason,
        # дополнительно (для таблицы и для ИИ-текста)
        "total_hours": total,
        "rows": [{"goal_code": c, "title": m[c]["title"], "mastery_share": m[c]["mastery_share"],
                  "n": m[c]["n"], "before": before[c], "after": after[c]} for c in before],
        "evidence": {
            "from_mastery_share": f["mastery_share"], "to_mastery_share": t["mastery_share"],
            "from_n": f["n"], "to_n": t["n"],
            "to_gain_per_hour": _r(gain_per_hour, 2),
            "expected_extra_gain": _r(gain_per_hour * move_hours, 1),
        },
    }


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")

    df, goals = load()
    out = HERE / "output"
    out.mkdir(exist_ok=True)

    res_goals = goal_mastery(df, goals)
    res_cmp = compare_editions(df, FOCUS_GOAL)
    res_plan = hours_plan(df, goals)

    for name, data in [("goals.json", res_goals), (f"compare_{FOCUS_GOAL}.json", res_cmp), ("plan.json", res_plan)]:
        (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== 1. Освоение по целям (порог {MASTERY_THRESHOLD}) ===")
    for g in res_goals:
        mark = "  <- самая трудная" if g["is_hardest"] else ""
        print(f"{g['goal_code']:9} {g['title']:30} n={g['n']:3}  освоили {g['mastery_share']:.0%}  "
              f"прирост +{g['mean_gain']}{mark}")

    print(f"\n=== 2. Сравнение изданий по {FOCUS_GOAL} ===")
    for p in res_cmp["pairs"] + res_cmp["excluded_pairs"]:
        a, b = p["A"], p["B"]
        flag = "  [МАЛАЯ ВЫБОРКА]" if p["small_sample"] else ""
        print(f"[{p['language']}] {a['classes']}(A, n={a['n']}, {a['hours']} ч, вход {a['mean_pre']}, +{a['mean_gain']})  vs  "
              f"{b['classes']}(B, n={b['n']}, {b['hours']} ч, вход {b['mean_pre']}, +{b['mean_gain']})  "
              f"B−A = {p['gain_diff_B_minus_A']:+}, сопоставимы: {p['comparable']}{flag}")
    print(res_cmp["conclusion"])

    print("\n=== 3. План часов повторения ===")
    for r in res_plan["rows"]:
        ch = r["after"] - r["before"]
        print(f"{r['goal_code']:9} {r['title']:30} {r['before']} ч -> {r['after']} ч {f'{ch:+d}' if ch else ''}")
    print(res_plan["reason"])
    print(f"\nJSON сохранены в {out}")
