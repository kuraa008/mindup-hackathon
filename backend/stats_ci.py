"""95% доверительный интервал для разницы прироста B − A (только numpy/pandas, без scipy).

Разница считается так же, как в compare_editions().summary: средний прирост всех учеников B
минус средний прирост всех учеников A по сопоставимым парам (языкам). Дисперсия — сумма
дисперсий средних по каждой группе язык×издание (Welch), степени свободы — Уэлч–Саттертуэйт.
Ограничение: ученики одного класса не независимы (общий учитель, класс), поэтому интервал
скорее слишком узкий; это проверка на шум, а не строгий тест.
"""
import math

import numpy as np

_Z975 = 1.959964


def t975(df: float) -> float:
    """Квантиль t-распределения 0.975 (разложение Корниша–Фишера, точность ~1e-3 при df ≥ 3)."""
    if not df or df <= 0 or math.isinf(df):
        return _Z975
    z, d = _Z975, float(df)
    return (z + (z**3 + z) / (4 * d) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * d**2)
            + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * d**3))


def group_stats(df):
    """Один раз на весь датасет: n, среднее и дисперсия прироста по (тема, издание, язык)."""
    return df.groupby(["goal_code", "edition", "language"])["gain"].agg(["count", "mean", "var"])


def gain_diff_ci(stats, languages):
    """stats — group_stats(df).loc[тема] (индекс edition, language); languages — сопоставимые языки.
    Возвращает {"ci_low", "ci_high", "significant"} или None, если данных мало."""
    st = stats[stats.index.get_level_values("language").isin(languages)]
    eds = st.index.get_level_values("edition")
    if not ({"A", "B"} <= set(eds)):
        return None
    n, mean, s2 = st["count"].to_numpy(float), st["mean"].to_numpy(float), st["var"].to_numpy(float)
    if (n < 2).any() or np.isnan(s2).any():
        return None
    is_b = np.asarray(eds == "B")
    w = np.where(is_b, n / n[is_b].sum(), n / n[~is_b].sum())     # веса как в summary (по числу учеников)
    diff = float(np.sum(np.where(is_b, w, -w) * mean))
    v = w * w * s2 / n                                             # вклад каждой группы в дисперсию разницы
    var = float(v.sum())
    if var <= 0:
        return None
    df = var * var / float(np.sum(v * v / (n - 1)))                # Уэлч–Саттертуэйт
    half = t975(df) * math.sqrt(var)
    lo, hi = round(diff - half, 1), round(diff + half, 1)
    return {"ci_low": float(lo), "ci_high": float(hi), "significant": bool(diff - half > 0 or diff + half < 0)}
