"""Variance over data draws on the frozen matcher. Usage: python -m eval.seeds [n_payments]
Same classes, different seeds: shows how much one run's number depends on the draw (not on the classes)."""
import json
import os
import statistics as st
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from eval.run_all import run, RESULTS
from inject.heldout.classes_heldout3 import HELDOUT3_CLASSES, HELDOUT3_PARAMS

n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
out = {"n_payments": n, "heldout3": {}, "own": {}}
for name, extra, classes in (("heldout3", HELDOUT3_CLASSES, HELDOUT3_PARAMS), ("own", None, None)):
    for prof in ("default", "hard"):
        recs, precs, brec, bprec = [], [], [], []
        for seed in (11, 12, 13, 14, 15):
            r = run(n, seed, extra=extra, classes=classes, profile=prof)
            recs.append(r["matcher"]["entity_recall"]); precs.append(r["matcher"]["entity_precision"])
            brec.append(r["baseline"]["entity_recall"]); bprec.append(r["baseline"]["entity_precision"])
        f = lambda v: {"mean": round(st.mean(v), 4), "min": min(v), "max": max(v)}
        out[name][prof] = {"matcher_recall": f(recs), "matcher_precision": f(precs), "baseline_recall": f(brec), "baseline_precision": f(bprec)}
        print(name, prof, out[name][prof])
os.makedirs(RESULTS, exist_ok=True)
json.dump(out, open(os.path.join(RESULTS, "seeds.json"), "w"), indent=1, sort_keys=True)
