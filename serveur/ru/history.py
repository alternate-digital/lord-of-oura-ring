"""GET /history — sleep history by month and night; GET /history/data — the same data as JSON.

Источник — report.history_nights (ночи кольца + выгрузка Oura). Метки и тренировки
ночи берутся за вечер перед ней (день ночи − 1), как в correlate.
Доступ — пароль Caddy на /oura/ (как у /upload); база открывается только на чтение.
Страница без внешних библиотек; все строки из данных выводятся через textContent.
"""
import json
import re
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from ru.i18n import lang, page, t
from ru.report import _hhmm, _median, _table_exists, history_nights, tod_median

router = APIRouter()

TAGS_RU = {"meditation": "медитация", "nocaffeine": "без кофеина", "caffeine": "кофеин",
           "alcohol": "алкоголь", "airplane": "перелёт", "baby_care": "уход за ребёнком",
           "flu": "болезнь", "sick": "болезнь", "late_meal": "поздний ужин", "workout": "тренировка",
           "stress": "стресс", "travel": "поездка", "sauna": "сауна"}
ACTIVITY_RU = {"walking": "ходьба", "yoga": "йога", "yardwork": "работа во дворе", "other": "другое",
               "hiking": "поход", "cycling": "велосипед", "swimming": "плавание", "houseWork": "домашние дела",
               "motorsport": "мотоспорт", "diskSports": "диск", "coreExercise": "пресс", "dance": "танцы",
               "hockey": "хоккей", "pilates": "пилатес", "flexibility": "растяжка",
               "strengthTraining": "силовая", "gymnastics": "гимнастика", "running": "бег"}


def tag_label(tag: str) -> str:
    """tag_generic_meditation → meditation (ru: медитация); unknown tags lose the tag_<group>_ prefix."""
    short = tag
    for pre in ("tag_generic_", "tag_sleep_", "tag_"):
        if short.startswith(pre):
            short = short[len(pre):]
            break
    return TAGS_RU.get(short, short) if lang() == "ru" else short


def activity_label(a) -> str:
    """Oura activity code → label: strengthTraining → strength training (ru: силовая)."""
    if not a:
        return t("hist.other")
    if lang() == "ru":
        return ACTIVITY_RU.get(a, a)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", a).lower()


def _evening(night: str) -> str:
    return (date.fromisoformat(night) - timedelta(days=1)).isoformat()


def _tags(con, day: str) -> list:
    out = []
    for (raw,) in con.execute("SELECT tags FROM hist_tag WHERE day=? ORDER BY ts, id", (day,)):
        try:
            items = json.loads(raw or "[]")
        except ValueError:
            continue
        for t in items if isinstance(items, list) else []:
            if isinstance(t, str) and tag_label(t) not in out:
                out.append(tag_label(t))
    return out


def _workouts(con, day: str) -> list:
    rows = con.execute("SELECT activity, start_unix, end_unix FROM hist_workout WHERE day=? "
                       "ORDER BY start_unix", (day,)).fetchall()
    return [{"activity": activity_label(a),
             "start": _hhmm(s) if s is not None else None, "end": _hhmm(e) if e is not None else None}
            for a, s, e in rows]


def history_data(con) -> dict:
    """{"months": [...по возрастанию], "nights": [...по возрастанию]}; пустая база или None — пустые списки."""
    if con is None:
        return {"months": [], "nights": []}
    has_tag, has_wo = _table_exists(con, "hist_tag"), _table_exists(con, "hist_workout")
    nights = []
    for h in history_nights(con):
        ev = _evening(h["night"])
        nights.append({**h, "tags": _tags(con, ev) if has_tag else [],
                       "workouts": _workouts(con, ev) if has_wo else []})
    by_month = defaultdict(list)
    for n in nights:
        by_month[n["night"][:7]].append(n)
    months = [{"month": m, "nights": len(ns), "wake_nights": sum(1 for n in ns if n["wakes"]),
               "bedtime": tod_median(n["bedtime"] for n in ns), "wake_time": tod_median(n["wake_time"] for n in ns),
               "total_min": _median(n["total_min"] for n in ns), "hr_min": _median(n["hr_min"] for n in ns),
               "hrv": _median(n["hrv"] for n in ns), "sleep_score": _median(n["sleep_score"] for n in ns),
               "readiness": _median(n["readiness"] for n in ns), "sources": sorted({n["source"] for n in ns})}
              for m, ns in sorted(by_month.items())]
    return {"months": months, "nights": nights}


@router.get("/history/data")
def history_json():
    import oura_web                      # поздний импорт: oura_web подключает этот роутер
    con = oura_web.derived()
    try:
        return history_data(con)
    finally:
        if con is not None:
            con.close()


@router.get("/history", response_class=HTMLResponse)
def history_page():
    return page(PAGE)


