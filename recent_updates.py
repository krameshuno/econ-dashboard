"""What is new: the data sources that brought new data in the last few days, and the tabs that show them.

data/metadata.json records, for each source, the newest period on file and when new data arrived
(updated_at, set only when the data changed). The fast page shows a one-row "New in the last 10 days"
strip above the tabs and a small "New" badge on each tab that holds fresh data; a badge clears once
the tab is opened and comes back when newer data arrives (remembered per browser). The window is
counted from the moment the page is viewed, not from when it was built. The Streamlit app shows the
same strip and marks the tab names with a dot.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

WINDOW_DAYS = 10

# source: (label, tabs that show it, how to show its latest period)
SOURCES = {
    "bls": ("Jobs report and CPI", ["Overview", "Jobs and claims", "Sectors", "Inflation", "Wages and slack"], "month"),
    "claims": ("Jobless claims", ["Overview", "Jobs and claims"], "week"),
    "tech": ("Job openings", ["Job openings"], "day"),
    "rates": ("Interest rates", ["Interest rates"], "day"),
    "treasury_curve": ("Treasury yield curve", ["Interest rates"], "day"),
    "bea_gdp": ("GDP", ["Overview", "GDP growth"], "quarter"),
    "bea_industry": ("GDP by industry", ["GDP growth"], "quarter"),
    "debt": ("Federal debt", ["Federal debt"], "day"),
    "debt_gdp": ("Debt to GDP", ["Federal debt"], "quarter"),
    "valuation": ("Buffett Indicator", ["Insights"], "quarter"),
    "adp": ("ADP private payrolls", ["Jobs and claims"], "month"),
}


# Sources shown together as one chip in the strip (the first one names it)
GROUP = {"treasury_curve": "rates", "debt_gdp": "debt", "bea_industry": "bea_gdp"}


def period_text(period: str, kind: str) -> str:
    """'2026-11-01' -> 'Nov 2026'; '2026-07-01' -> '2026 Q3'; '2026-12-19' -> 'week of Dec 19'."""
    try:
        if kind == "quarter":
            if "Q" in period:
                return period.replace("Q", " Q")
            d = datetime.strptime(period[:10], "%Y-%m-%d")
            return f"{d.year} Q{(d.month - 1) // 3 + 1}"
        d = datetime.strptime(period[:10], "%Y-%m-%d")
        if kind == "month":
            return d.strftime("%b %Y")
        if kind == "week":
            return f"week of {d.strftime('%b')} {d.day}"
        return f"through {d.strftime('%b')} {d.day}"
    except ValueError:
        return period


def _when(updated_at: str) -> datetime | None:
    try:
        return datetime.strptime(updated_at, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def items(meta: dict) -> list[dict]:
    """Every known source with its label, tabs, period text and arrival time (ISO), newest first."""
    out = []
    for key, (label, tabs, kind) in SOURCES.items():
        m = meta.get(key) or {}
        when = _when(m.get("updated_at", ""))
        if when is None:
            continue
        out.append({"key": key, "group": GROUP.get(key, key), "label": label, "tabs": tabs, "period": period_text(str(m.get("latest_period", "")), kind),
                    "at": when.strftime("%Y-%m-%dT%H:%M:00Z")})
    return sorted(out, key=lambda i: i["at"], reverse=True)


def recent(meta: dict, now: datetime | None = None, days: int = WINDOW_DAYS) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    return [i for i in items(meta)
            if (now - datetime.strptime(i["at"], "%Y-%m-%dT%H:%M:00Z").replace(tzinfo=timezone.utc)).days < days]


def fresh_tabs(meta: dict, now: datetime | None = None) -> set[str]:
    return {t for i in recent(meta, now) for t in i["tabs"]}


def streamlit_html(meta: dict) -> str:
    """The strip for the Streamlit app (no script: Streamlit strips it)."""
    rec = recent(meta)
    if not rec:
        return ""
    groups: dict[str, list[dict]] = {}
    for i in rec:                                   # newest first, so each group's first item is its newest
        groups.setdefault(i["group"], []).append(i)
    chips = ""
    for key, parts in groups.items():
        lead = next((p for p in parts if p["key"] == key), parts[0])
        at = datetime.strptime(parts[0]["at"], "%Y-%m-%dT%H:%M:00Z")
        tip = "; ".join(f'{p["label"]}: {p["period"]}' for p in parts)
        chips += f'<span class="ru-c" title="{tip}"><b>{lead["label"]}</b><span class="ru-d">{at:%b} {at.day}</span></span>'

    return (f'<div class="ru"><span class="ru-l">● New in the last {WINDOW_DAYS} days</span>{chips}</div>' + CSS)


def streamlit_tab_css(meta: dict, tab_names: list[str], key: str) -> str:
    """CSS that puts a small "New" pill after each fresh tab's name in the keyed container's tab bar."""
    fresh = fresh_tabs(meta)
    sel = ",".join(f'.st-key-{key} [data-baseweb="tab-list"] > button:nth-of-type({i + 1}) p::after'
                   for i, t in enumerate(tab_names) if t in fresh)
    if not sel:
        return ""
    return ("<style>" + sel + '{content:"New";margin-left:6px;padding:0 6px;border-radius:999px;background:#648FFF;'
            "color:#0e1117;font-size:10.5px;font-weight:700;line-height:16px;letter-spacing:.3px}</style>")


CSS = """<style>
.ru{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;margin:6px 0 8px;font-size:12.5px}
.ru-l{color:var(--blue-text,#78a9ff);font-weight:700;white-space:nowrap}
.ru-c{display:inline-flex;align-items:center;gap:5px;background:var(--blue-soft,rgba(22,33,58,0.85));border:1px solid var(--line-strong,rgba(47,74,127,0.7));color:var(--text,#d0e2ff);border-radius:999px;padding:3px 10px;white-space:nowrap;transition:all .14s ease}
button.ru-c{cursor:pointer;font:inherit;font-size:12.5px}button.ru-c:hover{background:var(--blue,#0f62fe);border-color:var(--blue,#0f62fe);color:#fff}
button.ru-c:hover b,button.ru-c:hover .ru-d{color:#fff}
.ru-c b{color:var(--text,#fff);font-weight:600}.ru-c .ru-d{color:var(--blue-text,#a6c8ff)}
.ru-none{color:var(--muted,#a8a8a8)}
nav.tabs .tb[data-new]::after{content:"New";display:inline-block;margin-left:6px;padding:0 6px;border-radius:999px;background:#648FFF;color:#0e1117;font-size:10.5px;font-weight:700;line-height:16px;vertical-align:2px;letter-spacing:.3px;animation:runew 1.6s ease-in-out 2}
@keyframes runew{50%{box-shadow:0 0 0 4px rgba(100,143,255,.35)}}
</style>"""


def static_html(meta: dict) -> str:
    """Strip and tab badges for the fast page. The 10 days are counted in the browser, when the page is viewed."""
    data = json.dumps({"items": items(meta), "days": WINDOW_DAYS}).replace("</", "<\\/")
    return ('<div class="ru" id="ruStrip" aria-label="Data that is new in the last days"></div>' + CSS + """
<script>(function(){const RU=""" + data + """;
const now=Date.now(),day=86400000,rec=RU.items.filter(i=>now-new Date(i.at)<RU.days*day);
const esc=t=>String(t).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const md=d=>new Date(d).toLocaleDateString("en-US",{month:"short",day:"numeric",timeZone:"America/New_York"});
const strip=document.getElementById("ruStrip");
if(!rec.length){const last=RU.items[0];strip.innerHTML=`<span class="ru-none">No new data in the last ${RU.days} days`+(last?` · newest: ${esc(last.label)}, ${md(last.at)}`:"")+"</span>";}
else{const groups=[];rec.forEach(i=>{let g=groups.find(x=>x.group===i.group);if(!g){g={group:i.group,first:i,parts:[]};groups.push(g);}
  if(i.key===i.group)g.first=i;g.parts.push(i);});      // newest first, so a group's date is its newest arrival
 strip.innerHTML=`<span class="ru-l">● New in the last ${RU.days} days</span>`+groups.map(g=>`<button type="button" class="ru-c" data-tab="${esc(g.first.tabs[0])}" title="${esc(g.parts.map(p=>`${p.label}: ${p.period}, arrived ${md(p.at)}`).join("; "))}. Opens the ${esc(g.first.tabs[0])} tab."><b>${esc(g.first.label)}</b><span class="ru-d">${md(g.parts[0].at)}</span></button>`).join("");}
// Badge each top tab that shows fresh data, until it is opened; newer data brings the badge back
const seenKey=t=>"econSeen:"+t,newest={};
rec.forEach(i=>i.tabs.forEach(t=>{if(!newest[t]||i.at>newest[t])newest[t]=i.at;}));
function mark(){const nav=document.querySelector("main nav.tabs");
 strip.querySelectorAll("button.ru-c").forEach(c=>c.onclick=()=>{
  if(window.showEconTab&&window.showEconTab(c.dataset.tab))return;
  const b=nav&&[...nav.querySelectorAll(".tb")].find(x=>x.textContent.trim()===c.dataset.tab);
  if(b){b.click();nav.scrollIntoView({block:"start",behavior:"smooth"});}});
 if(!nav)return;
 nav.querySelectorAll(".tb").forEach(b=>{const t=b.textContent,n=newest[t];let s=null;try{s=localStorage.getItem(seenKey(t));}catch(e){}
  if(n&&(!s||s<n)&&!b.classList.contains("on")){b.dataset.new="1";b.title="New data since your last visit to this tab";}
  b.addEventListener("click",()=>{if(b.dataset.new){delete b.dataset.new;b.removeAttribute("title");}
   if(n)try{localStorage.setItem(seenKey(t),n);}catch(e){}});
  if(b.classList.contains("on")&&n)try{localStorage.setItem(seenKey(t),n);}catch(e){}});}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",mark);else mark();
})();</script>""")
