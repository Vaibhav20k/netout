import collections
import hashlib
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate
from inject.inject import build_views
from inject.heldout.classes_heldout3 import HELDOUT3_CLASSES, HELDOUT3_PARAMS
from match import matcher


def _canon(lines, pred):
    c = collections.Counter()
    for l in lines:
        c[(l["date"], l["amount"], l["narration"], l["utr"], tuple(sorted(pred[l["line_id"]]["entities"])))] += 1
    return c


def test_matcher_ignores_line_ids_and_input_order():
    """Relabel every bank line id and shuffle the input: the set of (observable line -> entities) must not change.
    (Which of two identical duplicate lines keeps the label is symmetric, so we compare canonical multisets.)"""
    for seed, profile in ((1, "default"), (2, "hard")):
        ents, setl = generate(5000, seed, profile=profile)
        views, _, _ = build_views(ents, setl, seed, classes=HELDOUT3_PARAMS, extra_classes=HELDOUT3_CLASSES)
        a = _canon(views["bank_lines"], matcher.match(views["recon_rows"], views["bank_lines"]))
        lines = [dict(l) for l in views["bank_lines"]]
        for l in lines:
            l["line_id"] = "L" + hashlib.sha1((l["line_id"] + "x").encode()).hexdigest()[:10]
        random.Random(seed).shuffle(lines)
        b = _canon(lines, matcher.match(views["recon_rows"], lines))
        assert a == b


def test_no_hidden_id_in_view_ids():
    """Entity ids and row fields must not embed the hidden settlement id."""
    ents, setl = generate(3000, 4)
    views, _, _ = build_views(ents, setl, 4)
    hidden = {s.id for s in setl}
    for r in views["recon_rows"]:
        assert not any(h in r["entity_id"] for h in hidden)
