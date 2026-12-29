// Ask AI: the same chat as the AFISE enrollment dashboard. A round chat button in the bottom-right corner opens a
// chat window that answers questions about this dashboard's data only. Questions go to free models hosted by the
// National Research Platform (NRP) through a Cloudflare relay that holds the NRP token (afise-chat in
// krameshuno/bsu-enrollment-dashboard/chat_worker; it only accepts this dashboard's own web address).
// CHAT (set by the page): url, system, title, sub, greeting, hints, placeholder, nudge, foot, app, and either
// prefix + built (the page's ctx.txt is the data) or context (a function returning the data as text).
// Optional: ctx_note (text or function put before the data), label (the button's tooltip).
// To keep the first answer fast, the page fetches the model list and the data when it is idle, and the model reads
// the data (a "warm" request the relay does not count as a question) as soon as someone points at or opens the chat.
function initChat() {
  const fab = CHAT.url ? "" : ` href="${CHAT.app}" target="_blank" rel="noopener"`;
  const ICON_CHAT = '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path fill="currentColor" d="M12 3C6.5 3 2 6.8 2 11.5c0 2.4 1.2 4.6 3.1 6.1L4.3 21l3.9-1.9c1.2.4 2.5.6 3.8.6 5.5 0 10-3.8 10-8.5S17.5 3 12 3zm-4 9.7a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4zm4 0a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4zm4 0a1.2 1.2 0 110-2.4 1.2 1.2 0 010 2.4z"/></svg>';
  const ICON_X = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path fill="currentColor" d="M18.3 5.7L12 12l6.3 6.3-1.4 1.4L10.6 13.4 4.3 19.7 2.9 18.3 9.2 12 2.9 5.7l1.4-1.4 6.3 6.3 6.3-6.3z"/></svg>';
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
  <div class="ai-log" id="aiLog"></div>
  <button type="button" class="ai-down" id="aiDown" hidden>↓ Newest</button>
  <form class="ai-comp" id="aiForm"><textarea id="aiQ" rows="1" placeholder="${CHAT.placeholder || "Type your question…"}" aria-label="Your question"></textarea><button id="aiSend" title="Send" aria-label="Send">${ICON_SEND}</button></form>
  <div class="ai-foot"><label>Model <select id="aiModel"><option>checking which models work…</option></select></label><span class="ai-note">Gemma and GPT-OSS can take longer to answer, but they reason more carefully, which helps with comparisons and harder questions.</span><span>Free AI from the <a href="https://nationalresearchplatform.org/" target="_blank" rel="noopener">National Research Platform</a>. ${CHAT.foot || "Answers can be wrong; check key numbers on the page."}</span></div>
</div>`);
  if (!CHAT.url) return;
  const $ = id => document.getElementById(id), pop = $("aiPop"), log = $("aiLog"), q = $("aiQ");
  // Reading: a bigger window on request (remembered), and the log follows a new answer only while the reader is at the bottom
  const near = () => log.scrollHeight - log.scrollTop - log.clientHeight < 90, down = $("aiDown");
  const showDown = () => { down.style.bottom = (pop.clientHeight - log.offsetTop - log.clientHeight + 10) + "px"; down.hidden = false; };
  log.addEventListener("scroll", () => { if (near()) down.hidden = true; }, {passive: true});
  down.onclick = () => { log.scrollTo({top: log.scrollHeight, behavior: "smooth"}); down.hidden = true; };
  const setBig = () => { const b = pop.classList.contains("big"); $("aiBig").setAttribute("aria-pressed", b); $("aiBig").title = b ? "Smaller chat window" : "Bigger chat window"; };
  try { if (localStorage.getItem("aiBig") === "1") pop.classList.add("big"); } catch (e) {}
  setBig();
  $("aiBig").onclick = () => { pop.classList.toggle("big"); try { localStorage.setItem("aiBig", pop.classList.contains("big") ? "1" : "0"); } catch (e) {} setBig(); };
  const HINTS = CHAT.hints || [];
  let chat = [], busy = false, models = null;
  const PREF = ["qwen3-small", "gemma4-12b", "gpt-oss"];
  const NAMES = {"qwen3-small": "Qwen 3 (fastest, recommended)", "gemma4-12b": "Gemma 4 12B", "gpt-oss": "GPT-OSS"};
  function esc(t) { return String(t).replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c])); }
  function md(t) {
    let h = esc(t);
    h = h.replace(/```([\s\S]*?)```/g, (m, c) => `<pre>${c}</pre>`);
    h = h.replace(/^\s*\|(.+)\|\s*$/gm, l => "<tr>" + l.trim().slice(1, -1).split("|").map(c => /^\s*:?-{2,}:?\s*$/.test(c) ? "" : `<td>${c.trim()}</td>`).join("") + "</tr>");
    h = h.replace(/(<tr>(?:<\/?td>|[^])*?<\/tr>\n?)+/g, m => `<table>${m.replace(/<tr><\/tr>\n?/g, "").replace(/\n/g, "")}</table>`);
    h = h.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
    h = h.replace(/^#{1,4}\s*(.+)$/gm, "<b>$1</b>").replace(/^\s*[-*]\s+(.+)$/gm, "• $1");
    return h.replace(/\n/g, "<br>").replace(/<\/table><br>/g, "</table>");
  }
  function bubble(role, text) {
    const d = document.createElement("div");
    d.className = "ai-msg " + (role === "user" ? "me" : "bot");
    d.innerHTML = role === "user" ? esc(text) : md(text);
    log.appendChild(d); log.scrollTop = log.scrollHeight; down.hidden = true; return d;
  }
  function hints() {
    // Suggestions sit in the conversation under the greeting and scroll with it, so the greeting is never squeezed
    log.querySelectorAll(".ai-hints").forEach(e => e.remove());
    if (chat.length || !HINTS.length) return;
    const box = document.createElement("div"); box.className = "ai-hints";
    box.innerHTML = '<div class="ai-hl">Try asking</div><div class="ai-chips">' + HINTS.map(h => `<button type="button">${esc(h)}</button>`).join("") + "</div>";
    box.querySelectorAll("button").forEach(b => b.onclick = () => ask(b.textContent));
    log.appendChild(box);
  }
  function reset() { chat = []; log.innerHTML = ""; bubble("bot", CHAT.greeting + "\n\nType a question in everyday words, or tap one below."); hints(); }
  let modelsReady = null;   // one shared check, so a question asked early waits for it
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
    const out = bubble("bot", ""); out.innerHTML = '<span class="ai-dots"><i></i><i></i><i></i></span>';
    let answer = "";
    try {
      await loadModels();
      if (!models || !models.includes($("aiModel").value)) throw new Error("the model list could not be loaded");
      const sys = CHAT.system + "\n\nDATA\n" + await ctx();
      const r = await fetch(CHAT.url + "/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: $("aiModel").value, src, messages: [{ role: "system", content: sys }, ...chat.slice(-8)] }) });
      if (!r.ok) throw new Error("the model service answered " + r.status);
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split("\n"); buf = lines.pop();
        for (const l of lines) {
          if (!l.startsWith("data:")) continue;
          const p = l.slice(5).trim(); if (p === "[DONE]") continue;
          try { const dl = JSON.parse(p).choices?.[0]?.delta?.content; if (dl) { answer += dl; const s = near(); out.innerHTML = md(answer); if (s) log.scrollTop = log.scrollHeight; else showDown(); } } catch (e) {}
        }
      }
      if (!answer) answer = "_The model returned no answer. Try another model._";
    } catch (e) { answer = "Sorry, I couldn't reach the model (" + e.message + "). Try again or pick another model."; }
    const stick = near(); out.innerHTML = md(answer); chat.push({ role: "assistant", content: answer });
    busy = false; $("aiSend").disabled = false; if (stick) log.scrollTop = log.scrollHeight; else showDown(); q.focus();
  }
  // Where a chat started (the corner button, or an "Ask AI about this" button), counted by the relay with no personal data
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
      setTimeout(() => { if (warmed === key) warmed = ""; }, 4 * 60 * 1000);   // warm again after a few quiet minutes
    } catch (e) {}
  }
  const prefetch = () => { loadModels(); ctx(); };
  (window.requestIdleCallback || (f => setTimeout(f, 1500)))(prefetch, {timeout: 4000});
  ["mouseenter", "focus", "touchstart"].forEach(ev => $("aiFab").addEventListener(ev, warm, {passive: true}));
  $("aiModel").addEventListener("change", warm);
  const open = v => { pop.hidden = !v; document.body.classList.toggle("ai-open", !!v); $("aiFab").setAttribute("aria-expanded", v ? "true" : "false");
    if (v) { $("aiNudge").hidden = true; loadModels(); warm(); if (!log.children.length) reset(); q.focus(); } };
  $("aiFab").onclick = e => { e.preventDefault(); if (pop.hidden) hit("tab"); open(pop.hidden); };
  // A small greeting above the button, once per visitor of this site, a few seconds after the page opens
  try { if (!localStorage.getItem("aiNudged")) setTimeout(() => { if (pop.hidden) { $("aiNudge").hidden = false; localStorage.setItem("aiNudged", "1"); } }, 4000); } catch (e) {}
  $("aiNudge").onclick = e => { if (e.target.id !== "aiNudgeX") { hit("tab"); open(true); } };
  // Other parts of the page can open the chat with a ready question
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
