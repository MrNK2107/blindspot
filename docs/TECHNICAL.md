# Blindspot: technical explanation

This document describes what the code in this repository does. Every claim was taken from the
source in `blindspot/` and `tests/`. Where the code differs from the original plan, this document
follows the code, and section 13 lists what was planned but not built.

Contents

1. Problem and why structure-following matters
2. Architecture
3. Task families, question types, answer types and dials
4. Correct-by-construction answers
5. Counterfactual twins
6. Validation gates G1 to G9
7. Determinism
8. Evaluation protocol and metrics
9. Diversity evidence
10. Reproducing
11. Models and tools declared
12. Assumptions
13. Known limits, what was not built, future work
14. v2 probes: SOP case traces, invariance, failure modes, scan severity

---

## 1. Problem and why structure-following matters

Enterprises run on diagrams: process flowcharts (order-to-cash, loan approval, KYC, IT tickets,
hiring), transit and logistics maps, and building floor plans. Vision-language models are now
asked to read these diagrams in document pipelines, agents and assistants. Questions about a
diagram usually depend on its *structure*: which arrow leaves a decision on "No", whether one step
can be reached from another, how many line changes a trip needs, which room lies north of another
when the north arrow is rotated.

A model can often answer such questions without following the structure. It can rely on the label
text ("Payment OK?" is usually followed by "Ship order"), on typical diagram shapes, or on lucky
guesses. Plain accuracy on a fixed benchmark cannot separate "read the diagram" from "guessed what
diagrams like this usually say".

Blindspot is a task factory built to make that separation measurable:

- Each answer is computed from a symbolic scene graph by code, and a second, independent solver
  must agree (section 4).
- Each task has a twin: the same image with one minimal edit that changes the answer (section 5).
  A model that ignores the drawing gives the same answer to both.
- An *adversarial* label mode draws flowcharts that go against common sense, so the commonsense
  answer is wrong (section 3.1).
- Each difficulty dial can be swept on its own while the others stay fixed, which shows where
  accuracy breaks down (section 8.6).
- A blind control asks the same question without the image (G7), to find tasks that can be
  answered from the text alone.

---

## 2. Architecture

```
                      blindspot/cli.py  (generate | validate | eval | report | samples | all)
                               |
          +--------------------+-------------------------------+
          |                                                    |
   blindspot/generate.py  (plan -> make_pair -> build_set)     blindspot/eval/
          |                                                    |
          |  per pair, per family:                             |  runner.py   cached, budgeted calls
          |  generate.make_fc_pair                             |  prompt.py   fixed template (v1)
          |  routemap_pipeline.make_rm_pair                    |  parser.py   last "ANSWER:" line
          |  floorplan_pipeline.make_fp_pair                   |  cache.py    results/cache/<key>.json
          |                                                    |  adapters/   oracle, random, ollama,
          v                                                    |              gemini, openai_compat, blind
   scenes/{flowchart,routemap,floorplan}.py  symbolic scene    |  g7.py       blind control
          |                                                    |  metrics.py  summary.json
          v                                                    |
   questions/{flowchart,routemap,floorplan}.py  qtype + params |
          |                                                    v
          v                                             report/build.py -> report.html
   solve/primary.py (networkx)  +  solve/independent.py (no networkx)
          |
          v
   twins.py  (edit operators, answer must flip)
          |
          v
   render/  layout.py (flowchart layered layout, exact crossings)
            draw.py (flowchart), routemap.py, floorplan.py, styles.py, text.py, geom.py
          |
          v
   gates/__init__.py  G1 G2 G3 (scene)  G4 G5 (render)  G6 (twin)  G8 (regenerate)
          |
          v
   data/<set>/ tasks.jsonl  public_tasks.jsonl  rejected.jsonl  scenes.jsonl
               funnel.json  diversity.json  img/*.png  img/rejected/*.png
```

Data flow for one pair:

1. `generate.plan()` turns (family, number of pairs, seed) into a deterministic list of pair
   specs: (family, pair seed, requested dials, question type, style, sweep).
2. The family pipeline draws a symbolic scene from the pair seed, lays it out, samples question
   parameters and searches for an edit that flips the answer.
3. The base task passes G1 to G3 on the scene, is rendered, then passes G4 and G5 on the render.
4. Twin candidates are rendered on the same layout and must pass G1 to G6.
5. `build_set()` keeps the pair, drops structural duplicates, replaces failed pairs, runs G8 on a
   sample and writes the set to disk.

The evaluator only reads the files on disk. It does not import the generator.

---

## 3. Task families, question types, answer types and dials

Answer types (from `blindspot/schema.py`): `label`, `int`, `yesno`, `set`. Answers are always
stored as strings. A `set` answer is the labels joined by `|`, sorted case-insensitively.

Every question ends with the suffix
`End your reply with a line of the form 'ANSWER: <answer>'.`

### 3.1 Process flowcharts (`scenes/flowchart.py`, `questions/flowchart.py`)

Scenes are built block by block, like real process maps: a Start -> step -> End spine is grown by
if/else blocks, skips, early exits (a second End node), loop-backs and plain steps. Steps are
rectangles, decisions are diamonds with Yes/No arrows, Start and End are ellipses.

| Question type | Template (shortened) | Answer type |
|---|---|---|
| `next_step` | start at decision "X"; if the answer is "Yes"/"No", which step comes next? (or: which step comes directly after "X"?) | label |
| `reachability` | following arrows in their direction, can you get from "A" to "B"? | yesno |
| `shortest_path` | fewest number of arrows from "A" to "B" (only pairs with distance >= 2) | int |
| `in_degree` | how many arrowheads point into "X"? (merge points asked about more often) | int |
| `loop_member` | exactly one of these four steps can be visited more than once; which? | label |

Dials and their levels (`generate.py`):

| Dial | Core levels (`FC_LEVELS`) | Sweep levels (`FC_SWEEP_LEVELS`) | Recorded value |
|---|---|---|---|
| `nodes` | 6, 8, 10, 12, 14, 16, 18, 20, 24, 28 (the hard bucket also draws 22) | 6, 10, 14, 18, 22, 26, 30 | node count of the scene |
| `decisions` | 0 to 6 | 0 to 6 | decision nodes in the scene |
| `crossings` | target 0, 2, 4, 7 (core draws depend on size) | 0, 2, 4, 7, 10 | crossings measured on the final drawing |
| `loops` | 0 to 3 | 0 to 3 | requested loop-backs |
| `layout` | TB, LR | TB, LR | top-to-bottom or left-to-right |
| `labels` | neutral, natural, adversarial | same | label mode |
| `style` | clean, dark, sketch | same | render style |

Label modes:

- `neutral`: "Step 7", "Check C?", "Exit".
- `natural`: one of five enterprise vocabularies in `scenes/vocab.py` (order_to_cash,
  loan_approval, kyc, it_ticket, hiring). Each decision has a commonsense Yes outcome and No
  outcome ("Payment OK?" -> "Ship order" / "Retry payment"), and the drawing follows it.
