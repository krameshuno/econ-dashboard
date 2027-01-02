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
        doc = (doc.replace("<!DOCTYPE html>\n<html><head>", '<!DOCTYPE html>\n<html style="color-scheme:dark"><head><meta name="color-scheme" content="dark">')
                  .replace("<!DOCTYPE html><html><head>", '<!DOCTYPE html><html style="color-scheme:dark"><head><meta name="color-scheme" content="dark">')
                  .replace("background: #0e1117;", "background: transparent !important; color-scheme: dark;")
                  .replace("background: #161616;", "background: transparent !important; color-scheme: dark;")
                  .replace('"bg": "#161616"', '"bg": "#111726"')
                  .replace('"bg": "#0e1117"', '"bg": "#111726"')
                  .replace("background: #262626; border: 1px solid #525252;", "background: rgba(16,22,36,0.92); border: 1px solid rgba(255,255,255,0.18);"))
        self.add(f'<iframe loading="lazy" allowtransparency="true" style="height:{int(height)}px" srcdoc="{html.escape(doc, quote=True)}"></iframe>')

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
el.textContent=`Checked ${ny(run.updated_at)} · next ~${nx.toLocaleTimeString("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"})}`;el.className="live "+(ok?"on":"off");
el.title=ok?"Checked within the last two hours":"No successful check in the last two hours";}
catch(e){el.textContent="Data: checked for new data every hour";el.className="live off";}
setTimeout(live,5*60*1000);})();</script>""")

CSS = r"""

  :root, html[data-theme="glass"] {
    --bg: #070a12;
    --surface: rgba(20, 26, 40, 0.56);
    --surface-2: rgba(28, 36, 54, 0.48);
    --surface-hover: rgba(44, 56, 84, 0.54);
    --sidebar-bg: rgba(11, 15, 25, 0.62);
    --topbar-bg: rgba(10, 14, 24, 0.58);
    --glass-blur: blur(20px) saturate(160%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.08);
    --modal-bg: rgba(16, 22, 36, 0.80);
    --line: rgba(255, 255, 255, 0.11);
    --line-strong: rgba(255, 255, 255, 0.18);
    --text: #f3f5f8;
    --muted: #9aa3b2;
    --faint: #6f7889;
    --blue: #648fff;
    --blue-soft: rgba(100, 143, 255, 0.15);
    --blue-text: #9db7ff;
    --gold: #eab308;
    --gold-soft: rgba(234, 179, 8, 0.14);
    --gold-text: #facc15;
    --green: #22c55e;
    --green-soft: rgba(34, 197, 94, 0.15);
    --green-text: #4ade80;
    --red: #f43f5e;
    --red-soft: rgba(244, 63, 94, 0.15);
    --red-text: #fb7185;
    --amber: #f59e0b;
    --amber-soft: rgba(245, 158, 11, 0.15);
    --amber-text: #fbbf24;
    --radius: 12px;
    --radius-sm: 8px;
    --radius-pill: 999px;
    --shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.28);
    --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.36);
    --shadow-lg: 0 22px 58px rgba(0, 0, 0, 0.56);
    --sidebar-w: 262px;
    --topbar-h: 58px;
    --font: "Inter", "Source Sans 3", "Source Sans Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    color-scheme: dark;
  }
  html[data-theme="charcoal"] {
    --bg: #0c0c0d;
    --surface: rgba(24, 24, 26, 0.54);
    --surface-2: rgba(36, 36, 39, 0.46);
    --surface-hover: rgba(54, 54, 58, 0.52);
    --sidebar-bg: rgba(16, 16, 18, 0.58);
    --topbar-bg: rgba(15, 15, 17, 0.56);
    --glass-blur: blur(26px) saturate(118%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.10), inset 0 -1px 0 rgba(255, 255, 255, 0.02);
    --modal-bg: rgba(20, 20, 22, 0.72);
    --line: rgba(255, 255, 255, 0.11);
    --line-strong: rgba(255, 255, 255, 0.18);
    --text: #f3f3f3;
    --muted: #a3a3a3;
    --faint: #737373;
    --blue: #5b8def;
    --blue-soft: rgba(91, 141, 239, 0.15);
    --blue-text: #a6c4ff;
    --green: #4ade80;
    --green-soft: rgba(34, 94, 20, 0.55);
    --green-text: #86efac;
    color-scheme: dark;
  }
  html[data-theme="random"] {
    --bg: #121215;
    --surface: rgba(36, 36, 40, 0.54);
    --surface-2: rgba(50, 50, 56, 0.44);
    --surface-hover: rgba(72, 72, 80, 0.48);
    --sidebar-bg: rgba(28, 28, 32, 0.62);
    --topbar-bg: rgba(28, 28, 32, 0.58);
    --glass-blur: blur(30px) saturate(190%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.15), inset 0 0 0 0.5px rgba(255, 255, 255, 0.06);
    --modal-bg: rgba(30, 30, 34, 0.74);
    --line: rgba(255, 255, 255, 0.13);
    --line-strong: rgba(255, 255, 255, 0.22);
    --text: #f5f5f7;
    --muted: #aeaeb2;
    --faint: #8e8e93;
    --blue: #0a84ff;
    --blue-soft: rgba(10, 132, 255, 0.20);
    --blue-text: #64d2ff;
    --green: #30d158;
    --green-soft: rgba(48, 209, 88, 0.18);
    --green-text: #30d158;
    --red: #ff453a;
    --red-soft: rgba(255, 69, 58, 0.18);
    --red-text: #ff6961;
    --amber: #ff9f0a;
    --amber-soft: rgba(255, 159, 10, 0.18);
    --amber-text: #ffb340;
    --radius: 14px;
    --radius-sm: 9px;
    --font: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    color-scheme: dark;
  }
  html[data-theme="dark"] {
    --bg: #121418;
    --surface: #1a1d24;
    --surface-2: #22262f;
    --surface-hover: #2a2f3a;
    --sidebar-bg: #15181e;
    --topbar-bg: rgba(18, 20, 24, 0.94);
    --glass-blur: none;
    --glass-edge: none;
    --modal-bg: #1a1d24;
    --line: rgba(255, 255, 255, 0.09);
    --line-strong: rgba(255, 255, 255, 0.16);
    --text: #f3f4f6;
    --muted: #9ca3af;
    --faint: #6b7280;
    color-scheme: dark;
  }
  html[data-theme="frost"] {
    --bg: #eef2f8;
    --surface: rgba(255, 255, 255, 0.62);
    --surface-2: rgba(255, 255, 255, 0.48);
    --surface-hover: rgba(255, 255, 255, 0.80);
    --sidebar-bg: rgba(248, 250, 254, 0.64);
    --topbar-bg: rgba(248, 250, 254, 0.60);
    --glass-blur: blur(30px) saturate(195%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.85), inset 0 0 0 0.5px rgba(255, 255, 255, 0.55);
    --modal-bg: rgba(250, 252, 255, 0.82);
    --line: rgba(15, 23, 42, 0.08);
    --line-strong: rgba(15, 23, 42, 0.14);
    --text: #1d1d1f;
    --muted: #58585e;
    --faint: #86868b;
    --blue: #007aff;
    --blue-soft: rgba(0, 122, 255, 0.12);
    --blue-text: #0062cc;
    --gold: #c68600;
    --gold-soft: rgba(255, 196, 0, 0.18);
    --gold-text: #8f5c00;
    --green: #28cd41;
    --green-soft: rgba(52, 199, 89, 0.16);
    --green-text: #147a2e;
    --red: #ff3b30;
    --red-soft: rgba(255, 59, 48, 0.12);
    --red-text: #c2271e;
    --amber: #ff9500;
    --amber-soft: rgba(255, 149, 0, 0.14);
    --amber-text: #9e5a00;
    --radius: 16px;
    --radius-sm: 10px;
    --shadow-sm: 0 2px 10px rgba(15, 23, 42, 0.05);
    --shadow-md: 0 10px 28px rgba(15, 23, 42, 0.10);
    --shadow-lg: 0 24px 60px rgba(15, 23, 42, 0.18);
    --font: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    color-scheme: light;
  }
  html[data-theme="light"] {
    --bg: #f4f6fa;
    --surface: #ffffff;
    --surface-2: #f8fafc;
    --surface-hover: #eef2f7;
    --sidebar-bg: #ffffff;
    --topbar-bg: rgba(244, 246, 250, 0.90);
    --glass-blur: none;
    --glass-edge: none;
    --modal-bg: #ffffff;
    --line: rgba(15, 23, 42, 0.09);
    --line-strong: rgba(15, 23, 42, 0.18);
    --text: #0f172a;
    --muted: #475569;
    --faint: #64748b;
    --blue: #2563eb;
    --blue-soft: rgba(37, 99, 235, 0.10);
    --blue-text: #1d4ed8;
    --gold: #b45309;
    --gold-soft: rgba(217, 119, 6, 0.11);
    --gold-text: #92400e;
    --green: #16a34a;
    --green-soft: rgba(22, 163, 74, 0.10);
    --green-text: #15803d;
    --red: #dc2626;
    --red-soft: rgba(220, 38, 38, 0.09);
    --red-text: #b91c1c;
    --amber: #d97706;
    --amber-soft: rgba(217, 119, 6, 0.12);
    --amber-text: #b45309;
    --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
    --shadow-md: 0 6px 20px rgba(15, 23, 42, 0.08);
    --shadow-lg: 0 20px 50px rgba(15, 23, 42, 0.18);
    color-scheme: light;
  }

  *, *::before, *::after { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font: 14.5px/1.55 var(--font);
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  html[data-theme="liquid-tinted"] {
    --bg: #070a14;
    --surface: rgba(16, 20, 34, 0.80);
    --surface-2: rgba(22, 28, 46, 0.88);
    --surface-hover: rgba(255, 255, 255, 0.10);
    --sidebar-bg: rgba(12, 16, 28, 0.86);
    --topbar-bg: rgba(12, 16, 28, 0.84);
    --glass-blur: blur(34px) saturate(190%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.24), inset 0 -1px 0 rgba(255, 255, 255, 0.05), inset 0 0 0 0.5px rgba(255, 255, 255, 0.14);
    --modal-bg: rgba(14, 18, 32, 0.92);
    --backdrop-bg: rgba(4, 7, 15, 0.62);
    --line: rgba(255, 255, 255, 0.16);
    --line-strong: rgba(255, 255, 255, 0.28);
    --text: #ffffff;
    --muted: #cdd7ea;
    --faint: #9aa8c4;
    --blue: #38bdf8;
    --blue-soft: rgba(56, 189, 248, 0.20);
    --blue-text: #7dd3fc;
    --shadow-sm: 0 4px 16px rgba(0, 0, 0, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.18);
    --shadow-md: 0 12px 32px rgba(0, 0, 0, 0.44), inset 0 1px 0 rgba(255, 255, 255, 0.22);
    --shadow-lg: 0 28px 72px rgba(0, 0, 0, 0.60), inset 0 1px 0 rgba(255, 255, 255, 0.24);
    color-scheme: dark;
  }
  html[data-theme="liquid-tinted"] body {
    background-color: #070a14;
    background-image:
      radial-gradient(ellipse 72% 54% at 10% 6%, rgba(56, 189, 248, 0.20), transparent 58%),
      radial-gradient(ellipse 68% 52% at 88% 10%, rgba(168, 85, 247, 0.18), transparent 58%),
      radial-gradient(ellipse 64% 48% at 72% 88%, rgba(250, 204, 21, 0.10), transparent 58%),
      radial-gradient(ellipse 58% 46% at 18% 84%, rgba(52, 211, 153, 0.12), transparent 56%);
    background-attachment: fixed;
  }
  html[data-theme="liquid-tinted"] .card,
  html[data-theme="liquid-tinted"] .kpi,
  html[data-theme="liquid-tinted"] .panel,
  html[data-theme="liquid-tinted"] .sidebar,
  html[data-theme="liquid-tinted"] .topbar,
  html[data-theme="liquid-tinted"] .table-wrap,
  html[data-theme="liquid-tinted"] .home-hero {
    backdrop-filter: blur(34px) saturate(190%);
    -webkit-backdrop-filter: blur(34px) saturate(190%);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), inset 0 0 0 0.5px rgba(255, 255, 255, 0.12), 0 12px 32px rgba(0, 0, 0, 0.36);
    border-color: rgba(255, 255, 255, 0.18);
  }
  html[data-theme="liquid"] {
    --bg: #070a14;
    --surface: rgba(20, 26, 42, 0.34);
    --surface-2: rgba(28, 36, 56, 0.44);
    --surface-hover: rgba(255, 255, 255, 0.11);
    --sidebar-bg: rgba(14, 18, 30, 0.36);
    --topbar-bg: rgba(14, 18, 30, 0.34);
    --glass-blur: blur(36px) saturate(210%);
    --glass-edge: inset 0 1px 0 rgba(255, 255, 255, 0.30), inset 0 -1px 0 rgba(255, 255, 255, 0.06), inset 0 0 0 0.5px rgba(255, 255, 255, 0.16);
    --modal-bg: rgba(16, 22, 36, 0.72);
    --backdrop-bg: rgba(4, 7, 15, 0.54);
    --line: rgba(255, 255, 255, 0.14);
    --line-strong: rgba(255, 255, 255, 0.26);
    --text: #f6f8ff;
    --muted: #bec9e0;
    --faint: #8e9cb8;
    --blue: #38bdf8;
    --blue-soft: rgba(56, 189, 248, 0.18);
    --blue-text: #7dd3fc;
    --shadow-sm: 0 4px 16px rgba(0, 0, 0, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.22);
    --shadow-md: 0 12px 32px rgba(0, 0, 0, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.26);
    --shadow-lg: 0 28px 72px rgba(0, 0, 0, 0.56), inset 0 1px 0 rgba(255, 255, 255, 0.30);
    color-scheme: dark;
  }
  html[data-theme="liquid"] body {
    background-color: #070a14;
    background-image:
      radial-gradient(ellipse 72% 54% at 10% 6%, rgba(56, 189, 248, 0.28), transparent 58%),
      radial-gradient(ellipse 68% 52% at 88% 10%, rgba(168, 85, 247, 0.26), transparent 58%),
      radial-gradient(ellipse 64% 48% at 72% 88%, rgba(250, 204, 21, 0.14), transparent 58%),
      radial-gradient(ellipse 58% 46% at 18% 84%, rgba(52, 211, 153, 0.16), transparent 56%);
    background-attachment: fixed;
  }
  html[data-theme="liquid"] .card,
  html[data-theme="liquid"] .sidebar,
  html[data-theme="liquid"] .topbar,
  html[data-theme="liquid"] .kpi,
  html[data-theme="liquid"] .panel,
  html[data-theme="liquid"] .table-wrap {
    backdrop-filter: blur(36px) saturate(210%);
    -webkit-backdrop-filter: blur(36px) saturate(210%);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.28), inset 0 0 0 0.5px rgba(255, 255, 255, 0.14), 0 12px 32px rgba(0, 0, 0, 0.32);
    border-color: rgba(255, 255, 255, 0.16);
  }
  html[data-theme="glass"] body {
    background-color: #070a12;
    background-image:
      radial-gradient(ellipse 80% 55% at 12% 8%, rgba(56, 110, 245, 0.24), transparent 62%),
      radial-gradient(ellipse 65% 50% at 88% 12%, rgba(139, 92, 246, 0.20), transparent 60%),
      radial-gradient(ellipse 70% 55% at 72% 88%, rgba(234, 179, 8, 0.10), transparent 60%),
      radial-gradient(ellipse 55% 45% at 18% 82%, rgba(20, 184, 166, 0.11), transparent 58%);
    background-attachment: fixed;
  }
  html[data-theme="charcoal"] body {
    background-color: #0c0c0d;
    background-image:
      radial-gradient(ellipse 85% 50% at 18% 6%, rgba(255, 255, 255, 0.095), transparent 60%),
      radial-gradient(ellipse 70% 48% at 88% 18%, rgba(210, 210, 215, 0.07), transparent 60%),
      radial-gradient(ellipse 75% 45% at 62% 96%, rgba(255, 255, 255, 0.06), transparent 62%);
    background-attachment: fixed;
  }
  html[data-theme="random"] body {
    background-color: #141418;
    background-image:
      radial-gradient(ellipse 75% 55% at 14% 10%, rgba(160, 170, 195, 0.22), transparent 60%),
      radial-gradient(ellipse 68% 50% at 85% 12%, rgba(10, 132, 255, 0.20), transparent 58%),
      radial-gradient(ellipse 62% 48% at 74% 88%, rgba(191, 90, 242, 0.14), transparent 60%),
      radial-gradient(ellipse 60% 46% at 22% 84%, rgba(48, 209, 88, 0.10), transparent 58%);
    background-attachment: fixed;
  }
  html[data-theme="frost"] body {
    background-color: #edf1f8;
    background-image:
      radial-gradient(ellipse 75% 58% at 12% 10%, rgba(125, 185, 255, 0.34), transparent 62%),
      radial-gradient(ellipse 68% 52% at 88% 12%, rgba(205, 175, 255, 0.30), transparent 60%),
      radial-gradient(ellipse 70% 50% at 74% 88%, rgba(140, 228, 210, 0.28), transparent 60%),
      radial-gradient(ellipse 60% 48% at 18% 85%, rgba(255, 200, 175, 0.24), transparent 60%);
    background-attachment: fixed;
  }
  :focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
  a { color: var(--blue-text); text-decoration: none; }
  a:hover { text-decoration: underline; }
  button, select, input { font: inherit; color: inherit; }
  button {
    background: var(--surface); color: var(--text); border: 1px solid var(--line-strong);
    border-radius: var(--radius-sm); padding: 6px 12px; cursor: pointer;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  }
  button:hover { background: var(--surface-hover); border-color: var(--blue); }
  select, input[type="search"], input[type="text"], input:not([type]) {
    background: var(--surface); color: var(--text); border: 1px solid var(--line-strong);
    border-radius: var(--radius-sm); padding: 6px 10px;
  }
  select:focus, input:focus { outline: none; border-color: var(--blue); box-shadow: 0 0 0 3px var(--blue-soft); }
  code { background: var(--surface-2); border: 1px solid var(--line); border-radius: 5px; padding: 1px 5px; font-size: 0.9em; }

  /* App Shell */
  .app { display: flex; min-height: 100vh; }
  .sidebar {
    position: fixed; top: 0; left: 0; bottom: 0; width: var(--sidebar-w);
    background: var(--sidebar-bg);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border-right: 1px solid var(--line);
    display: flex; flex-direction: column; z-index: 40;
    transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1);
  }
  .sb-brand {
    display: flex; align-items: center; gap: 11px; padding: 14px 16px 12px;
    border: 0; border-bottom: 1px solid var(--line); border-radius: 0;
    background: transparent; text-align: left; width: 100%;
  }
  .sb-brand:hover { background: var(--surface-hover); border-color: var(--line); }
  .sb-logo {
    width: 34px; height: 34px; border-radius: 10px;
    background: linear-gradient(135deg, var(--blue) 0%, #785ef0 100%);
    display: flex; align-items: center; justify-content: center;
    color: #fff; flex: none; box-shadow: 0 4px 14px rgba(10, 132, 255, 0.32);
  }
  .sb-logo svg { width: 19px; height: 19px; }
  .sb-bt strong { display: block; font-size: 15.5px; font-weight: 700; letter-spacing: -0.015em; line-height: 1.2; color: var(--text); }
  .sb-x { display: none; margin-left: auto; border: 0; background: transparent; padding: 4px 6px; font-size: 16px; color: var(--muted); }

  .sb-theme-top { padding: 10px 12px 2px; }
  .sb-tl { display: block; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--faint); margin: 0 0 5px 2px; }
  .themesw {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 3px; width: 100%;
    border: 1px solid var(--line-strong); border-radius: 10px; padding: 3px; background: var(--surface);
  }
  .themesw button {
    border: 0; background: transparent; color: var(--muted); border-radius: 7px;
    padding: 4px 4px; font-size: 11px; font-weight: 500; text-align: center; white-space: nowrap;
  }
  .themesw button:hover { color: var(--text); background: var(--surface-hover); }
  .themesw button.on { background: var(--blue); color: #fff; font-weight: 600; }

  .sb-search-wrap { padding: 8px 12px 6px; }
  .sb-search {
    width: 100%; display: flex; align-items: center; gap: 8px; padding: 7px 10px;
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-sm);
    color: var(--muted); font-size: 13px; text-align: left;
  }
  .sb-search:hover { border-color: var(--line-strong); color: var(--text); background: var(--surface-2); }
  .sb-search svg { width: 14px; height: 14px; flex: none; opacity: 0.78; }
  .sb-stxt { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  kbd { font: 600 10px/1 var(--font); padding: 3px 5px; border-radius: 5px; background: var(--surface-2); border: 1px solid var(--line-strong); color: var(--muted); flex: none; }

  .sb-nav { flex: 1 1 auto; overflow-y: auto; padding: 4px 10px 14px; scrollbar-width: thin; scrollbar-color: var(--line-strong) transparent; }
  .nav-group { margin-top: 10px; }
  .nav-group:first-child { margin-top: 2px; }
  .nav-gbtn {
    width: 100%; display: flex; align-items: center; gap: 6px; padding: 5px 8px;
    border: 0; background: transparent; color: var(--faint); font-size: 10.5px;
    font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; border-radius: 6px; text-align: left;
  }
  .nav-gbtn:hover { background: var(--surface-hover); color: var(--text); }
  .ng-car { margin-left: auto; transition: transform 0.16s ease; opacity: 0.7; font-size: 10px; }
  .nav-group.closed .ng-car { transform: rotate(-90deg); }
  .nav-group.closed .nav-items { display: none; }
  .nav-items { display: flex; flex-direction: column; gap: 1px; margin-top: 2px; }
  .nav-item {
    width: 100%; display: flex; align-items: center; gap: 9px; padding: 6.5px 10px;
    border: 0; border-radius: 8px; background: transparent; color: var(--muted);
    font-size: 13.5px; font-weight: 500; text-align: left; position: relative;
  }
  .nav-item svg { width: 15px; height: 15px; flex: none; opacity: 0.82; }
  .nav-item:hover { background: var(--surface-hover); color: var(--text); }
  .nav-item.on { background: var(--blue-soft); color: var(--blue-text); font-weight: 600; }
  .nav-item.on::before { content: ""; position: absolute; left: 0; top: 6px; bottom: 6px; width: 3px; border-radius: 0 3px 3px 0; background: var(--blue); }
  .ni-lbl { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .sb-foot { border-top: 1px solid var(--line); padding: 10px 12px 12px; background: transparent; }
  .live { margin: 0 !important; font-size: 11.5px !important; line-height: 1.35; color: var(--muted) !important; display: flex; align-items: flex-start; gap: 7px; }
  .live::before { content: "" !important; width: 8px; height: 8px; border-radius: 50%; background: var(--faint); margin-top: 4px; flex: none; margin-right: 0 !important; }
  .live.on::before { background: var(--green) !important; box-shadow: 0 0 0 3px var(--green-soft); }
  .live.off::before { background: var(--amber) !important; }

  .sb-backdrop { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.55); z-index: 35; backdrop-filter: blur(2px); }
  body.nav-open .sb-backdrop { display: block; }

  .main-col { flex: 1 1 auto; min-width: 0; margin-left: var(--sidebar-w); display: flex; flex-direction: column; min-height: 100vh; }
  .topbar {
    position: sticky; top: 0; height: var(--topbar-h);
    background: var(--topbar-bg);
    backdrop-filter: blur(22px) saturate(165%); -webkit-backdrop-filter: blur(22px) saturate(165%);
    border-bottom: 1px solid var(--line); box-shadow: var(--glass-edge);
    display: flex; align-items: center; gap: 10px; padding: 0 22px; z-index: 20;
  }
  @media (min-width: 901px) { .topbar { padding-right: 268px; } }
  .menu-btn { display: none; width: 34px; height: 34px; padding: 0; align-items: center; justify-content: center; flex: none; }
  .menu-btn svg { width: 18px; height: 18px; }
  .breadcrumb { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1 1 auto; font-size: 13.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .breadcrumb b { color: var(--text); font-weight: 650; }
  .breadcrumb .sep { opacity: 0.45; }
  .top-right { display: flex; align-items: center; gap: 8px; flex: none; }
  .ask-pill {
    background: var(--blue-soft); border: 1px solid rgba(100,143,255,0.35); color: var(--blue-text);
    border-radius: var(--radius-pill); padding: 5px 11px; font-size: 12.5px; font-weight: 600;
    display: inline-flex; align-items: center; gap: 5px; white-space: nowrap;
  }
  .ask-pill:hover { background: var(--blue); border-color: var(--blue); color: #fff; }
  .theme-select {
    background: var(--surface); color: var(--text); border: 1px solid var(--line-strong);
    border-radius: var(--radius-pill); padding: 5px 10px; font-size: 12.5px; font-weight: 600; cursor: pointer;
  }
  .top-cmdk { display: none; padding: 5px 9px; border-radius: var(--radius-pill); }
  @media (max-width: 1024px) { .top-cmdk { display: inline-flex; } .theme-select { display: none; } }

  main { max-width: 1320px; width: 100%; margin: 0 auto; padding: 18px 24px 86px; flex: 1 1 auto; }
  h1 { font-size: clamp(23px, 2.8vw, 30px); font-weight: 750; letter-spacing: -0.025em; margin: 0 0 6px; line-height: 1.2; color: var(--text); }
  h2 { font-size: 20px; font-weight: 700; letter-spacing: -0.015em; margin: 20px 0 8px; line-height: 1.3; }
  h3 { font-size: 17px; font-weight: 680; letter-spacing: -0.01em; margin: 20px 0 6px; line-height: 1.3; scroll-margin-top: 124px; }
  .pane > h3:first-child, .tsec-pane > h3:first-child { margin-top: 6px; }
  .cap { color: var(--muted); font-size: 13px; line-height: 1.5; margin: 0 0 10px; max-width: 85ch; }
  .cap p, .md p, .info p { margin: 4px 0; }
  .md { color: var(--text); font-size: 14px; line-height: 1.6; max-width: 88ch; }
  hr { border: 0; border-top: 1px solid var(--line); margin: 18px 0; }

  /* Hide primary flat nav.tabs (replaced by sidebar); keep nested nav.tabs as frosted pill bars! */
  main > nav.tabs { display: none !important; }
  nav.tabs, .mtabs {
    display: flex; flex-wrap: wrap; gap: 4px; padding: 4px;
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    box-shadow: var(--shadow-sm), var(--glass-edge);
    width: fit-content; max-width: 100%; margin: 6px 0 14px;
    position: static;
  }
  .tb, .tab-btn {
    background: transparent; border: 0; color: var(--muted);
    font-size: 13px; font-weight: 600; padding: 6px 12px; border-radius: 8px;
    cursor: pointer; white-space: nowrap; transition: all 0.14s ease;
  }
  .tb:hover, .tab-btn:hover { color: var(--text); background: var(--surface-hover); }
  .tb.on, .tab-btn.on { background: var(--blue); color: #fff; box-shadow: 0 2px 6px rgba(10,132,255,0.32); }
  .pane { display: none; }
  .pane.on { display: block; animation: fadeIn 0.16s ease; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: none; } }

  /* Sub-tab bar + "Show all" toggle for long tabs */
  .tab-head-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; margin: 4px 0 14px; }
  .tab-head-row .mtabs { margin: 0; }
  .view-toggle {
    font-size: 12px; font-weight: 600; color: var(--muted);
    background: var(--surface); border: 1px solid var(--line);
    border-radius: var(--radius-pill); padding: 5px 11px; white-space: nowrap;
  }
  .view-toggle:hover { color: var(--text); border-color: var(--blue); }
  .tsec-pane { display: none; }
  .tsec-pane.on { display: block; animation: fadeIn 0.16s ease; }
  .pane.show-all .tsec-pane { display: block; margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--line); }
  .pane.show-all .tsec-pane:first-of-type { border-top: 0; padding-top: 0; }
  .pane.show-all .tsec-pane::before {
    content: attr(data-tlabel); display: inline-block; font-size: 11px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.06em; color: var(--blue-text);
    background: var(--blue-soft); border-radius: var(--radius-pill); padding: 2px 8px; margin-bottom: 6px;
  }

  /* Grid & Columns */
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin: 10px 0 14px; }
  .cols.charts-row { grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; }
  @media (max-width: 600px) { .cols, .cols.charts-row { grid-template-columns: 1fr; } }
  .col { min-width: 0; }

  /* KPI Metric Cards */
  .metric {
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    padding: 13px 16px; box-shadow: var(--shadow-sm), var(--glass-edge);
    position: relative; overflow: hidden; height: 100%;
    display: flex; flex-direction: column; gap: 3px;
  }
  .metric::before { content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px; background: var(--blue); opacity: 0.65; }
  .ml { color: var(--muted); font-size: 12px; font-weight: 600; line-height: 1.3; }
  .mv { font-size: 27px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.18; color: var(--text); font-variant-numeric: tabular-nums; }
  .delta {
    display: inline-flex; align-items: center; width: fit-content; max-width: 100%;
    font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: var(--radius-pill); margin-top: 3px;
  }
  .delta.pos { background: var(--green-soft); color: var(--green-text); }
  .delta.neg { background: var(--red-soft); color: var(--red-text); }
  .delta.off { background: var(--surface-2); color: var(--muted); border: 1px solid var(--line); }

  /* Cards, Info boxes, Badges */
  .card {
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    padding: 14px 18px; margin: 12px 0;
    box-shadow: var(--shadow-sm), var(--glass-edge);
  }
  .info {
    background: linear-gradient(135deg, var(--blue-soft), rgba(100,143,255,0.03));
    border: 1px solid rgba(100,143,255,0.28); border-left: 4px solid var(--blue);
    border-radius: var(--radius); padding: 11px 16px; margin: 10px 0 14px;
    color: var(--text); font-size: 13.5px; line-height: 1.55;
  }
  .badge {
    display: inline-flex; align-items: center; padding: 4px 11px; border-radius: var(--radius-pill);
    font-size: 12.5px; font-weight: 700; margin: 4px 4px 6px 0;
    background: var(--blue-soft); color: var(--blue-text); border: 1px solid rgba(100,143,255,0.25);
  }
  .badge.green { background: var(--green-soft); color: var(--green-text); border-color: rgba(34,197,94,0.3); }
  .badge.red { background: var(--red-soft); color: var(--red-text); border-color: rgba(244,63,94,0.3); }
  .badge.orange { background: var(--amber-soft); color: var(--amber-text); border-color: rgba(245,158,11,0.3); }
  .badge.gray { background: var(--surface-2); color: var(--muted); border-color: var(--line-strong); }

  /* Charts */
  .chart-card {
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    padding: 12px 14px; margin: 10px 0 16px;
    box-shadow: var(--shadow-sm), var(--glass-edge);
    overflow: hidden;
  }
  iframe { width: 100%; border: 0; display: block; border-radius: 8px; background: transparent; color-scheme: dark; }
  html[data-theme="light"] iframe, html[data-theme="frost"] iframe { color-scheme: light; }

  /* Accordions */
  details {
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    padding: 8px 14px; margin: 12px 0; box-shadow: var(--shadow-sm), var(--glass-edge);
  }
  details[open] { padding-bottom: 12px; }
  summary { cursor: pointer; font-weight: 600; font-size: 13.5px; color: var(--text); padding: 4px 0; }
  summary:hover { color: var(--blue-text); }

  /* Tables + auto search toolbar */
  .tbl-wrap-box { margin: 10px 0 14px; }
  .tbl-filter { margin: 0 0 8px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .tbl-filter input { width: min(280px, 100%); font-size: 13px; padding: 5px 10px; }
  .tbl-filter span { font-size: 12px; color: var(--muted); font-weight: 600; }
  .tbl {
    overflow: auto; max-height: 460px;
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    box-shadow: var(--shadow-sm), var(--glass-edge);
    scrollbar-width: thin;
  }
  table { border-collapse: collapse; font-size: 13px; width: 100%; font-variant-numeric: tabular-nums; }
  th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
  th:first-child, td:first-child { text-align: left; }
  th {
    position: sticky; top: 0; background: var(--surface-2); color: var(--muted);
    font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    cursor: pointer; user-select: none; z-index: 2; border-bottom: 1px solid var(--line-strong);
  }
  th:hover { color: var(--text); background: var(--surface-hover); }
  tbody tr:hover { background: var(--surface-hover); }
  tbody tr:last-child td { border-bottom: 0; }
  /* Override pandas Styler dark-hardcoded colors gracefully */
  .tbl style + table td { color: inherit; }

  /* Footer / Side note */
  .side {
    color: var(--muted); font-size: 12.5px; border-top: 1px solid var(--line);
    margin-top: 32px; padding-top: 14px; padding-right: 72px; line-height: 1.55;
  }
  .side h2, .side h3 { font-size: 14px; color: var(--text); margin: 8px 0 4px; }

  /* Company Picker Card (Buffett) */
  .picker-card {
    background: var(--surface);
    backdrop-filter: var(--glass-blur); -webkit-backdrop-filter: var(--glass-blur);
    border: 1px solid var(--line); border-radius: var(--radius);
    padding: 12px 16px; margin: 10px 0 14px;
    box-shadow: var(--shadow-sm), var(--glass-edge);
  }
  .picker-row { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; }
  .pick { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; color: var(--muted); }
  .pick select { margin-left: 0 !important; background: var(--surface-2) !important; color: var(--text) !important; border: 1px solid var(--line-strong) !important; border-radius: var(--radius-sm) !important; padding: 6px 10px !important; }
  .srch { position: relative; display: inline-flex !important; align-items: center; flex: 1 1 260px; max-width: 440px; }
  #q { width: 100% !important; margin-left: 0 !important; background: var(--surface-2) !important; color: var(--text) !important; border: 1px solid var(--line-strong) !important; border-radius: var(--radius-sm) !important; padding: 6px 11px !important; }
  #qlist {
    display: none; position: absolute; left: 0; right: 0; top: calc(100% + 4px); z-index: 80;
    width: auto !important; min-width: 280px; max-width: 90vw;
    background: var(--modal-bg) !important;
    backdrop-filter: blur(26px) saturate(165%); -webkit-backdrop-filter: blur(26px) saturate(165%);
    border: 1px solid var(--line-strong) !important; border-radius: 12px !important;
    box-shadow: var(--shadow-lg) !important; overflow: hidden;
  }
  #qlist.on { display: block; }
  #qlist div { padding: 8px 12px; cursor: pointer; display: flex; gap: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--text); }
  #qlist div b { min-width: 60px; color: var(--blue-text) !important; }
  #qlist div.on, #qlist div:hover { background: var(--blue-soft) !important; }
  #qlist .w { margin-left: auto; color: var(--green-text) !important; font-size: 11.5px; font-weight: 600; }

  /* Command Palette (Ctrl+K) */
  .cmdk-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.6); backdrop-filter: blur(4px); z-index: 1300; display: flex; align-items: flex-start; justify-content: center; padding: 10vh 14px 20px; }
  .cmdk-bg[hidden] { display: none; }
  .cmdk {
    width: min(620px, 100%); background: var(--modal-bg);
    backdrop-filter: blur(28px) saturate(170%); -webkit-backdrop-filter: blur(28px) saturate(170%);
    border: 1px solid var(--line-strong); border-radius: 14px; box-shadow: var(--shadow-lg), var(--glass-edge);
    overflow: hidden; display: flex; flex-direction: column; max-height: 76vh;
  }
  .cmdk-in-wrap { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border-bottom: 1px solid var(--line); }
  .cmdk-in-wrap svg { width: 18px; height: 18px; color: var(--muted); flex: none; }
  .cmdk-in { flex: 1; border: 0; background: transparent; font-size: 15px; color: var(--text); outline: none; box-shadow: none !important; padding: 2px 0; }
  .cmdk-list { overflow-y: auto; padding: 8px 8px 14px; scroll-padding-bottom: 14px; flex: 1; }
  .cmdk-grp { font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--faint); padding: 8px 10px 4px; }
  .cmdk-item { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border: 0; border-radius: 8px; background: transparent; text-align: left; }
  .cmdk-item:hover, .cmdk-item.hi { background: var(--blue-soft); color: var(--blue-text); }
  .cmdk-item b { display: block; font-size: 13.5px; color: inherit; }
  .cmdk-item span { display: block; font-size: 12px; color: var(--muted); }
  .ck-tag { font-size: 11px; color: var(--faint); background: var(--surface-2); border: 1px solid var(--line); border-radius: var(--radius-pill); padding: 2px 8px; flex: none; }
  .cmdk-foot { display: flex; gap: 14px; padding: 8px 14px; border-top: 1px solid var(--line); font-size: 11.5px; color: var(--faint); background: var(--surface-2); }

  /* Mobile */
  @media (max-width: 1024px) {
    .sidebar { transform: translateX(-100%); box-shadow: var(--shadow-lg); }
    body.nav-open .sidebar { transform: translateX(0); }
    .sb-x { display: inline-flex; }
    .main-col { margin-left: 0; }
    .menu-btn { display: inline-flex; }
    .topbar { padding: 0 12px; gap: 6px; }
    .ask-pill .ask-txt { display: none; }
    main { padding: 14px 14px 86px; }
    .side { padding-right: 14px; }
  }
  /* Harmonize chat_widget.css with themes */
  .ai-pop { background: var(--modal-bg) !important; color: var(--text) !important; border-color: var(--line-strong) !important; backdrop-filter: blur(26px) saturate(170%); -webkit-backdrop-filter: blur(26px) saturate(170%); }
  html[data-theme="light"] .ai-msg.bot, html[data-theme="frost"] .ai-msg.bot { background: rgba(15,23,42,0.06) !important; color: var(--text) !important; }
  html[data-theme="light"] .ai-comp textarea, html[data-theme="frost"] .ai-comp textarea { background: #fff !important; color: var(--text) !important; border-color: var(--line-strong) !important; }
  html[data-theme="light"] .ai-foot, html[data-theme="frost"] .ai-foot { color: var(--muted) !important; }

"""

JS = r"""
window.__UI_CFG__={title:"U.S. Economy",groups:[
  {title:"Start",items:[["Overview","home"],["Insights","spark"]]},
  {title:"Jobs & Labor",items:[["Jobs and claims","brief"],["Sectors","bar"],["Job openings","list"],["Wages and slack","dollar"]]},
  {title:"Prices & Policy",items:[["Inflation","pct"],["Interest rates","chart"],["GDP growth","bar"],["Federal debt","dollar"]]},
  {title:"Households & History",items:[["Affordability","home"],["Presidential terms","users"]]}
]};

(() => {
  const VALID_THEMES = ["liquid", "liquid-tinted", "glass", "charcoal", "random", "frost", "dark", "light"];
  const curTheme = () => { const t = document.documentElement.dataset.theme; return VALID_THEMES.includes(t) ? t : "random"; };
  const isLightTheme = t => t === "light" || t === "frost";

  const ICONS = {
    home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 10v9a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-9"/></svg>',
    spark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z"/></svg>',
    brief: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>',
    chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m7 14 4-4 4 3 5-6"/></svg>',
    bar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 20V10M12 20V4M6 20v-6"/></svg>',
    shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
    users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg>',
    globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"/></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
    list: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>',
    dollar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="2" x2="12" y2="22"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>',
    pct: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="5" x2="5" y2="19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/></svg>',
  };

  const CFG = window.__UI_CFG__ || { title: "Dashboard", groups: [] };
  const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

  // Find primary nav.tabs and its direct section.pane siblings
  const main = document.querySelector("main");
  const primaryNav = main ? main.querySelector(":scope > nav.tabs") : null;
  const tabButtons = primaryNav ? [...primaryNav.querySelectorAll(".tb")] : [];
  const tabPanes = [];
  if (primaryNav) {
    let n = primaryNav.nextElementSibling;
    while (n && n.classList.contains("pane")) { tabPanes.push(n); n = n.nextElementSibling; }
  }
  const tabNames = tabButtons.map(b => b.textContent.trim());

  // Build App Shell around <main>
  const app = document.createElement("div"); app.className = "app";
  const sb = document.createElement("aside"); sb.className = "sidebar"; sb.id = "sidebar";
  sb.setAttribute("aria-label", "Navigation");
  sb.innerHTML = `
    <button type="button" class="sb-brand" id="sbBrand">
      <div class="sb-logo" aria-hidden="true">${ICONS.chart}</div>
      <div class="sb-bt"><strong>${esc(CFG.title)}</strong></div>
      <span class="sb-x" id="sbClose" aria-label="Close menu">✕</span>
    </button>
    <div class="sb-theme-top">
      <span class="sb-tl">Theme</span>
      <div class="themesw" role="group" aria-label="Color theme">
        <button type="button" data-t="liquid" title="macOS Tahoe Liquid Glass (Clear)">◉ Clear</button>
        <button type="button" data-t="liquid-tinted" title="macOS Tahoe Liquid Glass (Tinted — higher opacity for readability)">◑ Tinted</button>
        <button type="button" data-t="glass" title="Obsidian translucent glass">✦ Glass</button>
        <button type="button" data-t="charcoal" title="Neutral smoked charcoal glass">▪ Charcoal</button>
        <button type="button" data-t="random" title="Crisp vibrant frosted theme">◈ Random</button>
        <button type="button" data-t="frost" title="Bright frosted glass theme">○ Frost</button>
        <button type="button" data-t="dark" title="Classic solid dark theme">🌙 Dark</button>
        <button type="button" data-t="light" title="Crisp light theme">☀️ Light</button>
      </div>
    </div>
    <div class="sb-search-wrap">
      <button type="button" class="sb-search" id="sbSearch" aria-label="Quick jump search">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
        <span class="sb-stxt">Jump to section…</span>
        <kbd>Ctrl K</kbd>
      </button>
    </div>
    <nav class="sb-nav" id="sbNav" aria-label="Sections"></nav>
    <div class="sb-foot" id="sbFoot"></div>`;
  const bd = document.createElement("div"); bd.className = "sb-backdrop"; bd.id = "sbBackdrop";
  const mc = document.createElement("div"); mc.className = "main-col";
  const tb = document.createElement("header"); tb.className = "topbar";
  tb.innerHTML = `
    <button type="button" class="menu-btn" id="menuBtn" aria-label="Open menu">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
    </button>
    <div class="breadcrumb" id="breadcrumb"><b>${esc(CFG.title)}</b></div>
    <div class="top-right">
      <button type="button" class="top-cmdk" id="topCmdk" aria-label="Quick search">🔍</button>
      <button type="button" class="ask-pill" id="topAskBtn" hidden>💬 <span class="ask-txt">Ask AI</span></button>
      <select id="themeSelect" class="theme-select" aria-label="Choose theme" title="Choose color theme">
        <option value="liquid">◉ Liquid Clear</option>
        <option value="liquid-tinted">◑ Liquid Tinted</option>
        <option value="glass">✦ Glass</option>
        <option value="charcoal">▪ Charcoal</option>
        <option value="random">◈ Random</option>
        <option value="frost">○ Frost</option>
        <option value="dark">🌙 Dark</option>
        <option value="light">☀️ Light</option>
      </select>
    </div>`;

  // Move live-status into sidebar footer cleanly
  const liveEl = document.getElementById("live-status");
  if (liveEl) sb.querySelector("#sbFoot").appendChild(liveEl);

  // Move main into shell
  main.parentNode.insertBefore(app, main);
  mc.append(tb, main);
  app.append(sb, bd, mc);

  // Command palette modal
  const cmdkBg = document.createElement("div");
  cmdkBg.className = "cmdk-bg"; cmdkBg.id = "cmdkBg"; cmdkBg.hidden = true;
  cmdkBg.innerHTML = `<div class="cmdk" role="dialog" aria-modal="true" aria-label="Quick jump">
    <div class="cmdk-in-wrap">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input type="text" class="cmdk-in" id="cmdkIn" placeholder="Jump to any page or section…" autocomplete="off">
      <kbd>Esc</kbd>
    </div>
    <div class="cmdk-list" id="cmdkList"></div>
    <div class="cmdk-foot"><span>↑↓ Navigate</span><span>↵ Open</span><span>Esc Close</span></div>
  </div>`;
  document.body.appendChild(cmdkBg);

  // Polish Buffett company picker if present
  const pk = main.querySelector(".pick");
  if (pk && pk.parentElement === main) {
    const card = document.createElement("div"); card.className = "picker-card";
    const row = document.createElement("div"); row.className = "picker-row";
    const srch = main.querySelector(".srch");
    const cap = srch ? srch.nextElementSibling : null;
    pk.before(card);
    row.appendChild(pk);
    if (srch) row.appendChild(srch);
    card.appendChild(row);
    if (cap && cap.classList.contains("cap")) card.appendChild(cap);
  }

  // Group lookup for sidebar
  const groupOf = name => {
    for (const g of CFG.groups) {
      if (g.items.some(it => it[0] === name)) return g.title;
    }
    return "Dashboard";
  };

  // Show tab helper
  const showTab = (idx, skipHash) => {
    if (idx < 0 || idx >= tabButtons.length) return;
    tabButtons.forEach((b, j) => b.classList.toggle("on", j === idx));
    tabPanes.forEach((p, j) => p.classList.toggle("on", j === idx));
    const nm = tabNames[idx];
    if (!skipHash) history.replaceState(null, "", "#" + encodeURIComponent(nm));
    sb.querySelectorAll(".nav-item").forEach(el => {
      const on = +el.dataset.i === idx;
      el.classList.toggle("on", on);
      if (on) el.setAttribute("aria-current", "page"); else el.removeAttribute("aria-current");
    });
    const grp = groupOf(nm);
    document.getElementById("breadcrumb").innerHTML =
      `<span>${esc(grp)}</span><span class="sep">›</span><b>${esc(nm)}</b>`;
    enhancePane(tabPanes[idx], nm);
    window.scrollTo({ top: 0, behavior: "instant" });
  };
  window.showEconTab = nm => {
    const i = tabNames.indexOf(nm);
    if (i >= 0) { showTab(i); document.body.classList.remove("nav-open"); return true; }
    return false;
  };

  // Build grouped sidebar nav
  const sbNav = document.getElementById("sbNav");
  const used = new Set();
  const addGroup = (title, items) => {
    const valid = items.filter(([nm]) => tabNames.includes(nm));
    if (!valid.length) return;
    const grp = document.createElement("div"); grp.className = "nav-group";
    const gb = document.createElement("button"); gb.type = "button"; gb.className = "nav-gbtn";
    gb.setAttribute("aria-expanded", "true");
    gb.innerHTML = `<span>${esc(title)}</span><span class="ng-car" aria-hidden="true">▾</span>`;
    gb.onclick = () => { const c = grp.classList.toggle("closed"); gb.setAttribute("aria-expanded", c ? "false" : "true"); };
    const list = document.createElement("div"); list.className = "nav-items";
    valid.forEach(([nm, icon]) => {
      const idx = tabNames.indexOf(nm); used.add(idx);
      const b = document.createElement("button"); b.type = "button"; b.className = "nav-item"; b.dataset.i = idx;
      b.innerHTML = `${ICONS[icon] || ICONS.chart}<span class="ni-lbl">${esc(nm)}</span>`;
      b.onclick = () => { showTab(idx); document.body.classList.remove("nav-open"); };
      list.appendChild(b);
    });
    grp.append(gb, list); sbNav.appendChild(grp);
  };
  CFG.groups.forEach(g => addGroup(g.title, g.items));
  const extra = tabNames.map((n, i) => [n, i]).filter(([, i]) => !used.has(i)).map(([n]) => [n, "list"]);
  if (extra.length) addGroup("More", extra);

  // Wire nested nav.tabs (if any)
  main.querySelectorAll("nav.tabs").forEach(nav => {
    if (nav === primaryNav) return;
    const panes = []; let n = nav.nextElementSibling;
    while (n && n.classList.contains("pane")) { panes.push(n); n = n.nextElementSibling; }
    nav.querySelectorAll(".tb").forEach(b => b.onclick = () => {
      nav.querySelectorAll(".tb").forEach(x => x.classList.remove("on"));
      panes.forEach(p => p.classList.remove("on"));
      b.classList.add("on");
      const p = panes[+b.dataset.i]; if (p) p.classList.add("on");
    });
  });

  // Dynamic Light/Dark iframe chart theme swapping (100% transparent on all 6 themes!)
  const toLightSrc = darkDoc => {
    return darkDoc
      .replace(/color-scheme\s*:\s*dark/gi, "color-scheme: light")
      .replace(/content="dark"/gi, 'content="light"')
      .replace(/"bg"\s*:\s*"[^"]*"/g, '"bg": "#ffffff"')
      .replace(/"text"\s*:\s*"[^"]*"/g, '"text": "#1d1d1f"')
      .replace(/"muted"\s*:\s*"[^"]*"/g, '"muted": "#58585e"')
      .replace(/"grid"\s*:\s*"[^"]*"/g, '"grid": "rgba(15,23,42,0.10)"')
      .replace(/"axis"\s*:\s*"[^"]*"/g, '"axis": "rgba(15,23,42,0.22)"')
      .replace(/"neutral"\s*:\s*"[^"]*"/g, '"neutral": "rgba(15,23,42,0.12)"')
      .replace(/background:\s*#262626;\s*border:\s*1px solid #525252;/g, "background: rgba(255,255,255,0.94); border: 1px solid rgba(15,23,42,0.16);")
      .replace(/background:\s*rgba\(16,\s*22,\s*36,\s*0\.92\);\s*border:\s*1px solid rgba\(255,\s*255,\s*255,\s*0\.18\);/g, "background: rgba(255,255,255,0.94); border: 1px solid rgba(15,23,42,0.16);")
      .replace(/#tip \.k \{ color: #A8A8A8; \}/g, "#tip .k { color: #58585e; }")
      .replace(/box-shadow: 0 2px 8px rgba\(0,0,0,\.5\);/g, "box-shadow: 0 4px 14px rgba(15,23,42,0.14);")
      .replace(/color:\s*#F4F4F4/gi, "color: #1d1d1f");
  };
  let lastLight = isLightTheme(curTheme());
  const applyIframeThemes = (force) => {
    const lt = isLightTheme(curTheme());
    if (!force && lt === lastLight) return;
    lastLight = lt;
    document.querySelectorAll("iframe[srcdoc]").forEach(f => {
      if (!f.dataset.darkSrc) f.dataset.darkSrc = f.getAttribute("srcdoc") || "";
      f.setAttribute("allowtransparency", "true");
      if (lt) {
        if (!f.dataset.lightSrc) f.dataset.lightSrc = toLightSrc(f.dataset.darkSrc);
        f.srcdoc = f.dataset.lightSrc;
      } else {
        f.srcdoc = f.dataset.darkSrc;
      }
    });
  };

  // Theme controls
  const syncTheme = () => {
    const t = curTheme();
    document.querySelectorAll(".themesw button").forEach(b => {
      const on = b.dataset.t === t;
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    const ts = document.getElementById("themeSelect"); if (ts) ts.value = t;
  };
  const setTheme = t => {
    if (!VALID_THEMES.includes(t)) t = "random";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("theme", t); } catch (e) {}
    syncTheme();
    applyIframeThemes(false);
  };
  document.addEventListener("click", e => { const b = e.target.closest(".themesw button"); if (b) setTheme(b.dataset.t); });
  document.addEventListener("change", e => { if (e.target && e.target.id === "themeSelect") setTheme(e.target.value); });

  // Pane enhancement: frame charts, add sortable/filterable tables, and turn long 4+ h3 panes into single-screen sub-tabs!
  const VIEW_ALL = {};
  const SUB_IDX = {};
  const enhancePane = (pane, name) => {
    if (!pane) return;
    if (!pane.dataset.enhanced) {
      pane.dataset.enhanced = "1";
      // Frame standalone chart iframes in frosted .chart-card
      pane.querySelectorAll("iframe").forEach(f => {
        if (f.closest(".chart-card")) return;
        const wrap = document.createElement("div"); wrap.className = "chart-card";
        f.parentNode.insertBefore(wrap, f); wrap.appendChild(f);
      });
      // Mark chart column rows nicely
      pane.querySelectorAll(".cols").forEach(c => {
        if (c.querySelector("iframe") && !c.querySelector(".metric")) c.classList.add("charts-row");
      });
      // Add live filter box + column sorting on tables
      pane.querySelectorAll(".tbl").forEach(tbl => {
        const table = tbl.querySelector("table"); if (!table) return;
        const tbody = table.querySelector("tbody"); const rows = tbody ? [...tbody.querySelectorAll("tr")] : [];
        // Click-to-sort
        const ths = [...table.querySelectorAll("thead th")];
        let sk = -1, asc = true;
        ths.forEach((th, ci) => {
          const base = th.textContent.trim();
          th.onclick = () => {
            asc = sk === ci ? !asc : (ci > 0 ? false : true); sk = ci;
            ths.forEach((o, j) => o.textContent = o.dataset.base + (j === ci ? (asc ? " ▲" : " ▼") : ""));
            const sorted = [...tbody.querySelectorAll("tr")].sort((a, b) => {
              const av = (a.children[ci]?.textContent || "").trim().replace(/[$,%+]/g, "").replace(/,/g, "");
              const bv = (b.children[ci]?.textContent || "").trim().replace(/[$,%+]/g, "").replace(/,/g, "");
              const an = parseFloat(av), bn = parseFloat(bv);
              const d = (!isNaN(an) && !isNaN(bn) && av !== "" && bv !== "") ? an - bn : av.localeCompare(bv);
              return asc ? d : -d;
            });
            sorted.forEach(r => tbody.appendChild(r));
          };
          th.dataset.base = base;
        });
        // Auto search box for tables with 10+ rows
        if (rows.length >= 10 && !tbl.previousElementSibling?.classList.contains("tbl-filter")) {
          const bar = document.createElement("div"); bar.className = "tbl-filter";
          const inp = document.createElement("input"); inp.type = "search"; inp.placeholder = `Filter ${rows.length} rows…`;
          const cnt = document.createElement("span"); cnt.textContent = `${rows.length} rows`;
          inp.oninput = () => {
            const q = inp.value.trim().toLowerCase(); let n = 0;
            rows.forEach(r => { const ok = !q || r.textContent.toLowerCase().includes(q); r.style.display = ok ? "" : "none"; if (ok) n++; });
            cnt.textContent = `Showing ${n} of ${rows.length}`;
          };
          bar.append(inp, cnt);
          tbl.parentNode.insertBefore(bar, tbl);
        }
      });

      // Organize long tabs (3+ top-level h3 sections) into clean single-screen sub-tabs with a "Show all" toggle!
      const kids = [...pane.children];
      const lead = [], sections = [];
      let cur = null;
      kids.forEach(el => {
        if (el.tagName === "H3") {
          cur = { title: el.textContent.trim(), nodes: [el] };
          sections.push(cur);
        } else if (cur) {
          cur.nodes.push(el);
        } else {
          lead.push(el);
        }
      });
      if (sections.length >= 3) {
        const row = document.createElement("div"); row.className = "tab-head-row";
        const bar = document.createElement("div"); bar.className = "mtabs"; bar.setAttribute("role", "tablist");
        const tog = document.createElement("button"); tog.type = "button"; tog.className = "view-toggle";
        row.append(bar, tog);
        const panels = sections.map(s => {
          const d = document.createElement("div"); d.className = "tsec-pane"; d.setAttribute("role", "tabpanel");
          d.setAttribute("data-tlabel", s.title);
          s.nodes.forEach(n => d.appendChild(n));
          return d;
        });
        const btns = sections.map((s, i) => {
          const short = s.title.length > 26 ? s.title.slice(0, 26).replace(/\s+\S*$/, "") + "…" : s.title;
          const b = document.createElement("button"); b.type = "button"; b.className = "tab-btn"; b.title = s.title; b.textContent = short;
          b.onclick = () => pick(i);
          bar.appendChild(b); return b;
        });
        const pick = i => {
          SUB_IDX[name] = i;
          panels.forEach((p, j) => p.classList.toggle("on", j === i));
          btns.forEach((b, j) => b.classList.toggle("on", j === i));
        };
        const syncAll = () => {
          const all = !!VIEW_ALL[name];
          pane.classList.toggle("show-all", all);
          bar.style.display = all ? "none" : "";
          tog.textContent = all ? "⊞ Tabbed view" : "▤ Show all on one page";
        };
        tog.onclick = () => { VIEW_ALL[name] = !VIEW_ALL[name]; syncAll(); };
        if (lead.length) lead[lead.length - 1].after(row); else pane.prepend(row);
        let after = row; panels.forEach(pn => { after.after(pn); after = pn; });
        pick(Math.min(SUB_IDX[name] || 0, sections.length - 1));
        syncAll();
      }
    }
  };

  // Topbar Ask AI button mirrors #aiFab once chat_widget initializes
  const syncAsk = () => {
    const fab = document.getElementById("aiFab"), btn = document.getElementById("topAskBtn");
    if (fab && btn) { btn.hidden = false; btn.onclick = () => fab.click(); }
  };
  setTimeout(syncAsk, 250); setTimeout(syncAsk, 1200);

  // Command Palette (Ctrl+K / /)
  const initCmdK = () => {
    const bg = document.getElementById("cmdkBg"), inp = document.getElementById("cmdkIn"), list = document.getElementById("cmdkList");
    let items = [], hi = 0;
    const allEntries = [];
    tabNames.forEach((nm, idx) => allEntries.push({ cat: "Pages", title: nm, sub: groupOf(nm), tag: "Page", act: () => showTab(idx) }));
    tabPanes.forEach((pn, idx) => {
      pn.querySelectorAll("h3").forEach(hd => {
        allEntries.push({ cat: "Sections", title: hd.textContent.trim(), sub: tabNames[idx], tag: "Section", act: () => {
          showTab(idx);
          setTimeout(() => {
            const sp = hd.closest(".tsec-pane");
            if (sp) {
              const allSp = [...pn.querySelectorAll(".tsec-pane")];
              const sIdx = allSp.indexOf(sp);
              const sBtn = pn.querySelectorAll(".tab-btn")[sIdx];
              if (sBtn) sBtn.click();
            }
            hd.scrollIntoView({ behavior: "smooth", block: "start" });
          }, 50);
        }});
      });
    });
    const build = q => {
      const qq = q.trim().toLowerCase();
      const hits = allEntries.filter(x => !qq || (x.title + " " + x.sub).toLowerCase().includes(qq));
      const grouped = {}; hits.forEach(x => (grouped[x.cat] = grouped[x.cat] || []).push(x));
      items = []; let html = "";
      Object.entries(grouped).forEach(([cat, arr]) => {
        html += `<div class="cmdk-grp">${esc(cat)}</div>`;
        arr.slice(0, qq ? 12 : 8).forEach(it => {
          const i = items.length; items.push(it);
          html += `<button type="button" class="cmdk-item" data-i="${i}"><div><b>${esc(it.title)}</b><span>${esc(it.sub)}</span></div><span class="ck-tag">${esc(it.tag)}</span></button>`;
        });
      });
      if (!items.length) html = `<div style="padding:20px;text-align:center;color:var(--muted)">No matches for "${esc(q)}".</div>`;
      list.innerHTML = html; hi = 0; mark();
      list.querySelectorAll(".cmdk-item").forEach(b => b.onclick = () => { bg.hidden = true; items[+b.dataset.i].act(); });
    };
    const mark = () => list.querySelectorAll(".cmdk-item").forEach((b, i) => { b.classList.toggle("hi", i === hi); if (i === hi) b.scrollIntoView({ block: "nearest" }); });
    const open = () => { bg.hidden = false; inp.value = ""; build(""); inp.focus(); };
    inp.oninput = () => build(inp.value);
    inp.onkeydown = e => {
      if (e.key === "ArrowDown") { e.preventDefault(); hi = (hi + 1) % Math.max(items.length, 1); mark(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); hi = (hi - 1 + Math.max(items.length, 1)) % Math.max(items.length, 1); mark(); }
      else if (e.key === "Enter" && items[hi]) { e.preventDefault(); bg.hidden = true; items[hi].act(); }
      else if (e.key === "Escape") { e.preventDefault(); bg.hidden = true; }
    };
    bg.onclick = e => { if (e.target === bg) bg.hidden = true; };
    document.getElementById("sbSearch").onclick = open;
    document.getElementById("topCmdk").onclick = open;
    document.addEventListener("keydown", e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); bg.hidden ? open() : (bg.hidden = true); }
      else if (e.key === "/" && bg.hidden && !/INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || "")) { e.preventDefault(); open(); }
    });
  };

  // Mobile drawer + brand click
  document.getElementById("menuBtn").onclick = () => document.body.classList.add("nav-open");
  document.getElementById("sbClose").onclick = () => document.body.classList.remove("nav-open");
  document.getElementById("sbBackdrop").onclick = () => document.body.classList.remove("nav-open");
  document.getElementById("sbBrand").onclick = () => { showTab(0); document.body.classList.remove("nav-open"); };

  // Initialize theme + starting tab from URL hash
  syncTheme();
  applyIframeThemes(true);
  const hash = decodeURIComponent(location.hash.slice(1));
  const startIdx = Math.max(0, tabNames.indexOf(hash));
  showTab(startIdx, true);
  initCmdK();
})();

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
           f"<title>U.S. Economy</title><script>try{{var _t=localStorage.getItem(\"theme\");document.documentElement.dataset.theme=[\"liquid\",\"liquid-tinted\",\"glass\",\"charcoal\",\"random\",\"frost\",\"dark\",\"light\"].indexOf(_t)>=0?_t:\"random\";}}catch(e){{document.documentElement.dataset.theme=\"random\";}}</script><style>{CSS}</style></head><body><main>"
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
