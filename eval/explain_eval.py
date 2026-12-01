"""Measure the diagnosis layer. Usage: python -m eval.explain_eval [n_payments] [seed] [max_llm_lines]

1) Rule diagnosis: multi-label precision/recall of corruption labels vs injected truth, over all matched lines.
2) LLM vs rules on lines with a missing row: does each correctly name the TYPE of the missing row?
   Truth for the type = kind of the dropped entity. The LLM only sees the residual, never ids or truth.
Writes results/explain.json. If no key or the API fails, LLM numbers are reported as 'not run', never faked.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate
from inject.inject import build_views
from match import matcher
from explain.rules import diagnose, LABELS
from explain import llm

RESULTS = os.environ.get("NETOUT_RESULTS") or os.path.join(os.path.dirname(__file__), "..", "results")


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    max_llm = int(sys.argv[3]) if len(sys.argv) > 3 else 40
    ents, setl = generate(n, seed, profile="default")
    views, truth, _ = build_views(ents, setl, seed)
    pred = matcher.match(views["recon_rows"], views["bank_lines"])
    rows = {r["entity_id"]: r for r in views["recon_rows"]}
    kind_of = {e.id: e.kind for e in ents}
    lines = {l["line_id"]: l for l in views["bank_lines"]}

    twins = {l["line_id"][:-4] for l in views["bank_lines"] if l["line_id"].endswith("_dup")}
    tp = fp = fn = 0
    per = {k: [0, 0, 0] for k in LABELS}
    miss_cases = []
    for lid, t in truth.items():
        if lid not in pred:
            continue
        labels, resid, sign = diagnose(lines[lid], pred[lid], rows, has_twin=lid in twins)
        want = set(t["classes"])
        got = set(labels)
        for k in LABELS:
            per[k][0] += (k in got and k in want); per[k][1] += (k in got and k not in want); per[k][2] += (k not in got and k in want)
        tp += len(got & want); fp += len(got - want); fn += len(want - got)
        if t["missing"] and pred[lid]["entities"]:
            miss_cases.append((lid, resid, sign, kind_of[t["missing"][0]]))

    out = {"n_payments": n, "seed": seed,
           "rules": {"micro_precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
                     "micro_recall": round(tp / (tp + fn), 4) if tp + fn else 1.0,
                     "per_label": {k: {"tp": v[0], "fp": v[1], "fn": v[2]} for k, v in per.items()}}}

    # missing-row type: rules (sign heuristic) vs LLM
    def rule_type(sign):
        return "payment" if sign > 0 else "refund" if sign < 0 else "unknown"
    def ok_rule(sign, true_kind):
        g = rule_type(sign)
        return g == true_kind or (g == "refund" and true_kind == "dispute") or (g == "payment" and true_kind == "reversal")

    cases = miss_cases[:max_llm]
    stats = {}
    llm_ok = rules_ok = llm_n = 0
    samples = []
    for lid, resid, sign, true_kind in cases:
        rules_ok += ok_rule(sign, true_kind)
        prompt = (f"Bank credit minus matched rows = {resid} paise ({resid / 100:.2f} rupees). "
                  f"The matcher found {len(pred[lid]['entities'])} rows for this credit.")
        res = llm.explain(prompt, stats)
        if res is None:
            continue
        llm_n += 1
        g = res["missing_type"]
        llm_ok += (g == true_kind or (g == "refund" and true_kind == "dispute") or (g == "payment" and true_kind == "reversal"))
        if len(samples) < 3:
            samples.append({"residual_paise": resid, "llm": res["explanation"], "true_kind": true_kind})
    out["missing_row_type"] = {
        "cases": len(cases), "rules_correct": rules_ok,
        "llm_answered": llm_n, "llm_correct": llm_ok, "llm_stats": stats,
        "verdict": ("LLM not run (no key or API failures)" if llm_n == 0 else
                    "LLM no better than the sign rule" if llm_ok <= rules_ok * llm_n / max(1, len(cases)) else "LLM adds value"),
        "samples": samples}
    os.makedirs(RESULTS, exist_ok=True)
    # A run without LLM answers must not overwrite a committed result that has them.
    fname = "explain.json" if llm_n > 0 else "explain_no_llm.json"
    json.dump(out, open(os.path.join(RESULTS, fname), "w", encoding="utf-8"), indent=1, sort_keys=True)
    print("wrote", fname)
    print(json.dumps({k: out[k] for k in ("rules", "missing_row_type")}, indent=1)[:2500])


if __name__ == "__main__":
    main()