- `adversarial`: the same vocabulary, but the two outcomes are drawn on the opposite branches.
  The commonsense target is stored in the scene's `prior` map. For `next_step` questions on such a
  decision, the record's `prior_answer` holds the commonsense label, which is wrong for the drawing.

Crossings: the dial is a target. `render/layout.py` builds a layered (Sugiyama-style) layout,
generates up to 40 node orderings (a barycentre-minimised order plus perturbed copies with more
adjacent swaps for higher targets), and keeps the one whose crossing count is closest to the
target. The recorded count is measured geometrically on the final routed polylines
(`layout.measure_crossings`). A scene is retried if the measured count falls outside the target
band (`CROSS_BAND`: 0 -> 0, 2 -> 1..3, 4 -> 3..5, 7 -> 6..8, 10 -> 9..12).

Core sampling (`sample_fc_req`): nodes come from the difficulty bucket (easy 6/8/10, medium
12 to 18, hard 20/22/24/28); decisions are capped at max(1, (nodes - 3) // 2); `loop_member` forces at
least one decision and one loop; `adversarial` forces at least two decisions; LR layout is used
with probability 0.4, and only for 10 nodes or fewer; the crossings target is drawn from {0, 2}
below 10 nodes, {0, 2, 4} below 16 and {0, 2, 4, 7} above.

Sweeps hold the other dials at `FC_FIXED` (nodes 12, decisions 3, loops 1, TB, natural). The
crossings sweep overrides this with nodes 20, decisions 4, loops 1, because higher crossing
counts cannot be reached on 12 nodes.

### 3.2 Metro-style route maps (`scenes/routemap.py`, `questions/routemap.py`, `routemap_pipeline.py`)

Lines run on an integer grid in octilinear steps (horizontal, vertical, 45 degrees). Every grid
point a line passes is a station of that line, so two lines can only meet at a shared station (an
interchange). Crossings between stations and shared segments are rejected. Interchanges are drawn
as rings, plain stations as dots in the line colour. Station names are synthetic compounds
("Banyan Chowk", "Tech Park"); line names are colours (Red, Blue, Green, Orange, Purple, Pink).

| Question type | Template (shortened) | Answer type |
|---|---|---|
| `stops_between` | ride the Blue line from "A" to "B"; how many stops (count B, not A)? | int |
| `min_interchanges` | fewest line changes from "A" to "B" (0 if none) | int |
| `line_membership` | which lines stop at "C"? list colour names separated by "\|" | set |
| `interchange` | which station is the interchange between the Red and Green lines? | label |

| Dial | Core levels (`LEVELS`) | Sweep levels | Notes |
|---|---|---|---|
| `lines` | 2, 3, 4, 5, 6 | 2 to 6 | |
| `stations` | 4, 6, 8, 10, 12, 15 | same | stations per line |
| `interchanges` | 1, 2, 3, 4, 5, 6, 8 | 2, 3, 4, 5, 6 | at least lines - 1; at most lines(lines-1)/2 for straight lines |
| `shape` | straight, curved | same | curved = one 45 or 90 degree bend, drawn as a spline |
| `style` | clean, dark, sketch | same | |

Core sampling keeps lines x stations inside the difficulty band (easy 8 to 18, medium 19 to 30, hard
31 to 48) and caps stations at 8 when there are 5 or more lines. Sweeps hold the others at
lines 3, stations 8, interchanges 3, straight.

### 3.3 Floor plans (`scenes/floorplan.py`, `questions/floorplan.py`, `floorplan_pipeline.py`)

Rectangular rooms on a square cell grid (some cells merged into 1x2 or 2x1 rooms), doors on
shared walls, and a north arrow that is not always up. Doors always connect every room: a random
spanning tree of the wall-adjacency graph, plus extra doors by density.

| Question type | Template (shortened) | Answer type |
|---|---|---|
| `door_path` | fewest doors to pass through from "A" to "B" (only pairs with distance >= 2) | int |
| `adjacency` | exactly one room shares a wall with both "A" and "B"; which? | label |
| `direction` | the arrow marked "N" points north (it may not point up); which room lies directly north/south/east/west of "X", sharing that wall? | label |

| Dial | Core levels | Sweep levels | Notes |
|---|---|---|---|
| `grid` | 2, 3, 4, 5, 6 | 3, 4, 5, 6 | grid x grid cells; 2 is raised to 3 for `adjacency` |
| `doors` | sparse, medium, dense | same | extra-door probability 0, 0.3, 0.6 on top of the spanning tree |
| `north` | 0, 90, 180, 270 | same | core: a random rotation with probability 0.75, else 0 |
| `names` | distinct, similar | same | similar = "Lab 3", "Office 1" style names; core: 0.25 |
| `style` | clean, dark, sketch | same | |

Sweeps hold the others at grid 4, medium doors, north 0, distinct names.

### 3.4 Styles (`render/styles.py`)

Three styles: `clean` (white), `dark` (dark theme) and `sketch` (cream background, matplotlib
sketch parameters for a hand-drawn line). Style changes only the look. Node fill colours are kept
distinct from background, edge and text colours so that G5 can segment shapes by colour.

### 3.5 Difficulty buckets

Used for the coverage matrix and for the core sampling plan (`generate.difficulty`):

| Family | easy | medium | hard |
|---|---|---|---|
| flowchart (nodes) | <= 10 | 11 to 18 | > 18 |
| routemap (lines x stations) | <= 18 | 19 to 30 | > 30 |
| floorplan (grid) | <= 3 | 4 | >= 5 |

### 3.6 Task variation strategy

`generate.plan()` spreads a core set evenly:

- Families are weighted flowchart 2, routemap 1, floorplan 1 for `--family all`
  (`mix` = flowchart + routemap).
- Question types rotate round-robin within each family.
- Difficulty rotates easy, medium, hard for each round of question types.
- Styles rotate clean, dark, sketch.
- Each spec has its own seed, derived from the string `"{seed}:{family}:core:{k}"`.

Variation is structural, not cosmetic: each pair is a new random graph (or map, or plan), new
labels and a new question. Section 9 describes how this is measured.

---

## 4. Correct-by-construction answers

No answer is ever written by hand or produced by a model.

**Primary solver** (`solve/primary.py`, networkx):

| Question | Method |
|---|---|
| flowchart `next_step` | out-edges of the node, filtered by branch label; exactly one match required |
| flowchart `reachability` | `nx.has_path` |
| flowchart `shortest_path` | `nx.shortest_path_length` (unweighted) |
| flowchart `in_degree` | `DiGraph.in_degree` |
| flowchart `loop_member` | nodes in strongly connected components of size > 1, plus self-loops |
| routemap `stops_between` | index distance along the line's stop list |
| routemap `min_interchanges` | Dijkstra on a (station, line) state graph: riding costs 0, changing line costs 1 |
| routemap `line_membership` | lines whose stop list contains the station |
| routemap `interchange` | intersection of the two lines' stop sets; exactly one required |
| floorplan `door_path` | shortest path on the door graph |
| floorplan `adjacency` | common neighbours on the wall graph (rectangle-edge overlap test) |
| floorplan `direction` | compass direction mapped to an image side through the north rotation, then rooms across that wall |

**Independent solver** (`solve/independent.py`): hand-written, no networkx. It uses plain BFS for
distances and reachability, iterative DFS for "can this node reach itself", 0-1 BFS over
(station, line) states for interchanges, and a cell-grid method for floor plans (each cell knows its
room, and neighbours are found by stepping one cell). Floor-plan adjacency is computed from cells,
not from rectangle edges, so a bug in one geometric method is unlikely to be repeated in the other.

G2 rejects any task where the two solvers disagree. "Which" questions must have exactly one match
(G3).

---

## 5. Counterfactual twins

A twin is the same scene with one minimal edit that changes the answer to the same question. The
twin keeps the base layout: node, station and room positions do not move, and only the edited part
is redrawn. Twins have the id `<pair_id>-T`.

Edit operators (`twins.py`):

| Family | Operator | What changes in the image |
|---|---|---|
| flowchart | `reverse_edge(e)` | one unlabelled arrow points the other way (never into Start or out of End) |
| flowchart | `delete_edge(e)` | one arrow disappears (rejected if a node would be left isolated) |
| flowchart | `retarget_edge(e->n)` | one arrow ends at a different node; nearby targets are tried first, and the new route is drawn on the fixed layout |
| flowchart | `swap_branch_labels(d)` | the Yes and No labels of one decision trade places |
| routemap | `remove_station(s)` | a plain interior station (dot and name) disappears; the line is unchanged; stations named in the question are protected |
| routemap | `move_station(a<->b)` | the names of two stations trade places |
| floorplan | `remove_door(d)` | a door gap is closed (rejected if a room would become unreachable) |
| floorplan | `add_door(a-b)` | a free wall piece between two rooms gets a door |
| floorplan | `rotate_north(old->new)` | the north arrow turns to another of the four directions |
| floorplan | `swap_room_labels(a<->b)` | two room names trade places |

Search: for each candidate question parameter set, the pipeline tries the edits in a seeded order
and keeps those for which the primary solver's answer changes and stays defined. For floor plans,
the most natural edit type is tried first (doors for `door_path`, the arrow for `direction`, label
swaps for `adjacency`). For `loop_member`, the edit is chosen first, and then the four options are
picked so that exactly one option is on a cycle in the base and a different one in the twin.
Questions name objects by label. For label-moving edits, the question's object ids are mapped
through the labels (`rm_translate`, `fp_translate`), so the question text is the same for both
twins.

The edit string is stored in the `edit` field of both records. G6 (section 6) then checks that the
answer changed and that the pixel difference stays inside the edited region.

---

## 6. Validation gates G1 to G9

### 6.1 Gate table

| Gate | Checks | How | Where |
|---|---|---|---|
| G1 truth | The question has a defined answer on this scene | primary solver returns a value | `gates/__init__.py:g1_truth` |
| G2 independent re-solve | The answer is not a solver bug | primary and independent solver must return the same string | `gates/__init__.py:g2_independent` |
| G3 uniqueness | No ambiguity | all labels in the image distinct (case-insensitive); exactly one match for flowchart `next_step`/`loop_member`, floorplan `adjacency`/`direction`, routemap `interchange` | `gates/__init__.py:g3_unique` |
| G4 render audit (flowchart) | The drawing is readable and shows the graph | renderer records every bbox; font and edge-label size >= 12 px; nodes in frame and not overlapping; node text inside its shape; no edge passes through a non-endpoint node; arrowheads not hidden under nodes or overlapping each other; edge labels in frame, not overlapping nodes, other labels or other edges; no two edges drawn on top of each other (KD-tree run test) | `gates/__init__.py:g4_flowchart` |
| G4 render audit (route map) | same | font >= 12 px; stations in frame and not overlapping; every station labelled; a line never passes over a station it does not stop at; labels in frame, not overlapping each other, stations, lines or the legend | `gates/__init__.py:g4_routemap` |
| G4 render audit (floor plan) | same | font >= 12 px; north arrow in frame and clear of the plan; each room label fits inside its room and clears all doors; doors do not overlap; a layout that cannot fit raises `FPLayoutError`, which counts as G4 | `gates/__init__.py:g4_floorplan` |
| G5 pixel re-derivation (flowchart) | The pixels, not only the metadata, show the graph | for each node fill colour, count 4-connected pixel components (tolerance 10, area >= 150) and compare with the number of nodes of that kind | `gates/__init__.py:g5_flowchart` |
| G5 pixel re-derivation (route map) | same | find station discs by colour, then sample a ring around each disc and vote for its line colour or the interchange ring; per-line and interchange counts must equal the graph's | `gates/__init__.py:g5_routemap` |
| G5 pixel re-derivation (floor plan) | same | sample wall ink at the door position of every shared wall piece: a gap must appear exactly where the graph has a door; the north arrow's ink centroid must point to the scene's north | `gates/__init__.py:g5_floorplan` |
| G6 twin validity | The twin is a true minimal pair | answers differ; images have the same size and are not identical; the bbox of all changed pixels lies inside the edited region's bbox (union of the edited elements in both renders, inflated by 4 px). Flowchart: also rejected if the edited arrow cannot be routed on the fixed layout | `gates/__init__.py:g6_twin`, `diff_bbox`, `fc_edited_box`, `rm_edited_box`, `fp_edited_box`; routing in `twins.py:fc_twin_layout` |
| G7 blind control | The image is needed | the question alone (no image) goes to a text model; a correct answer marks the task `leaky`. Default one try at temperature 0; `tries=3, min_correct=2` gives the 2-of-3 rule. Does not remove tasks: it writes `gates.G7` = `leaky`/`clean` and a `leaky` count into `funnel.json` | `eval/g7.py:blind_control`, `cli.py:run_g7`; summary in `eval/metrics.py:summarise` |
| G8 determinism | The set is reproducible | a sample of kept pairs is regenerated from the stored `spec`; both PNG sha256 values and the full records (minus gates) must match (`blindspot validate` also accepts pixel-identical PNGs whose bytes differ across operating systems, see section 7). In `build_set`, 10% of pairs; failing pairs are dropped. `blindspot validate` repeats this on disk (default 10%, `all` uses 25%) | `generate.py:build_set`, `cli.py:validate_set` |
| G9 harness sanity | The scorer is fair | the oracle adapter (truth wrapped in chatty text with case, quote, markdown and separator noise) must score 100%; the random adapter's correct count must lie in the central 99% interval of the Poisson-binomial distribution of the per-task chance probabilities | `eval/adapters/baselines.py`, `eval/metrics.py:summarise` (`g9` block) |

`gates.G7` and `gates.G8` are `null` in a record until those checks run on it. Only the G8
sample gets `true`.

### 6.2 Gate order, rejection funnel and retries

Per pair (`generate.make_fc_pair`, `routemap_pipeline.make_rm_pair`,
`floorplan_pipeline.make_fp_pair`):

1. **Scene draw retries** do not count as rejections. They are counted in `funnel.json` under
   `retries`: `graph_infeasible` (the dial combination did not produce a valid graph),
   `layout_does_not_fit`, `crossings_off_target` (flowchart only), `no_answer_flipping_twin`. A
   pair gets up to 60 scene draws (flowchart), 25 (route map) or 30 (floor plan).
2. **Base task:** G1 -> G2 -> G3 on the scene, then render, then G4 -> G5. The first failure
   rejects the base. The pair is abandoned.
3. **Twin candidates:** up to 6 candidates that share the base question parameters are tried in
   order. Each runs G1 -> G2 -> G3 -> render -> G4 -> G5 -> G6. Each failing candidate is written
   to `rejected.jsonl` with its gate and reason. The first candidate that passes is kept.
4. If no candidate passes, the base is rejected with `rejected_by: "PAIR"`.

Per set (`generate.build_set`):

5. A kept pair whose base graph has the same Weisfeiler-Lehman hash as an already kept base is
   discarded (`retries.duplicate_graph`).
6. A failed or discarded pair is replaced by a new spec with a fresh seed, the same question
   type and the same difficulty bucket. The loop stops when the target number of pairs is kept,
   or after 3 x target attempts. In sweeps, the same dial level is retried with a fresh seed, up
   to 3 x the number of specs.
7. G8 runs on a 10% sample of kept pairs (at least one). Failing pairs are moved to
   `rejected.jsonl` as `G8`, and their images are deleted.

`funnel.json` records `generated` (every base and twin candidate that was built), `rejected_by`
per gate (G1 to G6, G8, PAIR), `kept`, `pairs_kept`, `retries`, `g8_checked_pairs`, `seconds`,
`seed`, `family` and `sweep`. Up to 40 rejected renders are saved under `img/rejected/` so that
rejections can be inspected. The report's "bad-task replay" section shows them.

`blindspot validate <dir>` re-checks a set on disk. For every task it checks that the image exists
and its sha256 matches, re-runs G1 to G3 on the stored scene, compares the stored answer with the
primary solver, and rejects records that mark any gate other than G7 as failed. It then regenerates
a sample of pairs (G8). The exit code is 1 if any kept task fails. A test
(`tests/eval_cli_test.py:test_validate_flags_tampered_image`) confirms that a tampered image is
caught.

### 6.3 Mutation testing (does the suite detect broken code?)

Passing tests show that the code does what the tests check; they do not show that the tests would
notice a bug. `scripts/mutate.py` answers that question directly. It copies the source tree to a
scratch directory, applies exactly one seeded defect, runs the test files that are supposed to
cover it, and records whether the suite failed (the mutant is *killed*) or stayed green (it
*survived*). A survivor is a bug that could ship unnoticed.

The 30 mutants are single-line defects of the kind a developer actually writes: reachability
answered backwards, `stops_between` off by one, `in_degree` answered with `out_degree`, a wall
test comparing the wrong edges, a free line change in the 0-1 BFS, a twin accepted although its
answer does not flip, a branch-label swap that does nothing, a floor-plan twin that strands rooms,
G6 ignoring a pixel-identical twin, G3 accepting an ambiguous branch, G4 accepting 6 px type, twin
accuracy credited when only one member of a pair is right, flip-blindness counted over every pair,
G7 always "above chance", a parser that accepts an empty `ANSWER:` line or several numbers, and, for the v2 code, a case
trace that ignores the facts or accepts a looping route (in either solver), case-trace options
built from the base only, a no-op mirror relayout, unseeded scan noise, missed-edit attribution
against the wrong answer, and invariance consistency measured as correctness instead of
stability.
Every mutant, its file and line, the tests it was run against and its result are in
`results/mutation.json` (table in `results/mutation.md`).

**Run against the original 184-test suite, the first 22 mutants were killed 16 of 22** (`results/mutation_before.json`). All
six survivors were real holes, so each got a test: the branch-label swap (the twin looked edited but
answered the same), a route line left with two stops, a floor-plan twin that strands rooms, G6
ignoring a pixel-identical twin, G3 accepting an ambiguous branch, and G7's `above_chance` flag.
Two seeded defects were also rewritten first, because an edit that does not change behaviour is an
equivalent mutant and proves nothing. The eight v2 mutants were added with the v2 code; two of them (`trace_allows_cycles`,
`inv_consistency_vs_truth`) survived the first CI run: the first was rewritten so its edit really changes behaviour, and
the second got a test that separates answer stability from correctness. The
232-test suite now kills all 30 in about 80 s:

```
python scripts/mutate.py --jobs 4 --min-kill-rate 1.0     # 30/30 killed (100%)
```

CI runs the same command as its own job, so a later test deletion that un-covers one of these
defects fails the build. Mutation testing needs no API key and no model.

### 6.4 How this maps onto the official validation matrix

The guide's validation matrix (`harbor run -a nop` / `-a oracle`, reward 0.0 / 1.0) is written for
Track 1 task packages. Blindspot is a Track 2 entry, so it cannot run Harbor, but it implements the
same two passes on its own artefacts and adds the gates that make the task set itself trustworthy.
Everything in the right-hand column is produced by `blindspot all --quick`, `blindspot validate
data/release` and `python scripts/mutate.py`, with no API key:

| Official check | Blindspot equivalent | Result on the release set |
|---|---|---|
| Baseline (`nop`): repository untouched, feature tests fail, reward 0.0 | blind adapter: the model gets the question text and no image (`--model blind:ollama:gemma3:4b`) | accuracy 15.8%, **twin accuracy 0.4%** (2 of 480 pairs) |
| Oracle: reference implementation applied, reward 1.0 | oracle adapter answers from the stored truth | accuracy 100%, **twin accuracy 100%** (G9 fails the run if not) |
| Regression tests must keep passing | every kept task must still pass G1 to G8 when re-validated from disk | 480/480 pass in 12 s (plus 48 regenerated images byte-identical) |
| Reward is a fraction of tests passed, nulled by a failure | exact answer match per task; a twin pair only scores when **both** members are right; unparseable replies are scored wrong and counted (1 of 480 for gemma3:4b) | twin accuracy is the headline metric |
| Engine sanity (the harness must not be trivially satisfiable) | G9: oracle must score 1.0 and random must land inside its chance interval | random 13.1% vs chance 14.9%, 63 correct inside [53, 90] |
| Mutation testing (strongly recommended) | `scripts/mutate.py` on the solvers, twins, gates, metrics and parser | 30/30 seeded defects killed |

---

## 7. Determinism

Same seed and dials give a byte-identical PNG and an identical record. How this is ensured:

- Every random choice uses a `random.Random` seeded from a string such as
  `"{seed}:{family}:core:{k}"`. String seeds are hashed with SHA-512 by Python, so they do not
  depend on `PYTHONHASHSEED`. Each pair is a pure function of (family, pair seed, requested
  dials, question type, style).
- Rendering uses matplotlib's Agg backend, a fixed DPI of 100, the DejaVu Sans font (shipped
  with matplotlib), `svg.hashsalt` fixed, and PNG metadata with `Software` removed
  (`render/draw.py:finish`).
