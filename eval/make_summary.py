"""Collect results/*.json into results/summary.json and demo/data.js (the demo reads only this)."""
import json
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")
R = os.environ.get("NETOUT_RESULTS") or os.path.join(ROOT, "results")


def load(name):
    p = os.path.join(R, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def brief(d):
    if not d:
        return None
    return {"profile": d["profile"], "n_payments": d["n_payments"], "n_settlements": d["n_settlements"],
            "matcher": {k: d["matcher"][k] for k in ("entity_recall", "entity_precision", "lines_exact", "lines")},
            "baseline": {k: d["baseline"][k] for k in ("entity_recall", "entity_precision", "lines_exact")},
            "by_class": d["matcher"]["by_class"], "layers": d["matcher"]["layers"],
            "matcher_seconds": d["matcher_seconds"]}


def first(name):
    return brief(load("firstlook/" + name))


s = {
    "own": {"default": brief(load("own_default.json")), "hard": brief(load("own_hard.json"))},
    "heldout1_final": {"default": brief(load("heldout_default.json")), "hard": brief(load("heldout_hard.json"))},
    "heldout1_firstlook_v0": {"default": first("heldout1_default.json"), "hard": first("heldout1_hard.json")},
    "heldout2_firstlook_v1": {"default": first("heldout2_default_matcher_v1.json"), "hard": first("heldout2_hard_matcher_v1.json")},
    "heldout2_final": {"default": brief(load("heldout2_default.json")), "hard": brief(load("heldout2_hard.json"))},
    "heldout3_clean_v2": {"default": brief(load("heldout3_default.json")), "hard": brief(load("heldout3_hard.json"))},
    "heldout4_human_v21": {"default": brief(load("heldout4_default.json")), "hard": brief(load("heldout4_hard.json"))},
    "explain": load("explain.json"),
}
import sys
sys.path.insert(0, ROOT)
from sim.generate import generate
from inject.inject import build_views
from match import matcher
from explain.rules import diagnose


def sample():
    """One small, real pipeline example for the demo: a settlement with a refund and a bundled fee row."""
    for seed in range(21, 80):
        ents, setl = generate(500, seed)
        views, truth, _ = build_views(ents, setl, seed, classes={"fee_gst_bundled": {"per_settlement": 1.0}, "missing_utr": {"per_settlement": 1.0}})
        pred = matcher.match(views["recon_rows"], views["bank_lines"])
        rows = {r["entity_id"]: r for r in views["recon_rows"]}
        lines = {l["line_id"]: l for l in views["bank_lines"]}
        best = None
        for lid, p in pred.items():
            t = truth[lid]
            kinds = {rows[i]["type"] for i in p["entities"]}
            if "refund" in kinds and "adjustment" in kinds and 5 <= len(p["entities"]) <= 14 and set(p["entities"]) == set(t["entities"]):
                best = lid
                break
        if best:
            break
    if not best:
        return None
    labels, resid, _ = diagnose(lines[best], pred[best], rows)
    ms = [rows[i] for i in pred[best]["entities"]]
    return {"line": lines[best], "layer": pred[best]["layer"], "labels": labels, "residual_paise": resid,
            "rows": [{k: m[k] for k in ("entity_id", "type", "created_at", "amount", "fee", "tax")} for m in ms],
            "note": "Synthetic. Produced by the same pipeline that makes the benchmark numbers (seed %d)" % seed + "."}


s["sample"] = sample()
json.dump(s, open(os.path.join(R, "summary.json"), "w", encoding="utf-8"), indent=1, sort_keys=True)
os.makedirs(os.path.join(ROOT, "demo"), exist_ok=True)
open(os.path.join(ROOT, "demo", "data.js"), "w", encoding="utf-8").write("window.NETOUT = " + json.dumps(s, sort_keys=True) + ";\n")
print("wrote results/summary.json and demo/data.js")


# ---- static, no-script fallback table inside demo/index.html (between the STATIC markers)
def _static_table():
    rows = [("Own set (classes we wrote)", "own"), ("Held-out 1, first look (matcher v0)", "heldout1_firstlook_v0"),
            ("Held-out 2, first look (matcher v1)", "heldout2_firstlook_v1"), ("Held-out 3, clean run (matcher v2.1)", "heldout3_clean_v2"),
            ("Held-out 4, written by a friend (matcher v2.1)", "heldout4_human_v21")]
    out = ['<table><caption>Entity recall and precision, default profile, 20,000 synthetic payments. Bar: 80% recall at 99% precision.</caption>',
           '<thead><tr><th scope="col">Set</th><th scope="col">Matcher recall</th><th scope="col">Matcher precision</th><th scope="col">Naive baseline recall</th><th scope="col">Naive baseline precision</th></tr></thead><tbody>']
    for label, key in rows:
        d = (s.get(key) or {}).get("default")
        if not d:
            continue
        m, b = d["matcher"], d["baseline"]
        out.append("<tr><th scope=\"row\">%s</th><td>%.1f%%</td><td>%.1f%%</td><td>%.1f%%</td><td>%.1f%%</td></tr>" % (
            label, m["entity_recall"] * 100, m["entity_precision"] * 100, b["entity_recall"] * 100, b["entity_precision"] * 100))
    out.append("</tbody></table><p>All data is synthetic. The sets before held-out 3 and 4 are shown as first looks because the matcher was changed after seeing them.</p>")
    return "".join(out)


_p = os.path.join(ROOT, "demo", "index.html")
_t = open(_p, encoding="utf-8").read()
if "<!--STATIC-START-->" in _t:
    _a = _t.index("<!--STATIC-START-->") + len("<!--STATIC-START-->")
    _b = _t.index("<!--STATIC-END-->")
    open(_p, "w", encoding="utf-8").write(_t[:_a] + _static_table() + _t[_b:])
    print("updated static fallback in demo/index.html")
