"""Search by president: pick a president and see every measure of each of their terms in one pop-up.

Used twice: app.py shows a select box and a Streamlit dialog; build_site.py (the fast page) gets
static_html(), a search box and a pop-up made of plain HTML and JavaScript with the data built in.
Each figure also shows its rank among all terms, so a number can be read without the bar charts.
"""

from __future__ import annotations

import html
import json
import math

# (tab, [(column, label, decimals, suffix, better, signed)]); better: "high", "low" or None (no rank)
GROUPS = [
    ("Overview", [
        ("annualized_growth_pct", "Real GDP growth per year", 1, "%", "high", False),
        ("inflation_annualized_pct", "Inflation per year", 1, "%", "low", False),
        ("jobs_added_m", "Jobs added (millions)", 2, "", "high", True),
        ("unemployment_avg_pct", "Average unemployment", 1, "%", "low", False),
        ("debt_added_t", "Debt added ($ trillions)", 2, "", "low", False),
        ("wages_change_pct", "Hourly wages change", 1, "%", "high", True),
    ]),
    ("Growth and prices", [
        ("overall_growth_pct", "Real GDP growth, whole term", 1, "%", "high", False),
        ("annualized_growth_pct", "Real GDP growth per year", 1, "%", "high", False),
        ("growth_type", "Growth type", None, "", None, False),
        ("industries_growing", "Industries adding to growth (of 22)", 0, "", "high", False),
        ("inflation_overall_pct", "Inflation, whole term", 1, "%", "low", False),
        ("inflation_annualized_pct", "Inflation per year", 1, "%", "low", False),
    ]),
    ("Jobs", [
        ("jobs_start_m", "Payroll jobs at start (millions)", 2, "", None, False),
        ("jobs_end_m", "Payroll jobs at end (millions)", 2, "", None, False),
        ("jobs_added_m", "Jobs added (millions)", 2, "", "high", True),
        ("jobs_per_month_k", "Jobs added per month (thousands)", 0, "", "high", True),
        ("unemployment_start_pct", "Unemployment at start", 1, "%", None, False),
        ("unemployment_end_pct", "Unemployment at end", 1, "%", "low", False),
        ("unemployment_avg_pct", "Average unemployment", 1, "%", "low", False),
        ("unemployment_change_pts", "Unemployment change (points)", 1, "", "low", True),
        ("wages_change_pct", "Hourly wages change", 1, "%", "high", True),
    ]),
    ("Debt", [
        ("debt_start_t", "Debt at start ($ trillions)", 2, "", None, False),
        ("debt_end_t", "Debt at end ($ trillions)", 2, "", None, False),
        ("debt_added_t", "Debt added ($ trillions)", 2, "", "low", False),
        ("debt_increase_pct", "Debt increase", 1, "%", "low", False),
        ("debt_added_per_year_t", "Debt added per year ($ trillions)", 2, "", "low", False),
        ("debt_gdp_start_pct", "Debt / GDP at start", 1, "%", None, False),
        ("debt_gdp_end_pct", "Debt / GDP at end", 1, "%", "low", False),
        ("debt_gdp_change_pts", "Debt / GDP change (points)", 1, "", "low", True),
    ]),
    ("Rates and housing", [
        ("fed_funds_avg_pct", "Average fed funds rate", 2, "%", None, False),
        ("treasury_10y_avg_pct", "Average 10-year Treasury yield", 2, "%", None, False),
        ("mortgage_30y_avg_pct", "Average 30-year mortgage rate", 2, "%", None, False),
        ("afford_index_start", "Housing affordability index at start", 0, "", None, False),
        ("afford_index_end", "Housing affordability index at end", 0, "", "high", False),
        ("afford_index_change", "Housing affordability change (points)", 1, "", "high", True),
        ("payment_share_end_pct", "Mortgage payment share of income at end", 1, "%", "low", False),
    ]),
    ("Everyday costs", [
        ("cpi_rent_afford_pct", "Rent: what an hour of pay buys", 1, "%", "high", True),
        ("cpi_food_home_afford_pct", "Groceries: what an hour of pay buys", 1, "%", "high", True),
        ("cpi_gasoline_afford_pct", "Gasoline: what an hour of pay buys", 1, "%", "high", True),
        ("cpi_electricity_afford_pct", "Electricity: what an hour of pay buys", 1, "%", "high", True),
        ("cpi_car_insurance_afford_pct", "Car insurance: what an hour of pay buys", 1, "%", "high", True),
    ]),
]

NOTE = ("These figures describe each period; the business cycle, Congress, the Federal Reserve and world events "
        "all shape them, so they do not credit or blame anyone. Rank 1 is the best of all terms with data.")


