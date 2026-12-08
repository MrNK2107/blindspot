# Headline findings (gemma3:4b, local via Ollama)

Release set: 240 counterfactual twin pairs (480 tasks: flowchart 240, route map 120, floor plan 120), seed 2026. Sweeps: 9 one-dial sets, 8 pairs per level (a few levels have fewer: see `levels[].n`). Every number below is copied from the summary.json path next to it; `M` = `adapters['ollama:gemma3:4b']`, `B` = `adapters['blind:ollama:gemma3:4b']`.

1. **Twin accuracy is far below plain accuracy.** gemma3:4b answers 0.3229 of release tasks correctly (results/release/summary.json: M.accuracy) but gets both members of a twin pair right in only 0.0875 of pairs, 21 of 240 (results/release/summary.json: M.twin.twin_accuracy, M.twin.both_correct, M.twin.pairs; 95% CI 0.0579-0.1301 at M.twin.ci95). A random guesser scores 0.0458 twin accuracy (results/release/summary.json: adapters['random'].twin.twin_accuracy).

2. **Flip-blindness: most of the time the model gives the same answer to both twins although the drawn truth differs.** That happens in 146 of 240 pairs, a rate of 0.6083 (results/release/summary.json: M.twin.flip_blind, M.twin.pairs_with_different_truth, M.twin.flip_blind_rate). The text-only control is flip-blind at 0.9292 (results/release/summary.json: B.twin.flip_blind_rate).

3. **The image helps, but only a little: blind gap +0.1646.** With the image the model scores 0.3229, without it 0.1583, against a chance level of 0.1488 (results/release/summary.json: M.blind_gap, M.accuracy, B.accuracy, chance_accuracy). On flowchart reachability (yes/no) the model with the image scores 0.5208 (25/48) and the text-only control scores 0.5 (24/48), so reading the diagram adds nothing there (results/release/summary.json: M.by_qtype['flowchart/reachability'], B.by_qtype['flowchart/reachability']).

4. **Breaking points (50% accuracy) per dial.** gemma3:4b starts below 50% on 7 of 9 dials, so no 50% breaking point exists within the tested range for: flowchart nodes 6-30, crossings 0-10 and loops 0-3, route-map lines 2-6, stations 4-15 and interchanges 2-6, and floor-plan north 0-270 (status `below_50_throughout` at results/sweep_<family>_<dial>/summary.json: M.breaking_points.<dial>.status). It crosses 50% on two dials: floor-plan grid at 3.477 (95% CI 3.042-4.829; 0.722 of bootstrap resamples cross in range) (results/sweep_floorplan_grid/summary.json: M.breaking_points.grid.x50, .ci95, .boot_cross_frac), and flowchart decisions at 1.68 (95% CI 0.172-3.201; 0.84 of resamples) (results/sweep_flowchart_decisions/summary.json: M.breaking_points.decisions.x50, .ci95, .boot_cross_frac). Fitted accuracy halves by grid = 5.568 (CI 4.387-5.958), decisions = 4.668 (CI 3.044-5.866) and route-map stations = 10.99 (CI 7.725-14.504) (same files: M.breaking_points.<dial>.x_half, .x_half_ci95). Accuracy does not fall with flowchart size: fitted accuracy goes from 0.3183 at 6 nodes to 0.4655 at 30 (results/sweep_flowchart_nodes/summary.json: M.breaking_points.nodes.fit_at_min, .fit_at_max).

5. **Prior capture: on adversarial-label tasks the model picks the commonsense answer over the drawn one.** In 10 of 17 such tasks (rate 0.5882, 95% CI 0.3601-0.7839) it gave the commonsense answer; it followed the drawn arrow in only 0.1765 (results/release/summary.json: M.prior_capture.captured, .n, .rate, .ci95, .accuracy). n = 17 is small; the interval is wide.

**Weakest spots (release set).** By family, route maps are weakest at 0.2583 (31/120), against flowcharts at 0.3375 and floor plans at 0.3583 (results/release/summary.json: M.by_family). By question type, the weakest is flowchart shortest_path at 0.125 (6/48), then routemap interchange at 0.1667 (5/30) (results/release/summary.json: M.by_qtype['flowchart/shortest_path'], M.by_qtype['routemap/interchange']).

## Gemini Flash-Lite (small capped run)

The two Gemini models were run once, on a stratified, pair-preserving sample of 120 release tasks each (60 pairs; one gemini-3.1-flash-lite call failed with an API error and is excluded from its score), plus 60 tasks of the flowchart-nodes sweep for gemini-3.5-flash-lite. `G1` = `adapters['gemini:gemini-3.1-flash-lite']`, `G5` = `adapters['gemini:gemini-3.5-flash-lite']`.

