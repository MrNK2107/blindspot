| Mutant | File:line | Defect | Result |
|---|---|---|---|
| `fc_reachability_inverted` | `blindspot/solve/primary.py:159` | reachability answers yes and no the wrong way round | killed |
| `rm_stops_between_off_by_one` | `blindspot/solve/primary.py:176` | stops-between counts one stop too many | killed |
| `fc_in_degree_wrong_direction` | `blindspot/solve/primary.py:166` | in-degree question answered with out-degree | killed |
| `fp_wall_graph_column_test` | `blindspot/solve/primary.py:79` | wall test compares left edges, so vertical neighbours are missed | killed |
| `rm_interchange_free` | `blindspot/solve/primary.py:197` | changing line is free, so minimum interchanges is always 0 | killed |
| `fc_loop_member_every_node` | `blindspot/solve/primary.py:127` | every node counts as a loop member | killed |
| `ind_bfs_step_two` | `blindspot/solve/independent.py:25` | BFS adds 2 per hop, so the two solvers stop agreeing (G2) | killed |
| `ind_reachability_inverted` | `blindspot/solve/independent.py:60` | independent solver inverts reachability | killed |
| `ind_interchange_free` | `blindspot/solve/independent.py:132` | 0-1 BFS charges nothing for a line change | killed |
| `twin_accepts_non_flipping_pair` | `blindspot/twins.py:127` | a twin whose answer does not change is accepted (the core claim) | killed |
| `twin_swap_branch_is_noop` | `blindspot/twins.py:52` | swapping a decision's branch labels does nothing | killed |
| `twin_rm_two_stop_line` | `blindspot/twins.py:262` | removing a station may leave a two-stop line | killed |
| `twin_fp_unreachable_rooms` | `blindspot/twins.py:354` | a twin may cut the floor plan into unreachable rooms | killed |
| `gate6_ignores_same_answer` | `blindspot/gates/__init__.py:175` | G6 stops rejecting a twin whose answer did not change | killed |
| `gate6_ignores_identical_pixels` | `blindspot/gates/__init__.py:180` | G6 stops rejecting pixel-identical twins | killed |
| `gate3_allows_ambiguous` | `blindspot/gates/__init__.py:36` | G3 accepts questions with more than one correct answer | killed |
| `gate4_small_font` | `blindspot/gates/__init__.py:60` | G4 accepts illegible type | killed |
| `metric_twin_uses_any` | `blindspot/eval/metrics.py:244` | twin accuracy credits a pair when only one member is right | killed |
| `metric_flip_blind_counts_all_pairs` | `blindspot/eval/metrics.py:252` | flip-blindness counts every answered pair, not just identical answers | killed |
| `metric_g7_always_above_chance` | `blindspot/eval/metrics.py:348` | G7 always claims the blind model beat chance | killed |
| `parser_accepts_empty_answer` | `blindspot/eval/parser.py:59` | an empty ANSWER: line is accepted as an answer | killed |
| `parser_accepts_many_numbers` | `blindspot/eval/parser.py:70` | an integer answer is accepted when the reply holds several numbers | killed |
| `trace_ignores_facts` | `blindspot/solve/primary.py:33` | case trace takes the opposite branch at every decision | killed |
| `trace_allows_cycles` | `blindspot/solve/primary.py:37` | a looping case is cut off at the revisit and treated as a valid route | killed |
| `ind_trace_ignores_facts` | `blindspot/solve/independent.py:71` | independent solver takes the wrong branch on case traces (G2 must catch it) | killed |
| `trace_options_from_base_only` | `blindspot/twins.py:208` | case-trace options miss the twin's route, so the twin has no answer among them | killed |
| `mirror_noop` | `blindspot/invariance.py:255` | the 'mirrored' relayout is the original layout | killed |
| `scan_unseeded_noise` | `blindspot/invariance.py:119` | scan noise is not seeded, so variant images are not reproducible | killed |
| `diag_missed_edit_on_truth` | `blindspot/eval/diagnose.py:89` | missed-edit attribution compares with the task's own answer instead of the twin's | killed |
| `inv_consistency_vs_truth` | `blindspot/eval/diagnose.py:204` | invariance consistency measures correctness instead of answer stability | killed |

**30/30 killed (100.0%)** in 78s on 4 workers.
