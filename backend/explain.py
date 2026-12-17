"""ИИ-обоснование переноса часа (POST /api/explain).

Модель получает ТОЛЬКО готовые числа из analytics.hours_plan и analytics.compare_editions
и пересказывает их понятным языком для методиста. Сама ничего не считает.
Если ключа нет, API недоступен или в тексте нашлось число, которого нет во входных данных,
возвращается шаблонный текст plan["reason"].

Ключ: переменная окружения ANTHROPIC_API_KEY (не хранить в репозитории и во фронтенде).
Модель: ANTHROPIC_MODEL, по умолчанию claude-sonnet-5-5.
"""
import json
import os
import re

import analytics

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

SYSTEM = (
    "Ты помогаешь методисту школы понять решение по учебному плану математики 5 класса. "
    "Тебе дают JSON с уже посчитанными цифрами. Напиши обоснование на русском языке, 3–5 предложений, "
    "простым языком, без маркдауна, списков и заголовков.\n"
    "Правила:\n"
    "1. Используй только числа из JSON, ровно в том виде, как они даны (доли можно писать процентами, "
    "округлив до целого). Ничего не считай сам, не придумывай чисел, тем и кодов целей.\n"
    "2. Скажи, какой час и откуда куда переносится и почему (доли освоивших и n).\n"
    "3. Упомяни сравнение изданий учебника по трудной теме и что общий объём часов не меняется.\n"
    "4. Если в парах есть малая выборка, прямо скажи, что вывод по ней предварительный.\n"
    "5. Последним предложением отметь, что данные синтетические и эффект — ориентировочная оценка."
)

_cache: dict = {}


def build_facts(plan: dict, compare: dict) -> dict:
    """Компактный набор фактов для модели — только из ответов /api/plan и /api/compare."""
    return {
        "перенос": plan["moved"],
        "всего_часов_повторения": plan.get("total_hours"),
        "темы": [
            {"код": r["goal_code"], "название": r["title"], "доля_освоивших": r["mastery_share"],
             "n": r["n"], "часов_до": r["before"], "часов_после": r["after"]}
            for r in plan.get("rows", [])
        ],
        "оценка_эффекта": plan.get("evidence"),
        "сравнение_изданий": {
            "цель": compare.get("goal_code"),
            "итог": compare.get("summary"),
            "вывод": compare.get("conclusion"),
            "пары": [
                {"язык": p["language"], "n_A": p["A"]["n"], "n_B": p["B"]["n"],
                 "прирост_A": p["A"]["mean_gain"], "прирост_B": p["B"]["mean_gain"],
                 "малая_выборка": p["small_sample"], "примечание": p["note"]}
                for p in compare.get("pairs", [])
            ],
        },
        "порог_освоения_баллов": analytics.MASTERY_THRESHOLD,
        "данные": "синтетические",
    }


_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _norm(s: str) -> str:
    s = s.replace(",", ".")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def allowed_numbers(facts: dict) -> set:
    """Все числа, которые модель имеет право назвать."""
    raw = json.dumps(facts, ensure_ascii=False)
    allowed = {_norm(x) for x in _NUM.findall(raw)}

    def walk(v):
        if isinstance(v, float) and 0 <= v <= 1:   # доли → проценты
            allowed.add(_norm(f"{v * 100:.0f}"))
            allowed.add(_norm(f"{v * 100:.1f}"))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(facts)
    allowed.update({"1", "5"})  # «1 час», «5 класс»
    return allowed


def unknown_numbers(text: str, facts: dict) -> list:
    codes = {r["код"] for r in facts["темы"]}
    for c in sorted(codes, key=len, reverse=True):     # коды целей — не числа
        text = text.replace(c, " ")
    text = re.sub(r"\b\d[АБВГ]\b", " ", text)          # названия классов 5А, 5Г
    allowed = allowed_numbers(facts)
    return [x for x in _NUM.findall(text) if _norm(x) not in allowed]


def ask_claude(facts: dict) -> tuple[str, str]:
    """Возвращает (текст, модель). Бросает исключение при любой проблеме."""
    import anthropic

    client = anthropic.Anthropic(timeout=25.0, max_retries=1)
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM,
        thinking={"type": "adaptive"},
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": "Данные:\n" + json.dumps(facts, ensure_ascii=False, indent=1)}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("модель отказалась отвечать")
    text = " ".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise RuntimeError("пустой ответ")
    return text, resp.model


def explain(plan: dict, compare: dict) -> dict:
    facts = build_facts(plan, compare)
    template = {"text": plan["reason"], "source": "template", "model": None}
    if not os.getenv("ANTHROPIC_API_KEY"):
        return {**template, "note": "ключ ИИ не настроен — показан шаблонный текст"}

    key = json.dumps(facts, sort_keys=True, ensure_ascii=False)
    if key in _cache:
        return _cache[key]

    import anthropic
    try:
        text, model = ask_claude(facts)
    except anthropic.AuthenticationError:
        return {**template, "note": "неверный ключ ИИ — показан шаблонный текст"}
    except anthropic.RateLimitError:
        return {**template, "note": "лимит запросов к ИИ — показан шаблонный текст"}
    except (anthropic.APIConnectionError, anthropic.APIStatusError):
        return {**template, "note": "ИИ недоступен — показан шаблонный текст"}
    except RuntimeError as e:
        return {**template, "note": f"{e} — показан шаблонный текст"}

    bad = unknown_numbers(text, facts)
    if bad:
        return {**template, "note": "в ответе ИИ нашлись числа не из данных (" + ", ".join(bad[:5]) + ") — показан шаблонный текст"}

    result = {"text": text, "source": "ai", "model": model}
    _cache[key] = result
    return result
