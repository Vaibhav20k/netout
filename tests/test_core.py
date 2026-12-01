import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate, is_business_day
from inject.inject import build_views
from match import matcher
from eval.metrics import score
from datetime import date


def test_generate_is_deterministic_and_nets_add_up():
    e1, s1 = generate(1500, 3)
    e2, s2 = generate(1500, 3)
    assert [x.id for x in e1] == [x.id for x in e2]
    by = {e.id: e for e in e1}
    for s in s1:
        assert s.net == sum(by[i].net for i in s.entity_ids)


def test_business_day_rules():
    assert not is_business_day(date(2026, 5, 3))    # Sunday
    assert not is_business_day(date(2026, 5, 9))    # 2nd Saturday
    assert is_business_day(date(2026, 5, 2))        # 1st Saturday


def test_clean_world_is_matched_perfectly():
    ents, setl = generate(4000, 5)
    views, truth, _ = build_views(ents, setl, 5, classes={})
    pred = matcher.match(views["recon_rows"], views["bank_lines"])
    m = score(pred, truth)
    assert m["entity_recall"] == 1.0 and m["entity_precision"] == 1.0


def test_injection_is_deterministic():
    ents, setl = generate(2000, 7)
    a = build_views(ents, setl, 7)[0]
    b = build_views(ents, setl, 7)[0]
    assert a == b


def test_matcher_never_sees_truth_columns():
    ents, setl = generate(1000, 9)
    views, truth, _ = build_views(ents, setl, 9)
    forbidden = {"truth", "classes", "missing"}
    for r in views["recon_rows"]:
        assert not forbidden & set(r)
    for l in views["bank_lines"]:
        assert not forbidden & set(l)


def test_perfect_prediction_scores_one():
    ents, setl = generate(1000, 11)
    views, truth, _ = build_views(ents, setl, 11)
    pred = {k: {"entities": [i for i in v["entities"] if i not in v["missing"]], "layer": "x"} for k, v in truth.items()
            if not v.get("duplicate_of")}
    assert score(pred, truth)["entity_recall"] == 1.0


def test_own_set_meets_basic_floor():
    ents, setl = generate(8000, 1)
    views, truth, _ = build_views(ents, setl, 1)
    m = score(matcher.match(views["recon_rows"], views["bank_lines"]), truth)
    assert m["entity_recall"] >= 0.95 and m["entity_precision"] >= 0.98
