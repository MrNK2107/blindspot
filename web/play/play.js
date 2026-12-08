"use strict";
// Port of blindspot/eval/parser.py + prompt.py (prompt template v1) + twin metrics.
const $ = id => document.getElementById(id);
const STRIP = " \t\"'`*_[](){}<>.!?:;";
const NUMW = {zero:0,none:0,one:1,two:2,three:3,four:4,five:5,six:6,seven:7,eight:8,nine:9,ten:10,eleven:11,twelve:12,thirteen:13,fourteen:14,fifteen:15,sixteen:16,seventeen:17,eighteen:18,nineteen:19,twenty:20};
const YES = new Set(["yes","y","true","yeah","yep","correct"]), NO = new Set(["no","n","false","nope","incorrect"]);
const HINTS = {int:"a single integer, written with digits", yesno:"yes or no", label:"the exact label text as written in the image", set:"the exact label texts, separated by ' | '"};

function stripChars(s){let a=0,b=s.length;while(a<b&&STRIP.includes(s[a]))a++;while(b>a&&STRIP.includes(s[b-1]))b--;return s.slice(a,b);}
function normLabel(s){
  s=String(s).normalize("NFKC").replace(/[‘’]/g,"'").replace(/[“”]/g,'"').replace(/[–—]/g,"-");
  s=s.replace(/\s+/g," ").trim(); s=stripChars(s).trim(); return s.toLowerCase();
}
function extractAnswer(reply){
  if(!reply) return null; let last=null;
  for(const line of String(reply).split(/\r?\n/)){
    const re=/\banswer\b\s*[*_`]*\s*[:：]/gi; let m, end=-1;
    while((m=re.exec(line))!==null) end=m.index+m[0].length;
    if(end<0) continue;
    const v=line.slice(end).trim().replace(/^[*_`]+|[*_`]+$/g,"").trim();
    if(v) last=v;
  }
  return last;
}
function parseInt_(raw){
  const v=stripChars(raw.trim()).trim();
  if(/^\+?\d+$/.test(v)) return String(parseInt(v,10));
  const nums=v.match(/(?<![\d.])-?\d+(?:\.\d+)?(?![\d.])/g)||[];
  const words=(v.toLowerCase().match(/[a-z]+/g)||[]).filter(w=>w in NUMW&&w!=="none");
  if(nums.length===1&&!words.length){const n=nums[0];
    if(n.includes(".")){const f=parseFloat(n);return Number.isInteger(f)?String(f):null;}
    return n.startsWith("-")?null:String(parseInt(n,10));}
  if(!nums.length&&words.length===1) return String(NUMW[words[0]]);
  if(!nums.length&&v.toLowerCase()==="none") return "0";
  return null;
}
function matchChoice(value,choices){
  if(choices){for(const c of choices) if(normLabel(c)===value) return c;
    const bare=value.replace(/\s+(?:line|lines|station)$/,"");
    if(bare!==value){const hits=choices.filter(c=>normLabel(c)===bare); if(hits.length===1) return hits[0];}}
  return value;
}
function parseYesNo(raw){
  const v=normLabel(raw); if(!v) return null;
  if(/^(no idea|not sure|no answer|no (?:image|information|diagram)|not enough|cannot (?:tell|determine|see)|can't (?:tell|determine|see)|unknown)/.test(v)) return null;
  const first=v.split(/[\s,.;:!-]+/)[0];
  if(YES.has(first)) return "yes"; if(NO.has(first)) return "no"; return null;
}
function splitSet(raw,choices){
  const known=new Set((choices||[]).map(normLabel)); const out=[];
  for(const piece of raw.split(/\s*[|,;]\s*/)){
    const n=normLabel(piece); if(!n) continue;
    if(known.has(n)){out.push(n);continue;}
    for(const x of piece.split(/\s+(?:and|&)\s+|^and\s+/i)) out.push(normLabel(x));
  }
  return out.filter(Boolean);
}
function setAnswer(vals){return [...new Set(vals.map(v=>v.trim()))].sort((a,b)=>a.toLowerCase()<b.toLowerCase()?-1:1).join("|");}
function parseSet(raw,task){
  const parts=splitSet(raw,task.choices); if(!parts.length) return null;
  if(parts.length===1&&["none","nothing","empty"].includes(parts[0])) return "";
  return setAnswer(parts.map(p=>matchChoice(p,task.choices)));
}
function parseReply(reply,task){
  const raw=extractAnswer(reply); if(raw===null) return null;
  const t=task.answer_type;
  if(t==="int") return parseInt_(raw);
  if(t==="yesno") return parseYesNo(raw);
  if(t==="set") return parseSet(raw,task);
  const v=normLabel(raw); return v?matchChoice(v,task.choices):null;
}
function canon(value,task){
  if(value===null||value===undefined) return null;
  const t=task.answer_type;
  if(t==="int"){const n=parseInt(String(value).trim(),10);return Number.isNaN(n)?null:"i"+n;}
  if(t==="yesno") return parseYesNo(String(value));
  if(t==="set") return "s"+String(value).split("|").map(normLabel).filter(Boolean).sort().join("|");
  return normLabel(value);
}
const same=(a,b,task)=>{const x=canon(a,task),y=canon(b,task);return x!==null&&x===y;};
const isCorrect=(parsed,task)=>parsed!==null&&same(parsed,task.answer,task);
const buildPrompt=t=>`You are shown an image of a diagram. Answer the question about it using only what is drawn.\n\nQuestion: ${String(t.question).trim()}\n\nAnswer format: ${HINTS[t.answer_type]||HINTS.label}.\nYou may reason briefly first. The last line of your reply must be exactly: ANSWER: <answer>`;

// ---- providers (all calls go browser -> provider) ----
const DEFAULTS={gemini:{model:"gemini-2.5-flash",base:""},openai:{model:"gpt-4o-mini",base:"https://api.openai.com/v1"},
  anthropic:{model:"claude-sonnet-4-5",base:"https://api.anthropic.com"},ollama:{model:"gemma3:4b",base:"http://localhost:11434/v1"}};
function syncProv(){const p=$("prov").value,d=DEFAULTS[p];$("model").placeholder=d.model;$("base").value=d.base;
  $("baseWrap").style.display=(p==="gemini"||p==="anthropic")?"none":"";$("key").placeholder=p==="ollama"?"(not needed)":"paste your key";}
$("prov").addEventListener("change",syncProv);syncProv();

async function toB64(url){const r=await fetch(url);const b=await r.blob();
  return await new Promise(res=>{const fr=new FileReader();fr.onload=()=>res(fr.result.split(",")[1]);fr.readAsDataURL(b);});}
async function callModel(cfg,prompt,b64,signal){
  const {prov,model,key,base}=cfg; let url,headers={"content-type":"application/json"},body,pick;
  if(prov==="gemini"){
    url=`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`;
    headers["x-goog-api-key"]=key;
    body={contents:[{parts:[{text:prompt},{inline_data:{mime_type:"image/png",data:b64}}]}],generationConfig:{temperature:0}};
    pick=j=>(j.candidates?.[0]?.content?.parts||[]).map(p=>p.text||"").join("");
  }else if(prov==="anthropic"){
    url=base.replace(/\/$/,"")+"/v1/messages"; headers["x-api-key"]=key; headers["anthropic-version"]="2023-06-01";
    headers["anthropic-dangerous-direct-browser-access"]="true";
    body={model,max_tokens:1024,temperature:0,messages:[{role:"user",content:[{type:"image",source:{type:"base64",media_type:"image/png",data:b64}},{type:"text",text:prompt}]}]};
    pick=j=>(j.content||[]).map(c=>c.text||"").join("");
  }else{
    url=base.replace(/\/$/,"")+"/chat/completions"; if(key) headers["authorization"]="Bearer "+key;
    body={model,temperature:0,max_tokens:1024,messages:[{role:"user",content:[{type:"text",text:prompt},{type:"image_url",image_url:{url:"data:image/png;base64,"+b64}}]}]};
    pick=j=>j.choices?.[0]?.message?.content||"";
  }
  for(let attempt=0;attempt<4;attempt++){
    const r=await fetch(url,{method:"POST",headers,body:JSON.stringify(body),signal});
    if(r.status===429||r.status>=500){await new Promise(s=>setTimeout(s,1500*2**attempt));continue;}
    const txt=await r.text(); let j; try{j=JSON.parse(txt);}catch{throw new Error(`HTTP ${r.status}: ${txt.slice(0,200)}`);}
    if(!r.ok) throw new Error(`HTTP ${r.status}: ${(j.error&&(j.error.message||j.error))||txt.slice(0,200)}`);
    return pick(j);
  }
  throw new Error("rate-limited or server error after retries");
}

// ---- run ----
let PAIRS=null, abort=null;
function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));}
function sample(arr,n,seed){let s=seed>>>0;const rnd=()=>{s=(s*1664525+1013904223)>>>0;return s/4294967296;};
  const a=arr.slice();for(let i=a.length-1;i>0;i--){const j=Math.floor(rnd()*(i+1));[a[i],a[j]]=[a[j],a[i]];}return a.slice(0,n);}
async function run(){
  const prov=$("prov").value, model=$("model").value.trim()||DEFAULTS[prov].model, key=$("key").value.trim(), base=$("base").value.trim();
  if(prov!=="ollama"&&!key){$("status").textContent="Enter an API key.";return;}
  if(!PAIRS) PAIRS=await (await fetch("pairs.json")).json();
  const fam=$("fam").value; let pool=PAIRS.filter(p=>fam==="all"||p.tasks[0].family===fam);
  const n=Math.max(1,Math.min(+$("n").value||12,pool.length)); const chosen=sample(pool,n,Date.now());
  const cfg={prov,model,key,base}; abort=new AbortController(); $("run").disabled=true; $("stop").disabled=false;
  $("results").hidden=true; const results=[]; let done=0,errors=0,firstErr="";
  const jobs=chosen.flatMap(p=>p.tasks.map(t=>({p,t})));
  const out=new Map(); let idx=0;
  async function worker(){
    while(idx<jobs.length&&!abort.signal.aborted){
      const {p,t}=jobs[idx++];
      try{const b64=await toB64(t.image); const reply=await callModel(cfg,buildPrompt(t),b64,abort.signal);
        const parsed=parseReply(reply,t); out.set(t.id,{reply,parsed,correct:isCorrect(parsed,t)});}
      catch(e){if(abort.signal.aborted)return;errors++;firstErr=firstErr||e.message;out.set(t.id,{reply:"[error] "+e.message,parsed:null,correct:false,err:true});}
      done++; $("prog").style.width=(100*done/jobs.length)+"%";
      $("status").textContent=`${done}/${jobs.length} calls done`+(errors?` · ${errors} errors (${firstErr.slice(0,120)})`:"");
      if(errors>=3&&errors===done){abort.abort();$("status").textContent="Stopped: first calls all failed. "+firstErr;}
    }
  }
  await Promise.all([worker(),worker(),worker()]);
  $("run").disabled=false;$("stop").disabled=true;
  const complete=chosen.filter(p=>p.tasks.every(t=>out.has(t.id)));
  if(complete.length) render(complete,out);
}
function render(chosen,out){
  const all=chosen.flatMap(p=>p.tasks); const pct=(a,b)=>b?(100*a/b).toFixed(1)+"%":"-";
  const both=chosen.filter(p=>p.tasks.every(t=>out.get(t.id).correct)).length;
  const corr=all.filter(t=>out.get(t.id).correct).length, unp=all.filter(t=>out.get(t.id).parsed===null).length;
  let differ=0,flip=0;
  for(const p of chosen){const [a,b]=p.tasks; if(same(a.answer,b.answer,a)) continue; differ++;
    const pa=out.get(a.id).parsed,pb=out.get(b.id).parsed; if(pa!==null&&pb!==null&&same(pa,pb,a)) flip++;}
  $("tTwin").textContent=pct(both,chosen.length);$("tAcc").textContent=pct(corr,all.length);
  $("tFlip").textContent=pct(flip,differ);$("tUnp").textContent=pct(unp,all.length);
  const fams={}; for(const p of chosen){const f=p.tasks[0].family;(fams[f]??={n:0,b:0,c:0});fams[f].n++;
    if(p.tasks.every(t=>out.get(t.id).correct))fams[f].b++; fams[f].c+=p.tasks.filter(t=>out.get(t.id).correct).length;}
  $("fam-t").innerHTML="<tr><th>Family</th><th>Pairs</th><th>Twin acc.</th><th>Plain acc.</th></tr>"+Object.entries(fams).map(([f,v])=>
    `<tr><td>${f}</td><td>${v.n}</td><td>${pct(v.b,v.n)}</td><td>${pct(v.c,2*v.n)}</td></tr>`).join("");
  $("pairs").innerHTML=chosen.map(p=>{const ok=p.tasks.every(t=>out.get(t.id).correct);
    return `<details><summary>${p.pair} · ${p.tasks[0].family}/${p.tasks[0].qtype} · <span class="${ok?"ok":"bad"}">${ok?"both correct":"missed"}</span></summary>
    <p>${esc(p.tasks[0].question)}</p><div class="pair">${p.tasks.map((t,i)=>{const r=out.get(t.id);
      return `<div><img loading="lazy" src="${t.image}" alt="${i?"twin":"original"}"><p><span class="pill">${i?"twin":"original"}</span>
      truth: <b>${esc(t.answer)}</b> · model: <b class="${r.correct?"ok":"bad"}">${esc(r.parsed??"(unparsed)")}</b></p>
      <pre>${esc(r.reply)}</pre></div>`;}).join("")}</div></details>`;}).join("");
  $("results").hidden=false; $("results").scrollIntoView({behavior:"smooth"});
}
$("run").addEventListener("click",run);
$("stop").addEventListener("click",()=>abort&&abort.abort());