PAGE = """<!doctype html><html lang="@@lang@@"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>@@hist.title@@</title>
<style>
:root{--bg:#fff;--fg:#1d1d1f;--mut:#6b6b70;--card:#f3f3f5;--line:#dcdce0;--bar:#e4e4e8;--wake:#d93636;--acc:#3b6fd9}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--fg:#ececf0;--mut:#9a9aa2;--card:#1e1e22;--line:#2e2e34;--bar:#2c2c32;--wake:#ff5a5a;--acc:#7aa2ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,-apple-system,sans-serif}
main{max-width:56rem;margin:0 auto;padding:1rem}
h1{font-size:1.4rem;margin:.2rem 0 .3rem}h2{font-size:1.1rem;margin:1.4rem 0 .5rem}
.mut{color:var(--mut);font-size:.85rem}
.months{display:grid;grid-template-columns:repeat(auto-fill,minmax(10.5rem,1fr));gap:.6rem}
.card{background:var(--card);border-radius:.6rem;padding:.6rem .7rem}
.card b{font-size:1rem}.card div{font-size:.85rem;margin-top:.15rem}
.hot{color:var(--wake);font-weight:600}
.night{border-bottom:1px solid var(--line);padding:.5rem 0;display:grid;
 grid-template-columns:5.2rem 6.6rem 1fr;gap:.2rem .6rem;align-items:center}
.d{font-weight:600}.t{font-variant-numeric:tabular-nums}
.bar{position:relative;height:.8rem;background:var(--bar);border-radius:.3rem;overflow:hidden}
.bar span{position:absolute;top:0;bottom:0;background:var(--wake)}
.meta{grid-column:1/-1;font-size:.85rem;color:var(--mut)}
.chip{display:inline-block;background:var(--card);border-radius:.8rem;padding:0 .45rem;margin:.1rem .25rem 0 0;color:var(--fg)}
.axis{display:flex;justify-content:space-between;font-size:.72rem;color:var(--mut);margin-left:12.4rem}
@media (max-width:30rem){.night{grid-template-columns:4.6rem 1fr}.bar{grid-column:1/-1}.axis{margin-left:0}}
</style></head><body><main>
<h1>@@hist.title@@</h1>
<div class="mut">@@hist.intro@@</div>
<div id="s" class="mut">@@page.loading@@</div>
<h2>@@hist.by_month@@</h2><div id="m" class="months"></div>
<h2>@@hist.by_night@@</h2><div class="axis"><span>0:30</span><span>1:30</span><span>2:30</span><span>3:30</span></div><div id="n"></div>
<script>
const LANG='@@lang@@',MON=@@js:hist.months@@.split('|'),MS=@@js:hist.mon_short@@.split('|');
function F(s,o){return s.replace(/\\{(\\w+)\\}/g,(m,k)=>o[k]);}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function hm(min){if(min==null)return '—';const m=Math.round(min);return Math.floor(m/60)+':'+String(m%60).padStart(2,'0');}
function v(x,suf){return x==null?'—':Math.round(x)+(suf||'');}
function tod(s){const [h,m]=s.split(':').map(Number);return h*60+m;}
function seg(w){let a=tod(w.start)-30,b=tod(w.end)-30;if(b<a)b+=1440;a=Math.max(0,a);b=Math.min(180,b);
 if(b<=a)return null;const s=el('span');s.style.left=(a/180*100)+'%';s.style.width=((b-a)/180*100)+'%';
 s.title=w.start+'–'+w.end+' ('+Math.round(w.min)+' '+@@js:hist.min@@+')';return s;}
function dd(s){const p=s.split('-');return LANG=='ru'?p[2]+'.'+p[1]:MS[+p[1]-1]+' '+p[2];}
fetch('history/data').then(r=>{if(!r.ok)throw new Error(r.status);return r.json();}).then(d=>{
 const st=document.getElementById('s');
 if(!d.nights.length){st.textContent=@@js:hist.empty@@;return;}
 const w=d.nights.filter(n=>n.wakes.length).length;
 st.textContent=F(@@js:hist.stat@@,{n:d.nights.length,w:w,p:Math.round(w*100/d.nights.length)});
 const M=document.getElementById('m');
 for(const m of d.months){const c=el('div','card');const [y,mo]=m.month.split('-');
  c.append(el('b',null,MON[+mo-1]+' '+y));
  const p=el('div');p.append(@@js:hist.wakes@@);p.append(el('span',m.wake_nights?'hot':null,F(@@js:hist.of@@,{a:m.wake_nights,b:m.nights})));c.append(p);
  c.append(el('div',null,F(@@js:hist.bed_wake@@,{b:m.bedtime||'—',w:m.wake_time||'—'})));
  c.append(el('div',null,F(@@js:hist.sleep@@,{v:hm(m.total_min)})));
  c.append(el('div',null,F(@@js:hist.hr@@,{hr:v(m.hr_min),hrv:v(m.hrv)})));
  if(m.sleep_score!=null||m.readiness!=null)c.append(el('div',null,F(@@js:hist.scores@@,{s:v(m.sleep_score),r:v(m.readiness)})));
  if(m.sources.length>1)c.append(el('div','mut',@@js:hist.both@@));M.append(c);}
 const N=document.getElementById('n');
 for(const n of d.nights.slice().reverse()){const r=el('div','night');
  r.append(el('div','d',dd(n.night)));
  r.append(el('div','t',(n.bedtime||'—')+'–'+(n.wake_time||'—')));
  const b=el('div','bar');for(const x of n.wakes){const s=seg(x);if(s)b.append(s);}r.append(b);
  const meta=el('div','meta');
  meta.append(F(@@js:hist.sleep@@,{v:hm(n.total_min)})+(n.sleep_score!=null?' · '+F(@@js:hist.m_score@@,{v:n.sleep_score}):'')+
   (n.readiness!=null?' · '+F(@@js:hist.m_ready@@,{v:n.readiness}):'')+' · '+F(@@js:hist.m_hr@@,{v:v(n.hr_min)})+' · HRV '+v(n.hrv)+' · '+(n.source=='ring'?@@js:hist.src_ring@@:'Oura'));
  for(const t of n.tags)meta.append(el('span','chip',t));
  for(const x of n.workouts)meta.append(el('span','chip',x.activity+(x.start?' '+x.start+(x.end?'–'+x.end:''):'')));
  r.append(meta);N.append(r);}
}).catch(e=>{document.getElementById('s').textContent=@@js:page.err@@+e.message;});
</script></main></body></html>"""
