# Blindspot dataset format

A Blindspot task set is a directory written by `blindspot generate` (or `blindspot all`). It is
built by `blindspot/generate.py:build_set`. The record format follows `docs/CONTRACT.md` and
`blindspot/schema.py`. Each task is one PNG plus one JSON record. Tasks come in twin pairs: a base
task and a twin with one minimal edit that changes the answer.

## 1. Files in a set directory

```
data/<set>/
  tasks.jsonl          full records, including answer, gates, params (one JSON object per line)
  public_tasks.jsonl   the same tasks without answer, gates, answer_alts and params
  rejected.jsonl       every base or twin candidate that failed a gate, with rejected_by + reason
  scenes.jsonl         {"id": <task id>, "scene": <symbolic scene>} for every kept task
  funnel.json          rejection funnel and retry counters for this build
  diversity.json       WL-hash uniqueness, perceptual-hash near-duplicates, coverage matrix
  img/<id>.png         one image per kept task (base and twin)
  img/rejected/*.png   up to 40 renders of rejected candidates, for inspection
```

All paths inside records are relative to the set directory. Lines are written with sorted keys,
UTF-8 and `\n` line endings.

Evaluation output goes to a separate results tree (see `docs/TECHNICAL.md` section 8.4):

```
results/<set>/<adapter-slug>/responses.jsonl   {"id","model","reply","parsed","correct","latency_s","cached","prompt_version"[,"error"]}
results/<set>/<adapter-slug>/run.json          run statistics
results/<set>/summary.json                     all metrics for every adapter run on the set
results/cache/<key>.json                       cached model replies
```

## 2. Task record (`tasks.jsonl`)

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Task id. `<FC\|RM\|FP>-<3-digit master seed mod 1000><4-digit counter>`, plus `-T` for the twin. FC = flowchart, RM = route map, FP = floor plan |
| `family` | string | `flowchart`, `routemap` or `floorplan` |
| `qtype` | string | Question type. flowchart: `next_step`, `reachability`, `shortest_path`, `in_degree`, `loop_member`, and in v2 sets `case_trace` (multi-step SOP route; built only with `--qtypes case_trace`); routemap: `stops_between`, `min_interchanges`, `line_membership`, `interchange`; floorplan: `door_path`, `adjacency`, `direction` |
| `seed` | int | Pair seed. The pair is a pure function of this seed, the requested dials, the qtype and the style |
| `dials` | object | Difficulty dials of the drawn scene (below). Twins copy the base's dials |
| `image` | string | `img/<id>.png` |
| `question` | string | Full question text, ending with "End your reply with a line of the form 'ANSWER: <answer>'." |
| `answer` | string | Ground truth from the primary solver, agreed by the independent solver. int -> `"7"`, yesno -> `"yes"`/`"no"`, set -> labels joined by `\|` and sorted case-insensitively |
| `answer_type` | string | `label`, `int`, `yesno` or `set` |
| `choices` | list of strings | Valid labels, used by the parser to map a reply onto a canonical label and by the random baseline. Flowchart: all node labels (for `loop_member` and `case_trace`, the offered options). Route map: all station names (for `line_membership`, the line names). Floor plan: all room names |
| `twin_of` | string or null | On a twin: the base id. On a base: null |
| `twin` | string or null | On a base: the twin id. On a twin: null |
| `edit` | string | The edit that turns the base into the twin, e.g. `reverse_edge(e7)`, `retarget_edge(e3->n9)`, `swap_branch_labels(n4)`, `remove_station(s5)`, `move_station(s0<->s1)`, `remove_door(d2)`, `add_door(r1-r4)`, `rotate_north(0->90)`, `swap_room_labels(r2<->r5)`. Same value on both members |
| `pair_id` | string | Shared by a base and its twin (equals the base id) |
| `prior_answer` | string or null | Only for flowchart `next_step` questions on a decision in adversarial label mode: the commonsense answer, which the drawing contradicts. Otherwise null |
| `sweep` | object or null | For sweep sets: `{"dial": <name>, "value": <level>}`. Null in core sets |
| `gates` | object | Gate results: `G1` to `G6` true for kept tasks; `G7` null, `"leaky"` or `"clean"` (after a blind-control run); `G8` true if the pair was in the determinism sample, else null |
| `sha256` | string | sha256 of the PNG bytes |
| `spec` | object | Everything needed to regenerate the pair: `family`, `seed`, `qtype`, `req` (the requested dials), `style` |
| `params` | object | Question parameters as scene ids, e.g. `{"src": "n1", "dst": "n2"}` or `{"line": "Red", "src": "s5", "dst": "s1"}`; for `case_trace`, `{"facts": {decision id: "Yes"\|"No"}, "fact_order": [...], "options": [...]}`. Used by `blindspot validate` to re-run the solvers |
| `variant` | object (invariance sets only) | `{"kind": restyle\|relayout\|scan\|scan0..scan4, "of": <source task id>, "detail": <what was redrawn>}`. Question and answer are the source task's. `of` is dropped from `public_tasks.jsonl` |
| `answer_alts` | list (optional) | Extra accepted answers. Reserved: the parser honours it, the generator does not write it at present |

