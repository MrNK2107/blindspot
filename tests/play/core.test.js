const test = require("node:test"), assert = require("node:assert/strict");
const BS = require("../../web/play/core.js");

const mk = (id, fam, q, ans, type = "label", choices = null) => ({id, family: fam, qtype: q, answer: ans, answer_type: type, choices, question: "Q?", image: id + ".png"});
const pair = (n, fam, q, a, b, type, ch) => ({pair: n, tasks: [mk(n, fam, q, a, type, ch), mk(n + "-T", fam, q, b, type, ch)]});
const R = (parsed, task) => ({parsed, correct: BS.isCorrect(parsed, task)});

test("extractAnswer takes the last marker and tolerates markdown", () => {
  assert.equal(BS.extractAnswer("ANSWER: 1\nthinking\n**Answer:** 7"), "7");
  assert.equal(BS.extractAnswer("so the final answer: Yes"), "Yes");
  assert.equal(BS.extractAnswer("no marker here"), null);
  assert.equal(BS.extractAnswer("ANSWER:   "), null);
});
test("parseReply per answer type", () => {
  assert.equal(BS.parseReply("ANSWER: seven", {answer_type: "int"}), "7");
  assert.equal(BS.parseReply("ANSWER: 3.0", {answer_type: "int"}), "3");
  assert.equal(BS.parseReply("ANSWER: 2.5", {answer_type: "int"}), null);
  assert.equal(BS.parseReply("ANSWER: Yes, it can", {answer_type: "yesno"}), "yes");
  assert.equal(BS.parseReply("ANSWER: not sure", {answer_type: "yesno"}), null);
  assert.equal(BS.parseReply("ANSWER: Purple line", {answer_type: "label", choices: ["Purple", "Red"]}), "Purple");
  assert.equal(BS.parseReply("ANSWER: B and A", {answer_type: "set", choices: ["A", "B"]}), "A|B");
  assert.equal(BS.parseReply("ANSWER: none", {answer_type: "set", choices: ["A"]}), "");
});
test("isCorrect is case/whitespace insensitive and strict on type", () => {
  const t = mk("x", "flowchart", "next_step", "Start onboarding");
  assert.ok(BS.isCorrect("start   onboarding", t)); assert.ok(!BS.isCorrect("Reopen search", t)); assert.ok(!BS.isCorrect(null, t));
});
test("prompt matches the fixed v1 template", () => {
  const p = BS.buildPrompt({question: "  Hello?  ", answer_type: "int"});
  assert.ok(p.includes("Question: Hello?\n\nAnswer format: a single integer, written with digits.\n"));
  assert.ok(p.endsWith("The last line of your reply must be exactly: ANSWER: <answer>"));
});
test("wilson interval", () => {
  const [lo, hi] = BS.wilson(21, 240); assert.ok(Math.abs(lo - 0.058) < 0.004 && Math.abs(hi - 0.130) < 0.004);
  assert.deepEqual(BS.wilson(0, 0), [0, 0]);
});
test("samplePairs: size, uniqueness, family filter, determinism, qtype round-robin", () => {
  const pairs = []; let i = 0;
  for (const [f, qs] of [["flowchart", ["a", "b", "c"]], ["routemap", ["d", "e"]]]) for (const q of qs) for (let k = 0; k < 8; k++) pairs.push(pair("P" + i++, f, q, "x", "y"));
  const s = BS.samplePairs(pairs, 5, null, 42);
  assert.equal(s.length, 5); assert.equal(new Set(s.map(p => p.pair)).size, 5);
  assert.equal(new Set(s.map(p => p.tasks[0].qtype)).size, 5, "5 pairs must cover all 5 question types");
  assert.deepEqual(BS.samplePairs(pairs, 5, null, 42).map(p => p.pair), s.map(p => p.pair));
  assert.ok(BS.samplePairs(pairs, 100, ["routemap"], 1).every(p => p.tasks[0].family === "routemap"));
  assert.equal(BS.samplePairs(pairs, 1000, null, 1).length, pairs.length);
});
test("computeMetrics: twin accuracy, flip-blind, missed edit", () => {
  const A = pair("A", "flowchart", "next_step", "X", "Y"), B = pair("B", "flowchart", "next_step", "X", "Y"),
        C = pair("C", "routemap", "interchange", "1", "2", "int"), D = pair("D", "routemap", "interchange", "5", "5", "int");
  const res = new Map();
  res.set("A", R("X", A.tasks[0])); res.set("A-T", R("Y", A.tasks[1]));        // both correct
  res.set("B", R("X", B.tasks[0])); res.set("B-T", R("X", B.tasks[1]));        // same answer for both, differing truth: flip-blind, missed edit on twin
  res.set("C", R("2", C.tasks[0])); res.set("C-T", R("1", C.tasks[1]));        // swapped: both missed the edit
  res.set("D", R("5", D.tasks[0])); res.set("D-T", R(null, D.tasks[1]));       // identical truths: not counted for flip, one unparsed
  const m = BS.computeMetrics([A, B, C, D], res);
  assert.equal(m.pairs, 4); assert.equal(m.both, 1); assert.equal(m.twin, 0.25);
  assert.equal(m.differ, 3); assert.equal(m.flip, 1);
  assert.equal(m.unparsed, 1); assert.equal(m.errored, 0);
  assert.equal(m.byFamily.flowchart.both, 1); assert.equal(m.byFamily.routemap.pairs, 2);
  assert.equal(m.missed, 3);   // B-T (X is A's truth), C and C-T
});
test("computeMetrics excludes pairs with errored calls", () => {
  const A = pair("A", "flowchart", "next_step", "X", "Y"), B = pair("B", "flowchart", "next_step", "X", "Y");
  const res = new Map([["A", R("X", A.tasks[0])], ["A-T", R("Y", A.tasks[1])], ["B", R("X", B.tasks[0])], ["B-T", {err: true, parsed: null, correct: false}]]);
  const m = BS.computeMetrics([A, B], res); assert.equal(m.pairs, 1); assert.equal(m.errored, 1); assert.equal(m.twin, 1);
});
test("buildRequest shapes for every provider", () => {
  const g = BS.buildRequest({prov: "gemini", model: "m1", key: "K"}, "P", "IMG");
  assert.ok(g.url.endsWith("/models/m1:generateContent")); assert.equal(g.headers["x-goog-api-key"], "K");
  assert.equal(g.body.contents[0].parts[1].inline_data.data, "IMG"); assert.ok(!g.url.includes("K"));
  const o = BS.buildRequest({prov: "openai", model: "m", key: "K", base: "https://x.test/v1/"}, "P", "IMG");
  assert.equal(o.url, "https://x.test/v1/chat/completions"); assert.equal(o.headers.authorization, "Bearer K");
  assert.ok(o.body.messages[0].content[1].image_url.url.startsWith("data:image/png;base64,IMG"));
  const a = BS.buildRequest({prov: "anthropic", model: "c", key: "K"}, "P", "IMG");
  assert.equal(a.url, "https://api.anthropic.com/v1/messages"); assert.equal(a.headers["x-api-key"], "K");
  assert.equal(a.headers["anthropic-dangerous-direct-browser-access"], "true");
  const l = BS.buildRequest({prov: "ollama", model: "m", key: ""}, "P", "IMG");
  assert.equal(l.url, "http://localhost:11434/v1/chat/completions"); assert.equal(l.headers.authorization, undefined);
});
test("extractText per provider and explainError", () => {
  assert.equal(BS.extractText("gemini", {candidates: [{content: {parts: [{text: "a"}, {text: "b"}]}}]}), "ab");
  assert.equal(BS.extractText("anthropic", {content: [{text: "z"}]}), "z");
  assert.equal(BS.extractText("openai", {choices: [{message: {content: "q"}}]}), "q");
  assert.equal(BS.extractText("openai", {}), "");
  assert.match(BS.explainError("ollama", 0), /OLLAMA_ORIGINS/); assert.match(BS.explainError("gemini", 401), /rejected the key/);
  assert.match(BS.explainError("openai", 404), /Model or endpoint/); assert.match(BS.explainError("openai", 429), /Rate limited/);
});
test("wilson interval stays inside [0,1]", () => {
  const [lo, hi] = BS.wilson(0, 40); assert.equal(lo, 0); assert.ok(hi > 0 && hi < 0.15);
  assert.equal(BS.wilson(40, 40)[1], 1);
});
