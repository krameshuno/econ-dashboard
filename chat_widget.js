// Ask AI: the same chat as the AFISE enrollment dashboard. An Ask AI tab on the right edge (a round button on
// phones) and a question box under the page's status line both open it. Questions go to open models hosted
// by the National Research Platform (NRP) through a Cloudflare relay that holds the NRP token.
// CHAT (set by build_site.py): url, system, app, prefix, built, title, greeting, hints, box_hints,
// box_placeholder, box_after (CSS selector the question box goes after), and for this site its own extras.
function initChat() {
  const fab = CHAT.url ? "" : ` href="${CHAT.app}" target="_blank" rel="noopener"`;
  document.body.insertAdjacentHTML("beforeend", `<a class="ai-fab" id="aiFab" title="Ask a question about this dashboard"${fab}><span class="ai-fi">💬</span><span class="ai-ft">Ask AI</span></a>
<div class="ai-pop" id="aiPop" hidden>
  <div class="ai-head"><div><b>${CHAT.title}</b><div class="ai-sub">Answers come from this page's data · Esc to close</div></div><button id="aiX" title="Close">✕</button></div>
  <div class="ai-tools"><select id="aiModel"><option>checking which models work…</option></select><button id="aiNew">✎ New chat</button></div>
  <div class="ai-log" id="aiLog"></div>
  <form class="ai-comp" id="aiForm"><textarea id="aiQ" rows="1" placeholder="Type your question…"></textarea><button id="aiSend" title="Send">➤</button></form>
  <div class="ai-foot">AI models hosted free by the <a href="https://nationalresearchplatform.org/" target="_blank" rel="noopener">National Research Platform (NRP)</a>. ${CHAT.foot || "Answers can be wrong; check important numbers on the page."}</div>
</div>`);
  if (!CHAT.url) return;
  const $ = id => document.getElementById(id), pop = $("aiPop"), log = $("aiLog"), q = $("aiQ");

  // A question box right under the status line, where people already look; it opens the chat with their question
  const anchor = document.querySelector(CHAT.box_after || "h1");
  if (anchor) anchor.insertAdjacentHTML("afterend", `<form class="ask-box" id="askBox">
  <div class="ask-row"><span class="ask-ic">💬</span><input id="askIn" type="text" autocomplete="off" placeholder="${CHAT.box_placeholder}">
    <button type="submit">Ask AI</button></div>
  <div class="ask-chips"><span>Try:</span>${CHAT.box_hints.map(t => `<button type="button" class="ask-chip">${t}</button>`).join("")}</div></form>`);

  const HINTS = CHAT.hints;
  let chat = [], busy = false, models = null;
  const PREF = ["gemma4-12b", "qwen3-small", "gpt-oss"];
  const NAMES = {"gemma4-12b": "Gemma 4 12B (recommended)", "qwen3-small": "Qwen 3 (fastest)", "gpt-oss": "GPT-OSS"};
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
    // Suggestions sit in the conversation under the greeting and scroll with it, so the greeting is never squeezed
    log.querySelectorAll(".ai-hints").forEach(e => e.remove());
    if (chat.length) return;
    const box = document.createElement("div"); box.className = "ai-hints";
    box.innerHTML = '<div class="ai-hl">Try one:</div>' + HINTS.map(h => `<button type="button">${h}</button>`).join("");
    box.querySelectorAll("button").forEach(b => b.onclick = () => ask(b.textContent));
    log.appendChild(box);
  }
  function reset() { chat = []; log.innerHTML = ""; bubble("bot", CHAT.greeting + "\n\nJust type a question in everyday words, the way you would ask a colleague, or tap a suggestion below."); hints(); }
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
    if (ctxText === null) ctxText = await fetch(CHAT.prefix + "ctx.txt?v=" + CHAT.built).then(r => r.text()).catch(() => "");
    return (CHAT.ctx_note || "") + ctxText;
  }
  // Where a chat started (question box or the edge tab), counted by the relay with no personal data
  let src = "tab";
  const hit = from => { src = from; fetch(CHAT.url + "/hit", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ev: "open", src: from }) }).catch(() => {}); };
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
          try { const dl = JSON.parse(p).choices?.[0]?.delta?.content; if (dl) { answer += dl; out.innerHTML = md(answer); log.scrollTop = log.scrollHeight; } } catch (e) {}
        }
      }
      if (!answer) answer = "_The model returned no answer. Try another model._";
    } catch (e) { answer = "Sorry, I couldn't reach the model (" + e.message + "). Try again or pick another model."; }
    out.innerHTML = md(answer); chat.push({ role: "assistant", content: answer });
    busy = false; $("aiSend").disabled = false; log.scrollTop = log.scrollHeight; q.focus();
  }
  const open = v => { pop.hidden = !v; document.body.classList.toggle("ai-open", !!v); if (v) { loadModels(); if (!log.children.length) reset(); q.focus(); } };
  $("aiFab").onclick = e => { e.preventDefault(); if (pop.hidden) hit("tab"); open(pop.hidden); };
  const fromBox = t => { t = (t || "").trim(); if (pop.hidden) hit("box"); else src = "box";
    open(true); if (t) { ask(t); $("askIn").value = ""; } };
  if ($("askBox")) {
    if (matchMedia("(max-width:700px)").matches) $("askIn").placeholder = "Ask a question…";
    $("askBox").onsubmit = e => { e.preventDefault(); fromBox($("askIn").value); };
    document.querySelectorAll(".ask-chip").forEach(b => b.onclick = () => fromBox(b.textContent));
  }
  $("aiX").onclick = () => open(false);
  $("aiNew").onclick = reset;
  document.addEventListener("keydown", e => { if (e.key === "Escape") open(false); });
  $("aiForm").onsubmit = e => { e.preventDefault(); ask(q.value); };
  q.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q.value); } });
  q.addEventListener("input", () => { q.style.height = ""; q.style.height = Math.min(Math.max(q.scrollHeight + 2, 40), 120) + "px";
    q.style.overflowY = q.scrollHeight > 120 ? "auto" : "hidden"; });
}
