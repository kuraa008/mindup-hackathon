"""API кейса 02. Запуск: uvicorn main:app --reload
Расчёты — в analytics.py (Jan-ky, копия data/analytics.py). Здесь только данные и HTTP.
Данные: Postgres (Neon), если задан DATABASE_URL, иначе CSV из data/."""
import os
import time
import warnings
from pathlib import Path
from typing import Optional

import json

import pandas as pd
import psycopg
from dotenv import load_dotenv
from collections import deque

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import analytics
import recommend
import schedule
import builder
import editor
import staff
import yearplan

warnings.filterwarnings("ignore", message="pandas only supports SQLAlchemy")
load_dotenv()
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_SECONDS = 60
_cache = {"t": 0.0, "df": None, "goals": None}

app = FastAPI(title="Data-Driven Curriculum")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

CONFLICT_MSG = "График только что изменился, обновите страницу и попробуйте ещё раз"

# ---- простой лимит запросов по IP (скользящее окно, в памяти, без зависимостей).
# На serverless (Vercel) счётчик свой у каждого инстанса, поэтому защита «по возможности».
_RATE_HITS: dict[tuple[str, str], deque] = {}
# (группа) -> (максимум запросов, окно в секундах)
RATE_LIMITS = {"explain": (20, 3600), "write": (60, 600)}


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rate_group(request: Request) -> Optional[str]:
    if request.method not in ("POST", "DELETE"):
        return None
    p = request.url.path
    if p in ("/api/explain", "/api/match_topics"):
        return "explain"
    if p.startswith("/api/schedule/") or p.startswith("/api/build/") or p.startswith("/api/year/teachers") or p.startswith("/api/edit/"):
        return "write"
    return None


def rate_limited(ip: str, group: str, now: Optional[float] = None) -> bool:
    """True, если запрос сверх лимита (и тогда он не засчитывается)."""
    limit, window = RATE_LIMITS[group]
    now = time.monotonic() if now is None else now
    q = _RATE_HITS.setdefault((ip, group), deque())
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    if len(_RATE_HITS) > 5000:   # чистим пустые очереди, чтобы память не росла
        for k in [k for k, v in _RATE_HITS.items() if not v]:
            del _RATE_HITS[k]
    return False


@app.middleware("http")
async def rate_limit_mw(request: Request, call_next):
    group = _rate_group(request)
    if group and rate_limited(_client_ip(request), group):
        return JSONResponse({"detail": "Слишком много запросов, попробуйте через минуту"}, status_code=429,
                            headers={"Access-Control-Allow-Origin": "*"})   # middleware снаружи CORS: заголовок вручную
    return await call_next(request)


def load_data():
    """Возвращает (df, goals) с колонками gain и mastered, как в analytics.load()."""
    if time.time() - _cache["t"] < CACHE_SECONDS and _cache["df"] is not None:
        return _cache["df"], _cache["goals"]
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg
        with psycopg.connect(url) as conn:
            df = pd.read_sql("SELECT * FROM results", conn)
            goals = pd.read_sql("SELECT * FROM goals", conn)
        df["gain"] = df["post_score"] - df["pre_score"]
        df["mastered"] = df["post_score"] >= analytics.MASTERY_THRESHOLD
    else:
        df, goals = analytics.load(DATA_DIR)
        extra = DATA_DIR / "extra"   # 50 дополнительных тем (generate_extra_topics.py)
        if (extra / "results_extra.csv").exists():
            ex = pd.read_csv(extra / "results_extra.csv", dtype={"goal_code": str})
            ex["gain"] = ex["post_score"] - ex["pre_score"]
            ex["mastered"] = ex["post_score"] >= analytics.MASTERY_THRESHOLD
            df = pd.concat([df, ex], ignore_index=True)
            goals = pd.concat([goals, pd.read_csv(extra / "goals_extra.csv", dtype={"goal_code": str})], ignore_index=True)
    _cache.update(t=time.time(), df=df, goals=goals)
    return df, goals


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs",
            "endpoints": ["/api/goals", "/api/compare?goal=5.1.2.16", "/api/plan", "/api/analysis", "/api/recommend",
                          "/api/compare_all", "/api/teachers", "/api/schedule", "/api/schedule/history",
                          "POST /api/schedule/apply", "POST /api/schedule/set", "POST /api/schedule/reset",
                          "/api/schedule/export.xlsx", "/api/year/teachers", "/api/year/schedule?teacher_id=1", "/api/build/topics?teacher_id=7&class_name=8A",
                          "POST /api/edit/lesson", "/api/edit/history", "POST /api/explain"]}