- Records are written with sorted keys and `\n` line endings (`schema.write_jsonl`).
- Ids are assigned in plan order: `<FC|RM|FP>-<seed mod 1000, 3 digits><counter, 4 digits>`.

Evidence:

- G8 in every `build_set` run and in `blindspot validate` (section 6).
- `tests/core_test_determinism.py:test_cross_process_determinism` generates the same pairs in two
  subprocesses with `PYTHONHASHSEED=1` and `PYTHONHASHSEED=12345` and compares the sha256 values
  and answers.
- **Across operating systems.** The release set was generated on Windows and regenerated from the
  same seed inside the Linux Docker image (`python:3.12-slim`, versions from
  `requirements-lock.txt`). All 480 ids, questions and answers matched, and every image decoded to
  exactly the same pixels (0 differing pixels in 480 images). The PNG *bytes* differed, because the
  zlib/libpng builds that compress the pixels differ between the two platforms. G8 in
  `blindspot validate` therefore accepts an image if it is byte-identical or, failing that, decodes
  to identical pixels (size, mode and every value); any visible change still fails
  (`cli.py:_same_pixels`, `tests/eval_cli_test.py:test_validate_accepts_same_pixels_from_another_png_encoder`).
  `blindspot validate data/release` passes inside the Docker image.
