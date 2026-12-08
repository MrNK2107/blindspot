"use strict";
(() => {
const $ = id => document.getElementById(id);
const P = BS.PROVIDERS;
const SIZES = [{id:"quick",name:"Quick",n:10,note:"Smoke test"},{id:"standard",name:"Standard",n:40,note:"Solid signal"},
  {id:"deep",name:"Deep",n:120,note:"Tight interval"},{id:"full",name:"Full",n:240,note:"Whole release set",tag:"comparable"}];
const FAMS = [["flowchart","Flowcharts"],["routemap","Metro maps"],["floorplan","Floor plans"]];
const st = {prov:"gemini", model:"", base:"", connected:false, latency:4, size:"standard", fams:new Set(FAMS.map(f=>f[0])),
  pairs:null, ref:null, chosen:[], res:new Map(), abort:null, running:false, cfg:null, filter:"all", imgs:new Map()};

const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pct = (v, d=1) => v==null ? "-" : (100*v).toFixed(d).replace(/\.0$/,"") + "%";
const cleanQ = q => String(q).replace(/\s*End your reply with a line of the form[^.]*\.?/i, "").trim();
const save = () => { try { localStorage.setItem("bs.play", JSON.stringify({prov:st.prov, model:st.model, base:st.base, size:st.size, fams:[...st.fams]})); } catch {} };
const load = () => { try { return JSON.parse(localStorage.getItem("bs.play")||"{}"); } catch { return {}; } };

function setStep(n) {
  document.querySelectorAll(".steps li").forEach(li => { const k=+li.dataset.step; li.classList.toggle("on", k===n); li.classList.toggle("done", k<n); });
}

// ---------- 1. connect ----------
function renderProviders() {
  $("provs").innerHTML = Object.entries(P).map(([id,p]) =>
    `<button type="button" class="prov" role="radio" aria-checked="${id===st.prov}" data-p="${id}"><b>${p.label}</b><span>${
      {gemini:"Google AI Studio key",openai:"OpenAI, OpenRouter, Groq, Together...",anthropic:"Claude vision models",ollama:"Runs on your machine, no key"}[id]}</span></button>`).join("");
  $("provs").querySelectorAll(".prov").forEach(b => b.onclick = () => { st.prov = b.dataset.p; st.model = ""; st.base = ""; applyProvider(); });
}
function applyProvider() {
  const p = P[st.prov];
  renderProviders();
  $("model").value = st.model || p.model;
  $("models").innerHTML = p.models.map(m => `<option value="${m}">`).join("");
  $("keyWrap").hidden = !p.needsKey;
  const showBase = st.prov === "openai" || st.prov === "ollama";
  $("baseWrap").hidden = !showBase;
  $("base").value = st.base || p.base;
  const presets = st.prov === "openai" ? BS.OPENAI_BASES : [["Local Ollama", p.base]];
  $("basePreset").innerHTML = presets.map(([n,u]) => `<option value="${u}">${n}</option>`).join("");
  $("basePreset").value = presets.some(x => x[1] === $("base").value) ? $("base").value : (presets.find(x=>x[0]==="Custom")||presets[0])[1];
  invalidate();
}
function invalidate() {
  st.connected = false; $("s2").classList.add("locked"); $("run").disabled = true; $("testMsg").textContent = ""; $("testMsg").className = "msg";
  setStep(1);
}
function readCfg() {
  const p = P[st.prov];
  return {prov:st.prov, model:$("model").value.trim() || p.model, key:$("key").value.trim(), base:($("base").value||"").trim() || p.base};
}
async function b64(url) {
  if (st.imgs.has(url)) return st.imgs.get(url);
  const r = await fetch(url); if (!r.ok) throw Object.assign(new Error("image load failed"), {status:-1});
  const blob = await r.blob();
  const v = await new Promise(res => { const fr = new FileReader(); fr.onload = () => res(fr.result.split(",")[1]); fr.readAsDataURL(blob); });
  st.imgs.set(url, v); return v;
}
async function callModel(cfg, task, signal) {
  const req = BS.buildRequest(cfg, BS.buildPrompt(task), await b64(task.image));
  let last;
  for (let a = 0; a < 3; a++) {
    let r;
    try { r = await fetch(req.url, {method:"POST", headers:req.headers, body:JSON.stringify(req.body), signal}); }
    catch (e) { if (signal && signal.aborted) throw e; throw Object.assign(new Error(BS.explainError(cfg.prov, 0)), {status:0}); }
    if (r.status === 429 || r.status >= 500) {
      last = r.status; await new Promise(s => setTimeout(s, 1200 * 2 ** a)); continue; }
    const txt = await r.text(); let j = null; try { j = JSON.parse(txt); } catch {}
    if (!r.ok) { const d = (j && j.error && (j.error.message || j.error)) || txt; throw Object.assign(new Error(BS.explainError(cfg.prov, r.status, typeof d==="string"?d:JSON.stringify(d))), {status:r.status}); }
    if (!j) throw Object.assign(new Error("The provider returned something that is not JSON. Check the endpoint URL."), {status:r.status});
    return BS.extractText(cfg.prov, j);
  }
  throw Object.assign(new Error(BS.explainError(cfg.prov, last)), {status:last});
}
async function testConnection() {
  const cfg = readCfg(); const msg = $("testMsg");
  if (P[cfg.prov].needsKey && !cfg.key) { msg.className = "msg bad"; msg.textContent = "Paste your API key first."; $("key").focus(); return; }
  msg.className = "msg wait"; msg.textContent = "Sending one test diagram..."; $("test").disabled = true;
  const t = st.pairs.find(p => p.tasks[0].family === "flowchart" && p.tasks[0].qtype === "next_step").tasks[0];
  const t0 = performance.now();
  try {
    const reply = await callModel(cfg, t);
    const sec = (performance.now() - t0) / 1000; st.latency = Math.max(0.5, sec);
    const parsed = BS.parseReply(reply, t);
    st.connected = true; st.cfg = cfg; st.model = cfg.model; st.base = cfg.base; save();
    msg.className = "msg ok";
    msg.textContent = `Connected. ${cfg.model} answered in ${sec.toFixed(1)}s` + (parsed === null ? " (the reply had no ANSWER: line; unparseable replies count as wrong)." : ".");
    $("s2").classList.remove("locked"); setStep(2); updateEstimate(); $("s2").scrollIntoView({block:"start"});
  } catch (e) { msg.className = "msg bad"; msg.textContent = e.message; }
  $("test").disabled = false;
}

// ---------- 2. size ----------
function poolSize() { return st.pairs.filter(p => st.fams.has(p.tasks[0].family)).length; }
function nPairs() { const s = SIZES.find(x => x.id === st.size); return Math.min(s.n, poolSize()); }
function renderSizes() {
  $("sizes").innerHTML = SIZES.map(s => `<button type="button" class="size" role="radio" aria-checked="${s.id===st.size}" data-s="${s.id}">
    <b>${s.name}${s.tag?`<em>${s.tag}</em>`:""}</b><span class="n">${s.n}</span><span>pairs · ${2*s.n} calls<br>${s.note}</span></button>`).join("");
  $("sizes").querySelectorAll(".size").forEach(b => b.onclick = () => { st.size = b.dataset.s; save(); renderSizes(); updateEstimate(); });
  $("fams").innerHTML = FAMS.map(([id,l]) => `<button type="button" class="chip" aria-pressed="${st.fams.has(id)}" data-f="${id}">${l}</button>`).join("");
  $("fams").querySelectorAll(".chip").forEach(b => b.onclick = () => {
    const f = b.dataset.f; if (st.fams.has(f)) { if (st.fams.size > 1) st.fams.delete(f); } else st.fams.add(f);
    save(); renderSizes(); updateEstimate(); });
}
function updateEstimate() {
  const n = nPairs(), calls = 2 * n, par = +$("par").value;
  const sec = Math.ceil(calls * st.latency / par), t = sec >= 90 ? `about ${Math.round(sec/60)} min` : `about ${sec}s`;
  $("estimate").textContent = `${n} pairs from ${poolSize()} available = ${calls} calls to ${P[st.prov].label}, ${t} at ${par} in parallel. `
    + (st.prov === "ollama" ? "Runs locally, no cost." : "Billed to your own account by your provider.")
    + (n < 30 ? " Tip: under 30 pairs the result is a rough signal only." : "");
  $("run").disabled = !st.connected;
}

// ---------- 3. run ----------
async function run(onlyFailed) {
  if (st.running) return;
  const cfg = st.cfg; st.running = true; st.abort = new AbortController();
  if (!onlyFailed) {
    st.chosen = BS.samplePairs(st.pairs, nPairs(), [...st.fams], (Date.now() ^ 0x9e3779b9) | 0); st.res = new Map();
  }
  const jobs = st.chosen.flatMap(p => p.tasks.map(t => ({t}))).filter(j => !st.res.has(j.t.id) || st.res.get(j.t.id).err);
  $("s3").hidden = false; $("s4").hidden = true; $("live").innerHTML = ""; setStep(3);
  $("s3").scrollIntoView({block:"start"});
  let done = 0, errs = 0, firstErr = "", idx = 0, stopped = ""; const total = jobs.length;
  const upd = () => {
    const ok = [...st.res.values()].filter(r => !r.err && r.correct).length, answered = [...st.res.values()].filter(r => !r.err).length;
    $("prog").style.width = (100 * done / total) + "%"; $("prog").parentElement.setAttribute("aria-valuenow", Math.round(100*done/total));
    if (stopped) { $("runStatus").innerHTML = stopped; return; }
    $("runStatus").innerHTML = `${done} of ${total} calls · ${answered ? ok + " of " + answered + " answered correctly so far" : "waiting for first answers"}`
      + (errs ? ` · <span class="bad">${errs} failed</span>` : "");
  };
  upd();
  async function worker() {
    while (idx < jobs.length && !st.abort.signal.aborted) {
      const {t} = jobs[idx++];
      try {
        const reply = await callModel(cfg, t, st.abort.signal);
        const parsed = BS.parseReply(reply, t); st.res.set(t.id, {reply, parsed, correct:BS.isCorrect(parsed, t)});
      } catch (e) {
        if (st.abort.signal.aborted) return;
        errs++; firstErr = firstErr || e.message; st.res.set(t.id, {reply:"[error] " + e.message, parsed:null, correct:false, err:true});
      }
      done++;
      if (errs >= 3 && errs === done && done <= 3 && !stopped) { stopped = `<span class="bad">Stopped: the first ${done} calls all failed.</span> ${esc(firstErr)}`; st.abort.abort(); }
      upd();
      const r = st.res.get(t.id); const el = document.createElement("div");
      el.className = "lv " + (r.err ? "bad" : r.correct ? "ok" : "bad"); el.title = `${t.id}: ${r.err ? "error" : r.correct ? "correct" : "wrong"}`; $("live").append(el);
    }
  }
  const par = Math.max(1, +$("par").value);
  await Promise.all(Array.from({length:par}, worker));
  st.running = false;
  const m = BS.computeMetrics(st.chosen, st.res);
  if (m.pairs === 0) { $("runStatus").innerHTML += ` <button class="ghost" id="back">Back to settings</button>`; $("back").onclick = () => { setStep(2); $("s2").scrollIntoView(); }; return; }
  renderResults(m);
}

// ---------- 4. results ----------
function verdictText(m) {
  const lo = m.ci[0], hi = m.ci[1], t = m.twin;
  const below = st.ref.filter(r => r.name !== "oracle" && r.twin < t).length, tot = st.ref.filter(r => r.name !== "oracle").length;
  let s = `Out of ${m.pairs} twin pairs, your model got both twins right in ${m.both}. `;
  s += `That beats ${below} of ${tot} reference models on the release set. `;
  if (m.accuracy != null && m.twin != null && m.accuracy - m.twin > 0.2) s += `Plain accuracy (${pct(m.accuracy)}) flatters it: ${pct(m.accuracy - m.twin)} of that comes from getting one twin right but not the other. `;
  if (m.flipRate != null && m.flipRate > 0.3) s += `In ${pct(m.flipRate,0)} of pairs it gave the same answer to both twins even though the truth differs: it is not reading what changed. `;
  if (m.pairs < 30) s += `Small sample (95% interval ${pct(lo,0)} to ${pct(hi,0)}): run Standard or bigger for a firmer number.`;
  return s;
}
function renderResults(m) {
  setStep(4);
  $("verdict").innerHTML = `<div class="big">${pct(m.twin)}<span class="ci">twin accuracy · 95% CI ${pct(m.ci[0],0)} to ${pct(m.ci[1],0)}</span></div><p>${esc(verdictText(m))}</p>`;
  $("tiles").innerHTML = [[pct(m.accuracy),"plain accuracy (per task)"],[pct(m.flipRate,0),"flip-blind pairs: same answer to both twins"],
    [pct(m.missedRate,0),"of wrong answers were the other twin's answer"],[pct(m.unparsedRate,0),"unparseable replies"]]
    .map(([v,l]) => `<div class="tile"><b>${v}</b><span>${l}</span></div>`).join("");
  const rows = st.ref.map(r => ({name:r.name, v:r.twin, you:false})).concat([{name:"Your model (" + st.cfg.model + ")", v:m.twin, you:true}]).sort((a,b) => a.v - b.v);
  $("chart").innerHTML = rows.map(r => `<div class="cr ${r.you?"you":""}"><span>${esc(r.name)}</span><span class="bar"><i style="width:${Math.max(1,100*r.v)}%"></i></span><span class="v">${pct(r.v)}</span></div>`).join("");
  const bk = (obj, title) => `<div class="tw"><table><tr><th>${title}</th><th>Pairs</th><th>Twin accuracy</th><th>Plain accuracy</th></tr>` + Object.entries(obj).sort().map(([k,o]) =>
    `<tr><td>${esc(k)}</td><td class="num">${o.pairs}</td><td class="num"><span class="mini"><i style="width:${100*o.both/o.pairs}%"></i></span>${pct(o.both/o.pairs)}</td><td class="num">${pct(o.correct/o.tasks)}</td></tr>`).join("") + "</table></div>";
  $("breakdown").innerHTML = bk(m.byFamily, "Diagram type") + "<div style='height:14px'></div>" + bk(m.byQtype, "Question type");
  renderFilter(m);
  $("retry").hidden = !m.errored; $("retry").textContent = `Retry ${m.errored ? [...st.res.values()].filter(r=>r.err).length : 0} failed calls`;
  $("s4").hidden = false; $("s4").scrollIntoView({block:"start"});
}
function pairStatus(p) {
  const [a,b] = p.tasks, ra = st.res.get(a.id), rb = st.res.get(b.id);
  if (!ra || !rb || ra.err || rb.err) return "error";
  if (ra.correct && rb.correct) return "ok";
  if (!BS.same(a.answer, b.answer, a) && ra.parsed !== null && rb.parsed !== null && BS.same(ra.parsed, rb.parsed, a)) return "flip";
  return "miss";
}
function renderFilter(m) {
  const f = st.filter, lim = st.limit || 10, list = st.chosen.filter(p => p.tasks.every(t => st.res.has(t.id))).map(p => ({p, s:pairStatus(p)}));
  const cnt = k => k === "all" ? list.length : list.filter(x => x.s === k).length;
  const tabs = [["all","All"],["ok","Both correct"],["miss","Missed"],["flip","Flip-blind"],["error","Errored"]].filter(([k]) => k==="all" || cnt(k));
  $("filter").innerHTML = tabs.map(([k,l]) => `<button role="tab" aria-selected="${k===f}" data-k="${k}">${l} (${cnt(k)})</button>`).join("");
  $("filter").querySelectorAll("button").forEach(b => b.onclick = () => { st.filter = b.dataset.k; st.limit = 10; renderFilter(m); });
  const tag = {ok:["ok","both correct"],miss:["bad","missed"],flip:["warn","flip-blind"],error:["bad","error"]};
  const shown = list.filter(x => f === "all" || x.s === f);
  $("pairs").innerHTML = shown.slice(0, lim).map(({p,s}) => `<details class="pr"><summary><span class="tag ${tag[s][0]}">${tag[s][1]}</span>
    <b>${p.pair}</b> ${p.tasks[0].family} / ${p.tasks[0].qtype}</summary><div class="pbody"><p class="q">${esc(cleanQ(p.tasks[0].question))}</p><div class="pair">${
    p.tasks.map((t,i) => { const r = st.res.get(t.id) || {};
      return `<div><img loading="lazy" src="${t.image}" alt="${i?"Twin":"Original"} diagram"><p><b>${i?"Twin":"Original"}</b> · truth <b>${esc(t.answer)}</b> · model <b class="${r.correct?"ok":"bad"}">${esc(r.parsed ?? "(none)")}</b></p><pre>${esc(r.reply || "")}</pre></div>`; }).join("")}</div></div></details>`).join("") + (shown.length > lim ? `<button class="ghost" id="more">Show ${Math.min(10, shown.length - lim)} more (${shown.length - lim} left)</button>` : "");
  const more = $("more"); if (more) more.onclick = () => { st.limit = lim + 10; renderFilter(m); };
}
function exportData() {
  const m = BS.computeMetrics(st.chosen, st.res);
  return {tool:"blindspot-playground", date:new Date().toISOString(), provider:st.cfg.prov, model:st.cfg.model, promptVersion:"v1",
    metrics:{pairs:m.pairs, twinAccuracy:m.twin, ci95:m.ci, accuracy:m.accuracy, flipBlindRate:m.flipRate, unparseableRate:m.unparsedRate, errored:m.errored},
    tasks:st.chosen.flatMap(p => p.tasks.map(t => { const r = st.res.get(t.id) || {}; return {pair:p.pair, id:t.id, family:t.family, qtype:t.qtype, truth:t.answer, parsed:r.parsed, correct:!!r.correct, error:!!r.err, reply:r.reply}; }))};
}
function download(name, text, type) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], {type})); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
const csvCell = v => `"${String(v ?? "").replace(/"/g, '""')}"`;