@app.get("/api/goals")
def goals():
    df, g = load_data()
    return analytics.goal_mastery(df, g)


@app.get("/api/compare")
def compare(goal: str = analytics.FOCUS_GOAL):
    df, _ = load_data()
    res = analytics.compare_editions(df, goal)
    if res.get("error"):
        raise HTTPException(404, res["error"])
    return res


def _only_review(plan: dict) -> dict:
    """План часов показываем только по темам, у которых есть часы повторения (до или после переноса):
    50 дополнительных тем участвуют в анализе, но часов повторения у них нет."""
    keep = {c for c in plan["before"] if plan["before"][c] or plan["after"][c]}
    plan = {**plan, "before": {c: v for c, v in plan["before"].items() if c in keep},
            "after": {c: v for c, v in plan["after"].items() if c in keep}}
    if "rows" in plan:
        plan["rows"] = [r for r in plan["rows"] if r["goal_code"] in keep]
    return plan


@app.get("/api/compare_all")
def compare_all():
    """Сравнение изданий сразу по всем темам одним запросом: {код цели: ответ /api/compare}."""
    df, g = load_data()
    by_goal = dict(tuple(df.groupby("goal_code")))
    return {code: analytics.compare_editions(by_goal[code], code) for code in g["goal_code"] if code in by_goal}


@app.get("/api/plan")
def plan():
    df, g = load_data()
    return _only_review(analytics.hours_plan(df, g))


@app.get("/api/analysis")
def analysis():
    """Три анализа (темы, издания, тема x издание) и рекомендация часов."""
    df, g = load_data()
    res = recommend.analysis(df, g)
    res["recommendation"] = _only_review(res["recommendation"])
    return res


@app.get("/api/recommend")
def recommend_hours():
    df, g = load_data()
    return _only_review(recommend.recommendation(df, g))


# ---------------------------------------------------------------- календарь учителей
class Transfer(BaseModel):
    """Пустые from_goal/to_goal/hours = взять текущую рекомендацию /api/recommend."""
    from_goal: Optional[str] = None
    to_goal: Optional[str] = None
    hours: Optional[int] = None
    teacher_id: Optional[int] = None   # None = все учителя
    reason: Optional[str] = None


def _with_db(fn):
    try:
        with schedule.connect() as conn:
            schedule.ensure(conn)
            return fn(conn)
    except schedule.ScheduleError as e:
        raise HTTPException(400, str(e))
    except psycopg.errors.IntegrityError:   # двойной клик: параллельные записи; контекст соединения откатывает транзакцию
        raise HTTPException(409, CONFLICT_MSG)


@app.get("/api/teachers")
def teachers_list():
    return _with_db(schedule.teachers)


@app.get("/api/schedule")
def schedule_get(teacher_id: Optional[int] = None):
    return _with_db(lambda c: schedule.get_schedule(c, teacher_id))


@app.get("/api/schedule/history")
def schedule_history(teacher_id: Optional[int] = None):
    return _with_db(lambda c: schedule.history(c, teacher_id))


@app.post("/api/schedule/apply")
def schedule_apply(body: Transfer):
    """Автоматически меняет календарь: у одной темы убирает часы повторения, другой добавляет."""
    if not (body.from_goal and body.to_goal and body.hours):
        df, g = load_data()
        rec = recommend.recommendation(df, g)
        if not rec.get("hours"):
            return {"ok": False, "message": "Перенос не нужен: рекомендация 0 ч", "results": []}
        body.from_goal, body.to_goal, body.hours = rec["from"], rec["to"], rec["hours"]
        body.reason = body.reason or rec.get("reason", "Рекомендация системы")
    results = _with_db(lambda c: schedule.apply_transfer(c, body.from_goal, body.to_goal, body.hours,
                                                         body.teacher_id, body.reason or ""))
    applied = sum(r["applied"] for r in results)
    return {"ok": applied > 0, "applied_hours": applied, "from_goal": body.from_goal, "to_goal": body.to_goal,
            "message": "Успешно добавлено в график" if applied else "График не изменён", "results": results}