- `tests/core_test_flowchart.py:test_render_is_byte_identical` and
  `tests/core_test_routemap.py:test_render_deterministic_and_gates_pass`.

Byte identity holds for the same library versions. `pyproject.toml` gives minimum versions, not
pins. A different matplotlib or freetype version may change pixels (section 13).

The evaluator is deterministic too: random and oracle replies are seeded per task from
sha256(task id, image sha), the `--sample` subset is seeded, and the bootstrap uses a fixed seed
(20261205). Model replies are kept in the cache, so a re-run reads the same replies.

---

## 8. Evaluation protocol and metrics

### 8.1 Prompt template

From `blindspot/eval/prompt.py` (`PROMPT_VERSION = "v1"`):

```
You are shown an image of a diagram. Answer the question about it using only what is drawn.

Question: {question}

Answer format: {hint}.
You may reason briefly first. The last line of your reply must be exactly: ANSWER: <answer>
```

`{hint}` depends on the answer type:

| answer_type | hint |
|---|---|
| int | a single integer, written with digits |
| yesno | yes or no |
| label | the exact label text as written in the image |
| set | the exact label texts, separated by ' \| ' |

The image is sent as a PNG next to this text. Blind runs send the same text with no image.

### 8.2 Parser rules (`eval/parser.py`)

