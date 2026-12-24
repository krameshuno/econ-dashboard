function initChat() {
  const fab = CHAT.url ? "" : ` href="${CHAT.app}" target="_blank" rel="noopener"`;
  document.body.insertAdjacentHTML("beforeend", `<a class="ai-fab" id="aiFab"${fab}>💬 Ask AI</a>
<div class="ai-pop" id="aiPop" hidden>
  <div class="ai-head"><div><b>Ask about the economy data</b><div class="ai-sub">NRP open models · answers use this dashboard's data · Esc to close</div></div><button id="aiX" title="Close">✕</button></div>
  <div class="ai-tools"><select id="aiModel"><option>checking which models work…</option></select><button id="aiNew">✎ New chat</button></div>
  <div class="ai-log" id="aiLog"></div>
  <div class="ai-hints" id="aiHints"></div>
  <form class="ai-comp" id="aiForm"><textarea id="aiQ" rows="1" placeholder="Message"></textarea><button id="aiSend" title="Send">➤</button></form>
</div>`);
  if (!CHAT.url) return;
  const $ = id => document.getElementById(id), pop = $("aiPop"), log = $("aiLog"), q = $("aiQ");
  const HINTS = ["What did the latest jobs report show?", "What is inflation over the last 12 months?", "How fast did GDP grow last quarter?", "Is the yield curve inverted?"];
  let chat = [], busy = false, models = null;
  const PREF = ["gemma4-12b", "gemma4-small", "gemma-small", "gemma", "gpt-oss"];
  function esc(t) { return String(t).replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c])); }
  function md(t) {
    let h = esc(t);
    h = h.replace(/```([\s\S]*?)```/g, (m, c) => `<pre>${c}</pre>`);
    h = h.replace(/^\s*\|(.+)\|\s*$/gm, l => "<tr>" + l.trim().slice(1, -1).split("|").map(c => /^\s*:?-{2,}:?\s*$/.test(c) ? "" : `<td>${c.trim()}</td>`).join("") + "</tr>");
    h = h.replace(/(<tr>(?:<\/?td>|[^])*?<\/tr>\n?)+/g, m => `<table>${m.replace(/<tr><\/tr>\n?/g, "")}</table>`);
    h = h.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
    h = h.replace(/^#{1,4}\s*(.+)$/gm, "<b>$1</b>").replace(/^\s*[-*]\s+(.+)$/gm, "• $1");
    return h.replace(/\n/g, "<br>").replace(/<\/table><br>/g, "</table>");
  }
  function bubble(role, text) {
    const d = document.createElement("div");
    d.className = "ai-msg " + (role === "user" ? "me" : "bot");
    d.innerHTML = role === "user" ? esc(text) : md(text);
    log.appendChild(d); log.scrollTop = log.scrollHeight; return d;
  }
  function hints() {
    $("aiHints").innerHTML = chat.length ? "" : HINTS.map(h => `<button type="button">${h}</button>`).join("");
    $("aiHints").querySelectorAll("button").forEach(b => b.onclick = () => ask(b.textContent));
  }
  function reset() { chat = []; log.innerHTML = ""; bubble("bot", "Hi! Ask me about **jobs, inflation, GDP, interest rates or the national debt** in this dashboard."); hints(); }
  let modelsReady = null;   // one shared check, so a question asked early waits for it
  function loadModels() {
    if (!modelsReady) modelsReady = (async () => {
      try {
        models = await (await fetch(CHAT.url + "/models")).json();
        const best = PREF.find(m => models.includes(m)) || models[0];
        $("aiModel").innerHTML = models.map(m => `<option${m === best ? " selected" : ""}>${m}</option>`).join("");
      } catch (e) { $("aiModel").innerHTML = "<option>chat unavailable</option>"; models = null; modelsReady = null; }
    })();
    return modelsReady;
  }
  const ctxCache = {};
  let ctxText = null;
  async function ctx() {
    if (ctxText === null) ctxText = await fetch(CHAT.prefix + "ctx.txt?v=" + CHAT.built).then(r => r.text()).catch(() => "");
    return ctxText;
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
        body: JSON.stringify({ model: $("aiModel").value, messages: [{ role: "system", content: sys }, ...chat.slice(-8)] }) });
      if (!r.ok) throw new Error("the model service answered " + r.status);
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split("\n"); buf = lines.pop();
        for (const l of lines) {
          if (!l.startsWith("data:")) continue;
          const p = l.slice(5).trim(); if (p === "[DONE]") continue;
          try { const dl = JSON.parse(p).choices?.[0]?.delta?.content; if (dl) { answer += dl; out.innerHTML = md(answer); log.scrollTop = log.scrollHeight; } } catch (e) {}
        }
      }
      if (!answer) answer = "_The model returned no answer. Try another model._";
    } catch (e) { answer = "Sorry, I couldn't reach the model (" + e.message + "). Try again or pick another model."; }
    out.innerHTML = md(answer); chat.push({ role: "assistant", content: answer });
    busy = false; $("aiSend").disabled = false; log.scrollTop = log.scrollHeight; q.focus();
  }
  const open = v => { pop.hidden = !v; if (v) { loadModels(); if (!log.children.length) reset(); q.focus(); } };
  $("aiFab").onclick = e => { e.preventDefault(); open(pop.hidden); };
  $("aiX").onclick = () => open(false);
  $("aiNew").onclick = reset;
  document.addEventListener("keydown", e => { if (e.key === "Escape") open(false); });
  $("aiForm").onsubmit = e => { e.preventDefault(); ask(q.value); };
  q.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q.value); } });
  q.addEventListener("input", () => { q.style.height = ""; q.style.height = Math.min(q.scrollHeight, 120) + "px"; });
}