### Dials by family

| Family | Keys in `dials` |
|---|---|
| flowchart | `nodes`, `decisions`, `crossings` (measured on the base drawing), `loops`, `layout` (TB/LR), `labels` (neutral/natural/adversarial), `style` |
| routemap | `lines`, `stations` (per line), `interchanges`, `shape` (straight/curved), `style` |
| floorplan | `grid`, `rooms`, `doors` (sparse/medium/dense), `north` (0/90/180/270), `names` (distinct/similar), `style` |

`style` is one of `clean`, `dark`, `sketch`. Levels are listed in `docs/TECHNICAL.md` section 3.

### Example (flowchart base task, shortened)

```json
{"id": "FC-0000002", "family": "flowchart", "qtype": "reachability", "seed": 857010269,
 "dials": {"nodes": 6, "decisions": 2, "crossings": 2, "loops": 1, "layout": "TB",
           "labels": "adversarial", "style": "dark"},
 "image": "img/FC-0000002.png",
 "question": "In this flowchart, following the arrows only in their direction, can you get from \"Address valid?\" to \"Generate label\"? Answer yes or no. End your reply with a line of the form 'ANSWER: <answer>'.",
 "answer": "yes", "answer_type": "yesno",
 "choices": ["Address valid?", "Ask for address", "Credit limit OK?", "End", "Generate label", "Start"],
 "twin_of": null, "twin": "FC-0000002-T", "edit": "delete_edge(e1)", "pair_id": "FC-0000002",
 "prior_answer": null, "sweep": null,
 "gates": {"G1": true, "G2": true, "G3": true, "G4": true, "G5": true, "G6": true, "G7": null, "G8": null},
 "sha256": "25837b85...", "spec": {"family": "flowchart", "seed": 857010269, "qtype": "reachability",
 "req": {"nodes": 6, "decisions": 2, "loops": 1, "crossings": 2, "layout": "TB", "labels": "adversarial"},
 "style": "dark"}, "params": {"src": "n1", "dst": "n2"}}
```

Its twin `FC-0000002-T` has the same question and the image without arrow `e1`. Its answer is
`"no"`.

## 3. `public_tasks.jsonl`

Same tasks, same order, with these fields removed:

- `answer`, `gates`, `answer_alts` (`schema.PRIVATE_FIELDS`, as in `docs/CONTRACT.md`)
- `params` (scene ids, removed by `generate._strip`)

It is meant for handing tasks to a model or to another harness without the answers. It still
contains `spec` (seed and requested dials), `edit`, `choices` and `prior_answer`. Two consequences:

- Anyone with this code can regenerate the answer from `spec`. The file is not a secure held-out
  set. For a blind benchmark, publish images and questions only, or drop `spec`, `seed`, `edit`
  and `prior_answer` too.
