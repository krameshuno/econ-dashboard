"""Build docs/index.html: a fast, pre-built copy of the Streamlit dashboard.

The page is made by running app.py against a stand-in for Streamlit that records every
heading, caption, metric, table, and D3 chart instead of drawing them, then writing it all
into one HTML file. The charts are the same D3 code as the app, so the two stay in step
without keeping a second copy of the dashboard. Widgets keep their default values (the
date range is the app's default, the last few years).

Run:  python build_site.py      (writes docs/index.html)
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import runpy
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "index.html"

try:
    import markdown as _md
except ImportError:          # tiny fallback for **bold**, *italics* and links
    _md = None


def md(text: str) -> str:
    text = str(text)
    if _md:
        return _md.markdown(text)
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', t)
    return f"<p>{t}</p>"


class _Stop(Exception):
    pass


class Box:
    """One place on the page (the page itself, a tab, a column, an expander)."""

    def __init__(self, kind="box", label=""):
        self.kind, self.label, self.items = kind, label, []

    # context manager: module-level st.* calls go to the innermost open box
    def __enter__(self):
        _stack.append(self)
        return self

    def __exit__(self, *exc):
        _stack.pop()
        return False

    def add(self, piece):
        self.items.append(piece)
        return piece

    # ---- elements ----
    def title(self, t, *a, **k): self.add(f"<h1>{html.escape(str(t))}</h1>")
    def header(self, t, *a, **k): self.add(f"<h2>{html.escape(str(t))}</h2>")
    def subheader(self, t, *a, **k): self.add(f"<h3>{html.escape(str(t))}</h3>")
    def caption(self, t, *a, **k): self.add(f'<div class="cap">{md(t)}</div>')
    def markdown(self, t, *a, **k): self.add(f'<div class="md">{md(t)}</div>')
    write = markdown
    def info(self, t, *a, **k): self.add(f'<div class="info">{md(t)}</div>')
    warning = info
    def divider(self, *a, **k): self.add("<hr>")
    def html(self, t, *a, **k): self.add(str(t))
    def badge(self, t, color="blue", **k): self.add(f'<span class="badge {color}">{html.escape(str(t))}</span>')

    def metric(self, label, value, delta=None, delta_color="normal", help=None, **k):
        d = ""
        if delta not in (None, ""):
            ds = str(delta)
            cls = "off" if delta_color == "off" else ("neg" if ds.strip().startswith("-") else "pos")
            if delta_color == "inverse":
                cls = {"pos": "neg", "neg": "pos"}.get(cls, cls)
            d = f'<div class="delta {cls}">{html.escape(ds)}</div>'
        tip = f' title="{html.escape(str(help))}"' if help else ""
        self.add(f'<div class="metric"{tip}><div class="ml">{html.escape(str(label))}</div>'
                 f'<div class="mv">{html.escape(str(value))}</div>{d}</div>')

    def dataframe(self, data, *a, **k):
        try:
            if type(data).__name__ == "Styler":
                _n = getattr(Box, "_tid", 0) + 1
                Box._tid = _n
                t = data.set_uuid(f"t{_n}").hide(axis="index").to_html()
            else:
                t = data.to_html(index=False, border=0, na_rep="", float_format=lambda v: f"{v:,.2f}")
        except Exception:
            t = html.escape(str(data))
        self.add(f'<div class="tbl">{t}</div>')
    table = dataframe

    def iframe(self, doc, height=300, **k):
        self.add(f'<iframe loading="lazy" style="height:{int(height)}px" srcdoc="{html.escape(doc, quote=True)}"></iframe>')

    # ---- layout ----
    def columns(self, spec, *a, **k):
        n = spec if isinstance(spec, int) else len(spec)
        cols = [Box("col") for _ in range(n)]
        self.add(("cols", cols))
        return cols

    def tabs(self, labels):
        tabs = [Box("tab", l) for l in labels]
        self.add(("tabs", tabs))
        return tabs

    def expander(self, label, expanded=False, **k):
        b = Box("exp", label)
        self.add(("exp", b))
        return b

    def container(self, border=False, **k):
        b = Box("card" if border else "box")
        self.add(("box", b))
        return b

    def empty(self, *a, **k):
        return self.container()

    # ---- widgets: keep the app's defaults ----
    def slider(self, label, min_value=None, max_value=None, value=None, *a, **k):
        return value if value is not None else min_value

    def selectbox(self, label, options, index=0, *a, **k):
        options = list(options)
        return options[index] if options and index is not None else None

    def radio(self, label, options, index=0, *a, **k): return self.selectbox(label, options, index)
    def multiselect(self, label, options, default=None, *a, **k): return list(default or [])
    def checkbox(self, label, value=False, *a, **k): return value
    def toggle(self, label, value=False, *a, **k): return value
    def download_button(self, *a, **k): return False
    def button(self, *a, **k): return False

    def __getattr__(self, name):          # anything else Streamlit has: ignore quietly
        return lambda *a, **k: None

    # ---- output ----
    def render(self) -> str:
        out = []
        for it in self.items:
            if isinstance(it, str):
                out.append(it)
                continue
            kind, val = it
            if kind == "cols":
                out.append('<div class="cols">' + "".join(f'<div class="col">{c.render()}</div>' for c in val) + "</div>")
            elif kind == "tabs":
                btns = "".join(f'<button class="tb{" on" if i == 0 else ""}" data-i="{i}">{html.escape(t.label)}</button>'
                               for i, t in enumerate(val))
                panes = "".join(f'<section class="pane{" on" if i == 0 else ""}">{t.render()}</section>'
                                for i, t in enumerate(val))
                out.append(f'<nav class="tabs">{btns}</nav>{panes}')
            elif kind == "exp":
                out.append(f'<details><summary>{html.escape(val.label)}</summary>{val.render()}</details>')
            else:
                out.append(f'<div class="{val.kind}">{val.render()}</div>')
        return "".join(out)


_page = Box("page")
_sidebar = Box("sidebar")
_stack: list[Box] = [_page]


def _fake_streamlit() -> types.ModuleType:
    st = types.ModuleType("streamlit")

    def top():
        return _stack[-1]

    for name in ["title", "header", "subheader", "caption", "markdown", "write", "info", "warning",
                 "divider", "html", "badge", "metric", "dataframe", "table", "iframe", "columns", "tabs",
                 "expander", "container", "empty", "slider", "selectbox", "radio", "multiselect",
                 "checkbox", "toggle", "download_button", "button"]:
        setattr(st, name, (lambda n: lambda *a, **k: getattr(top(), n)(*a, **k))(name))

    def cache_data(fn=None, **k):
        return fn if fn else (lambda f: f)

    def stop():
        raise _Stop()

    st.cache_data = cache_data
    st.cache_resource = cache_data
    st.stop = stop
    st.set_page_config = lambda *a, **k: None
    st.sidebar = _sidebar
    st.session_state = {}
    st.__getattr__ = lambda name: (lambda *a, **k: None)
    comps = types.ModuleType("streamlit.components")
    v1 = types.ModuleType("streamlit.components.v1")
    v1.html = lambda doc, height=300, **k: top().iframe(doc, height)
    comps.v1 = v1
    st.components = comps
    sys.modules["streamlit.components"] = comps
    sys.modules["streamlit.components.v1"] = v1
    return st



# "● Data last checked …" under the title: the last successful data update, read live from GitHub
# Actions. Green within two hours (cron-job.org starts it every hour), gray otherwise.
LIVE_LINE = ('<p class="live" id="live-status" role="status">Data last checked …</p>'
             '<style>.live{margin:-6px 0 10px;color:#A8A8A8;font-size:.85rem}'
             '.live.on::before{content:"●";color:#24a148;margin-right:6px}'
             '.live.off::before{content:"●";color:#6f6f6f;margin-right:6px}</style>'
             """<script>(async function live(){const el=document.getElementById("live-status");if(!el)return;
const ny=d=>new Date(d).toLocaleString("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});
const allowed=()=>{const n=new Date(new Date().toLocaleString("en-US",{timeZone:"America/New_York"}));const d=n.getDay();
return 2;};
try{const r=await fetch("https://api.github.com/repos/krameshuno/econ-dashboard/actions/workflows/update_data.yml/runs?per_page=1&status=success");
const run=(await r.json()).workflow_runs?.[0];if(!run)throw 0;const ok=(Date.now()-new Date(run.updated_at))<allowed()*3600e3;
const nx=new Date();nx.setSeconds(0,0);if(nx.getMinutes()>=15)nx.setHours(nx.getHours()+1);nx.setMinutes(15);
el.textContent=`Data last checked ${ny(run.updated_at)} · next check about ${nx.toLocaleTimeString("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"})} (every hour)`;el.className="live "+(ok?"on":"off");
el.title=ok?"Checked within the last two hours":"No successful check in the last two hours";}
catch(e){el.textContent="Data: checked for new data every hour";el.className="live off";}
setTimeout(live,5*60*1000);})();</script>""")

CSS = """
:root{color-scheme:dark}
body{margin:0;background:#0e1117;color:#e6e6e6;font:15px/1.5 "Source Sans Pro","IBM Plex Sans",system-ui,sans-serif}
main{max-width:1280px;margin:0 auto;padding:24px 28px 60px}
h1{font-size:30px;margin:6px 0 4px}h2{font-size:22px}h3{font-size:19px;margin:26px 0 6px}
a{color:#78a9ff}.cap{color:#a8a8a8;font-size:13.5px}.cap p,.md p,.info p{margin:4px 0}
.info{background:#1c2b44;border-radius:8px;padding:10px 14px;margin:8px 0}
hr{border:0;border-top:1px solid #333;margin:18px 0}
.tabs{display:flex;flex-wrap:wrap;gap:4px;border-bottom:1px solid #333;margin:18px 0 10px;position:sticky;top:0;background:#0e1117;z-index:5}
.tb{background:none;border:0;color:#c6c6c6;font:inherit;padding:10px 14px;cursor:pointer;border-bottom:2px solid transparent}
.tb.on{color:#fff;border-bottom-color:#ff4b4b}.pane{display:none}.pane.on{display:block}
.cols{display:flex;gap:18px;flex-wrap:wrap}.col{flex:1 1 300px;min-width:0}
.metric{padding:8px 2px}.ml{color:#a8a8a8;font-size:14px}.mv{font-size:30px}
.delta{font-size:14px}.delta.pos{color:#24a148}.delta.neg{color:#ff8389}.delta.off{color:#a8a8a8}
.card{border:1px solid #333;border-radius:10px;padding:12px 16px;margin:10px 0}
.badge{display:inline-block;padding:2px 10px;border-radius:12px;font-size:13px;background:#1c2b44;color:#a6c8ff}
.badge.green{background:#0e3b20;color:#6fdc8c}.badge.red{background:#4a1418;color:#ffb3b8}
.badge.orange{background:#4a2a0c;color:#ffb784}.badge.gray{background:#2a2a2a;color:#c6c6c6}
iframe{width:100%;border:0;display:block}
details{border:1px solid #333;border-radius:8px;padding:6px 12px;margin:10px 0}summary{cursor:pointer}
.tbl{overflow:auto;max-height:420px}table{border-collapse:collapse;font-size:13px;width:100%}
th,td{padding:4px 8px;border-bottom:1px solid #262730;text-align:right;white-space:nowrap}
th{position:sticky;top:0;background:#1a1c24}
.side{color:#a8a8a8;font-size:13px;border-top:1px solid #333;margin-top:30px;padding-top:10px}
.side h2,.side h3{font-size:15px;color:#e6e6e6}
"""

JS = """
document.querySelectorAll('nav.tabs').forEach(nav=>{const panes=[];let n=nav.nextElementSibling;
while(n&&n.classList.contains('pane')){panes.push(n);n=n.nextElementSibling}
nav.querySelectorAll('.tb').forEach(b=>b.onclick=()=>{nav.querySelectorAll('.tb').forEach(x=>x.classList.remove('on'));
panes.forEach(p=>p.classList.remove('on'));b.classList.add('on');panes[+b.dataset.i].classList.add('on');
history.replaceState(null,'','#'+encodeURIComponent(b.textContent))})});
const h=decodeURIComponent(location.hash.slice(1));if(h)document.querySelectorAll('.tb').forEach(b=>{if(b.textContent===h)b.click()});
"""


CHAT_URL = "https://afise-chat.sriram882004.workers.dev"   # Cloudflare relay that holds the NRP token
APP_URL = "https://us-jobs-inflation-gdp.streamlit.app"


def _chat(stamp: str) -> str:
    """The floating Ask AI window; questions go to NRP through the Cloudflare relay."""
    js = (ROOT / "chat_widget.js").read_text() if (ROOT / "chat_widget.js").exists() else ""
    css = (ROOT / "chat_widget.css").read_text() if (ROOT / "chat_widget.css").exists() else ""
    if not js:
        return ""
    import assistant
    cfg = {"url": CHAT_URL, "system": assistant.SYSTEM, "app": APP_URL, "prefix": "", "built": stamp,
           "title": "Ask AI about the U.S. economy",
           "greeting": "Hi! Ask me anything about **the U.S. economy** in this dashboard: jobs, unemployment, "
                       "inflation, GDP, interest rates, the national debt, wages, affordability or how presidential "
                       "terms compare.",
           "hints": ["What did the latest jobs report show?", "What is inflation over the last 12 months?",
                     "Which president added the most jobs?", "Is the yield curve inverted?"],
           "label": "Ask AI about the U.S. economy",
           "sub": "U.S. economy only · answers from this page's data",
           "placeholder": "Ask about the economy…",
           "nudge": "<b>👋 Questions about the economy?</b><br>Ask me in plain words, like \"What is inflation right now?\""}
    return f"<script>const CHAT={json.dumps(cfg)};\n{js}\ninitChat();</script><style>{css}</style>"


def build() -> Path:
    sys.modules["streamlit"] = _fake_streamlit()
    import os
    os.environ["BUILDING_STATIC_SITE"] = "1"   # app.py skips its live-only chat window
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        with contextlib.suppress(_Stop):
            runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
    finally:
        os.chdir(cwd)
        sys.modules.pop("streamlit", None)
    # Stamp the page with the newest data update rather than the build time, so rebuilding
    # without new data produces the same file and nothing new is committed.
    meta = json.loads((ROOT / "data" / "metadata.json").read_text()) if (ROOT / "data" / "metadata.json").exists() else {}
    stamp = max((v.get("updated_at", "") for v in meta.values()), default="") or \
        datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    side = [s for s in _sidebar.items if isinstance(s, str) and "Filters" not in s and "<hr>" not in s]
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f"<title>U.S. Jobs, Inflation, and GDP</title><style>{CSS}</style></head><body><main>"
           f"{_page.render().replace('</h1>', '</h1>' + LIVE_LINE, 1)}"
           f'<div class="side">{"".join(side)}<p>Data last updated {stamp}. Data: BLS, BEA, U.S. Treasury, '
           f"Department of Labor and FRED. The date range is the last few years, the dashboard's default.</p></div>"
           f"</main><script>{JS}</script>{_chat(stamp)}<script src='https://sriramdashboards.web.app/health/badge.js' data-app='econ' defer></script></body></html>")
    import assistant
    (OUT.parent / "ctx.txt").parent.mkdir(exist_ok=True)
    (OUT.parent / "ctx.txt").write_text(assistant.context()[:110000])
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(doc)
    (OUT.parent / ".nojekyll").write_text("")
    return OUT


if __name__ == "__main__":
    p = build()
    print(f"Wrote {p} ({p.stat().st_size / 1024:.0f} KB)")
