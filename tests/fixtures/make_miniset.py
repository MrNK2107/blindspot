"""Build the tiny hand-made fixture set used by the eval tests (tests/fixtures/miniset/).

Run once:  python tests/fixtures/make_miniset.py
The generator proper lives in blindspot/generate.py (core); this fixture only mimics
its on-disk layout (docs/CONTRACT.md) so the evaluator and report can be developed
independently.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).parent / "miniset"
Q_SUFFIX = " End your reply with a line of the form 'ANSWER: <answer>'."


def draw_flow(path: Path, labels: list[str], edges: list[tuple[int, int]], cols: int = 1):
    n = len(labels)
    rows = (n + cols - 1) // cols
    fig, ax = plt.subplots(figsize=(3.2 * cols, 1.1 * rows + 0.4), dpi=80)
    pos = {i: ((i % cols) * 3.2 + 1.6, (rows - 1 - i // cols) * 1.1 + 0.6) for i in range(n)}
    for i, lab in enumerate(labels):
        x, y = pos[i]
        ax.add_patch(FancyBboxPatch((x - 1.1, y - 0.25), 2.2, 0.5, boxstyle="round,pad=0.02",
                                    fc="#eef2ff", ec="#1f2a44", lw=1.2))
        ax.text(x, y, lab, ha="center", va="center", fontsize=9, family="DejaVu Sans")
    for a, b in edges:
        (x1, y1), (x2, y2) = pos[a], pos[b]
        ax.add_patch(FancyArrowPatch((x1, y1 - 0.27 if y2 < y1 else y1 + 0.27),
                                     (x2, y2 + 0.27 if y2 < y1 else y2 - 0.27),
                                     arrowstyle="-|>", mutation_scale=12, lw=1.2, color="#1f2a44",
                                     connectionstyle="arc3,rad=0.25" if abs(a - b) > cols else "arc3"))
    ax.set_xlim(0, 3.2 * cols)
    ax.set_ylim(0, 1.1 * rows + 0.2)
    ax.axis("off")
    fig.savefig(path, metadata={"Software": None})
    plt.close(fig)


def draw_metro(path: Path, lines: dict[str, list[str]]):
    colours = {"Red": "#d62728", "Blue": "#1f77b4", "Green": "#2ca02c"}
    fig, ax = plt.subplots(figsize=(4, 3), dpi=80)
    coords = {}
    for k, (name, stations) in enumerate(lines.items()):
        for j, s in enumerate(stations):
            coords.setdefault(s, (j + 0.5 + 0.3 * k, 2.5 - k if s != "Central" else 1.5))
        xs, ys = zip(*[coords[s] for s in stations])
        ax.plot(xs, ys, "-o", color=colours[name], lw=3, ms=7, label=name)
    for s, (x, y) in coords.items():
        ax.text(x, y + 0.18, s, ha="center", fontsize=8)
    ax.legend(loc="lower right", fontsize=7, frameon=False)
    ax.axis("off")
    fig.savefig(path, metadata={"Software": None})
    plt.close(fig)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def task(tid, family, qtype, question, answer, answer_type, image, *, choices=None, pair_id=None,
         twin=None, twin_of=None, edit=None, prior=None, sweep=None, dials=None):
    return {"id": tid, "family": family, "qtype": qtype, "seed": int(hashlib.sha256(tid.encode()).hexdigest()[:6], 16) % 1000,
            "dials": dials or {"nodes": 5, "labels": "natural", "style": "clean"},
            "image": f"img/{image}.png", "question": question + Q_SUFFIX, "answer": answer,
            "answer_type": answer_type, "choices": choices, "twin_of": twin_of, "twin": twin,
            "edit": edit, "pair_id": pair_id or tid, "prior_answer": prior, "sweep": sweep,
            "gates": {"G1": True, "G2": True, "G3": True, "G4": True, "G5": True, "G6": True,
                      "G7": "clean", "G8": True}}


def main():
    img = OUT / "img"
    img.mkdir(parents=True, exist_ok=True)
    tasks = []

    # twin pair: next step
    lab = ["Start", "Check stock", "Pack order", "Ship order", "End"]
    draw_flow(img / "FC-000001.png", lab, [(0, 1), (1, 2), (2, 3), (3, 4)])
    draw_flow(img / "FC-000001-T.png", lab, [(0, 1), (1, 3), (3, 2), (2, 4)])
    q = "Which step comes directly after 'Check stock'?"
    tasks.append(task("FC-000001", "flowchart", "next_step", q, "Pack order", "label", "FC-000001",
                      choices=lab, twin="FC-000001-T"))
    tasks.append(task("FC-000001-T", "flowchart", "next_step", q, "Ship order", "label", "FC-000001-T",
                      choices=lab, pair_id="FC-000001", twin_of="FC-000001", edit="reroute(Check stock)"))

    # adversarial label (prior conflict)
    lab2 = ["Start", "Payment failed", "Ship order", "Cancel order", "End"]
    draw_flow(img / "FC-000002.png", lab2, [(0, 1), (1, 2), (2, 4), (3, 4)])
    tasks.append(task("FC-000002", "flowchart", "next_step",
                      "Which step comes directly after 'Payment failed'?", "Ship order", "label",
                      "FC-000002", choices=lab2, prior="Cancel order",
                      dials={"nodes": 5, "labels": "adversarial", "style": "clean"}))

    # reachability twin pair
    lab3 = ["Order placed", "Review", "Refund issued", "Close"]
    draw_flow(img / "FC-000003.png", lab3, [(0, 1), (1, 2), (2, 3)])
    draw_flow(img / "FC-000003-T.png", lab3, [(0, 1), (2, 1), (1, 3)])
    q3 = "Can 'Refund issued' be reached from 'Order placed' by following the arrows?"
    tasks.append(task("FC-000003", "flowchart", "reachability", q3, "yes", "yesno", "FC-000003",
                      twin="FC-000003-T", dials={"nodes": 4, "labels": "natural", "style": "dark"}))
    tasks.append(task("FC-000003-T", "flowchart", "reachability", q3, "no", "yesno", "FC-000003-T",
                      pair_id="FC-000003", twin_of="FC-000003", edit="reverse_edge(e1)",
                      dials={"nodes": 4, "labels": "natural", "style": "dark"}))

    # route map set answer, twin pair
    draw_metro(img / "RM-000001.png", {"Red": ["Alpha", "Central", "Delta"],
                                       "Blue": ["Beta", "Central", "Echo"], "Green": ["Gamma", "Fox", "Hill"]})
    draw_metro(img / "RM-000001-T.png", {"Red": ["Alpha", "Central", "Delta"],
                                         "Blue": ["Beta", "Echo", "Ivy"], "Green": ["Gamma", "Central", "Hill"]})
    q4 = "Which lines stop at Central?"
    rd = {"lines": 3, "stations_per_line": 3, "labels": "neutral", "style": "clean"}
    tasks.append(task("RM-000001", "routemap", "line_membership", q4, "Blue|Red", "set", "RM-000001",
                      choices=["Red", "Blue", "Green"], twin="RM-000001-T", dials=rd))
    tasks.append(task("RM-000001-T", "routemap", "line_membership", q4, "Green|Red", "set", "RM-000001-T",
                      choices=["Red", "Blue", "Green"], pair_id="RM-000001", twin_of="RM-000001",
                      edit="move_station(Central)", dials=rd))

    # sweep on the nodes dial
    for n in (4, 6, 8, 10):
        for v in ("a", "b"):
            tid = f"FC-S{n:02d}{v}"
            labs = [f"Step {k}" for k in range(1, n + 1)]
            edges = [(k, k + 1) for k in range(n - 1)]
            if v == "b":
                edges.append((n - 1, 1))
            draw_flow(img / f"{tid}.png", labs, edges, cols=2)
            ans = str(len(edges))
            tasks.append(task(tid, "flowchart", "edge_count", "How many arrows are drawn in total?", ans,
                              "int", tid, sweep={"dial": "nodes", "value": n},
                              dials={"nodes": n, "labels": "neutral", "style": "clean"}))

    for t in tasks:
        t["sha256"] = sha(OUT / t["image"])

    # rejected examples
    draw_flow(img / "REJ-1.png", ["Start", "Approve", "Approve", "End"], [(0, 1), (1, 3), (2, 3)])
    draw_flow(img / "REJ-2.png", ["A very long step label that overflows", "B", "C"], [(0, 1), (1, 2)])
    draw_flow(img / "REJ-3.png", ["Start", "X", "End"], [(0, 1), (1, 2)])
    rejected = [
        dict(task("REJ-1", "flowchart", "next_step", "Which step comes after 'Approve'?", "End", "label",
                  "REJ-1"), rejected_by="G3", reason="two nodes share the label 'Approve'; answer not unique"),
        dict(task("REJ-2", "flowchart", "next_step", "Which step comes after 'B'?", "C", "label", "REJ-2"),
             rejected_by="G4", reason="label of node 0 overflows its box (text bbox exceeds node bbox by 38 px)"),
        dict(task("REJ-3", "flowchart", "edge_count", "How many arrows are drawn?", "2", "int", "REJ-3"),
             rejected_by="G6", reason="twin edit did not change the answer"),
    ]

    def dump(name, rows):
        with open(OUT / name, "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, sort_keys=True) + "\n")

    dump("tasks.jsonl", tasks)
    dump("public_tasks.jsonl", [{k: v for k, v in t.items() if k not in ("answer", "gates", "answer_alts")}
                                for t in tasks])
    dump("rejected.jsonl", rejected)
    funnel = {"generated": len(tasks) + 3 + 4, "rejected_by": {"G3": 1, "G4": 2, "G6": 1, "G7": 3},
              "kept": len(tasks)}
    (OUT / "funnel.json").write_text(json.dumps(funnel, indent=2), encoding="utf-8")
    print(f"wrote {len(tasks)} tasks to {OUT}")


if __name__ == "__main__":
    main()
