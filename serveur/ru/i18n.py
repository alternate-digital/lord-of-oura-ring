"""Time zone and report language.

TZ (IANA name, default UTC) sets the local day used for nights, steps and
cards; OURA_LANG (en | ru, default en) picks the catalogue for user-facing
text. Both are read on every call, so a change of environment takes effect
without re-importing modules.
"""
import json
import os
import re
from html import escape as html_escape
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

LANGS = ("en", "ru")


def tz() -> ZoneInfo:
    name = os.environ.get("TZ") or "UTC"
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def lang() -> str:
    v = (os.environ.get("OURA_LANG") or "").strip().lower()
    return v if v in LANGS else "en"


def _cat():
    return RU if lang() == "ru" else EN


def t(key: str, **kw) -> str:
    s = _cat().get(key, EN.get(key, key))
    return s.format(**kw) if kw else s


def plural(key: str, n: int) -> str:
    """Word form for n: RU has three forms (1 / 2–4 / 5+), EN two."""
    forms = t("plural." + key).split("|")
    if lang() == "ru" and len(forms) == 3:
        n = abs(int(n))
        if n % 10 == 1 and n % 100 != 11:
            return forms[0]
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return forms[1]
        return forms[2]
    return forms[0] if abs(int(n)) == 1 else forms[-1]


def dm(d: date) -> str:
    """Short day label: 08.12 (ru) or Dec 08 (en)."""
    return f"{d:%d.%m}" if lang() == "ru" else f"{EN_MONTHS[d.month - 1]} {d:%d}"


_SLOT = re.compile(r"@@(js:)?([A-Za-z_][\w.]*)@@")


def page(html: str) -> str:
    """Fill @@key@@ (HTML-escaped text), @@js:key@@ (JS string literal), @@lang@@ and @@tz@@."""
    def sub(m):
        js, key = m.group(1), m.group(2)
        if key == "lang":
            v = lang()
        elif key == "tz":
            v = tz().key
        else:
            v = t(key)
        if js:
            return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")
        return html_escape(v)
    return _SLOT.sub(sub, html)


def decimal(x: float, digits: int = 1) -> str:
    """Number with the decimal separator of the language."""
    s = f"{x:.{digits}f}"
    return s.replace(".", ",") if lang() == "ru" else s


EN_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