- Take the text after the **last** `ANSWER:` marker in the reply. The marker is
  case-insensitive, may be wrapped in markdown (`**ANSWER:**`), may appear mid-line, and a
  full-width colon is accepted. An empty value after a marker is ignored.
- `int`: a bare integer, or exactly one number in the text, or exactly one number word from zero
  to twenty; "none" means 0; a non-integer decimal or a negative number is unparseable.
- `yesno`: the first word must be yes/y/true/yeah/yep/correct or no/n/false/nope/incorrect.
  Hedges such as "not sure" or "cannot tell" are unparseable.
- `label`: NFKC normalisation, curly quotes and dashes unified, whitespace collapsed,
  surrounding quotes, markdown and punctuation stripped, case-folded; then mapped onto the task's
  `choices` if one matches.
- `set`: split on `|`, `,`, `;`, and on "and"/"&" unless the piece is itself a choice; compared
  as a set.
- An unparseable reply (`None`) is scored as wrong and counted separately (`unparseable`).
- `is_correct` compares the parsed value with `answer` (and any `answer_alts`) in canonical form.

### 8.3 Adapters (`eval/adapters/`)

| Spec | Adapter | Notes |
|---|---|---|
| `oracle` | `OracleAdapter` | gets the full task including `answer`; replies with chatty text and surface noise the parser must undo; not cached |
| `random` | `RandomAdapter` | uniform guess over `choices`, yes/no, a non-empty random subset (sets) or an integer range; seeded per task; not cached |
| `ollama:<model>` | `OllamaAdapter` | `POST /api/chat`, temperature 0, seed 0, `num_ctx` 4096, `keep_alive` "5m", 300 s timeout, 2 retries on network errors, 5xx and 429 |
| `gemini:<model>` | `GeminiAdapter` | google-genai SDK, temperature 0; key from `GEMINI_API_KEY` or a file named by `BLINDSPOT_GEMINI_KEY_FILE` (never logged); minimum interval between calls set by `BLINDSPOT_GEMINI_RPM` (default 10 per minute); 5 retries with exponential backoff on 429/RESOURCE_EXHAUSTED/5xx, honouring a server-suggested retry delay |
| `openai_compat:<model>` | `OpenAICompatAdapter` | any chat-completions endpoint (`BLINDSPOT_OPENAI_BASE_URL`, `BLINDSPOT_OPENAI_API_KEY`); image as a data URL; temperature 0 |
| `blind:<spec>` | `BlindAdapter` | wraps any adapter and withholds the image; `blind:<model>` with no known prefix means Ollama |

Real models receive only the prompt and the image. The runner passes them the public view of the
task (no `answer`, `gates` or `answer_alts`).

### 8.4 Runner, caching and budget flags (`eval/runner.py`, `eval/cache.py`)

- Tasks are ordered so that twins are adjacent; `--limit N` never splits a pair.
- Cache key: `sha256(model name + "\n" + image sha256 + "\n" + prompt sha)`, where prompt sha is
  `sha256("v1\n" + rendered prompt)`. Entries live in `results/cache/<key>.json` and are
  written atomically. A re-run costs no calls. Changing the template, the image or the model gives
  a new key.
- `--max-calls N`: hard budget of uncached calls per adapter. When it is reached, the run stops
  cleanly and records `stopped_by_budget`.
- `--sample N`: deterministic subset of at most N tasks. Whole pairs are kept, and the budget is
  split over strata (sweep level, else family/qtype) so every breakdown keeps some tasks.
- After 5 consecutive adapter errors the run aborts and records `aborted`.
- Output: `results/<set>/<adapter-slug>/responses.jsonl` (`id`, `model`, `reply`, `parsed`,
  `correct`, `latency_s`, `cached`, `prompt_version`, and `error` if any), `run.json`, `run.log`;
  `results/<set>/summary.json` from `metrics.summarise`.

### 8.5 Baselines

- **oracle**: proves that the parser and scorer accept every correct answer (G9: must be 100%).
- **random**: proves that the scorer does not give free points (G9: must be at chance). The
  per-task chance probability (`baselines.chance_prob`) is 0.5 for yes/no; 1/|support| for
  integers, where the support is 0..max(size dial: nodes, stations or rooms) clamped to [5, 30];
  1/|choices| for labels; 1/(2^k - 1) for a set over k lines.
- **blind** (`blind:<model>`): the same model without the image, for G7 and the blind gap.

### 8.6 Metrics (`eval/metrics.py`)

All proportions carry a Wilson 95% interval.

