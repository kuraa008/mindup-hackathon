"""Три анализа + рекомендация часов. Использует функции analytics.py (Jan-ky), сам его не меняет.

1) topics   — какие темы трудные/лёгкие (доля освоивших порог)
2) editions — какое издание лучше в целом (прирост баллов, только сопоставимые классы)
3) matrix   — тема x издание: где какое издание лучше или хуже
+ recommendation — сколько часов перенести на трудную тему (0, если переносить не нужно)
"""
import analytics
import stats_ci

HARD_BELOW = 0.50     # тема трудная, если порог освоили меньше 50%
EASY_FROM = 0.80      # тема лёгкая, если освоили 80% и больше
MAX_MOVE = 2          # переносим не больше 2 часов за раз
MIN_KEEP = 1          # у темы-донора остаётся минимум 1 час
SAME_DIFF = 2.0       # разница прироста меньше 2 баллов = «примерно одинаково»
# + разница должна быть значимой: 95% доверительный интервал B − A не содержит 0 (см. stats_ci.py)
ONE_CLASS_NOTE = "издание совпадает с классом: разница может объясняться учителем или классом"


def _level(share: float) -> str:
    return "трудная" if share < HARD_BELOW else "лёгкая" if share >= EASY_FROM else "средняя"


def topics(df, goals) -> list:
    return [{"goal_code": g["goal_code"], "title": g["title"], "n": g["n"],
             "mastery_share": g["mastery_share"], "mean_gain": g["mean_gain"],
             "level": _level(g["mastery_share"]), "is_hardest": g["is_hardest"],
             "small_sample": g["small_sample"]} for g in analytics.goal_mastery(df, goals)]


def _verdict(a: float, b: float) -> dict:
    diff = round(b - a, 1)
    if abs(diff) < SAME_DIFF:
        return {"better": None, "text": "издания примерно одинаковы", "gain_diff_B_minus_A": diff}
    better = "B" if diff > 0 else "A"
    return {"better": better, "text": f"издание {better} лучше на {abs(diff)} балла", "gain_diff_B_minus_A": diff}


def matrix(df, goals) -> list:
    rows = []
    by_goal = dict(tuple(df.groupby("goal_code")))   # быстрее, чем фильтровать весь df для каждой темы
    gstats = stats_ci.group_stats(df)
    for code, title in goals.set_index("goal_code")["title"].items():
        c = analytics.compare_editions(by_goal.get(code, df.iloc[0:0]), code)
        s = c.get("summary") or {}
        if not (s.get("A") and s.get("B")):
            rows.append({"goal_code": code, "title": title, "better": None,
                         "text": "недостаточно данных для сравнения", "reliable": False})
            continue
        reliable = any(not p["small_sample"] for p in c["pairs"])
        v = _verdict(s["A"]["mean_gain"], s["B"]["mean_gain"])
        # 95% ДИ разницы B − A по ученикам; если он накрывает 0 — «примерно одинаково»
        ci = stats_ci.gain_diff_ci(gstats.loc[code], [p["language"] for p in c["pairs"]])
        if ci is None or not ci["significant"]:
            v = {**v, "better": None, "text": "издания примерно одинаковы (разница в пределах случайности)"}
        notes = [] if reliable else ["малая выборка — вывод предварительный"]
        if all(len(p["A"]["classes"]) == 1 and len(p["B"]["classes"]) == 1 for p in c["pairs"]):
            notes.append(ONE_CLASS_NOTE)
        rows.append({"goal_code": code, "title": title, "A": s["A"], "B": s["B"], **v,
                     "reliable": reliable,
                     "ci_low": ci and ci["ci_low"], "ci_high": ci and ci["ci_high"],
                     "significant": bool(ci and ci["significant"]),
                     "note": "; ".join(notes)})
    return rows


def editions(df, goals, mx=None) -> dict:
    """Издание в целом: средневзвешенный по n прирост по всем темам (только сопоставимые классы)."""
    mx = mx if mx is not None else matrix(df, goals)
    acc = {"A": [0, 0.0, 0.0], "B": [0, 0.0, 0.0]}  # n, sum(gain*n), sum(mastery*n)
    for r in mx:
        for ed in ("A", "B"):
            if ed in r:
                n = r[ed]["n"]
                acc[ed][0] += n
                acc[ed][1] += r[ed]["mean_gain"] * n
                acc[ed][2] += r[ed]["mastery_share"] * n
    out = {ed: {"n": a[0], "mean_gain": round(a[1] / a[0], 1), "mastery_share": round(a[2] / a[0], 3)}
           for ed, a in acc.items() if a[0]}
    if len(out) == 2:
        out.update(_verdict(out["A"]["mean_gain"], out["B"]["mean_gain"]))
        out["wins"] = {ed: sum(1 for r in mx if r.get("better") == ed) for ed in ("A", "B")}
    return out


def recommendation(df, goals) -> dict:
    m = {g["goal_code"]: g for g in analytics.goal_mastery(df, goals)}
    before = {r.goal_code: int(r.review_hours_plan) for r in goals.itertuples()}
    rule = {"hard_below": HARD_BELOW, "easy_from": EASY_FROM, "max_move": MAX_MOVE, "min_keep": MIN_KEEP}
    base = {"hours": 0, "from": None, "to": None, "before": before, "after": dict(before), "rule": rule}

    to = min(m, key=lambda c: m[c]["mastery_share"])
    if m[to]["mastery_share"] >= HARD_BELOW:
        return {**base, "reason": f"Явно трудных тем нет (самая низкая доля освоивших: {m[to]['mastery_share']:.0%}, "
                                  f"порог трудности {HARD_BELOW:.0%}). Перенос часов не нужен."}
    donors = [c for c in m if c != to and m[c]["mastery_share"] >= EASY_FROM and before[c] - MIN_KEEP >= 1]
    if not donors:
        return {**base, "to": to, "reason": f"Тема {to} трудная, но нет лёгкой темы, у которой можно забрать час "
                                            f"(нужна тема с освоением от {EASY_FROM:.0%} и запасом часов). Перенос не рекомендуется."}
    frm = max(donors, key=lambda c: m[c]["mastery_share"])
    hours = min(before[frm] - MIN_KEEP, MAX_MOVE)
    after = dict(before)
    after[frm] -= hours
    after[to] += hours
    g_to = df[df["goal_code"] == to]
    gph = g_to["gain"].mean() / g_to["hours"].mean()
    t, f = m[to], m[frm]
    reason = (f"Рекомендуем перенести {hours} ч повторения с темы {frm} «{f['title']}» на {to} «{t['title']}». "
              f"Порог освоения достигли {f['mastery_share']:.0%} учеников на {frm} (n={f['n']}) и только "
              f"{t['mastery_share']:.0%} на {to} (n={t['n']}). На {frm} остаётся {after[frm]} ч. "
              f"Ожидаемый эффект около +{gph * hours:.1f} балла (допущение: линейный рост). Всего часов: {sum(before.values())}.")
    return {**base, "hours": hours, "from": frm, "to": to, "after": after, "reason": reason,
            "evidence": {"from_mastery_share": f["mastery_share"], "to_mastery_share": t["mastery_share"],
                         "from_n": f["n"], "to_n": t["n"], "to_gain_per_hour": round(float(gph), 2),
                         "expected_extra_gain": round(float(gph * hours), 1)}}


def analysis(df, goals) -> dict:
    mx = matrix(df, goals)
    return {"topics": topics(df, goals), "editions": editions(df, goals, mx),
            "matrix": mx, "recommendation": recommendation(df, goals)}
