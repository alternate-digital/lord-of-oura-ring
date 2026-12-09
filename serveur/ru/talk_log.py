"""Figure-eight mode: 30-day conversation log — page /talk and data /talk/data.

The log is written by the host daemon oura-talkd (talk/talklog.py) to $OURA_TALK_LOG
(in the container /data/talk/log.jsonl by default). /oura/talk sits behind the dashboard password
in the reverse proxy (only /oura/ingest/* is exempt). Text is rendered via textContent.
"""
import os
import sys
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "talk"))  # контейнер: /app/talk
import talklog  # noqa: E402
from ru.i18n import page  # noqa: E402

router = APIRouter()


def _path() -> str:
    return os.environ.get("OURA_TALK_LOG", "/data/talk/log.jsonl")


def talk_data(path: str, now=None) -> dict:
    """{"items": [{t, who, text}, …]} — новые сверху, только за talklog.KEEP_DAYS суток."""
    return {"items": list(reversed(talklog.read(path, now=now)))}


@router.get("/talk/data")
def talk_json():
    return talk_data(_path())


@router.get("/talk", response_class=HTMLResponse)
def talk_page():
    return page(PAGE)


PAGE = """<!doctype html><html lang="@@lang@@"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>@@talk.title@@</title>
<style>
:root{--bg:#fff;--fg:#1d1d1f;--mut:#6b6b70;--me:#e8eefc;--bot:#f3f3f5}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--fg:#ececf0;--mut:#9a9aa2;--me:#1d2a44;--bot:#1e1e22}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,-apple-system,sans-serif}
main{max-width:44rem;margin:0 auto;padding:1rem}
h1{font-size:1.4rem;margin:.2rem 0 .3rem}h2{font-size:1rem;margin:1.2rem 0 .4rem;color:var(--mut)}
.mut{color:var(--mut);font-size:.85rem}
.row{display:flex;flex-direction:column;margin:.3rem 0}
.row.me{align-items:flex-end}
.b{max-width:85%;border-radius:.7rem;padding:.4rem .65rem;white-space:pre-wrap;overflow-wrap:anywhere}
.me .b{background:var(--me)}.bot .b{background:var(--bot)}
.t{font-size:.72rem;color:var(--mut);margin:0 .3rem}
</style></head><body><main>
<h1>@@talk.title@@</h1>
<div class="mut">@@talk.intro@@ @@talk.tz@@ @@tz@@.</div>
<div id="s" class="mut">@@page.loading@@</div>
<div id="l"></div>
<script>
function F(s,o){return s.replace(/\\{(\\w+)\\}/g,(m,k)=>o[k]);}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
const D=new Intl.DateTimeFormat(@@js:talk.locale@@,{timeZone:'@@tz@@',day:'numeric',month:'long',weekday:'short'});
const T=new Intl.DateTimeFormat(@@js:talk.locale@@,{timeZone:'@@tz@@',hour:'2-digit',minute:'2-digit'});
fetch('talk/data').then(r=>{if(!r.ok)throw new Error(r.status);return r.json();}).then(d=>{
 const st=document.getElementById('s'),L=document.getElementById('l');
 if(!d.items.length){st.textContent=@@js:talk.empty@@;return;}
 st.textContent=F(@@js:talk.count@@,{n:d.items.length});
 let day='';
 for(const x of d.items){const w=new Date(x.t*1000),dd=D.format(w);
  if(dd!==day){day=dd;L.append(el('h2',null,dd));}
  const r=el('div','row '+(x.who==='me'?'me':'bot'));
  r.append(el('div','b',x.text));
  r.append(el('div','t',(x.who==='me'?@@js:talk.me@@:@@js:talk.bot@@)+' · '+T.format(w)));L.append(r);}
}).catch(e=>{document.getElementById('s').textContent=@@js:page.err@@+e.message;});
</script></main></body></html>"""
