"""One-shot run of held-out set 4 (written by a human friend, blind to the matcher) on the frozen matcher.

Usage: python -m eval.run_heldout4 [n_payments] [seed]      (defaults 20000, 4001)
Refuses to run if results/heldout4_default.json already exists, so the first look cannot be overwritten.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from eval.run_all import run, RESULTS
from inject.heldout.classes_heldout4 import HELDOUT_CLASSES, HELDOUT_PARAMS

n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 4001
first = os.path.join(RESULTS, "heldout4_default.json")
if os.path.exists(first):
    print("held-out 4 first look already recorded; refusing to overwrite", first)
    sys.exit(1)
os.makedirs(RESULTS, exist_ok=True)
for prof in ("default", "hard"):
    r = run(n, seed, extra=HELDOUT_CLASSES, classes=HELDOUT_PARAMS, profile=prof)
    json.dump(r, open(os.path.join(RESULTS, f"heldout4_{prof}.json"), "w"), indent=1, sort_keys=True)
    m, b = r["matcher"], r["baseline"]
    print(f"heldout4/{prof:8s} n={n} seed={seed}: matcher recall={m['entity_recall']} precision={m['entity_precision']} "
          f"exact_lines={m['lines_exact']} | baseline recall={b['entity_recall']} precision={b['entity_precision']}")
    print("   layers:", m["layers"])
    for cl, v in m["by_class"].items():
        print(f"   {cl:28s} lines={v['lines']:4d} recall={v['recall']} precision={v['precision']}")
