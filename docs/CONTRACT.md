# Blindspot internal contract (frozen 2026-12-05 01:30)

Two workstreams build against this file in parallel. Change it only by agreement (orchestrator).

## Package layout

```
blindspot/
  __init__.py
  schema.py            # Task dataclass + jsonl io  (OWNER: core; eval imports it read-only)
  scenes/              # OWNER: core   flowchart.py, routemap.py
  solve/               # OWNER: core   primary.py (networkx), independent.py (no networkx)
  render/              # OWNER: core   layout.py, draw.py, styles.py
  questions/           # OWNER: core
  twins.py             # OWNER: core
  gates/               # OWNER: core   (g7 blind-control gate calls eval adapters)
  generate.py          # OWNER: core   build a task set on disk
  eval/                # OWNER: eval   adapters/, parser.py, runner.py, metrics.py, cache.py
  report/              # OWNER: eval   build.py -> report.html
  cli.py               # OWNER: orchestrator (thin argparse dispatcher; workstreams expose functions)
tests/                 # tests/core_*.py and tests/eval_*.py by owner
```

## On-disk task set

A task set is a directory, e.g. `data/quick/`:

```
data/<set>/
  tasks.jsonl          # full records (with answer + gates)
  public_tasks.jsonl   # same records minus "answer", "gates", "answer_alts"
  rejected.jsonl       # records that failed a gate, with "rejected_by" and "reason"
  funnel.json          # {"generated": n, "rejected_by": {"G1": k, ...}, "kept": m}
  img/<id>.png
```

## Task record (one JSON object per line)

```json
{"id":"FC-000123","family":"flowchart","qtype":"next_step","seed":123,
 "dials":{"nodes":14,"decisions":3,"crossings":4,"loops":1,"labels":"adversarial","style":"clean"},
 "image":"img/FC-000123.png",
 "question":"... End your reply with a line of the form 'ANSWER: <answer>'.",
 "answer":"Manual review",
 "answer_type":"label",          // one of: label | int | yesno | set
 "choices":null,                 // optional list of valid labels (all node labels) for parser normalisation
 "twin_of":null, "twin":"FC-000123-T", "edit":"reverse_edge(e7)",
 "pair_id":"FC-000123",          // shared by a task and its twin
 "prior_answer":null,            // adversarial-label tasks: the commonsense answer, else null
 "sweep":null,                   // e.g. {"dial":"nodes","value":14} for sweep sets
 "gates":{"G1":true,"G2":true,"G3":true,"G4":true,"G5":true,"G6":true,"G7":"clean","G8":true},
 "sha256":"<sha256 of the png>"}
```

- `answer` is always a string. int -> "7"; yesno -> "yes"/"no"; set -> labels joined by "|" sorted case-insensitively.
- Image paths are relative to the set directory.

## Adapter interface (eval/adapters)

```python
class Adapter:
    name: str                      # e.g. "ollama:gemma3:4b", "gemini:gemini-2.5-flash-lite", "oracle", "random", "blind:<model>"
    def answer(self, task: dict, image_path: str | None, prompt: str) -> str: ...
```
`image_path=None` means text-only (blind control). Oracle/random get the full task dict (oracle reads `answer`, random reads `answer_type`/`choices`).

## Parser

`eval.parser.parse(reply: str, task: dict) -> str | None` — last `ANSWER:` line; normalise per `answer_type`; None = unparseable.
`eval.parser.is_correct(parsed, task) -> bool`.

## Results on disk

```
results/<set>/<adapter-slug>/responses.jsonl   # {"id","model","reply","parsed","correct","latency_s","cached"}
results/<set>/summary.json                       # metrics for every adapter run on that set
results/cache/<sha>.json                         # key = sha256(model + task sha256 + prompt sha)
```

## Ground rules
- Never invent numbers. Every number in docs comes from summary.json / funnel.json.
- Deterministic: same seed + dials => byte-identical PNG (fix matplotlib metadata, Agg backend, fixed DPI, fixed fonts: DejaVu Sans which ships with matplotlib).
- Python 3.12, pure-Python deps from pyproject. No Graphviz, Blender or Docker requirement at runtime.