class PlanBody(BaseModel):
    hours: dict[str, int]              # {код цели: часов повторения} — план из блока «Куда сколько часов»
    teacher_id: Optional[int] = None   # None = все учителя
    reason: Optional[str] = None


@app.post("/api/schedule/set")
def schedule_set(body: PlanBody):
    """Приводит календарь к плану часов, который методист выставил сам в разделе «Анализ»."""
    results = _with_db(lambda c: schedule.set_plan(c, body.hours, body.teacher_id,
                                                   body.reason or "План часов из раздела «Анализ»"))
    applied = sum(r["applied"] for r in results)
    errs = [r["error"] for r in results if r["error"]]
    return {"ok": applied > 0, "applied": applied, "errors": errs,
            "message": "Успешно добавлено в график" if applied else "График уже совпадает с этим планом", "results": results}


@app.post("/api/schedule/reset")
def schedule_reset():
    """Возвращает календарь к базовому плану (для повторного показа демо)."""
    def run(c):
        schedule.seed(c)
        return {"ok": True, "message": "График возвращён к базовому плану"}
    return _with_db(run)


@app.get("/api/schedule/export.xlsx")
def schedule_export(teacher_id: Optional[int] = None):
    data = _with_db(lambda c: schedule.build_xlsx(c, teacher_id))
    name = f"grafik_{'uchitel_' + str(teacher_id) if teacher_id else 'vse'}_fevral_2027.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})



# ---------------------------------------------------------------- годовой график учителей (раздел «График»)
def _year_db(fn):
    """Годовой график из Neon (таблицы school_year.py). None — базы нет или таблицы ещё не созданы: считаем на лету."""
    if not os.getenv("DATABASE_URL"):
        return None
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            return fn(conn)
    except psycopg.errors.UndefinedTable:
        return None


@app.get("/api/year/teachers")
def year_teachers():
    """Учителя математики (условные) и их классы на 2026/2027 учебный год. added = добавлен методистом на сайте."""
    def run(c):
        rows = yearplan.db_teachers(c)
        ids = staff.added_ids(c)
        c.commit()
        return [{**t, "added": t["id"] in ids} for t in rows]
    res = _year_db(run)
    return res if res else yearplan.teachers_list()


class TeacherIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    classes: list[str] = Field(default_factory=list, max_length=staff.MAX_CLASSES)


def _staff_db(fn):
    if not os.getenv("DATABASE_URL"):
        raise HTTPException(503, "Добавлять учителей можно только с базой данных (DATABASE_URL)")
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            return fn(conn)
    except staff.StaffError as e:
        raise HTTPException(400, str(e))
    except (staff.StaffConflict, psycopg.errors.IntegrityError) as e:
        raise HTTPException(409, str(e) if isinstance(e, staff.StaffConflict) else CONFLICT_MSG)


@app.post("/api/year/teachers")
def year_teacher_add(body: TeacherIn):
    """Новый учитель забирает выбранные классы у прежних учителей вместе с их годовым графиком."""
    return _staff_db(lambda c: staff.add_teacher(c, body.name, body.classes))


@app.delete("/api/year/teachers/{teacher_id}")
def year_teacher_remove(teacher_id: int):
    """Удаляет учителя, добавленного на сайте; классы возвращаются прежним учителям."""
    return _staff_db(lambda c: staff.remove_teacher(c, teacher_id))


@app.get("/api/year/schedule")
def year_schedule(teacher_id: int):
    """Годовой график учителя: все уроки сентябрь–май, сводка по классам и месяцам.
    С базой — из таблицы year_lessons в Neon, без базы — по тем же правилам на лету."""
    res = _year_db(lambda c: yearplan.db_schedule(c, teacher_id) or False)
    if res is None:
        df, g = load_data()
        res = yearplan.year_schedule(teacher_id, g[["goal_code", "title"]].to_dict("records"),
                                     analytics.hours_plan(df, g)["after"])
    if not res:
        raise HTTPException(404, f"Учителя с id={teacher_id} нет")
    return res


# ---------------------------------------------------------------- раздел «Создать график» (builder.py)
class BuildBody(BaseModel):
    teacher_id: int
    class_name: str
    goal_codes: list[str] = Field(default_factory=list, max_length=200)   # порядок тем
    hours: dict[str, int] = Field(default_factory=dict)                  # {код цели: часов}
    year_hours: Optional[int] = None                                     # «Сколько часов за год» (для автораспределения)