| Metric | Exact definition |
|---|---|
| Accuracy | correct / answered tasks; also by family, family/qtype, difficulty, style and label mode |
| **Twin accuracy** (headline, leaderboard order) | pairs where both the base and the twin are correct / pairs where both were answered |
| Flip-blindness | among pairs whose two truths differ, the pairs where both parsed answers exist and are equal. Rate = flip-blind pairs / pairs with different truths. By G6 every kept pair has different truths |
| Blind gap | for model X and `blind:X` on the same tasks: (correct with image - correct without image) / common tasks |
| G7 leaky bucket | tasks the blind model answers correctly. Reported: count, rate, ids, chance accuracy, the central 95% Poisson-binomial interval of the chance count, and `above_chance` = leaky count above that interval |
| Breaking point | for each numeric sweep dial: a logistic fit P(correct) = sigmoid(a + b x) by maximum likelihood (standardised x, L-BFGS-B, small ridge 1e-3 x n). x50 = -a/b, reported only if it lies inside the tested range. Otherwise the status is `above_50_throughout` or `below_50_throughout`, with no invented crossing. 95% CI: 2.5th and 97.5th percentiles of x50 over 1000 bootstrap resamples (seed 20261205) that cross inside the range. A CI is given only when the point estimate crosses and at least 20 resamples cross. `boot_cross_frac` says how many did. Per-level accuracy with Wilson CIs is always reported |
| Halving point | dial value where the fitted accuracy falls to half its fitted value at the lowest tested level. Defined only for a negative slope and inside the range. Bootstrap CI as above (`x_half`, `x_half_ci95`). This is useful when a model starts below 50% and so never "crosses" |
| Prior capture | over tasks with a `prior_answer` that differs from the drawn truth (flowchart adversarial `next_step`): share whose parsed answer equals the commonsense label. Tasks where prior equals truth (possible for some twins) are excluded and counted |
| Chance accuracy | mean per-task chance probability of the set |
| Unparseable, errors, cached, median latency | per adapter |

Baselines are not fitted for breaking points. Categorical sweeps (labels, layout, shape, doors,
names) are not fitted. Their effect shows in the per-level breakdowns.

### Results

Every number below is read from a `summary.json` file; [results/FINDINGS.md](../results/FINDINGS.md)
gives the exact field for each one, and `results/report.html` shows all of them with charts.

| Model (release set) | Twin accuracy (95% CI) | Accuracy (95% CI) | Flip-blind | Tasks |
|---|---|---|---:|---:|
| gemini-3.1-flash-lite | 64.4% (51.7-75.4) | 79.0% (70.8-85.4) | 20.3% | 119 (sample) |
| gemini-3.5-flash-lite | 63.3% (50.7-74.4) | 75.8% (67.5-82.6) | 18.3% | 120 (sample) |
| gemma3:4b | 8.8% (5.8-13.0) | 32.3% | 60.8% | 480 |
| random | 4.6% | 13.1% | 11.7% | 480 |
| gemma3:4b, no image (G7) | 0.4% | 15.8% | 92.9% | 480 |

- Twin accuracy is well below plain accuracy for every model: by 23.5 points for gemma3:4b, 12.5
  for gemini-3.5-flash-lite and 14.6 for gemini-3.1-flash-lite.
- gemma3:4b gives the same answer to both twins in 61% of pairs, and its blind gap is +16.5 points
  (32.3% with the image, 15.8% without, chance 14.9%).
- On adversarial-label tasks gemma3:4b gives the commonsense answer in 10 of 17 (59%).
- Breaking points: gemma3:4b is below 50% throughout 7 of the 9 swept dials. It crosses 50% on
  floor-plan grid size (3.48, CI 3.04-4.83) and flowchart decisions (1.68, CI 0.17-3.20).
  gemini-3.5-flash-lite stays above 50% across 6-30 flowchart nodes (60-task sample).
- The weakest question types for all three models are structure-following ones: flowchart shortest
  path, route-map interchange or line membership, and floor-plan door path.

---

## 9. Diversity evidence

`generate.diversity()` writes `diversity.json` for every set:

- **Structural uniqueness:** Weisfeiler-Lehman graph hash (networkx, 3 iterations) of every base
  scene. Flowcharts are hashed with node kinds and edge labels; route maps with line names on
  edges; floor plans with room sizes, door and wall edges, and the north rotation.
  `wl_unique_fraction` = unique hashes / base scenes. `build_set` already discards a pair whose
  base graph repeats a kept hash, so this fraction is 1.0 by construction. The test
  `core_test_determinism.py:test_build_set_records_g8_and_diversity` asserts it.
- **Visual uniqueness:** 256-bit perceptual hash (`imagehash.phash`, hash size 16) of every image.
  Pairs within Hamming distance 8 are listed as near-duplicates, excluding a task and its own
  twin, which are near-identical by design. The report recomputes a 64-bit pHash check at distance
  4 or less.
- **Coverage matrix:** task counts per family x question type x difficulty
  (`coverage` in `diversity.json`, shown in the report).
- **Sweeps:** one dial varies while the others stay fixed (`blindspot generate --sweep DIAL`).

---

## 10. Reproducing

Install (Python 3.10 or newer; Docker and CI use 3.12):

```
pip install .            # or: pip install ".[dev]" for pytest
```

Commands that exist (`python -m blindspot --help`; `blindspot` is the same entry point):

```
blindspot all --quick [--out out]          # generate 24 pairs over all families -> validate -> eval
                                           # oracle + random -> summary -> report.html + samples
                                           # no API key, no GPU
blindspot all --models oracle,random,ollama:gemma3:4b --blind-model ollama:gemma3:4b --pairs 80
blindspot generate --family {flowchart,routemap,floorplan,mix,all} --pairs N --seed S --out DIR
blindspot generate --family flowchart --sweep nodes --per-level 10 --out DIR
blindspot validate DIR [--g8-fraction F] [--blind-model SPEC] [--json PATH]
blindspot check [DIR] [--mutation] [--out out]   # one PASS/FAIL: integrity, G8 determinism, twin structure,
                                           # public-view leakage, G9 harness sanity (+ mutation suite)
blindspot eval DIR --model SPEC [--model SPEC ...] [--limit N] [--max-calls N] [--sample N] [--results ROOT]
blindspot report DIR [DIR ...] [--out results/report.html] [--results ROOT]
blindspot samples DIR [--out data/samples]
```

`blindspot check` exits 1 on any failed check and writes `out/check.json`. If the installed matplotlib, pillow
or numpy differ from `requirements-lock.txt`, regenerated images can differ in pixels from the shipped ones; the
check then reports a `WARN` for determinism (the stored image hashes still matched in the integrity check) and
tells the user to install the lock file or use Docker. Without drift, any pixel difference is a hard `FAIL`.

Valid `--sweep` dials: flowchart `nodes decisions crossings loops labels layout`; routemap
`lines stations interchanges shape`; floorplan `grid doors north names`.

Docker (`Dockerfile`, `python:3.12-slim`): the default command is
`blindspot all --quick --out /app/out`. Real models need `GEMINI_API_KEY` or `OLLAMA_HOST`
passed in, plus `--models`.

