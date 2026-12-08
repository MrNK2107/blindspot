<div align="center">

# Blindspot

### Vision models can *describe* a flowchart. Blindspot measures whether they can *follow* one.

[![ci](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml/badge.svg)](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.10%2B-1565D8)
![tests](https://img.shields.io/badge/tests-232%20passing-147A3C)
![mutation](https://img.shields.io/badge/mutants%20killed-30%2F30-147A3C)
![tasks](https://img.shields.io/badge/release%20set-480%20tasks%20%C2%B7%20240%20twins-EF7D1A)
![licence](https://img.shields.io/badge/licence-MIT%20%2B%20CC%20BY%204.0-5B6678)
[![ghcr](https://img.shields.io/badge/docker-ghcr.io%2Fmrnk2107%2Fblindspot-0d1117?logo=docker)](https://ghcr.io/mrnk2107/blindspot)
[![dockerhub](https://img.shields.io/badge/docker-mrnk2107%2Fblindspot-2496ED?logo=docker)](https://hub.docker.com/r/mrnk2107/blindspot)

**[▶ Demo video (2:57)](https://youtu.be/bOTX_SvEIvM)** &nbsp;·&nbsp;
**[🧪 Playground: test your own model](https://mrnk2107.github.io/blindspot/play/)** &nbsp;·&nbsp;
**[🌐 Live report](https://mrnk2107.github.io/blindspot/)** &nbsp;·&nbsp;
**[📊 Full report (download)](results/report.html)** &nbsp;·&nbsp;
**[📄 Technical explanation](docs/TECHNICAL.md)** &nbsp;·&nbsp;
**[🔎 Findings](results/FINDINGS.md)** &nbsp;·&nbsp;
**[🗂 Dataset format](docs/DATASET.md)**

*Innodata AI Hackathon 2026 · Track 2: Visual Task Factory · Team PANGnovates*

</div>

---

Blindspot is a **visual task factory**. It draws enterprise-style diagrams (process flowcharts, metro route
maps and floor plans) from symbolic graphs, so **every answer is computed by code** and confirmed by a second,
independent solver. Every task ships with a **counterfactual twin**: the same diagram with one arrow, branch,
station or door changed so that the answer flips. A model only scores if it gets **both** twins right, so
guessing and pattern matching score nothing.

<p align="center">
  <img src="data/samples/sop_twins.png" width="62%" alt="An SOP flowchart twin: one Yes/No pair swapped, the case's route changes">
  <br><sub><b>One task, one twin.</b> Same facts, same question. One Yes/No pair is swapped on the route, so the answer moves from <i>Reopen search</i> to <i>Start onboarding</i>.</sub>
</p>

## ⏱ 60-second tour for judges

| You want to… | Do this | Takes |
|---|---|---|
| See it work end to end | `pip install . && blindspot all --quick` | ~18 s, no GPU, no API key |
| See the results | download [`results/report.html`](results/report.html) and open it in a browser (one self-contained file) | — |
| **One verdict, PASS or FAIL** | `blindspot check` re-verifies the shipped set (integrity, determinism, twins, leakage, harness sanity); add `--mutation` for the 30 seeded bugs. In Docker the image ships no data, so it builds and checks a fresh 24-pair set: `docker build -t blindspot . && docker run --rm blindspot blindspot check` | ~15 s |
| Check the shipped set is valid | `blindspot validate data/release` → **480/480 PASS** (use `requirements-lock.txt` or Docker for pixel-exact regeneration; other library versions get a clear WARN, never a false FAIL) | ~13 s |
| Check the tests catch real bugs | `python scripts/mutate.py` → **30/30 mutants killed** | ~80 s |
| Run it in a clean box | `docker build -t blindspot . && docker run --rm -v "$PWD/out:/app/out" blindspot` | — |
| Read why it is built this way | [`docs/TECHNICAL.md`](docs/TECHNICAL.md) | — |

## 🎯 Scorecard: the official rubric, with the evidence

| Criterion (weight) | What we ship | Where to look |
|---|---|---|
| Implementation and repeatability (25%) | One command end to end; pinned lock file; Docker image on GHCR and Docker Hub; CI on every push; `blindspot check` gives one PASS/FAIL | [Quickstart](#-quickstart), [Actions](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml) |
| Validity and validation evidence (25%) | Two independent solvers per answer, nine gates, pixel checks, a published rejection funnel, 30/30 seeded bugs killed, oracle / random / blind baselines, no hand fixes | [Validation evidence](#-validation-evidence), `results/mutation.md` |
| Meaningful variation (20%) | 3 diagram families, 12 question types, 3 render styles, 9 difficulty dials, 240/240 structurally unique graphs, 36/36 cells filled | `data/release/diversity.json`, [How it works](#️-how-it-works) |
| Original approach and engineering judgement (15%) | Every task has an answer-flipping twin and scores only if both are right; breaking-point curves with bootstrap intervals; failure-mode attribution by code; a scoring bug found and fixed by that attribution | [What we found](#-what-we-found), [TECHNICAL.md](docs/TECHNICAL.md) |
| Practical impact and communication (15%) | SOPs, approval flows, transit maps and floor plans are what enterprise automation reads; a 3-minute video; a one-file report; a Playground that tests any model with your own key | [Demo video](https://youtu.be/bOTX_SvEIvM), [Playground](https://mrnk2107.github.io/blindspot/play/) |

## 🔬 Limits we state up front

- **The release set is near-ceiling for a frontier model.** Claude Sonnet 5.5 scores 96.7% twin accuracy on a
  120-task sample. It was run through Claude Code subagents, not an API (no temperature control, one attempt per task).
  The difficulty dials keep going: at the hardest dial values it still breaks on floor-plan grid 6 (twin 5/8) and on the
  worst scan-quality level (twin 3/8). Small models are where the release set discriminates; the Playground lets you
  test any other model: `blindspot eval data/release --model openai_compat:<model> --sample 120`.
- **Our frontier evidence is one model on samples** (Sonnet 5.5, 120 release tasks and 162 hard-end tasks), plus two
  Gemini Flash-Lite models. No OpenAI or Gemini Pro-class result yet.
- **The diagrams are synthetic.** That is what makes every answer provable. Transfer to scanned real-world diagrams is
  probed by the scan-severity sweep and the invariance probes, not claimed.
- **G5 re-derives counts from pixels, not arrows.** Arrow direction and connectivity are covered by the renderer's
  recorded geometry (G4), not re-read from the image. Listed as future work in the technical note.
- **Sweeps are small** (8 pairs per level), so breaking-point intervals are wide and are shown as such.
- **The generator is public**, so this is a benchmark, not a secret held-out test set.

## 📉 What we found

<table>
<tr>
<td width="25%" align="center"><h2>8.75%</h2>gemma3:4b <b>twin accuracy</b><br>vs 32.3% plain accuracy</td>
<td width="25%" align="center"><h2>61%</h2>pairs where gemma3:4b gives <b>the same answer to both twins</b></td>
<td width="25%" align="center"><h2>10 / 17</h2>adversarial tasks where <b>common sense beat the drawn arrow</b></td>
<td width="25%" align="center"><h2>75.8 → 63.3%</h2>Gemini 3.5 Flash-Lite: <b>stronger models fail the twin check too</b></td>
</tr>
</table>

- **Plain accuracy hides guessing.** gemma3:4b answers 32.3% of tasks correctly, but gets *both* twins right in only
  **8.75% of pairs** (21 of 240; 95% CI 5.8–13.0%). A random guesser reaches 4.6%.
- **Flip-blindness.** In **61% of pairs** (146 of 240) gemma3:4b gives the same answer to both twins although the drawn
  truth differs: it is not reading the part of the diagram that changed.
- **The image adds little.** With the image 32.3%, with the question alone 15.8%, chance 14.9%. On flowchart
  reachability (yes/no) the image adds nothing (52.1% with it, 50.0% without).
- **Common sense beats the arrow.** On diagrams drawn against common sense (e.g. `Payment failed → Ship order`)
  gemma3:4b gives the commonsense answer in 10 of 17 tasks (59%; small n, wide CI).
- **The edit is what they miss.** The largest failure mode, attributed by code, is `missed_edit`: the answer that is
  right for the *other* twin. That is 28% of gemma3:4b's wrong answers, 34% of gemma4:e4b's and 28% of Gemini 3.5 Flash-Lite's.
- **Breaking points.** gemma3:4b is below 50% across the whole tested range on 7 of 9 difficulty dials. It crosses
  50% only on floor-plan grid size (3.5 rooms per side, CI 3.0–4.8) and flowchart decision count (1.7, CI 0.2–3.2).

### Leaderboard (release set, ranked by twin accuracy)

| Model | Twin accuracy | Accuracy | Flip-blind | Tasks |
|---|---:|---:|---:|---:|
| oracle (truth, sanity check) | 100.0% | 100.0% | 0.0% | 480 |
| claude-sonnet-5-5 (Claude Code subagents) | **96.7%** | 98.3% | 0.0% | 120 (sample) |
| gemini-3.1-flash-lite | **64.4%** | 79.0% | 20.3% | 119 (sample) |
| gemini-3.5-flash-lite | **63.3%** | 75.8% | 18.3% | 120 (sample) |
| gemma4:e4b (local) | **22.9%** | 48.3% | 47.5% | 480 |
| gemma3:4b (local) | **8.8%** | 32.3% | 60.8% | 480 |
| random guesser | 4.6% | 13.1% | 11.7% | 480 |
| gemma3:4b, no image (blind control) | 0.4% | 15.8% | 92.9% | 480 |

<sub>Claude Sonnet 5.5 ran on the same 120 tasks through Claude Code subagents (no API key; see [results/FINDINGS.md](results/FINDINGS.md)). The Gemini models ran once on a stratified, pair-preserving 120-task sample to stay within a free API key's quota.
On those same 120 tasks gemma3:4b scores 35.0% accuracy and 15.0% twin accuracy. Every number here is read from
`results/release/summary.json`; [results/FINDINGS.md](results/FINDINGS.md) names the exact field behind each one.</sub>

## 🧭 Why this matters

Enterprises hand AI systems SOP flowcharts, approval workflows, transit maps and building layouts, and ask them to
act on what is drawn. That needs **structure-following**: arrows, branches, connections, routes. Typical visual
benchmarks test charts, clocks and reading values, and a right answer there can come from a guess or a prior.
Blindspot tests structure, **proves** every answer, and shows **where** a model stops seeing.

| | Typical visual benchmark | Blindspot |
|---|---|---|
| Where the answer comes from | human or model labels | two independent solvers that must agree |
| Can a guess score? | yes | only if both twins are right |
| Training-data leakage | public images may leak | generated fresh from a seed |
| Where the model breaks | one overall score | a curve per difficulty dial |

## ⚙️ How it works

```mermaid
flowchart LR
    A[seed + dials] --> B[scene graph]
    B --> C{{primary solver<br/>networkx}}
    B --> D{{independent solver<br/>hand-written BFS/DFS}}
    C & D --> E[question +<br/>proven answer]
    B --> F[minimal edit<br/>that flips the answer]
    F --> G[twin scene]
    E & G --> H[renderer<br/>own layout, 3 styles,<br/>every bbox recorded]
    H --> I[gates G1–G8<br/>reject + log]
    I --> J[(480 tasks<br/>240 twin pairs)]
    J --> K[evaluator<br/>oracle · random · blind · models]
    K --> L[report.html]
```

**3 families, 12 question types, 3 styles** (clean, dark, hand-drawn sketch):

| Family | Question types |
|---|---|
| Flowchart | next step (Yes/No branch), reachability, shortest path, in-degree, loop member, *SOP case trace (v2)* |
| Route map | stops between, minimum interchanges, line membership, interchange station |
| Floor plan | adjacency, direction (north arrow rotated), door path |

<p>
<img src="data/samples/routemap_contact.png" width="49%" alt="Route-map samples in three styles">
<img src="data/samples/floorplan_contact.png" width="49%" alt="Floor-plan samples in three styles">
</p>

**9 difficulty dials** each get a one-dial sweep and a logistic breaking-point fit with a bootstrap 95% CI:
flowchart nodes, crossings, loops and decisions; route-map lines, stations and interchanges; floor-plan grid size and
north rotation. **Prior-conflict labels** (neutral, natural, adversarial step names) measure whether a model reads
the diagram or falls back on what usually happens.

### v2 probes: why models fail, not just how often

| Probe | What it tests | Sample |
|---|---|---|
| **SOP case traces** | "Here are the facts of this case, follow the SOP: where does it go?" A multi-hop route through 2+ decisions; the twin swaps a Yes/No pair on the route. | `data/sop` (80 pairs) |
| **Invariance** | *Stability*: the same graph redrawn (restyle, relayout or mirror, phone photo of a printout) must keep its answer. Scored as consistency and **robust twin accuracy**. | rebuilt by `blindspot invariance` |
| **Scan severity** | A 5-level capture-quality dial (rotation, skew, noise, blur, JPEG) with its own breaking point. | `sweep_scan_severity` |
| **Failure modes** | Every wrong answer is given one cause by code: `missed_edit`, `reversed_arrow`, `wrong_branch`, `ignored_compass`, `off_by_one`, … | every eval |

<p align="center">
<img src="data/samples/invariance_strip.png" width="60%" alt="Same graph, four drawings, same answer">
<br><sub>Invariance: one graph, four drawings (original, restyled, mirrored, photographed printout), same answer in all four.</sub>
</p>

The failure-mode attribution also found a scoring bug: Gemini wrote route-map answers as "blue line | green line".
The parser was fixed, and `blindspot rescore` re-parsed the stored replies without calling the model again
(9 + 3 Gemini verdicts changed, none of gemma3:4b's).

## ✅ Validation evidence

| Check | Result | Evidence |
|---|---|---|
| Release funnel (seed 2026) | **563 generated → 480 kept** (240 pairs); rejected: G4 ×5, G6 ×35, pair ×3 | `data/release/funnel.json` |
| Re-validation from disk | **480/480 PASS**, 48 regenerated images byte-identical, ~13 s | `blindspot validate data/release` |
| Harness sanity (G9) | oracle 100%, random 63/480 inside its chance interval [53, 90] | `results/release/summary.json` |
| Test suite | **232 tests** from 157 test functions | `pytest -q` |
| Mutation testing | **30/30** seeded defects killed, ~80 s | `results/mutation.json` |
| Cross-platform determinism | Linux Docker regeneration: **0 differing pixels** across 480 images | `docs/TECHNICAL.md` §7 |
| Diversity | 240/240 structurally unique base graphs (WL hash); 36/36 family × question × difficulty cells filled | `data/release/diversity.json` |
| CI | pytest, mutation and a quick end-to-end run on every push | [Actions](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml) |

**Mapping onto the official validation matrix** (`harbor run -a nop` / `-a oracle`, reward 0.0 / 1.0): the
image-free blind adapter is our `nop` (0.4% twin accuracy), the oracle adapter is our `oracle` (100%),
`blindspot validate` is the regression pass, G9 is harness sanity, and the mutation run is the suite-integrity
check. Full table: [docs/TECHNICAL.md §6.4](docs/TECHNICAL.md).

<details>
<summary><b>The nine gates (G1–G9)</b></summary>

| Gate | Check |
|---|---|
| G1 | Answer computed from the scene graph |
| G2 | A second, hand-written solver (no networkx) agrees |
| G3 | Exactly one correct answer |
| G4 | Render audit from recorded bboxes: everything in frame, no overlaps, no edge through a node, legible font size |
| G5 | Pixel re-derivation: shapes and station dots counted from the image match the graph |
| G6 | The twin's answer differs and the pixel change stays inside the edited element |
| G7 | Blind control: a text-only model answers without the image (leaky tasks flagged) |
| G8 | Determinism: a regenerated sample is byte-identical (sha256) |
| G9 | Harness sanity: oracle scores 100%, random lands inside its chance interval |

A task that fails a gate is rejected and logged with the reason (`rejected.jsonl`), never hand-fixed.
</details>

<details>
<summary><b>What mutation testing found</b></summary>

`scripts/mutate.py` seeds single-line defects one at a time into the solvers, twin logic, gates, metrics,
parser and v2 code, and runs the covering tests against each. Against the original 184-test suite the first
22 mutants were killed **16 of 22** (`results/mutation_before.json`). The six survivors were real holes and
each got a test: a branch-label swap that looked edited but answered the same, a route line left with two stops,
a floor-plan twin that strands rooms, G6 ignoring a pixel-identical twin, G3 accepting an ambiguous branch, and
G7's `above_chance` flag. Eight more mutants cover the v2 code. Today: **30/30 killed**, and CI fails the build
if any survives.
</details>

## 🚀 Quickstart

```bash
pip install .            # Python 3.10+; pure Python, no Graphviz, Blender or GPU needed
blindspot all --quick    # generate → validate → evaluate (oracle, random) → report, ~18 s
python scripts/mutate.py # optional: 30 seeded bugs, the suite must kill all of them (~80 s)
```

**Docker** — pull the pre-built image (no clone needed) or build locally:

```bash
# Pre-built image from GHCR (auto-updated on every push to main)
docker pull ghcr.io/mrnk2107/blindspot:latest
docker run --rm -v "$PWD/out:/app/out" ghcr.io/mrnk2107/blindspot:latest   # writes out/report.html

# Or from Docker Hub
docker pull mrnk2107/blindspot:latest
docker run --rm -v "$PWD/out:/app/out" mrnk2107/blindspot:latest

# Build locally from source
docker build -t blindspot .
docker run --rm -v "$PWD/out:/app/out" blindspot
docker run --rm blindspot python scripts/mutate.py    # mutation run inside the image
```

**Evaluate real models**

```bash
blindspot eval data/release --model ollama:gemma3:4b --model blind:ollama:gemma3:4b   # local, needs Ollama
GEMINI_API_KEY=... blindspot eval data/release --model gemini:gemini-3.5-flash-lite --sample 120 --max-calls 130
blindspot report data/release data/sweeps/* --out results/report.html
```

Other commands: `generate`, `validate`, `rescore`, `invariance`, `samples`. Run `blindspot <command> --help`.
Model calls are cached by (model, image hash, prompt hash), so reruns are free and runs can resume. Exact library
versions behind the released images are in `requirements-lock.txt` (byte-identical rendering needs the same
matplotlib and font versions).

## 🗂 Repository

| Path | Contents |
|---|---|
| `blindspot/` | generator (scenes, solvers, twins, renderer, gates, invariance), evaluator (adapters, parser, metrics, diagnose), report, CLI |
| `data/release/` | 480 tasks: `tasks.jsonl` (with answers), `public_tasks.jsonl` (what a model sees), `img/`, funnel, rejected tasks, diversity |
| `data/sop/`, `data/sweeps/` | SOP case-trace set; 11 one-dial sweep sets |
| `data/samples/` | twin pairs and contact sheets for every family |
| `results/` | model responses, `summary.json` per set, `FINDINGS.md`, `report.html`, `mutation.json` |
| `docs/` | `TECHNICAL.md` (design, gates, metrics, assumptions, limits), `DATASET.md` (record format) |
| `tests/`, `scripts/mutate.py` | 232 tests; mutation harness |

## 🧰 Models and tools

**Evaluated:** gemma3:4b and gemma4:e4b (Ollama, local GPU), Gemini 3.5 and 3.1 Flash-Lite (Google AI Studio,
small capped run), Claude Sonnet 5.5 (through Claude Code subagents on a 120-task sample and a 162-task hard-end probe,
scored by the `replay:` adapter), plus oracle, random and text-only blind baselines.
**Libraries:** networkx, matplotlib, numpy, scipy, pillow, scikit-image, imagehash, google-genai, requests, pytest.
**AI assistance:** the code was written with Claude Code (Anthropic) as a coding assistant. No model generates tasks
or answers: every answer comes from the solvers.

## Licence

Code: MIT. Generated data in `data/` and `results/`: CC BY 4.0.

<div align="center"><sub>Team PANGnovates · Innodata AI Hackathon 2026</sub></div>
