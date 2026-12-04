import io
import random

import numpy as np
import pytest
from PIL import Image

from blindspot import gates as G
from blindspot.floorplan_pipeline import make_fp_pair
from blindspot.questions import floorplan as QP
from blindspot.render import floorplan as FR
from blindspot.scenes import floorplan as SP
from blindspot.solve import independent, primary


def _scene(seed=0, n=4, north=0, doors="medium"):
    for k in range(seed, seed + 30):
        sc = SP.generate(random.Random(k), n, n, doors, north)
        if sc:
            return sc
    raise AssertionError


def test_image_side_rotation():
    assert SP.image_side("N", 0) == "N"
    assert SP.image_side("N", 90) == "E"
    assert SP.image_side("E", 90) == "S"
    assert SP.image_side("N", 270) == "W"


def test_doors_connect_every_room():
    import networkx as nx
    for seed in range(10):
        sc = _scene(seed, 5, doors="sparse")
        assert nx.is_connected(primary.fp_door_graph(sc))
        assert len(sc["doors"]) == len(sc["rooms"]) - 1  # sparse = spanning tree


def test_solvers_agree():
    for seed in range(10):
        sc = _scene(seed, 4 + seed % 3, north=(seed % 4) * 90)
        ids = [r["id"] for r in sc["rooms"]]
        for a in ids:
            for b in ids[::2]:
                p = {"src": a, "dst": b}
                assert primary.solve(sc, "door_path", p) == independent.solve(sc, "door_path", p)
                q = {"a": a, "b": b}
                if a != b:
                    assert primary.solve(sc, "adjacency", q) == independent.solve(sc, "adjacency", q)
            for d in "NSEW":
                p = {"room": a, "dir": d}
                assert primary.solve(sc, "direction", p) == independent.solve(sc, "direction", p)


def test_direction_follows_north_arrow():
    sc = {"family": "floorplan", "rows": 1, "cols": 2, "north": 0, "names": "distinct",
          "rooms": [{"id": "r0", "label": "West", "r0": 0, "c0": 0, "r1": 1, "c1": 1},
                    {"id": "r1", "label": "East", "r0": 0, "c0": 1, "r1": 1, "c1": 2}], "doors": []}
    assert primary.solve(sc, "direction", {"room": "r0", "dir": "E"}) == "East"
    sc["north"] = 90  # north points right, so image-right is north and east is image-down
    assert primary.solve(sc, "direction", {"room": "r0", "dir": "N"}) == "East"
    assert primary.solve(sc, "direction", {"room": "r0", "dir": "E"}) is None


@pytest.mark.parametrize("style", ["clean", "dark", "sketch"])
def test_render_gates_and_pixel_doors(style):
    sc = _scene(3, 4, north=180)
    png, sha, rec = FR.render(sc, style)
    assert FR.render(sc, style)[0] == png
    assert G.g4_floorplan(sc, rec)[0]
    ok, why = G.g5_floorplan(sc, png, style, rec)
    assert ok, why
    # a scene that claims an extra door the image does not show must fail G5
    from blindspot.scenes.floorplan import free_walls
    a, b, seg = free_walls(sc)[0]
    fake = dict(sc, doors=sc["doors"] + [{"id": "dx", "a": a, "b": b, "seg": seg}])
    assert not G.g5_floorplan(fake, png, style, rec)[0]
    # and a wrong north must fail too
    assert not G.g5_floorplan(dict(sc, north=0), png, style, rec)[0]


@pytest.mark.parametrize("qtype", QP.QTYPES)
def test_pair_passes_and_flips(qtype):
    req = {"grid": 4, "doors": "medium", "north": 90, "names": "distinct"}
    for seed in range(8):
        res = make_fp_pair(seed, req, qtype, "clean", "FP-T")
        if res.tasks:
            break
    assert res.tasks, res.rejected
    base, twin = res.tasks
    assert base["answer"] != twin["answer"] and base["question"] == twin["question"]
    assert all(twin["gates"][g] is True for g in ("G1", "G2", "G3", "G4", "G5", "G6"))