Tests: `pytest` (232 tests from 157 test functions in `tests/`: generator dials, solver agreement,
exact crossing counts, byte-identical renders, each gate catching a planted defect, parser edge
cases, adapters with mocked HTTP and SDK clients, runner caching and budget, metrics, G7 wiring,
CLI end to end). CI (`.github/workflows/ci.yml`) runs `pytest -q`, `blindspot all --quick` and the
mutation harness on every push.

Mutation testing: `python scripts/mutate.py --jobs 4 --min-kill-rate 1.0` seeds 30 single-line
defects, runs the covering tests against each and reports the kill rate (30/30, about 80 s). The
result is written to `results/mutation.json` and `results/mutation.md`; section 6.3 explains what
the first run found.

Exit codes: `validate` returns 1 if any kept task fails; `all` returns 1 if validation or G9
fails; user errors return 2.

---

## 11. Models and tools declared

**Runtime libraries** (`pyproject.toml`): networkx (primary solver, WL hash), matplotlib (all
rendering, DejaVu Sans font), numpy, pillow, scikit-image (connected components in G5), imagehash
(perceptual hash), scipy (KD-tree in G4, L-BFGS-B for the logistic fit), requests (Ollama and
OpenAI-compatible HTTP), google-genai (Gemini). Dev: pytest. No Graphviz, Blender or external
datasets. All diagrams, labels and vocabularies are generated or hand-written in this repository
(`scenes/vocab.py`, `scenes/routemap.py`, `scenes/floorplan.py`).

**No model is used to generate tasks or answers.** Models are only evaluated.

**Models evaluated:**

| Model | Access | Role |
|---|---|---|
| gemma3:4b | Ollama, local HTTP API, GPU | main evaluated vision model; also the text-only blind control (`blind:ollama:gemma3:4b`) |
| Gemini Flash-Lite (gemini-3.5-flash-lite / gemini-3.1-flash-lite) | google-genai SDK, API key | final small run with a hard call cap (`--max-calls`, `--sample`). The exact model id is recorded in the `model` field of every `responses.jsonl` line |
| Claude Sonnet 5.5 (claude-sonnet-5-5) | Claude Code subagents, no API key; each subagent sees only an image plus the fixed prompt and writes a replies file; twins are never in the same subagent; replies scored by the `replay:` adapter | frontier-class reference on the 120-task release sample (`results/release/claude_replies.jsonl`) and a 162-task hard-end probe (`results/hardprobe/`, `scripts/score_replay_probe.py`). Less controlled than an API run: no temperature setting, 16-20 tasks per subagent, one attempt per task |

**AI coding assistance:** this repository was built with Claude Code (Anthropic) as a coding
agent. That covers the code, the tests and this documentation.

**Other tools:** Git, GitHub Actions (CI), Docker.

---

## 12. Assumptions

- A question about a diagram has one correct answer that follows from its structure. The gates
  enforce this: G3 rejects ties, and the answer is computed from the scene graph.
- What the renderer records (bboxes) and what the pixels show (G5) together are enough evidence
  that the image shows the graph. G5 checks counts and door/arrow positions. It does not re-read
  arrow directions or text from pixels.
- A 12 px minimum font at the rendered size (1024 px on the short side; flowcharts may be up to
  1536 px on the long side) is legible to current vision models. Models that downscale images
  may see less.
- The answer suffix and the fixed prompt are fair to all models. One call per task at
  temperature 0 measures the model's default behaviour, not its best-of-n.
- A text-only model at temperature 0 is a reasonable leak detector. One blind try is a weaker
  test than three.
- The parser's normalisation (case, quotes, number words) removes format noise without accepting
  wrong answers. The oracle (G9) tests the first half of this, and the random baseline tests the
  second half.
- Synthetic diagrams with enterprise vocabulary stand in for real enterprise diagrams. They are
  cleaner than scans or photos (section 13).

---

## 13. Known limits, what was not built, future work

Not built (planned in PLAN.md, cut for time):

- **Photo-noise styles as a render style.** Built in v2 as a separate probe instead (section 14:
  the `scan` invariance variant and the five-level scan-severity sweep), so the release set keeps
  its three clean renders (clean, dark, sketch; sketch uses matplotlib sketch parameters on lines,
  not `plt.xkcd`).
- **Adaptive hard-case miner** (drawing more tasks near each model's breaking point). Not
  implemented.
- **Route-map "label density" dial.** Not implemented. Route-map dials are lines, stations,
  interchanges, shape and style.
- **G7 with three tries** is implemented (`blind_control(tries=3, min_correct=2)`), but the CLI
  runs one try (`G7_TRIES = 1`).
- **Shortest-path tie rejection** is not a separate check. Count answers are unique by
  definition, and G3 covers "which" questions.
- **Organiser-provided model APIs** were not used.

Known limits of what was built:

- G7 marks leaky tasks but does not remove them from the set. Metrics are computed on all tasks.
  The leaky ids are in `summary.json` so that they can be filtered out.
- G5 checks shape counts (flowchart), station counts per line (route map), and door gaps and the
  north arrow (floor plan). It does not re-derive arrow directions, edge connectivity or text from
  pixels. G4 covers those through the renderer's records.
- A twin record copies the base's `dials`. For flowcharts, `dials.crossings` of the twin is the
  base count. The twin's own crossings are measured during rendering but not stored.
- `public_tasks.jsonl` drops the answer, gates, `spec`, `params`, `edit` and `prior_answer`
  (`schema.PRIVATE_FIELDS`). It still names each task's `pair_id`, and the full generator is public,
  so it is a benchmark file, not a secret held-out test set: anyone can regenerate answers by
  searching seeds.
- Byte-identical PNGs need the same library builds. `pyproject.toml` sets minimum versions; the
  exact versions used for the release are in `requirements-lock.txt`, which the Docker image
  installs. Across operating systems the pixels are identical but the PNG bytes are not (section 7).
- The Gemini models were run on a 120-task sample of the release set and a 60-task sample of one
  sweep, to stay within a single free API key's quota. Errored API calls are reported under
  `errors` and are not scored.
- Floor-plan rooms are axis-aligned rectangles on a grid, with 1x1, 1x2 or 2x1 cells. Route-map
  lines have at most one bend.
- Breaking points are fitted per dial with the other dials fixed. Interactions between dials are
  not modelled.
- Small sample sizes on the capped Gemini run give wide intervals. The report shows the
  intervals.

Future work:

- The adaptive miner.
- Pixel-level re-derivation of arrow directions (arrowhead orientation) for G5.
- More families: org charts, network topology diagrams, BPMN swimlanes.
- Pinned dependency versions (a lock file) for byte identity across machines.

---

## 14. v2 probes: SOP case traces, invariance, failure modes, scan severity

Version 2 adds four things on top of the v1 factory. The v1 release set is unchanged
(`case_trace` is kept out of `QTYPES`, so `blindspot generate --seed 2026` still rebuilds it
byte for byte), and every v1 number can still be reproduced.

### 14.1 SOP case traces (`qtype = case_trace`, flowchart)

The job an operations agent is actually given: "here are the facts of this case, follow the SOP,
where does it go?". A task lists one answer for **every** decision in the chart (in a shuffled
order, so position gives nothing away), then offers three or four steps, exactly one of which is
on the case's route.