def _build_db(fn):
    if not os.getenv("DATABASE_URL"):
        raise HTTPException(503, "Создание графика работает только с базой данных (DATABASE_URL)")
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            return fn(conn)
    except builder.BuildError as e:
        raise HTTPException(400, str(e))
    except psycopg.errors.IntegrityError:
        raise HTTPException(409, CONFLICT_MSG)


@app.get("/api/build/topics")
def build_topics(teacher_id: int, class_name: str):
    """Темы параллели класса: доля освоивших, уровень сложности, часов в текущем графике; всего уроков у класса за год."""
    df, g = load_data()
    return _build_db(lambda c: builder.topics(c, teacher_id, class_name, analytics.goal_mastery(df, g)))


@app.post("/api/build/distribute")
def build_distribute(body: BuildBody):
    """Автораспределение: минимум 1 ч на тему, остальное — по трудности (1 − доля освоивших). Сумма = year_hours."""
    df, g = load_data()
    shares = {x["goal_code"]: x["mastery_share"] for x in analytics.goal_mastery(df, g)}

    def run(c):
        info = builder.topics(c, body.teacher_id, body.class_name, [])
        yh = body.year_hours if body.year_hours is not None else info["total_lessons"]
        if yh > info["total_lessons"]:
            raise builder.BuildError(f"Часов {yh}, а уроков у класса за год только {info['total_lessons']}")
        return {"year_hours": yh, "hours": builder.distribute(list(dict.fromkeys(body.goal_codes)), yh, shares)}
    return _build_db(run)


@app.post("/api/build/preview")
def build_preview(body: BuildBody):
    """График класса по выбранным темам и часам, без сохранения (формат как у /api/year/schedule)."""
    return _build_db(lambda c: builder.preview(c, body.teacher_id, body.class_name, body.hours, body.goal_codes))


@app.post("/api/build/save")
def build_save(body: BuildBody):
    """Сохраняет график класса в профиль учителя (year_lessons) и пишет историю для отмены."""
    return _build_db(lambda c: builder.save(c, body.teacher_id, body.class_name, body.hours, body.goal_codes))


@app.post("/api/build/undo")
def build_undo(body: BuildBody):
    """Возвращает график класса, который был до последнего сохранения."""
    return _build_db(lambda c: builder.undo(c, body.teacher_id, body.class_name))


# ---------------------------------------------------------------- раздел «Редактор графика» (editor.py)
class LessonEdit(BaseModel):
    teacher_id: int
    class_name: str
    date: str
    slot: int
    action: str                      # delete | set | move
    goal_code: Optional[str] = None
    kind: Optional[str] = None       # study | review | final
    new_date: Optional[str] = None
    new_slot: Optional[int] = None


def _edit_db(fn):
    if not os.getenv("DATABASE_URL"):
        raise HTTPException(503, "Редактор графика работает только с базой данных (DATABASE_URL)")
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            return fn(conn)
    except (editor.EditError, builder.BuildError) as e:
        raise HTTPException(400, str(e))
    except psycopg.errors.IntegrityError:
        raise HTTPException(409, CONFLICT_MSG)


@app.post("/api/edit/lesson")
def edit_lesson(body: LessonEdit):
    """Правка одного урока: убрать, сменить тему и вид, перенести на другой день. Каждую правку можно отменить."""
    return _edit_db(lambda c: editor.edit(c, body.teacher_id, body.class_name, body.date, body.slot, body.action,
                                          body.goal_code, body.kind, body.new_date, body.new_slot))


@app.get("/api/edit/history")
def edit_history(teacher_id: Optional[int] = None, class_name: Optional[str] = None):
    """Последние правки: у одного класса или по всем учителям."""
    return _edit_db(lambda c: editor.history(c, teacher_id, class_name))