- `prior_answer` is a known-wrong answer for the drawn diagram. Do not show record metadata to the
  model under test. The Blindspot evaluator sends only the prompt and the image.

## 4. `rejected.jsonl`

Same record shape as `tasks.jsonl` (with `params`), plus:

| Field | Meaning |
|---|---|
| `rejected_by` | `G1` to `G6`, `G8`, or `PAIR` (base passed, but no twin candidate passed) |
| `reason` | Short human-readable reason from the gate, e.g. `"nodes n3 and n7 overlap"`, `"pixel diff (..) outside edited region (..)"` |
| `image` | `img/rejected/<id>.png` (or `<id>_try<k>.png` for twin candidates) if the render was saved, else null |

Gates after the failing one are absent from `gates`.

## 5. `scenes.jsonl`

One line per kept task: `{"id": ..., "scene": {...}}`. The scene is the symbolic source of truth:

- flowchart: `nodes` (`id`, `kind` start/end/step/decision, `label`), `edges` (`id`, `src`,
  `dst`, `label` Yes/No/null, `back`), `layout`, `labels`, `domain`, `prior`
- routemap: `stations` (`id`, `label`, grid `gx`, `gy`), `lines` (`name`, `color`, ordered
  `stops`), `shape`, `grid`
- floorplan: `rooms` (`id`, `label`, cell rectangle `r0`, `c0`, `r1`, `c1`), `doors` (`id`, `a`,
  `b`, wall segment `seg`), `rows`, `cols`, `north`, `names`

## 6. `funnel.json` and `diversity.json`

`funnel.json`: `generated`, `kept`, `pairs_kept`, `rejected_by` (per gate), `retries`
(`graph_infeasible`, `layout_does_not_fit`, `crossings_off_target`, `no_answer_flipping_twin`,
`duplicate_graph`), `g8_checked_pairs`, `seconds`, `seed`, `family`, `sweep`. After a G7 run it
also has `leaky` and `g7` (`model`, `checked`, `leaky`, `tries`).

`diversity.json`: `tasks`, `wl_base_graphs`, `wl_unique_graphs`, `wl_unique_fraction`,
`phash_bits` (256), `phash_near_dup_threshold` (8), `phash_near_duplicate_pairs`,
`phash_near_duplicates` (up to 50 listed), `coverage` (`family|qtype|difficulty` -> count).

## 7. Licence

Suggested licence for the generated data (images, task records, scenes): **CC-BY-4.0**. The data
is synthetic. It contains no personal data and no third-party images. Station, room and process
names are generated from word lists in this repository.

## 8. Sets shipped in this repository

| Set | What | Tasks | In git |
|---|---|---:|---|
| `data/release` | v1 core set, all three families, seed 2026 | 480 (240 pairs) | yes |
| `data/sweeps/sweep_<family>_<dial>` | v1 one-dial sweeps (9 dials) | 56-110 each | yes |
| `data/sop` | v2 SOP case traces, flowcharts, seed 2026 | 160 (80 pairs) | yes |
| `data/sweeps/sweep_sop_decisions` | v2 case traces at 2-6 decisions | 80 (40 pairs) | yes |
| `data/invariance` | v2 redrawn variants (restyle, relayout, scan) of 120 release pairs | 594 | no: rebuild with `blindspot invariance data/release --out data/invariance --pairs 120 --seed 2026` |
| `data/sweeps/sweep_scan_severity` | v2 scan levels 0-4 of 24 release pairs | 240 | no: rebuild with `blindspot invariance data/release --out data/sweeps/sweep_scan_severity --pairs 24 --kinds scan0,scan1,scan2,scan3,scan4 --seed 2026` |

The two v2 variant sets are derived entirely from `data/release` and are rebuilt pixel-identically
(the command checks a sample and `blindspot validate` re-checks it); their model responses and
summaries are committed under `results/`.