- **Truth.** `primary.fc_route(scene, facts)` walks from Start: at a step it takes the only arrow,
  at a decision the arrow whose label matches the fact. A walk that revisits a node (a loop
  decision told to go back), dead-ends or meets a decision without a fact is undefined (None), so
  such facts are never used. Loop decisions are given their forward branch (`twins.trace_facts`).
  The independent solver (`independent._fc`) re-walks the route with its own adjacency lists.
  G3 requires exactly one offered step on the route.
- **Multi-hop by construction.** The base route must pass at least two decisions
  (`min_decisions=2`); `sample_fc_req` forces 10+ nodes and 2-3+ decisions.
- **Twin.** `twins.trace_candidates` applies the usual flowchart edits, trying a swapped Yes/No
  pair **on the route** first (the most natural process change), and keeps an edit only if the
  same facts now produce a different route. Options are then chosen together with the edit: one
  step only on the base route, one only on the twin route, and one or two on neither. So the twin
  question text is identical and its answer is another offered step.
- **Sets.** `data/sop` (80 pairs, seed 2026) and `data/sweeps/sweep_sop_decisions`
  (8 pairs at each of 2-6 decisions, the route-depth dial).

### 14.2 Invariance probes (`blindspot/invariance.py`, `blindspot invariance`)

Counterfactual twins test **sensitivity**: change one element and the answer must change.
Invariance probes test the other half of reading structure, **stability**: redraw the same graph
and the answer must not change. For a stratified sample of source pairs, each pair (base and
twin) is redrawn as a new pair:

| Kind | What changes | Gates re-run |
|---|---|---|
| `restyle` | next visual style (clean -> dark -> sketch -> clean); built by re-running the deterministic pair pipeline with another style, and kept only if question and answers are identical | G1-G6 |
| `relayout` (flowcharts) | layout direction flipped (TB <-> LR) where it fits, else the layout mirrored across its cross axis (left/right branches swap sides); the twin's edited arrow is re-routed on the new layout | G1-G6 |
| `scan` | the original PNGs printed and photographed: paper margin, 1-3 degree rotation, perspective skew, uneven lighting, sensor noise, blur, downscale to 72-85% and JPEG quality 35-55. Base and twin get the identical degradation (seeded by `pair_id`), so the only difference between them is still the edit | G1-G3 (scene unchanged) |

Variant records keep the source question and answer and carry
`variant = {kind, of, detail}`; `public_tasks.jsonl` drops `variant.of`. Determinism: the
command rebuilds a sample of variant pairs and compares pixels (`determinism_check`), and
`blindspot validate` does the same for an invariance set (it rebuilds variants from the source set
instead of regenerating from a spec).

Metrics (`diagnose.invariance_metrics`, in `summary.json` under `adapters[m].invariance`):

- **consistency**: share of variant tasks whose parsed answer equals the model's parsed answer on
  the source task (stability, whether right or wrong);
- per kind: accuracy on the variants vs on the same source tasks, `delta`, `broke` (right on the
  original, wrong redrawn) and `fixed`;
- **robust twin accuracy**: a source pair counts only if both twins are right in the original
  **and** both are right in every redrawn version of it. This is the strictest score in Blindspot.

`data/invariance` (120 source pairs from `data/release`, seed 2026) is not committed (80 MB of
derived PNGs); `blindspot invariance data/release --out data/invariance --pairs 120 --seed 2026`
rebuilds it, and the model responses for it are in `results/invariance/`.

### 14.3 Scan-severity sweep

The same scan pipeline at five fixed levels (`invariance.SEVERITY`, kinds `scan0`..`scan4`):

| Level | rotation | skew | lighting floor | noise sigma | blur radius | scale | JPEG quality |
|---|---|---|---|---|---|---|---|
| 0 | 0 | 0 | 1.00 | 0 | 0 | 1.00 | 95 |
| 1 | 1.0 | 1% | 0.92 | 3 | 0.4 | 0.85 | 70 |
| 2 | 2.0 | 2% | 0.85 | 6 | 0.8 | 0.70 | 50 |
| 3 | 3.5 | 3.5% | 0.75 | 10 | 1.3 | 0.55 | 30 |
| 4 | 5.0 | 5% | 0.65 | 15 | 1.8 | 0.42 | 18 |

Variant records carry `sweep = {dial: "scan", value: level}`, so the ordinary breaking-point fit
(section 8.6) runs on capture quality. `data/sweeps/sweep_scan_severity` (24 source pairs x 5
levels) is rebuilt with
`blindspot invariance data/release --out data/sweeps/sweep_scan_severity --pairs 24 --kinds scan0,scan1,scan2,scan3,scan4 --seed 2026`.

### 14.4 Failure-mode attribution (`blindspot/eval/diagnose.py`)

Accuracy says how often a model is wrong; the factory knows the whole graph, so it can also say
**how**. Every wrong answer is given exactly one mode, by code, first match wins:

| Mode | Rule |
|---|---|
| `unparseable` | no readable ANSWER line |
| `not_in_diagram` | a label that is drawn nowhere in the image |
| `missed_edit` | the correct answer for the *other* twin (not used for yes/no, where every error is the flip) |
| `commonsense_prior` | adversarial-label task answered with the commonsense label |
| `ignored_compass` | floor-plan direction: the room that is right if north pointed up |
| `wrong_side` | floor-plan direction: the room behind a different wall |
| `reversed_arrow` | flowchart next step: a node with an arrow INTO the asked node |
| `wrong_branch` | next step after a decision: the other branch's target |
| `skipped_step` | next step: a node two arrows away |
| `wrong_turn` | case trace: another offered step |
| `not_a_loop_step` | loop member: an offered step on no loop |
| `near_miss_room` | floor-plan adjacency: a room touching only one of the two named rooms |
| `wrong_interchange` / `on_one_line_only` | route-map interchange: a station where other lines meet / a station on just one of the two lines |
| `off_by_one` / `miscount` | counts wrong by 1 / by 2 or more |
| `partial_set` | set answer overlapping the truth |
| `wrong_yes_no` | yes/no the other way |
| `other` | none of the above |

`summary.json` stores counts, shares, per-question-type counts and three examples per mode under
`adapters[m].failure_modes`; the report draws them as stacked bars (section 6 of the report).

### 14.5 A scoring fix found by the attribution

Looking at the answers attributed to `other` showed that Gemini often wrote route-map line names
with the word "line" ("blue line | green line" for the answer `Blue|Green`). The v1 parser kept the
extra word and scored those answers wrong. The parser now drops a trailing `line`/`lines`/`station`
only when that alone matches exactly one choice (a real label such as "Red Line" is untouched;
"Manual review step" is still wrong). `blindspot rescore DIR...` re-parses every stored reply
with the current parser, reports how many verdicts changed and rewrites `summary.json`; no model
is called again. On the release set it changed 9 of gemini-3.5-flash-lite's answers and 3 of
gemini-3.1-flash-lite's from wrong to right, and none of gemma3:4b's.
