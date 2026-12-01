"""Regenerate every number. Usage: python -m eval.run_all [n_payments] [seed]

Writes results/own_set.json (classes we wrote), plus results/heldout.json if inject/heldout has classes.
Deterministic in the seed.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate
from inject.inject import build_views
from match import matcher, baseline
from eval.metrics import score

RESULTS = os.environ.get("NETOUT_RESULTS") or os.path.join(os.path.dirname(__file__), "..", "results")


def run(n, seed, extra=None, classes=None, profile="default"):
    ents, setl = generate(n, seed, profile=profile)
    views, truth, _ = build_views(ents, setl, seed, classes=classes, extra_classes=extra)
    t0 = time.time()
    pm = matcher.match(views["recon_rows"], views["bank_lines"])
    t1 = time.time()
    pb = baseline.match(views["recon_rows"], views["bank_lines"])
    return {
        "n_payments": n, "seed": seed, "profile": profile, "n_entities": len(ents), "n_settlements": len(setl),
        "matcher": score(pm, truth), "baseline": score(pb, truth),
        "matcher_seconds": round(t1 - t0, 2),
    }


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    os.makedirs(RESULTS, exist_ok=True)
    for prof in ("default", "hard"):
        _report(run(n, seed, profile=prof), f"own_{prof}.json", f"own/{prof}")
    try:
        from inject.heldout.classes_heldout import HELDOUT_CLASSES, HELDOUT_PARAMS
    except ImportError:
        return
    for prof in ("default", "hard"):
        _report(run(n, seed + 1000, extra=HELDOUT_CLASSES, classes=HELDOUT_PARAMS, profile=prof),
                f"heldout_{prof}.json", f"heldout/{prof}")
    try:
        from inject.heldout.classes_heldout2 import HELDOUT2_CLASSES, HELDOUT2_PARAMS
    except ImportError:
        return
    for prof in ("default", "hard"):
        _report(run(n, seed + 2000, extra=HELDOUT2_CLASSES, classes=HELDOUT2_PARAMS, profile=prof),
                f"heldout2_{prof}.json", f"heldout2/{prof}")
    try:
        from inject.heldout.classes_heldout3 import HELDOUT3_CLASSES, HELDOUT3_PARAMS
    except ImportError:
        return
    for prof in ("default", "hard"):
        _report(run(n, seed + 3000, extra=HELDOUT3_CLASSES, classes=HELDOUT3_PARAMS, profile=prof),
                f"heldout3_{prof}.json", f"heldout3/{prof}")


def _report(own, fname, label):
    n, seed = own["n_payments"], own["seed"]
    with open(os.path.join(RESULTS, fname), "w", encoding="utf-8") as f:
        json.dump(own, f, indent=1, sort_keys=True)
    m, b = own["matcher"], own["baseline"]
    print(f"{label:16s} n={n} seed={seed}: matcher recall={m['entity_recall']} precision={m['entity_precision']} "
          f"exact_lines={m['lines_exact']} | baseline recall={b['entity_recall']} precision={b['entity_precision']} "
          f"| {own['matcher_seconds']}s")
    for cl, v in m["by_class"].items():
        print(f"   {cl:24s} lines={v['lines']:4d} recall={v['recall']} precision={v['precision']}")


if __name__ == "__main__":
    main()