# ---------- ИИ-объяснение для методиста ----------
# Ключ берётся только из переменной окружения ANTHROPIC_API_KEY (в Vercel: Settings -> Environment Variables).
# В репозиторий и во фронтенд ключ не попадает. Без ключа эндпоинт отвечает 503, сайт показывает объяснение по правилам.
AI_MODEL = os.getenv("AI_MODEL", "claude-opus-5-5")
AI_SYSTEM = (
    "Ты помогаешь методисту школы разобрать результаты диагностики по математике 5 класса. "
    "Тебе дают JSON с данными из API. Пиши по-русски, простыми словами, для методиста, а не для ученика. "
    "Правила: 1) используй только числа из JSON, ничего не считай заново и не придумывай новых чисел, кодов целей и фактов; "
    "2) не утверждай, что учебник причина разницы: данные синтетические, это повод обсудить; "
    "3) если у группы small_sample=true, скажи, что вывод предварительный; "
    "4) темы из списка custom_topics без данных: только упомяни, что данных по ним нет; "
    "5) без markdown, без заголовков и звёздочек; 3–6 коротких абзацев, каждый с новой строки, всего до 170 слов; "
    "6) в конце один абзац «Совет:» с конкретным действием (куда добавить час повторения или что посмотреть в издании)."
)


# Провайдер ИИ: если задан GEMINI_API_KEY, используем Gemini; иначе Anthropic (ANTHROPIC_API_KEY).
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


def ai_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("ANTHROPIC_API_KEY"))