def _val(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    try:
        import numpy as np
        if isinstance(v, np.generic):
            v = v.item()
    except ImportError:
        pass
    return v


def _cols(pres) -> list:
    seen, out = set(), []
    for _tab, items in GROUPS:
        for c, *_ in items:
            if c in pres.columns and c not in seen:
                seen.add(c)
                out.append(c)
    return out


def presidents(pres) -> list[str]:
    """Presidents in time order, each once."""
    return list(dict.fromkeys(pres["president"].tolist()))


def _rank(pres, col, better, value):
    """Rank of a value among all terms (1 = best) and how many terms have the measure."""
    if better is None or value is None or col not in pres:
        return None, None
    try:
        vals = [float(x) for x in pres[col].dropna().tolist()]
        v = float(value)
    except (TypeError, ValueError):
        return None, None
    better_count = sum(1 for x in vals if (x > v if better == "high" else x < v))
    return better_count + 1, len(vals)


def fmt(value, decimals, suffix="", signed=False) -> str:
    if value is None:
        return "–"
    if decimals is None:
        return str(value)
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    s = f"{v:+,.{decimals}f}" if signed else f"{v:,.{decimals}f}"
    return s + suffix


def table_rows(pres, president: str, tab: str) -> list[dict]:
    """One row per measure, one column per term, each 'value (rank of n)' (for the Streamlit dialog)."""
    rows = pres[pres["president"] == president]
    items = dict(GROUPS)[tab]
    out = []
    for c, label, dec, suf, better, signed in items:
        if c not in pres.columns or rows[c].isna().all():
            continue
        r = {"Measure": label}
        for _, t in rows.iterrows():
            v = _val(t[c])
            cell = fmt(v, dec, suf, signed)
            rk, n = _rank(pres, c, better, v)
            if rk:
                cell += f"  (#{rk} of {n})"
            r[f"{t['term']} ({t['first_quarter']} to {t['last_quarter']})"] = cell
        out.append(r)
    return out


def static_html(pres) -> str:
    """Search box and pop-up for the fast page: plain HTML, CSS and JavaScript with the data built in."""
    cols = _cols(pres)
    keep = ["president", "term", "first_quarter", "last_quarter", "start", "end", "in_progress"] + cols
    data = [{k: _val(r[k]) for k in keep if k in pres.columns} for _, r in pres.iterrows()]
    groups = [[tab, [list(i) for i in items if i[0] in pres.columns]] for tab, items in GROUPS]
    payload = json.dumps({"rows": data, "groups": groups, "names": presidents(pres), "note": NOTE})
    return ("""<div class="pv-search" id="pvSearch">
  <label for="pvIn"><b>Search by president</b></label>
  <div class="pv-box"><span aria-hidden="true">🔎</span><input id="pvIn" type="search" autocomplete="off" role="combobox"
    aria-expanded="false" aria-controls="pvList" placeholder="Type a name, e.g. Reagan, and pick it to see all their numbers">
  <ul id="pvList" role="listbox" hidden></ul></div>
  <div class="pv-quick" id="pvQuick"></div>
</div>
<div class="pv-back" id="pvBack" hidden><div class="pv-modal" role="dialog" aria-modal="true" aria-labelledby="pvTitle">
  <div class="pv-head"><div><h3 id="pvTitle"></h3><div class="pv-sub" id="pvSub"></div></div>
    <button class="pv-x" id="pvX" aria-label="Close" title="Close (Esc)">✕</button></div>
  <nav class="pv-tabs" id="pvTabs" role="tablist"></nav>
  <div class="pv-body" id="pvBody"></div>
  <div class="pv-foot"><span id="pvNote"></span><button type="button" class="pv-ask" id="pvAsk">💬 Ask AI about this president</button></div>
</div></div>
<style>
.pv-search{margin:10px 0 14px;background:#161b26;border:1px solid #2f3d5c;border-radius:10px;padding:12px 14px}
.pv-search label{display:block;margin-bottom:6px;font-size:15px}
.pv-box{position:relative;display:flex;gap:8px;align-items:center;background:#0f1522;border:1px solid #3b4a6b;border-radius:8px;padding:0 10px}
.pv-box:focus-within{border-color:#648FFF;box-shadow:0 0 0 2px rgba(100,143,255,.3)}
.pv-box input{flex:1;min-width:0;background:none;border:0;color:#f4f4f4;font:inherit;padding:10px 2px;outline:none}
#pvList{position:absolute;left:0;right:0;top:100%;margin:4px 0 0;padding:4px;list-style:none;background:#1c2230;border:1px solid #3b4a6b;border-radius:8px;z-index:20;max-height:320px;overflow:auto;box-shadow:0 8px 24px rgba(0,0,0,.5)}
#pvList li{padding:8px 10px;border-radius:6px;cursor:pointer;display:flex;justify-content:space-between;gap:10px}
#pvList li small{color:#a8a8a8}
#pvList li.hi,#pvList li:hover{background:#0f62fe;color:#fff}#pvList li.hi small,#pvList li:hover small{color:#e0e6ff}
.pv-quick{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.pv-quick button{background:#262f45;color:#d0e2ff;border:1px solid #3b4a6b;border-radius:999px;padding:4px 11px;cursor:pointer;font-size:12.5px}
.pv-quick button:hover{background:#0f62fe;color:#fff;border-color:#0f62fe}
.pv-back{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:900;display:flex;align-items:center;justify-content:center;padding:16px}
.pv-back[hidden]{display:none}
.pv-modal{background:#161616;color:#f4f4f4;border:1px solid #393939;border-radius:14px;width:min(980px,100%);max-height:calc(100vh - 32px);display:flex;flex-direction:column;box-shadow:0 18px 48px rgba(0,0,0,.6)}
.pv-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;padding:14px 18px 6px}
.pv-head h3{margin:0;font-size:21px}.pv-sub{color:#a8a8a8;font-size:13px;margin-top:2px}
.pv-x{background:#262626;border:0;color:#f4f4f4;width:34px;height:34px;border-radius:50%;cursor:pointer;font-size:16px;flex:none}
.pv-tabs{display:flex;flex-wrap:wrap;gap:2px;padding:0 14px;border-bottom:1px solid #333}
.pv-tabs button{background:none;border:0;color:#c6c6c6;font:inherit;font-size:14px;padding:9px 12px;cursor:pointer;border-bottom:2px solid transparent}
.pv-tabs button.on{color:#fff;border-bottom-color:#648FFF}
.pv-body{padding:12px 18px;overflow:auto;min-height:0}
.pv-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px}
.pv-card{background:#1f1f1f;border:1px solid #333;border-radius:10px;padding:10px 12px}
.pv-card .l{color:#a8a8a8;font-size:12.5px}.pv-card .v{font-size:22px;font-weight:600;margin:2px 0}
.pv-card .t{font-size:12px;color:#c6c6c6;display:flex;justify-content:space-between;gap:6px}
.pv-tbl{border-collapse:collapse;width:100%;font-size:14px}
.pv-tbl th,.pv-tbl td{padding:6px 10px;border-bottom:1px solid #2a2a2a;text-align:right;white-space:nowrap}
.pv-tbl th:first-child,.pv-tbl td:first-child{text-align:left;white-space:normal}
.pv-tbl th{color:#c6c6c6;font-weight:600;font-size:12.5px;vertical-align:bottom}
.pv-rk{display:inline-block;min-width:58px;margin-left:6px;font-size:11.5px;padding:1px 6px;border-radius:999px;background:#2a2a2a;color:#c6c6c6;text-align:center}
.pv-rk.good{background:rgba(100,143,255,.22);color:#a6c8ff}.pv-rk.bad{background:rgba(254,97,0,.22);color:#ffb784}
.pv-foot{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 18px 14px;font-size:12px;color:#a8a8a8;border-top:1px solid #2a2a2a}
.pv-ask{background:linear-gradient(135deg,#648FFF,#785EF0);color:#fff;border:0;border-radius:999px;padding:7px 14px;cursor:pointer;font-size:13px;white-space:nowrap}
@media (max-width:700px){.pv-back{padding:0}.pv-modal{max-height:100vh;height:100%;border-radius:0}.pv-foot{flex-direction:column;align-items:stretch}}
</style>
<script>(function(){const PV=""" + payload.replace("</", "<\\/") + """;
const $=id=>document.getElementById(id),inp=$("pvIn"),list=$("pvList"),back=$("pvBack");
const esc=t=>String(t).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt=(v,d,s,sg)=>{if(v===null||v===undefined||v==="")return"–";if(d===null)return String(v);const n=+v;
 if(isNaN(n))return String(v);const t=Number(Math.abs(n).toFixed(d)).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
 return(n<0?"−":sg&&n>0?"+":"")+t+s;};
const rank=(c,b,v)=>{if(!b||v===null||v===undefined||isNaN(+v))return null;const vals=PV.rows.map(r=>r[c]).filter(x=>x!==null&&x!==undefined&&!isNaN(+x)).map(Number);
 const k=vals.filter(x=>b==="high"?x>+v:x<+v).length+1;return[k,vals.length];};
const rk=(c,b,v)=>{const r=rank(c,b,v);if(!r)return"";const[k,n]=r;const cls=k<=Math.ceil(n/3)?"good":k>n-Math.ceil(n/3)?"bad":"";
 return `<span class="pv-rk ${cls}" title="Rank ${k} of ${n} terms with data (1 = best)">#${k} of ${n}</span>`;};
const yr=r=>(r.start||"").slice(0,4)+" to "+(r.in_progress?"now":(r.end||"").slice(0,4));
let cur=null,tab=0,hi=-1;
function terms(name){return PV.rows.filter(r=>r.president===name);}
function render(){const ts=terms(cur),[name,items]=PV.groups[tab];
 $("pvTabs").innerHTML=PV.groups.map((g,i)=>`<button role="tab" aria-selected="${i===tab}" class="${i===tab?"on":""}" data-i="${i}">${esc(g[0])}</button>`).join("");
 $("pvTabs").querySelectorAll("button").forEach(b=>b.onclick=()=>{tab=+b.dataset.i;render();});
 const its=items.filter(([c])=>ts.some(t=>t[c]!==null&&t[c]!==undefined));
 if(!its.length){$("pvBody").innerHTML='<p class="pv-sub">No data on these measures for these years (several series start later).</p>';return;}
 if(tab===0){$("pvBody").innerHTML='<div class="pv-cards">'+its.map(([c,l,d,s,b,sg])=>`<div class="pv-card"><div class="l">${esc(l)}</div>`+
   ts.map(t=>`<div class="t"><span>${esc(t.term)}</span><span><b>${fmt(t[c],d,s,sg)}</b>${rk(c,b,t[c])}</span></div>`).join("")+"</div>").join("")+"</div>";return;}
 $("pvBody").innerHTML='<table class="pv-tbl"><thead><tr><th>Measure</th>'+ts.map(t=>`<th>${esc(t.term)}<br><span class="pv-sub">${esc(t.first_quarter)} to ${esc(t.last_quarter)}</span></th>`).join("")+
  "</tr></thead><tbody>"+its.map(([c,l,d,s,b,sg])=>`<tr><td>${esc(l)}</td>`+ts.map(t=>`<td>${fmt(t[c],d,s,sg)}${rk(c,b,t[c])}</td>`).join("")+"</tr>").join("")+"</tbody></table>";}
function openP(name){cur=name;tab=0;const ts=terms(name);$("pvTitle").textContent=name;
 $("pvSub").textContent=ts.length+(ts.length===1?" term":" terms")+" · "+ts.map(t=>t.term+" ("+yr(t)+")").join(", ");
 $("pvNote").textContent=PV.note;$("pvAsk").hidden=!window.askAI;render();back.hidden=false;document.body.style.overflow="hidden";$("pvX").focus();}
function closeP(){back.hidden=true;document.body.style.overflow="";}
$("pvX").onclick=closeP;back.onclick=e=>{if(e.target===back)closeP();};
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!back.hidden)closeP();});
$("pvAsk").onclick=()=>{const n=cur;closeP();if(window.askAI)window.askAI(`How did the economy do while ${n} was president, compared with other terms?`);};
const norm=t=>t.toLowerCase().replace(/[^a-z ]/g,"");
function show(){const t=norm(inp.value).trim();const m=PV.names.filter(n=>!t||norm(n).split(" ").some(w=>w.startsWith(t))||norm(n).includes(t));
 hi=m.length?0:-1;list.innerHTML=m.length?m.map((n,i)=>{const ts=terms(n);return`<li role="option" data-n="${esc(n)}" class="${i===hi?"hi":""}">${esc(n)}<small>${esc(yr(ts[0]).slice(0,4)+" to "+yr(ts[ts.length-1]).split(" to ")[1])}</small></li>`;}).join(""):'<li aria-disabled="true">No president by that name</li>';
 list.hidden=false;inp.setAttribute("aria-expanded","true");
 list.querySelectorAll("li[data-n]").forEach(li=>li.onmousedown=e=>{e.preventDefault();pick(li.dataset.n);});}
function pick(n){inp.value=n;list.hidden=true;inp.setAttribute("aria-expanded","false");openP(n);}
inp.addEventListener("input",show);inp.addEventListener("focus",show);
inp.addEventListener("blur",()=>setTimeout(()=>{list.hidden=true;inp.setAttribute("aria-expanded","false");},100));
inp.addEventListener("keydown",e=>{const li=[...list.querySelectorAll("li[data-n]")];
 if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();if(!li.length)return;hi=(hi+(e.key==="ArrowDown"?1:-1)+li.length)%li.length;
  li.forEach((x,i)=>x.classList.toggle("hi",i===hi));li[hi].scrollIntoView({block:"nearest"});}
 else if(e.key==="Enter"){e.preventDefault();if(li[hi])pick(li[hi].dataset.n);}});
const last=PV.names.slice(-6).reverse();$("pvQuick").innerHTML='<span class="pv-sub">Recent:</span>'+last.map(n=>`<button type="button" data-n="${esc(n)}">${esc(n)}</button>`).join("");
$("pvQuick").querySelectorAll("button").forEach(b=>b.onclick=()=>openP(b.dataset.n));
})();</script>""")