EN = {
    "unit.min": "{n} min",
    "unit.h": "{h} h",
    "unit.h_min": "{h} h {m} min",
    "plural.nights": "night|nights",
    "plural.days": "day|days",
    # scores
    "contrib.rhr": "resting heart rate",
    "contrib.hrv_balance": "HRV balance",
    "contrib.previous_day_activity": "previous day activity",
    "contrib.recovery_index": "recovery index",
    "contrib.sleep": "sleep",
    "contrib.sleep_balance": "sleep balance",
    "contrib.sleep_regularity": "sleep regularity",
    "contrib.temperature": "temperature",
    "rating.optimal": "optimal",
    "rating.good": "good",
    "rating.attention": "pay attention",
    "calibration": "calibration: {k} more {nights} needed",
    "plan.no_data": "no data for a plan",
    "plan.none": "no separate break needed — only on signals",
    "plan.break": "break 13:00–15:00: nap up to 20 min or yoga nidra 20 min",
    "plan.nap": "nap up to 20 min before 15:00",
    "plan.nidra": "yoga nidra or meditation 16:00–18:00",
    "plan.no_hard": "no intense workout today",
    "reason.readiness": "readiness {n}",
    "reason.debt": "sleep debt {n} min",
    "reason.no_debt": "no sleep debt",
    "reason.no_data": "no data",
    "reason.illness": "signs of illness",
    # illness
    "ill.advice": "reduce load, go to bed earlier, keep an eye on it",
    "ill.temp": "temperature {v} °C",
    "ill.hr": "resting HR {v}",
    "ill.hrv": "HRV {v} %",
    "ill.text": "looks like a cold coming on: {parts} — {advice}",
    "ill.two_nights": "2 nights",
    "ill.strong": "temperature ≥ +1.0",
    # report: missing data
    "miss.stages": "no sleep stages — wake-ups 0:30–3:30 not counted",
    "miss.battery": "no ring battery data",
    "miss.steps": "no steps for 3 h before bed (the ring sent no activity)",
    "miss.screen": "no screen data for the evening (the phone sent none)",
    "miss.diary": "no diary answers for {day}",
    # notify events
    "ev.night": "[oura] night {d} ready",
    "ev.night_partial": "[oura] night {d} ready (incomplete data)",
    "ev.night_fix": "[oura] night {d} update: woke up at {hm}",
    "ev.night_sync": "[oura] night {d}: sync the ring",
    "ev.diary": "[oura] diary {d}: {note}",
    "ev.diary_remind": "[oura] diary {d} not filled",
    "ev.diary_ask": "How was your evening? A couple of answers for your sleep",
    "ev.diary_ask_streak": "Streak {n} {days}",
    "ev.diary_ask_tired": "For the evening: {rule}",
    "ev.steps": "[oura] steps by {h}:00: ",
    "ev.steps_none": "no data for today",
    "ev.steps_at": " (data as of {t})",
    "ev.steps_body": "{steps}{k}{at}, activity: low {low}, medium {mid}, high {high}",
    "ev.steps_points": ", points today {n}, {m} of {g} this week",
    "ev.ring_k": " (ring ×{k})",
    "ev.stress": "[oura] stress {a}–{b}, HR {hr} at resting norm {base} → meditation 10 min",
    "ev.break_plan": "[oura] break: per the morning plan ({reason}) → nap up to 20 min or yoga nidra 20 min",
    "ev.break_screen": "[oura] break: screen {dur} without a pause → {what}",
    "ev.nap": "nap up to 20 min",
    "ev.nidra": "yoga nidra 20 min",
    "ev.card_day": "[oura] day card {d}",
    "ev.card_week": "[oura] week card {a}–{b}",
    "ev.week_review": "[oura] week review {a}–{b}",
    "ev.act_goal": "[oura] activity: weekly goal reached: {n} points. Well done!",
    "ev.act_third": "[oura] activity: a third of the week has passed, {n} of {g} points so far",
    "ev.act_half": "[oura] activity: half of the week has passed, {n} of {g} points so far",
    "ev.act_3q": "[oura] activity: three quarters of the week have passed, {n} of {g} points so far",
    "ev.walk": "[oura] time for a walk: 2 h without movement, {n} of {g} points this week",
    "ev.food": "[oura] food {d}",
    "ev.food_guests": "Guests today. Your rule: {rule}",
    "ev.food_guests_plain": "Guests today.",
    "ev.food_risk": "Tough day: {reasons}. For the evening: {rule}",
    "ev.food_risk_plain": "Tough day: {reasons}",
    "ev.food_party": "Plan — {l}, how is it going?",
    "ev.food_weight": "Step on the scale in the morning — it takes 5 seconds",
    "food.muscle_warning": "lean mass is dropping faster than fat — add protein and strength training twice a week",
    "ev.streak_wait": "Streak of {n} {days} is waiting for the diary",
    "ev.streak_milestone": "Streak of {n} {days} 🔥",
    "ev.applog": "[oura] app log {name}",
    # alerts: лента приложения (ru.alerts)
    "al.night": "Morning review is ready",
    "al.night_text": "sleep score {s}, readiness {r}",
    "al.night_plain": "open the morning review",
    "al.night_fix": "Morning review updated",
    "al.night_fix_text": "woke up at {hm} — open the review",
    "al.night_sync": "Sync the ring",
    "al.night_sync_text": "tap “Refresh” to build the morning review",
    "al.stress": "Stress",
    "al.break": "Break",
    "al.steps": "Steps",
    "al.act_goal": "Weekly goal",
    "al.act_behind": "Activity",
    "al.walk": "Time for a walk",
    "al.food_guests": "Guests",
    "al.food_risk": "Tough day",
    "al.food_party": "Party",
    "al.food_weight": "Weight",
    "al.streak_wait": "Streak",
    "al.diary_ask": "Evening diary",
    "al.streak_milestone": "Streak",
    "al.pfx.act": "activity: ",
    "al.pfx.walk": "time for a walk: ",
    "ig.wd": "Mon|Tue|Wed|Thu|Fri|Sat|Sun",
    "ig.eq_norm": "= norm {n}",
    "ig.vs_norm": "{arrow} {d} vs norm {n}",
    "ig.norm": "norm {v}",
    "ig.sleep": "Sleep",
    "ig.slept": "Slept",
    "ig.bedtime": "Bedtime",
    "ig.wake": "Wake-up",
    "ig.sleep_score": "Sleep score",
    "ig.readiness": "Readiness",
    "ig.prelim": ", prelim.",
    "ig.scores": "Scores",
    "ig.hr_hrv": "HR and HRV",
    "ig.rhr": "Resting HR",
    "ig.bpm": "{n} bpm",
    "ig.ms": "{n} ms",
    "ig.steps_for": "Steps on {d}",
    "ig.steps": "Steps",
    "ig.activity": "Activity",
    "ig.activity_sub": "low + medium + high",
    "ig.activity_min": "Activity minutes",
    "ig.low": "low",
    "ig.mid": "medium",
    "ig.high": "high",
    "ig.stress": "Stress",
    "ig.stress_line": "{a}–{b}, HR {hr} at norm {base}",
    "ig.stress_none": "none",
    "ig.day_title": "Ring · {d}, {wd}",
    "ig.as_usual": "as usual",
    "ig.more_norm": "{d} more than norm",
    "ig.less_norm": "{d} less than norm",
    "ig.sleep_h": "Sleep, h",
    "ig.norm_h": " · norm {v} h",
    "ig.score_n": "score {n}",
    "ig.best": "Best night",
    "ig.worst": "Worst night",
    "ig.usual_bed": "Usual bedtime",
    "ig.summary": "Summary",
    "ig.avg_sleep": "average sleep {d}",
    "ig.avg_steps": "average steps {n}",
    "ig.takeaway": "Takeaway",
    "ig.week_title": "Week {a}–{b}",
    "ig.stress_title": "Stress · {d}",
    "ig.stress_title_span": "Stress · {d}, {a}–{b}",
    "ig.total": "Summary",
    "ig.st_zones": "stress {a}, recovery {b}",
    "ig.st_none": "no data {a}, moving {b}",
    "ig.st_hrv": "HRV in {p} % of windows; grey — no HR or movement",
    "page.loading": "Loading…",
    "page.err": "Load error: ",
    "hist.title": "Sleep history",
    "hist.intro": "Awakenings of 10 min or more in the 0:30–3:30 window are red. Monthly medians. Sleep and readiness scores use the Oura scale: nights from the Oura export carry Oura's scores, ring nights carry ours. Each night shows its source.",
    "hist.by_month": "By month",
    "hist.by_night": "By night",
    "hist.months": "January|February|March|April|May|June|July|August|September|October|November|December",
    "hist.mon_short": "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec",
    "hist.min": "min",
    "hist.empty": "No data yet: upload an Oura export or wait for nights from the ring.",
    "hist.stat": "Nights: {n}, with awakenings: {w} ({p}%).",
    "hist.wakes": "awakenings: ",
    "hist.of": "{a} of {b}",
    "hist.bed_wake": "bedtime {b}, wake {w}",
    "hist.sleep": "sleep {v}",
    "hist.hr": "HR {hr}, HRV {hrv}",
    "hist.scores": "sleep score {s}, readiness {r}",
    "hist.both": "ring and Oura",
    "hist.m_score": "score {v}",
    "hist.m_ready": "readiness {v}",
    "hist.m_hr": "HR {v}",
    "hist.src_ring": "ring",
    "hist.other": "other",
    "up.title": "Upload archive",
    "up.hint": "Pick a file (for example, data.zip from Oura) and press Upload.",
    "up.button": "Upload",
    "up.none": "No file selected",
    "up.progress": "Uploaded {p}%",
    "up.done": "Done: the file is on the server, you can close this page.",
    "up.err": "Error ",
    "up.net": "Network error, please try again",
    "talk.title": "Conversations with the assistant",
    "talk.intro": "Figure-eight mode: recognised phrases and the assistant's replies for 30 days, newest first.",
    "talk.tz": "Time zone:",
    "talk.empty": "Nothing yet: a conversation opens with a figure eight on the glass or the Talk to the assistant button.",
    "talk.count": "Entries: {n}.",
    "talk.me": "me",
    "talk.bot": "assistant",
    "talk.locale": "en-GB",
}