def _llm(system: str, user: str, max_tokens: int) -> tuple[str, str]:
    """Один запрос к ИИ. Возвращает (текст, модель). Ошибки провайдера превращаются в HTTPException 502."""
    gkey = os.getenv("GEMINI_API_KEY")
    if gkey:
        import urllib.error
        import urllib.request
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
            data=json.dumps({
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.3,
                                     "thinkingConfig": {"thinkingBudget": 0}},
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": gkey}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise HTTPException(502, f"ИИ недоступен: Gemini вернул {e.code}")
        except Exception as e:
            raise HTTPException(502, f"ИИ недоступен: {type(e).__name__}")
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(pt.get("text", "") for pt in (cand.get("content") or {}).get("parts", [])).strip()
        if not text:
            raise HTTPException(502, "ИИ вернул пустой ответ")
        return text, GEMINI_MODEL
    import anthropic  # импорт здесь, чтобы остальные эндпоинты работали и без пакета
    client = anthropic.Anthropic(timeout=45.0, max_retries=1)
    try:
        r = client.beta.messages.create(
            model=AI_MODEL, max_tokens=max_tokens, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low"}, system=system,
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APIError as e:
        raise HTTPException(502, f"ИИ недоступен: {type(e).__name__}")
    if r.stop_reason == "refusal":
        raise HTTPException(502, "ИИ отказался отвечать")
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    if not text:
        raise HTTPException(502, "ИИ вернул пустой ответ")
    return text, r.model


class Pick(BaseModel):
    goal: str = Field(max_length=20)
    ed: str = Field(default="AB", pattern="^(A|B|AB)$")


class ExplainIn(BaseModel):
    mode: str = Field(default="compare", pattern="^(compare|schedule)$")
    picks: list[Pick] = Field(default_factory=list, max_length=40)
    custom_topics: list[str] = Field(default_factory=list, max_length=20)
    schedule: dict | None = None
    lang: str = Field(default="ru", pattern="^(ru|kk)$")  # язык ответа ИИ: переключатель «Рус / Қаз» на сайте


def _facts(body: ExplainIn) -> dict:
    df, g = load_data()
    goals = {x["goal_code"]: x for x in analytics.goal_mastery(df, g)}
    codes = list(dict.fromkeys(p.goal for p in body.picks if p.goal in goals))
    topics = []
    for code in codes:
        x = goals[code]
        c = analytics.compare_editions(df, code)
        topics.append({
            "goal_code": code, "title": x["title"], "n": x["n"], "mastery_share": x["mastery_share"],
            "mean_gain": x["mean_gain"], "is_hardest": x["is_hardest"], "small_sample": x["small_sample"],
            "editions_selected": sorted({p.ed for p in body.picks if p.goal == code}),
            "compare_summary": c.get("summary"), "compare_conclusion": c.get("conclusion"),
            "pairs": [{"language": p["language"], "small_sample": p["small_sample"],
                       "gain_diff_B_minus_A": p["gain_diff_B_minus_A"], "note": p["note"]} for p in c.get("pairs", [])],
        })
    facts = {"mastery_threshold": analytics.MASTERY_THRESHOLD, "topics": topics,
             "hours_recommendation": _only_review(recommend.recommendation(df, g)),
             "custom_topics": [t[:80] for t in body.custom_topics]}
    if body.mode == "schedule" and body.schedule:
        facts["schedule_by_methodist"] = _shrink_schedule(body.schedule)
    return facts


def _shrink_schedule(sched: dict, limit: int = 4000):
    """Сокращает график до limit символов, всегда оставляя корректные данные (не режет JSON посередине)."""
    def size(o):
        return len(json.dumps(o, ensure_ascii=False))
    if size(sched) <= limit:
        return sched
    # самый длинный список в словаре («rows» и т.п.): оставляем первые элементы, что влезают
    key = max((k for k, v in sched.items() if isinstance(v, list)),
              key=lambda k: len(sched[k]), default=None)
    if key is not None:
        total = len(sched[key])
        base = {k: v for k, v in sched.items() if k != key}
        base.update({"truncated": True, "total_" + key: total})
        lo, hi = 0, total          # бинарный поиск числа элементов, которые влезают
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if size({**base, key: sched[key][:mid]}) <= limit:
                lo = mid
            else:
                hi = mid - 1
        res = {**base, key: sched[key][:lo]}
        if size(res) <= limit:
            return res
    return {"truncated": True, "text": json.dumps(sched, ensure_ascii=False)[:limit]}


class MatchIn(BaseModel):
    titles: list[str] = Field(default_factory=list, max_length=80)
    grade: Optional[str] = Field(default=None, max_length=3)


MATCH_SYSTEM = (
    "Ты помогаешь методисту сопоставить темы уроков из КТП учителя с целями обучения типовой программы. "
    "Тебе дают список тем КТП и список целей (код и название). Для каждой темы КТП выбери ОДИН код цели из списка, "
    "если тема явно про ту же цель, иначе null. Не придумывай коды, бери только из списка. "
    "Ответ — только JSON-объект вида {\"тема КТП\": \"код\" или null} без пояснений."
)


@app.post("/api/match_topics")
def match_topics(body: MatchIn):
    """ИИ сопоставляет названия тем из загруженного КТП с кодами целей. Коды проверяются по списку целей."""
    if not ai_configured():
        raise HTTPException(503, "ИИ не настроен: нет GEMINI_API_KEY или ANTHROPIC_API_KEY на сервере")
    titles = [t.strip()[:160] for t in body.titles if t and t.strip()]
    if not titles:
        raise HTTPException(400, "Нет тем для сопоставления")
    df, g = load_data()
    goals = [{"code": r.goal_code, "title": r.title} for r in g.itertuples()
             if not body.grade or str(r.goal_code).split(".")[0] == body.grade]
    codes = {x["code"] for x in goals}
    text, model = _llm(MATCH_SYSTEM, json.dumps({"ktp_topics": titles, "goals": goals}, ensure_ascii=False), 4000)
    try:
        raw = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        raise HTTPException(502, "ИИ вернул ответ не в том формате")
    return {"matches": {t: (raw.get(t) if raw.get(t) in codes else None) for t in titles}, "source": "ai", "model": model}


@app.post("/api/explain")
def explain(body: ExplainIn):
    """Короткое объяснение выбранного сравнения или графика повторения. Модель видит только данные API."""
    if not ai_configured():
        raise HTTPException(503, "ИИ не настроен: нет GEMINI_API_KEY или ANTHROPIC_API_KEY на сервере")
    if not body.picks and not body.custom_topics:
        raise HTTPException(400, "Не выбрано ни одной темы")
    facts = _facts(body)
    task = ("Объясни методисту, что видно в выбранных темах и изданиях учебника, и дай совет."
            if body.mode == "compare" else
            "Методист собрал график повторения (schedule_by_methodist). Объясни, почему такое распределение часов "
            "разумно или что стоит поправить, опираясь на долю освоивших по темам.")
    system = AI_SYSTEM
    if body.lang == "kk":
        system += (" ВАЖНО: методист выбрал казахский язык интерфейса. Пиши весь ответ на казахском языке "
                   "(кириллица), вместо «Совет:» пиши «Кеңес:». Коды целей и числа оставляй как в JSON.")
    text, model = _llm(system, task + "\n\nДанные (JSON):\n" + json.dumps(facts, ensure_ascii=False), 3000)
    return {"text": text, "model": model, "source": "ai"}
