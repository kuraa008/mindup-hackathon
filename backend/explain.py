"""Обоснование переноса часа по правилам (GET /api/explain).

Без нейросети: текст собирается из готовых ответов analytics.hours_plan и
analytics.compare_editions. Каждое число берётся из расчёта, ничего не придумывается.
"""
import analytics

LANG = {"ru": "с русским языком обучения", "kz": "с казахским языком обучения"}


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def _n1(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def explain(plan: dict, compare: dict) -> dict:
    rows = {r["goal_code"]: r for r in plan["rows"]}
    mv, ev = plan["moved"], plan.get("evidence") or {}
    frm, to = rows[mv["from"]], rows[mv["to"]]
    points = []

    # 1. Что делаем
    points.append(
        f"Переносим {mv['hours']} ч повторения с темы «{frm['title']}» ({frm['goal_code']}) "
        f"на тему «{to['title']}» ({to['goal_code']})."
    )

    # 2. Почему именно эти темы (правило: донор — максимум освоивших, получатель — минимум)
    best = " — лучше всего освоенная тема" if frm["mastery_share"] >= max(r["mastery_share"] for r in rows.values()) else ""
    points.append(
        f"Порог {analytics.MASTERY_THRESHOLD} баллов по первой теме достигли {_pct(frm['mastery_share'])} учеников "
        f"(n = {frm['n']}){best}, а по второй только {_pct(to['mastery_share'])} "
        f"(n = {to['n']}) — это самая трудная тема."
    )

    # 3. Что показало сравнение изданий учебника по трудной теме
    s = compare.get("summary") or {}
    pairs = compare.get("pairs") or []
    if s.get("A") and s.get("B"):
        diff = s["B"]["mean_gain"] - s["A"]["mean_gain"]
        better, worse = ("B", "A") if diff > 0 else ("A", "B")
        points.append(
            f"По этой теме издание {better} даёт прирост больше на {_n1(abs(diff))} балла "
            f"(+{_n1(s[better]['mean_gain'])} против +{_n1(s[worse]['mean_gain'])}) при близком числе часов "
            f"(A: {_n1(s['A']['hours'])} ч, B: {_n1(s['B']['hours'])} ч), поэтому стоит посмотреть, "
            f"как тема объясняется в издании {better}."
        )
    small = [p for p in pairs if p["small_sample"]]
    for p in small:
        n_min = min(p["A"]["n"], p["B"]["n"])
        points.append(
            f"В классах {LANG.get(p['language'], p['language'])} одна из групп маленькая (n = {n_min}), "
            f"поэтому вывод по ним предварительный."
        )
    if compare.get("excluded_pairs"):
        points.append(f"Несопоставимых пар исключено: {len(compare['excluded_pairs'])}.")

    # 4. Ожидаемый эффект и ограничения
    if ev.get("expected_extra_gain") is not None:
        points.append(
            f"Дополнительный час по трудной теме ориентировочно даёт +{_n1(ev['expected_extra_gain'])} балла "
            f"(линейное допущение), на «{frm['title']}» остаётся {frm['after']} ч, "
            f"а всего часов повторения по-прежнему {plan['total_hours']}."
        )
    points.append("Данные синтетические, поэтому это оценка для обсуждения, а не окончательный вывод.")

    return {"text": " ".join(points), "points": points, "source": "rules"}
