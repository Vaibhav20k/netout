"""Scoring against ground truth. Entity-level, micro-averaged.

truth[line_id] = {"entities": [...], "missing": [...], "classes": [...]}
pred[line_id]  = {"entities": [...], "layer": ..., "partial": bool}
Missing rows (dropped from the view) are excluded from the target: nobody can match a row they cannot see.
"""
from collections import defaultdict


def score(pred, truth):
    tp = fp = fn = 0
    exact = n_lines = 0
    per_class = defaultdict(lambda: [0, 0, 0, 0])  # tp, fp, fn, lines
    layer_counts = defaultdict(int)
    for lid, t in truth.items():
        if t.get("duplicate_of"):
            continue
        target = set(t["entities"]) - set(t["missing"])
        p = set(pred.get(lid, {}).get("entities", []))
        a, b, c = len(p & target), len(p - target), len(target - p)
        tp, fp, fn = tp + a, fp + b, fn + c
        n_lines += 1
        exact += (p == target)
        layer_counts[pred.get(lid, {}).get("layer", "none")] += 1
        for cl in (t["classes"] or ["clean"]):
            pc = per_class[cl]
            pc[0] += a; pc[1] += b; pc[2] += c; pc[3] += 1
    dups = [lid for lid, t in truth.items() if t.get("duplicate_of")]
    dup_ok = sum(1 for lid in dups if pred.get(lid, {}).get("layer") == "dup" and not pred[lid]["entities"])
    prec = tp / (tp + fp) if tp + fp else 1.0
    rec = tp / (tp + fn) if tp + fn else 1.0
    by_class = {}
    for cl, (a, b, c, n) in sorted(per_class.items()):
        by_class[cl] = {"lines": n, "recall": round(a / (a + c), 4) if a + c else 1.0,
                        "precision": round(a / (a + b), 4) if a + b else 1.0}
    return {"lines": n_lines, "entity_recall": round(rec, 4), "entity_precision": round(prec, 4),
            "lines_exact": round(exact / n_lines, 4) if n_lines else 1.0,
            "duplicates_flagged": f"{dup_ok}/{len(dups)}", "layers": dict(layer_counts), "by_class": by_class}
