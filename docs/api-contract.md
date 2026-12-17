# Контракт API (бэкенд <-> фронтенд)

Живой адрес: `https://mindup-api.vercel.app` (пробные запросы: `/docs`). Все ответы — JSON, UTF-8, CORS открыт, ключи не нужны.
Расчёты: `data/analytics.py` (копия в `backend/analytics.py`). Примеры ниже — реальные ответы API на синтетических данных (`data/synthetic_math5.csv`), длинные списки сокращены.

Параметры расчёта:

| Параметр | Значение | Смысл |
|---|---|---|
| `MASTERY_THRESHOLD` | 60 | порог освоения: итоговый балл ≥ 60 из 100 |
| `SMALL_SAMPLE` | 15 | выборка меньше 15 учеников — малая (`small_sample: true`) |
| `MAX_PRE_DIFF` | 5 | классы сопоставимы, если средние входные баллы отличаются не больше чем на 5 |
| `MIN_REVIEW_HOURS` | 1 | у темы-донора после переноса остаётся хотя бы 1 час повторения |

Прирост (`gain`) = итоговый балл − входной балл. Классы: `5A`, `5B` — русский язык обучения (`ru`), `5V`, `5G` — казахский (`kz`).

## GET /
Проверка, что сервер жив.
```json
{"status": "ok", "docs": "/docs", "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan"]}
```

## GET /api/goals — трудные темы
Список целей обучения: доля учеников, достигших порога, и размер выборки.
```json
[
  {"goal_code": "5.1.2.16", "title": "Сравнение обыкновенных дробей",
   "n": 78, "mastery_share": 0.256, "small_sample": false,
   "mastered": 20, "mean_pre": 35.6, "mean_post": 49.0, "mean_gain": 13.4,
   "by_class": [
     {"class": "5A", "language": "ru", "edition": "A", "n": 24, "mastery_share": 0.167, "small_sample": false},
     {"class": "5G", "language": "kz", "edition": "B", "n": 12, "mastery_share": 0.333, "small_sample": true}
   ],
   "is_hardest": true}
]
```
- Основные поля: `goal_code`, `title`, `n`, `mastery_share` (доля 0–1), `small_sample`.
- Дополнительно: `mastered` (сколько освоили), средние баллы `mean_pre` / `mean_post` / `mean_gain`, разбивка `by_class`, `is_hardest` — у одной цели с наименьшей долей освоивших.

Сейчас в данных 4 цели: 5.1.1.1 «Натуральные числа» (0.923), 5.1.2.16 «Сравнение обыкновенных дробей» (0.256), 5.1.2.20 «Десятичные дроби» (0.756), 5.2.1.3 «Простые уравнения» (0.603); у каждой n = 78.

## GET /api/compare?goal=5.1.2.16 — сравнение изданий
Прирост по изданиям A и B. Сравниваются только классы **с одним языком обучения** и **близким входным баллом** (`pre_diff` ≤ 5). Параметр `goal` необязателен, по умолчанию `5.1.2.16`.
```json
{"goal_code": "5.1.2.16",
 "pairs": [
  {"language": "ru",
   "A": {"classes": ["5A"], "n": 24, "hours": 4, "mean_gain": 8.8, "small_sample": false,
         "mean_pre": 36.9, "mean_post": 45.7, "mastery_share": 0.167, "gain_per_hour": 2.2},
   "B": {"classes": ["5B"], "n": 22, "hours": 4, "mean_gain": 19.1, "small_sample": false,
         "mean_pre": 35.9, "mean_post": 55.0, "mastery_share": 0.409, "gain_per_hour": 4.78},
   "pre_diff": 1.0, "comparable": true, "small_sample": false, "gain_diff_B_minus_A": 10.3, "note": ""},
  {"language": "kz",
   "A": {"classes": ["5V"], "n": 20, "hours": 4, "mean_gain": 8.9, "small_sample": false,
         "mean_pre": 34.4, "mean_post": 43.4, "mastery_share": 0.15, "gain_per_hour": 2.24},
   "B": {"classes": ["5G"], "n": 12, "hours": 3, "mean_gain": 19.5, "small_sample": true,
         "mean_pre": 34.3, "mean_post": 53.8, "mastery_share": 0.333, "gain_per_hour": 6.5},
   "pre_diff": 0.1, "comparable": true, "small_sample": true, "gain_diff_B_minus_A": 10.6,
   "note": "малая выборка — вывод предварительный"}
 ],
 "excluded_pairs": [],
 "max_pre_diff": 5,
 "summary": {"A": {"n": 44, "mean_gain": 8.8, "hours": 4.0, "mastery_share": 0.159},
             "B": {"n": 34, "mean_gain": 19.2, "hours": 3.6, "mastery_share": 0.382}},
 "conclusion": "В сопоставимых классах издание B даёт прирост больше на 10.4 балла (B: +19.2, A: +8.8) при близких часах (4.0 ч и 3.6 ч). Пар без малой выборки: 1 из 2."}
```
- `pairs` — только сопоставимые пары; `hours` — фактические часы изучения темы.
- `excluded_pairs` — пары с `pre_diff` > 5 и пояснением в `note` (в `pairs` их нет).
- `summary` — средние по всем сопоставимым парам, взвешенные по n; `conclusion` — готовая фраза.
- Неизвестная цель: **404** `{"detail": "нет данных по этой цели"}`.