// ---------- demo ----------
function renderDemo() {
  const cand = st.pairs.filter(x => x.tasks[0].family === "flowchart" && x.tasks[0].qtype === "next_step");
  const rich = cand.filter(x => x.dials && x.dials.decisions >= 2).sort((a, b) => a.dials.nodes - b.dials.nodes);
  const p = rich[0] || cand[0] || st.pairs[0];
  const [a,b] = p.tasks;
  $("demo").innerHTML = `<div class="q"><b>Question (same for both):</b> ${esc(cleanQ(a.question))}</div>` + [a,b].map((t,i) =>
    `<figure><img src="${t.image}" alt="${i?"Twin":"Original"} flowchart"><figcaption><b>${i?"Twin":"Original"}</b> · correct answer: <b>${esc(t.answer)}</b></figcaption></figure>`).join("");
}

// ---------- wire up ----------
async function init() {
  const s = load(); if (s.prov && P[s.prov]) st.prov = s.prov; st.model = s.model || ""; st.base = s.base || "";
  if (SIZES.some(x => x.id === s.size)) st.size = s.size; if (Array.isArray(s.fams) && s.fams.length) st.fams = new Set(s.fams);
  try {
    [st.pairs, st.ref] = await Promise.all([fetch("pairs.json").then(r => r.json()), fetch("ref.json").then(r => r.json())]);
  } catch { $("testMsg").className = "msg bad"; $("testMsg").textContent = "Could not load the task set. Reload the page."; return; }
  renderDemo(); applyProvider(); renderSizes(); updateEstimate();
  $("basePreset").onchange = () => { if ($("basePreset").value) $("base").value = $("basePreset").value; invalidate(); };
  ["model","key","base"].forEach(id => $(id).addEventListener("input", invalidate));
  $("showKey").onclick = () => { const k = $("key"), show = k.type === "password"; k.type = show ? "text" : "password"; $("showKey").textContent = show ? "Hide" : "Show"; $("showKey").setAttribute("aria-pressed", show); };
  $("test").onclick = testConnection;
  $("key").addEventListener("keydown", e => { if (e.key === "Enter") testConnection(); });
  $("par").onchange = updateEstimate;
  $("run").onclick = () => run(false);
  $("stop").onclick = () => st.abort && st.abort.abort();
  $("again").onclick = () => { $("s3").hidden = true; $("s4").hidden = true; setStep(2); $("s2").scrollIntoView({block:"start"}); };
  $("retry").onclick = () => run(true);
  $("dlJson").onclick = () => download("blindspot-results.json", JSON.stringify(exportData(), null, 2), "application/json");
  $("dlCsv").onclick = () => { const d = exportData(); download("blindspot-results.csv",
    ["pair,id,family,qtype,truth,parsed,correct,error"].concat(d.tasks.map(r => [r.pair,r.id,r.family,r.qtype,r.truth,r.parsed,r.correct,r.error].map(csvCell).join(","))).join("\n"), "text/csv"); };
  $("copy").onclick = async () => { const m = BS.computeMetrics(st.chosen, st.res);
    const t = `Blindspot: ${st.cfg.model} scored ${pct(m.twin)} twin accuracy (${m.both}/${m.pairs} pairs, 95% CI ${pct(m.ci[0],0)} to ${pct(m.ci[1],0)}), plain accuracy ${pct(m.accuracy)}, flip-blind ${pct(m.flipRate,0)}. https://mrnk2107.github.io/blindspot/play/`;
    try { await navigator.clipboard.writeText(t); $("copy").textContent = "Copied"; } catch { $("copy").textContent = "Copy failed"; } setTimeout(() => $("copy").textContent = "Copy summary", 1800); };
  window.__bs = st;
}
init();
})();