6. **Stronger models still lose a large share of their accuracy to the twin check.** gemini-3.5-flash-lite: accuracy 0.7583 (95% CI 0.6745-0.8261), twin accuracy 0.6333 (CI 0.5068-0.7438), so 12.5 points of its plain accuracy do not survive the twin check (results/release/summary.json: G5.accuracy, G5.ci95, G5.twin.twin_accuracy, G5.twin.ci95). gemini-3.1-flash-lite: accuracy 0.7899 (CI 0.7082-0.8535), twin accuracy 0.6441 (CI 0.5166-0.754), a gap of 14.6 points (results/release/summary.json: G1.accuracy, G1.ci95, G1.twin.twin_accuracy, G1.twin.ci95). Their flip-blind rates are 0.1833 and 0.2034, against 0.6083 for gemma3:4b (G5.twin.flip_blind_rate, G1.twin.flip_blind_rate).

7. **On the same 120 sampled tasks, gemma3:4b scores 0.35 accuracy and 0.15 twin accuracy** (42/120 and 9/60, computed from results/release/ollama_gemma3_4b/responses.jsonl restricted to the ids in results/release/gemini_gemini-3.5-flash-lite/responses.jsonl), so the Gemini-gemma gap is not an artefact of the sample.

8. **Weakest spots for Gemini are the same structure-following skills.** gemini-3.5-flash-lite's lowest question types are route-map line membership (1/10) and flowchart shortest path (4/10); gemini-3.1-flash-lite's are flowchart shortest path (5/10), floor-plan door path (6/10) and route-map line membership (6/10) (results/release/summary.json: G5.by_qtype, G1.by_qtype; n = 10 per type, so these are indicative only).

9. **Flowchart size does not break gemini-3.5-flash-lite within 6-30 nodes.** Its fitted accuracy stays at 0.8302 across the range (status `above_50_throughout`, results/sweep_flowchart_nodes/summary.json: adapters['gemini:gemini-3.5-flash-lite'].breaking_points.nodes), on a 60-task sample.

Both Gemini models answered all 3 sampled adversarial-label tasks with the drawn answer (prior capture 0 of 3); n = 3 is too small to compare with gemma3:4b.

Harness sanity: oracle 1.0 and random 0.1313 against an expected 0.1488 (99% chance interval 53-90 correct) both pass G9 (results/release/summary.json: g9). Full report: results/report.html (release + all sweeps) and results/release/report.html.


## Claude Sonnet 5.5 (frontier-class, run through Claude Code subagents)

How it was run (no API key): each task's image and the fixed prompt were given to a fresh Claude Code subagent
(claude-sonnet-5-5) that could only view images and write a replies file; the two members of a twin pair were always in
different subagents, answers were scored by the same parser and metrics as every other model (`replay:` adapter,
`results/release/claude_replies.jsonl`). This is a chat-style run: no temperature control, tasks batched 16-20 per agent,
one attempt per task. Treat it as a real but less controlled measurement than the API runs above.

10. **On the same 120 release tasks the Gemini Flash-Lite models were run on, Sonnet 5.5 scores 0.9833 accuracy and 0.9667
twin accuracy** (58 of 60 pairs both right; twin 95% CI 0.8864-0.9908), flip-blind 0 of 60 pairs
(results/release/summary.json: adapters['claude-sonnet-5-5 (Claude Code subagents)']). Its 2 wrong answers were one
off-by-one shortest path and one route-map interchange. **The release set separates small models; it does not separate
a frontier model from perfect.** The difficulty dials are what extend the range.

11. **Hard-end probe: Sonnet 5.5 at the hardest value of every dial** (8 pairs per dial, 162 tasks; `results/hardprobe/summary.json`,
`scripts/score_replay_probe.py`). It stays perfect on flowchart nodes 30, crossings 10, decisions 6, loops 3, SOP decisions 6,
route-map lines 6, stations 15, interchanges 6 and floor-plan north rotation 270. It drops on **floor-plan grid 6: 13/16
correct, twin 5/8**, and on **scan severity 4 (rotation, skew, noise, blur, JPEG): 8/16 correct, twin 3/8**. The structure
dials do not break it within the tested range; capture quality and floor-plan size do. n = 8 pairs per dial, so these are
indicative, not fitted breaking points.

## ChatGPT (website, free tier): a 14-task pilot, not a leaderboard entry

Each task was sent in its own temporary chat with the image and the fixed prompt (`results/chatgpt_web_pilot.json`).
ChatGPT's free tier stopped uploads after 14 tasks ("Wait 23 hours to upload again"), so the sample is 14 tasks of a planned
36 (7 release, 7 from the scan-severity 4 and floor-plan grid 6 dials). It answered 12 of 14 correctly; both misses were
scan-severity-4 tasks (a shortest-path count and a next-step label), the same dial where Claude Sonnet 5.5 also dropped.
The model name was not shown (the page offered "Auto" and a "Think" mode, and used Python on the image for some tasks).
Twin pairs are incomplete, so no twin accuracy is reported. Treat this as an anecdote, not a measurement.
