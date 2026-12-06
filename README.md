# Blindspot

[![ci](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml/badge.svg)](https://github.com/MrNK2107/blindspot/actions/workflows/ci.yml)

**Vision models can describe a flowchart. Blindspot measures whether they can *follow* one.**

Blindspot is a visual task factory for the Innodata AI Hackathon (Track 2, Visual Task Factory). It draws
enterprise-style diagrams (process flowcharts, metro route maps and floor plans) from symbolic graphs,
so every answer is computed by code and checked by a second, independent solver. Every task ships with a
**counterfactual twin**: the same diagram with one arrow, branch, station or door changed so that the
answer flips. A model only earns credit if it gets both twins right, so guessing and pattern matching score nothing.

![A flowchart twin pair: one Yes/No branch swapped, the answer flips](data/samples/flowchart_twins.png)

## What we found

Headline results for `gemma3:4b` (local, via Ollama) on the release set of 240 twin pairs. Every number is
copied from `results/release/summary.json` or a sweep's `summary.json`; see [results/FINDINGS.md](results/FINDINGS.md)
for the exact field behind each one.

- **Plain accuracy hides guessing.** gemma3:4b answers 32.3% of tasks correctly, but gets *both* twins right in only
  **8.75% of pairs** (21 of 240; 95% CI 5.8 to 13.0%). A random guesser reaches 4.6%.
- **Flip-blindness.** In **61% of pairs** (146 of 240) the model gives the same answer to both twins although the
  drawn truth differs: it is not reading the part of the diagram that changed.
- **The image adds little.** With the image: 32.3%. With the question alone: 15.8%. Chance: 14.9%. On flowchart
  reachability (yes/no) the image adds nothing at all (52.1% with it, 50.0% without).
- **Common sense beats the arrow.** On diagrams drawn against common sense (e.g. `Payment failed → Ship order`),
  the model gives the commonsense answer in 10 of 17 tasks (59%; small n, wide CI) and follows the drawn arrow in 18%.
- **Breaking points.** gemma3:4b is below 50% across the whole tested range on 7 of 9 difficulty dials. It crosses
  50% only on floor-plan grid size (at 3.5 rooms per side, CI 3.0 to 4.8) and flowchart decision count (1.7, CI 0.2 to 3.2).
  Its weakest skills are flowchart shortest-path counting (12.5%) and finding route-map interchanges (16.7%).

- **Stronger models fail the twin check too.** Gemini 3.5 Flash-Lite answers 75.8% of sampled tasks but gets both
  twins right in 63.3% of pairs; Gemini 3.1 Flash-Lite drops from 79.0% to 64.4%. Their weakest skills are the same
  structure-following ones (shortest path, line membership, door path).

**Leaderboard (release set, ranked by twin accuracy)**

| Model | Twin accuracy | Accuracy | Flip-blind | Tasks |
|---|---:|---:|---:|---:|
| oracle (truth, sanity check) | 100.0% | 100.0% | 0.0% | 480 |
| gemini-3.1-flash-lite | **64.4%** | 79.0% | 20.3% | 119 (sample) |
| gemini-3.5-flash-lite | **63.3%** | 75.8% | 18.3% | 120 (sample) |
| gemma3:4b (local) | **8.8%** | 32.3% | 60.8% | 480 |
| random guesser | 4.6% | 13.1% | 11.7% | 480 |
| gemma3:4b without the image | 0.4% | 15.8% | 92.9% | 480 |

The Gemini models were run once on a stratified, pair-preserving 120-task sample to stay within a free API key's
quota. On those same 120 tasks gemma3:4b scores 35.0% accuracy and 15.0% twin accuracy.

The full interactive report (funnel, leaderboard, breaking-point curves, twin gallery, rejected-task replay) is
[results/report.html](results/report.html): download it and open it in a browser, it is one self-contained file.

## Why this matters

Enterprises hand AI systems SOP flowcharts, approval workflows, network and transit maps and building layouts, and
ask them to act on what is drawn. That requires following structure: arrows, branches, connections and routes.
Existing visual benchmarks mostly test charts and reading values. Blindspot tests structure, proves every answer,
and shows *where* a model stops seeing.

## How it works

```
seed + dials ─▶ scene graph ─▶ primary solver (networkx) ─┐
                    │          independent solver (BFS/DFS)┤─▶ question + proven answer
                    ├─▶ minimal answer-flipping edit ─▶ twin scene
                    ▼
                renderer (own layout, exact crossing count, every bbox recorded)
                    ▼
           gates G1–G8 ─▶ kept pairs ─▶ evaluator (oracle / random / blind / models) ─▶ report.html
```

| Idea | What it means |
|---|---|
| Correct by construction | Answers come from the graph, never from a model or a human label. Two independently written solvers must agree. |
| Counterfactual twins | One minimal edit flips the answer. **Twin accuracy** (both right) is the headline metric. |
| Breaking-point curves | Sweep one dial (nodes, crossings, decisions, loops, lines, stations, interchanges, grid size, north rotation) with the rest fixed, fit a logistic curve and report where accuracy crosses 50%, with a bootstrap 95% CI. |
| Prior-conflict labels | Neutral, natural or adversarial step names measure whether a model reads the diagram or falls back on what usually happens. |

**3 families, 12 question types**

| Family | Question types |
|---|---|
| Flowchart | next step (Yes/No branch), reachability, shortest path, in-degree, loop member |
| Route map | stops between, minimum interchanges, line membership, interchange station |
| Floor plan | adjacency, direction (north arrow rotated), door path |

Styles: clean, dark and hand-drawn sketch.

<p>
<img src="data/samples/routemap_contact.png" width="49%" alt="Route-map samples">
<img src="data/samples/floorplan_contact.png" width="49%" alt="Floor-plan samples">
</p>

## Validation evidence

Release set (`data/release/funnel.json`, seed 2026): **563 tasks generated, 480 kept (240 pairs)**. Rejected by gate:
G4 render audit 5, G6 twin validity 35, pair dropped because its twin failed 3; G1, G2, G3, G5 and G8 rejected none.
Generator retries are counted separately (dial target missed, no answer-flipping twin possible, layout does not fit).

`blindspot validate data/release` re-checks the shipped set in about 12 s: 480 image hashes, G1 to G3
re-solved from the stored scenes, the stored answers, and a 24-pair determinism resample (48 images
byte-identical). It PASSes.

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

**Mutation testing** (`scripts/mutate.py`, `results/mutation.json`): 30 single-line defects are
seeded one at a time into the solvers, the twin logic, the gates, the metrics and the parser; each
is run against the tests that cover it. Against the original 184-test suite the harness killed
**16 of the first 22** (`results/mutation_before.json`). The six survivors were real holes, so each got a test: the branch-label swap (the twin
looked edited but answered the same), a route line left with two stops, a floor-plan twin that
strands rooms, G6 ignoring a pixel-identical twin, G3 accepting an ambiguous branch, and G7's
`above_chance` flag. Eight more mutants then covered the v2 code (case traces, invariance probes, failure-mode
diagnostics). The 207-test suite now kills **30 of 30** in about 80 s, and CI runs the
harness on every push.

How this maps onto the official validation matrix (`harbor run -a nop` / `-a oracle`, reward 0.0 /
1.0): the blind adapter is our `nop` (0.4% twin accuracy), the oracle adapter is our `oracle`
(100%), `blindspot validate data/release` is the regression pass (480/480 in 12 s), G9 is the
harness sanity check, and the mutation run is the suite-integrity check. The table is in
[docs/TECHNICAL.md](docs/TECHNICAL.md) section 6.4.

Diversity (`data/release/diversity.json`): 240 of 240 base graphs are structurally unique (Weisfeiler-Lehman hash),
1 near-duplicate image pair at the perceptual-hash threshold, and all 36 family × question type × difficulty cells are
filled (10 to 16 tasks each).

## Quickstart

```bash
pip install .            # Python 3.10+; pure Python, no Graphviz, Blender or GPU needed
blindspot all --quick    # generate → validate → evaluate (oracle, random) → report, in about 30 seconds
python scripts/mutate.py # optional: 30 seeded bugs, the suite must kill all of them (about 80 s)
```

With Docker:

```bash
docker build -t blindspot .
docker run --rm -v "$PWD/out:/app/out" blindspot      # writes out/report.html
docker run --rm blindspot python scripts/mutate.py    # same mutation run inside the image
```

Evaluate real models:

```bash
blindspot eval data/release --model ollama:gemma3:4b --model blind:ollama:gemma3:4b   # local, needs Ollama
GEMINI_API_KEY=... blindspot eval data/release --model gemini:gemini-3.5-flash-lite --sample 120 --max-calls 130
blindspot report data/release data/sweeps/* --out results/report.html
```

Other commands: `blindspot generate`, `validate`, `samples`. Run `blindspot <command> --help` for options.
Model calls are cached by (model, image hash, prompt hash), so reruns are free and runs can resume.

Exact library versions used to produce the released images are in `requirements-lock.txt` (byte-identical
rendering is only guaranteed with the same matplotlib and font versions).

## Repository

| Path | Contents |
|---|---|
| `blindspot/` | generator (scenes, solvers, renderer, twins, gates), evaluator (adapters, parser, metrics), report, CLI |
| `data/release/` | 480 tasks: `tasks.jsonl` (with answers), `public_tasks.jsonl` (what a model sees), `img/`, funnel, rejected tasks, diversity |
| `data/sweeps/` | 9 one-dial sweep sets |
| `results/` | model responses, `summary.json` per set, `FINDINGS.md`, `report.html` |
| `docs/TECHNICAL.md` | design decisions, gates, metrics, assumptions, known limits, declared models and tools |
| `docs/DATASET.md` | task record format |
| `tests/` | unit and end-to-end tests (`pytest -q`) |
| `scripts/mutate.py` | mutation harness: seeds 30 defects, reports the kill rate (`results/mutation.json`) |

## Models and tools

Evaluated: `gemma3:4b` (Ollama, local), Gemini Flash-Lite models (Google AI Studio API, small capped run), plus the
oracle, random and text-only baselines. Libraries: networkx, matplotlib, numpy, pillow, scikit-image, imagehash,
scipy, google-genai, requests, pytest. The code was written with Claude Code (Anthropic) as an AI coding assistant.

## Licence

Code: MIT. Generated data in `data/` and `results/`: CC BY 4.0.

Team PANGnovates, Innodata AI Hackathon 2026.
