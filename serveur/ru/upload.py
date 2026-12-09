"""GET/PUT /upload — upload an archive (Oura export etc.) to the server from the dashboard.

Access is guarded by the reverse proxy password on /oura/; the route itself checks no token.
The file is streamed to <oura.db dir>/imports/<UTC time>-<safe name>, first as .part;
on error or above MAX_BYTES the partial file is removed. The content is not parsed.
"""
import os
import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ru.i18n import page

MAX_BYTES = 500 * 1024 * 1024

router = APIRouter()

PAGE = """<!doctype html><html lang="@@lang@@"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>@@up.title@@</title>
<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:2rem auto;padding:0 1rem}
button{font-size:1.1rem;padding:.6rem 1.2rem;margin-top:1rem}#s{margin-top:1rem}</style></head>
<body><h1>@@up.title@@</h1><p>@@up.hint@@</p>
<input id="f" type="file"><br><button id="b">@@up.button@@</button><div id="s"></div>
<script>
function F(s,o){return s.replace(/\\{(\\w+)\\}/g,(m,k)=>o[k]);}
const s=document.getElementById('s');
document.getElementById('b').onclick=()=>{
  const f=document.getElementById('f').files[0]; if(!f){s.textContent=@@js:up.none@@;return;}
  const x=new XMLHttpRequest(); x.open('PUT','upload?name='+encodeURIComponent(f.name));
  x.upload.onprogress=e=>{if(e.lengthComputable)s.textContent=F(@@js:up.progress@@,{p:Math.round(e.loaded*100/e.total)});};
  x.onload=()=>{s.textContent=x.status==200?@@js:up.done@@:@@js:up.err@@+x.status+': '+x.responseText;};
  x.onerror=()=>{s.textContent=@@js:up.net@@;};
  x.send(f);
};
</script></body></html>"""


def _dir() -> Path:
    return Path(os.environ.get("OURA_RAW_DB", "/srv/oura/oura.db")).parent / "imports"


def _safe(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "file"
    return base[:80]


@router.get("/upload", response_class=HTMLResponse)
def upload_page():
    return page(PAGE)


@router.put("/upload")
async def upload(request: Request, name: str = "file"):
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{_safe(name)}"
    part = target.with_name(target.name + ".part")
    size = 0
    try:
        with part.open("wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, f"file larger than {MAX_BYTES // (1024 * 1024)} MB")
                fh.write(chunk)
        if size == 0:
            raise HTTPException(400, "empty file")
        part.rename(target)
    finally:
        part.unlink(missing_ok=True)
    return {"saved": target.name, "bytes": size}