RU = {
    "unit.min": "{n} мин",
    "unit.h": "{h} ч",
    "unit.h_min": "{h} ч {m} мин",
    "plural.nights": "ночь|ночи|ночей",
    "plural.days": "день|дня|дней",
    "contrib.rhr": "пульс покоя",
    "contrib.hrv_balance": "баланс HRV",
    "contrib.previous_day_activity": "активность накануне",
    "contrib.recovery_index": "восстановление пульса",
    "contrib.sleep": "сон",
    "contrib.sleep_balance": "баланс сна",
    "contrib.sleep_regularity": "регулярность сна",
    "contrib.temperature": "температура",
    "rating.optimal": "оптимально",
    "rating.good": "хорошо",
    "rating.attention": "обратить внимание",
    "calibration": "калибровка: нужно ещё {k} {nights}",
    "plan.no_data": "нет данных для плана",
    "plan.none": "отдельного перерыва не нужно — только по сигналам",
    "plan.break": "перерыв 13:00–15:00: сон до 20 мин или нидра 20 мин",
    "plan.nap": "сон до 20 мин до 15:00",
    "plan.nidra": "нидра или медитация 16:00–18:00",
    "plan.no_hard": "интенсивную тренировку не планировать",
    "reason.readiness": "готовность {n}",
    "reason.debt": "недосып {n} мин",
    "reason.no_debt": "недосыпа нет",
    "reason.no_data": "нет данных",
    "reason.illness": "признаки болезни",
    "ill.advice": "снизьте нагрузку, ложитесь раньше, понаблюдайте",
    "ill.temp": "температура {v} °C",
    "ill.hr": "пульс покоя {v}",
    "ill.hrv": "HRV {v} %",
    "ill.text": "похоже на начало простуды: {parts} — {advice}",
    "ill.two_nights": "2 ночи",
    "ill.strong": "температура ≥ +1,0",
    "miss.stages": "нет стадий сна — пробуждения 0:30–3:30 не посчитаны",
    "miss.battery": "нет данных о заряде кольца",
    "miss.steps": "нет шагов за 3 ч до сна (кольцо не отдало активность)",
    "miss.screen": "нет данных экрана за вечер (телефон не прислал)",
    "miss.diary": "нет ответов дневника за {day}",
    "ev.night": "[oura] ночь {d} готова",
    "ev.night_partial": "[oura] ночь {d} готова (данные неполные)",
    "ev.night_fix": "[oura] поправка ночи {d}: подъём {hm}",
    "ev.night_sync": "[oura] ночь {d}: синхронизируй кольцо",
    "ev.diary": "[oura] дневник {d}: {note}",
    "ev.diary_remind": "[oura] дневник {d} не заполнен",
    "ev.diary_ask": "Как прошёл вечер? Пара ответов для сна",
    "ev.diary_ask_streak": "Серия {n} {days}",
    "ev.diary_ask_tired": "На вечер: {rule}",
    "ev.steps": "[oura] шаги к {h}:00: ",
    "ev.steps_none": "нет данных за сегодня",
    "ev.steps_at": " (данные на {t})",
    "ev.steps_body": "{steps}{k}{at}, активность: лёгкая {low}, средняя {mid}, высокая {high}",
    "ev.steps_points": ", баллы сегодня {n}, за неделю {m} из {g}",
    "ev.ring_k": " (кольцо ×{k})",
    "ev.stress": "[oura] стресс {a}–{b}, пульс {hr} при норме покоя {base} → медитация 10 мин",
    "ev.break_plan": "[oura] перерыв: по утреннему плану ({reason}) → сон до 20 мин или нидра 20 мин",
    "ev.break_screen": "[oura] перерыв: экран {dur} без паузы → {what}",
    "ev.nap": "сон до 20 мин",
    "ev.nidra": "нидра 20 мин",
    "ev.card_day": "[oura] инфографика дня {d}",
    "ev.card_week": "[oura] инфографика недели {a}–{b}",
    "ev.week_review": "[oura] выводы недели {a}–{b}",
    "ev.act_goal": "[oura] активность: цель недели выполнена: {n} баллов. Молодец!",
    "ev.act_third": "[oura] активность: прошла треть недели, а набрано {n} из {g}",
    "ev.act_half": "[oura] активность: прошла половина недели, а набрано {n} из {g}",
    "ev.act_3q": "[oura] активность: прошли три четверти недели, а набрано {n} из {g}",
    "ev.walk": "[oura] пора прогуляться: 2 ч без движения, за неделю {n} из {g} баллов",
    "ev.food": "[oura] питание {d}",
    "ev.food_guests": "Сегодня гости. Ваше правило: {rule}",
    "ev.food_guests_plain": "Сегодня гости.",
    "ev.food_risk": "Трудный день: {reasons}. На вечер: {rule}",
    "ev.food_risk_plain": "Трудный день: {reasons}",
    "ev.food_party": "План — {l}, как идёт?",
    "ev.food_weight": "Взвеситесь утром — это 5 секунд",
    "food.muscle_warning": "сухая масса уходит быстрее жира — добавьте белок и силовые 2 раза в неделю",
    "ev.streak_wait": "Серия {n} {days} ждёт дневника",
    "ev.streak_milestone": "Серия {n} {days} 🔥",
    "ev.applog": "[oura] журнал приложения {name}",
    "al.night": "Утренний разбор готов",
    "al.night_text": "оценка сна {s}, готовность {r}",
    "al.night_plain": "открой утренний разбор",
    "al.night_fix": "Утренний разбор обновлён",
    "al.night_fix_text": "подъём в {hm} — открой разбор",
    "al.night_sync": "Синхронизируй кольцо",
    "al.night_sync_text": "нажми «Обновить», чтобы собрать утренний разбор",
    "al.stress": "Стресс",
    "al.break": "Перерыв",
    "al.steps": "Шаги",
    "al.act_goal": "Цель недели",
    "al.act_behind": "Активность",
    "al.walk": "Пора прогуляться",
    "al.food_guests": "Гости",
    "al.food_risk": "Трудный день",
    "al.food_party": "Застолье",
    "al.food_weight": "Вес",
    "al.streak_wait": "Серия",
    "al.diary_ask": "Вечерний дневник",
    "al.streak_milestone": "Серия",
    "al.pfx.act": "активность: ",
    "al.pfx.walk": "пора прогуляться: ",
    "ig.wd": "пн|вт|ср|чт|пт|сб|вс",
    "ig.eq_norm": "= норме {n}",
    "ig.vs_norm": "{arrow} {d} к норме {n}",
    "ig.norm": "норма {v}",
    "ig.sleep": "Сон",
    "ig.slept": "Спал",
    "ig.bedtime": "Отбой",
    "ig.wake": "Подъём",
    "ig.sleep_score": "Оценка сна",
    "ig.readiness": "Готовность",
    "ig.prelim": ", предв.",
    "ig.scores": "Оценки",
    "ig.hr_hrv": "Пульс и HRV",
    "ig.rhr": "Пульс покоя",
    "ig.bpm": "{n} уд/мин",
    "ig.ms": "{n} мс",
    "ig.steps_for": "Шаги за {d}",
    "ig.steps": "Шаги",
    "ig.activity": "Активность",
    "ig.activity_sub": "лёгкая + средняя + высокая",
    "ig.activity_min": "Минуты активности",
    "ig.low": "лёгкая",
    "ig.mid": "средняя",
    "ig.high": "высокая",
    "ig.stress": "Стресс",
    "ig.stress_line": "{a}–{b}, пульс {hr} при норме {base}",
    "ig.stress_none": "не было",
    "ig.day_title": "Кольцо · {d}, {wd}",
    "ig.as_usual": "как обычно",
    "ig.more_norm": "на {d} больше нормы",
    "ig.less_norm": "на {d} меньше нормы",
    "ig.sleep_h": "Сон, ч",
    "ig.norm_h": " · норма {v} ч",
    "ig.score_n": "оценка {n}",
    "ig.best": "Лучшая ночь",
    "ig.worst": "Худшая ночь",
    "ig.usual_bed": "Обычный отбой",
    "ig.summary": "Итоги",
    "ig.avg_sleep": "сон в среднем {d}",
    "ig.avg_steps": "шаги в среднем {n}",
    "ig.takeaway": "Вывод",
    "ig.week_title": "Неделя {a}–{b}",
    "ig.stress_title": "Стресс · {d}",
    "ig.stress_title_span": "Стресс · {d}, {a}–{b}",
    "ig.total": "Итог",
    "ig.st_zones": "в стрессе {a}, в восстановлении {b}",
    "ig.st_none": "без данных {a}, в движении {b}",
    "ig.st_hrv": "HRV в {p} % окон, серым — нет пульса или движение",
    "page.loading": "Загрузка…",
    "page.err": "Ошибка загрузки: ",
    "hist.title": "История сна",
    "hist.intro": "Пробуждения ≥ 10 мин в окне 0:30–3:30 — красным. Медианы по месяцу. Оценки сна и готовности — по шкале Oura: у ночей выгрузки — от Oura, у ночей кольца — наши. Источник подписан у каждой ночи.",
    "hist.by_month": "По месяцам",
    "hist.by_night": "По ночам",
    "hist.months": "январь|февраль|март|апрель|май|июнь|июль|август|сентябрь|октябрь|ноябрь|декабрь",
    "hist.mon_short": "янв|фев|мар|апр|май|июн|июл|авг|сен|окт|ноя|дек",
    "hist.min": "мин",
    "hist.empty": "Нет данных: загрузите выгрузку Oura или дождитесь ночей с кольца.",
    "hist.stat": "Ночей: {n}, с пробуждениями: {w} ({p} %).",
    "hist.wakes": "пробуждения: ",
    "hist.of": "{a} из {b}",
    "hist.bed_wake": "отбой {b}, подъём {w}",
    "hist.sleep": "сон {v}",
    "hist.hr": "пульс {hr}, HRV {hrv}",
    "hist.scores": "оценка сна {s}, готовность {r}",
    "hist.both": "кольцо и Oura",
    "hist.m_score": "оценка {v}",
    "hist.m_ready": "готовность {v}",
    "hist.m_hr": "пульс {v}",
    "hist.src_ring": "кольцо",
    "hist.other": "другое",
    "up.title": "Загрузка архива",
    "up.hint": "Выберите файл (например, data.zip из Oura) и нажмите «Загрузить».",
    "up.button": "Загрузить",
    "up.none": "Файл не выбран",
    "up.progress": "Загружено {p} %",
    "up.done": "Готово: файл на сервере, можно закрыть страницу.",
    "up.err": "Ошибка ",
    "up.net": "Ошибка сети, попробуйте ещё раз",
    "talk.title": "Разговоры с ассистентом",
    "talk.intro": "Режим «восьмёрка»: распознанные фразы и ответы ассистента за 30 дней, новые сверху.",
    "talk.tz": "Часовой пояс:",
    "talk.empty": "Пока пусто: разговор открывается восьмёркой по стеклу или кнопкой «Говорить с ассистентом».",
    "talk.count": "Записей: {n}.",
    "talk.me": "я",
    "talk.bot": "ассистент",
    "talk.locale": "ru-RU",
}
