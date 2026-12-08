"use strict";
/* Blindspot Playground core: pure logic, no DOM. Mirrors blindspot/eval/{parser,prompt,metrics}.py.
   Loaded by the page as a global `BS` and by node tests via require(). */
(function (root) {
  const STRIP = " \t\"'`*_[](){}<>.!?:;";
  const NUMW = {zero:0,none:0,one:1,two:2,three:3,four:4,five:5,six:6,seven:7,eight:8,nine:9,ten:10,eleven:11,twelve:12,
    thirteen:13,fourteen:14,fifteen:15,sixteen:16,seventeen:17,eighteen:18,nineteen:19,twenty:20};
  const YES = new Set(["yes","y","true","yeah","yep","correct"]), NO = new Set(["no","n","false","nope","incorrect"]);
  const HINTS = {int:"a single integer, written with digits", yesno:"yes or no",
    label:"the exact label text as written in the image", set:"the exact label texts, separated by ' | '"};

  function stripChars(s){let a=0,b=s.length;while(a<b&&STRIP.includes(s[a]))a++;while(b>a&&STRIP.includes(s[b-1]))b--;return s.slice(a,b);}
  function normLabel(s){
    s=String(s).normalize("NFKC").replace(/[‘’]/g,"'").replace(/[“”]/g,'"').replace(/[–—]/g,"-");
    s=s.replace(/\s+/g," ").trim(); s=stripChars(s).trim(); return s.toLowerCase();
  }
  function extractAnswer(reply){
    if(!reply) return null; let last=null;
    for(const line of String(reply).split(/\r?\n/)){
      const re=/\banswer\b\s*[*_`]*\s*[:：]/gi; let m,end=-1;
      while((m=re.exec(line))!==null) end=m.index+m[0].length;
      if(end<0) continue;
      const v=line.slice(end).trim().replace(/^[*_`]+|[*_`]+$/g,"").trim();
      if(v) last=v;
    }
    return last;
  }
  function parseInteger(raw){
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
  const setAnswer=vals=>[...new Set(vals.map(v=>v.trim()))].sort((a,b)=>a.toLowerCase()<b.toLowerCase()?-1:1).join("|");
  function parseSet(raw,task){
    const parts=splitSet(raw,task.choices); if(!parts.length) return null;
    if(parts.length===1&&["none","nothing","empty"].includes(parts[0])) return "";
    return setAnswer(parts.map(p=>matchChoice(p,task.choices)));
  }
  function parseReply(reply,task){
    const raw=extractAnswer(reply); if(raw===null) return null;
    const t=task.answer_type;
    if(t==="int") return parseInteger(raw);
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
  const buildPrompt=t=>"You are shown an image of a diagram. Answer the question about it using only what is drawn.\n\nQuestion: "+
    String(t.question).trim()+"\n\nAnswer format: "+(HINTS[t.answer_type]||HINTS.label)+
    ".\nYou may reason briefly first. The last line of your reply must be exactly: ANSWER: <answer>";

  // ---- statistics ----
  function wilson(k,n,z=1.96){
    if(!n) return [0,0]; const p=k/n, d=1+z*z/n, c=p+z*z/(2*n), m=z*Math.sqrt(p*(1-p)/n+z*z/(4*n*n));
    return [Math.max(0,(c-m)/d),Math.min(1,(c+m)/d)];
  }

  // ---- sampling: round-robin over question types so even small runs cover every type ----
  function mulberry(seed){let s=seed>>>0;return()=>{s=(s+0x6D2B79F5)>>>0;let t=s;t=Math.imul(t^(t>>>15),t|1);t^=t+Math.imul(t^(t>>>7),t|61);return((t^(t>>>14))>>>0)/4294967296;};}
  function shuffle(a,rnd){a=a.slice();for(let i=a.length-1;i>0;i--){const j=Math.floor(rnd()*(i+1));[a[i],a[j]]=[a[j],a[i]];}return a;}
  function samplePairs(pairs,n,families,seed){
    const rnd=mulberry(seed|0);
    const pool=pairs.filter(p=>!families||!families.length||families.includes(p.tasks[0].family));
    const groups={};for(const p of shuffle(pool,rnd)){const k=p.tasks[0].family+"/"+p.tasks[0].qtype;(groups[k]??=[]).push(p);}
    const keys=shuffle(Object.keys(groups),rnd), out=[];
    while(out.length<Math.min(n,pool.length)){let moved=false;
      for(const k of keys){if(out.length>=n)break;const x=groups[k].pop();if(x){out.push(x);moved=true;}}
      if(!moved)break;}
    return out;
  }

  // ---- metrics over scored pairs. res: Map taskId -> {parsed, correct, err} ----
  function computeMetrics(pairs,res){
    const scored=pairs.filter(p=>p.tasks.every(t=>res.has(t.id)&&!res.get(t.id).err));
    const errored=pairs.filter(p=>p.tasks.some(t=>res.has(t.id)&&res.get(t.id).err)).length;
    const tasks=scored.flatMap(p=>p.tasks);
    const both=scored.filter(p=>p.tasks.every(t=>res.get(t.id).correct)).length;
    const correct=tasks.filter(t=>res.get(t.id).correct).length;
    const unparsed=tasks.filter(t=>res.get(t.id).parsed===null).length;
    let differ=0,flip=0,missed=0,wrongTasks=0;
    for(const p of scored){const [a,b]=p.tasks;const ra=res.get(a.id),rb=res.get(b.id);
      if(!same(a.answer,b.answer,a)){differ++;
        if(ra.parsed!==null&&rb.parsed!==null&&same(ra.parsed,rb.parsed,a)) flip++;}
      // missed_edit: wrong, and the answer is the OTHER twin's truth
      if(!ra.correct){wrongTasks++;if(ra.parsed!==null&&same(ra.parsed,b.answer,a)&&!same(a.answer,b.answer,a))missed++;}
      if(!rb.correct){wrongTasks++;if(rb.parsed!==null&&same(rb.parsed,a.answer,b)&&!same(a.answer,b.answer,b))missed++;}}
    const group=keyf=>{const g={};for(const p of scored){const k=keyf(p.tasks[0]);const o=(g[k]??={pairs:0,both:0,tasks:0,correct:0});
      o.pairs++;o.tasks+=2;if(p.tasks.every(t=>res.get(t.id).correct))o.both++;o.correct+=p.tasks.filter(t=>res.get(t.id).correct).length;}return g;};
    return {pairs:scored.length,tasks:tasks.length,errored,both,twin:scored.length?both/scored.length:null,ci:wilson(both,scored.length),
      accuracy:tasks.length?correct/tasks.length:null,unparsed,unparsedRate:tasks.length?unparsed/tasks.length:null,
      differ,flip,flipRate:differ?flip/differ:null,missed,wrongTasks,missedRate:wrongTasks?missed/wrongTasks:null,
      byFamily:group(t=>t.family),byQtype:group(t=>t.family+"/"+t.qtype)};
  }

  // ---- providers ----
  const PROVIDERS={
    gemini:{label:"Google Gemini",needsKey:true,base:"",model:"gemini-2.5-flash",models:["gemini-2.5-flash","gemini-2.5-pro","gemini-2.0-flash","gemini-3.5-flash-lite"]},
    openai:{label:"OpenAI-compatible",needsKey:true,base:"https://api.openai.com/v1",model:"gpt-4o-mini",models:["gpt-4o-mini","gpt-4o","gpt-4.1-mini"]},
    anthropic:{label:"Anthropic Claude",needsKey:true,base:"https://api.anthropic.com",model:"claude-sonnet-4-5",models:["claude-sonnet-4-5","claude-haiku-4-5"]},
    ollama:{label:"Ollama (local)",needsKey:false,base:"http://localhost:11434/v1",model:"gemma3:4b",models:["gemma3:4b","gemma4:e4b","llava:7b","qwen2.5vl:7b"]},
  };
  const OPENAI_BASES=[["OpenAI","https://api.openai.com/v1"],["OpenRouter","https://openrouter.ai/api/v1"],["Groq","https://api.groq.com/openai/v1"],
    ["Together","https://api.together.xyz/v1"],["Custom","" ]];

  function buildRequest(cfg,prompt,b64){
    const {prov,model,key}=cfg; const base=(cfg.base||PROVIDERS[prov].base).replace(/\/$/,"");
    const headers={"content-type":"application/json"};
    if(prov==="gemini"){
      headers["x-goog-api-key"]=key;
      return {url:`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`,headers,
        body:{contents:[{parts:[{text:prompt},{inline_data:{mime_type:"image/png",data:b64}}]}],generationConfig:{temperature:0}}};
    }
    if(prov==="anthropic"){
      headers["x-api-key"]=key;headers["anthropic-version"]="2023-06-01";headers["anthropic-dangerous-direct-browser-access"]="true";
      return {url:base+"/v1/messages",headers,body:{model,max_tokens:1024,temperature:0,
        messages:[{role:"user",content:[{type:"image",source:{type:"base64",media_type:"image/png",data:b64}},{type:"text",text:prompt}]}]}};
    }
    if(key) headers.authorization="Bearer "+key;
    return {url:base+"/chat/completions",headers,body:{model,temperature:0,max_tokens:1024,
      messages:[{role:"user",content:[{type:"text",text:prompt},{type:"image_url",image_url:{url:"data:image/png;base64,"+b64}}]}]}};
  }
  function extractText(prov,j){
    if(prov==="gemini") return (j.candidates?.[0]?.content?.parts||[]).map(p=>p.text||"").join("");
    if(prov==="anthropic") return (j.content||[]).map(c=>c.text||"").join("");
    return j.choices?.[0]?.message?.content||"";
  }
  // Plain-language explanation of a failure. status=0 means the request never reached the provider.
  function explainError(prov,status,detail){
    const d=String(detail||"").slice(0,200);
    if(status===0) return prov==="ollama"
      ?"Could not reach Ollama. Start it, and allow this website: set OLLAMA_ORIGINS=* then restart Ollama."
      :"The browser could not reach the provider (network, ad-blocker or CORS). Check the base URL and your connection.";
    if(status===401||status===403) return "The provider rejected the key (HTTP "+status+"). Check that it is correct and has access to this model.";
    if(status===404) return "Model or endpoint not found (HTTP 404). Check the model name"+(prov==="openai"?" and base URL":"")+". "+d;
    if(status===400) return "The provider refused the request (HTTP 400). This model may not accept images. "+d;
    if(status===429) return "Rate limited (HTTP 429). Lower the parallel calls or wait, then retry. "+d;
    return "Provider error (HTTP "+status+"). "+d;
  }

  const api={normLabel,extractAnswer,parseReply,canon,same,isCorrect,buildPrompt,wilson,samplePairs,computeMetrics,
    PROVIDERS,OPENAI_BASES,buildRequest,extractText,explainError};
  if(typeof module==="object"&&module.exports) module.exports=api; else root.BS=api;
})(typeof globalThis!=="undefined"?globalThis:this);