## GET /api/plan — план часов повторения до и после
```json
{"before": {"5.1.1.1": 2, "5.1.2.16": 1, "5.1.2.20": 2, "5.2.1.3": 1},
 "after":  {"5.1.1.1": 1, "5.1.2.16": 2, "5.1.2.20": 2, "5.2.1.3": 1},
 "moved": {"from": "5.1.1.1", "to": "5.1.2.16", "hours": 1},
 "reason": "Переносим 1 ч повторения с темы 5.1.1.1 «Натуральные числа» на 5.1.2.16 «Сравнение обыкновенных дробей». Порог освоения (60 баллов) на 5.1.1.1 достигли 92% учеников (n=78), а на 5.1.2.16 — только 26% (n=78). ...",
 "total_hours": 6,
 "rows": [
   {"goal_code": "5.1.1.1", "title": "Натуральные числа", "mastery_share": 0.923, "n": 78, "before": 2, "after": 1},
   {"goal_code": "5.1.2.16", "title": "Сравнение обыкновенных дробей", "mastery_share": 0.256, "n": 78, "before": 1, "after": 2}
 ],
 "evidence": {"from_mastery_share": 0.923, "to_mastery_share": 0.256, "from_n": 78, "to_n": 78,
              "to_gain_per_hour": 3.48, "expected_extra_gain": 3.5}}
```
Правило: 1 час забирается у цели с наибольшей долей освоивших (у неё должен остаться хотя бы 1 час) и отдаётся цели с наименьшей. Общее число часов не меняется (6 → 6).
`evidence.expected_extra_gain` — грубая оценка: средний прирост за 1 час изучения трудной темы × перенесённые часы (линейное допущение).

## POST /api/explain — объяснение ИИ для методиста
Короткий текст по выбранным темам (кнопки «ИИ: объяснить» в «Анализе» и в окне «Собрать график»).
Модель получает только данные API (`goal_mastery`, `compare_editions`, `recommendation`) и не придумывает чисел.
Ключ — переменная окружения `ANTHROPIC_API_KEY` на сервере (в Vercel: Settings → Environment Variables). Во фронтенд и в репозиторий ключ не попадает. Модель можно сменить переменной `AI_MODEL`.

Запрос:
```json
{"mode": "compare",
 "picks": [{"goal": "5.1.2.16", "ed": "A"}, {"goal": "5.1.2.16", "ed": "B"}],
 "custom_topics": ["Проценты"],
 "schedule": null}
```
`ed` — `A`, `B` или `AB` (оба издания). `mode: "schedule"` — объяснить собранный график, тогда в `schedule` лежат период, столбцы и часы по темам. `custom_topics` — свои темы методиста без данных.

Ответ `200`: `{"text": "…", "model": "…", "source": "ai"}`.
`503` — ключ не настроен, `502` — ИИ не ответил. В обоих случаях дашборд показывает объяснение по правилам и пишет «ИИ недоступен».
