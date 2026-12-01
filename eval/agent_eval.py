"""Evaluate the residual investigator (docs/AGENT_PREREG.md).

Dev:   python -m eval.agent_eval --set heldout1 --n 6000 --max-lines 10 [--no-llm] [--profile default]
Test:  python -m eval.agent_eval --test      (held-out set 3, seed 3001, both profiles, 20000 payments, ONE shot)

Compares matcher alone, scripted policy and LLM agent on the residual lines. Truth is read here (scoring only), never
by the agent. --test refuses to run if results/agent_test.json already exists.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate
from inject.inject import build_views
from match import matcher
from eval.metrics import score
from explain import agent
from explain.agent_llm import ChatClient

SETS = {"own": 1, "heldout1": 1001, "heldout2": 2001, "heldout3": 3001}


def results_dir():
    return os.environ.get("NETOUT_RESULTS") or os.path.join(os.path.dirname(__file__), "..", "results")


def load_set(name):
    if name == "own":
        return None, None
    if name == "heldout1":
        from inject.heldout.classes_heldout import HELDOUT_CLASSES as C, HELDOUT_PARAMS as P
    elif name == "heldout2":
        from inject.heldout.classes_heldout2 import HELDOUT2_CLASSES as C, HELDOUT2_PARAMS as P
    elif name == "heldout3":
        from inject.heldout.classes_heldout3 import HELDOUT3_CLASSES as C, HELDOUT3_PARAMS as P
    else:
        raise ValueError("unknown set " + name)
    return C, P


def _summ(pred, truth, base, recs):
    m = score(pred, truth)
    t_by = {lid: set(t["entities"]) - set(t["missing"]) for lid, t in truth.items() if not t.get("duplicate_of")}
    acc = [r for r in recs if r["accepted"]]
    exact = sum(1 for r in acc if set(r["entities"]) == t_by.get(r["line_id"]))
    out = {"entity_recall": m["entity_recall"], "entity_precision": m["entity_precision"],
           "recall_delta_pts": round(100 * (m["entity_recall"] - base["entity_recall"]), 3),
           "precision_delta_pts": round(100 * (m["entity_precision"] - base["entity_precision"]), 3),
           "by_class_recall_delta": {cl: round(v["recall"] - base["by_class"].get(cl, v)["recall"], 4)
                                     for cl, v in m["by_class"].items()},
           "lines_attempted": len(recs), "accepted": len(acc), "accepted_exact": exact,
           "accepted_not_exact": len(acc) - exact}
    if recs:
        steps = [r["steps"] for r in recs]
        out["steps_mean"] = round(sum(steps) / len(steps), 2)
        out["no_answer_lines"] = sum(1 for r in recs if r.get("no_answer"))
        out["no_answer_fraction"] = round(out["no_answer_lines"] / len(recs), 3)
        out["gave_up_lines"] = sum(1 for r in recs if r.get("gave_up"))
    return out


def evaluate(set_name, profile, n, seed, use_llm, max_lines=None, chat=None):
    extra, params = load_set(set_name)
    ents, setl = generate(n, seed, profile=profile)
    views, truth, _ = build_views(ents, setl, seed, classes=params, extra_classes=extra)
    pm = matcher.match(views["recon_rows"], views["bank_lines"])
    base = score(pm, truth)
    res = agent.residual_lines(views["bank_lines"], pm)
    sub = agent.pick_subset(res, max_lines)
    out = {"set": set_name, "profile": profile, "n_payments": n, "seed": seed, "bank_lines": len(views["bank_lines"]),
           "residual_lines": len(res), "subset_lines": len(sub),
           "residual_layers": {k: sum(1 for L in res if pm[L["line_id"]]["layer"] == k)
                               for k in sorted({pm[L["line_id"]]["layer"] for L in res})},
           "matcher": {"entity_recall": base["entity_recall"], "entity_precision": base["entity_precision"],
                       "by_class_recall": {c: v["recall"] for c, v in base["by_class"].items()}}}
    t0 = time.time()
    p_all, r_all = agent.improve(views, pm, "scripted", lines=res)
    out["scripted_all"] = _summ(p_all, truth, base, r_all)
    out["scripted_seconds"] = round(time.time() - t0, 1)
    if len(sub) != len(res):
        p_s, r_s = agent.improve(views, pm, "scripted", lines=sub)
        out["scripted_subset"] = _summ(p_s, truth, base, r_s)
    else:
        out["scripted_subset"] = out["scripted_all"]
    if use_llm:
        chat = chat or ChatClient()
        t0 = time.time()
        p_l, r_l = agent.improve(views, pm, "llm", chat=chat, lines=sub)
        out["llm"] = _summ(p_l, truth, base, r_l)
        out["llm"]["llm_calls_total"] = sum(r["calls"] for r in r_l)
        out["llm"]["client_stats"] = dict(getattr(chat, "stats", {}))
        out["llm_seconds"] = round(time.time() - t0, 1)
        out["llm"]["step_histogram"] = {str(k): sum(1 for r in r_l if r["steps"] == k) for k in range(agent.MAX_STEPS + 1)}
    return out


def verdict(d):
    """Prereg decision rule on one (default-profile) result."""
    if "llm" not in d:
        return "llm not run"
    g, s, p = d["llm"]["recall_delta_pts"], d["scripted_subset"]["recall_delta_pts"], d["llm"]["precision_delta_pts"]
    if p < -0.5 or g <= 0:
        return "failure"
    if g >= 1.0 and g - s >= 0.5:
        return "success"
    if abs(g - s) < 0.5:
        return "partial: tools help, the LLM does not"
    return "unclassified (gain %.2f pts, scripted %.2f pts)" % (g, s)


def _brief(d):
    m = d["matcher"]
    line = (f"{d['set']}/{d['profile']} n={d['n_payments']} seed={d['seed']} residual={d['residual_lines']} "
            f"subset={d['subset_lines']}\n  matcher recall={m['entity_recall']} precision={m['entity_precision']}")
    for k in ("scripted_all", "scripted_subset", "llm"):
        if k in d:
            v = d[k]
            line += (f"\n  {k:15s} recall={v['entity_recall']} ({v['recall_delta_pts']:+.2f} pts) precision="
                     f"{v['entity_precision']} ({v['precision_delta_pts']:+.2f} pts) accepted={v['accepted']} "
                     f"exact={v['accepted_exact']}")
            if k == "llm":
                line += (f" calls={v['llm_calls_total']} no_answer={v['no_answer_fraction']} steps_mean={v['steps_mean']}"
                         f" stats={v['client_stats']}")
    return line


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=list(SETS), default="heldout1")
    ap.add_argument("--profile", choices=["default", "hard"], default="default")
    ap.add_argument("--n", type=int, default=6000)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--max-lines", type=int, default=None)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args(argv)
    rd = results_dir()
    if a.test:
        target = os.path.join(rd, "agent_test.json")
        if os.path.exists(target):
            print("refusing: %s exists; the held-out set 3 test is one-shot (docs/AGENT_PREREG.md)" % target)
            sys.exit(2)
        if a.no_llm or a.max_lines is not None:
            print("refusing: --test runs the full agent evaluation; do not combine with --no-llm or --max-lines")
            sys.exit(2)
        from explain import llm
        llm._load_env()
        if not os.environ.get("OPENROUTER_API_KEY"):
            print("refusing: no OPENROUTER_API_KEY; the one-shot test would be wasted")
            sys.exit(3)
        os.makedirs(rd, exist_ok=True)
        out = {"prereg": "docs/AGENT_PREREG.md", "runs": {}}
        chat = ChatClient()
        for prof in ("default", "hard"):
            d = evaluate("heldout3", prof, 20000, SETS["heldout3"], True, None, chat=chat)
            if chat.daily_exhausted:
                print("aborting WITHOUT writing agent_test.json: free-model daily quota exhausted. Answered calls are "
                      "cached in results/llm_cache; rerun --test after the quota resets to resume.")
                sys.exit(4)
            d["verdict"] = verdict(d)
            out["runs"][prof] = d
            print(_brief(d), "\n  verdict:", d["verdict"])
        with open(target, "x", encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
        print("wrote", target)
        return out
    seed = a.seed if a.seed is not None else SETS[a.set]
    d = evaluate(a.set, a.profile, a.n, seed, not a.no_llm, a.max_lines)
    os.makedirs(rd, exist_ok=True)
    fn = os.path.join(rd, "agent_dev_%s_%s%s.json" % (a.set, a.profile, "_nollm" if a.no_llm else ""))
    with open(fn, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    print(_brief(d))
    print("wrote", fn)
    return d


if __name__ == "__main__":
    main()
