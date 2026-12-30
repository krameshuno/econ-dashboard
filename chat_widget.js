// Ask AI: unified frosted-glass, top-anchored streaming chat widget shared across all dashboards.
// CHAT (set by the page): url, system, title, sub, greeting, hints, placeholder, nudge, foot, app, and either
// prefix + built (the page's ctx.txt is the data) or context (a function returning the data as text).
// Optional: ctx_note (text or function put before the data), label (the button's tooltip), followUps (array).
function initChat() {
  const fab = CHAT.url ? "" : ` href="${CHAT.app}" target="_blank" rel="noopener"`;
  const ICON_CHAT = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path fill="currentColor" d="M12 3C6.5 3 2 6.8 2 11.5c0 2.4 1.2 4.6 3.1 6.1L4.3 21l3.9-1.9c1.2.4 2.5.6 3.8.6 5.5 0 10-3.8 10-8.5S17.5 3 12 3zm-4 9.7a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4zm4 0a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4zm4 0a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4z"/></svg>';
  const ICON_X = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M18.3 5.7L12 12l6.3 6.3-1.4 1.4L10.6 13.4 4.3 19.7 2.9 18.3 9.2 12 2.9 5.7l1.4-1.4 6.3 6.3 6.3-6.3z"/></svg>';
  const ICON_SEND = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3.4 20.4l17.5-7.5c.8-.4.8-1.5 0-1.8L3.4 3.6c-.7-.3-1.4.3-1.3 1l1.3 6.3 9.1 1.1-9.1 1.1-1.3 6.3c-.1.7.6 1.3 1.3 1z"/></svg>';
  const label = CHAT.label || CHAT.title;
  document.body.insertAdjacentHTML("beforeend", `<a class="ai-fab" id="aiFab" role="button" aria-label="Chat: ${label}" title="${label}"${fab}><span class="ai-fi">${ICON_CHAT}</span><span class="ai-fx">${ICON_X}</span></a>
<div class="ai-nudge" id="aiNudge" hidden>${CHAT.nudge || "<b>👋 Questions about this dashboard?</b><br>Ask me in plain words."} <button id="aiNudgeX" aria-label="Dismiss">✕</button></div>
<div class="ai-pop" id="aiPop" hidden role="dialog" aria-label="${CHAT.title}">
  <div class="ai-head">
    <div class="ai-av" aria-hidden="true">${ICON_CHAT}</div>
    <div class="ai-ht"><b>${CHAT.title}</b><div class="ai-sub"><span class="ai-on"></span>${CHAT.sub || "Answers from this page's data"}</div></div>
    <button id="aiBig" class="ai-hb" type="button" title="Bigger chat window" aria-label="Bigger chat window" aria-pressed="false">⤢</button>
    <button id="aiNew" class="ai-hb" title="Start a new chat" aria-label="Start a new chat">↻</button>
    <button id="aiX" class="ai-hb" title="Close (Esc)" aria-label="Close">${ICON_X}</button>
  </div>
  <nav class="ai-nav" id="aiNav" hidden aria-label="Jump to question"></nav>
  <div class="ai-log" id="aiLog"></div>
  <button type="button" class="ai-down" id="aiDown" hidden>↓ More below</button>
  <form class="ai-comp" id="aiForm"><textarea id="aiQ" rows="1" placeholder="${CHAT.placeholder || "Type your question…"}" aria-label="Your question"></textarea><button id="aiSend" title="Send" aria-label="Send">${ICON_SEND}</button></form>
  <div class="ai-foot"><label>Model <select id="aiModel"><option>checking which models work…</option></select></label><span class="ai-note">Gemma and GPT-OSS can take longer to answer, but they reason more carefully, which helps with comparisons and harder questions.</span><span>Free AI from the <a href="https://nationalresearchplatform.org/" target="_blank" rel="noopener">National Research Platform</a>. ${CHAT.foot || "Answers can be wrong; check key numbers on the page."}</span></div>
</div>`);
  if (!CHAT.url) return;
  const $ = id => document.getElementById(id), pop = $("aiPop"), log = $("aiLog"), q = $("aiQ");
  const down = $("aiDown"), nav = $("aiNav");
  const hasMoreBelow = () => log.scrollHeight - log.scrollTop - log.clientHeight > 60;
  const syncDown = () => {
    if (hasMoreBelow()) { down.style.bottom = (pop.clientHeight - log.offsetTop - log.clientHeight + 10) + "px"; down.hidden = false; }
    else down.hidden = true;
  };
  log.addEventListener("scroll", syncDown, {passive: true});
  down.onclick = () => { log.scrollTo({top: log.scrollHeight, behavior: "smooth"}); down.hidden = true; };
  let turnCount = 0;
  function addJumpChip(turnEl, qText) {
    turnCount++;
    turnEl.id = "aiTurn" + turnCount;
    const short = qText.length > 26 ? qText.slice(0, 26).replace(/\s+\S*$/, "") + "…" : qText;
    const b = document.createElement("button");
    b.type = "button"; b.className = "ai-npill"; b.title = qText;
    b.innerHTML = `<b>Q${turnCount}</b> ${esc(short)}`;
    b.onclick = () => {
      nav.querySelectorAll(".ai-npill").forEach(x => x.classList.toggle("on", x === b));
      log.scrollTo({top: Math.max(0, turnEl.offsetTop - 10), behavior: "smooth"});
    };
    nav.appendChild(b);
    nav.querySelectorAll(".ai-npill").forEach(x => x.classList.toggle("on", x === b));
    nav.hidden = turnCount < 2;
    nav.scrollLeft = nav.scrollWidth;
  }
  function makeCollapsible(el) {
    el.querySelectorAll("h4").forEach(hd => {
      if (hd.dataset.colWired) return;
      hd.dataset.colWired = "1";
      hd.classList.add("ai-hcol");
      hd.title = "Click to collapse or expand this section";
      hd.onclick = () => {
        const shut = hd.classList.toggle("shut");
        let n = hd.nextElementSibling;
        while (n && n.tagName !== "H4" && !n.classList.contains("ai-meta")) {
          n.style.display = shut ? "none" : "";
          n = n.nextElementSibling;
        }
      };
    });
  }
  function followUps() {
    if (Array.isArray(CHAT.followUps) && CHAT.followUps.length) return CHAT.followUps.slice(0, 3);
    return ["Show this as a concise summary table", "What are the biggest changes or risks?", "Give me the top 3 takeaways"];
  }
  const setBig = () => { const b = pop.classList.contains("big"); $("aiBig").setAttribute("aria-pressed", b); $("aiBig").title = b ? "Smaller chat window" : "Bigger chat window"; };
  try { if (localStorage.getItem("aiBig") === "1") pop.classList.add("big"); } catch (e) {}
  setBig();
  $("aiBig").onclick = () => { pop.classList.toggle("big"); try { localStorage.setItem("aiBig", pop.classList.contains("big") ? "1" : "0"); } catch (e) {} setBig(); };
  const HINTS = CHAT.hints || [];
  let chat = [], busy = false, models = null;
  const PREF = ["qwen3-small", "gemma4-12b", "gpt-oss"];
  const NAMES = {"qwen3-small": "Qwen 3 (fastest, recommended)", "gemma4-12b": "Gemma 4 12B", "gpt-oss": "GPT-OSS"};
  function esc(t) { return String(t).replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c])); }
  function mdInline(s) {
    return s
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
      .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>");
  }
  function mdTable(lines) {
    const splitRow = l => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim());
    const isSep = l => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(l);
    const hasHdr = lines.length >= 2 && isSep(lines[1]);
    const rows = lines.filter((l, i) => !(hasHdr && i === 1) && !isSep(l)).map(splitRow);
    if (!rows.length) return "";
    const isNum = c => /^[+\-−$]?[\d,]+(?:\.\d+)?%?(?:\s*\/\s*[\d,]+)?$/.test(c.trim());
    const bodyRows = hasHdr ? rows.slice(1) : rows;
    const colCount = Math.max(...rows.map(r => r.length));
    const numCol = Array.from({length: colCount}, (_, ci) =>
      bodyRows.length > 0 && bodyRows.filter(r => r[ci] && isNum(r[ci])).length >= Math.ceil(bodyRows.length * 0.6)
    );
    let out = '<div class="ai-tbl-wrap"><table>';
    if (hasHdr) {
      out += "<thead><tr>" + rows[0].map((c, ci) => `<th${numCol[ci] ? ' class="n"' : ""}>${mdInline(c)}</th>`).join("") + "</tr></thead>";
    }
    out += "<tbody>" + bodyRows.map(r => "<tr>" + r.map((c, ci) => `<td${numCol[ci] ? ' class="n"' : ""}>${mdInline(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table></div>";
    return out;
  }
  function md(t) {
    const blocks = [];
    let raw = esc(t).replace(/\r\n/g, "\n");
    raw = raw.replace(/```[^\n]*\n?([\s\S]*?)(?:```|$)/g, (_, code) => {
      const idx = blocks.length;
      blocks.push(`<pre>${code.replace(/\n$/, "")}</pre>`);
      return `\n@@BLK${idx}@@\n`;
    });
    const lines = raw.split("\n");
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const trimmed = lines[i].trim();
      if (!trimmed) { i++; continue; }
      const bm = /^@@BLK(\d+)@@$/.exec(trimmed);
      if (bm) { out.push(blocks[+bm[1]]); i++; continue; }
      if (/^\|.+\|\s*$/.test(trimmed)) {
        const tl = [];
        while (i < lines.length && /^\|.+\|\s*$/.test(lines[i].trim())) { tl.push(lines[i]); i++; }
        out.push(mdTable(tl)); continue;
      }
      const hm = /^(#{1,4})\s+(.+)$/.exec(trimmed);
      if (hm) { out.push(`<h4>${mdInline(hm[2])}</h4>`); i++; continue; }
      if (/^[-*_]{3,}$/.test(trimmed)) { out.push("<hr>"); i++; continue; }
      if (/^&gt;\s?/.test(trimmed)) {
        const bq = [];
        while (i < lines.length && /^&gt;\s?/.test(lines[i].trim())) { bq.push(lines[i].trim().replace(/^&gt;\s?/, "")); i++; }
        out.push(`<blockquote>${mdInline(bq.join(" "))}</blockquote>`); continue;
      }
      if (/^[-*•]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
          items.push(`<li>${mdInline(lines[i].trim().replace(/^[-*•]\s+/, ""))}</li>`); i++;
        }
        out.push(`<ul>${items.join("")}</ul>`); continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(`<li>${mdInline(lines[i].trim().replace(/^\d+\.\s+/, ""))}</li>`); i++;
        }
        out.push(`<ol>${items.join("")}</ol>`); continue;
      }
      const para = [];
      while (i < lines.length) {
        const l = lines[i].trim();
        if (!l || /^@@BLK\d+@@$/.test(l) || /^\|.+\|\s*$/.test(l) || /^#{1,4}\s+/.test(l) ||
            /^[-*•]\s+/.test(l) || /^\d+\.\s+/.test(l) || /^&gt;\s?/.test(l) || /^[-*_]{3,}$/.test(l)) break;
        para.push(mdInline(l)); i++;
      }
      if (para.length) out.push(`<p>${para.join("<br>")}</p>`);
    }
    return out.join("");
  }
  function addActions(el, rawText, elapsedTxt, turnEl) {
    el.querySelector(".ai-meta")?.remove();
    el.querySelector(".ai-fu")?.remove();
    const bar = document.createElement("div"); bar.className = "ai-meta";
    const cp = document.createElement("button"); cp.type = "button"; cp.className = "ai-cp"; cp.textContent = "Copy";
    cp.onclick = () => {
      navigator.clipboard?.writeText(rawText).then(() => {
        cp.textContent = "✓ Copied"; setTimeout(() => { cp.textContent = "Copy"; }, 1600);
      }).catch(() => {});
    };
    const topBtn = document.createElement("button"); topBtn.type = "button"; topBtn.className = "ai-cp"; topBtn.textContent = "↑ Top";
    topBtn.title = "Scroll to the top of this answer";
    topBtn.onclick = () => { if (turnEl) log.scrollTo({top: Math.max(0, turnEl.offsetTop - 10), behavior: "smooth"}); };
    bar.append(cp, topBtn);
    if (elapsedTxt) { const sp = document.createElement("span"); sp.textContent = elapsedTxt; bar.appendChild(sp); }
    el.appendChild(bar);
    const fus = followUps();
    if (fus.length) {
      const fu = document.createElement("div"); fu.className = "ai-fu";
      fu.innerHTML = `<span class="ai-hl">Follow up</span>` + fus.map(t => `<button type="button">${esc(t)}</button>`).join("");
      fu.querySelectorAll("button").forEach(b => b.onclick = () => ask(b.textContent));
      el.appendChild(fu);
    }
  }
  function bubble(role, text) {
    const d = document.createElement("div");
    d.className = "ai-msg " + (role === "user" ? "me" : "bot");
    if (role === "user") d.textContent = text;
    else d.innerHTML = md(text);
    log.appendChild(d); log.scrollTop = log.scrollHeight; down.hidden = true; return d;
  }
  function hints() {
    log.querySelectorAll(".ai-hints").forEach(e => e.remove());
    if (chat.length || !HINTS.length) return;
    const box = document.createElement("div"); box.className = "ai-hints";
    box.innerHTML = '<div class="ai-hl">Try asking</div><div class="ai-chips">' + HINTS.map(h => `<button type="button">${esc(h)}</button>`).join("") + "</div>";
    box.querySelectorAll("button").forEach(b => b.onclick = () => ask(b.textContent));
    log.appendChild(box);
  }
  function reset() {
    chat = []; turnCount = 0; log.innerHTML = "";
    nav.innerHTML = ""; nav.hidden = true; down.hidden = true;
    bubble("bot", CHAT.greeting + "\n\nType a question in everyday words, or tap one below.");
    hints();
  }
  let modelsReady = null;
  function loadModels() {
    if (!modelsReady) modelsReady = (async () => {
      try {
        models = await (await fetch(CHAT.url + "/models")).json();
        const best = PREF.find(m => models.includes(m)) || models[0];
        $("aiModel").innerHTML = models.map(m => `<option value="${m}"${m === best ? " selected" : ""}>${NAMES[m] || m} · NRP</option>`).join("");
      } catch (e) { $("aiModel").innerHTML = "<option>chat unavailable</option>"; models = null; modelsReady = null; }
    })();
    return modelsReady;
  }
  let ctxText = null;
  async function ctx() {
    const note = typeof CHAT.ctx_note === "function" ? CHAT.ctx_note() : (CHAT.ctx_note || "");
    if (typeof CHAT.context === "function") {
      try { return note + await CHAT.context(); } catch (e) { return note; }
    }
    if (ctxText === null) ctxText = fetch((CHAT.prefix || "") + "ctx.txt?v=" + encodeURIComponent(CHAT.built || "")).then(r => r.ok ? r.text() : "").catch(() => "");
    return note + await ctxText;
  }
  async function ask(text) {
    text = (text || "").trim();
    if (!text || busy) return;
    busy = true; $("aiSend").disabled = true; q.value = ""; q.style.height = "";
    chat.push({ role: "user", content: text }); bubble("user", text); hints();
    const lastU = log.lastElementChild;
    const turn = document.createElement("div"); turn.className = "ai-turn";
    if (lastU && lastU.classList.contains("me")) turn.appendChild(lastU);
    const out = document.createElement("div"); out.className = "ai-msg bot";
    out.innerHTML = '<span class="ai-dots"><i></i><i></i><i></i></span>';
    turn.appendChild(out); log.appendChild(turn);
    addJumpChip(turn, text);
    requestAnimationFrame(() => { log.scrollTo({top: Math.max(0, turn.offsetTop - 10), behavior: "smooth"}); syncDown(); });
    let answer = "", t0 = performance.now(), tFirst = 0;
    try {
      await loadModels();
      if (!models || !models.includes($("aiModel").value)) throw new Error("the model list could not be loaded");
      const sys = CHAT.system + "\n\nDATA\n" + await ctx();
      const r = await fetch(CHAT.url + "/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: $("aiModel").value, src, messages: [{ role: "system", content: sys }, ...chat.slice(-8)] }) });
      if (!r.ok) throw new Error("the model service answered " + r.status);
      let rafId = 0;
      const paint = () => {
        rafId = 0;
        out.innerHTML = md(answer) + '<span class="ai-cur" aria-hidden="true"></span>';
        syncDown();
      };
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split("\n"); buf = lines.pop();
        for (const l of lines) {
          if (!l.startsWith("data:")) continue;
          const p = l.slice(5).trim(); if (p === "[DONE]") continue;
          try {
            const dl = JSON.parse(p).choices?.[0]?.delta?.content;
            if (dl) { if (!tFirst) tFirst = performance.now(); answer += dl; if (!rafId) rafId = requestAnimationFrame(paint); }
          } catch (e) {}
        }
      }
      if (rafId) cancelAnimationFrame(rafId);
      if (!answer) answer = "The model returned no answer. Try another model.";
    } catch (e) { answer = "Sorry, I couldn't reach the model (" + e.message + "). Try again or pick another model."; }
    out.innerHTML = md(answer);
    makeCollapsible(out);
    addActions(out, answer, tFirst ? `${((performance.now() - t0) / 1000).toFixed(1)}s · first word ${((tFirst - t0) / 1000).toFixed(1)}s` : "", turn);
    chat.push({ role: "assistant", content: answer });
    syncDown();
    busy = false; $("aiSend").disabled = false; q.focus();
  }
  let src = "tab";
  const hit = from => { src = from; fetch(CHAT.url + "/hit", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ev: "open", src: from }) }).catch(() => {}); };
  let warmed = "";
  async function warm() {
    try {
      await loadModels();
      const m = $("aiModel").value;
      if (!models || !models.includes(m) || busy) return;
      const sys = CHAT.system + "\n\nDATA\n" + await ctx();
      const key = m + "|" + sys.length;
      if (warmed === key) return;
      warmed = key;
      fetch(CHAT.url + "/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ warm: true, model: m, src, messages: [{ role: "system", content: sys }, { role: "user", content: "Hello" }] }) }).catch(() => {});
      setTimeout(() => { if (warmed === key) warmed = ""; }, 4 * 60 * 1000);
    } catch (e) {}
  }
  const prefetch = () => { loadModels(); ctx(); };
  (window.requestIdleCallback || (f => setTimeout(f, 1500)))(prefetch, {timeout: 4000});
  ["mouseenter", "focus", "touchstart"].forEach(ev => $("aiFab").addEventListener(ev, warm, {passive: true}));
  $("aiModel").addEventListener("change", warm);
  const open = v => { pop.hidden = !v; document.body.classList.toggle("ai-open", !!v); $("aiFab").setAttribute("aria-expanded", v ? "true" : "false");
    if (v) { $("aiNudge").hidden = true; loadModels(); warm(); if (!log.children.length) reset(); q.focus(); } };
  $("aiFab").onclick = e => { e.preventDefault(); if (pop.hidden) hit("tab"); open(pop.hidden); };
  try { if (!localStorage.getItem("aiNudged")) setTimeout(() => { if (pop.hidden) { $("aiNudge").hidden = false; localStorage.setItem("aiNudged", "1"); } }, 4000); } catch (e) {}
  $("aiNudge").onclick = e => { if (e.target.id !== "aiNudgeX") { hit("tab"); open(true); } };
  window.askAI = t => { if (pop.hidden) hit("ctx"); else src = "ctx"; open(true); ask(t); };
  document.addEventListener("click", e => { const b = e.target.closest(".ask-ctx"); if (b) { e.preventDefault(); window.askAI(b.dataset.q); } });
  $("aiNudgeX").onclick = e => { e.stopPropagation(); $("aiNudge").hidden = true; };
  $("aiX").onclick = () => open(false);
  $("aiNew").onclick = reset;
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !pop.hidden) open(false); });
  $("aiForm").onsubmit = e => { e.preventDefault(); ask(q.value); };
  q.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q.value); } });
  q.addEventListener("input", () => { q.style.height = ""; q.style.height = Math.min(Math.max(q.scrollHeight + 2, 40), 120) + "px";
    q.style.overflowY = q.scrollHeight > 120 ? "auto" : "hidden"; });
}
