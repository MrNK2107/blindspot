"""prior_answer is the commonsense answer for THAT task: never equal to its own answer."""
from blindspot.generate import make_fc_pair


def test_prior_answer_never_equals_own_answer():
    req = {"nodes": 10, "decisions": 3, "loops": 0, "crossings": None, "layout": "TB", "labels": "adversarial"}
    with_prior = 0
    for seed in range(12):
        res = make_fc_pair(seed, req, "next_step", "clean", f"FC-T{seed:03d}")
        for r in res.tasks:
            if r["prior_answer"] is not None:
                with_prior += 1
                assert r["prior_answer"].casefold() != r["answer"].casefold(), r["id"]
    assert with_prior > 0  # the property is not vacuous
